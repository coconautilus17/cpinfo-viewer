import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))
    with TestClient(app) as c:
        yield c


def _upload(client, path: Path, **params):
    r = client.post("/api/entries", params={"filename": path.name, **params}, content=path.read_bytes())
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    for _ in range(600):
        e = client.get(f"/api/entries/{eid}").json()
        # browsable after phase 1; wait for the search phase too so tests can search right away
        if e["status"] == "failed" or (e["status"] == "ready" and e["search_status"] in ("ready", "failed", "n/a")):
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def _sid(client, eid, name):
    def walk(nodes):
        for n in nodes:
            if n.get("path", n["name"]) == name and n["id"] is not None:
                return n["id"]
            r = walk(n["children"])
            if r is not None:
                return r
    return walk(client.get(f"/api/entries/{eid}/tree").json())


def test_health(client):
    from cpinfo_viewer.app import _app_version
    assert client.get("/api/health").json() == {"ok": True, "builtin": "starter", "storage": [], "incidents": [],
                                                "version": _app_version()}


def test_index_html_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>cpinfo-owl</title>" in r.text
    assert 'href="/favicon.ico"' in r.text and 'href="/icon.svg"' in r.text


def test_icons_served(client):
    assert client.get("/favicon.ico").content[:4] == b"\x00\x00\x01\x00"
    assert client.get("/icon.svg").text.lstrip().startswith("<svg")


def test_upload_then_tree_lines_search(client, modern_gz):
    e = _upload(client, modern_gz, nickname="lab", case_number="6-0001")
    assert e["status"] == "ready" and e["facts"]["Version"] == "R82" and e["nickname"] == "lab"
    sid = _sid(client, e["id"], "FireWall-1 Version Information")
    r = client.get(f"/api/entries/{e['id']}/sections/{sid}/lines", params={"start": 4, "count": 1}).json()
    assert r["lines"] == ["This is Check Point's software version R82 - Build 777"] and r["total"] >= 4
    hits = client.get(f"/api/entries/{e['id']}/search", params={"q": "licyser", "mode": "contains"}).json()
    assert len(hits["hits"]) == 1 and hits["hits"][0]["line"] >= 1
    assert client.get("/api/entries", params={"q": "6-0001"}).json()[0]["id"] == e["id"]
    assert client.get(f"/api/entries/{e['id']}/original").content == modern_gz.read_bytes()


def test_patch_and_delete(client, modern_info):
    e = _upload(client, modern_info)
    r = client.patch(f"/api/entries/{e['id']}", json={"nickname": "renamed", "case_number": "6-02"})
    assert r.json()["nickname"] == "renamed"
    assert client.delete(f"/api/entries/{e['id']}").status_code == 204
    assert client.get(f"/api/entries/{e['id']}").status_code == 404


def test_general_info_and_categories_with_profile(client, modern_info):
    e = _upload(client, modern_info)
    gi = client.get(f"/api/entries/{e['id']}/general-info").json()
    assert dict(gi["Device"])["Version"] == "R82 - Build 777"
    client.post("/api/profiles", json={"name": "alice"})
    cat = {"name": "Mine", "members": [{"name": "uptime", "regex": False}], "auto": None}
    assert client.put("/api/profiles/alice", json={"categories": [cat]}).status_code == 200
    cats = client.get(f"/api/entries/{e['id']}/categories", params={"profile": "alice"}).json()
    assert cats["Mine"] == [_sid(client, e["id"], "uptime")]
    assert "Mine" not in client.get(f"/api/entries/{e['id']}/categories").json()
    prev = client.post(f"/api/entries/{e['id']}/categories/preview",
                       json={"name": "x", "members": [], "auto": {"keywords": ["vpnd"]}}).json()
    sid = _sid(client, e["id"], "/opt/CPsuite-R82/fw1/log/vpnd.elg")
    assert prev["ids"] == [sid] and prev["why"][str(sid)] == "name: vpnd"


def test_search_in_category(client, modern_info):
    e = _upload(client, modern_info)
    hits = client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw", "category": "VPN"}).json()
    assert {h["section_id"] for h in hits["hits"]} == {_sid(client, e["id"], "/opt/CPsuite-R82/fw1/log/vpnd.elg")}


def test_table_and_viewer(client, modern_info):
    e = _upload(client, modern_info)
    sid = _sid(client, e["id"], "netstat -nap")
    t = client.get(f"/api/entries/{e['id']}/sections/{sid}/table").json()
    table = [b for b in t["blocks"] if b["kind"] == "table"][0]
    assert len(table["headers"]) == 7
    uue = _sid(client, e["id"], "/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE")
    assert client.get(f"/api/entries/{e['id']}/sections/{uue}/viewer").json()["viewer"] == "Sqlite Viewer"


def test_export_original_and_edited(client, modern_info):
    e = _upload(client, modern_info)
    sid = _sid(client, e["id"], "hostname")
    r = client.get(f"/api/entries/{e['id']}/sections/{sid}/export")
    assert "synthetic-gw" in r.text and "attachment" in r.headers["content-disposition"]
    r = client.post(f"/api/entries/{e['id']}/sections/{sid}/export", content="edited text")
    assert r.text == "edited text"


def test_profile_crud_and_readonly_default(client):
    assert client.put("/api/profiles/default", json={}).status_code == 403
    assert client.post("/api/profiles", json={"name": "a b"}).status_code == 400
    assert client.post("/api/profiles", json={"name": "ziv"}).status_code == 201
    assert [p["name"] for p in client.get("/api/profiles").json()] == ["global", "default", "ziv"]
    client.put("/api/profiles/ziv", json={"categories": [{"name": "A", "members": []}]})
    client.put("/api/profiles/ziv", json={"categories": [{"name": "B", "members": []}]})
    assert [h["version"] for h in client.get("/api/profiles/ziv/history").json()] == [2, 1]
    client.post("/api/profiles/ziv/restore/1")
    assert client.get("/api/profiles/ziv").json()["overrides"]["categories"][0]["name"] == "A"
    z = client.get("/api/profiles/ziv/export")
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["Categories.user.xml"]
    client.post("/api/profiles", json={"name": "imp"})
    files = {n: zipfile.ZipFile(io.BytesIO(z.content)).read(n).decode() for n in ["Categories.user.xml"]}
    assert client.post("/api/profiles/imp/import", json={"files": files}).status_code == 200
    assert client.patch("/api/profiles/imp", json={"name": "imp2"}).status_code == 200
    assert client.delete("/api/profiles/imp2").status_code == 204


def test_bad_regex_profile_save_400(client):
    client.post("/api/profiles", json={"name": "t"})
    r = client.put("/api/profiles/t", json={"categories": [{"name": "Bad", "members": [{"name": "([", "regex": True}]}]})
    assert r.status_code == 400 and "([" in r.json()["error"]


def test_sqlite_query_endpoint(client, modern_info):
    e = _upload(client, modern_info)
    sid = _sid(client, e["id"], "/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE")
    st = client.get(f"/api/entries/{e['id']}/sections/{sid}/sqlite/structure").json()
    assert st["tables"][0]["name"] == "t"
    q = client.post(f"/api/entries/{e['id']}/sections/{sid}/sqlite/query", json={"sql": "select count(*) from t"})
    assert q.json()["rows"] == [[3]]
    bad = client.post(f"/api/entries/{e['id']}/sections/{sid}/sqlite/query", json={"sql": "drop table t"})
    assert bad.status_code == 400
    assert client.get(f"/api/entries/{e['id']}/sections/{sid}/download").content.startswith(b"SQLite format 3")


def test_lines_count_capped(client, modern_info):
    e = _upload(client, modern_info)
    sid = _sid(client, e["id"], "/var/log/messages")
    assert client.get(f"/api/entries/{e['id']}/sections/{sid}/lines", params={"start": 1, "count": 9999}
                      ).status_code == 400


def test_unknown_entry_404(client):
    assert client.get("/api/entries/" + "0" * 32).status_code == 404
    assert client.get("/api/entries/not-an-id/tree").status_code == 404


def test_upload_not_cpinfo_fails_cleanly(client):
    r = client.post("/api/entries", params={"filename": "x.info"}, content=b"%PDF-1.4\n\x00\x01" * 100)
    eid = r.json()["id"]
    for _ in range(100):
        e = client.get(f"/api/entries/{eid}").json()
        if e["status"] != "indexing":
            break
        time.sleep(0.05)
    assert e["status"] == "failed" and client.get(f"/api/entries/{eid}/tree").status_code == 409


def test_usage(client, modern_info):
    _upload(client, modern_info)
    assert client.get("/api/usage").json()["total_disk_bytes"] > 0


def test_share_endpoints(client, modern_info):
    e = _upload(client, modern_info)
    r = client.post("/api/shares", json={"entry": e["id"], "state": {"line": 5, "highlight": [5, 6]}})
    assert r.status_code == 201
    code = r.json()["code"]
    got = client.get(f"/api/shares/{code}").json()
    assert got["entry"] == e["id"] and got["state"]["highlight"] == [5, 6] and got["entry_exists"] is True
    page = client.get(f"/s/{code}")
    assert page.status_code == 200 and "cpinfo-owl" in page.text
    client.delete(f"/api/entries/{e['id']}")
    assert client.get(f"/api/shares/{code}").json()["entry_exists"] is False
    assert client.get("/api/shares/zzzzzzzz").status_code == 404
    assert client.post("/api/shares", json={"entry": "0" * 32, "state": {}}).status_code == 404


def test_search_scoped_to_section_list(client, modern_info):
    e = _upload(client, modern_info)
    a, b = _sid(client, e["id"], "hostname"), _sid(client, e["id"], "uname -a")
    hits = client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw", "sections": f"{a},{b}"}).json()
    assert {h["section_id"] for h in hits["hits"]} == {a, b}
    assert client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw", "sections": ""}).json()["hits"] == []


def test_search_409_while_index_building(client, modern_info):
    from cpinfo_viewer.index import search_db_path
    e = _upload(client, modern_info)
    for _ in range(100):
        if client.get(f"/api/entries/{e['id']}").json()["search_status"] == "ready":
            break
        time.sleep(0.05)
    data = Path(client.app.state.settings.data_dir)
    search_db_path(data / "cpinfos" / e["id"] / "index.db").unlink()
    client.app.state.library.set_search_state(e["id"], "building", 0.42)  # pretend phase 2 is running
    r = client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw"})
    assert r.status_code == 409 and "42%" in r.json()["error"]
    # content-based categories don't fail while building; name-based still resolve
    assert client.get(f"/api/entries/{e['id']}/categories").status_code == 200


def _tar_with_cpview(tmp_path, info):
    import io as _io
    import tarfile
    sys_path = Path(__file__).parent / "fixtures"
    import sys as _sys
    _sys.path.insert(0, str(sys_path))
    from make_cpview import make_cpview_gz
    gz = make_cpview_gz(tmp_path / "gw_27_11_2026_00_02.CPViewDB.dat.gz")
    t = tmp_path / "with_cpview.info.tar.gz"
    with tarfile.open(t, "w:gz") as tf:
        tf.add(info, arcname="home/admin/x.info")
        tf.add(gz, arcname=gz.name)
    return t, gz


def test_cpview_from_cpinfo_extras(client, modern_info, tmp_path):
    t, _gz = _tar_with_cpview(tmp_path, modern_info)
    e = _upload(client, t)
    assert e["kind"] == "cpinfo" and e["cpview"] == ["gw_27_11_2026_00_02.CPViewDB.dat.gz"]
    r = client.get(f"/api/entries/{e['id']}/cpview").json()
    assert r["sources"] == e["cpview"] and r["samples"] == 120
    assert any(c["name"] == "Memory" for c in r["presets"])
    sch = client.get(f"/api/entries/{e['id']}/cpview/schema").json()
    assert any(tb["name"] == "UM_STAT_UM_MEMORY" for tb in sch["tables"])
    s = client.get(f"/api/entries/{e['id']}/cpview/series", params={
        "table": "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "y": "cpu_usage", "identifier": "name_of_cpu"}).json()
    assert [x["id"] for x in s["series"]] == ["0", "1"]
    bad = client.get(f"/api/entries/{e['id']}/cpview/series", params={"table": "nope", "y": "x"})
    assert bad.status_code == 404


def test_cpview_standalone_upload(client, tmp_path):
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    from make_cpview import make_cpview_gz
    gz = make_cpview_gz(tmp_path / "lab_CPViewDB.dat.gz")
    e = _upload(client, gz, nickname="history only")
    assert e["status"] == "ready" and e["kind"] == "cpview" and e["cpview"] == ["lab_CPViewDB.dat.gz"]
    assert client.get(f"/api/entries/{e['id']}/cpview").json()["samples"] == 120
    assert client.get(f"/api/entries/{e['id']}/tree").status_code == 409


def test_no_cpview_reports_empty(client, modern_info):
    e = _upload(client, modern_info)
    assert e["cpview"] == [] and client.get(f"/api/entries/{e['id']}/cpview").json()["sources"] == []


def test_policy_endpoints(client, tmp_path):
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    from make_synthetic import make_policy_info
    e = _upload(client, make_policy_info(tmp_path))
    ov = client.get(f"/api/entries/{e['id']}/policy").json()
    assert ov["available"] is True and {"name": "network_objects", "count": 9} in ov["tables"]
    assert ov["files"][0].endswith("/objects_5_0.C")   # the management DB, not the gateway's objects.C
    assert ov["duplicates"] == 2 and ov["rulebases"] == [{"name": "##Standard", "rules": 2}]
    rows = client.get(f"/api/entries/{e['id']}/policy/objects", params={"table": "network_objects", "q": "dmz"}).json()
    assert [r["name"] for r in rows] == ["net-dmz", "net-dmz-copy", "net-dmz-wide"]
    det = client.get(f"/api/entries/{e['id']}/policy/object", params={"table": "network_objects", "name": "servers"}).json()
    assert [m["name"] for m in det["members"]] == ["web-srv", "db-srv"]
    dups = client.get(f"/api/entries/{e['id']}/policy/duplicates").json()
    assert {g["address"] for g in dups} == {"10.1.1.10", "10.1.1.0/24"}
    rules = client.get(f"/api/entries/{e['id']}/policy/rulebase", params={"name": "##Standard"}).json()
    assert rules[0]["dst"] == ["servers"] and rules[1]["disabled"] is True
    assert client.get(f"/api/entries/{e['id']}/policy/object", params={"table": "network_objects", "name": "nope"}).status_code == 404


def test_policy_absent(client, modern_info):
    e = _upload(client, modern_info)
    assert client.get(f"/api/entries/{e['id']}/policy").json() == {"available": False}


def test_topology_endpoint(client, tmp_path):
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    from make_synthetic import make_topology_info
    e = _upload(client, make_topology_info(tmp_path))
    t = client.get(f"/api/entries/{e['id']}/topology").json()
    assert t["available"] is True and t["kind"] == "management" and t["this"] == "sandbox-lab-gaia"
    assert {"lab-cluster", "lab-gw", "lab-gw2"} <= {n["id"] for n in t["nodes"]}
    assert "/opt/CPsuite-R82/fw1/conf/objects_5_0.C" in t["sources"]


def test_objects_file_parsed_once_for_policy_and_topology(client, tmp_path, monkeypatch):
    import sys as _sys
    from cpinfo_viewer import policy as _policy
    _sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    from make_synthetic import make_topology_info
    e = _upload(client, make_topology_info(tmp_path))
    real, seen = _policy.parse_c, []
    import cpinfo_viewer.topology.sources as _topology
    count = lambda text: seen.append("network_objects" in text) or real(text)   # noqa: E731
    monkeypatch.setattr(_policy, "parse_c", count)
    monkeypatch.setattr(_topology, "parse_c", count)
    assert client.get(f"/api/entries/{e['id']}/policy").json()["available"] is True
    assert client.get(f"/api/entries/{e['id']}/topology").json()["available"] is True
    assert seen.count(True) == 1


def test_topology_absent(client, modern_info):
    e = _upload(client, modern_info)
    assert client.get(f"/api/entries/{e['id']}/topology").json() == {"available": False}


def test_frontend_files_always_revalidated(client):
    # browsers must re-check JS/CSS on every load, or a deploy keeps running old modules
    for path in ("/", "/js/viewer.js", "/app.css"):
        assert client.get(path).headers.get("cache-control") == "no-cache", path
    code = client.post("/api/shares", json={"entry": "x", "state": {}}).json().get("code")
    if code:
        assert client.get(f"/s/{code}").headers.get("cache-control") == "no-cache"


def test_category_preview_lists_exclusions(client, modern_info):
    e = _upload(client, modern_info)
    body = {"name": "x", "members": [], "auto": {"keywords": ["ethtool"], "words": []}, "exclude": ["ethtool eth1"]}
    r = client.post(f"/api/entries/{e['id']}/categories/preview", json=body).json()
    names = {i: n for i, n in r["names"].items()}
    assert sorted(names[str(i)] for i in r["ids"]) == ["ethtool", "ethtool eth0"]
    assert [(x["name"], x["why"]) for x in r["excluded"]] == [("ethtool eth1", "name: ethtool")]


def test_category_preview_raw_regex_member(client, modern_info):
    # the Categories editor's Regex mode previews a typed pattern through this endpoint, so it matches exactly like a saved rule
    e = _upload(client, modern_info)
    body = {"name": "x", "members": [{"name": r"^ethtool eth\d$", "regex": True}], "auto": None, "exclude": []}
    r = client.post(f"/api/entries/{e['id']}/categories/preview", json=body).json()
    assert sorted(r["names"][str(i)] for i in r["ids"]) == ["ethtool eth0", "ethtool eth1"]
    assert set(r["why"].values()) == {r"regex: ^ethtool eth\d$"}


def test_category_preview_invalid_regex_is_400(client, modern_info):
    e = _upload(client, modern_info)
    body = {"name": "x", "members": [{"name": "eth(", "regex": True}], "auto": None, "exclude": []}
    r = client.post(f"/api/entries/{e['id']}/categories/preview", json=body)
    assert r.status_code == 400 and "invalid regex" in r.json()["error"]


def test_global_profile_api(client):
    g = client.get("/api/profiles/global").json()
    assert g["readonly"] is False and g["shared"] is True
    cat = {"name": "SIC", "members": [{"name": "cpca", "regex": False}], "auto": None, "exclude": ["x.C"]}
    assert client.put("/api/profiles/global", json={"categories": [cat]}).status_code == 200
    eff = client.get("/api/profiles/global").json()["effective"]["categories"]
    assert any(c["name"] == "SIC" and c["exclude"] == ["x.C"] for c in eff)
    assert client.delete("/api/profiles/global").status_code == 403


def test_keep_pin_and_settings(client, modern_info):
    e = _upload(client, modern_info)
    assert client.get("/api/settings").json()["retention_days"] == 15
    assert client.get(f"/api/entries/{e['id']}").json()["expires_at"]
    r = client.patch(f"/api/entries/{e['id']}", json={"keep": True}).json()
    assert r["keep"] is True and r["expires_at"] is None


def test_bodies_are_typed_and_errors_say_which_field(client, modern_info):
    e = _upload(client, modern_info)
    r = client.post(f"/api/entries/{e['id']}/categories/preview", json={"members": []})
    assert r.status_code == 422 and r.json()["error"].startswith("body.name: Field required")
    r = client.patch(f"/api/entries/{e['id']}", json={"keep": "not-a-bool"})
    assert r.status_code == 422 and "keep" in r.json()["error"]
    r = client.patch(f"/api/entries/{e['id']}", json={"note": "n1"}).json()
    assert r["note"] == "n1" and r["nickname"] == e["nickname"]          # only the fields sent change
    assert client.post("/api/profiles", json={}).status_code == 422
    assert client.post("/api/shares", json={"entry": "nope"}).status_code == 404


def test_openapi_documents_every_endpoint(client):
    spec = client.get("/api/openapi.json").json()
    no_body = {("post", "/api/entries/{eid}/reindex"), ("post", "/api/profiles/{name}/cpview-starter"), ("post", "/api/entries/{eid}/full-index"),
               ("post", "/api/profiles/{name}/restore/{version}"), ("post", "/api/entries/{eid}/vs/{vsid}/detach")}
    for path, ops in spec["paths"].items():
        for m, op in ops.items():
            assert op.get("description"), f"{m} {path} has no description"
            assert op.get("tags") and op["tags"][0] != "default", f"{m} {path} has no tag"
            if m in ("post", "put", "patch") and (m, path) not in no_body:
                assert "requestBody" in op, f"{m} {path} does not describe its body"
    assert "/s/{code}" not in spec["paths"]
    body = spec["paths"]["/api/profiles/{name}/categories/{category}"]["put"]["requestBody"]
    assert body["content"]["application/json"]["schema"]["$ref"].endswith("/Category")


def test_api_md_covers_every_endpoint(client):
    doc = (Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text()
    spec = client.get("/api/openapi.json").json()
    missing = [f"{m.upper()} {p}" for p, ops in spec["paths"].items() for m in ops if f"{m.upper()} {p}" not in doc]
    assert not missing, f"docs/api.md does not mention: {missing}"


def test_category_endpoints_and_base_version(client, modern_info):
    p = client.get("/api/profiles/global").json()
    v0 = p["version"]
    cat = {"name": "Eth", "members": [{"name": r"^ethtool eth\d$", "regex": True}], "replace": True}
    r = client.put("/api/profiles/global/categories/Eth", params={"base_version": v0}, json=cat)
    assert r.status_code == 200 and r.json()["version"] == v0 + 1
    stale = client.put("/api/profiles/global/categories/Eth", params={"base_version": v0}, json=cat)
    assert stale.status_code == 409 and "saved by someone else" in stale.json()["error"]
    got = client.get("/api/profiles/global/categories/Eth").json()
    assert got["override"]["members"][0]["regex"] is True and got["effective"]["name"] == "Eth"
    e = _upload(client, modern_info)
    ids = client.get(f"/api/entries/{e['id']}/categories", params={"profile": "global"}).json()["Eth"]
    assert len(ids) == 2
    assert client.put("/api/profiles/global/categories/Eth", json={**cat, "name": "Eth2"}).status_code == 200
    names = [c["name"] for c in client.get("/api/profiles/global").json()["overrides"]["categories"]]
    assert "Eth2" in names and "Eth" not in names
    assert client.delete("/api/profiles/global/categories/Eth2").status_code == 200
    assert client.delete("/api/profiles/global/categories/Eth2").status_code == 404
    bad = client.put("/api/profiles/global/categories/X", json={"name": "X", "members": [{"name": "(", "regex": True}]})
    assert bad.status_code == 400 and "invalid regex" in bad.json()["error"]
    assert client.put("/api/profiles/default/categories/X", json={"name": "X"}).status_code == 403


def test_regex_search(client, modern_info):
    e = _upload(client, modern_info)
    url = f"/api/entries/{e['id']}/search"
    word = client.get(url, params={"q": "synthetic-gw", "mode": "contains"}).json()["hits"]
    rx = client.get(url, params={"q": r"synthetic-g\w", "mode": "regex"}).json()
    assert [(h["section_id"], h["line"]) for h in rx["hits"]] == [(h["section_id"], h["line"]) for h in word]
    assert all(h["section"] and "\x02" in h["snippet"] for h in rx["hits"])
    # case-sensitive unless (?i); anchors apply per line
    assert client.get(url, params={"q": "SYNTHETIC-GW", "mode": "regex"}).json()["hits"] == []
    assert len(client.get(url, params={"q": "(?i)SYNTHETIC-GW", "mode": "regex"}).json()["hits"]) == len(word)
    anchored = client.get(url, params={"q": "^synthetic-gw", "mode": "regex"}).json()["hits"]
    assert anchored and all(h["snippet"].startswith("\x02synthetic-gw") for h in anchored)
    bad = client.get(url, params={"q": "(", "mode": "regex"})
    assert bad.status_code == 400 and "invalid regex" in bad.json()["error"]
    assert client.get(url, params={"q": "x", "mode": "fuzzy"}).status_code == 400


def test_search_across_entries(client, modern_info, modern_gz):
    a = _upload(client, modern_info, nickname="one")
    b = _upload(client, modern_gz, nickname="two")
    r = client.get("/api/search", params={"q": "synthetic-gw", "mode": "contains"}).json()["results"]
    assert {x["entry"] for x in r} == {a["id"], b["id"]}
    assert all(x["hits"] and "error" not in x for x in r)
    one = client.get("/api/search", params={"q": "synthetic-gw", "entries": a["id"], "limit": 1}).json()["results"]
    assert len(one) == 1 and one[0]["nickname"] == "one" and len(one[0]["hits"]) == 1 and one[0]["truncated"]
    r = client.get("/api/search", params={"q": "synthetic-gw", "category": "No such"}).json()["results"]
    assert all(x["error"].startswith("No category named") for x in r)
    assert client.get("/api/search", params={"q": "x", "entries": "nope"}).status_code == 404


def test_general_info_hidden_lines(client, modern_info):
    e = _upload(client, modern_info)
    url = f"/api/entries/{e['id']}/general-info"
    labels = lambda **p: [r[0] for r in client.get(url, params={"profile": "global", **p}).json()["Device"]]
    assert "Version" in labels()
    v = client.get("/api/profiles/global").json()["version"]
    r = client.put("/api/profiles/global/general-info/hidden", params={"base_version": v},
                   json={"tab": "Device", "label": "Version", "hidden": True})
    assert r.status_code == 200 and r.json()["version"] == v + 1
    assert "Version" not in labels()
    rows = client.get(url, params={"profile": "global", "include_hidden": True}).json()["Device"]
    assert ["Version", "R82 - Build 777", True] in rows
    stale = client.put("/api/profiles/global/general-info/hidden", params={"base_version": v},
                       json={"tab": "Device", "label": "Version", "hidden": False})
    assert stale.status_code == 409
    client.put("/api/profiles/global/general-info/hidden", json={"tab": "Device", "label": "Version", "hidden": False})
    assert "Version" in labels()
    assert client.put("/api/profiles/default/general-info/hidden",
                      json={"tab": "Device", "label": "Version", "hidden": True}).status_code == 403


def test_user_defined_cpview_sections(client, modern_info, tmp_path):
    t, _gz = _tar_with_cpview(tmp_path, modern_info)
    e = _upload(client, t)
    url = f"/api/entries/{e['id']}/cpview"
    mine = {"name": "Mine", "series": [
        {"name": "CPU per core", "table": "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "axis_y": "cpu_usage", "identifier": "name_of_cpu"},
        {"name": "Gone", "table": "no_such_table", "axis_y": "x"}]}
    v = client.get("/api/profiles/global").json()["version"]
    r = client.put("/api/profiles/global/cpview/Mine", params={"base_version": v}, json=mine)
    assert r.status_code == 200 and r.json()["version"] == v + 1
    presets = {p["name"]: p for p in client.get(url, params={"profile": "global"}).json()["presets"]}
    assert presets["Mine"]["user"] is True and [s["name"] for s in presets["Mine"]["series"]] == ["CPU per core"]
    assert presets["Performance"]["user"] is False
    assert client.get("/api/profiles/global/cpview/Mine").json()["section"]["series"][1]["name"] == "Gone"
    # rename, refuse a predefined name and an empty section, delete
    assert client.put("/api/profiles/global/cpview/Mine", json={**mine, "name": "Mine 2"}).status_code == 200
    names = [c["name"] for c in client.get("/api/profiles/global").json()["overrides"]["cpview"]]
    assert "Mine 2" in names and "Mine" not in names
    assert client.put("/api/profiles/global/cpview/Performance", json={**mine, "name": "Performance"}).status_code == 400
    assert client.put("/api/profiles/global/cpview/E", json={"name": "E", "series": []}).status_code == 400
    assert client.delete("/api/profiles/global/cpview/Mine 2").status_code == 200
    assert client.delete("/api/profiles/global/cpview/Mine 2").status_code == 404
    assert client.put("/api/profiles/default/cpview/X", json=mine).status_code == 403


def test_cpview_starter_sections(client):
    from cpinfo_viewer.profiles import starter_cpview
    starter = [c.name for c in starter_cpview()]
    names = lambda: [c["name"] for c in client.get("/api/profiles/global").json()["overrides"]["cpview"]]  # noqa: E731
    r = client.post("/api/profiles/global/cpview-starter")          # the test's global profile starts empty
    assert r.status_code == 200 and r.json()["restored"] == starter and names() == starter
    assert client.post("/api/profiles/global/cpview-starter").json()["restored"] == []
    # an edit keeps the section's place
    sec = client.get(f"/api/profiles/global/cpview/{starter[3]}").json()["section"]
    sec["series"] = sec["series"][:1]
    assert client.put(f"/api/profiles/global/cpview/{starter[3]}", json=sec).status_code == 200
    assert names() == starter
    # deleted ones come back (at the end); the edited one is left as it is
    for n in starter[:2]:
        assert client.delete(f"/api/profiles/global/cpview/{n}").status_code == 200
    assert client.post("/api/profiles/global/cpview-starter").json()["restored"] == starter[:2]
    assert names() == starter[2:] + starter[:2]
    assert len(client.get(f"/api/profiles/global/cpview/{starter[3]}").json()["section"]["series"]) == 1
    assert client.post("/api/profiles/default/cpview-starter").status_code == 403


def test_shipped_cpview_sections_are_user_defined_and_valid():
    from cpinfo_viewer.profiles import starter_cpview
    from cpinfo_viewer.rules import xmlio
    shipped = Path(__file__).resolve().parents[1] / "cpinfo_viewer" / "global_profile"
    secs = xmlio.load_overrides_dir(shipped).cpview + starter_cpview()
    starter = {c.name for c in xmlio.load_dir(Path(__file__).resolve().parents[1] / "cpinfo_viewer" / "starter_profile").cpview}
    assert len(secs) >= 6 and not starter & {c.name for c in secs}      # none collides with a predefined name
    for c in secs:
        assert c.series and len({s.name for s in c.series}) == len(c.series), c.name
        assert all(s.table and s.axis_y and s.axis_x == "Timestamp" for s in c.series), c.name


def test_full_index_endpoints(client, modern_info):
    import time as _t
    e = _upload(client, modern_info)
    url = f"/api/entries/{e['id']}"
    queries = [("licyser", "contains"), (r"synthetic-g\w", "regex"), ("(?i)SYNTHETIC", "regex")]
    before = [client.get(url + "/search", params={"q": q, "mode": m}).json()["hits"] for q, m in queries]
    r = client.post(url + "/full-index")
    assert r.status_code == 202 and r.json()["full_status"] in ("building", "ready")
    for _ in range(600):
        e = client.get(url).json()
        if e["full_status"] != "building":
            break
        _t.sleep(0.05)
    assert e["full_status"] == "ready" and e["full_bytes"] > 0
    after = [client.get(url + "/search", params={"q": q, "mode": m}).json()["hits"] for q, m in queries]
    assert after == before and all(before)
    cross = client.get("/api/search", params={"q": "licyser", "mode": "contains"}).json()["results"]
    assert cross[0]["hits"] == before[0]
    r = client.delete(url + "/full-index")
    assert r.status_code == 200 and r.json()["full_status"] == "" and r.json()["full_bytes"] == 0
    assert [client.get(url + "/search", params={"q": q, "mode": m}).json()["hits"] for q, m in queries] == before
    assert client.post("/api/entries/nope/full-index").status_code == 404


def test_copy_any_profile_takes_every_part(client):
    from cpinfo_viewer.profiles import starter_cpview
    client.post("/api/profiles", json={"name": "a"})
    sec = {"name": "Only CPView", "series": [{"name": "s", "table": "t", "axis_y": "y"}]}
    assert client.put("/api/profiles/a/cpview/Only CPView", json=sec).status_code == 200
    # a profile holding only CPView sections (this used to copy as empty)
    assert client.post("/api/profiles", json={"name": "b", "copy_from": "a"}).status_code == 201
    assert [c["name"] for c in client.get("/api/profiles/b").json()["overrides"]["cpview"]] == ["Only CPView"]
    # copy global, and a copy of a copy; they are independent afterwards
    client.post("/api/profiles/global/cpview-starter")
    assert client.post("/api/profiles", json={"name": "g", "copy_from": "global"}).status_code == 201
    assert len(client.get("/api/profiles/g").json()["overrides"]["cpview"]) == len(starter_cpview())
    client.delete("/api/profiles/a/cpview/Only CPView")
    assert client.get("/api/profiles/b").json()["overrides"]["cpview"]
    assert client.post("/api/profiles", json={"name": "c", "copy_from": "nope"}).status_code == 404


def _sme_tgz(members=(("opt/CPrt-R82/log/RFL.log", b"2026-12-07 RFL_MARKER started\n"),)):
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _wait_ready(client, eid):
    for _ in range(600):
        e = client.get(f"/api/entries/{eid}").json()
        if e["status"] == "failed" or (e["status"] == "ready" and e["search_status"] in ("ready", "failed", "n/a")):
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def _hit_names(client, eid, q):
    return [h["section"] for h in client.get(f"/api/entries/{eid}/search", params={"q": q, "mode": "contains"}).json()["hits"]]


def test_attach_smecollect(client, modern_gz):
    e = _upload(client, modern_gz)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "AllSmartEvent.out.tgz"},
                    content=_sme_tgz())
    assert r.status_code == 201, r.text
    e = _wait_ready(client, e["id"])
    assert e["status"] == "ready"
    a = e["attachments"]
    assert [(x["kind"], x["n"], x["name"], x["files"]) for x in a] == [("smecollect", 1, "AllSmartEvent.out.tgz", 1)]
    assert _hit_names(client, e["id"], "RFL_MARKER") == ["/SmartEventCollectLogs/opt/CPrt-R82/log/RFL.log"]


def test_attach_absolute_member_names(client, modern_gz):
    # the real AllSmartEvent.out.tgz is made with tar -P: /opt/CPrt-R82/... member names
    e = _upload(client, modern_gz)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "AllSmartEvent.out.tgz"},
                    content=_sme_tgz((("/opt/CPrt-R82/log/RFL.log", b"RFL_MARKER\n"),)))
    assert r.status_code == 201, r.text
    _wait_ready(client, e["id"])
    assert _hit_names(client, e["id"], "RFL_MARKER") == ["/SmartEventCollectLogs/opt/CPrt-R82/log/RFL.log"]


def test_attach_refuses_other_archive_when_kind_given(client, modern_gz):
    e = _upload(client, modern_gz)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "x.tgz", "kind": "smecollect"},
                    content=_sme_tgz((("home/admin/notes.txt", b"hi\n"),)))
    assert r.status_code == 400
    assert "not a SmartEventCollectLogs archive" in r.json()["error"]


def test_attach_any_log_archive(client, modern_gz):
    e = _upload(client, modern_gz)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "x.tgz", "host": "gw-other"},
                    content=_sme_tgz((("home/admin/notes.txt", b"NOTES_MARKER\n"),)))
    assert r.status_code == 201, r.text
    e = _wait_ready(client, e["id"])
    a = e["attachments"]
    assert [(x["kind"], x["n"], x["host"]) for x in a] == [("generic", 1, "gw-other")]
    assert _hit_names(client, e["id"], "NOTES_MARKER") == ["/hosts/gw-other/home/admin/notes.txt"]


def test_detach_removes_sections(client, modern_gz):
    e = _upload(client, modern_gz)
    client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "a.tgz"}, content=_sme_tgz())
    _wait_ready(client, e["id"])
    r = client.delete(f"/api/entries/{e['id']}/attachments/1")
    assert r.status_code == 200, r.text
    e = _wait_ready(client, e["id"])
    assert e["attachments"] == [] and _hit_names(client, e["id"], "RFL_MARKER") == []
    assert client.delete(f"/api/entries/{e['id']}/attachments/1").status_code == 404


def _mds_cpinfo(modern_info, tmp_path):
    """The synthetic cpinfo plus the lab MDS's topology files and Domain_A_Server's objects, as file sections."""
    from cpinfo_viewer import attached
    fx = Path(__file__).parent / "fixtures" / "topology"
    info = tmp_path / "lab-mds.info"
    info.write_bytes(modern_info.read_bytes())
    files = []
    for part, path in (("objects", "/opt/CPmds-R82/conf/objects_5_0.C"),
                       ("cmas", "/opt/CPmds-R82/conf/mdsdb/webservices_cmas_ports.conf"),
                       ("mdssic", "/opt/CPmds-R82/tmp/mds_sic_name.dat"),
                       ("registry", "/opt/CPshrd-R82/registry/HKLM_registry.data")):
        f = tmp_path / part
        text = (fx / f"lab-mds_topo_20261207__{part}.txt").read_text()
        if text.startswith("-" * 66):           # a fixture cut with its own section header
            text = text.split("\n", 3)[3]
        f.write_text(text)
        files.append((path, f))
    f = tmp_path / "domobj"
    f.write_text((fx / "lab-mds_DomainA_Server_topo_20261207__objects.txt").read_text())
    files.append(("/opt/CPmds-R82/customers/Domain_A_Server/CPsuite-R82/fw1/conf/objects_5_0.C", f))
    attached.append_sections(info, "Topology files", files)
    return info


def test_topology_domain_param(client, modern_info, tmp_path):
    e = _upload(client, _mds_cpinfo(modern_info, tmp_path))
    mds = client.get(f"/api/entries/{e['id']}/topology").json()
    assert mds["kind"] == "mds"
    assert {"name": "Domain_A_Server", "collected": True} in mds["domains"]
    assert {"name": "Domain_B_Server", "collected": False} in mds["domains"]
    nodes = {n["id"]: n for n in mds["nodes"]}
    assert nodes["Domain_A_Server"]["collected"] is True and nodes["Domain_B_Server"]["collected"] is False
    assert set(nodes["Domain_A_Server"]["summary"]) == {"gateways", "clusters", "findings"}
    dom = client.get(f"/api/entries/{e['id']}/topology", params={"domain": "Domain_A_Server"}).json()
    assert dom["kind"] == "domain" and dom["this"] == "Domain_A_Server" and dom["domains"] == mds["domains"]
    assert client.get(f"/api/entries/{e['id']}/topology", params={"domain": "Nope"}).status_code == 404


def test_search_sections_as_ranges(client, modern_info):
    # a long scope (an MDS level or one domain of a big MDS) must fit the request line: "a-b" ranges are accepted
    e = _upload(client, modern_info)
    a, b = sorted((_sid(client, e["id"], "hostname"), _sid(client, e["id"], "uname -a")))
    got = client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw", "sections": f"{a}-{b}"}).json()
    assert {a, b} <= {h["section_id"] for h in got["hits"]}
    assert all(a <= h["section_id"] <= b for h in got["hits"])
    only_b = client.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic-gw", "sections": f"{b}-{b}"}).json()
    assert {h["section_id"] for h in only_b["hits"]} == {b}
    assert client.get(f"/api/entries/{e['id']}/search", params={"q": "x", "sections": "5-2"}).status_code == 400


# ---------- VSX: a tar of full VS cpinfos is one entry ----------
from vsx_helpers import vsx_cpinfo, vsx_tar  # noqa: E402


def _kinds(e, kind):
    return [a for a in e["attachments"] if a["kind"] == kind]


def _names(client, eid):
    out = []

    def walk(nodes):
        for n in nodes:
            out.append(n.get("path") or n["name"])
            walk(n.get("children") or [])
    walk(client.get(f"/api/entries/{eid}/tree").json())
    return out


def test_vsx_tar_one_entry(client, tmp_path):
    e = _upload(client, vsx_tar(tmp_path, order=(0, 1, 4)))
    assert [x["id"] for x in client.get("/api/entries").json()] == [e["id"]]
    assert e["facts"]["VSX context"] == "0" and e["facts"]["Hostname"] == "lab-vsx1"
    assert [(a["vsid"], a["name"]) for a in _kinds(e, "vs")] == [(1, "vsw-ext"), (4, "vs-b")]
    names = _names(client, e["id"])
    assert "[VS 4 vs-b] VSX Information (CTX 4)" in names and "[VS 1 vsw-ext] VSX Information (CTX 1)" in names
    assert "VSX Information (CTX 0)" in names


def test_vsx_tar_vs0_not_first(client, tmp_path):
    e = _upload(client, vsx_tar(tmp_path, order=(4, 1, 0)))
    assert e["facts"]["VSX context"] == "0"
    assert [a["vsid"] for a in _kinds(e, "vs")] == [1, 4]


def test_vsx_tar_reindex_keeps_parts(client, tmp_path):
    e = _upload(client, vsx_tar(tmp_path, order=(4, 1, 0)))
    before = _names(client, e["id"])
    client.post(f"/api/entries/{e['id']}/reindex")
    e2 = _wait_ready(client, e["id"])
    assert e2["facts"]["VSX context"] == "0" and [a["vsid"] for a in _kinds(e2, "vs")] == [1, 4]
    assert _names(client, e["id"]) == before


# ---------- VSX: separate uploads join their VS0 entry ----------
def _entries(client):
    return client.get("/api/entries").json()


def test_vs_then_box_joins(client, tmp_path):
    vs4 = _upload(client, vsx_cpinfo(tmp_path, 4), nickname="the vs", case_number="6-0004")
    assert vs4["facts"]["VSX context"] == "4" and len(_entries(client)) == 1
    box = _upload(client, vsx_cpinfo(tmp_path, 0))
    box = _wait_ready(client, box["id"])
    es = _entries(client)
    assert [e["id"] for e in es] == [box["id"]]
    part = _kinds(box, "vs")[0]
    assert (part["vsid"], part["nickname"], part["case_number"]) == (4, "the vs", "6-0004")
    assert box["case_number"] == "6-0004"
    assert "[VS 4 vs-b] VSX Information (CTX 4)" in _names(client, box["id"])


def test_box_then_vs_joins(client, tmp_path):
    box = _upload(client, vsx_cpinfo(tmp_path, 0), case_number="6-0000")
    vs = vsx_cpinfo(tmp_path, 4)          # joins as soon as it is indexed, so its own entry is gone: don't wait on it
    client.post("/api/entries", params={"filename": vs.name, "case_number": "6-0004"}, content=vs.read_bytes())
    for _ in range(200):
        es = _entries(client)
        if len(es) == 1 and _kinds(_wait_ready(client, box["id"]), "vs"):
            break
        time.sleep(0.05)
    box = _wait_ready(client, box["id"])
    assert [e["id"] for e in _entries(client)] == [box["id"]]
    assert [a["vsid"] for a in _kinds(box, "vs")] == [4] and box["case_number"] == "6-0000"


def test_join_needs_same_box(client, tmp_path):
    other = tmp_path / "o"
    other.mkdir()
    _upload(client, vsx_cpinfo(tmp_path, 0))
    _upload(client, vsx_cpinfo(other, 4, host="lab-vsx9"))                                      # another box
    late = tmp_path / "l"
    late.mkdir()
    _upload(client, vsx_cpinfo(late, 1, date="Wed Dec 16 18:00:00 IST 2026"))                  # 8 days later
    changed = tmp_path / "c"
    changed.mkdir()
    _upload(client, vsx_cpinfo(changed, 3, devices="vs-c"))                                     # other device list
    assert len(_entries(client)) == 4


def test_second_capture_of_a_vs_stays(client, tmp_path):
    box = _upload(client, vsx_tar(tmp_path, order=(0, 4)))
    again = tmp_path / "a"
    again.mkdir()
    dup = _upload(client, vsx_cpinfo(again, 4))
    dup = client.get(f"/api/entries/{dup['id']}").json()
    assert len(_entries(client)) == 2 and "already has VS 4" in dup["note"]
    assert [a["vsid"] for a in _kinds(_wait_ready(client, box["id"]), "vs")] == [4]


def test_detach_part(client, tmp_path):
    _upload(client, vsx_cpinfo(tmp_path, 4), nickname="the vs")
    box = _upload(client, vsx_cpinfo(tmp_path, 0))
    box = _wait_ready(client, box["id"])
    assert len(_entries(client)) == 1
    r = client.post(f"/api/entries/{box['id']}/vs/4/detach")
    assert r.status_code == 200
    new = _wait_ready(client, r.json()["id"])
    box = _wait_ready(client, box["id"])
    assert new["nickname"] == "the vs" and new["facts"]["VSX context"] == "4"
    assert not _kinds(box, "vs") and len(_entries(client)) == 2
    time.sleep(0.3)
    assert len(_entries(client)) == 2                       # a detached part does not join back
    assert client.post(f"/api/entries/{box['id']}/vs/4/detach").status_code == 404


def test_delete_box_removes_parts(client, tmp_path):
    box = _upload(client, vsx_tar(tmp_path, order=(0, 1, 4)))
    assert client.delete(f"/api/entries/{box['id']}").status_code in (200, 204)
    assert _entries(client) == []


def test_vsx_topology_marks_collected(client, tmp_path):
    e = _upload(client, vsx_tar(tmp_path, order=(0, 1, 4)))
    t = client.get(f"/api/entries/{e['id']}/topology").json()
    assert t["kind"] == "vsx"
    got = {n["id"]: n["collected"] for n in t["nodes"]}
    assert got == {"lab-vsx-cluster": True, "vsw-ext": True, "vr-core": False, "vsbm-a": False, "vs-b": True}


def test_vsx_tar_without_vs0_keeps_vs_apart(client, tmp_path):
    e = _upload(client, vsx_tar(tmp_path, order=(4, 1)))
    assert e["facts"]["VSX context"] == "4" and not _kinds(e, "vs")     # a VS never holds other VSes


# ---------- VSX: cpinfo_collect.sh's lean per-VS files ----------
from vsx_helpers import vsx_collect_tar  # noqa: E402


def test_lean_vsx_tar(client, tmp_path):
    e = _upload(client, vsx_collect_tar(tmp_path, vsids=(1, 4)))
    assert [x["id"] for x in client.get("/api/entries").json()] == [e["id"]]
    parts = _kinds(e, "vs")
    assert [(a["vsid"], a["name"], a["type"], a["lean"]) for a in parts] == [
        (1, "vsw-ext", "virtual_switch", True), (4, "vs-b", "virtual_system", True)]
    names = _names(client, e["id"])
    assert "[VS 4 vs-b] ip route" in names and "[VS 1 vsw-ext] fw stat" in names
    assert "/vs/4/opt/CPshrd-R82/CTX/CTX00004/log/cpd.elg" in names
    hits = client.get(f"/api/entries/{e['id']}/search", params={"q": "cpd log of vs4", "mode": "contains"}).json()["hits"]
    assert [h["section"] for h in hits] == ["/vs/4/opt/CPshrd-R82/CTX/CTX00004/log/cpd.elg"]
    t = client.get(f"/api/entries/{e['id']}/topology").json()
    assert {n["id"]: n["collected"] for n in t["nodes"]}["vs-b"] is True
    client.post(f"/api/entries/{e['id']}/reindex")
    assert [a["vsid"] for a in _kinds(_wait_ready(client, e["id"]), "vs")] == [1, 4]
    assert client.post(f"/api/entries/{e['id']}/vs/4/detach").status_code == 404     # lean parts are not cpinfos


def test_attach_several_reindex_once(client, modern_gz):
    e = _upload(client, modern_gz)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "a.tgz", "reindex": "false"},
                    content=_sme_tgz((("home/admin/a.txt", b"FIRST_MARKER\n"),)))
    assert r.status_code == 201 and r.json()["status"] == "ready"
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "b.tgz"},
                    content=_sme_tgz((("home/admin/b.txt", b"SECOND_MARKER\n"),)))
    assert r.status_code == 201
    e = _wait_ready(client, e["id"])
    assert [x["n"] for x in e["attachments"]] == [1, 2]
    assert _hit_names(client, e["id"], "FIRST_MARKER") and _hit_names(client, e["id"], "SECOND_MARKER")


def test_upload_logs_with_case_joins_entry(client, modern_gz):
    with open(modern_gz, "rb") as f:
        r = client.post("/api/entries", params={"filename": modern_gz.name, "case_number": "6-0042"}, content=f.read())
    eid = r.json()["id"]
    assert r.json()["joined"] is False
    _wait_ready(client, eid)
    r = client.post("/api/entries", params={"filename": "logs.tgz", "case_number": "6-0042"},
                    content=_sme_tgz((("home/admin/x.txt", b"CASE_MARKER\n"),)))
    assert r.status_code == 201 and r.json()["id"] == eid and r.json()["joined"] is True
    e = _wait_ready(client, eid)
    assert [a["n"] for a in e["attachments"]] == [1] and _hit_names(client, eid, "CASE_MARKER")


def test_names_with_a_slash_can_be_read_saved_and_deleted(client):
    # "Disk I/O": the client sends the slash as %2F, which the server decodes before routing
    cat = {"name": "Disk I/O", "members": [{"name": "df"}], "replace": True}
    assert client.put("/api/profiles/global/categories/Disk%20I%2FO", json=cat).status_code == 200
    assert client.get("/api/profiles/global/categories/Disk%20I%2FO").json()["override"]["name"] == "Disk I/O"
    assert client.delete("/api/profiles/global/categories/Disk%20I%2FO").status_code == 200
    sec = {"name": "Disk I/O", "series": [{"name": "Reads", "table": "UM_STAT_UM_DISK", "axis_y": "reads"}]}
    assert client.put("/api/profiles/global/cpview/Disk%20I%2FO", json=sec).status_code == 200
    assert client.get("/api/profiles/global/cpview/Disk%20I%2FO").json()["section"]["name"] == "Disk I/O"
    assert client.delete("/api/profiles/global/cpview/Disk%20I%2FO").status_code == 200


def test_cpview_screens_from_the_cpinfo_conf(client, modern_info, tmp_path):
    from tests.test_cpvlayout import CONF
    info = tmp_path / "conf.info"
    info.write_text(modern_info.read_text() + "\n------------------------------------------------------------------\n"
                    "/opt/CPshrd-R82/conf/cpview_conf.xml\n------------------------------------------------------------------\n"
                    + CONF + "\n")
    t, _gz = _tar_with_cpview(tmp_path, info)
    e = _upload(client, t)
    lay = client.get(f"/api/entries/{e['id']}/cpview/screens").json()
    assert lay["from"] == "cpview_conf.xml" and lay["menus"][0] == {"name": "Overview", "view": "TOP-Overview"}
    s = client.get(f"/api/entries/{e['id']}/cpview/screen", params={"view": "TOP-Overview", "t": 0}).json()
    assert s["blocks"][0]["heading"] == "CPU:" and s["prev"] is None
    assert client.get(f"/api/entries/{e['id']}/cpview/screen", params={"view": "nope", "t": 0}).status_code == 404


def test_cpview_screens_without_a_conf_list_the_tables(client, tmp_path):
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    from make_cpview import make_cpview_gz
    e = _upload(client, make_cpview_gz(tmp_path / "x_CPViewDB.dat.gz"))
    lay = client.get(f"/api/entries/{e['id']}/cpview/screens").json()
    assert lay["from"] == "tables" and any(m["name"] == "UM" for m in lay["menus"])
    s = client.get(f"/api/entries/{e['id']}/cpview/screen", params={"view": "table:UM_STAT_UM_MEMORY", "t": 0}).json()
    assert s["blocks"][0]["heading"] == "UM_STAT_UM_MEMORY"


def test_cloudguard_objects_and_an_objects_log(client, modern_info, tmp_path):
    from tests.test_cgobjects import CMS, PROXY, SHADOW
    info = tmp_path / "cg.info"
    info.write_text(modern_info.read_text() + "\n" + CMS + "\n" + SHADOW + "\n" + PROXY)
    e = _upload(client, info)
    r = client.get(f"/api/entries/{e['id']}/cloudguard/objects").json()
    assert r["available"] and r["counts"] == {"datacenter": 6, "imported": 4}
    web = next(o for o in r["objects"] if o["name"] == "DC web-tier")
    assert web["appearances"] == 3 and web["errors"] == 1
    log = client.get(f"/api/entries/{e['id']}/cloudguard/log", params={"object": web["key"]}).json()
    assert log["total"] == 3 and log["lines"][1]["level"] == "ERROR" and log["lines"][1]["detail"]
    sec = client.get(f"/api/entries/{e['id']}/sections/{log['lines'][1]['sid']}/lines",
                     params={"start": log["lines"][1]["line"], "count": 1}).json()
    assert "Failed to get object by id" in sec["lines"][0]
    assert client.get(f"/api/entries/{e['id']}/cloudguard/log", params={"object": "nope"}).status_code == 404


def test_cloudguard_first_open_builds_in_the_background_with_an_estimate(client, modern_info, tmp_path):
    import time
    from tests.test_cgobjects import CMS, PROXY, SHADOW
    info = tmp_path / "cg.info"
    info.write_text(modern_info.read_text() + "\n" + CMS + "\n" + SHADOW + "\n" + PROXY)
    e = _upload(client, info)
    data = Path(client.app.state.settings.data_dir)
    (data / "cpinfos" / e["id"] / "cloudguard.db").unlink()                 # as for an entry indexed before the digest
    (data / "cloudguard_builds.jsonl").unlink(missing_ok=True)
    r = client.get(f"/api/entries/{e['id']}/cloudguard/objects").json()
    for _ in range(100):
        if r.get("available"):
            break
        b = r["building"]
        assert b["bytes"] > 0 and b["files"] == 1 and b["estimate"] and "remaining" in b and 0 <= b["progress"] <= 1
        time.sleep(0.05)
        r = client.get(f"/api/entries/{e['id']}/cloudguard/objects").json()
    assert r["available"] and r["counts"] == {"datacenter": 6, "imported": 4}
    recs = [json.loads(x) for x in (data / "cloudguard_builds.jsonl").read_text().splitlines()]
    assert recs[-1]["trigger"] == "open"


def _cg_entry(client, modern_info, tmp_path, *parts, forget=True):
    info = tmp_path / "cg.info"
    info.write_text(modern_info.read_text() + "\n" + "\n".join(parts))
    e = _upload(client, info)
    db = Path(client.app.state.settings.data_dir) / "cpinfos" / e["id"] / "cloudguard.db"
    if forget:
        db.unlink(missing_ok=True)          # as for an entry indexed before the digest
    return e["id"], db


def test_cloudguard_is_not_offered_for_the_built_in_data_center_alone(client, modern_info, tmp_path):
    from tests.test_cgobjects import BANNER, cms, prop
    builtin = (BANNER.format("/opt/CPsuite-R82/fw1/conf/cmsDump.C") + "(\n"
               + cms("Online Services", "0AA95E19-94A7-4E94-A1C1-7115C6187C61", "OnlineServices", prop("Use Online Services", "USE", "1")) + ")\n")
    start = (BANNER.format("/opt/CPsuite-R82/fw1/log/cloud_proxy.elg")
             + "24/12/26 19:46:05,000  INFO datacenter.service.CMSProxyImpl [qtp-1-1]: WebService started\n")
    eid, _ = _cg_entry(client, modern_info, tmp_path, builtin, start)
    assert client.get(f"/api/entries/{eid}/cloudguard/available").json() == {"available": False, "first_read": False}


def test_cloudguard_is_offered_with_a_real_data_center(client, modern_info, tmp_path):
    from tests.test_cgobjects import CMS, PROXY
    eid, _ = _cg_entry(client, modern_info, tmp_path, CMS, PROXY)
    assert client.get(f"/api/entries/{eid}/cloudguard/available").json() == {"available": True, "first_read": False}


def test_cloudguard_check_never_reads_a_big_log(client, modern_info, tmp_path, monkeypatch):
    from cpinfo_viewer import cgdigest
    from tests.test_cgobjects import CMS, PROXY
    eid, db = _cg_entry(client, modern_info, tmp_path, CMS, PROXY)
    monkeypatch.setattr(cgdigest, "SMALL", 10)
    assert client.get(f"/api/entries/{eid}/cloudguard/available").json() == {"available": True, "first_read": True}
    assert not db.exists()


def test_cloudguard_absent_without_its_files(client, modern_info):
    e = _upload(client, modern_info)
    assert client.get(f"/api/entries/{e['id']}/cloudguard/available").json() == {"available": False, "first_read": False}


def test_cloudguard_objects_absent(client, modern_info):
    e = _upload(client, modern_info)
    assert client.get(f"/api/entries/{e['id']}/cloudguard/objects").json() == {"available": False}


def test_case_lists_the_entries_with_the_same_case_number(client, modern_info, tmp_path):
    def up(case, name):
        p = tmp_path / name
        p.write_text(modern_info.read_text())
        e = _upload(client, p)
        client.patch(f"/api/entries/{e['id']}", json={"case_number": case})
        return e["id"]
    a, b, other, none = up("6-000 1", "a.info"), up("6-0001", "b.info"), up("6-0002", "c.info"), up("", "d.info")
    r = client.get(f"/api/entries/{a}/case").json()
    assert {x["id"] for x in r["entries"]} == {a, b} and r["entries"][0]["id"] == a      # the asked entry comes first
    assert set(r["entries"][0]) == {"id", "hostname", "name", "type", "date", "kind", "status"}
    assert client.get(f"/api/entries/{none}/case").json() == {"case_number": "", "entries": []}
    assert len(client.get(f"/api/entries/{other}/case").json()["entries"]) == 1


def test_mirror_follows_and_compares_two_entries(client, modern_info):
    a, b = _upload(client, modern_info)["id"], _upload(client, modern_info)["id"]
    sid = next(s["id"] for s in client.get(f"/api/entries/{a}/tree").json() if s["id"] is not None)
    assert client.get("/api/mirror/diff", params={"a": f"{a}:{sid}", "b": f"{b}:{sid}"}).json() == {"blocks": [], "too_big": False}
    r = client.get("/api/mirror/time", params={"a": f"{a}:{sid}", "b": f"{b}:{sid}", "line": 1}).json()
    assert set(r) >= {"time", "line"}
    assert client.get("/api/mirror/diff", params={"a": "x", "b": f"{b}:1"}).status_code == 400
    assert client.get("/api/mirror/diff", params={"a": f"{a}:999999", "b": f"{b}:1"}).status_code == 404
