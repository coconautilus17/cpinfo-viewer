// Readable names for CPView history database tables and columns (UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE -> "System: CPU,
// per core"). Exact names first, then word by word. The raw name is always kept: the CPView page can switch back
// to it, and shows it in tooltips.

// Whole tables whose word-by-word reading would be poor
const TABLES = {
  // Logs history (history.cpview.db, read from the log sections at index time)
  java_heap: 'Logs: Java heap (cpm, SmartView, RFL)',
  api_calls: 'Logs: management API calls',
  api_calls_per_min: 'Logs: management API calls per minute',
  events: 'Logs: events (restarts, disconnects, failed tasks, core dumps)',
  events_per_hour: 'Logs: events per hour',
  sar_cpu: 'OS history (sar): CPU, per core',
  sar_proc: 'OS history (sar): processes and context switches',
  sar_swap: 'OS history (sar): swapping',
  sar_io: 'OS history (sar): disk I/O, total',
  sar_mem: 'OS history (sar): memory',
  sar_load: 'OS history (sar): run queue and load average',
  sar_dev: 'OS history (sar): disk I/O per device',
  sar_net: 'OS history (sar): network traffic per interface',
  sar_neterr: 'OS history (sar): network errors and drops per interface',
  spike_events: 'Spike detective: CPU and thread spikes',
  policy_installs: 'Policy installs (management)',
  pg_slow: 'Postgres: slow statements',
  solr_requests: 'Solr: requests',
  rfl_queries: 'Log server: queries',
  smartview_sql: 'SmartView: SQL queries',
  indexer_rate: 'Log indexer: read rate',
  exporter_rate: 'Log Exporter: rate',
  rad_flows: 'Resource Advisor: cloud lookups',
  pg_checkpoint: 'Postgres: checkpoints',
  hcp_memory_ram_usage: 'Health check: OS memory',
  hcp_memory_hard_drive: 'Health check: disk usage',
  hcp_memory_check_point_processes: 'Health check: memory per Check Point process',
  hcp_cpu_usage: 'Health check: CPU usage',
  CONF_MD5: 'Configuration: file checksums',
  UM_STAT_UM_CPU: 'System: CPU',
  UM_STAT_UM_CPU_UM_CPU_CLASSIFICATION: 'System: CPU usage by type',
  UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE: 'System: CPU, per core',
  UM_STAT_UM_CPU_UM_CPU_TABLE: 'System: CPU, per core (summary)',
  UM_STAT_UM_DISK_UM_DISK_TABLE: 'System: disk space, per partition',
  UM_STAT_UM_EVENT: 'System: events',
  UM_STAT_UM_HW: 'System: hardware',
  UM_STAT_UM_HW_UM_IF_ERR_STATISTICS_TABLE: 'Interfaces: errors and drops',
  UM_STAT_UM_HW_UM_IF_RX_STATISTICS_TABLE: 'Interfaces: received (RX)',
  UM_STAT_UM_HW_UM_IF_TABLE: 'Interfaces: overview',
  UM_STAT_UM_HW_UM_IF_TX_STATISTICS_TABLE: 'Interfaces: sent (TX)',
  UM_STAT_UM_IOSTAT_UM_IOSTAT_TABLE: 'System: disk I/O, per device',
  UM_STAT_UM_MEMORY: 'System: memory',
  UM_STAT_UM_PROC_UM_MEM_PROC_TABLE: 'Processes: memory',
  UM_STAT_UM_PROC_UM_TOP_PROC_TABLE_BY_CPU: 'Processes: top by CPU',
  UM_STAT_UM_PROC_UM_TOP_PROC_TABLE_BY_MEM: 'Processes: top by memory',
  UM_STAT_UM_SYSTEM: 'System: overview',
  fw_network_stats: 'Firewall: network traffic',
  fw_network_stats_concurrent_conns: 'Firewall: concurrent connections',
  fw_network_stats_traffic_rate: 'Firewall: traffic rate',
  fw_memory: 'Firewall: kernel memory',
  fw_multik: 'CoreXL: firewall instances',
  fw_policy: 'Firewall: installed policy',
  fw_version: 'Firewall: version',
  fwdrop_drop_resaons: 'Firewall drops: by reason',
  fwdrop_drop_resaons_tab: 'Firewall drops: by reason, table',
  fwdrop_fw_drop_tmpls: 'Firewall drops: drop templates',
  fw_bothfin_stats_bothfin_pkts_tab: 'Firewall: packets after both FINs',
  sxl_fwaccel: 'SecureXL: acceleration',
  sxl_nat: 'SecureXL: NAT',
  sxl_synatk: 'SecureXL: SYN attack protection',
  securexl_offload_non_accel: 'SecureXL: not accelerated, by reason',
  cxl_cxl_stats: 'CoreXL: statistics',
  cxl_cxl_stats_status: 'CoreXL: status',
  hardware_health_sensors: 'Hardware: health sensors',
  spike_detective_cpu_spike: 'Spike detective: CPU spikes',
  spike_detective_thread_spike: 'Spike detective: thread spikes',
  kernel_memory_kmem: 'Kernel memory: kmem',
  kernel_memory_hmem: 'Kernel memory: hmem',
  kernel_memory_smem: 'Kernel memory: smem',
  kernel_memory_shmem: 'Kernel memory: shared memory',
  ppak_kernel_memory_kmem: 'SecureXL kernel memory: kmem',
  ppak_kernel_memory_shmem: 'SecureXL kernel memory: shared memory',
  drop_tmpl_v4_network_stats: 'Drop templates: IPv4',
  drop_tmpl_v6_network_stats: 'Drop templates: IPv6',
  templates_p_network_stats: 'Accept templates: IPv4',
  templates_p6_network_stats: 'Accept templates: IPv6',
  templates_p_network_stats_tmpl_fail_stats: 'Accept templates: creation failures',
  nat_pool: 'NAT: pool',
  nat_pool_high: 'NAT: pool, high ports',
  cpview_index_rate: 'CPView: log indexing rate',
  cpview_logging_rate: 'CPView: logging rate',
  cpview_logging_rate_rate_table: 'CPView: logging rate, per source',
  cpview_mgmt_FWM: 'Management: FWM',
  vsx_configuration_summary_table: 'VSX: configuration summary',
  vsx_physical_resources_summary_table: 'VSX: physical resources',
  up_upConcurrent: 'Unified policy: concurrent matches',
  up_upConcurrent_upConcurrentTbl: 'Unified policy: concurrent matches, table',
  fwmultik_dispatcher_global_vs: 'CoreXL dispatcher: global',
  fwmultik_dispatcher_global_vs_global_dispatch_tab: 'CoreXL dispatcher: global, per instance',
  fwmultik_dispatcher_gconn_gconn_stats: 'CoreXL dispatcher: global connections',
  fwmultik_dispatcher_vs_stats_enqueue_enqueue_stats_table: 'CoreXL dispatcher: enqueued',
  fwmultik_dispatcher_vs_stats_enqueue_fail_enqueue_fail_stats_table: 'CoreXL dispatcher: enqueue failures',
  fwmultik_dispatcher_vs_stats_vs_stats_tab: 'CoreXL dispatcher: per virtual system',
  fwmultik_module_vs_dequeue_stats_dequeue_tab: 'CoreXL: dequeued',
  cpaq_fw_0_fw2sxl_fw2sxl: 'CPAQ, firewall side: firewall to SecureXL',
  cpaq_fw_0_fw2sxl_g_fw2sxl_g: 'CPAQ, firewall side: firewall to SecureXL, global',
  cpaq_fw_0_sxl2fw_sxl2fw: 'CPAQ, firewall side: SecureXL to firewall',
  cpaq_sim_0_fw2sxl_fw2sxl: 'CPAQ, SecureXL side: firewall to SecureXL',
  cpaq_sim_0_fw2sxl_g_fw2sxl_g: 'CPAQ, SecureXL side: firewall to SecureXL, global',
  cpaq_sim_0_sxl2fw_sxl2fw: 'CPAQ, SecureXL side: SecureXL to firewall',
  dmd_mem_producer_dmd_mem_category: 'DMD: memory',
  dmd_shmem_producer_dmd_shmem_category: 'DMD: shared memory',
  sdwan_appi_prod_sdwan_appi_stats: 'SD-WAN: application statistics',
  sdwan_appi_prod_sdwan_appi_stats_cache_size_info: 'SD-WAN: application cache size',
};

// Feature areas, by the table name's start (longest first)
const AREAS = [
  ['UM_STAT_UM_', 'System'], ['fwmultik_dispatcher', 'CoreXL dispatcher'], ['fwmultik_module', 'CoreXL'], ['fwmultik', 'CoreXL'],
  ['fwdrop', 'Firewall drops'], ['fw_fast_accel', 'Fast acceleration'], ['fw', 'Firewall'], ['cxl', 'CoreXL'],
  ['securexl', 'SecureXL'], ['sxl', 'SecureXL'], ['ipsctl_ppak', 'IPS on SecureXL'], ['ipsctl_host', 'IPS on the host'], ['ipsctl', 'IPS'],
  ['ppak_kernel_memory', 'SecureXL kernel memory'], ['ppak', 'SecureXL'], ['sim_conn_prof', 'SecureXL connection profile'], ['sim', 'SecureXL'],
  ['cpaq_fw', 'CPAQ, firewall side'], ['cpaq_sim', 'CPAQ, SecureXL side'], ['cpaq', 'CPAQ'],
  ['cpas_host', 'Active streaming (CPAS)'], ['cpas', 'Active streaming (CPAS)'],
  ['psl_app_context', 'Passive streaming (PSL)'], ['psl_context', 'Passive streaming (PSL)'], ['psl_host', 'Passive streaming (PSL)'], ['psl', 'Passive streaming (PSL)'],
  ['dmd_comm', 'DMD'], ['dmd_mem', 'DMD'], ['dmd_shmem', 'DMD'], ['dmd', 'DMD'],
  ['ida_userspacePEP', 'Identity Awareness (PEP)'], ['ida_userspace', 'Identity Awareness'], ['ida', 'Identity Awareness'],
  ['ips_bypass', 'IPS bypass'], ['ips', 'IPS'], ['appi_context', 'Application Control'], ['appi', 'Application Control'],
  ['urlf_context', 'URL Filtering'], ['urlf', 'URL Filtering'], ['ws_body_fastpath', 'Web security'], ['ws_context', 'Web security'], ['ws_wsStats', 'Web security'], ['ws', 'Web security'],
  ['te_mta', 'Threat Emulation MTA'], ['email_mta', 'Email MTA'], ['mal', 'Anti-Malware'], ['anti_bot', 'Anti-Bot'], ['anti_virus', 'Anti-Virus'],
  ['dlp_context', 'DLP'], ['dlp', 'DLP'], ['ctnt', 'Content Awareness'], ['scrub', 'Threat Extraction'],
  ['vpn_us', 'VPN (user space)'], ['vpn', 'VPN'], ['routed', 'Routing'], ['ssli_fw1', 'HTTPS Inspection'], ['ssli_ws', 'HTTPS Inspection'], ['ssli', 'HTTPS Inspection'],
  ['cpcrypto_ssli', 'HTTPS Inspection crypto'], ['cpcrypto', 'Crypto'], ['tlsp_lite', 'TLS parser'], ['quic', 'QUIC'], ['ssh_dpi', 'SSH deep inspection'],
  ['mux_buffer_path', 'MUX'], ['mux_producer', 'MUX'], ['mux', 'MUX'], ['flofiler', 'Flow profiler'], ['falcons', 'Falcon'],
  ['flash_profile', 'Flash profile'], ['network_profile', 'Network profile'], ['orchestrator', 'Orchestrator'],
  ['rad_performance', 'Resource Advisor (RAD)'], ['rad', 'Resource Advisor (RAD)'], ['RAD', 'Resource Advisor (RAD)'],
  ['sdwan_appi', 'SD-WAN'], ['sdwan', 'SD-WAN'], ['mem_top_conn', 'Top connections by memory'], ['top_conn', 'Top connections'],
  ['tracker', 'Tracker'], ['voip', 'VoIP'], ['advp', 'Advanced protection'], ['cifs', 'CIFS'], ['kernel_memory', 'Kernel memory'],
  ['hardware_health', 'Hardware health'], ['spike_detective', 'Spike detective'], ['nat_pool', 'NAT pool'], ['cpview', 'CPView'],
  ['drop_tmpl', 'Drop templates'], ['templates', 'Accept templates'], ['up', 'Unified policy'], ['vsx', 'VSX'],
].sort((a, b) => b[0].length - a[0].length);

// Words: abbreviations spelled out, typos fixed, acronyms upper case
const WORDS = {
  conns: 'connections', conn: 'connection', pkts: 'packets', pkt: 'packet', num: 'number of', tmpl: 'template', tmpls: 'templates',
  alloc: 'allocation', allocs: 'allocations', buf: 'buffer', bufs: 'buffers', concur: 'concurrent', enq: 'enqueued', deq: 'dequeued',
  tmo: 'timeout', retrans: 'retransmissions', succ: 'successful', unsucc: 'unsuccessful', aggresive: 'aggressive', rcv: 'received', cyc: 'cycles', avg: 'average',
  pct: '%', percent: '%', percentage: '%', prcnt: '%', centipercent: '(1/100 %)', establ: 'established', encr: 'encrypted', err: 'errors', errs: 'errors',
  dport: 'destination port', sport: 'source port', dec: 'decryption', enc: 'encryption', cn: 'CN', spi: 'SPI', crl: 'CRL',
  saml: 'SAML', idp: 'IdP', nat64: 'NAT64', vsid: 'VS ID', ver: 'version', cat: 'category', memorysize: 'memory size', '1hour': '1 hour',
  byfilter: 'by filter', iked: 'IKE daemon', userdirectory: 'User Directory', sdwan: 'SD-WAN',
  msgs: 'messages', msg: 'message', q: 'queue', c2s: 'client to server', s2c: 'server to client', fragmantation: 'fragmentation',
  protocl: 'protocol', resaons: 'reasons', isnt: "isn't", didnt: "didn't", reseted: 'reset', tot: 'total', proc: 'process',
  procs: 'processes', virt: 'virtual', fd: 'file descriptors', reg: 'registered', mem: 'memory', kmem: 'kernel memory', shmem: 'shared memory',
  init: 'initial', stat: 'statistics', stats: 'statistics', tbl: 'table', tab: 'table', accel: 'accelerated', avail: 'available',
  pend: 'pending', ack: 'ACK', acks: 'ACKs', syn: 'SYN', fin: 'FIN', rst: 'RST', jumbo: 'jumbo', kbuf: 'kernel buffer', skbuffs: 'socket buffers',
  skbufs: 'socket buffers', skbuf: 'socket buffer', sas: 'SAs', sa: 'SA', esp: 'ESP', espudp: 'ESP over UDP', wt: 'worker thread',
  agg: 'aggregated', htab: 'hash table', ds: 'data structures', ls: 'link selection', f2v: 'firewall to virtual', fwha: 'cluster (FWHA)',
  fw: 'firewall', sxl: 'SecureXL', cxl: 'CoreXL', ppak: 'SecureXL', psl: 'PSL', pslxl: 'PSLXL', cpasxl: 'CPASXL', cpas: 'CPAS', dmd: 'DMD',
  um: '', if: 'interface', ifs: 'interfaces', rx: 'RX', tx: 'TX', cpu: 'CPU', cpus: 'CPUs', ip: 'IP', tcp: 'TCP', udp: 'UDP', icmp: 'ICMP',
  ike: 'IKE', ipsec: 'IPsec', vpn: 'VPN', nat: 'NAT', dlp: 'DLP', ips: 'IPS', url: 'URL', urlf: 'URL Filtering', http: 'HTTP', http2: 'HTTP/2',
  https: 'HTTPS', ssl: 'SSL', tls: 'TLS', sni: 'SNI', smtp: 'SMTP', ftp: 'FTP', mta: 'MTA', dns: 'DNS', qos: 'QoS', vs: 'VS', vsx: 'VSX',
  bgp: 'BGP', ospf: 'OSPF', pim: 'PIM', rip: 'RIP', quic: 'QUIC', sip: 'SIP', gtp: 'GTP', mac: 'MAC', ram: 'RAM', pid: 'PID', mime: 'MIME',
  cifs: 'CIFS', voip: 'VoIP', md5: 'MD5', ha: 'HA', av: 'AV', id: 'ID', ids: 'IDs', kb: 'KB', mb: 'MB', gb: 'GB', ms: 'ms', kbps: 'KB/s',
  io: 'I/O', iowait: 'I/O wait', v4: 'IPv4', v6: 'IPv6', ipv4: 'IPv4', ipv6: 'IPv6', cpv: 'CPView', appi: 'Application Control',
  sdwan: 'SD-WAN', te: 'Threat Emulation', mal: 'anti-malware', ctnt: 'content', pep: 'PEP', pdp: 'PDP', ad: 'AD', adquery: 'AD Query',
  kerb: 'Kerberos', qpack: 'QPACK', zeco: 'zero-copy', sim: 'SecureXL', cpaq: 'CPAQ', fw2sxl: 'firewall to SecureXL', sxl2fw: 'SecureXL to firewall',
  ssli: 'HTTPS Inspection', ws: 'web security', rt: 'real time', db: 'database', fwm: 'FWM', cp: 'Check Point', srv: 'server', cli: 'client',
  prod: 'producer', dst: 'destination', src: 'source', conf: 'configuration', config: 'configuration', info: 'information', dup: 'duplicate', mgmt: 'management',
};
const DROP = new Set(['table', 'tab', 'tbl', 'category', 'um', 'stat', 'statistics']);   // filler in table names only

function words(name) {
  return name.replace(/([a-z])([A-Z])/g, '$1_$2').split(/[_\s]+/).filter(Boolean);
}

// Columns spelled out whole (iostat and other terse names)
const COLUMNS = {
  rkbs: 'Read KB/s', wkbs: 'Write KB/s', 'r/s': 'Reads/s', 'w/s': 'Writes/s', rs: 'Reads/s', ws: 'Writes/s', rrqms: 'Read requests merged/s',
  wrqms: 'Write requests merged/s', avgrqsz: 'Average request size (sectors)', avgqusz: 'Average queue size', await: 'Wait (ms)',
  r_await: 'Read wait (ms)', w_await: 'Write wait (ms)', svctm: 'Service time (ms)', util: 'Utilization %', ac_policy_name: 'Access Control policy',
  tp_policy_name: 'Threat Prevention policy', local_as: 'Local AS', DocSec_Protected_Attachments: 'Document Security protected attachments',
  // Logs history
  used_pct: 'Used %', total_mb: 'Total MB', used_mb: 'Used MB', free_mb: 'Free MB', heap_mb: 'Heap MB', nonheap_mb: 'Non-heap MB',
  duration_ms: 'Duration (ms)', max_ms: 'Slowest call (ms)', calls: 'Calls', failed: 'Failed', client_ip: 'Client IP',
  busy_pct: 'Busy %', usr_pct: 'User %', sys_pct: 'System %', iowait_pct: 'I/O wait %', steal_pct: 'Steal %', idle_pct: 'Idle %',
  memused_pct: 'Memory used %', commit_pct: 'Commit %', runq_sz: 'Run queue', plist_sz: 'Processes', ldavg_1: 'Load average 1 min',
  ldavg_5: 'Load average 5 min', ldavg_15: 'Load average 15 min', rxkb_s: 'RX kB/s', txkb_s: 'TX kB/s', rxpck_s: 'RX packets/s',
  txpck_s: 'TX packets/s', rxdrop_s: 'RX drops/s', txdrop_s: 'TX drops/s', rxerr_s: 'RX errors/s', txerr_s: 'TX errors/s',
  duration_sec: 'Duration (s)', avg_cpu: 'Average CPU %', peak_cpu: 'Peak CPU %', core_or_thread: 'Core or thread', top_funcs: 'Top functions',
  duration_s: 'Duration (s)', ok: 'Succeeded', failed: 'Failed', targets: 'Targets', reason: 'Reason', domain: 'Domain', admin: 'Administrator',
  fw_loader_s: 'Loading on gateways (s)', policy_compilation_s: 'Compilation (s)', code_generation_s: 'Code generation (s)',
  legacy_verification_s: 'Verification (s)', policy_commit_s: 'Commit (s)', policy_transfer_s: 'Transfer (s)', ms: 'Duration (ms)',
  statement: 'Statement', total_s: 'Total (s)',
  util_pct: 'Utilization %', pswpin_s: 'Swap in pages/s', pswpout_s: 'Swap out pages/s', proc_s: 'Processes created/s', cswch_s: 'Context switches/s',
};

/** A CPView database's name in the source picker: the Logs history file by what it is, others as they are. */
export function sourceLabel(name) {
  if (name === 'history.cpview.db') return 'Logs history (from the logs in this upload)';
  const sgm = name.match(/^history_SGM_(\d+)_(\d+)\.cpview\.db$/);
  return sgm ? `Logs history, SGM ${sgm[1]}_${sgm[2]}` : name;
}

function spell(ws, drop) {
  const out = [];
  for (const w of ws) {
    const k = w.toLowerCase();
    if (drop && DROP.has(k)) continue;
    const prev = out.length ? out[out.length - 1].toLowerCase() : '';
    let v = Object.prototype.hasOwnProperty.call(WORDS, k) ? WORDS[k] : (/^[A-Z0-9]{2,4}$/.test(w) ? w : k);   // short all-caps: an acronym
    if (k === 'sec' && prev === 'per') v = 'second';
    if ((k === 'num' && !ws[ws.indexOf(w) + 1]) || (v === 'number of' && prev === 'number of')) v = 'count';
    if (k === 'of' && prev.endsWith('number of')) continue;          // "num_of_crashes": no "number of of"
    if (!v || prev === v.toLowerCase()) continue;                    // no "fw2sxl fw2sxl"
    out.push(v);
  }
  return out.join(' ');
}

const sentence = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** A CPView table's parts: its feature area (or ''), instance number (or ''), and what it holds. */
export function tableParts(name) {
  const area = AREAS.find(([p]) => name === p || name.startsWith(p.endsWith('_') ? p : p + '_'));
  let rest = area ? name.slice(area[0].length).replace(/^_/, '') : name;
  const inst = rest.match(/^(\d+)(?:_|$)/);                     // cpas_1_memory, ppak_2_drops_category: an instance
  if (inst) rest = rest.slice(inst[0].length);
  const areaWords = new Set(area ? words(area[0]).map((w) => w.toLowerCase()) : []);
  return { area: area ? area[1] : '', instance: inst ? inst[1] : '', tail: spell(words(rest).filter((w) => !areaWords.has(w.toLowerCase())), true) };
}

/** A CPView table's readable name. */
export function tableLabel(name) {
  if (TABLES[name]) return TABLES[name];
  const { area, instance, tail } = tableParts(name);
  const label = [area + (instance ? `, instance ${instance}` : ''), tail].filter(Boolean).join(': ');
  return sentence(label || name);
}

/** A CPView column's readable name. */
export function columnLabel(name) {
  if (name === 'Timestamp') return 'Time';
  if (COLUMNS[name]) return COLUMNS[name];
  return sentence(spell(words(name), false) || name);
}
