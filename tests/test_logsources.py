"""Log-collection archives as entry sources: detection, unpacking, facts, paths and dedupe (synthetic archives)."""
import io
import tarfile
from pathlib import Path

import pytest

from cpinfo_viewer import logsources as L
from cpinfo_viewer.config import Settings
from cpinfo_viewer.formats import FormatError
from cpinfo_viewer.parser import parse
from tests.fixtures import archives as A


@pytest.fixture
def S(tmp_path):
    return Settings(data_dir=tmp_path / "data")


def names(p: Path) -> list[str]:
    return L.member_names(p)


def test_detect_each_kind(tmp_path):
    cases = {A.api_data: "api_data", A.da_logs: "da_logs", A.cpm_doctor: "cpm_doctor", A.sho_debug: "sho_debug",
             A.vsec_controller: "vsec_controller", A.zipped: "generic"}
    for build, kind in cases.items():
        p = build(tmp_path)
        assert L.detect(p.name, names(p)).id == kind, p.name
    # by members alone, whatever the file name
    p = A.da_logs(tmp_path, prefix="")
    p2 = p.rename(tmp_path / "renamed.tgz")
    assert L.detect(p2.name, names(p2)).id == "da_logs"
    assert L.detect("x.tgz", ["opt/CPrt-R82/log/RFL.log"]).id == "smecollect"


def test_api_data_tar_in_tar_is_unwrapped(tmp_path):
    up = L.unpack_source(A.api_data(tmp_path), tmp_path / "out", "a.tgz", 50)
    rels = sorted(p.relative_to(tmp_path / "out").as_posix() for p in up.files)
    assert "opt/CPsuite-R82/fw1/log/cpm.elg" in rels and "tmp/cpinfo.elg.elg" in rels


def test_nested_archives_policy(tmp_path):
    up = L.unpack_source(A.da_logs(tmp_path), tmp_path / "out", "x.tgz", 50)
    rels = {p.relative_to(tmp_path / "out").as_posix() for p in up.files}
    assert "opt/CPInstLog/my_trans.tgz" in rels and "var/log/upgrade-export.2026.tgz" in rels   # skip list: kept
    assert set(up.nested_kept) == {"opt/CPInstLog/my_trans.tgz", "var/log/upgrade-export.2026.tgz"}
    up = L.unpack_source(A.cpm_doctor(tmp_path), tmp_path / "doc", "x.tgz", 50)
    rels = {p.relative_to(tmp_path / "doc").as_posix() for p in up.files}
    assert "opt/CPsuite-R82/fw1/log/failed_tasks/Install/Install_policy.tgz.d/cpm.elg" in rels


def test_single_gz_members_and_zip(tmp_path):
    up = L.unpack_source(A.vsec_controller(tmp_path), tmp_path / "v", "c.tgz", 50)
    rels = {p.relative_to(tmp_path / "v").as_posix() for p in up.files}
    assert "cloud_proxy.elg.2" in rels and (tmp_path / "v" / "cloud_proxy.elg.2").read_bytes() == b"proxy older\n"
    up = L.unpack_source(A.zipped(tmp_path), tmp_path / "z", "logs.zip", 50)
    assert [p.relative_to(tmp_path / "z").as_posix() for p in up.files] == ["logs/app.log"]


def test_unsafe_members_are_skipped(tmp_path):
    link = tarfile.TarInfo("opt/link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    p = A.write(tmp_path / "bad.tgz", A.tar_bytes({"../escape.txt": b"x\n", "ok/a.txt": b"a\n"}, extra=[link]))
    up = L.unpack_source(p, tmp_path / "out", "bad.tgz", 50)
    assert [f.relative_to(tmp_path / "out").as_posix() for f in up.files] == ["ok/a.txt"]
    assert not (tmp_path / "escape.txt").exists()


def test_member_count_limit(tmp_path):
    p = A.write(tmp_path / "many.tgz", A.tar_bytes({f"f{i}.txt": b"x\n" for i in range(20)}))
    with pytest.raises(FormatError, match="more than 10 files"):
        L.unpack_source(p, tmp_path / "out", "many.tgz", 50, max_members=10)


def test_host_and_facts(tmp_path, S):
    d = tmp_path / "e"
    meta = L.store(d, 1, "GW_DA_logs_collection_2026-01-01_10-00-00.tgz", A.da_logs(tmp_path), S)
    assert meta["host"] == "gw-test-1" and meta["kind"] == "da_logs"
    f = meta["facts"]
    assert f["Type"] == "CPUSE Deployment Agent logs (Gateway)" and f["Version"] == "R81.20"
    assert f["Jumbo take"] == "99" and f["Date"] == "2026-01-01 10:00:00"
    assert meta["skipped"]["binary"] >= 1
    m2 = L.store(d, 2, "2026.01.01_10-00-00_api_data_test.tgz", A.api_data(tmp_path), S)
    assert m2["facts"]["Type"] == "Management API data" and m2["facts"]["Jumbo take"] == "99"
    # syslog host when no .elg names one; Gaia writes the year before the host
    p = A.write(tmp_path / "s.tgz", A.tar_bytes({"var/log/messages": A.SYSLOG.format(host="gw-sys").encode()}))
    assert L.store(d, 3, "s.tgz", p, S)["host"] == "gw-sys"


def test_forced_kind_mismatch(tmp_path, S):
    with pytest.raises(FormatError, match="not a SmartEventCollectLogs archive"):
        L.store(tmp_path / "e", 1, "x.tgz", A.zipped(tmp_path), S, kind_id="smecollect")


def info_with(tmp_path, files: dict[str, bytes]) -> Path:
    from cpinfo_viewer.attached import append_sections
    info = tmp_path / "cpinfo.info"
    info.write_text("Check Point Support Information\n")
    paths = []
    for i, (name, data) in enumerate(files.items()):
        p = tmp_path / f"own{i}"
        p.write_bytes(data)
        paths.append((name, p))
    if paths:
        append_sections(info, "Own files", paths)
    return info


def file_sections(info: Path) -> dict[str, bytes]:
    raw = info.read_bytes()
    out = {}
    for s in parse(info).sections:
        if s.kind == "file":
            body = raw[s.start:s.end]
            out[s.name] = body.split(b"\n", 3)[3]
    return out


def test_paths_by_host(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "a.tgz", A.api_data(tmp_path, host="mgmt-test-1"), S)
    L.store(d, 2, "b.tgz", A.da_logs(tmp_path, host="gw-test-1"), S)
    L.store(d, 3, "c.tgz", A.vsec_controller(tmp_path), S)
    info = info_with(tmp_path, {})
    recs = L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert "/opt/CPsuite-R82/fw1/log/fwm.elg" in secs                       # main host: real path
    assert "/hosts/gw-test-1/opt/CPInstLog/DeploymentAgent.log" in secs     # another host
    assert "/sources/3/CloudGuardController/cpstat_vsec.txt" in secs        # flat, host unknown
    assert [r["kind"] for r in recs] == ["api_data", "da_logs", "vsec_controller"]
    assert any(s.name.startswith("Source 2: CPUSE Deployment Agent logs") for s in parse(info).sections)
    assert not any(n.endswith("empty.log") for n in secs)                   # empty files are not sections


def test_identical_files_written_once_per_host(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "a.tgz", A.api_data(tmp_path), S)
    (tmp_path / "2").mkdir()
    L.store(d, 2, "b.tgz", A.api_data(tmp_path / "2"), S)          # the same collection again
    info = info_with(tmp_path, {"/web/conf/httpd2.conf": b"Listen 443\n"})   # the cpinfo has one of them
    recs = L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert list(secs).count("/web/conf/httpd2.conf") == 1 and "/web/conf/httpd2.conf@src1" not in secs
    assert recs[0]["dupes"] == 1 and recs[1]["dupes"] == recs[1]["files"]
    text = info.read_text()
    assert "/web/conf/httpd2.conf: same as /web/conf/httpd2.conf" in text


def test_identical_files_of_other_hosts_are_kept(tmp_path, S):
    d = tmp_path / "e"
    a = tmp_path / "a"
    a.mkdir()
    b = tmp_path / "b"
    b.mkdir()
    L.store(d, 1, "a.tgz", A.write(a / "x.tgz", A.tar_bytes({"etc/crs.xml": b"<crs/>\n", "x.elg": A.lines(A.FWM, 2, host="h1")})), S)
    L.store(d, 2, "b.tgz", A.write(b / "x.tgz", A.tar_bytes({"etc/crs.xml": b"<crs/>\n", "x.elg": A.lines(A.FWM, 2, host="h2")})), S)
    info = info_with(tmp_path, {})
    L.apply(d, info, main_host="h1")
    secs = file_sections(info)
    assert "/etc/crs.xml" in secs and "/hosts/h2/etc/crs.xml" in secs


def test_contained_log_is_dropped_partial_overlap_kept(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "doc.tgz", A.cpm_doctor(tmp_path), S)    # failed task's cpm.elg = lines 12-16 of the main one
    info = info_with(tmp_path, {})
    L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert "/opt/CPsuite-R82/fw1/log/cpm.elg" in secs
    assert not any("Install_policy.tgz.d/cpm.elg" in n for n in secs)
    assert "Install_policy.tgz.d/cpm.elg: lines 3-7 of /opt/CPsuite-R82/fw1/log/cpm.elg" in info.read_text()
    # a log that only partly overlaps another copy stays
    d2 = tmp_path / "e2"
    p = A.write(tmp_path / "o.tgz", A.tar_bytes({"opt/l/cpm.elg": A.lines(A.CPM, 10, 0),
                                                "opt/l/cpm.elg.1": A.lines(A.CPM, 10, 5)}))
    L.store(d2, 1, "o.tgz", p, S)
    info2 = tmp_path / "i2.info"
    info2.write_text("Check Point Support Information\n")
    L.apply(d2, info2, main_host="")
    assert {"/sources/1/opt/l/cpm.elg", "/sources/1/opt/l/cpm.elg.1"} <= set(file_sections(info2))


def test_contained_in_the_cpinfo_own_file(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "a.tgz", A.api_data(tmp_path), S)
    whole = A.lines(A.CPM, 40, 0)                              # the cpinfo's cpm.elg holds lines 0-39
    info = info_with(tmp_path, {"/opt/CPsuite-R82/fw1/log/cpm.elg": whole})
    L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert secs["/opt/CPsuite-R82/fw1/log/cpm.elg"] == whole and "/opt/CPsuite-R82/fw1/log/cpm.elg@src1" not in secs


def test_collision_keeps_both(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "a.tgz", A.api_data(tmp_path), S)
    info = info_with(tmp_path, {"/web/conf/httpd2.conf": b"Listen 8443\n"})
    L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert secs["/web/conf/httpd2.conf"] == b"Listen 8443\n" and secs["/web/conf/httpd2.conf@src1"] == b"Listen 443\n"


def test_apply_is_deterministic(tmp_path, S):
    d = tmp_path / "e"
    L.store(d, 1, "a.tgz", A.api_data(tmp_path), S)
    L.store(d, 2, "d.tgz", A.cpm_doctor(tmp_path), S)
    outs = []
    for i in range(2):
        info = tmp_path / f"i{i}.info"
        info.write_text("Check Point Support Information\n")
        L.apply(d, info, main_host="mgmt-test-1")
        outs.append(info.read_bytes())
    assert outs[0] == outs[1]


def test_hostless_source_takes_the_host_it_shares_files_with(tmp_path, S):
    d = tmp_path / "e"
    big = A.lines(A.CPM, 200)                               # a rotated log well over 4 KB
    a = tmp_path / "a"
    a.mkdir()
    L.store(d, 1, "a.tgz", A.write(a / "a.tgz", A.tar_bytes({
        "opt/CPsuite-R82/fw1/log/cpm.elg.1": big, "opt/CPsuite-R82/fw1/log/fwm.elg": A.lines(A.FWM, 3, host="mgmt-test-1")})), S)
    meta = L.store(d, 2, "sho_debug.1Jan2026-100000.tgz", A.write(a / "s.tgz", A.tar_bytes({
        "opt/CPSharedObjects/log/sho.elg": b"no host here\n", "opt/CPsuite-R82/fw1/log/cpm.elg.1": big})), S)
    assert meta["host"] == ""
    info = info_with(tmp_path, {})
    recs = L.apply(d, info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert "/opt/CPSharedObjects/log/sho.elg" in secs                 # real path: the main host's
    assert recs[1]["host"] == "mgmt-test-1" and recs[1]["host_inferred"] and recs[1]["dupes"] == 1
    assert "inferred" in info.read_text()


def _tar(path: Path, mode: str, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, mode) as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


def test_bzip2_and_xz_archives_and_single_files(tmp_path):
    import bz2
    import lzma
    for ext, mode in (("tar.bz2", "w:bz2"), ("tbz2", "w:bz2"), ("tar.xz", "w:xz"), ("txz", "w:xz")):
        p = _tar(tmp_path / f"logs.{ext}", mode, {"var/log/messages": b"Dec 19 10:00:00 gw kernel: up\n"})
        assert names(p) == ["var/log/messages"], ext
        up = L.unpack_source(p, tmp_path / ext, p.name, 50)
        assert [f.relative_to(tmp_path / ext).as_posix() for f in up.files] == ["var/log/messages"], ext
    for ext, pack in (("bz2", bz2.compress), ("xz", lzma.compress)):
        p = tmp_path / f"fwd.elg.{ext}"
        p.write_bytes(pack(b"[fwd 1]@gw[19 Dec 10:00:00] started\n"))
        up = L.unpack_source(p, tmp_path / f"s{ext}", p.name, 50)
        assert [f.name for f in up.files] == ["fwd.elg"] and up.files[0].read_bytes().startswith(b"[fwd 1]")
    # inside a tar too: a rotated log compressed on its own
    p = _tar(tmp_path / "rot.tgz", "w:gz", {"log/messages.2.bz2": bz2.compress(b"Dec 18 old line\n")})
    up = L.unpack_source(p, tmp_path / "rot", p.name, 50)
    assert [f.relative_to(tmp_path / "rot").as_posix() for f in up.files] == ["log/messages.2"]


def test_7z_and_rar_are_refused_with_a_clear_message(tmp_path, S):
    for name, head in (("logs.7z", b"7z\xbc\xaf\x27\x1c\x00\x04"), ("logs.rar", b"Rar!\x1a\x07\x01\x00")):
        p = tmp_path / name
        p.write_bytes(head + b"\x00" * 600)
        with pytest.raises(FormatError, match="repack"):
            L.store(tmp_path / ("e" + name), 1, name, p, S)


def test_any_text_file_is_a_source(tmp_path, S):
    """Not only known archives: a rotated log, a csv or a file without an extension is added as it is."""
    for name in ("messages.1", "conns.csv", "fwd", "debug.out"):
        p = tmp_path / name
        p.write_bytes(b"Dec 19 10:00:00 gw something happened\n")
        L.store(tmp_path / ("e_" + name.replace(".", "_")), 1, name, p, S)
        stored = [q.name for q in (tmp_path / ("e_" + name.replace(".", "_"))).rglob("*") if q.is_file()]
        assert name in stored, (name, stored)
