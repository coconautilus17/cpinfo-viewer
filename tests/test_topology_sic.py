"""SIC checks 1-7 (spec numbering) against the lab fixtures, including the deliberately broken captures."""
from pathlib import Path

from cpinfo_viewer.policy import parse_c
from cpinfo_viewer.topology import sources as S
from cpinfo_viewer.topology.model import Link, Machine, dn_org, from_objects
from cpinfo_viewer.topology.sic import SicContext, check, same_dn

FX = Path(__file__).parent / "fixtures" / "topology"
MGMT, MGMT_BAD = "sandbox-lab-gaia_topo_20261207_1050", "sandbox-lab-gaia_sicbroken_20261207"
GW2, GW2_BAD = "lab-gw2_topo_20261207_1050", "lab-gw2_sicbroken_20261207"
GW = "lab-gw_topo_20261207_1050"
DOM = "lab-mds_DomainA_Server_topo_20261207"


def fx(stem, short):
    return (FX / f"{stem}__{short}.txt").read_text()


def run(stem, kind, this=None, registry=True, ica=False, cluster=False, mds_ca=None, edit=None, extra=()):
    text = fx(stem, "objects")
    if edit:
        text = edit(text)
    machines, links = from_objects(parse_c(text), "/x/objects.C")
    machines += list(extra)
    primary = next((m for m in machines if m.roles[0] == "primary_management"), None)
    ctx = SicContext(kind=kind, this=this,
                     registry=S.registry_sic(fx(stem, "registry")) if registry else None,
                     session=[r["dn"] for r in S.session_cache(fx(stem, "icarecords")) if r["owner"] is None] if ica else None,
                     cluster_state=cluster if isinstance(cluster, dict) else (S.cphaprob_state(fx(stem, "cphaprob")) if cluster else None),
                     own_ca=dn_org(primary.sic["name"]) if primary else None, mds_ca=mds_ca,
                     sources={"registry": "/r", "session": "/l", "cphaprob": "/c"})
    added = check(machines, links, ctx)
    by = {m.id: m for m in machines + added}
    return by, added


def checks(m, n=None):
    return [f for f in m.findings if n is None or f["check"] == n]


def test_error_code():
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia")
    f = checks(m["lab-gw"], 1)
    # a code alone is the last SIC operation's result, often stale: a warning (evidence tests: test_topology_sic_evidence)
    assert len(f) == 1 and f[0]["level"] == "warn" and "48" in f[0]["text"] and f[0]["source"] == "/x/objects.C"
    d, _ = run(DOM, "domain", registry=False, mds_ca="lab-mds..2ysg3a")
    assert checks(d["Domain_A_LogServer"], 1)[0]["level"] == "warn"


def test_uninitialized_is_note():
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia")
    f = m["lab-logserver2"].findings
    assert len(f) == 1 and f[0]["level"] == "note" and f[0]["check"] == 2 and f[0]["text"] == "SIC not set up"
    f = m["lab-secondary-mgmt"].findings              # a secondary management without SIC breaks HA: a warning
    assert len(f) == 1 and f[0]["level"] == "warn" and f[0]["check"] == 2
    assert not m["lab-cluster"].findings                     # a cluster object has no SIC of its own


def test_empty_sic_name():
    edit = lambda t: t.replace(":sic_name (CN=lab-gw2,O=sandbox-lab-gaia..9woj3u)", ":sic_name ()")   # noqa: E731
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia", edit=edit)
    assert [f["level"] for f in checks(m["lab-gw2"], 3)] == ["error"]


def test_wrong_ca():
    edit = lambda t: t.replace("CN=lab-logserver,O=sandbox-lab-gaia..9woj3u", "CN=lab-logserver,O=other-ca..x1")  # noqa: E731
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia", edit=edit)
    assert [f["level"] for f in checks(m["lab-logserver"], 4)] == ["error"]
    d, _ = run(DOM, "domain", registry=False, mds_ca="lab-mds..2ysg3a")
    assert not checks(d["lab-sme"], 4)                        # global server signed by the MDS CA


def test_registry_mismatch():
    m, _ = run(GW2_BAD, "gateway", this="lab-gw2")
    f = checks(m["lab-gw2"], 5)
    assert len(f) == 1 and f[0]["level"] == "error"
    assert "CN=lab-gw2-old,O=sandbox-lab-gaia..9woj3u" in f[0]["text"] and "CN=lab-gw2,O=sandbox-lab-gaia..9woj3u" in f[0]["text"]
    assert f[0]["source"] == "/r" and m["lab-gw2"].sic["registry"] == "CN=lab-gw2-old,O=sandbox-lab-gaia..9woj3u"
    ok, _ = run(GW2, "gateway", this="lab-gw2")
    assert not checks(ok["lab-gw2"], 5)


def test_ica_record_mismatch():
    m, _ = run(MGMT_BAD, "management", this="sandbox-lab-gaia", ica=True)
    f = checks(m["lab-gw"], 5)
    assert len(f) == 1 and f[0]["level"] == "warn" and "CN=lab-gw-stale" in f[0]["text"]   # a cache: warn
    ok, _ = run(MGMT, "management", this="sandbox-lab-gaia", ica=True)
    assert not [x for mm in ok.values() for x in checks(mm, 5)]
    assert ok["lab-gw"].sic["session_cert"] == "CN=lab-gw,O=sandbox-lab-gaia..9woj3u"
    assert not checks(ok["Tufin_SecureTrack"], 5)            # never pulled its certificate: no record expected


def test_names_match_case_insensitive():
    assert same_dn("cn=cp_mgmt,o=Lab..x", " CN=CP_MGMT,O=lab..X ")
    edit = lambda t: t.replace("cn=cp_mgmt,o=sandbox-lab-gaia..9woj3u", "CN=CP_MGMT,O=sandbox-lab-gaia..9woj3u")  # noqa: E731
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia", edit=edit)
    assert not checks(m["sandbox-lab-gaia"], 5)


def test_ica_dn_mismatch():
    m, _ = run(GW2, "gateway", this="lab-gw2")
    assert not checks(m["lab-gw2"], 5)
    reg = S.registry_sic(fx(GW2, "registry"))
    reg["ica_dn"] = "O=someone-else..zz"
    machines, links = from_objects(parse_c(fx(GW2, "objects")), "/x")
    check(machines, links, SicContext(kind="gateway", this="lab-gw2", registry=reg, session=None, cluster_state=None,
                                      own_ca="sandbox-lab-gaia..9woj3u", mds_ca=None, sources={"registry": "/r"}))
    gw2 = next(x for x in machines if x.id == "lab-gw2")
    assert [f["level"] for f in checks(gw2, 5)] == ["error"]


def test_missing_target_finding():
    ghost = [Link("lab-gw", "ghost-log", "logs", "/x/objects.C")]
    machines, links = from_objects(parse_c(fx(GW, "objects")), "/x/objects.C")
    added = check(machines, links + ghost, SicContext(kind="gateway", this=None, registry=None, session=None,
                                                    cluster_state=None, own_ca=None, mds_ca=None, sources={}))
    assert [(a.id, a.missing, a.tier) for a in added] == [("ghost-log", True, "servers")]
    gw = next(x for x in machines if x.id == "lab-gw")
    f = checks(gw, 6)
    assert len(f) == 1 and f[0]["level"] == "warn" and "ghost-log" in f[0]["text"]


def test_cluster_state_mismatch():
    m, _ = run(GW, "gateway", this="lab-gw", cluster=True)
    assert not checks(m["lab-cluster"], 7)
    assert m["lab-gw"].state == "STANDBY" and m["lab-gw2"].state == "ACTIVE"
    st = S.cphaprob_state(fx(GW, "cphaprob"))
    st["members"] = [x for x in st["members"] if x["name"] != "lab-gw2"]
    m, _ = run(GW, "gateway", this="lab-gw", cluster=st)
    assert [f["level"] for f in checks(m["lab-cluster"], 7)] == ["warn"]
    m, _ = run(GW, "gateway", this="lab-gw", cluster={"clustered": False})
    assert [f["level"] for f in checks(m["lab-cluster"], 7)] == ["warn"]


def test_clean_topo_has_no_errors():
    m, _ = run(MGMT, "management", this="sandbox-lab-gaia", ica=True)
    errors = [(mid, f["check"]) for mid, mm in m.items() for f in mm.findings if f["level"] == "error"]
    assert errors == []


EV = "sandbox-lab-gaia_sicevidence_20261210"


def _ev_run(session=None, rename=None):
    from cpinfo_viewer.topology import evidence as E
    machines, links = from_objects(parse_c(fx(EV, "objects")), "/x/objects_5_0.C")
    primary = next(m for m in machines if m.roles[0] == "primary_management")
    evs = list(E.events(fx(EV, "installpolicy"), "/i")) + list(E.events(fx(EV, "cpm"), "/c"))
    if rename:
        evs = [E.Event(e.when, rename(e.name), e.kind, e.detail, e.source) for e in evs]
    check(machines, links, SicContext(kind="management", this=primary.id, registry=None, session=session,
                                      cluster_state=None, own_ca=dn_org(primary.sic["name"]), mds_ca=None, events=evs,
                                      sources={"session": "/l"}))
    return {m.id: m for m in machines}


def test_session_cache_gap_is_not_a_warning_when_the_logs_show_sic_working():
    m = _ev_run(session=[])                  # nothing cached at all
    assert m["lab-gw"].sic["evidence"]["kind"] == "ok"
    assert not checks(m["lab-gw"], 5)        # a successful install after the object changed outweighs a cache gap


def test_log_evidence_matches_object_names_case_insensitively():
    m = _ev_run(rename=str.upper)            # the logs spell the names in another case
    assert [f["level"] for f in checks(m["lab-gw"], 1)] == ["note"]


def test_cluster_member_names_compare_case_insensitively():
    st = S.cphaprob_state(fx(GW, "cphaprob"))
    for x in st["members"]:
        x["name"] = x["name"].upper()
    m, _ = run(GW, "gateway", this="lab-gw", cluster=st)
    assert not checks(m["lab-cluster"], 7)
    assert m["lab-gw"].state == "STANDBY" and m["lab-gw2"].state == "ACTIVE"
