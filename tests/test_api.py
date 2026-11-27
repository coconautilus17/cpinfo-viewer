import io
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
    assert client.get("/api/health").json() == {"ok": True, "builtin": "starter", "storage": []}


def test_index_html_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "cpinfo-viewer" in r.text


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
    r = client.post("/api/entries", params={"filename": "x.info"}, content=b"%PDF-1.4\n" * 100)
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
    assert page.status_code == 200 and "cpinfo-viewer" in page.text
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
