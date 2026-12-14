"""Synthetic log-collection archives in the real layouts (lab-checked 2026-12-14), with invented hosts and lines."""
from __future__ import annotations

import gzip
import io
import tarfile
import zipfile
from pathlib import Path

FWM = "[FWM 1234 5678]@{host}[1 Jan 10:00:0{i}] fwm line {i}\n"
CPM = "01/01/26 10:00:0{i},123  INFO coresvc.Thing [main]: cpm line {i}\n"
SYSLOG = "Jan  1 10:00:00 2026 {host} kernel: syslog line\n"


def lines(fmt: str, n: int, start: int = 0, **kw) -> bytes:
    return "".join(fmt.format(i=i % 10, **kw).replace("line", f"line{i}") for i in range(start, start + n)).encode()


def tar_bytes(members: dict[str, bytes], gz: bool = True, extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as tf:
        for name, data in members.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mtime = 1767261600            # 2026-01-01
            tf.addfile(ti, io.BytesIO(data))
        for ti in extra or ():
            tf.addfile(ti)
    return buf.getvalue()


def write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def api_data(d: Path, host="mgmt-test-1") -> Path:
    inner = tar_bytes({
        "opt/CPsuite-R82/fw1/log/cpm.elg": lines(CPM, 20, 10),
        "opt/CPsuite-R82/fw1/log/cpm.elg.1": lines(CPM, 10),
        "opt/CPsuite-R82/fw1/log/fwm.elg": lines(FWM, 5, host=host),
        "tmp/cpinfo.elg.elg": b"[MGMT]\n\tHOTFIX_R82_JUMBO_HF_MAIN\tTake:  99\n",
        "tmp/api_status.elg": b"API readiness test SUCCESSFUL\n",
        "web/conf/httpd2.conf": b"Listen 443\n",
    }, gz=False)
    return write(d / "2026.01.01_10-00-00_api_data_test.tgz",
                 tar_bytes({"2026.01.01_10-00-00_api_data_test.tar": inner}, gz=False))


def da_logs(d: Path, host="gw-test-1", prefix="GW_") -> Path:
    nested = tar_bytes({"svn/x.log": b"svn\n"})
    return write(d / f"{prefix}DA_logs_collection_2026-01-01_10-00-00.tgz", tar_bytes({
        "opt/CPInstLog/DeploymentAgent.log": b"DA started\n",
        "opt/CPInstLog/collected_da_data_2026-01-01_10-00-00.log": b"installer:installed_jumbo_take 99\n",
        "opt/CPInstLog/my_trans.tgz": nested,
        "opt/CPInstLog/CheckPackage": b"\x7fELF\x00\x00binary",
        "opt/CPInstLog/empty.log": b"",
        "opt/CPsuite-R81.20/fw1/log/fwd.elg": lines(FWM, 3, host=host),
        "var/log/messages": SYSLOG.format(host=host).encode(),
        "var/log/upgrade-export.2026.tgz": tar_bytes({"export/db.sql": b"x" * 100}),
    }))


def cpm_doctor(d: Path, host="mgmt-test-1") -> Path:
    task = tar_bytes({"cpm.elg": lines(CPM, 5, 12), "fwm.elg": lines(FWM, 2, host=host)})
    return write(d / "cpm_doctor_report2026-01-01.tar.gz", tar_bytes({
        "opt/CPrt-R82/bin/cpm_doctor_report_2026.html": b"<html><title>cpm_doctor</title></html>\n",
        "opt/CPsuite-R82/fw1/log/cpm.elg": lines(CPM, 20, 10),
        "opt/CPsuite-R82/fw1/log/fwm.elg": lines(FWM, 5, host=host),
        "opt/CPsuite-R82/fw1/log/failed_tasks/Install/Install_policy.tgz": task,
    }))


def sho_debug(d: Path, host="mgmt-test-1") -> Path:
    return write(d / "sho_debug.1Jan2026-100000.tgz", tar_bytes({
        "opt/CPSharedObjects/log/sho.elg": lines(FWM, 3, host=host),
        "opt/CPSharedObjects/log/Domain_A/sho_mgmt.elg": b"domain A\n",
        "var/log/mgmt_version.info": b"main;779\n[MGMT]\n\tHOTFIX_R82_JUMBO_HF_MAIN\tTake:  99\n",
    }))


def vsec_controller(d: Path) -> Path:
    return write(d / "cgcontroller.tgz", tar_bytes({
        "./cloud_proxy.elg": b"proxy now\n",
        "./cloud_proxy.elg.2.gz": gzip.compress(b"proxy older\n"),
        "./cpstat_vsec.txt": b"vsec status\n",
        "./vsec_controller_start.txt": b"#!/bin/sh\n",
    }))


def zipped(d: Path) -> Path:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("logs/app.log", "zip line\n")
    return write(d / "logs.zip", buf.getvalue())
