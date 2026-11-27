from pathlib import Path

import pytest

from conftest import samples_dir
from cpinfo_viewer.parser import parse
from cpinfo_viewer import uue


def _by_name(res, name):
    return [s for s in res.sections if s.name == name]


def test_header_version(modern_info):
    assert parse(modern_info).cpinfo_version == "12.0 Build 912000123"


def test_section_names_and_kinds(modern_info):
    res = parse(modern_info)
    names = [s.name for s in res.sections]
    for n in ["General Info", "CP components", "CP Status", "System Information", "date", "uptime",
              "FW1", "netstat -nap", "Hotfix versions", "/var/log/messages", "/opt/CPsuite-R82/fw1/log/vpnd.elg"]:
        assert n in names, n
    assert names.index("General Info") < names.index("System Information") < names.index("/var/log/messages")
    msgs = _by_name(res, "/var/log/messages")[0]
    assert msgs.kind == "file" and msgs.level == 0
    status = _by_name(res, "CP Status")[0]
    fw = _by_name(res, "CP Status - FW")[0]
    assert fw.parent_id == status.id and fw.kind == "subsection" and fw.level == 2
    fw3 = _by_name(res, "CP Status - FW (/opt/CPshrd-R82/bin/cpstat -f policy fw)")[0]
    assert fw3.parent_id == fw.id and fw3.level == 3
    eth0 = _by_name(res, "ethtool eth0")[0]
    assert eth0.parent_id == _by_name(res, "ethtool")[0].id
    assert _by_name(res, "date")[0].parent_id == _by_name(res, "System Information")[0].id


def test_files_are_not_children_of_last_section(modern_info):
    res = parse(modern_info)
    assert _by_name(res, "/var/log/messages")[0].parent_id is None


def test_line_numbers_match_dv(modern_info):
    res = parse(modern_info)
    data = modern_info.read_bytes()
    up = _by_name(res, "uptime")[0]
    lines = data[up.start:up.end].split(b"\n")
    assert lines[0] == b"-" * 24 and lines[1] == b"uptime"
    assert lines[6].startswith(b" 10:00:00 up 3 days")  # DV line 7
    assert up.line_count == data[up.start:up.end].count(b"\n")


def test_section_ranges_do_not_overlap_children(modern_info):
    res = parse(modern_info)
    sysinfo = _by_name(res, "System Information")[0]
    date = _by_name(res, "date")[0]
    # a parent's own range ends where its first child starts
    assert sysinfo.end == date.start


def test_duplicate_names_get_unique_ids(modern_info):
    res = parse(modern_info)
    dups = _by_name(res, "Log configuratioin")
    assert len(dups) == 2 and dups[0].id != dups[1].id


def test_parse_tolerates_bad_bytes_and_crlf(tmp_path):
    p = tmp_path / "x.info"
    body = ("=" * 46 + "\r\nAlpha\r\n" + "=" * 46 + "\r\nbad \xff\xfe here\r\n").encode("latin-1")
    body += ("=" * 46 + "\nBeta\n" + "=" * 46 + "\nok\n").encode()
    p.write_bytes(body)
    res = parse(p)
    assert [s.name for s in res.sections] == ["Alpha", "Beta"]


def test_uue_section_flagged_and_decodes(modern_info):
    res = parse(modern_info)
    s = _by_name(res, "/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE")[0]
    assert s.uue
    raw = modern_info.read_bytes()[s.start:s.end].split(b"\n")[3:]
    name, data = uue.decode(raw)
    assert name == "test.sqlite"
    assert data.startswith(b"SQLite format 3\x00")


def test_non_uue_file_not_flagged(modern_info):
    assert not _by_name(parse(modern_info), "/var/log/messages")[0].uue


@pytest.mark.skipif(not (samples_dir() and (samples_dir() / "small.cpinfo").exists()), reason="no R61 sample")
def test_r61_sample_parses():
    res = parse(samples_dir() / "small.cpinfo")
    top = [s for s in res.sections if s.level == 1]
    assert top[0].name == "CP components"
    assert len(top) == 18
