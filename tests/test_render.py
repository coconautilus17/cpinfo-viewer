"""HTML sections rendered in a sandboxed frame: scripts may run, but with no access to the viewer. Made-up data."""
import io
import tarfile
import time

from fastapi.testclient import TestClient

from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings

REPORT = ("<html><head><style>.Red{color:#e54848}</style></head><body><h1 class='Red'>Report</h1>"
          "<a href='https://support.checkpoint.com/results/sk/sk000001'>sk000001</a>"
          "<script>document.title='x'</script></body></html>\n")


def _tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in members.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _sections(c, eid):
    out = {}
    def walk(x):
        if isinstance(x, dict):
            if x.get("id") is not None:
                out[x.get("path") or x["name"]] = x["id"]
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(c.get(f"/api/entries/{eid}/tree").json())
    return out


def test_html_section_renders_sandboxed_and_other_sections_do_not(tmp_path):
    data = _tar({"logs/report_1.html": REPORT.encode(), "logs/notes.txt": b"plain text\n"})
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))) as c:
        eid = c.post("/api/entries", params={"filename": "bundle.tgz"}, content=data).json()["id"]
        for _ in range(400):
            if c.get(f"/api/entries/{eid}").json()["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        secs = _sections(c, eid)
        html = next(v for k, v in secs.items() if k.endswith("report_1.html"))
        txt = next(v for k, v in secs.items() if k.endswith("notes.txt"))
        r = c.get(f"/api/entries/{eid}/sections/{html}/render")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        csp = r.headers["content-security-policy"]
        assert "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox" in csp and "allow-same-origin" not in csp
        assert "default-src 'none'" in csp and "img-src data:" in csp
        assert r.headers["x-content-type-options"] == "nosniff"
        body = r.text
        assert body.startswith("<html><head><base target=\"_blank\">") and "<h1 class='Red'>Report</h1>" in body
        assert "------" not in body                                     # no section title banner
        assert c.get(f"/api/entries/{eid}/sections/{txt}/render").status_code == 404
