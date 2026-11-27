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
