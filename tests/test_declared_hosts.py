"""A source's host comes from what it declares (collector metadata, config/active, HCP metadata, mini_cpinfo) before
log-line votes; a renamed machine's old name still maps to its entry. Made-up hosts and content."""
import json
from pathlib import Path

import pytest

from cpinfo_viewer import logsources as L
from cpinfo_viewer.config import Settings
from tests.fixtures import archives as A
from tests.test_logsources import file_sections, info_with


@pytest.fixture
def S(tmp_path):
    return Settings(data_dir=tmp_path / "data")


OLD, NEW = "gw-old-1", "gw-new-1"
MSGS = A.SYSLOG.format(host=OLD).encode()


def _arch(tmp_path: Path, name: str, files: dict[str, bytes]) -> Path:
    return A.write(tmp_path / name, A.tar_bytes(files))


def test_collector_metadata_wins_over_log_votes(tmp_path, S):
    p = _arch(tmp_path, "CK_TEST_Dec_24_2026_10_00_00_abc.tgz", {
        "cpsdc_metadata.json": json.dumps({"host_name": NEW, "type": "SGW"}).encode(),
        "var/log/messages": MSGS, "opt/CPsuite-R82/fw1/log/fwd.elg": A.lines(A.FWM, 5, host=OLD)})
    meta = L.store(tmp_path / "e", 1, p.name, p, S)
    assert meta["host"] == NEW and meta["host_detected"] == NEW


def test_config_active_hostname(tmp_path, S):
    p = _arch(tmp_path, "x.tgz", {"config/active": f"machine:hostname {NEW}\ntimezone Etc / GMT\n".encode(),
                                  "var/log/messages": MSGS})
    assert L.store(tmp_path / "e", 1, p.name, p, S)["host"] == NEW


def test_hcp_metadata_hostname_by_content_not_name(tmp_path, S):
    js = b'var dynamicContentDict = ' + json.dumps({"uid": "U", "metadata": {"management-name": OLD,
                                                    "hostname": NEW, "cluster-settings": {"enabled": False}}}).encode()
    p = _arch(tmp_path, f"hcp_report_{OLD}_24_12_26_10_00.tar.gz", {f"{OLD}.js": js, "var/log/messages": MSGS})
    assert L.store(tmp_path / "e", 1, p.name, p, S)["host"] == NEW


def test_mini_cpinfo_uname(tmp_path, S):
    p = _arch(tmp_path, "interfaces_debug_2026-12-16T13-34.tgz", {
        "interfaces_debug_2026-12-16T13-34/other_files/mini_cpinfo.txt":
            f"Product version Check Point Gaia R82\nLinux {NEW} 4.18.0 #1 SMP x86_64 GNU/Linux\n".encode(),
        "interfaces_debug_2026-12-16T13-34/session.log": b"mgmt_debug built: 2026-01-01\n"})
    assert L.store(tmp_path / "e", 1, p.name, p, S)["host"] == NEW


def test_votes_still_decide_without_a_declared_host(tmp_path, S):
    p = _arch(tmp_path, "y.tgz", {"var/log/messages": MSGS})
    assert L.store(tmp_path / "e", 1, p.name, p, S)["host"] == OLD


def test_a_renamed_machines_old_name_keeps_real_paths(tmp_path, S):
    # the cpinfo: facts say NEW, its own .elg lines and config/active disagree on the name
    info = info_with(tmp_path, {"/opt/CPsuite-R82/fw1/log/fwd.elg": A.lines(A.FWM, 5, host=OLD),
                                "/config/active": f"machine:hostname {NEW}\n".encode()})
    d = tmp_path / "e"
    L.store(d, 1, "sme.tgz", _arch(tmp_path, "sme.tgz", {"var/log/messages": MSGS}), S)   # votes OLD
    aliases: set = set()
    recs = L.apply(d, info, main_host=NEW, aliases_out=aliases)
    assert "/var/log/messages" in file_sections(info)            # not /hosts/gw-old-1/...
    assert recs[0]["host"] == OLD and aliases == {NEW, OLD}


def test_host_aliases_fact_and_case_join(tmp_path):
    from cpinfo_viewer.library import Library
    from cpinfo_viewer.rules import xmlio
    from tests.test_nulruns import STARTER
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: xmlio.load_dir(STARTER))
    try:
        a = A.da_logs(tmp_path, host="gw-a-1")
        b = _arch(tmp_path, "b.tgz", {"var/log/messages": A.SYSLOG.format(host="gw-b-1").encode()})
        with open(b, "rb") as f:
            eb = lb.wait(lb.add_upload(b.name, f, case_number="7-0000000002").id, 30)
        with open(a, "rb") as f:                          # newer: the default target unless the host matches
            ea = lb.wait(lb.add_upload(a.name, f, case_number="7-0000000001").id, 30)
        assert ea.status == "ready"
        # eb is a collection of gw-b-1; pretend it was renamed: its entry also answers to the old name
        lb.update(eb.id, case_number="7-0000000001")
        rec = lb.get(eb.id)
        rec.facts["Other hostnames"] = "gw-b-old"
        lb._save(rec)
        c = _arch(tmp_path, "c.tgz", {"var/log/messages": A.SYSLOG.format(host="gw-b-old").encode()})
        with open(c, "rb") as f:
            joined = lb.add_upload(c.name, f, case_number="7-0000000001")
        assert joined.id == eb.id
    finally:
        lb.close()
