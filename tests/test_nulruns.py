"""NUL-padded logs (a debug file truncated while its writer kept its old offset): not binary, NUL runs dropped with a
marker when stored, not counted against the ratio budget. Made-up content."""
import io
import os
import tarfile
from pathlib import Path

import pytest

from cpinfo_viewer import nulruns as nul
from cpinfo_viewer import logsources as L
from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
TEXT = b"[FWM 12694 4007494144]@mgmt-test-1[16 Dec 13:34:18] Starting debug output\n" * 200


def test_a_nul_padded_log_is_not_binary(tmp_path):
    p = tmp_path / "fwm_debug.log"
    p.write_bytes(b"\x00" * (9 << 20) + TEXT)
    assert not nul.is_binary(p)
    q = tmp_path / "padded_middle.log"
    q.write_bytes(TEXT + b"\x00" * 100_000 + TEXT)
    assert not nul.is_binary(q)


def test_real_binaries_and_short_nuls_stay_binary(tmp_path):
    p = tmp_path / "blob"
    p.write_bytes(bytes(range(256)) * 64)
    assert nul.is_binary(p)
    q = tmp_path / "short"
    q.write_bytes(b"abc\x00def\n" * 100)          # stray NULs inside text: as before, binary
    assert nul.is_binary(q)
    r = tmp_path / "all_nul"
    r.write_bytes(b"\x00" * 100_000)
    assert nul.is_binary(r)


def test_stripper_drops_long_runs_with_one_marker_across_chunks():
    data = b"a\n" + b"\x00" * 10_000 + b"b\n" + b"\x00" * 100 + b"c\n"
    want = b"a\n\n[cpinfo-viewer: 9.8 KB of NUL bytes removed]\nb\n" + b"\x00" * 100 + b"c\n"
    s = nul.Stripper()
    assert s.feed(data) + s.close() == want and s.removed == 10_000
    s = nul.Stripper()
    out = b"".join(s.feed(data[i:i + 333]) for i in range(0, len(data), 333)) + s.close()
    assert out == want


def test_counted_ignores_long_runs():
    assert nul.counted(b"x" * 10 + b"\x00" * 8192 + b"y" * 5) == 15
    assert nul.counted(b"x\x00\x00y") == 4


def _tgz(path: Path, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


def test_stored_source_keeps_the_padded_log_without_its_nuls(tmp_path):
    big = b"\x00" * (40 << 20) + TEXT                     # far over 50x the compressed archive
    a = _tgz(tmp_path / "interfaces_debug_2026-12-16T13-34.tgz", {"interfaces_debug_2026-12-16T13-34/fwm_debug.log": big})
    assert a.stat().st_size * 50 < len(big)
    d = tmp_path / "entry"
    meta = L.store(d, 1, a.name, a, Settings(data_dir=tmp_path / "data"), move=False)
    assert meta["skipped"]["binary"] == 0
    f = next((d / "attached" / "src-1" / "files").rglob("fwm_debug.log"))
    body = f.read_bytes()
    assert b"\x00" not in body and body.startswith(b"\n[cpinfo-viewer: 40.0 MB of NUL bytes removed]\n")
    assert body.endswith(TEXT)


@pytest.fixture
def lib(tmp_path):
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: xmlio.load_dir(STARTER))
    yield lb
    lb.close()


def test_a_padded_debug_archive_uploads_as_a_ready_collection(lib, tmp_path):
    big = b"\x00" * (40 << 20) + TEXT
    a = _tgz(tmp_path / "interfaces_debug_2026-12-16T13-34.tgz", {"interfaces_debug_2026-12-16T13-34/fwm_debug.log": big})
    with open(a, "rb") as f:
        e = lib.wait(lib.add_upload(a.name, f).id, 60)
    assert e.status == "ready", e.error
    names = [s.name for s in lib.index(e.id).sections()]
    assert any(n.endswith("fwm_debug.log") for n in names), names


def test_a_nul_bomb_still_stops_at_the_disk_cap(tmp_path):
    import gzip
    from cpinfo_viewer.formats import FormatError, _gunzip
    src = tmp_path / "bomb.gz"
    with gzip.open(src, "wb") as g:
        g.write(b"\x00" * (8 << 20))
    with pytest.raises(FormatError, match="fill the disk"):
        _gunzip(src, tmp_path / "out", 50, raw_cap=1 << 20)
    assert not (tmp_path / "out").exists()


def test_an_all_nul_member_is_stored_empty(tmp_path):
    src, dst = io.BytesIO(b"\x00" * 10_000), tmp_path / "out"
    with open(dst, "wb") as fo:
        nul.copy(src, fo, 4096)
    assert dst.read_bytes() == b""
