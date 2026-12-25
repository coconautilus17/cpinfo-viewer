"""Management debug archives: the Go mgmt_debug (<feature>_debug_<stamp>.tgz) and the bash mgmt_debug.sh
(mgmt<dd-mm-yyyy-HH-MM-SS>.tar.gz). Made-up content in the real layouts."""
from pathlib import Path

import pytest

from cpinfo_viewer import logsources as L
from cpinfo_viewer.config import Settings
from tests.fixtures import archives as A
from tests.test_logsources import file_sections, info_with

D = "login_debug_2026-12-24T20-32"
FW = "/opt/CPsuite-R82.10/fw1"
SESSION = f"""mgmt_debug built: 2026-03-12 14:50:55 IST, Go version: 1.23.2_x64-amd64

2026-12-24 20:32:40 DEBUG  created session file {FW}/log/mgmt_debug/login/{D}/session.log
2026-12-24 20:32:40 DEBUG  tailing file {FW}/log/cpm.elg
2026-12-24 20:32:40 DEBUG  tempDebugDir: '{FW}/log/mgmt_debug/login/{D}', basename: 'cpm.elg', trimmedname: 'cpm', debugname: 'cpm_debug.log'
2026-12-24 20:32:40 DEBUG  tailing file {FW}/log/fwm.elg
2026-12-24 20:32:40 DEBUG  tempDebugDir: '{FW}/log/mgmt_debug/login/{D}', basename: 'fwm.elg', trimmedname: 'fwm', debugname: 'fwm_debug.log'
2026-12-24 20:33:05  INFO  login debug is on
2026-12-24 20:35:05  INFO  login debug is off
2026-12-24 20:35:35  INFO  creating tgz
"""
MINI = """*********************** (clish -c "show version all") ***********************
Product version Check Point Gaia R82.10
OS build 467

*********************** (uname -a) ***********************
Linux mgmt-test-1 5.14.0 #1 SMP x86_64 GNU/Linux

*********************** (cpinfo -y all) ***********************
	HOTFIX_R82_10_JUMBO_HF_MAIN	Take:  50
"""
FWM = "[FWM 15582 4004827840]@mgmt-test-1[24 Dec 20:33:05] Starting debug output\n"


@pytest.fixture
def S(tmp_path):
    return Settings(data_dir=tmp_path / "data")


def go_archive(tmp_path: Path, name: str = f"{D}.tgz") -> Path:
    return A.write(tmp_path / name, A.tar_bytes({
        f"{D}/session.log": SESSION.encode(), f"{D}/other_files/mini_cpinfo.txt": MINI.encode(),
        f"{D}/other_files/serverSettings.props": b"a=b\n", f"{D}/fwm_debug.log": FWM.encode() * 20,
        f"{D}/cpm_debug.log": b"24/12/26 20:32:41,111  INFO management.cpm.Cpm [61854] [main]: started\n" * 20}))


def test_go_layout_kind_facts_and_paths(tmp_path, S):
    meta = L.store(tmp_path / "e", 1, f"{D}.tgz", go_archive(tmp_path), S)
    assert meta["kind"] == "mgmt_debug" and meta["host"] == "mgmt-test-1"
    f = meta["facts"]
    assert f["Type"] == "Management debug (login)" and f["Version"] == "R82.10" and f["Jumbo take"] == "50"
    assert f["Date"] == "2026-12-24 20:32:40" and f["Debug window"] == "2026-12-24 20:32:40 to 20:35:35"
    info = info_with(tmp_path, {})
    L.apply(tmp_path / "e", info, main_host="mgmt-test-1")
    secs = file_sections(info)
    assert f"{FW}/log/fwm.elg (debug 2026-12-24 20:32)" in secs           # the real log it tails, its own section
    assert f"{FW}/log/cpm.elg (debug 2026-12-24 20:32)" in secs
    assert "/Management debug (login, 2026-12-24 20:32)/session.log" in secs
    assert "/Management debug (login, 2026-12-24 20:32)/other_files/mini_cpinfo.txt" in secs


def test_detected_by_members_whatever_the_name(tmp_path, S):
    assert L.store(tmp_path / "e", 1, "renamed.tgz", go_archive(tmp_path, "renamed.tgz"), S)["kind"] == "mgmt_debug"


def test_debug_tails_feed_history_like_the_real_logs():
    from cpinfo_viewer import history
    names = [f"{FW}/log/fwm.elg (debug 2026-12-24 20:32)", f"{FW}/log/postgres.elg (debug 2026-12-24 20:32)",
             f"{FW}/log/cpm.elg (debug 2026-12-24 20:32)"]
    for n in names:
        assert any(rx.search(n) for rx, _ in history.CONVERTERS), n


def test_bash_mgmt_debug_sh_archive(tmp_path, S):
    p = A.write(tmp_path / "mgmt24-12-2026-19-51-39.tar.gz", A.tar_bytes({
        "opt/CPsuite-R82/fw1/log/fwm.elg": FWM.encode() * 5, "opt/CPsuite-R82/fw1/log/cpm.elg.1": b"x\n"}))
    meta = L.store(tmp_path / "e", 1, p.name, p, S)
    assert meta["kind"] == "mgmt_debug_sh" and meta["facts"]["Type"] == "Management debug (mgmt_debug.sh)"
    assert meta["facts"]["Date"] == "2026-12-24 19:51:39" and meta["facts"]["Version"] == "R82"
