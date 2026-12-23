"""VSX: which context a cpinfo was taken in, the devices `vsx stat` lists, and the box's wiring from local.vsall (the
configuration the management pushed to the box). Pure functions over section text; checked on R82 lab captures."""
from __future__ import annotations

import re
import shlex

CONTEXT = re.compile(r"Current context is (VSX Gateway|Virtual Device) (\S+) \(ID (\d+)\)\.")
STAT_ROW = re.compile(r"^\s*(\d+)\s*\|\s*([SBRW]) (\S+)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|\s*(\S*)")
STAT_TYPES = {"S": "virtual_system", "B": "vs_bridge", "R": "virtual_router", "W": "virtual_switch"}
LINE = re.compile(r"^\[([^:\]]+):\](.*)$")
BOX_HEAD = re.compile(r"^#local\.vs\w* for Virtual System \S+ on VSX GW (\S+)")
TITLES = {"vsx_box": "VSX box", "virtual_system": "Virtual System", "vs_bridge": "Virtual System in bridge mode",
          "virtual_router": "Virtual Router", "virtual_switch": "Virtual Switch"}


def context(vsx_info: str) -> dict | None:
    """The context line of a `VSX Information (CTX N)` section: {vsid, device, kind: "box" or "vd"}, or None."""
    m = CONTEXT.search(vsx_info or "")
    if not m:
        return None
    return {"vsid": int(m.group(3)), "device": m.group(2), "kind": "box" if m.group(1) == "VSX Gateway" else "vd"}


def _policy(v: str) -> str:
    v = v.strip()
    if v == "<Default Policy>":
        return "Default policy"
    return "" if v.startswith("<") else v


def vsx_stat(vsx_info: str) -> dict:
    """`vsx stat` from a VSX Information section: the box name and every virtual device
    [{vsid, type, name, policy, installed, sic}]."""
    box = ""
    m = re.search(r"VSX Gateway Status[ \t]*\n=+[ \t]*\nName:[ \t]*(\S*)", vsx_info or "")
    if m:
        box = m.group(1)
    devices, seen = [], set()
    for line in (vsx_info or "").splitlines():
        r = STAT_ROW.match(line)
        if r and int(r.group(1)) not in seen:
            seen.add(int(r.group(1)))
            devices.append({"vsid": int(r.group(1)), "type": STAT_TYPES[r.group(2)], "name": r.group(3),
                            "policy": _policy(r.group(4)), "installed": r.group(5).strip(), "sic": r.group(7)})
    return {"box": box, "devices": devices}


def _kv(rest: str) -> dict[str, str]:
    try:
        tokens = shlex.split(rest)
    except ValueError:
        tokens = rest.split()
    return {tokens[i]: tokens[i + 1] for i in range(0, len(tokens) - 1, 2)}


def device_type(junction: bool, bridge: bool) -> str:
    """A virtual device's type from its junction and bridge flags (local.vsall, objects_5_0.C)."""
    return {(False, False): "virtual_system", (False, True): "vs_bridge", (True, False): "virtual_router",
            (True, True): "virtual_switch"}[(junction, bridge)]


def _type(junction: str, bridge: str) -> str:
    return device_type(junction == "1", bridge == "1")


def _domain(sic_name: str) -> str:
    m = re.search(r"(?:^|,)\s*o=([^,]+?)(?:\.\.[^,]*)?(?:,|$)", sic_name or "", re.I)
    return m.group(1) if m else ""


def vsall(text: str) -> dict:
    """local.vsall: {members, devices: {vsid: {vsid, name, type, domain, masters, interfaces, wrps, routes}}}.
    Device 0 is the box itself. Interfaces, WRPs and routes are read from the first member's lines (the members
    share them, with their own private addresses); ip is the cluster IP. One-time SIC passwords are not kept."""
    members: list[str] = []
    devices: dict[int, dict] = {}
    box_name = ""
    first = None
    peers: dict[str, str] = {}          # wrpNNN -> wrpjNNN
    bridge_vr: dict[str, int] = {}      # br1 -> the switch's vr
    jvr: dict[str, int] = {}            # wrpjNNN -> the switch or router it sits in

    def dev(vsid: int) -> dict:
        return devices.setdefault(vsid, {"vsid": vsid, "name": "", "type": "virtual_system", "domain": "",
                                         "masters": [], "interfaces": [], "wrps": [], "routes": []})
    for raw in (text or "").splitlines():
        h = BOX_HEAD.match(raw)
        if h and not box_name:
            box_name = h.group(1)
        m = LINE.match(raw)
        if not m:
            continue
        member, cmd = m.group(1), m.group(2).strip()
        if member not in members:
            members.append(member)
        if first is None:
            first = member
        if member != first:
            continue
        if cmd.startswith("vs create "):
            kv = _kv(cmd[len("vs create "):])
            d = dev(int(kv.get("vs", "0")))
            d.update(name=kv.get("cluster_name", kv.get("name", "")), type=_type(kv.get("is_junction", "0"),
                     kv.get("is_bridge", "0")), domain=_domain(kv.get("sic_name", "")),
                     masters=[x for x in kv.get("masters_addresses", "").split(",") if x])
        elif cmd.startswith("warp create "):
            kv = _kv(cmd[len("warp create "):])
            peers[kv.get("name_a", "")] = kv.get("name_b", "")
        elif cmd.startswith("interface set "):
            kv = _kv(cmd[len("interface set "):])
            name, vr = kv.get("dev", ""), int(kv.get("vr", "0"))
            ip = kv.get("cluster_ip", "")
            ip = "" if ip in ("", "0.0.0.0") else ip
            if re.fullmatch(r"br\d+", name):
                bridge_vr[name] = vr
            elif name.startswith("wrpj"):
                jvr[name] = vr
            elif name.startswith("wrp"):
                dev(vr)["wrps"].append({"dev": name, "peer": "", "to": None, "ip": ip,
                                        "mask": kv.get("cluster_mask", "")})
            else:
                dev(vr)["interfaces"].append({"dev": name, "ip": ip, "mask": kv.get("cluster_mask", ""),
                                              "vlan": "." in name})
        elif cmd.startswith("bridge attach "):
            kv = _kv(cmd[len("bridge attach "):])
            if kv.get("dev", "").startswith("wrpj") and kv.get("name") in bridge_vr:
                jvr[kv["dev"]] = bridge_vr[kv["name"]]
        elif cmd.startswith("route set dest "):
            kv = _kv(cmd[len("route set "):])
            dev(int(kv.get("vr", "0")))["routes"].append({"dest": kv.get("dest", ""), "mask": kv.get("netmask", ""),
                                                          "dev": kv.get("dev", "")})
    for d in devices.values():
        for w in d["wrps"]:
            w["peer"] = peers.get(w["dev"], "")
            w["to"] = jvr.get(w["peer"])
    if devices or box_name:
        box = dev(0)
        box.update(name=box_name or box["name"], type="vsx_box")
    return {"members": members, "devices": dict(sorted(devices.items()))}


def box_domain(local_sic_name: str, wiring: dict | None = None) -> str:
    """The domain server that manages the box, from local.sic_name (lower case there); with the wiring, in the
    case the devices' sic names use."""
    m = re.search(r"^sic_name=.*?o=([^,\s]+?)(?:\.\.\S*)?\s*$", local_sic_name or "", re.I | re.M)
    dom = m.group(1) if m else ""
    for d in (wiring or {}).get("devices", {}).values():
        if d["domain"].lower() == dom.lower() and d["domain"]:
            return d["domain"]
    return dom


def facts(vsx_info: str) -> dict[str, str]:
    """Library facts of a VSX capture: the context it was taken in, the box, the device list."""
    ctx = context(vsx_info)
    if not ctx:
        return {}
    st = vsx_stat(vsx_info)
    box = st["box"]
    dev = ctx["device"]
    if not box and ctx["kind"] == "vd":         # a switch's context prints no box name: "<box>_<device>" has it
        own = next((d["name"] for d in st["devices"] if d["vsid"] == ctx["vsid"]), "")
        if own and dev.endswith("_" + own):
            box = dev[:-len(own) - 1]
    if box and dev.startswith(box + "_"):
        dev = dev[len(box) + 1:]
    return {"VSX context": str(ctx["vsid"]), "VSX device": dev, "VSX box": box,
            "VSX devices": ",".join(f"{d['vsid']}:{d['name']}" for d in st["devices"])}


def read_info_section(path) -> str:
    """The `VSX Information (CTX N)` section of a cpinfo file, subsections included ("" when there is none). Only a
    real level-1 title counts, so a log line that mentions a context does not make a cpinfo VSX."""
    with open(path, encoding="utf-8", errors="replace") as f:
        return info_section_of(f)


def info_section_of(lines) -> str:
    """read_info_section for any iterable of text lines (a file, or an entry's text through its index)."""
    eq = "=" * 46
    out: list[str] = []
    prev2, prev1, inside = "", "", False
    for raw in lines:
        line = raw.rstrip("\r\n")
        if inside:
            if line == eq and out and out[-1] != eq:
                break
            out.append(line)
        elif prev2 == eq and prev1.startswith("VSX Information (CTX") and line == eq:
            inside = True
        prev2, prev1 = prev1, line
    return "\n".join(out)


def part_meta(path) -> dict | None:
    """What a capture is, for joining: {vsid, name, type, box, devices}; None for a non-VSX cpinfo."""
    return part_meta_of(read_info_section(path))


def part_meta_of(text: str) -> dict | None:
    """part_meta from the VSX Information section's text (info_section_of)."""
    f = facts(text)
    if not f:
        return None
    vsid = int(f["VSX context"])
    st = vsx_stat(text)
    typ = "vsx_box" if vsid == 0 else next((d["type"] for d in st["devices"] if d["vsid"] == vsid), "virtual_system")
    return {"vsid": vsid, "name": f["VSX device"], "type": typ, "box": f["VSX box"], "devices": f["VSX devices"]}
