import os
from pathlib import Path

import pytest

from cpinfo_viewer.rules import xmlio
from cpinfo_viewer.rules.model import (AutoSpec, Category, InfoItem, RuleError, Ruleset, SectionMatcher,
                                       TableRule, ViewerRule, from_dict, pyre, to_dict, validate)

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
DV = os.environ.get("CPV_DEFAULTS_DIR")


def test_load_starter_profile():
    rs = xmlio.load_dir(STARTER)
    names = [c.name for c in rs.categories]
    assert {"Performance", "Memory", "Networking", "Upgrade", "Management Server", "Health", "VPN"} <= set(names)
    vpn = [c for c in rs.categories if c.name == "VPN"][0]
    assert vpn.auto and "ike" in vpn.auto.keywords
    assert {f.label for f in rs.facts} >= {"Hostname", "Type", "Version", "Date", "Model"}
    assert rs.info and rs.tables and rs.viewers
    validate(rs)


@pytest.mark.skipif(not DV, reason="CPV_DEFAULTS_DIR not set")
def test_load_dv_xml():
    rs = xmlio.load_dir(Path(DV))
    assert len(rs.categories) == 9
    assert "Machine HW Info" in [c.name for c in rs.categories]
    fw1_types = [i for i in rs.info if i.section == "FW1" and i.label == "Type"]
    assert len(fw1_types) == 3 and sum(len(i.conditions) for i in fw1_types) == 3
    netstat = [t for t in rs.tables if t.section == "netstat -nap"][0]
    assert len(netstat.headers) == 7
    assert [v.viewer for v in rs.viewers] == ["Sqlite Viewer"] and rs.viewers[0].regex
    validate(rs)  # every DV regex compiles under Python


def test_condition_value_whitespace_from_xml(tmp_path):
    (tmp_path / "GeneralInfo.xml").write_text(
        '<tabs><Device><item label="Type" section="FW1" line="7" regex="(.*)" append="true">'
        '<condition type="Exactly" value="key:\t FireWall\t\t1" text="Gateway"/></item></Device></tabs>')
    rs = xmlio.load_dir(tmp_path)
    assert rs.info[0].conditions[0].value == "key:  FireWall  1"


def test_merge_user_overrides_dv_semantics():
    base = Ruleset(
        categories=[Category("Memory", [SectionMatcher("df -k", False)], None)],
        info=[InfoItem("Device", "Type", "FW1", 7, "(.*)", True, []),
              InfoItem("Device", "Type", "FW1", 11, "(.*)", True, []),
              InfoItem("Device", "Version", "v", 4, "(.*)", False, [])],
        tables=[TableRule("df -k", r"^(\S+)", [], [], False, None)],
        viewers=[ViewerRule("x", "Text Viewer", False)], facts=[])
    over = Ruleset(
        categories=[Category("Memory", [SectionMatcher("free", False)], None),
                    Category("My VPN", [], AutoSpec(["vpn"]))],
        info=[InfoItem("Device", "Type", "General Info", None, "Type: (.*)", False, [])],
        tables=[TableRule("df -k", None, [";"], [], False, None)],
        viewers=[], facts=[])
    m = xmlio.merge(base, over)
    mem = [c for c in m.categories if c.name == "Memory"][0]
    assert [x.name for x in mem.members] == ["df -k", "free"]
    assert "My VPN" in [c.name for c in m.categories]
    types = [i for i in m.info if i.label == "Type"]
    assert len(types) == 1 and types[0].section == "General Info"
    assert [i.label for i in m.info] == ["Type", "Version"]  # replaced in place, order kept
    assert m.tables[0].separators == [";"]


def test_merge_replace_and_hide():
    base = Ruleset(categories=[Category("Memory", [SectionMatcher("df -k", False)], None),
                               Category("Health", [], None)], info=[], tables=[], viewers=[], facts=[])
    over = Ruleset(categories=[Category("Memory", [SectionMatcher("free", False)], None, replace=True),
                               Category("Health", [], None, hidden=True)], info=[], tables=[], viewers=[], facts=[])
    m = xmlio.merge(base, over)
    assert [c.name for c in m.categories] == ["Memory"]
    assert [x.name for x in m.categories[0].members] == ["free"]


def test_auto_attrs_roundtrip(tmp_path):
    rs = Ruleset(categories=[Category("My VPN", [SectionMatcher("^ike", True)],
                                      AutoSpec(["vpn", "ike"], True, 5))], info=[], tables=[], viewers=[], facts=[])
    files = xmlio.dump_dir(rs, user=True)
    assert "Categories.user.xml" in files
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    back = xmlio.load_dir(tmp_path)
    c = back.categories[0]
    assert c.name == "My VPN" and c.auto == AutoSpec(["vpn", "ike"], True, 5)
    assert c.members == [SectionMatcher("^ike", True)]


def test_full_dump_roundtrip(tmp_path):
    rs = xmlio.load_dir(STARTER)
    for name, text in xmlio.dump_dir(rs).items():
        (tmp_path / name).write_text(text)
    assert to_dict(xmlio.load_dir(tmp_path)) == to_dict(rs)


def test_dict_roundtrip():
    rs = xmlio.load_dir(STARTER)
    assert to_dict(from_dict(to_dict(rs))) == to_dict(rs)


def test_invalid_regex_rejected_on_validate():
    rs = Ruleset(categories=[Category("Bad", [SectionMatcher("([", True)], None)], info=[], tables=[],
                 viewers=[], facts=[])
    with pytest.raises(RuleError) as e:
        validate(rs)
    assert "([" in str(e.value) and "Bad" in str(e.value)


def test_dotnet_named_groups_translated():
    assert pyre(r"(?<word>\w+)(?<=a)(?<!b)").pattern == r"(?P<word>\w+)(?<=a)(?<!b)"


def test_matcher_exact_and_regex():
    assert SectionMatcher("df -k", False).matches("df -k")
    assert not SectionMatcher("df -k", False).matches("df -k /opt")
    assert SectionMatcher(r"^ethtool", True).matches("ethtool eth0")


def test_words_and_exclusions_roundtrip_and_merge(tmp_path):
    mine = Category("SIC", [SectionMatcher("cpca")], AutoSpec(["sic"], False, 3, words=["sic", "cpca"]),
                    replace=True, exclude=["/opt/x/basic_types.xsd"])
    files = xmlio.dump_dir(Ruleset(categories=[mine], info=[], tables=[], viewers=[], facts=[]), user=True)
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    c = xmlio.load_dir(tmp_path).categories[0]
    assert c.auto == AutoSpec(["sic"], False, 3, words=["sic", "cpca"]) and c.exclude == ["/opt/x/basic_types.xsd"]
    base = Ruleset(categories=[Category("SIC", [SectionMatcher("old")])], info=[], tables=[], viewers=[], facts=[])
    merged = xmlio.merge(base, Ruleset(categories=[mine], info=[], tables=[], viewers=[], facts=[])).categories[0]
    assert merged.exclude == ["/opt/x/basic_types.xsd"] and merged.auto.words == ["sic", "cpca"]
    from cpinfo_viewer.rules.model import from_dict, to_dict
    assert from_dict(to_dict(Ruleset(categories=[mine]))).categories[0] == mine


def test_override_flags_survive_loading(tmp_path):
    # replace/hidden are override instructions: reading .user.xml files must keep them as written
    over = Ruleset(categories=[Category("Memory", [SectionMatcher("free")], replace=True),
                               Category("Upgrade", hidden=True)], info=[], tables=[], viewers=[], facts=[])
    files = xmlio.dump_dir(over, user=True)
    got = xmlio.load_files(files).categories
    assert [(c.name, c.replace, c.hidden) for c in got] == [("Memory", True, False), ("Upgrade", False, True)]
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    got = xmlio.load_overrides_dir(tmp_path).categories
    assert [(c.name, c.replace, c.hidden) for c in got] == [("Memory", True, False), ("Upgrade", False, True)]
