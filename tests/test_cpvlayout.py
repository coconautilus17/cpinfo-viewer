"""The CPView console built from a cpview_conf.xml (made-up, in CPView's format) and a history database."""
import pytest

from cpinfo_viewer import cpvlayout
from tests.fixtures.make_cpview import T0, make_cpview

CONF = """<?xml version="1.0" encoding="UTF-8"?>
<CPViewConfig>
	<Menus name="CPVIEW">
		<View viewtag="TOP-Overview"/>
		<Menu name="CPU">
			<Menu name="Overview">
				<View viewtag="CPU-Overview"/>
			</Menu>
			<View viewtag="GW-Only"/>
			<View viewtag="No-Data"/>
		</Menu>
		<Menu name="Software-blades">
			<View viewtag="GW-Only"/>
		</Menu>
		<Menu name="Advanced">
			<DynamicView viewtag="Inst"/>
		</Menu>
	</Menus>
	<Views>
		<View viewtag="TOP-Overview" name="Overview">
			<Block heading="CPU:">
				<Stat type="UINT64" name="Num of CPUs:" sid="UM_STAT.UM_CPU.num_of_cores"/>
				<Stat type="TABLE" rows_num="1" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE">
					<Column name="CPU" type="UINT64" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.name_of_cpu"/>
					<Column name="Used" type="PERCENT" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.cpu_usage" limit_threshold_percent="80"/>
				</Stat>
			</Block>
			<Block heading="Memory:">
				<Stat type="TABLE">
					<Column name="">
						<Row name="Physical"/>
						<Row name="FW" hide_on_mgmt="1"/>
					</Column>
					<Column name="Total MB">
						<Row type="UINT64" units="MB" sid="UM_STAT.UM_MEMORY.real_total"/>
						<Row type="UINT64" units="MB" sid="fw.memory.total_virt_mem"/>
					</Column>
					<Column name="Used MB">
						<Row type="UINT64" units="MB" sid="UM_STAT.UM_MEMORY.real_used" limit_threshold_percent="20">
							<Limit type="UINT64" sid="UM_STAT.UM_MEMORY.real_total"/>
						</Row>
						<Row type="UINT64" units="MB" sid="fw.memory.used_virt_mem"/>
					</Column>
				</Stat>
			</Block>
			<Block heading="Network:" hide_on_mgmt="1">
				<Stat type="UINT64" name="Bits/sec" sid="fw.network_stats.total_outbound_throughput"/>
			</Block>
			<Block heading="Disks:">
				<Stat type="TABLE">
					<Column name="Partition" type="STRING" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_path"/>
					<Column name="Used MB" type="UINT64" units="MB" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_used"/>
				</Stat>
			</Block>
		</View>
		<View viewtag="CPU-Overview" name="Host">
			<Block heading="CPU:">
				<Stat type="TABLE" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE">
					<Column name="CPU" type="UINT64" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.name_of_cpu"/>
					<Column name="Idle" type="PERCENT" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.cpu_idl_time"/>
				</Stat>
			</Block>
			<Block heading="State:">
				<Stat type="STRING" name="Cluster" sid="UM_STAT.UM_SYSTEM.cluster_status"/>
				<Stat type="TIMESTAMP" name="Last policy install time" sid="fw.policy.last_install_time"/>
			</Block>
		</View>
		<View viewtag="GW-Only" name="Blades" hide_on_mgmt="1">
			<Block heading="Policy:">
				<Stat type="STRING" name="Policy" sid="fw.policy.last_policy_name"/>
			</Block>
		</View>
		<View viewtag="No-Data" name="Nothing">
			<Block heading="X:"><Stat type="UINT" name="x" sid="not.recorded.here"/></Block>
		</View>
		<View viewtag="Inst" name="Disk_">
			<Dynamic max_views_num="10" sid="kernel_memory.kmem.number_of_instances" views_per_sub_menu="0"/>
			<Block heading="Disk:">
				<Stat type="UINT64" name="Used" sid="UM_DISK_.UM.used" sid_prefix="UM_DISK_"/>
			</Block>
		</View>
	</Views>
</CPViewConfig>
"""


@pytest.fixture()
def db(tmp_path):
    import sqlite3
    p = make_cpview(tmp_path / "c.db")
    con = sqlite3.connect(p)
    con.executescript("create table UM_DISK_0_UM(Timestamp INTEGER, used INTEGER); create table UM_DISK_1_UM(Timestamp INTEGER, used INTEGER);")
    con.execute("insert into UM_DISK_0_UM values (?, 5)", (T0,)); con.execute("insert into UM_DISK_1_UM values (?, 7)", (T0,))
    con.executescript("create table kernel_memory_kmem(Timestamp INTEGER, number_of_instances INTEGER);")
    con.execute("insert into kernel_memory_kmem values (?, NULL)", (T0 - 60,)); con.execute("insert into kernel_memory_kmem values (?, 2)", (T0,))
    con.commit(); con.close()
    return p


def names(menus):
    return [(m["name"], names(m["children"]) if "children" in m else m["view"]) for m in menus]


def test_menu_shows_what_cpview_shows_on_this_machine_type(db):
    lay = cpvlayout.layout(cpvlayout.parse(CONF), db, {"mgmt"})
    assert names(lay["menus"]) == [
        ("Overview", "TOP-Overview"),
        ("CPU", [("Overview", [("Host", "CPU-Overview")]), ("Nothing", "No-Data")]),
        ("Advanced", [("Disk_0", "Inst#0"), ("Disk_1", "Inst#1")]),
    ]
    gw = cpvlayout.layout(cpvlayout.parse(CONF), db, {"gwy"})
    assert ("Software-blades", [("Blades", "GW-Only")]) in names(gw["menus"])
    assert ("Blades", "GW-Only") in names(gw["menus"])[1][1]


def test_screen_values_at_a_moment_formatted_as_cpview_does(db):
    conf = cpvlayout.parse(CONF)
    s = cpvlayout.screen(conf, db, "TOP-Overview", T0 + 60, {"mgmt"})
    assert s["at"] == T0 + 60 and s["prev"] == T0 and s["next"] == T0 + 120
    cpu, mem, disks = s["blocks"]
    assert [b["heading"] for b in s["blocks"]] == ["CPU:", "Memory:", "Disks:"]      # Network: hidden on mgmt
    assert cpu["items"][0] == {"kind": "stat", "name": "Num of CPUs:", "value": "N/A", "hot": False}   # not recorded
    tab = cpu["items"][1]
    assert tab["kind"] == "table" and tab["columns"] == ["CPU", "Used"] and len(tab["rows"]) == 1     # rows_num
    assert mem["items"][0]["columns"] == ["", "Total MB", "Used MB"]
    phys = mem["items"][0]["rows"][0]
    assert phys[0]["text"] == "Physical" and phys[1]["text"] == "15,258" and len(mem["items"][0]["rows"]) == 1
    assert phys[2]["text"] == "3,824" and phys[2]["hot"] is True            # 25% of total, threshold 20%
    assert [r[0]["text"] for r in disks["items"][0]["rows"]] == ["/", "/var/log"]


def test_screen_timestamps_enums_and_dynamic_instances(db):
    conf = cpvlayout.parse(CONF)
    s = cpvlayout.screen(conf, db, "CPU-Overview", T0 + 40 * 60, {"gwy"})
    state = s["blocks"][1]["items"]
    assert state[0]["value"] == "Active"
    assert state[1]["value"] == "" and state[1].get("epoch") == T0 + 30 * 60
    before = cpvlayout.screen(conf, db, "CPU-Overview", T0, {"gwy"})["blocks"][1]["items"][1]
    assert before["value"] == "N/A" and "epoch" not in before
    i1 = cpvlayout.screen(conf, db, "Inst#1", T0, {"mgmt"})
    assert i1["blocks"][0]["items"][0]["value"] == "7"
    empty = cpvlayout.screen(conf, db, "No-Data", T0, {"mgmt"})
    assert empty["blocks"][0]["items"][0]["value"] == "N/A"         # shown with no data, as CPView does
    with pytest.raises(KeyError):
        cpvlayout.screen(conf, db, "GW-Only", T0, {"mgmt"})
    with pytest.raises(KeyError):
        cpvlayout.screen(conf, db, "Inst#5", T0, {"mgmt"})


def test_isactive_and_only_on(db):
    import sqlite3
    conf = cpvlayout.parse(CONF.replace('<View viewtag="Inst" name="Disk_">',
        '<View viewtag="Inst" name="Disk_"><IsActive sid="UM_DISK_.UM.used" sid_prefix="UM_DISK_"/>').replace(
        '<View viewtag="No-Data" name="Nothing">', '<View viewtag="No-Data" name="Nothing" only_on_mho="1">').replace(
        '<View viewtag="TOP-Overview" name="Overview">', '<View viewtag="TOP-Overview" name="Overview"><IsActive sid="UM_DISK_0.UM.used"/>'))
    con = sqlite3.connect(db); con.execute("update UM_DISK_1_UM set used = 0"); con.commit(); con.close()
    lay = names(cpvlayout.layout(conf, db, {"mgmt"})["menus"])
    assert ("Advanced", [("Disk_0", "Inst#0"), ("Disk_1", "Inst#1")]) in lay      # a counted instance shows, active or not
    assert ("Nothing", "No-Data") not in lay[1][1] and ("Overview", "TOP-Overview") in lay
    con = sqlite3.connect(db); con.execute("update UM_DISK_0_UM set used = 0"); con.commit(); con.close()
    assert ("Overview", "TOP-Overview") not in names(cpvlayout.layout(conf, db, {"mgmt"})["menus"])   # a plain view needs it set


def test_instances_counted_by_a_stat_grouped_in_range_menus(db):
    import sqlite3
    six = cpvlayout.parse(CONF.replace('views_per_sub_menu="0"', 'views_per_sub_menu="6"'))
    assert ("Advanced", [("Disk_0-1", [("Disk_0", "Inst#0"), ("Disk_1", "Inst#1")])]) in names(cpvlayout.layout(six, db, {"mgmt"})["menus"])
    one = cpvlayout.parse(CONF.replace('max_views_num="10"', 'max_views_num="1"'))
    assert ("Advanced", [("Disk_0", "Inst#0")]) in names(cpvlayout.layout(one, db, {"mgmt"})["menus"])
    con = sqlite3.connect(db); con.execute("update kernel_memory_kmem set number_of_instances = 0"); con.commit(); con.close()
    assert "Advanced" not in [m["name"] for m in cpvlayout.layout(cpvlayout.parse(CONF), db, {"mgmt"})["menus"]]
    with pytest.raises(KeyError):
        cpvlayout.screen(cpvlayout.parse(CONF), db, "Inst#0", T0, {"mgmt"})


def test_host_and_snd_views_and_falcon_cards(db):
    import sqlite3
    for typ, first in (("host_falcon", "Host"), ("snd_falcon", "SND")):
        conf = cpvlayout.parse(CONF.replace('sid="kernel_memory.kmem.number_of_instances" views_per_sub_menu="0"', f'type="{typ}" views_per_sub_menu="0"'))
        assert ("Advanced", [(first, "Inst#0")]) in names(cpvlayout.layout(conf, db, {"mgmt"})["menus"])
    cards = cpvlayout.parse(CONF.replace('sid="kernel_memory.kmem.number_of_instances" views_per_sub_menu="0"', 'type="falcon"'))
    assert "Advanced" not in [m["name"] for m in cpvlayout.layout(cards, db, {"mgmt"})["menus"]]     # no cards here
    con = sqlite3.connect(db)
    con.executescript("create table falcons_stats_falcons_info(Timestamp INTEGER, host TEXT, falcon_1 TEXT, falcon_2 TEXT);"
                      "create table falcons_stats_falcons_info_falcons_info_table(Timestamp INTEGER, falcon_name TEXT);")
    con.execute("insert into falcons_stats_falcons_info values (?, 'SND', 'LightSpeed-1', 'LightSpeed-2')", (T0,))
    con.execute("insert into falcons_stats_falcons_info_falcons_info_table values (?, 'a')", (T0,))
    con.execute("insert into falcons_stats_falcons_info_falcons_info_table values (?, 'b')", (T0,))
    con.commit(); con.close()
    assert ("Advanced", [("LightSpeed-1", "Inst#1"), ("LightSpeed-2", "Inst#2")]) in names(cpvlayout.layout(cards, db, {"mgmt"})["menus"])


def test_flags_from_the_machine_type():
    assert cpvlayout.flags({"Type": "Management + SmartEvent"}) == {"mgmt"}
    assert cpvlayout.flags({"Type": "Log server"}) == {"mgmt"}
    assert cpvlayout.flags({"Type": "Cluster member · ClusterXL HA (active)"}) == {"gwy"}
    assert cpvlayout.flags({"Type": "VSX cluster member · VSLS (active)"}) == {"gwy", "vsx"}
    assert cpvlayout.flags({"Type": "Standalone"}) == set()
    assert cpvlayout.flags({}) == set()


def test_values_as_cpview_prints_them():
    f = cpvlayout.fmt
    assert f(4_845_051_904, "UINT64", "AUTOBYTES") == "4,620MB" and f(66_080_000, "UINT64", "AUTOBYTES") == "64,531KB"
    assert f(80_212_000, "UINT64", "AUTOBYTES") == "78,332KB" and f(50, "UINT64", "AUTOBYTES") == "50B"
    assert f(43.2899, "CENTIPERCENT") == "43.28%" and f(96.4, "PERCENT") == "96%"
    assert f(20597, "INT64", "no_format") == "20597" and f(20597, "INT64") == "20,597"
    assert f(998000038, "STRING") == "998000038" and f(3.5, "DOUBLE") == "3.50"
    assert f(15_717 * 2**20, "UINT64", "MB") == "15,717" and f(6, "PROTOCOL") == "TCP" and f(17, "PROTOCOL") == "UDP"
    assert f(3725, "TIMELEN") == "1h 2m 5s" and f(1_500_000, "UINT64", "AUTO") == "1,500K"


def test_an_empty_table_shows_dashes_and_an_index_column_counts_rows(db):
    conf = cpvlayout.parse(CONF.replace(
        '<Column name="Partition" type="STRING" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_path"/>',
        '<Column name="" type="INDEX" units="no_format" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.index"/>'
        '<Column name="Partition" type="STRING" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_path"/>'))
    disks = cpvlayout.screen(conf, db, "TOP-Overview", T0, {"mgmt"})["blocks"][2]["items"][0]
    assert [r[0]["text"] for r in disks["rows"]] == ["1", "2"] and disks["rows"][0][1]["text"] == "/"
    host = cpvlayout.screen(cpvlayout.parse(CONF.replace("cpu_idl_time", "no_such_col").replace(
        'sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE">\n\t\t\t\t\t<Column name="CPU" type="UINT64" sid="UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.name_of_cpu"/>\n\t\t\t\t\t<Column name="Idle"',
        'sid="no.such.table">\n\t\t\t\t\t<Column name="CPU" type="UINT64" sid="no.such.table.x"/>\n\t\t\t\t\t<Column name="Idle"')),
        db, "CPU-Overview", T0, {"gwy"})["blocks"][0]["items"][0]
    assert host["rows"] == [[{"text": "-", "hot": False}, {"text": "-", "hot": False}]]


def test_megabits_missing_cells_and_grid_rows_without_values(db):
    assert cpvlayout.fmt(14_513_776, "UINT64", "Mb") == "14"
    conf = cpvlayout.parse(CONF.replace(
        '<Column name="Used MB" type="UINT64" units="MB" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_used"/>',
        '<Column name="Used MB" type="UINT64" units="MB" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_used"/>'
        '<Column name="Inodes" type="UINT64" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.no_such"/>').replace(
        '<Row name="FW" hide_on_mgmt="1"/>', '<Row name="FW" hide_on_mgmt="1"/><Row name="Exporter"/><Row name="Exporter"/>').replace(
        '<Row type="UINT64" units="MB" sid="fw.memory.total_virt_mem"/>',
        '<Row type="UINT64" units="MB" sid="fw.memory.total_virt_mem"/><Row type="UINT64" sid="ex.a.b"/><Row type="UINT64" sid="ex.a.c"/>'))
    s = cpvlayout.screen(conf, db, "TOP-Overview", T0, {"mgmt"})
    assert s["blocks"][2]["items"][0]["rows"][0][2]["text"] == "N/A"
    mem = s["blocks"][1]["items"][0]["rows"]
    assert [[c["text"] for c in r] for r in mem] == [["Physical", "15,258", "3,814"], ["Exporter", "N/A", ""], ["Exporter", "N/A", ""]]
    only = cpvlayout.parse(CONF.replace('<Row type="UINT64" units="MB" sid="UM_STAT.UM_MEMORY.real_total"/>',
                                        '<Row type="UINT64" units="MB" sid="no.such.x"/>').replace(
        '<Row type="UINT64" units="MB" sid="UM_STAT.UM_MEMORY.real_used" limit_threshold_percent="20">',
        '<Row type="UINT64" units="MB" sid="no.such.y" limit_threshold_percent="20">'))
    rows = cpvlayout.screen(only, db, "TOP-Overview", T0, {"mgmt"})["blocks"][1]["items"][0]["rows"]
    assert [[c["text"] for c in r] for r in rows] == [["Physical", "N/A", "N/A"]]   # every row prints, N/A where empty


def test_non_usim_stats_hide_unless_user_space_firewall_is_on(db):
    conf = cpvlayout.parse(CONF.replace('<Stat type="STRING" name="Cluster" sid="UM_STAT.UM_SYSTEM.cluster_status"/>',
        '<Stat type="STRING" name="Cluster" sid="UM_STAT.UM_SYSTEM.cluster_status"/>'
        '<Stat type="STRING" name="Flash" sid="UM_STAT.UM_SYSTEM.uptime" hide_on_nonUsim="1"/>'))
    fl = cpvlayout.machine_flags({"gwy"}, db)
    assert "usim" not in fl
    assert [i["name"] for i in cpvlayout.screen(conf, db, "CPU-Overview", T0, fl)["blocks"][1]["items"]] == [
        "Cluster", "Last policy install time"]
    assert "Flash" in [i["name"] for i in cpvlayout.screen(conf, db, "CPU-Overview", T0, fl | {"usim"})["blocks"][1]["items"]]


def test_a_label_column_next_to_table_columns_follows_the_table_rows(db):
    conf = cpvlayout.parse(CONF.replace(
        '<Column name="Partition" type="STRING" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_path"/>',
        '<Column name=" " type="STRING"><Row name="Disk"/><Row name="Disk"/><Row name="Disk"/></Column>'
        '<Column name="Partition" type="STRING" sid="UM_STAT.UM_DISK.UM_DISK_TABLE.disk_path"/>'))
    rows = cpvlayout.screen(conf, db, "TOP-Overview", T0, {"mgmt"})["blocks"][2]["items"][0]["rows"]
    assert [[c["text"] for c in r][:2] for r in rows] == [["Disk", "/"], ["Disk", "/var/log"]]


def test_without_a_conf_every_table_is_a_screen_grouped_by_its_first_word(db):
    lay = cpvlayout.generic_layout(db)
    top = [m["name"] for m in lay["menus"]]
    assert "UM" in top and "fw" in top
    um = next(m for m in lay["menus"] if m["name"] == "UM")
    assert {"name": "UM_STAT_UM_MEMORY", "view": "table:UM_STAT_UM_MEMORY"} in um["children"]
    s = cpvlayout.generic_screen(db, "table:UM_STAT_UM_DISK_UM_DISK_TABLE", T0 + 60)
    (b,) = s["blocks"]
    assert b["heading"] == "UM_STAT_UM_DISK_UM_DISK_TABLE" and b["items"][0]["columns"] == ["disk_path", "disk_total", "disk_used"]
    assert b["items"][0]["rows"][0][0]["text"] == "/" and s["at"] == T0 + 60
