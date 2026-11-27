import threading

from cpinfo_viewer.retention import Janitor


class FakeLib:
    def __init__(self, fail_first=False):
        self.calls = 0
        self.fail_first = fail_first
        self.ran = threading.Event()

    def purge_expired(self):
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise RuntimeError("disk hiccup")
        self.ran.set()
        return []


def test_janitor_runs_at_startup_and_survives_errors():
    lib = FakeLib(fail_first=True)
    j = Janitor(lib, interval_s=0.05)
    j.start()
    assert lib.ran.wait(2)          # the first pass failed, the next one ran
    j.stop()
    assert lib.calls >= 2
