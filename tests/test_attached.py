"""Extra text files (an MDS's domain files, SmartEventCollectLogs) appended to a cpinfo as ordinary file sections."""
import io
import json
import tarfile

from cpinfo_viewer import attached
from cpinfo_viewer.parser import parse

BASE = b"=" * 46 + b"\nGeneral\n" + b"=" * 46 + b"\nhello\n"


def _sections(info):
    raw = info.read_bytes()
    return {s.name: (s.kind, raw[s.start:s.end]) for s in parse(info).sections}


def test_append_sections_parse(tmp_path):
    info = tmp_path / "cpinfo.info"
    info.write_bytes(BASE)
    a, b = tmp_path / "a.elg", tmp_path / "b.elg"
    a.write_text("line a1\nline a2\n")
    b.write_text("line b1")                      # no final newline
    n = attached.append_sections(info, "Domain files collected by cpinfo_collect.sh",
                                 [("/opt/x/a.elg", a), ("/opt/x/b.elg", b)])
    assert n == 2
    secs = _sections(info)
    assert secs["Domain files collected by cpinfo_collect.sh"][0] == "section"
    assert secs["/opt/x/a.elg"][0] == "file" and b"line a1\nline a2\n" in secs["/opt/x/a.elg"][1]
    assert secs["/opt/x/b.elg"][0] == "file" and b"line b1" in secs["/opt/x/b.elg"][1]
    assert b"line b1" not in secs["/opt/x/a.elg"][1]
    assert secs["General"][0] == "section"            # the cpinfo's own sections are untouched


def test_binary_skipped(tmp_path):
    info = tmp_path / "cpinfo.info"
    info.write_bytes(BASE)
    good, binary = tmp_path / "g.elg", tmp_path / "b.db"
    good.write_text("ok\n")
    binary.write_bytes(b"SQLite\x00\x01\x02")
    assert attached.append_sections(info, "T", [("/g.elg", good), ("/b.db", binary)]) == 1
    assert "/b.db" not in _sections(info)


def _tgz(path, members, links=()):
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        for name, target in links:
            ti = tarfile.TarInfo(name)
            ti.type = tarfile.SYMTYPE
            ti.linkname = target
            tf.addfile(ti)
    return path


def test_unpack_skips_traversal_and_links(tmp_path):
    arc = _tgz(tmp_path / "a.tgz", [("../evil", b"x"), ("/abs", b"x"), ("opt/good.elg", b"good\n")],
               links=[("opt/link", "/etc/passwd")])
    dest = tmp_path / "dest"
    got = attached.unpack(arc, dest, max_ratio=100)
    # SmartEventCollectLogs packs with tar -P: absolute names are kept, relative to dest
    assert [p.relative_to(dest).as_posix() for p in got] == ["abs", "opt/good.elg"]
    assert not (tmp_path / "evil").exists() and not (dest / "opt" / "link").exists()
    assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()) == ["abs", "opt/good.elg"]


def test_unpack_nested_level(tmp_path):
    inner = io.BytesIO()
    with tarfile.open(fileobj=inner, mode="w:gz") as tf:
        ti = tarfile.TarInfo("results/diag.txt")
        ti.size = 5
        tf.addfile(ti, io.BytesIO(b"diag\n"))
    arc = _tgz(tmp_path / "a.tgz", [("tmp/sme-diag/sme-diag-results.tar.gz", inner.getvalue())])
    dest = tmp_path / "dest"
    got = [p.relative_to(dest).as_posix() for p in attached.unpack(arc, dest, max_ratio=100)]
    assert got == ["tmp/sme-diag/sme-diag-results.tar.gz.d/results/diag.txt"]


def test_apply_domains_and_sme_prefix(tmp_path):
    d = tmp_path / "entry"
    info = d / "cpinfo.info"
    d.mkdir()
    info.write_bytes(BASE)
    f = d / "attached/domains/opt/CPmds-R82/customers/D1/CPshrd-R82/log/cpd.elg"
    f.parent.mkdir(parents=True)
    f.write_text("cpd\n")
    for n in (1, 2):
        sme = d / f"attached/smecollect-{n}"
        g = sme / "files/opt/CPrt-R82/log/RFL.log"
        g.parent.mkdir(parents=True)
        g.write_text(f"rfl {n}\n")
        (sme / "meta.json").write_text(json.dumps({"name": f"AllSmartEvent{n}.out.tgz", "added_at": "2026-12-07T00:00:00",
                                                   "files": 1, "bytes": 6}))
    got = attached.apply(d, info)
    names = set(_sections(info))
    assert {"/opt/CPmds-R82/customers/D1/CPshrd-R82/log/cpd.elg", "/SmartEventCollectLogs/opt/CPrt-R82/log/RFL.log",
            "/SmartEventCollectLogs/2/opt/CPrt-R82/log/RFL.log", "Domain files collected by cpinfo_collect.sh",
            "Source 1: SmartEventCollectLogs AllSmartEvent1.out.tgz (host unknown)",
            "Source 2: SmartEventCollectLogs AllSmartEvent2.out.tgz (host unknown)"} <= names
    assert [(a["kind"], a["n"], a["name"]) for a in got] == [("smecollect", 1, "AllSmartEvent1.out.tgz"),
                                                            ("smecollect", 2, "AllSmartEvent2.out.tgz")]


def test_apply_nothing_attached(tmp_path):
    info = tmp_path / "cpinfo.info"
    info.write_bytes(BASE)
    assert attached.apply(tmp_path, info) == []
    assert info.read_bytes() == BASE


def test_unpack_nested_shares_the_budget(tmp_path):
    # an archive inside the archive may not expand past the outer archive's ratio budget (no ratio x ratio)
    inner = io.BytesIO()
    with tarfile.open(fileobj=inner, mode="w:gz") as tf:
        data = b"A" * (4 * 1024 * 1024)       # NUL runs are free (padded logs), so the bomb is text
        ti = tarfile.TarInfo("opt/CPrt-R82/log/big.log"); ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    outer = tmp_path / "a.tar"
    with tarfile.open(outer, "w") as tf:
        blob = inner.getvalue()
        ti = tarfile.TarInfo("tmp/sme-diag/inner.tar.gz"); ti.size = len(blob)
        tf.addfile(ti, io.BytesIO(blob))
    ratio = 20     # outer ~14 KB x 20 = ~280 KB budget; the inner alone would allow ~4 KB x 20 x ... far less than 4 MB anyway
    import pytest
    from cpinfo_viewer.formats import FormatError
    with pytest.raises(FormatError, match="ratio"):
        attached.unpack(outer, tmp_path / "out", ratio)


def _vs_cpinfo(tmp_path, name="vs4.info"):
    """A tiny VS capture: a section with a subsection, an embedded file, and a header-like line inside the file."""
    eq, s24, f66 = "=" * 46, "-" * 24, "-" * 66
    p = tmp_path / name
    p.write_text(f"{eq}\nGeneral Info\n{eq}\nType: VSX cluster\n{eq}\nVSX Information (CTX 4)\n{eq}\n"
                 f"{s24}\nVSX stat\n{s24}\nstat body\n{f66}\n/opt/x/fw.conf\n{f66}\nconf line\n"
                 f"{s24}\nnot a header in a file\n{s24}\n")
    return p


def test_vs_part_sections_are_prefixed(tmp_path):
    from cpinfo_viewer.config import Settings
    entry = tmp_path / "e"
    entry.mkdir()
    info = entry / "cpinfo.info"
    info.write_bytes(BASE)
    vsid = attached.store_vs_part(entry, _vs_cpinfo(tmp_path), {"vsid": 4, "name": "vs-b", "type": "virtual_system",
                                                               "nickname": "nick", "case_number": "C1"})
    assert vsid == 4
    recs = attached.apply(entry, info, Settings(data_dir=tmp_path))
    assert recs[0] == {"kind": "vs", "vsid": 4, "name": "vs-b", "type": "virtual_system", "filename": "vs4.info",
                       "nickname": "nick", "case_number": "C1", "note": ""}
    secs = _sections(info)
    assert secs["[VS 4 vs-b] General Info"][0] == "section"
    assert secs["[VS 4 vs-b] VSX stat"][0] == "subsection"
    assert secs["/vs/4/opt/x/fw.conf"][0] == "file" and b"not a header in a file" in secs["/vs/4/opt/x/fw.conf"][1]
    assert secs["General"][0] == "section"                       # the box's own sections untouched
    assert not (entry / "attached" / "vs" / "4" / "work").exists()


def test_vs_part_reapplied_on_reindex(tmp_path):
    from cpinfo_viewer.config import Settings
    entry = tmp_path / "e"
    entry.mkdir()
    attached.store_vs_part(entry, _vs_cpinfo(tmp_path), {"vsid": 4, "name": "vs-b", "type": "virtual_system"})
    texts = []
    for _ in range(2):
        info = entry / "cpinfo.info"
        info.write_bytes(BASE)
        attached.apply(entry, info, Settings(data_dir=tmp_path))
        texts.append(info.read_bytes())
    assert texts[0] == texts[1]


def test_vs_part_size_limit(tmp_path):
    import gzip
    import pytest
    from cpinfo_viewer.config import Settings
    from cpinfo_viewer.formats import FormatError
    entry = tmp_path / "e"
    entry.mkdir()
    bomb = tmp_path / "vs4.info.gz"
    bomb.write_bytes(gzip.compress(_vs_cpinfo(tmp_path).read_bytes() + b"A" * 20_000_000))
    attached.store_vs_part(entry, bomb, {"vsid": 4, "name": "vs-b", "type": "virtual_system"})
    info = entry / "cpinfo.info"
    info.write_bytes(BASE)
    with pytest.raises(FormatError):
        attached.apply(entry, info, Settings(data_dir=tmp_path, max_ratio=5))


def test_vs_part_odd_upload_name(tmp_path):
    from cpinfo_viewer.config import Settings
    entry = tmp_path / "e"
    entry.mkdir()
    attached.store_vs_part(entry, _vs_cpinfo(tmp_path), {"vsid": 4, "name": "vs-b", "type": "virtual_system",
                                                         "filename": ".."})
    info = entry / "cpinfo.info"
    info.write_bytes(BASE)
    recs = attached.apply(entry, info, Settings(data_dir=tmp_path))
    assert recs[0]["vsid"] == 4 and "[VS 4 vs-b] General Info" in _sections(info)
