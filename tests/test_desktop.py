import socket
from pathlib import Path

from cpinfo_viewer import desktop


def test_settings_use_local_app_data_on_windows(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "AppData" / "Local")}
    s = desktop.desktop_settings(env, windows=True)
    base = tmp_path / "AppData" / "Local" / "cpinfo-viewer"
    assert s.data_dir == base / "data" and s.global_dir == base / "global_profile"
    assert s.host == "127.0.0.1" and s.port == 4434     # this computer only, unless told otherwise


def test_settings_elsewhere_and_overrides(tmp_path):
    s = desktop.desktop_settings({"HOME": str(tmp_path)}, windows=False)
    assert s.data_dir == tmp_path / ".local" / "share" / "cpinfo-viewer" / "data"
    s = desktop.desktop_settings({"HOME": str(tmp_path), "CPV_HOST": "0.0.0.0", "CPV_PORT": "9000",
                                  "CPV_DATA_DIR": str(tmp_path / "d")}, windows=False)
    assert (s.host, s.port, s.data_dir) == ("0.0.0.0", 9000, tmp_path / "d")


def test_global_profile_seeded_once_and_never_overwritten(tmp_path):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    (bundled / "Categories.user.xml").write_text("<categories/>")
    (bundled / "README.md").write_text("readme")
    target = tmp_path / "global_profile"
    assert desktop.seed_global(bundled, target) is True
    assert (target / "Categories.user.xml").read_text() == "<categories/>"
    (target / "Categories.user.xml").write_text("<categories><Mine/></categories>")   # edited in the browser
    assert desktop.seed_global(bundled, target) is False
    assert "Mine" in (target / "Categories.user.xml").read_text()


def test_already_running_detects_nothing_on_a_free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert desktop.already_running("127.0.0.1", port) is False


def test_browser_url_uses_localhost_for_wildcard_host():
    assert desktop.browser_url("0.0.0.0", 4434) == "http://127.0.0.1:4434/"
    assert desktop.browser_url("10.1.2.3", 9000) == "http://10.1.2.3:9000/"
