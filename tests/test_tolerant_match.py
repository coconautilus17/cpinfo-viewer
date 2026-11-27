from cpinfo_viewer.rules.matching import NameIndex

NAMES = ["Compatibility Pkgs files", "CPWD (Watch Dog) information", "ipsctl -a", "FireWall-1 Status",
         "FireWall-1 Status - Anti Malware", "df -k", "df -k /opt/CPsuite-R82/fw1", "uname -a", "Top -B -N 5 -H"]


def test_exact_wins_and_blocks_fallbacks():
    ix = NameIndex(NAMES)
    assert ix.match("FireWall-1 Status") == ({"FireWall-1 Status"}, "exact")
    assert ix.match("df -k") == ({"df -k"}, "exact")  # no prefix widening when exact exists


def test_case_and_space_insensitive():
    assert NameIndex(NAMES).match("top  -b -n 5 -h") == ({"Top -B -N 5 -H"}, "case")


def test_command_with_extra_args():
    assert NameIndex(NAMES).match("ipsctl") == ({"ipsctl -a"}, "prefix")


def test_typo_tolerance():
    ix = NameIndex(NAMES)
    assert ix.match("Comptability Pkgs files") == ({"Compatibility Pkgs files"}, "typo")
    assert ix.match("CPWD (Watch Dog) informaton") == ({"CPWD (Watch Dog) information"}, "typo")


def test_no_false_typo_matches():
    ix = NameIndex(NAMES)
    assert ix.match("fwaccel stats -s") == (set(), None)
    assert ix.match("uname -r") == (set(), None)       # different command, not a typo
    assert ix.match("Show SAM Status") == (set(), None)


def test_regex_unchanged():
    assert NameIndex(NAMES).match(r"^df -k", regex=True) == ({"df -k", "df -k /opt/CPsuite-R82/fw1"}, "regex")
