// Logical sub-categories for the sections inside a category. First matching topic wins, so order matters
// (e.g. "show version all" is hardware/platform, not a version list). Files are bundled by folder instead.
export const TOPIC_MIN_SECTIONS = 7;   // categories with fewer plain sections stay flat
const IFACE = /\b(lo|eth\d+(?:[.:]\d+)?|bond\d+(?:\.\d+)?|Mgmt|Sync|en[ops]\w+|wrp\d+|Lan\d+(?:\.\d+)?|Internal|External|vlan\d+|br\d+)\b/;

export const TOPICS = [
  ['Interfaces', /^(ethtool|ifconfig|ip (addr|link)|netstat -i|IP Interfaces|mii-tool|ifstat|\/proc\/net\/bonding|cphaprob -a if)/i, true],
  ['Routing and connections', /^(netstat|route|Routed|ip (route|neigh|rule)|arp|ss |Netstat Information|conntrack)/i],
  ['Disk and storage', /^(df |du |raid|raidconfig|lsiutil|smartctl|fdisk|parted|lvs|pvs|vgs|lvdisplay|mount|\/proc\/mdstat|Hard Drive|Directory listing|Listing file attributes)/i],
  ['Memory', /(^free |Memory Information|meminfo|slabinfo|vmstat -m|^swap|Kernel memory|fw ctl pstat)/i],
  ['CPU and processes', /^(top |ps |vmstat|Additional Cpu|cpuinfo|fw ctl multik|fw affinity|CoreXL|mpstat|Interrupts|Dynamic split|Hyperflow|Heavy Conn|FW User\/Kernel space|CPWD|cpwd_admin)/i],
  ['Hardware and platform', /^(OS Assets|System's Hardware|List PCI|lspci|dmidecode|show version|show sysenv|System Information|.*sensors|Additional System information|uname|hostid|\/etc\/sysconfig\/hwconf|dmesg|\/bin\/dmesg)/i],
  ['Versions and hotfixes', /(Version Information|versions?$|Hotfix|Compatibility Pkgs|cpvinfo|JAR versions|Package Repository)/i],
  ['Firewall and acceleration', /^(FireWall-1 Status|fwaccel|SecureXL|fw stat|fw tab|FireWall-1 Tables|FireWall-1 Connections|FW-1 |SIM |sim |ipsctl|CP Status - (FW|OS))/i],
  ['Blades and features', /^(DLP|FloodGate|IoT|AFW|SDWAN|SAM Information|Anti[- ]|IPS\b|Threat|URL Filtering|Identity|Mobile Access|Content Awareness|Application Control)/i],
  ['Cluster', /(cphaprob|cphastop|High Availability|ClusterXL|\bcxl\b)/i],
  ['Licenses', /(License|cplic|Product keys|licensing)/i],
  ['Management and API', /(api status|^cpm|^fwm|Solr|postgres|SmartEvent|Log configur|mgmt_cli|cpca|^Java)/i],
  ['VPN', /(CP Status - VPN|vpn |\bike\b|tunnel|Encryption Domains)/i],
  ['Check Point status and tools', /^(CP components|CP Status$|cpinfo statistics|CPD_SCHED|Deployment Agent|Checksum report|HCP|hcp |CPview|IDA Table|User Upload|.*daipconf)/i],
  ['Cloud and CloudGuard', /(azure|\baws\b|\bgcp\b|cloud|vsec|\bCME\b|autoprov|nslookup management)/i],
  ['Logs', /(^\/var\/log|\.elg$|\blog\b)/i],
];

function topicOf(label) {
  for (const [name, rx, split] of TOPICS) if (rx.test(label)) return [name, split];
  return [null, false];
}

export function groupTopics(items) {
  if (items.length < TOPIC_MIN_SECTIONS) return { groups: [], rest: items.slice() };
  const by = new Map();
  const rest = [];
  for (const it of items) {
    const [name, split] = topicOf(it.label);
    if (!name) { rest.push(it); continue; }
    if (!by.has(name)) by.set(name, { name, split, items: [] });
    by.get(name).items.push(it);
  }
  const groups = [];
  for (const [name] of TOPICS) {
    const g = by.get(name);
    if (!g) continue;
    if (g.items.length < 2) { rest.push(...g.items); continue; }
    const out = { name, items: [], subs: [] };
    if (g.split) {
      const subs = new Map();
      for (const it of g.items) {
        const m = it.label.match(IFACE);
        if (!m) { out.items.push(it); continue; }
        if (!subs.has(m[1])) subs.set(m[1], []);
        subs.get(m[1]).push(it);
      }
      out.subs = [...subs.entries()].sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }))
        .map(([n, list]) => ({ name: n, items: list }));
    } else out.items = g.items;
    groups.push(out);
  }
  rest.sort((a, b) => items.indexOf(a) - items.indexOf(b));
  return { groups, rest };
}
