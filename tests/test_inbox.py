import time
from pathlib import Path

import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.inbox import Watcher
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


@pytest.fixture
def lib(tmp_path):
    rs = xmlio.load_dir(STARTER)
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: rs)
    yield lb
    lb.close()


def test_inbox_imports_stable_file(lib, modern_info):
    w = Watcher(lib, interval_s=0)
    (w.inbox / "case.info").write_bytes(modern_info.read_bytes())
    assert w.poll() == []          # first sighting: remember size
    imported = w.poll()            # unchanged: import
    assert len(imported) == 1
    assert not (w.inbox / "case.info").exists()
    e = lib.wait(imported[0], 30)
    assert e.status == "ready" and e.filename == "case.info"


def test_inbox_skips_growing_file(lib, modern_info):
    w = Watcher(lib, interval_s=0)
    p = w.inbox / "big.info"
    p.write_bytes(modern_info.read_bytes()[:1000])
    w.poll()
    with open(p, "ab") as f:
        f.write(b"more")
    assert w.poll() == []          # size changed: wait
    assert w.poll() != []          # now stable


def test_inbox_ignores_partial_and_hidden(lib):
    w = Watcher(lib, interval_s=0)
    (w.inbox / ".hidden.info").write_text("x")
    (w.inbox / "up.info.part").write_text("x")
    w.poll()
    assert w.poll() == []


def test_inbox_thread_runs(lib, modern_info):
    w = Watcher(lib, interval_s=0.05)
    w.start()
    try:
        (w.inbox / "t.info").write_bytes(modern_info.read_bytes())
        deadline = time.time() + 10
        while time.time() < deadline and not lib.list():
            time.sleep(0.05)
        assert lib.list()
    finally:
        w.stop()
