"""cpdata_collector (Support Data Collector) archives: recognised, typed by the machine's own files, charted.
All data made up."""
import io
import json
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from test_machine import reg  # noqa: E402

from cpinfo_viewer import history, logsources, machine
from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings

TZ = ZoneInfo("Asia/Jerusalem")


def ts(y, mo, d, h, mi, s=0):
    return int(datetime(y, mo, d, h, mi, s, tzinfo=TZ).timestamp())


def tar(members: dict[str, bytes], gz=True, prefix="./") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as t:
        for name, data in members.items():
            ti = tarfile.TarInfo(prefix + name)
            ti.size, ti.mtime = len(data), 1797000000
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def meta(host="gw-test-1", typ="SGW", cks=("ABCDEF012345",), maker="QEMU", product="Standard PC (i440FX + PIIX, 1996)"):
    d = {"date": "Dec 23 2026 22:36:39", "host_name": host, "manufacturer": maker, "product_name": product, "type": typ}
    if len(cks) == 1:
        d["ck_number"] = cks[0]
    else:
        d.update({f"ck_number {i}": ck for i, ck in enumerate(cks, 1)})
    return json.dumps(d, indent=3).encode()


SKIPPED = b"""Skipped Files By Check Point Support Data Collector

Dec 23 2026 22:36:39
Last Modification Day Option = 7 Days
Max File Size Option = 100.00MB

VS 0:
 * Skipped files due to last modification time older than required limit:
   - /var/log/sa/sar06 -                                         Dec 06 2026 23:53:01
   - /var/log/sa/sar05 -                                         Dec 05 2026 23:53:01
 * Skipped files due to size bigger than required limit:
   - /var/log/huge.log -                                         Dec 22 2026 10:00:00
"""

SAR = b"""Linux 4.18.0-test (gw-test-1) \t2026-12-22 \t_x86_64_\t(2 CPU)

00:00:01        CPU     %usr    %nice     %sys  %iowait    %steal      %irq     %soft    %guest    %idle
00:10:01        all     10.00     0.00     5.00     1.00     0.00      0.00     0.00      0.00    84.00
00:20:01        all     11.00     0.00     5.00     1.00     0.00      0.00     0.00      0.00    83.00
"""

SPIKES = (b"spike_start_time,spike_type,cpu_core_or_thread_id,thread_name,spike_duration_sec,initial_cpu_usage,"
          b"average_cpu_usage,perf_taken,perf_top_funcs\n"
          + f"{ts(2026, 12, 22, 9, 0)},cpu,3,fw_worker_3,12,95,81,1,func_a;func_b\n".encode()
          + f"{ts(2026, 12, 22, 9, 30)},thread,4012,cpd,5,70,66,0,\n".encode())


def hcp_report() -> bytes:
    sample = {"metadata": {"hostname": "gw-test-1"}, "members": [{
        "metadata": {"hostname": "gw-test-1"},
        "charts": {"products": {
            "memory": {"sections": {"ram-usage": {"charts": {"os-(mb)": {"name": "OS (MB)", "traces": {
                "Used": {"timestamps": ["Tue Dec 22 10:00:00 2026", -60, -60], "labels": [5000, 10, -4]}}}}}}},
            "boot-time": {"sections": {"boot-time": {"charts": {"boot-time-profiling": {"name": "Boot Time Profiling",
                "traces": {"steps": {"timestamps": [0.1, 0.2], "labels": [0, 1]}}}}}}}}},
        "wts": {"items": [{"start": "Dec 22 09:45:00 2026", "content": "SecureXL state", "title": "enabled"}]},
        "tests-results": []}]}
    js = b"var dynamicContentDict = " + json.dumps(sample).encode() + b";\n"
    return tar({"index.html": b"<html></html>", "results/sample.js": js}, prefix="")


def collector(typ_registry: str, cphaprob=b"HA module not started.\n", **kw) -> bytes:
    return tar({
        "cpsdc_metadata.json": meta(**kw), "cpsdc_skipped_items.txt": SKIPPED,
        "config/active": b"hostname gw-test-1\ntimezone Asia/Jerusalem\n",
        "commands/cphaprob_stat": cphaprob, "commands/uptime": b" 22:36:39 up 3 days\n",
        "opt/CPshrd-R82/registry/HKLM_registry.data": typ_registry.encode(),
        "opt/CPshrd-R82/log/cpwd.elg": b"[cpWatchDog 1 2]@gw-test-1[22 Dec 10:00:00] [ERROR] Process FWD terminated\n",
        "opt/CPrt-R82/log/rtdb.elg": b"[rtdb 1 2]@gw-test-1[22 Dec 10:00:00] started\n",      # would look like smecollect
        "var/log/sa/sar22": SAR,
        "var/log/spike_detective/spike_detective.csv": SPIKES,
        "var/log/hcp/last/hcp_report_gw-test-1_22_12_26_10_00.tar.gz": hcp_report(),
    })


# ---------------------------------------------------------------- recognising the archive
@pytest.mark.parametrize("name", ["CK_PNP_BLADE_URLF:V1:trial_Dec_23_2026_22_36_39_820030.tgz",
                                  "CK_ABCDEF012345_Dec_23_2026_22_36_39_a1b2c3.tgz", "renamed by the browser.tgz"])
def test_detected_by_its_metadata_member_whatever_the_name(tmp_path, name):
    p = tmp_path / "a.tgz"
    p.write_bytes(collector(reg(firewall=1, management=0)))
    assert logsources.detect(name, logsources.member_names(p)).id == "cpsdc"


def test_maestro_variant_is_its_own_kind(tmp_path):
    p = tmp_path / "sp.tar.gz"
    p.write_bytes(tar({"cpdata_collector_sp/SGM_1_01/cpsdc_metadata.json": meta(),
                       "cpdata_collector_sp/SGM_1_01/var/log/sa/sar22": SAR}, prefix=""))
    assert logsources.detect("cpdata_collector_sp_23_12_2026_22_36_39.tar.gz", logsources.member_names(p)).id == "cpsdc_sp"


# ---------------------------------------------------------------- facts
def _facts(tmp_path, data: bytes, name="CK_X_Dec_23_2026_22_36_39_a1.tgz") -> dict:
    p = tmp_path / name
    p.write_bytes(data)
    s = Settings(data_dir=tmp_path / "d", defaults_dir=None)
    return logsources.store(tmp_path / "e", 1, name, p, s)["facts"]


def test_type_comes_from_the_machine_not_the_metadata_type_field(tmp_path):
    f = _facts(tmp_path, collector(reg(management=1, firewall=0, primary=1), host="mgmt-test-1", typ="SGW"))
    assert f["Type"] == "Management (cpdata_collector)" and f["Hostname"] == "mgmt-test-1"
    assert f["Platform"] == "VM · KVM" and f["Date"] == "2026-12-23 22:36:39"


def test_gateway_cluster_member_and_appliance_platform(tmp_path):
    cl = (b"\nCluster Mode:   High Availability (Active Up) with IGMP Membership\n\n"
          b"ID         Unique Address  Assigned Load   State          Name\n\n"
          b"1 (local)  192.0.2.1       100%            ACTIVE         gw-test-1\n"
          b"2          192.0.2.2       0%              STANDBY        gw-test-2\n")
    f = _facts(tmp_path, collector(reg(management=0, firewall=1), cphaprob=cl, maker="CheckPoint", product="6200 Plus"))
    assert f["Type"].startswith("Cluster member") and f["Type"].endswith("(cpdata_collector)")
    assert f["Platform"].startswith("Appliance")


def test_ck_numbers_and_what_the_collector_left_out(tmp_path):
    f = _facts(tmp_path, collector(reg(firewall=1, management=0), cks=("CK111", "CK222")))
    assert f["CK"] == "CK111, CK222"
    assert f["Not collected"] == "3 files (limits: last 7 days, files under 100.00MB)"


def test_unknown_machine_is_never_assumed_a_gateway(tmp_path):
    f = _facts(tmp_path, collector("", typ="SGW"))
    assert f["Type"] == "Support Data Collector (cpdata_collector)"


def test_collector_date_reads_as_the_capture_time():
    assert machine.captured("2026-12-23 22:36:39") == datetime(2026, 12, 23, 22, 36, 39)


# ---------------------------------------------------------------- converters
def test_spikes_become_scatter_points():
    out = history.Out()
    history.spikes(SPIKES.decode().splitlines(), history.Ctx(TZ, datetime(2026, 12, 23).date(), "x"), out)
    rows = out.tables["spike_events"]["rows"]
    assert [(r["Timestamp"], r["process"], r["duration_sec"], r["avg_cpu"], r["kind"]) for r in rows] == [
        (ts(2026, 12, 22, 9, 0), "fw_worker_3", 12.0, 81.0, "cpu"), (ts(2026, 12, 22, 9, 30), "cpd", 5.0, 66.0, "thread")]


def test_hcp_charts_decode_deltas_skip_boot_time_and_keep_the_timeline():
    out = history.Out()
    js = [ln for m in tarfile.open(fileobj=io.BytesIO(hcp_report())) if m.name.endswith("sample.js")
          for ln in tarfile.open(fileobj=io.BytesIO(hcp_report())).extractfile(m).read().decode().splitlines()]
    history.hcp_charts(js, history.Ctx(TZ, datetime(2026, 12, 23).date(), "x/results/sample.js"), out)
    rows = out.tables["hcp_memory_ram_usage"]["rows"]
    assert [(r["Timestamp"], r["trace"], r["value"]) for r in rows] == [
        (ts(2026, 12, 22, 10, 0), "Used", 5000.0), (ts(2026, 12, 22, 9, 59), "Used", 5010.0), (ts(2026, 12, 22, 9, 58), "Used", 5006.0)]
    assert not any("boot" in t for t in out.tables)
    ev = out.tables["events"]["rows"][0]
    assert (ev["Timestamp"], ev["source"], ev["kind"]) == (ts(2026, 12, 22, 9, 45), "hcp", "SecureXL state")


# ---------------------------------------------------------------- end to end
def _wait(c, eid):
    for _ in range(600):
        e = c.get(f"/api/entries/{eid}").json()
        if e["status"] in ("ready", "failed") and e["search_status"] in ("ready", "failed", "n/a"):
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def test_collector_upload_is_charted(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))) as c:
        r = c.post("/api/entries", params={"filename": "CK_PNP_BLADE_URLF:V1:trial_Dec_23_2026_22_36_39_820030.tgz"},
                   content=collector(reg(firewall=1, management=0)))
        e = _wait(c, r.json()["id"])
        assert e["status"] == "ready", e.get("error")
        assert e["facts"]["Type"] == "Gateway (cpdata_collector)" and e["facts"]["Timezone"] == "Asia/Jerusalem"
        sch = c.get(f"/api/entries/{e['id']}/cpview/schema", params={"source": history.DB_NAME}).json()
        assert {"sar_cpu", "spike_events", "hcp_memory_ram_usage", "events"} <= {t["name"] for t in sch["tables"]}
        ov = c.get(f"/api/entries/{e['id']}/cpview", params={"source": history.DB_NAME}).json()
        names = {s["name"] for cat in ov["presets"] for s in cat["series"]}
        assert {"Spike duration (s) per process", "CPU busy % per core", "Health check: OS memory (MB)"} <= names


def test_maestro_collector_gets_one_history_per_sgm(tmp_path):
    def sgm(n):
        return {f"cpdata_collector_sp/SGM_1_0{n}/cpsdc_metadata.json": meta(host=f"sgm-test-1_0{n}"),
                f"cpdata_collector_sp/SGM_1_0{n}/config/active": b"timezone Asia/Jerusalem\n",
                f"cpdata_collector_sp/SGM_1_0{n}/var/log/sa/sar22": SAR.replace(b"84.00", f"8{n}.00".encode())}
    data = tar({**sgm(1), **sgm(2)}, prefix="")
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))) as c:
        e = _wait(c, c.post("/api/entries", params={"filename": "cpdata_collector_sp_23_12_2026_22_36_39.tar.gz"},
                            content=data).json()["id"])
        assert e["status"] == "ready", e.get("error")
        assert e["cpview"] == ["history_SGM_1_01.cpview.db", "history_SGM_1_02.cpview.db"]
        assert e["facts"]["Type"].startswith("Maestro") and e["facts"]["SGMs"] == "2"
        sch = c.get(f"/api/entries/{e['id']}/cpview/schema", params={"source": "history_SGM_1_02.cpview.db"}).json()
        assert "sar_cpu" in {t["name"] for t in sch["tables"]}
