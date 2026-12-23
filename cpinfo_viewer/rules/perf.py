"""Thresholds for the Performance tab (perf.py): one place to tune when a row turns warn or bad."""

F2F_WARN, F2F_BAD = 50, 80                 # % of packets that go through the firewall path (fwaccel stats -s)
F2F_MIN_PACKETS = 10_000                   # fewer packets counted: too little traffic to judge (info)
COREXL_WARN = 80                           # % utilisation of the busiest CoreXL instance (fw ctl multik utilize)
CONN_WARN, CONN_BAD = 80, 90               # % of the concurrent connections limit (fw ctl pstat)
LICENSE_SOON_DAYS = 30                     # a license expiring within this many days of the capture: warn
