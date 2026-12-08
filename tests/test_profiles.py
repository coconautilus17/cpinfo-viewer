import os
import io
import zipfile
from pathlib import Path

import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.profiles import ProfileStore
from cpinfo_viewer.rules.model import AutoSpec, Category, RuleError, Ruleset, SectionMatcher

DV = Path(os.environ.get("CPV_DEFAULTS_DIR") or "/nonexistent")   # DiagnosticsView XMLs (private), opt-in


@pytest.fixture
def store(tmp_path):
    return ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=None))


def _cat(name, *members, auto=None):
    return Ruleset(categories=[Category(name, [SectionMatcher(m) for m in members], auto)])


def test_default_readonly(store):
    lst = store.list()
    assert [p["name"] for p in lst[:2]] == ["global", "default"] and lst[1]["readonly"]
    with pytest.raises(PermissionError):
        store.save("default", _cat("X"))
    with pytest.raises(PermissionError):
        store.delete("default")


def test_builtin_is_starter_without_defaults_dir(store):
    assert store.builtin_source() == "starter"
    assert "VPN" in [c.name for c in store.builtin().categories]


@pytest.mark.skipif(not DV.is_dir(), reason="no DV config")
def test_builtin_prefers_checkpoint_dir(tmp_path):
    s = ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=DV))
    assert s.builtin_source() == "checkpoint"
    rs = s.builtin()
    assert "Machine HW Info" in [c.name for c in rs.categories]
    assert {f.label for f in rs.facts} >= {"Hostname", "Version"}  # facts always come from the starter


def test_create_save_get_merges(store):
    store.create("alice")
    v = store.save("alice", _cat("Memory", "my section"))
    assert v == 1
    mem = [c for c in store.get("alice").categories if c.name == "Memory"][0]
    assert "my section" in [m.name for m in mem.members] and "df -k" in [m.name for m in mem.members]
    assert store.overrides("alice").categories[0].name == "Memory"


def test_create_copy_from_other_profile(store):
    store.create("a")
    store.save("a", _cat("Mine", "x"))
    store.create("b", copy_from="a")
    assert [c.name for c in store.overrides("b").categories] == ["Mine"]


def test_history_and_restore(store):
    store.create("t")
    store.save("t", _cat("One", "a"))
    store.save("t", _cat("Two", "b"))
    assert [h["version"] for h in store.history("t")] == [2, 1]
    v = store.restore("t", 1)
    assert v == 3 and [c.name for c in store.overrides("t").categories] == ["One"]


def test_last_write_wins_keeps_both_in_history(store):
    store.create("shared")
    store.save("shared", _cat("FromZiv", "a"))
    store.save("shared", _cat("FromAlice", "b"))
    assert [c.name for c in store.overrides("shared").categories] == ["FromAlice"]
    assert len(store.history("shared")) == 2


def test_import_export_roundtrip(store):
    store.create("x")
    store.save("x", _cat("My VPN", "^ike", auto=AutoSpec(["vpn"], True, 4)))
    blob = store.export_xml("x")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        files = {n: z.read(n).decode() for n in z.namelist()}
    assert "Categories.user.xml" in files
    store.create("y")
    store.import_xml("y", files)
    c = store.overrides("y").categories[0]
    assert c.name == "My VPN" and c.auto == AutoSpec(["vpn"], True, 4)


def test_save_rejects_invalid_regex(store):
    store.create("t")
    bad = Ruleset(categories=[Category("Bad", [SectionMatcher("([", True)])])
    with pytest.raises(RuleError):
        store.save("t", bad)
    assert store.history("t") == []


def test_bad_profile_name_rejected(store):
    for name in ["", "a b", "../x", "x" * 41, "default"]:
        with pytest.raises(ValueError):
            store.create(name)


def test_rename_and_delete(store):
    store.create("old")
    store.save("old", _cat("A", "a"))
    store.rename("old", "new")
    assert [c.name for c in store.overrides("new").categories] == ["A"]
    store.delete("new")
    assert [p["name"] for p in store.list()] == ["global", "default"]
    with pytest.raises(KeyError):
        store.get("new")


# ---------- the shared global profile (files in the repo, shipped with the app) ----------
@pytest.fixture
def gstore(tmp_path):
    g = tmp_path / "global"
    g.mkdir()
    return ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=None, global_dir=g)), g


def test_global_is_listed_first_and_editable(gstore):
    store, _g = gstore
    first = store.list()[0]
    assert first["name"] == "global" and first["readonly"] is False and first["shared"] is True


def test_global_saves_to_files_with_history(gstore):
    store, g = gstore
    v = store.save("global", _cat("SIC", "cpca"))
    assert v == 1 and (g / "Categories.user.xml").is_file()
    assert "SIC" in (g / "Categories.user.xml").read_text()
    assert [c.name for c in store.overrides("global").categories] == ["SIC"]
    store.save("global", _cat("SIC", "cpca", "sic_attempts_details.C"))
    store.restore("global", 1)
    assert [m.name for m in store.overrides("global").categories[0].members] == ["cpca"]
    assert [h["version"] for h in store.history("global")] == [3, 2, 1]
    store.save("global", Ruleset())   # emptied: no stale part files left behind
    assert not (g / "Categories.user.xml").exists()


def test_global_follows_the_files_on_disk(gstore):
    # a `git pull` that changes the files is picked up without a restart
    store, g = gstore
    store.save("global", _cat("SIC", "cpca"))
    from cpinfo_viewer.rules import xmlio
    for name, text in xmlio.dump_dir(_cat("VPN", "vpnd"), user=True).items():
        (g / name).write_text(text)
    assert [c.name for c in store.get("global").categories][-1] == "VPN"


def test_global_name_is_reserved(gstore):
    store, _g = gstore
    store.create("mine")
    for bad in (lambda: store.create("global"), lambda: store.rename("mine", "global")):
        with pytest.raises(ValueError):
            bad()
    for bad in (lambda: store.delete("global"), lambda: store.rename("global", "x")):
        with pytest.raises(PermissionError):
            bad()


def test_global_readonly_when_folder_not_writable(tmp_path):
    g = tmp_path / "ro"
    g.mkdir()
    g.chmod(0o555)
    try:
        store = ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=None, global_dir=g))
        assert store.list()[0]["readonly"] is True
        with pytest.raises(PermissionError, match="CPV_GLOBAL_DIR"):
            store.save("global", _cat("X", "y"))
    finally:
        g.chmod(0o755)


def test_rename_into_global_moves_content(gstore):
    store, g = gstore
    store.create("alice")
    store.save("alice", _cat("SIC", "cpca"))
    store.adopt_into_global("alice")
    assert [c.name for c in store.overrides("global").categories] == ["SIC"]
    assert "alice" not in [p["name"] for p in store.list()]
    assert (g / "Categories.user.xml").is_file()


def test_global_dir_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CPV_GLOBAL_DIR", str(tmp_path / "gg"))
    assert Settings.from_env().global_dir == tmp_path / "gg"


def test_global_keeps_override_flags(gstore):
    store, _g = gstore
    store.save("global", Ruleset(categories=[Category("Memory", [SectionMatcher("free")], replace=True),
                                             Category("Upgrade", hidden=True)]))
    assert [(c.name, c.replace, c.hidden) for c in store.overrides("global").categories] == \
        [("Memory", True, False), ("Upgrade", False, True)]


def test_global_folder_outside_the_app_is_seeded_with_the_shipped_profile(tmp_path):
    # a container or install that keeps the global profile in its data folder starts from the shipped rules,
    # including when the folder exists but is empty (a fresh volume or bind mount)
    from cpinfo_viewer import config
    GLOBAL_DIR = config.GLOBAL_DIR   # the shipped folder (a temp copy in tests)
    (GLOBAL_DIR / "Categories.user.xml").write_text('<?xml version="1.0"?><Categories/>')
    target = tmp_path / "d" / "global_profile"
    target.mkdir(parents=True)
    s = ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=None, global_dir=target))
    shipped = sorted(p.name for p in GLOBAL_DIR.glob("*.user.xml"))
    assert shipped and sorted(p.name for p in target.glob("*.user.xml")) == shipped
    assert s.readonly("global") is False


def test_seeding_never_overwrites_edits(tmp_path):
    from cpinfo_viewer.profiles import seed_global
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    (bundled / "Categories.user.xml").write_text("<categories/>")
    target = tmp_path / "g"
    target.mkdir()
    assert seed_global(bundled, target) is True
    (target / "Categories.user.xml").write_text("<categories><Mine/></categories>")
    assert seed_global(bundled, target) is False
    assert "Mine" in (target / "Categories.user.xml").read_text()


def test_unreadable_defaults_dir_is_reported_in_words_and_not_claimed(tmp_path):
    dv = tmp_path / "dv"
    dv.mkdir()
    (dv / "Categories.xml").write_text('<?xml version="1.0"?><Categories/>')
    (dv / "Categories.xml").chmod(0)
    try:
        s = ProfileStore(Settings(data_dir=tmp_path / "d", defaults_dir=dv))
        assert s.builtin_source() == "unreadable"
        with pytest.raises(PermissionError) as e:
            s.builtin()
        assert "chmod -R a+rX" in str(e.value) and str(dv) in str(e.value)
    finally:
        (dv / "Categories.xml").chmod(0o644)


def test_base_version_conflict(store):
    store.create("p")
    assert store.version("p") == 0
    v1 = store.save("p", _cat("A"), base_version=0)
    assert v1 == 1 and store.version("p") == 1
    from cpinfo_viewer.profiles import Conflict
    with pytest.raises(Conflict, match="version 1, not 0"):
        store.save("p", _cat("B"), base_version=0)
    assert [c.name for c in store.overrides("p").categories] == ["A"]
    assert store.save("p", _cat("B")) == 2          # no base_version: last write wins, as before


def test_put_and_delete_one_category(store):
    store.create("p")
    store.save("p", Ruleset(categories=[Category("A"), Category("B")]))
    v = store.put_category("p", Category("A", [SectionMatcher("x", regex=True)], replace=True), base_version=1)
    cats = {c.name: c for c in store.overrides("p").categories}
    assert v == 2 and set(cats) == {"A", "B"} and cats["A"].members[0].regex and cats["A"].replace
    store.put_category("p", Category("A2"), replaces="A")                  # rename
    assert sorted(c.name for c in store.overrides("p").categories) == ["A2", "B"]
    store.delete_category("p", "B")
    assert [c.name for c in store.overrides("p").categories] == ["A2"]
    with pytest.raises(KeyError):
        store.delete_category("p", "B")
    with pytest.raises(RuleError):
        store.put_category("p", Category("bad", [SectionMatcher("x(", regex=True)]))


def test_hide_and_show_a_general_info_line(store):
    from cpinfo_viewer.rules.model import InfoItem
    base = [i for i in store.builtin().info if (i.tab, i.label) == ("Device", "Version")]
    assert base, "the starter rules have Device/Version"
    store.create("p")
    v = store.set_info_hidden("p", "Device", "Version", True, base_version=0)
    mine = [i for i in store.overrides("p").info if i.label == "Version"]
    assert v == 1 and len(mine) == len(base) and all(i.hidden for i in mine)
    assert not any(i.label == "Version" and not i.hidden for i in store.get("p").info)
    store.set_info_hidden("p", "Device", "Version", False)      # only hid a built-in line: override dropped
    assert store.overrides("p").info == []
    own = InfoItem("Device", "Mine", "uname -a", None, "(.*)", hidden=True)
    store.save("p", Ruleset(info=[own]))
    store.set_info_hidden("p", "Device", "Mine", False)          # its own line: kept, shown
    assert [(i.label, i.hidden) for i in store.overrides("p").info] == [("Mine", False)]
    with pytest.raises(KeyError):
        store.set_info_hidden("p", "Device", "Nope", True)
