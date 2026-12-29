import gzip
import io
import tarfile

import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.formats import FormatError, materialize


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data")


def test_plain_info(modern_info, tmp_path, settings):
    m = materialize(modern_info, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()
    assert m.extras == []


def test_gz(modern_gz, modern_info, tmp_path, settings):
    m = materialize(modern_gz, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()


def test_tar_gz_with_extra_member(modern_tar_gz, modern_info, tmp_path, settings):
    m = materialize(modern_tar_gz, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()
    assert [p.name for p in m.extras] == ["x_migrate_export_out.tgz"]
    assert all(p.is_relative_to(tmp_path / "e" / "extras") for p in m.extras)


def test_tar_rejects_path_traversal(modern_info, tmp_path, settings):
    t = tmp_path / "evil.info.tar.gz"
    with tarfile.open(t, "w:gz") as tf:
        tf.add(modern_info, arcname="a.info")
        data = b"pwned"
        ti = tarfile.TarInfo("../../escape.txt")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    m = materialize(t, tmp_path / "e", settings)
    assert not (tmp_path / "escape.txt").exists()
    assert all(".." not in p.parts for p in m.extras)


def test_truncated_gz_raises_formaterror(modern_gz, tmp_path, settings):
    bad = tmp_path / "bad.info.gz"
    bad.write_bytes(modern_gz.read_bytes()[: len(modern_gz.read_bytes()) // 2])
    with pytest.raises(FormatError, match="(?i)truncated|corrupt"):
        materialize(bad, tmp_path / "e", settings)


def test_not_a_cpinfo_raises_formaterror(tmp_path, settings):
    p = tmp_path / "x.info"
    p.write_bytes(b"%PDF-1.4 not a cpinfo\n" * 100)
    with pytest.raises(FormatError, match="(?i)not .*cpinfo"):
        materialize(p, tmp_path / "e", settings)


def test_tar_without_cpinfo_raises(tmp_path, settings):
    t = tmp_path / "x.tar.gz"
    with tarfile.open(t, "w:gz") as tf:
        ti = tarfile.TarInfo("readme.txt")
        ti.size = 3
        tf.addfile(ti, io.BytesIO(b"hey"))
    with pytest.raises(FormatError, match="(?i)no cpinfo"):
        materialize(t, tmp_path / "e", settings)


def test_ratio_limit(tmp_path):
    s = Settings(data_dir=tmp_path / "d", max_ratio=2)
    p = tmp_path / "z.info.gz"
    p.write_bytes(gzip.compress(("=" * 46 + "\nA\n" + "=" * 46 + "\n").encode() + b"a" * 1_000_000))
    with pytest.raises(FormatError, match="(?i)ratio"):
        materialize(p, tmp_path / "e", s)


def test_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CPV_DATA_DIR", str(tmp_path / "dd"))
    monkeypatch.setenv("CPV_PORT", "9999")
    s = Settings.from_env()
    assert s.data_dir == tmp_path / "dd" and s.port == 9999 and s.host == "127.0.0.1"


def _tar(path, members):
    """A plain tar of (arcname, bytes) members."""
    with tarfile.open(path, "w") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


def _tgz_bytes(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def test_nested_info_tar_gz(modern_tar_gz, modern_info, tmp_path, settings):
    # the MDS collection script's tar: the cpinfo archive sits inside a plain tar
    t = _tar(tmp_path / "lab-mds_mds_20261207_2229.tar",
             [("lab-mds_mds_20261207_2229/lab-mds.info.tar.gz", modern_tar_gz.read_bytes())])
    m = materialize(t, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()
    assert "x_migrate_export_out.tgz" in [p.name for p in m.extras]


def test_nested_info_gz(modern_gz, modern_info, tmp_path, settings):
    t = _tar(tmp_path / "o.tar", [("x/host.info.gz", modern_gz.read_bytes())])
    m = materialize(t, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()


def test_domain_archive_listed(modern_gz, tmp_path, settings):
    dom = _tgz_bytes([("opt/CPmds-R82/customers/D1/CPsuite-R82/fw1/conf/objects_5_0.C", b"(\n)\n")])
    t = _tar(tmp_path / "o.tar", [("x/host.info.gz", modern_gz.read_bytes()), ("x/domains.tgz", dom)])
    m = materialize(t, tmp_path / "e", settings)
    assert [p.name for p in m.domain_archives] == ["domains.tgz"]


def test_nested_truncated(modern_tar_gz, tmp_path, settings):
    data = modern_tar_gz.read_bytes()
    t = _tar(tmp_path / "o.tar", [("x/host.info.tar.gz", data[: len(data) // 2])])
    with pytest.raises(FormatError, match="truncated or corrupt"):
        materialize(t, tmp_path / "e", settings)


def test_nested_inside_gzipped_tar(modern_tar_gz, modern_info, tmp_path, settings):
    # both levels gzip-compressed: their unpacked temp files must not collide
    t = tmp_path / "o.tar.gz"
    t.write_bytes(_tgz_bytes([("x/host.info.tar.gz", modern_tar_gz.read_bytes()), ("x/after.txt", b"after" * 5000)]))
    m = materialize(t, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()
    assert (tmp_path / "e" / "extras" / "after.txt").read_bytes() == b"after" * 5000


# ---------- streaming, and reading a member back from the upload ----------
def test_no_unpacked_copy_of_the_archive(modern_info, tmp_path, settings, monkeypatch):
    """A .tar.gz is read from its gzip stream: nothing but the cpinfo and the extras is ever written."""
    import cpinfo_viewer.formats as F
    t = tmp_path / "o.tar.gz"
    t.write_bytes(_tgz_bytes([("host.info", modern_info.read_bytes()), ("a.txt", b"a" * 9000)]))
    seen = set()
    real = F.nul.counted

    def spy(chunk):
        seen.update(p.name for p in (tmp_path / "e").rglob("*") if p.is_file())
        return real(chunk)
    monkeypatch.setattr(F.nul, "counted", spy)
    m = materialize(t, tmp_path / "e", settings)
    assert m.info_path.read_bytes() == modern_info.read_bytes()
    assert not [n for n in seen if n.startswith(".unpacked")]


def test_failed_unpack_leaves_nothing(modern_info, tmp_path, settings):
    import os
    t = tmp_path / "o.tar.gz"
    data = _tgz_bytes([("a.txt", os.urandom(200_000)), ("host.info", modern_info.read_bytes() + os.urandom(300_000))])
    t.write_bytes(data[: len(data) * 2 // 3])
    with pytest.raises(FormatError, match="truncated or corrupt"):
        materialize(t, tmp_path / "e", settings)
    assert [p for p in (tmp_path / "e").rglob("*") if p.is_file()] == []
    t.write_bytes(data[:-6])                                    # every member whole, the gzip checksum cut off
    with pytest.raises(FormatError, match="truncated or corrupt"):
        materialize(t, tmp_path / "e", settings)


def test_ratio_limit_in_a_tar(tmp_path, modern_info):
    s = Settings(data_dir=tmp_path / "d", max_ratio=2)
    t = tmp_path / "o.tar.gz"
    t.write_bytes(_tgz_bytes([("host.info", modern_info.read_bytes()), ("a.txt", b"a" * 3_000_000)]))
    with pytest.raises(FormatError, match="ratio limit"):
        materialize(t, tmp_path / "e", s)


@pytest.mark.parametrize("gz", [False, True])
def test_members_read_back_from_the_upload(modern_info, tmp_path, settings, gz):
    """origins says where each extra is in the upload (inside a nested cpinfo archive too, same names apart), and
    open_member reads exactly those bytes back."""
    from cpinfo_viewer.formats import open_member
    inner = _tgz_bytes([("host.info", modern_info.read_bytes()), ("in/db.CPViewDB.dat.gz", b"inner db")])
    members = [("d1/same.log", b"one"), ("x/host.info.tar.gz", inner), ("d2/same.log", b"two"), ("z.bin", b"\0" * 9000)]
    t = tmp_path / ("o.tar.gz" if gz else "o.tar")
    t.write_bytes(_tgz_bytes(members)) if gz else _tar(t, members)
    e = tmp_path / "e"
    m = materialize(t, e, settings)
    names = {p.relative_to(e / "extras").as_posix() for p in m.extras}
    assert names == set(m.origins) == {"same.log", "d2_same.log", "db.CPViewDB.dat.gz", "z.bin"}
    for name, chain in m.origins.items():
        with open_member(t, chain) as (f, size):
            data = f.read()
        assert data == (e / "extras" / name).read_bytes() and size == len(data)
    with open_member(t, []) as (f, size):                        # no chain: the upload itself
        assert f.read() == t.read_bytes() and size == t.stat().st_size


def test_locate_names_the_members_without_writing(modern_info, tmp_path, settings):
    from cpinfo_viewer.formats import locate
    inner = _tgz_bytes([("host.info", modern_info.read_bytes()), ("db.dat.gz", b"inner db")])
    t = _tar(tmp_path / "o.tar", [("a/n.log", b"1"), ("x/host.info.tar.gz", inner), ("b/n.log", b"2")])
    m = materialize(t, tmp_path / "e", settings)
    before = sorted(tmp_path.rglob("*"))
    assert locate(t) == m.origins
    assert sorted(tmp_path.rglob("*")) == before
