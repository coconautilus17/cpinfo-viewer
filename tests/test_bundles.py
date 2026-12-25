"""An archive holding several cpinfos (a customer's bundle zip) becomes one entry per cpinfo; the other members attach
to the cpinfo in the same or an ancestor folder, then by host; the rest make one collection. Made-up content."""
import io
import json
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from cpinfo_viewer import bundles
from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio
from tests.fixtures import archives as A

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


def cpinfo_tgz(modern_info: Path, host: str) -> bytes:
    data = modern_info.read_text().replace("synthetic-gw", host).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        ti = tarfile.TarInfo(f"{host}.info")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def ck(host: str) -> bytes:
    return A.tar_bytes({"cpsdc_metadata.json": json.dumps({"host_name": host}).encode(),
                        "var/log/messages": A.SYSLOG.format(host=host).encode()})


def zip_of(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


@pytest.fixture
def lib(tmp_path):
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: xmlio.load_dir(STARTER))
    yield lb
    lb.close()


def _ready(lib, ids, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        es = [lib.get(i) for i in ids]
        if all(e.status != "indexing" for e in es):
            return es
        time.sleep(0.2)
    raise AssertionError("still indexing")


def test_detects_cpinfos_inside(tmp_path, modern_info):
    z = zip_of(tmp_path / "Case_Logs.zip", {"bundle/fw1/File_name.info.tar.gz": cpinfo_tgz(modern_info, "gw-a-1"),
                                             "bundle/fw1/notes.txt": b"x\n"})
    assert bundles.cpinfos("Case_Logs.zip", z) == ["bundle/fw1/File_name.info.tar.gz"]
    plain = zip_of(tmp_path / "logs.zip", {"var/log/messages": b"x\n"})
    assert bundles.cpinfos("logs.zip", plain) == []
    # a cpinfo upload itself is never a bundle, whatever it holds
    assert bundles.cpinfos("x.info.tar.gz", z) == []


def test_bundle_becomes_one_entry_per_cpinfo(lib, tmp_path, modern_info):
    z = zip_of(tmp_path / "Case_Logs.zip", {
        "bundle/fw1/File_name.info.tar.gz": cpinfo_tgz(modern_info, "gw-a-1"),
        "bundle/fw1/CK_A_Jan_01_2026_10_00_00_aaa.tgz": ck("gw-a-1"),
        "bundle/fw2/File_name.info.tar.gz": cpinfo_tgz(modern_info, "gw-b-1"),
        "bundle/fw2/CK_B_Jan_01_2026_10_00_00_bbb.tgz": ck("gw-b-1"),
        "bundle/fw2/sub/extra.log": b"in a subfolder of fw2\n"})
    first = lib.adopt("Case_Logs.zip", z, case_number="7-0000000009", nickname="Cluster")
    ids = first.bundle
    assert len(ids) == 2 and first.id == ids[0]
    es = sorted(_ready(lib, ids), key=lambda e: e.filename)
    assert [e.filename for e in es] == ["fw1/File_name.info.tar.gz", "fw2/File_name.info.tar.gz"]
    assert all(e.status == "ready" and e.kind == "cpinfo" and e.case_number == "7-0000000009" for e in es)
    assert [e.facts["Hostname"] for e in es] == ["gw-a-1", "gw-b-1"]
    a, b = es
    assert [x["kind"] for x in a.attachments] == ["cpsdc"]
    assert sorted(x["kind"] for x in b.attachments) == ["cpsdc", "generic"]     # the deepest folder match: fw2
    assert len(lib.list()) == 2                                                # no collection entry


def test_leftovers_go_by_host_then_to_one_collection(lib, tmp_path, modern_info):
    z = zip_of(tmp_path / "mixed.zip", {
        "fw1/a.info.tar.gz": cpinfo_tgz(modern_info, "gw-a-1"),
        "loose/CK_A_Jan_01_2026_10_00_00_aaa.tgz": ck("gw-a-1"),          # no folder match: host gw-a-1
        "loose/other.tgz": A.tar_bytes({"var/log/messages": A.SYSLOG.format(host="gw-zzz").encode()})})
    first = lib.adopt("mixed.zip", z)
    (a,) = _ready(lib, first.bundle)
    end = time.time() + 60
    while time.time() < end and len(lib.list()) < 2:
        time.sleep(0.2)
    a = _ready(lib, [a.id])[0]
    assert [x["kind"] for x in a.attachments] == ["cpsdc"]
    rest = [e for e in lib.list() if e.id != a.id]
    assert len(rest) == 1 and _ready(lib, [rest[0].id])[0].kind == "collection"


def test_api_answers_with_the_entries(tmp_path, modern_info):
    from fastapi.testclient import TestClient
    from cpinfo_viewer.app import create_app
    z = zip_of(tmp_path / "b.zip", {"x/one.info.tar.gz": cpinfo_tgz(modern_info, "gw-a-1"),
                                     "y/two.info.tar.gz": cpinfo_tgz(modern_info, "gw-b-1")})
    with TestClient(create_app(Settings(data_dir=tmp_path / "data"))) as c:
        r = c.post("/api/entries", params={"filename": "b.zip"}, content=z.read_bytes())
        assert r.status_code == 201
        d = r.json()
        assert d["bundle"] is True and len(d["entries"]) == 2 and d["id"] == d["entries"][0]


def test_a_tar_of_machine_folders_is_a_bundle_one_folder_is_not(tmp_path, modern_info):
    import tarfile as T
    def tar(name, files):
        p = tmp_path / name
        with T.open(p, "w") as tf:
            for n, data in files.items():
                ti = T.TarInfo(n); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
        return p
    two = tar("two.tar", {"fw1/a.info.tar.gz": cpinfo_tgz(modern_info, "a"), "fw2/b.info.tar.gz": cpinfo_tgz(modern_info, "b")})
    assert len(bundles.cpinfos("two.tar", two)) == 2
    vsx = tar("h_vsx_20261208_1800.tar", {"h_vsx_20261208_1800/h_vs0.info": b"x", "h_vsx_20261208_1800/h_vs1.info": b"y"})
    assert bundles.cpinfos(vsx.name, vsx) == []
    mds = tar("h_mds_20261207_2229.tar", {"x/h.info.gz": b"x", "x/domains.tgz": b"y"})
    assert bundles.cpinfos(mds.name, mds) == []
