"""Synthetic CPView history DB (invented values) mimicking the real schema: epoch-second Timestamps,
enum columns declared REFERENCES cpview_ref_table(seq), a VALID table listing sample times."""
from __future__ import annotations

import gzip
import math
import sqlite3
from pathlib import Path

T0 = 1_795_729_140


def make_cpview(path: Path, samples: int = 120, step: int = 60, cpus: int = 2) -> Path:
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
    create table cpview_ref_table(seq INTEGER PRIMARY KEY, val TEXT);
    create table VALID(Timestamp INTEGER);
    create table UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE(Timestamp INTEGER, name_of_cpu INTEGER, cpu_usage INTEGER,
        cpu_usr_time INTEGER, cpu_sys_time INTEGER, cpu_idl_time INTEGER, cpu_io_wait INTEGER);
    create table UM_STAT_UM_MEMORY(Timestamp INTEGER, real_total INTEGER, real_used INTEGER, swap_used INTEGER);
    create table UM_STAT_UM_DISK_UM_DISK_TABLE(Timestamp INTEGER, disk_path INTEGER REFERENCES cpview_ref_table(seq) DEFAULT -1,
        disk_total INTEGER, disk_used INTEGER);
    create table UM_STAT_UM_SYSTEM(Timestamp INTEGER, cluster_status INTEGER REFERENCES cpview_ref_table(seq) DEFAULT -1, uptime TEXT);
    create table fw_policy(Timestamp INTEGER, last_install_time INTEGER, last_policy_name TEXT);
    create table empty_table(Timestamp INTEGER, x INTEGER);
    create table no_ts(seq INTEGER, val TEXT);
    """)
    con.executemany("insert into cpview_ref_table values (?,?)",
                    [(1, "/"), (2, "/var/log"), (3, "Active"), (4, "Standby"), (5, "OTHER")])
    for i in range(samples):
        t = T0 + i * step
        con.execute("insert into VALID values (?)", (t,))
        for cpu in range(cpus):
            u = int(20 + 15 * math.sin(i / 7 + cpu) + (60 if 40 <= i < 45 and cpu == 0 else 0))
            con.execute("insert into UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE values (?,?,?,?,?,?,?)",
                        (t, cpu, u, u // 2, u // 2, 100 - u, 0))
        con.execute("insert into UM_STAT_UM_MEMORY values (?,?,?,?)", (t, 16_000_000_000, 4_000_000_000 + i * 10_000_000, 0))
        con.execute("insert into UM_STAT_UM_DISK_UM_DISK_TABLE values (?,?,?,?)", (t, 1, 34_000_000_000, 17_000_000_000))
        con.execute("insert into UM_STAT_UM_DISK_UM_DISK_TABLE values (?,?,?,?)", (t, 2, 32_000_000_000, 6_000_000_000 + i * 1_000_000))
        con.execute("insert into UM_STAT_UM_SYSTEM values (?,?,?)", (t, 3 if i < 60 else 4, f"0 days, 00:{i:02d}:00"))
        con.execute("insert into fw_policy values (?,?,?)", (t, T0 + 30 * step if i >= 30 else None, "Standard" if i >= 30 else ""))
    con.commit()
    con.close()
    return path


def make_cpview_gz(path: Path, samples: int = 120) -> Path:
    raw = make_cpview(path.with_suffix(".raw"), samples)
    gz = path
    gz.write_bytes(gzip.compress(raw.read_bytes()))
    raw.unlink()
    return gz
