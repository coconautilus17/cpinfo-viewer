import json
from pathlib import Path

import pytest

from conftest import samples_dir
from cpinfo_viewer.index import IndexDB, build_index
from cpinfo_viewer.rules import categories, facts, general_info, tables, viewers, xmlio
from cpinfo_viewer.rules.model import AutoSpec, Category, Condition, InfoItem, SectionMatcher, TableRule, ViewerRule
from cpinfo_viewer.rules.tables import Table, Unstructured

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


@pytest.fixture(scope="module")
def idx(modern_info, tmp_path_factory):
    db = tmp_path_factory.mktemp("ev") / "index.db"
    build_index(modern_info, db)
    return IndexDB(db, modern_info)


def _sec(idx, name):
    return [s for s in idx.sections() if s.name == name][0]


def test_general_info_dv_line_semantics(idx):
    items = [InfoItem("Device", "Version", "FireWall-1 Version Information", 4,
                      r"This is Check Point's software version\ +(\S+).*", False, [])]
    assert general_info.evaluate(items, idx) == {"Device": [("Version", "R82")]}


def test_scan_without_line_takes_first_match(idx):
    items = [InfoItem("Health", "/ In Use", "df -k", None, r".+\s+(\d+\%)\s+\/$", False, [])]
    assert general_info.evaluate(items, idx) == {"Health": [("/ In Use", "54%")]}


def test_conditions_and_append(idx):
    def t(line, key, text):
        return InfoItem("Device", "Type", "FW1", line, "(.*)", True, [Condition("Exactly", key, text)])
    items = [t(7, "key:  FireWall         1", "Gateway"), t(11, "key:  Management       1", "Management"),
             t(15, "key:  VSX            1", "VSX")]
    assert general_info.evaluate(items, idx) == {"Device": [("Type", "Gateway, Management")]}


def test_not_contains_condition(idx):
    item = InfoItem("Device", "Primary", "FW1", 12, "(.*)", False,
                    [Condition("Exactly", "key: Primary 1", "Yes"), Condition("NotContains", "key: Primary 1", "No")])
    assert general_info.evaluate([item], idx) == {"Device": [("Primary", "Yes")]}


def test_missing_section_or_no_match_omitted(idx):
    items = [InfoItem("Device", "X", "no such section", None, "(.*)", False, []),
             InfoItem("Device", "Y", "uptime", None, "zzz(\\d+)", False, [])]
    assert general_info.evaluate(items, idx) == {}


def test_first_match_wins_without_append(idx):
    items = [InfoItem("F", "Version", "General Info", None, r"^Version:\s*(\S+)", False, []),
             InfoItem("F", "Version", "FireWall-1 Version Information", 4, r"version\s+(\S+)", False, [])]
    assert general_info.evaluate(items, idx) == {"F": [("Version", "R82")]}


def test_category_manual_regex(idx):
    c = Category("Net", [SectionMatcher("^ethtool", True), SectionMatcher("netstat -nap")])
    names = [idx.sections()[i].name for i in categories.resolve(c, idx)]
    assert names == ["ethtool", "ethtool eth0", "ethtool eth1", "netstat -nap"]


def test_category_auto_by_path(idx):
    c = Category("VPN", [], AutoSpec(["vpn", "ike"]))
    names = [idx.sections()[i].name for i in categories.resolve(c, idx)]
    assert "/opt/CPsuite-R82/fw1/log/vpnd.elg" in names


def test_category_auto_content_min_hits(idx):
    c1 = Category("Msg", [], AutoSpec(["synthetic-gw"], match_content=True, min_hits=1))
    c2 = Category("Msg", [], AutoSpec(["synthetic-gw"], match_content=True, min_hits=50))
    hosts = {idx.sections()[i].name for i in categories.resolve(c1, idx)}
    assert {"hostname", "/var/log/messages"} <= hosts
    assert categories.resolve(c2, idx) == []


def test_table_regex_with_headers(idx):
    rule = TableRule("netstat -nap", r"^(tcp6?|Proto)\s+(\d+|Recv-Q)\s+(\d+|Send-Q)\s+(Local Address|\S+)\s+"
                     r"(Foreign Address|\S+)\s+([A-Z_]*)\s*(.*)$",
                     [], ["Proto", "Recv-Q", "Send-Q", "Local", "Foreign", "State", "PID/Program"])
    blocks = tables.render(idx.text(_sec(idx, "netstat -nap").id).split("\n"), rule)
    t = [b for b in blocks if isinstance(b, Table)][0]
    assert len(t.headers) == 7 and t.rows[0][0] == "Proto" and t.rows[1][6] == "2001/fwm"


def test_table_regex_first_row_headers_when_none(idx):
    rule = TableRule("df -k", r"^(\S+)\s+(\d+|1K-blocks)\s+(\d+|Used)\s+(\d+|Available)\s+(\d+%|Use%)\s+(.+)$")
    t = [b for b in tables.render(idx.text(_sec(idx, "df -k").id).split("\n"), rule) if isinstance(b, Table)][0]
    assert t.headers[0] == "Filesystem" and t.rows[0][5] == "/"


def test_table_separator(idx):
    rule = TableRule("Hotfix versions", None, [";"], ["File", "Version", "Name", "Module", "Comment"])
    t = [b for b in tables.render(idx.text(_sec(idx, "Hotfix versions").id).split("\n"), rule)
         if isinstance(b, Table)][0]
    assert t.rows[0][:2] == ["fw1_wrapper_HOTFIX_R82_JHF_T42", "998000042"]


def test_whitespace_separator_splits_tabs(idx):
    rule = TableRule("CP components", None, [" "], [])
    t = [b for b in tables.render(idx.text(_sec(idx, "CP components").id).split("\n"), rule)
         if isinstance(b, Table)][0]
    assert t.headers[0] == "CPshared                 :"
    assert t.rows[0][:3] == ["MGMT                     :", "Yes", "Ver:6.0"]


def test_table_heuristic_and_unstructured():
    lines = ["Some intro text here", "", "Name   Size   Used", "a      10     5", "b      20     7", "c      30     9",
             "", "trailing words"]
    blocks = tables.render(lines, None)
    kinds = [type(b).__name__ for b in blocks]
    assert kinds == ["Unstructured", "Table", "Unstructured"]
    t = blocks[1]
    assert t.headers == ["Name", "Size", "Used"] and t.rows[2] == ["c", "30", "9"]


def test_clean_escapes():
    rule = TableRule("top", r"^(\w+)\s+(\d+)$", [], ["Cmd", "Pid"], clean_escapes=True)
    t = tables.render(["\x1b[1mfwk\x1b[0m 12"], rule)[0]
    assert t.rows == [["fwk", "12"]]


def test_table_rule_for_last_wins_and_applies_to_all_duplicates(idx):
    rules = [TableRule("ethtool eth0", r"^(a)"), TableRule("ethtool eth0", r"^(Settings)\s+(.*)$")]
    assert tables.rule_for("ethtool eth0", rules).regex == r"^(Settings)\s+(.*)$"
    secs = [s for s in idx.sections() if s.name.startswith("ethtool eth")]
    assert all(tables.rule_for(s.name, [TableRule(s.name, "x")]) is not None for s in secs)


def test_default_viewer_sqlite_regex(idx):
    rules = [ViewerRule(r"\.(?:sqlite|SQLITE|db|DB)\.UUE$", "Sqlite Viewer", True)]
    s = _sec(idx, "/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE")
    assert viewers.default_for(s, rules, []) == "Sqlite Viewer"
    assert viewers.default_for(_sec(idx, "uptime"), rules, []) == "Text Viewer"
    # DV 10.11: "Table Viewer no longer opens by default"; a table rule alone does not change the default
    assert viewers.default_for(_sec(idx, "df -k"), rules, [TableRule("df -k", "x")]) == "Text Viewer"
    assert viewers.default_for(_sec(idx, "df -k"), [ViewerRule("df -k", "Table Viewer")], []) == "Table Viewer"


def test_facts_extract(idx):
    rs = xmlio.load_dir(STARTER)
    assert facts.extract(rs, idx) == {"Hostname": "synthetic-gw", "Type": "Management", "Version": "R82",
                                      "Date": "Thu Jan  1 10:00:00 IST 2026", "Model": "Check Point Open Server",
                                      "Platform": "VM · VMware"}


def test_starter_general_info(idx):
    gi = general_info.evaluate(xmlio.load_dir(STARTER).info, idx)
    assert dict(gi["Device"])["Up time"] == "3 days"
    assert dict(gi["Health"])["/ in use"] == "54%"


_EXP = samples_dir() and samples_dir() / "expected.json"


@pytest.mark.skipif(not (_EXP and _EXP.exists() and samples_dir() and (samples_dir() / "dv-config").is_dir()),
                    reason="needs CPINFO_SAMPLES_DIR with expected.json and dv-config/")
def test_real_samples_match_hand_read_values(tmp_path):
    expected = json.loads(_EXP.read_text())
    dv = xmlio.load_dir(samples_dir() / "dv-config")
    starter = xmlio.load_dir(STARTER)
    for rel, exp in expected.items():
        info = samples_dir() / rel
        build_index(info, tmp_path / "r.db")
        idx = IndexDB(tmp_path / "r.db", info)
        got = {tab: dict(pairs) for tab, pairs in general_info.evaluate(dv.info, idx).items()}
        for tab, kv in exp["dv_general_info"].items():
            for k, v in kv.items():
                assert got.get(tab, {}).get(k) == v, (rel, tab, k, got.get(tab, {}).get(k))
        assert facts.extract(starter, idx) == exp["facts"]


def test_category_tolerant_members_and_explain(idx):
    c = Category("T", [SectionMatcher("HOSTNAME"), SectionMatcher("Log configuratoin")], None)
    names = {idx.sections()[i].name for i in categories.resolve(c, idx)}
    assert names == {"hostname", "Log configuratioin"}
    why = categories.explain(c, idx)
    by_name = {idx.sections()[i].name: w for i, w in why.items()}
    assert by_name["hostname"] == "case: HOSTNAME"
    assert by_name["Log configuratioin"].startswith("typo: ")


def test_table_rule_tolerant(idx):
    rules = [TableRule("NETSTAT  -NAP", r"^(tcp)\s+(\d+)")]
    assert tables.rule_for("netstat -nap", rules, categories.name_index(idx)) is rules[0]
    assert tables.rule_for("netstat -nap", rules) is None  # without the index: exact only


def test_general_info_tolerant_section(idx):
    items = [InfoItem("D", "Host", "HostName", 7, r"^(\S+)", False, [])]
    assert general_info.evaluate(items, idx) == {"D": [("Host", "synthetic-gw")]}


def _names(idx, cat):
    return [idx.sections()[i].name for i in categories.resolve(cat, idx)]


def test_auto_whole_words_vs_anywhere(idx):
    # whole words: separators are anything not a letter or digit ("eth" is not a word in "ethtool eth0")
    assert _names(idx, Category("x", [], AutoSpec([], words=["eth0"]))) == ["ethtool eth0"]
    assert _names(idx, Category("x", [], AutoSpec([], words=["eth"]))) == []
    assert "/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE" in _names(idx, Category("x", [], AutoSpec([], words=["sqlite"])))
    # anywhere in the name (the original picker)
    assert {"ethtool", "ethtool eth0", "ethtool eth1"} <= set(_names(idx, Category("x", [], AutoSpec(["eth"]))))


def test_exclusions_remove_auto_picks_but_not_hand_picks(idx):
    c = Category("Net", [SectionMatcher("netstat -nap")], AutoSpec(["ethtool", "netstat"]),
                 exclude=["ethtool eth1", "netstat -nap"])
    assert _names(idx, c) == ["ethtool", "ethtool eth0", "netstat -nap"]
    ex = categories.excluded(c, idx)
    assert [(idx.sections()[i].name, why) for i, why in ex.items()] == [("ethtool eth1", "name: ethtool")]


def test_global_profile_build_jumbo_kernel(tmp_path):
    # shaped like an R82 cpinfo: "show version all" and the cpinfo -y "Hotfix versions" are subsections
    eq, dash = "=" * 46, "-" * 24
    text = "\n".join([
        eq, "Gaia", eq, "", dash, "show version all", dash,
        "CLINFR0771  Config lock is owned by admin. Use the command 'lock database override' to acquire the lock.",
        "Product version Check Point Gaia R82", "OS build 779", "OS kernel version 4.18.0-372.9.1cpx86_64",
        "OS edition 64-bit", "",
        eq, "Versions", eq, "", dash, "Hotfix versions", dash,
        "[CPshared]", "\tHOTFIX_R82_JUMBO_HF_MAIN\tTake:  132", "[CPUpdates]",
        "\tBUNDLE_CME_AUTOUPDATE\tTake:  332", "\tBUNDLE_R82_JUMBO_HF_MAIN\tTake:  132", ""])
    info = tmp_path / "r82.info"
    info.write_text(text)
    build_index(info, tmp_path / "i.db")
    ix = IndexDB(tmp_path / "i.db", info)
    shipped = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "global_profile"
    items = xmlio.load_overrides_dir(shipped).info
    assert general_info.evaluate(items, ix)["Device"] == [
        ("Build", "779"), ("Jumbo Take", "132"), ("Kernel", "4.18.0-372.9.1cpx86_64")]


def test_hidden_info_line_left_out_but_listed_with_include_hidden(idx):
    v = InfoItem("Device", "Version", "FireWall-1 Version Information", 4,
                 r"This is Check Point's software version\ +(\S+).*", False, [])
    hid = InfoItem("Device", "Kernel", "uname -a", None, r"^Linux\s+\S+\s+(\S+)", False, [], hidden=True)
    assert general_info.evaluate([v, hid], idx) == {"Device": [("Version", "R82")]}
    assert general_info.evaluate_all([v, hid], idx) == {
        "Device": [("Version", "R82", False), ("Kernel", "4.18.0-372.9.1cpx86_64", True)]}
    assert general_info.evaluate([hid], idx) == {}          # a tab with only hidden lines disappears


def test_global_profile_hides_management_version():
    shipped = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "global_profile"
    mv = [i for i in xmlio.load_overrides_dir(shipped).info if i.label == "Management Version"]
    assert mv and all(i.hidden for i in mv)
    text = xmlio.dump_dir(xmlio.load_overrides_dir(shipped), user=True)["GeneralInfo.user.xml"]
    assert 'hidden="true"' in text and text.count('hidden=') == 1   # round-trips, only on the hidden line
