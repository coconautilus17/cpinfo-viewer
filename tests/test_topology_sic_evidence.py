"""SIC findings weighed against dated log evidence (lab, 2026-12-10/14). sic_error_code and connection_state are only
written by SIC init/reset, so they go stale: a working object keeps old or garbage codes. Only log events dated at or
after the object's LastModified count: install_policy.elg results and cpm.elg gateway replies / state changes."""
from datetime import datetime
from pathlib import Path

from cpinfo_viewer.policy import parse_c
from cpinfo_viewer.topology import evidence as E
from cpinfo_viewer.topology.model import dn_org, from_objects
from cpinfo_viewer.topology.sic import SicContext, check

FX = Path(__file__).parent / "fixtures" / "topology"
STEM = "sandbox-lab-gaia_sicevidence_20261210"


def fx(short):
    return (FX / f"{STEM}__{short}.txt").read_text()


def install_until(stamp: str) -> str:
    """The install log as a cpinfo taken at that moment would hold it (blocks dated before stamp)."""
    out, keep = [], True
    for line in fx("installpolicy").splitlines():
        if E.DATED.match(line):
            keep = E.stamp(line) < datetime.strptime(stamp, "%d/%m/%y %H:%M:%S")
        if keep:
            out.append(line)
    return "\n".join(out) + "\n"


def run(kind="management", install=None, cpm=None, edit=None):
    text = fx("objects")
    if edit:
        text = edit(text)
    machines, links = from_objects(parse_c(text), "/x/objects_5_0.C")
    primary = next(m for m in machines if m.roles[0] == "primary_management")
    evs = list(E.events(fx("installpolicy") if install is None else install, "/x/install_policy.elg")) + \
        list(E.events(fx("cpm") if cpm is None else cpm, "/x/cpm.elg"))
    ctx = SicContext(kind=kind, this=primary.id, registry=None, session=None, cluster_state=None,
                     own_ca=dn_org(primary.sic["name"]), mds_ca=None, events=evs)
    check(machines, links, ctx)
    return {m.id: m for m in machines}


def lvl(m, n):
    return [(f["level"], f["text"]) for f in m.findings if f["check"] == n]


def test_events_parse_real_lines():
    evs = list(E.events(fx("installpolicy"), "/i")) + list(E.events(fx("cpm"), "/c"))
    got = {(e.when.strftime("%d/%m/%y %H:%M:%S"), e.name, e.kind) for e in evs}
    assert ("07/12/26 10:38:20", "lab-gw", "fail") in got        # Peer SIC Certificate has been revoked
    assert ("10/12/26 15:06:46", "lab-gw2", "ok") in got          # "(member of lab-cluster)..." is not in the name
    assert ("10/12/26 14:43:13", "lab-gw2", "other_fail") in got  # TCP connectivity failure: says nothing about SIC
    assert ("07/12/26 00:15:01", "lab-gw", "reply") in got
    assert ("10/12/26 16:12:21", "lab-secondary-mgmt", "state") in got
    revoked = next(e for e in evs if e.kind == "fail" and e.name == "lab-gw" and e.when.hour == 10 and e.when.minute == 38)
    assert "revoked" in revoked.detail and revoked.source == "/i"


def test_stale_code_with_later_success_is_note():
    m = run()["lab-gw"]                     # code 48 from Dec 7; policy installed on Dec 10 15:06
    (level, text), = lvl(m, 1)
    assert level == "note" and "48" in text and "10/12/26 15:06:46" in text
    assert m.sic["evidence"]["kind"] == "ok" and m.sic["state_source"] == "object"


def test_replies_before_last_modified_do_not_count():
    m = run(install="")["lab-gw"]           # only the Dec 4-7 00:15 replies, all before LastModified (Dec 7 10:56)
    assert [lv for lv, _ in lvl(m, 1)] == ["warn"]
    assert "evidence" not in m.sic


def test_garbage_code_after_successful_init_is_note():
    m = run()["lab-secondary-mgmt"]         # set up 16:12:20, code 1633641060, state change logged 16:12:21
    assert [lv for lv, _ in lvl(m, 1)] == ["note"]


def test_no_evidence_is_warn_not_error():
    m = run()["lab-daip"]                   # -87 / initialized; trust was pulled by the gateway, nothing logged
    assert lvl(m, 1) == [("warn", "SIC error code -87 recorded on the object (its last SIC operation; no later log "
                                  "evidence either way)")]
    assert [lv for lv, _ in lvl(m, 2)] == ["warn"]


def test_latest_sic_failure_is_error():
    # a cpinfo taken right after the revoke: lab-gw's last change before it, the revoked install the latest event
    edit = lambda t: t.replace('"Mon Dec 7 10:56:25 2026"', '"Mon Dec 7 10:30:00 2026"')   # noqa: E731
    m = run(install=install_until("07/12/26 10:40:00"), edit=edit)["lab-gw"]
    (level, text), = lvl(m, 1)
    assert level == "error" and "revoked" in text and "07/12/26 10:38:20" in text


def test_non_sic_failure_is_not_evidence():
    edit = lambda t: t.replace('"Mon Dec 7 10:56:25 2026"', '"Thu Dec 10 14:00:00 2026"')   # noqa: E731
    m = run(install=install_until("10/12/26 15:00:00"), cpm="", edit=edit)["lab-gw"]
    assert [lv for lv, _ in lvl(m, 1)] == ["warn"]     # its latest event, the 14:43 TCP failure, says nothing on SIC


def test_third_party_and_profiles_have_no_sic_findings():
    by = run()
    assert by["lab-interop"].findings == []              # gateway_plain, cp_products_installed false
    assert by["lab-lsm-profile"].findings == []          # SmartLSM profile: a template, not a machine


def test_secondary_without_sic_is_warn():
    # the lab secondary as it was before its SIC was set up: no SIC name, uninitialized
    edit = lambda t: t.replace(":sic_name (CN=cp_mgmt_lab-secondary-mgmt,O=sandbox-lab-gaia..9woj3u)", ":sic_name ()") \
        .replace(":sic_error_code (1633641060)\n\t\t\t:ipaddr (192.168.138.16)\n\t\t\t:firewall (not-installed)\n"
                 "\t\t\t:event_analyzer (false)\n\t\t\t:connection_state (communicating)",
                 ":sic_error_code (0)\n\t\t\t:ipaddr (192.168.138.16)\n\t\t\t:firewall (not-installed)\n"
                 "\t\t\t:event_analyzer (false)\n\t\t\t:connection_state (uninitialized)")   # noqa: E731
    by = run(edit=edit, cpm="")
    (level, text), = lvl(by["lab-secondary-mgmt"], 2)
    assert level == "warn" and "high availability" in text
    assert [lv for lv, _ in lvl(by["lab-logserver2"], 2)] == ["note"]     # other servers stay a note


def test_log_server_copy_findings_are_marked():
    m = run(kind="log_server")["lab-daip"]
    assert all(t.endswith("(from this log server's copy of the management database)")
               for _, t in lvl(m, 1) + lvl(m, 2))


def test_warning_names_the_last_time_sic_worked_before_the_object_changed():
    m = run(install="")["lab-gw"]           # replies on Dec 4-7 00:15, all before LastModified (Dec 7 10:56)
    (level, text), = lvl(m, 1)
    assert level == "warn" and "last worked" in text and "07/12/26 00:15:01" in text
