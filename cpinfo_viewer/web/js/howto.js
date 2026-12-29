// How to: a short guide to every page, plus setup notes (DiagnosticsView rule XMLs for each way of running it).
import { api } from './api.js';
import { h, clear, debounce } from './util.js';
import { dictionary, matches } from './cpvdict.js';

const code = (s) => h('code', {}, s);
const pre = (s) => h('pre', { class: 'howto-pre' }, s);
const keys = (...k) => k.map((x, i) => [i ? ' ' : null, h('kbd', {}, x)]);

const SECTIONS = [
  ['start', 'Getting started', () => [
    h('ol', {},
      h('li', {}, 'Open ', h('b', {}, 'Library'), ', type a nickname and a case number if you want them, then drop one or more cpinfo files on the drop area (or press Choose file). Every file of one drop or one file choice gets the same nickname and case number.'),
      h('li', {}, 'Wait for the status to show ready (indexing runs in the background), then click the cpinfo to open it in the ', h('b', {}, 'Viewer'), '.'),
      h('li', {}, 'Pick sections in the navigator on the left; search with ', ...keys('/'), '; tick categories to narrow the list.'),
      h('li', {}, 'Press ', h('b', {}, 'Share view'), ' to get a link that reopens exactly what you see.')),
    h('p', {}, 'Accepted files: ', code('.info'), ', ', code('.cpinfo'), ', ', code('.info.gz'), ', ', code('.info.tar.gz'),
      ', CPView history databases (', code('CPViewDB.dat'), ') on their own, the ', code('.tar'), ' cpinfo_collect.sh writes (see Collecting an MDS or a VSX), and Support Data Collector archives (', code('cpdata_collector'), ', from any Check Point machine: ', code('CK_..._<date>_<id>.tgz'), ', or on Maestro ', code('cpdata_collector_sp_<date>.tar.gz'), ').'),
    h('p', {}, 'While a file is indexed, the progress bar says what it is doing: unpacking, adding logs, reading sections, reading facts, reading history (the logs history below). Text that every cpinfo carries (schema and default files, often the same across versions) is stored once on the server, however many entries hold it. Files that differ in a few lines share everything but those lines. The other files of an upload are not kept a second time: their download links read them out of the upload.')]],
  ['library', 'Library', () => [
    h('ul', {},
      h('li', {}, h('b', {}, 'Find'), ': the search box matches nickname, case number, host, version and notes.'),
      h('li', {}, h('b', {}, 'Several machines in one upload'), ': a zip holding a cpinfo per machine (or a tar with them in two or more folders) becomes one entry per machine, named ', code('<folder>/<file>'), '. Every other file goes to the entry in its own folder, or else to the entry of its host; what is left becomes one collection. A collection tar from cpinfo_collect.sh stays one entry.'),
      h('li', {}, h('b', {}, 'Edit'), ' changes the nickname, case number and note. ', h('b', {}, 'Keep'), ' pins a cpinfo so the retention clean-up never deletes it.'),
      h('li', {}, h('b', {}, 'Full index'), ' makes Contains and Regex searches of that cpinfo much faster, closer to how DiagnosticsView searches, but takes much more disk (a sixth to a quarter of the uncompressed cpinfo). Build it only when you need it; ', h('b', {}, 'Remove full index'), ' frees the disk and goes back to the normal index. Results are the same either way.'),
      h('li', {}, h('b', {}, 'Retention'), ': cpinfos are deleted after a number of days (15 by default, ', code('CPV_RETENTION_DAYS'), ', 0 keeps everything). The expiry is shown on each cpinfo.'),
      h('li', {}, h('b', {}, 'Inbox'), ': files copied into the server\'s ', code('inbox/'), ' folder (inside the data folder) are imported without uploading. Handy for large files already on the server.'),
      h('li', {}, h('b', {}, 'Watchdog'), ': if the server stops responding for 30 seconds (', code('CPV_WATCHDOG_SECONDS'), ', 0 turns it off), it is restarted automatically. Each open browser shows a one-time pop-up with the time and the request that was running, and ', code('watchdog.log'), ' in the data folder records where the server was stuck.'),
      h('li', {}, 'The look (Theme, Colours, Day/Night) is per browser and changes only the layout, never the data.'))]],
  ['viewer', 'Viewer', () => [
    h('ul', {},
      h('li', {}, h('b', {}, 'Navigator'), ': every section of the cpinfo, embedded files by their full path. Tick categories to show only their sections.'),
      h('li', {}, h('b', {}, 'Search'), ': ', h('b', {}, 'Word'), ' finds whole words, ', h('b', {}, 'Contains'), ' finds any text, ', h('b', {}, 'Regex'), ' takes a regular expression (Python syntax, per line, case-sensitive unless it starts with ', code('(?i)'), '; press Enter to run it). A regex search stops after 20 seconds: make the pattern more specific, tick fewer categories, or build the Full index. Tick the scope box to search only the ticked categories. Results list file names that match first, then files that contain the text. Ctrl+F inside a section uses the same mode. One search across every cpinfo is available through the API (see API below).'),
      h('li', {}, h('b', {}, 'Tabs'), ': each section opens in a tab. ', ...keys('Alt+←', 'Alt+→'), ' move between tabs, middle-click closes one, right-click shows more.'),
      h('li', {}, h('b', {}, 'Every machine of a case'), ': when cpinfos share a case number, the ', h('b', {}, 'Case'), ' list above General info switches between them and keeps your search and open files. ',
        h('b', {}, 'Load all case files'), ' opens them together: one search covers every machine, and each result and tab starts with its hostname.'),
      h('li', {}, h('b', {}, 'Split view'), ': ', h('b', {}, 'Split'), ' at the end of the tabs, or right-click a tab, puts two files side by side. One find box searches both. ',
        h('b', {}, 'By time'), ' keeps two logs at the same moment, even in different formats; when the clocks differ, line up one event on both sides (scroll together Off) and press ', h('b', {}, 'Match clocks here'), '. ',
        h('b', {}, 'By line'), ' marks the differences. ', h('b', {}, 'Compare with'), ' in the tab menu opens the same file of another machine of the case.'),
      h('li', {}, h('b', {}, 'Mark a word'), ': double-click an address, a name or an id and every place it appears is outlined, on both sides of a split. ', ...keys('Esc'), ' clears it.'),
      h('li', {}, h('b', {}, 'In a section'), ': ', ...keys('Ctrl+F'), ' finds, ', ...keys('Enter'), ' / ', ...keys('Shift+Enter'), ' jump to the next or previous hit, click a line number to highlight the line, ', ...keys('Esc'), ' clears.'),
      h('li', {}, h('b', {}, 'General info'), ' sums up the machine (host, version, build, Jumbo take, type) from rules in the profile. ', h('b', {}, 'Lines'), ' lists every line with a tick box: untick one to hide it, tick it to show it again (saved in the current profile).'),
      h('li', {}, h('b', {}, 'Tables'), ': sections with a table rule (or a detectable layout) can be shown as a sortable, filterable table. Embedded SQLite databases open read-only.'),
      h('li', {}, h('b', {}, 'Objects & policy'), ': object tables from ', code('objects_5_0.C'), ' with references both ways, legacy rulebases, and a duplicate IP address check.'),
      h('li', {}, h('b', {}, 'Performance'), ': acceleration (SecureXL paths, F2F share, templates), CoreXL (instances, dispatcher, heavy connections), connections against their limit, licenses (trial, expired, expiring within 30 days), identity sources, and on a management the cpm_doctor and health check tests, failures first, with SK links. Each line opens the section it came from. The button shows when the entry has any of it. Snapshots below the checks: CPView\'s screen (', code('cpview -p'), '), vmstat, the busiest threads in top, the slowest cpm_doctor tests, and SmartEvent\'s short diagnostics, free and vmstat.'),
      h('li', {}, h('b', {}, 'CloudGuard'), ': on a management with the CloudGuard Controller (from ', code('cgcontroller_info.sh'), ' or ', code('cloud_proxy.elg'), '), every data center and imported object: what identifies it (cloud IDs, addresses, VPCs, groups, properties), how often the log names it, its errors by type with first and last time, and the identifiers only the log mentions (security groups, interfaces, subnets, Azure and GCP resources). Filter by name, ID, address or error; open one for its own log report, filtered by level, error type and words. Every ', code('cloud_proxy.elg.N.gz'), ' rotation is read once while the upload is indexed; an upload indexed by an older version reads them the first time the tab opens, with a note saying how long it should take.'),
      h('li', {}, h('b', {}, 'HTML reports'), ' (cpm_doctor, health check) open ', h('b', {}, 'Rendered'), ' by default, in a sandbox that cannot reach the network or the viewer; ', h('b', {}, 'Text'), ' shows the source.'),
      h('li', {}, h('b', {}, 'Topology'), ': a map of the Check Point machines this cpinfo knows (see Topology below).'),
      h('li', {}, h('b', {}, 'An MDS with its domains'), ': a cpinfo from cpinfo_collect.sh (see Collecting an MDS or a VSX) has a ', h('b', {}, 'Show'), ' list above the search: Everything, MDS level, or one domain. The navigator, categories, search and the Topology tab then cover only that part. Domains the MDS knows but that were not collected are listed greyed.'),
      h('li', {}, h('b', {}, 'A VSX with its virtual systems'), ': a VSX entry holds the box (VS0) and what was collected from each virtual device (see Collecting an MDS or a VSX). The ', h('b', {}, 'Show'), ' list offers Everything, the box (VS0), or one VS; the navigator, categories and search follow. A VS that was not collected is listed greyed. ', h('b', {}, 'Detach'), ' next to a VS takes its capture out into its own Library entry.'),
      h('li', {}, h('b', {}, 'Logs'), ': ', h('b', {}, 'Add logs'), ' adds a log collection (SmartEventCollectLogs, api status -s, DA logs, cpm_doctor...) to this entry (see Adding logs).'))]],
  ['topology', 'Topology', () => [
    h('p', {}, 'A map of the Check Point machines this cpinfo knows, from its own files. Management servers on top (the secondary next to the primary), log servers and SmartEvent below, gateways and clusters at the bottom (members inside the cluster box, with their cphaprob state on a gateway), other objects with SIC (OPSEC applications such as Tufin) on the right; plain hosts are left out. Lines: solid = gets policy from, dashed = sends logs to, dotted = sends alerts to, faint dashed = backup logs, thin = managed by; tick the legend to hide a kind. A red or amber dot marks a SIC problem: a SIC failure in the policy install log, an error code or a state other than communicating that no later log line contradicts (both are written only at SIC setup, so they go stale), a SIC name from another CA, or the three SIC names (certificate as seen in SIC sessions, registry MySICname, the object) not matching. Click a machine for its SIC names side by side, each finding and the file it came from. Each cpinfo draws its own map: a management, a gateway, a dedicated log server (every gateway and cluster that sends it logs, marked main or backup log server, and the management that manages it, from its installed database), an MDS, secondary MDS or MLM (the domain servers or domain log servers it hosts, their domains, the primary MDS, global objects), or one domain (take that domain\'s cpinfo with ', code('cpinfo -c <domain server>'), ', or, better, collect the whole MDS with the script below).'),
    h('p', {}, h('b', {}, 'Tiers or Orbit'), ': the switch next to the title picks the drawing; your browser remembers the choice.'),
    h('ul', {},
      h('li', {}, h('b', {}, 'Tiers'), ': the rows described above.'),
      h('li', {}, h('b', {}, 'Orbit'), ': the management (or the MDS) in the centre, the secondary right beside it with a single line to it, log servers and SmartEvent as moons on the near ring, everything else (gateways, clusters, domain servers, OPSEC hosts) on the outer ring, cluster members as small satellites of their cluster. When the outer machines do not fit one ring, they go on layered rings with a lane between them; each ring sits in the gaps of the one inside it, so lines to the centre pass between machines. Point at a ring to look at that layer alone: its machines (a cluster and its members always share one layer) and their lines stand out, the other layers fade. When two machines have several relationships they share one line, labelled with all of them ("gets policy from, sends logs to (main)"). Policy and "managed by" lines towards the secondary are drawn to the primary, so the secondary does not double every line. Up to 15 machines every line is labelled; on bigger maps a line is labelled when you point at or select one of its ends.'),
      h('li', {}, h('b', {}, 'Moving around'), ': drag a machine to move it (a cluster brings its members), drag the background to pan, the wheel zooms at the pointer. ', h('b', {}, 'Fit'), ' shows the whole map; ', h('b', {}, 'Reset layout'), ' puts every machine back. Positions are kept by your browser, per cpinfo and per domain.'),
      h('li', {}, h('b', {}, 'Show'), ': untick single gateways, clusters, VSX and virtual devices, log servers or SmartEvent to take them and their lines off the map (both styles). Management servers always stay. The number beside each is how many the map has.'),
      h('li', {}, h('b', {}, 'Finding a machine'), ': type part of a name or an IP in the find field. The matching machines, the machines they connect to and those lines stay; the rest fades. Clicking a machine does the same for it; click it again (or the background) to unselect. A cluster brings its members. Finding or selecting the management shows it alone, since everything connects to it.'),
      h('li', {}, h('b', {}, 'Problems'), ': machines with a SIC error or warning get a thick red or amber outline. The red or amber count at the top is a button: it fades everything but those machines. With nothing selected, the side panel lists them, errors first; click a name to select it.'),
      h('li', {}, h('b', {}, 'Domains'), ': on the map of an MDS collected with the script, each domain server shows how many gateways and findings its domain has; double-click it to open that domain\'s own map (the same as choosing it in Show).'),
      h('li', {}, h('b', {}, 'VSX'), ': a VSX cpinfo draws the inside of the box, from its VS0 capture: the box in the centre (Orbit) or on top (Tiers), its virtual switches and routers, its virtual systems (and those in bridge mode), a line from each to the box, and the WRP links between them, labelled with the WRP name and IP. A device managed from another domain is drawn see-through, with the domain on it. Click a device for its VS ID, domain, policy, interfaces, WRP links and routes (from ', code('$FWDIR/state/local/VSX/local.vsall'), '), and ', h('b', {}, 'Show the VS n capture'), ' to look at its own cpinfo. Red: SIC not trusted in ', code('vsx stat'), '; amber: a virtual system with no policy, or a device configured but not running (or the reverse). A VS captured on its own has only ', code('vsx stat'), ', so its map shows the devices without their wiring. On a management or domain map, a VSX box and its members are VSX machines, each virtual device has its type and a line to its box, and a device or box managed in another domain is see-through (on a domain map, the box comes from the other domains\' files in an MDS collection).'))]],
  ['collect', 'Collecting an MDS or a VSX', () => [
    h('p', {}, 'A plain cpinfo sees one context: an MDS cpinfo misses what happens inside each domain, a VSX cpinfo sees only the virtual device it ran in. ', code('cpinfo_collect.sh'), ' takes one cpinfo and adds, per domain or per virtual device, only what is worth reading, all in one file to upload. It finds out what it runs on (MDS, VSX, or anything else, where it takes a plain cpinfo) and says what it collects as it goes, so you can judge what you are about to share.'),
    h('ol', {},
      h('li', {}, h('a', { href: '/cpinfo_collect.sh', download: 'cpinfo_collect.sh' }, 'Download cpinfo_collect.sh'), ' and copy it to the MDS (or MLM) or the VSX gateway; on a VSX cluster, to the member that is active for the virtual systems in question.'),
      h('li', {}, 'In expert mode: ', code('chmod +x cpinfo_collect.sh'), ' once, then ', code('./cpinfo_collect.sh'), '. On a VSX, ', code('./cpinfo_collect.sh 2 4'), ' takes only those virtual devices (VS0 is always taken). It takes about as long as one cpinfo and prints the file to send.'),
      h('li', {}, 'Look inside if in doubt (', code('tar -tvf <file>'), '), then upload ', code('/var/log/<host>_<mds|vsx|cpinfo>_<date>.tar'), ' to the Library like any cpinfo. It becomes one entry; the Viewer\'s Show list switches between everything, the MDS level or the box (VS0), and each domain or VS.')),
    h('h3', {}, 'On an MDS'),
    h('p', {}, 'An MDS-level cpinfo, and from each domain server (', code('$MDSDIR/customers/<domain server>/'), '), about 1 MB a domain:'),
    h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Files'), h('th', {}, 'Why'))),
      h('tbody', {}, [
        ['CPsuite-R*/fw1/conf/objects_5_0.C', 'the domain\'s objects: its gateways, clusters, log servers, SIC names (the domain map)'],
        ['CPsuite-R*/fw1/conf/rulebases_5_0.fws, InternalCA.C', 'policy package names, the domain\'s CA'],
        ['CPsuite-R*/fw1/log/*.elg*', 'fwm (with rotations), cpca, fwd, fwmha (sync with the secondary), cpdiag'],
        ['CPshrd-R*/registry/HKLM_registry.data', 'the domain server\'s own registry: its MySICname for the SIC check; not in cpinfo -c'],
        ['CPshrd-R*/log/*.elg', 'the domain\'s cpd, sic_info, quidapi, msgd; not in cpinfo -c'],
        ['CPrt-R*/log_indexer/log/*.elg', 'log indexing, for "logs not showing"; not in cpinfo -c'],
        ['CPSmartLog-R*/log/*.elg', 'the domain\'s SmartLog server; not in cpinfo -c'],
      ].map(([f, why]) => h('tr', {}, h('td', { class: 'mono' }, f), h('td', {}, why))))),
    h('p', {}, 'Left out on purpose: binary logs (fw.log, audit), the product schema and default tables that are the same in every domain, and the large encoded update files. The domain files show under their real paths (', code('/opt/CPmds-R82/customers/<domain server>/...'), ').'),
    h('h3', {}, 'On a VSX gateway'),
    h('p', {}, 'A cpinfo of VS0, the box: with CPView history and the box\'s wiring (', code('local.vsall'), ': every device\'s interfaces, WRP links, routes and managing domain). Then, from each virtual device, in its own context (well under 1 MB a VS; the lab box with four took 3 minutes in all, against 9 for a cpinfo of each):'),
    h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, h('th', {}, 'What'), h('th', {}, 'Why'))),
      h('tbody', {}, [
        ['ip route, ip addr, arp -an, netstat -nap', 'its routes, addresses, neighbours and open sockets'],
        ['fw stat, enabled_blades', 'its policy and blades'],
        ['fw ctl pstat, fw ctl multik stat, fwaccel stats -s, fw tab -t connections -s', 'kernel memory, CoreXL, SecureXL and connections counters'],
        ['cpstat fw, cpstat vpn, cphaprob state', 'firewall, VPN and cluster state'],
        ['CTX0000<id>/log/*.elg (CPshrd, fw1, CPcvpn)', 'its own cpd, sic_info, fwd, fwk, vpnd ... logs'],
        ['CTX0000<id>/registry/HKLM_registry.data', 'its registry: its SIC name'],
      ].map(([f, why]) => h('tr', {}, h('td', { class: 'mono' }, f), h('td', {}, why))))),
    h('p', {}, 'Each command shows as a section ', code('[VS <id> <name>] <command>'), ', each file under ', code('/vs/<id>/'), '. A full VS cpinfo taken by hand (', code('vsenv <id>'), ', then ', code('cpinfo'), ') and uploaded on its own stands alone in the Library, and moves into its box\'s VS0 entry when that is added: same host, same box, same device list, taken within 7 days of each other. Its nickname, case number and note go with it. A second capture of a VS the box already has stays its own entry, with a note.'),
    h('p', {}, 'The script refuses to run without cpinfo or with less than 2 GB free in ', code('/var/log'), ', and cleans up if interrupted. It only leaves its tar in /var/log.')]],
  ['logs', 'Adding logs (SmartEvent, api status, DA, cpm_doctor...)', () => [
    h('p', {}, 'Log collections can be added to a cpinfo, or uploaded on their own. Their text files become sections, searched like the cpinfo\'s own. Recognised by name or content:'),
    h('ul', {},
      h('li', {}, code('SmartEventCollectLogs'), ' (', code('AllSmartEvent.out.tgz'), '): under ', code('/SmartEventCollectLogs/'), ' (', code('/SmartEventCollectLogs/2/'), ' for a second one). Run it once; on an MDS it covers every domain.'),
      h('li', {}, code('api status -s <comment>'), ' (', code('<date>_api_data_<comment>.tgz'), ' in ', code('$MDS_FWDIR/log'), '), the CPUSE Deployment Agent logs (', code('da_cli collect_logs'), '), ', code('cpm_doctor'), ' reports, ', code('sho_debug.sh'), ' and the CloudGuard Controller logs (', code('cgcontroller_info.sh'), ').'),
      h('li', {}, 'Anything else: a log file of any name (', code('messages.1'), ', ', code('fwd.elg'), ', a ', code('.csv'), ' or a file with no extension), or a tar, tar.gz, tar.bz2, tar.xz, zip, gz, bz2 or xz archive. Archives are unpacked, archives inside them too; text files are kept and binary files skipped. 7-Zip and RAR cannot be unpacked: repack them as zip or tar.gz.')),
    h('p', {}, 'Where the files go:'),
    h('ul', {},
      h('li', {}, 'Files of the entry\'s own machine keep their real paths. The machine comes from the host name in ', code('.elg'), ' lines or in ', code('/var/log/messages'), '; a collection that names no host takes the host of the files it shares with another source.'),
      h('li', {}, 'Another machine\'s files go under ', code('/hosts/<host>/'), ', a collection whose host is unknown under ', code('/sources/<n>/'), ', and the CloudGuard Controller\'s flat files under ', code('CloudGuardController/'), '.'),
      h('li', {}, 'A file the entry already has (the same bytes, or a log that is a run of lines of a longer copy, such as an older ', code('cpm.elg'), ') is not added twice. Each collection gets a ', code('Source <n>'), ' section listing what it added, what it left out and why, its empty files, and nested archives kept unexpanded (database exports and backups).'),
      h('li', {}, 'Nested archives are opened up to 3 levels, into ', code('<archive>.d/'), '. Binary files are skipped.')),
    h('p', {}, 'Adding: ', h('b', {}, 'Add logs'), ' in the Library or the Viewer header; pick one file or several at once. The entry re-indexes once. The × next to a listed collection removes it. Log collections uploaded in the Library with a case number that already has an entry are added to that entry instead, as with Add logs (to the entry of the same machine when the case has several, else its newest cpinfo); cpinfos always get their own entry. A collection uploaded with no case number, or the first of a new case, becomes a ', h('b', {}, 'Logs only'), ' entry, with its host, version, Jumbo take and date taken from its files; more logs can be added to it the same way.')]],
  ['cpview', 'CPView history', () => [
    h('p', {}, 'Opens from the ', h('b', {}, 'CPView history'), ' button in the viewer (or directly for an uploaded CPView database).'),
    h('ul', {},
      h('li', {}, h('b', {}, 'Charts'), ': tick a preset on the left, or open a table in the Explorer, choose what to split by (per core, per interface...) and click a column.'),
      h('li', {}, h('b', {}, 'Names'), ': the Explorer shows readable table and column names by default; ', h('b', {}, 'Original names'), ' switches to the database\'s own and back (hover shows the other). ', h('b', {}, 'Dictionary'), ' opens the CPView history dictionary at the bottom of this page.'),
      h('li', {}, h('b', {}, 'Time zone'), ': the picker on the bar shows times in the machine\'s zone (and where that was read), your browser\'s, UTC or any other zone; the axes, the window, the From / to picker and tooltips follow it. Kept per browser.'),
      h('li', {}, h('b', {}, 'Logs history'), ': a second source next to the CPView database, built at index time from the entry\'s logs: sar (CPU, memory, network, disk), ', code('api.csv'), ' calls, Java heap from ', code('cpm.elg'), ' and friends, cpwd and fwd events, core files, failed tasks, ', code('/var/log/messages'), ' (cluster state changes, cluster policy installs, link up and down, hung tasks, segfaults, out of memory, file system errors, NTP, failed logins, CPU spikes), policy installs on the management (duration, targets, failure reason, phase timings) and fetches on the gateway, failovers (', code('cphaprob -h show_failover'), ', Maestro ', code('sp_failover_data'), '), postgres (slow statements, checkpoints, restarts, errors per message per hour, in postgres\' own zone), Spark\'s ', code('dmesg'), ', ', code('fwm.elg'), ' blocked handlers, from a Support Data Collector its spike detective CSV and health check charts, and from a SmartEventCollectLogs Solr requests and errors, the log query journal, SmartView SQL times, RFL errors, cpsead and cpsemd blocked handlers, log indexer read rates, Log Exporter rates and RAD cloud lookups. Its sections are under Predefined. A log that came twice (in the cpinfo and again in added logs) is counted once.'),
      h('li', {}, h('b', {}, 'Console view'), ': the ', h('b', {}, 'Console view'), ' button replaces the page with CPView\'s own screen, as ', code('cpview -t'), ' shows it on the machine: its menus and screens come from the machine\'s own CPView configuration, so a gateway, a management, a log server or an MDS each show their own. Arrows move in the menus, Enter scrolls the screen and Esc goes back; - and + step a minute, Page Down and Page Up an hour, < and > go to the oldest and newest sample, t picks a time. The mouse works too. The Console theme opens in this view; ', h('b', {}, 'Chart view'), ' goes back.'),
      h('li', {}, h('b', {}, 'Time window'), ': one window for every chart. Set it with the From / to picker, a quick Span (15 min to 7 days, centred on the current window), the arrows, − / +, or Whole range. The bar under the picker shows where the window sits in the whole history: drag it to move in time, click beside it to jump.'),
      h('li', {}, h('b', {}, 'On a chart'), ': drag across it to zoom to that range, double-click for the whole range, ', ...keys('Ctrl'), ' (', ...keys('⌘'), ' on a Mac) + wheel zooms at the pointer, ', ...keys('Shift'), ' + wheel or a sideways swipe moves in time. A plain wheel scrolls the page.'),
      h('li', {}, h('b', {}, 'Predefined'), ' sections come from the built-in rules (DiagnosticsView\'s, when the server has them) and are listed first; ', h('b', {}, 'User defined'), ' sections, your own sets of charts, follow.'),
      h('li', {}, h('b', {}, 'Order'), ': drag a user-defined section by its name (⋮⋮) and drop it above or below another one. The order is kept by your browser only, so nobody else\'s list changes.'),
      h('li', {}, h('b', {}, 'Remove and undo'), ': × removes one chart from a section, Delete removes the whole section. The message that follows has ', h('b', {}, 'Undo'), ' for 10 seconds, which puts it back as it was. Categories > History keeps every version of the profile as well.'),
      h('li', {}, h('b', {}, 'Starter sections'), ': the shared profile comes with sections for drops, acceleration paths, kernel memory, CPU interrupts and spikes, disk I/O, process leaks, VPN health and the management server. When some are missing (deleted, or a profile made empty), ', h('b', {}, 'Restore starter sections'), ' adds them back in one click; sections you still have are left as they are.'),
      h('li', {}, h('b', {}, 'Close-up'), ': ⤢ on a chart opens it large, with the same window and filters. There the plain wheel zooms, ', ...keys('←', '→'), ' move, ', ...keys('+', '−'), ' zoom, ', ...keys('Esc'), ' closes.'),
      h('li', {}, h('b', {}, 'Many cores or interfaces'), ': filter which ones are drawn, for example ', code('0-3, 7'), ', ', code('!0'), ' or ', code('eth*, !lo'), '; click a legend entry to hide or show one. With many series each line is drawn from fewer points; zoom in for every sample.')),
    h('p', {}, h('b', {}, 'Make your own section'), ':'),
    h('ol', {},
      h('li', {}, 'Pick a profile you can edit (global, or your own; default is read-only).'),
      h('li', {}, 'Get the charts you want on the right: tick them in Predefined or in your sections, or open a table in the Explorer and click a column (choose a split first for per-core or per-interface lines).'),
      h('li', {}, 'Press ', h('b', {}, 'Save charts as section'), '. Choose ', h('b', {}, 'New section'), ' and type a name, or ', h('b', {}, 'Add to'), ' one of your sections, then Save.'),
      h('li', {}, 'It appears under User defined and is saved in the profile, so everyone using that profile has it, for every cpinfo. A chart whose table a cpinfo lacks is left out for that cpinfo.'))]],
  ['categories', 'Categories and profiles', () => [
    h('p', {}, 'Categories group sections (Performance, VPN, Licensing...). Profiles hold your changes to categories, general info, table views and section defaults:'),
    h('ul', {},
      h('li', {}, h('b', {}, 'default'), ': the built-in rules, read-only. Check Point\'s DiagnosticsView XMLs if the server has them (see Setup below), otherwise the starter rules shipped with cpinfo-viewer.'),
      h('li', {}, h('b', {}, 'global'), ': shared by everyone and used by default. Saved as ', code('.user.xml'), ' files, so improvements can be committed back. Never put customer names, addresses or case details in it.'),
      h('li', {}, h('b', {}, 'Personal profiles'), ': New profile makes one. ', h('b', {}, 'Start from'), ' picks what it begins with: empty (built-in rules only) or a copy of any profile, global or a personal one. A copy takes everything: categories, general info lines, tables, viewers and CPView sections; after that the two are independent. The profile you pick is remembered by your browser only.')),
    h('p', {}, h('b', {}, 'Make a category'), ': + New category, then either let it pick up sections automatically (whole words or any text in the section name, optionally content hits) or add sections by hand from the search (tick Regex next to it to add a regular expression on section names as one rule). The preview shows what it catches in a real cpinfo; Exclude drops an automatic pick. Built-in categories are copied to My categories before you change them.'),
    h('p', {}, h('b', {}, 'History'), ' keeps every saved version and restores any of them. ', h('b', {}, 'Import .user.xml'), ' and ', h('b', {}, 'Export'), ' exchange profiles with DiagnosticsView.')]],
  ['gaia', 'Setup: on a Gaia machine', () => [
    h('p', {}, 'Gaia R82 has Podman (4.0.2, runs as root, no systemd). cpinfo-viewer runs there on the host network: no bridge, no NAT, no tunnel. Tested on an R82 management, including a reboot. Run these in expert mode.'),
    h('h3', {}, '1. Get the image onto Gaia'),
    h('p', {}, 'Gaia usually has no internet access, so build the image elsewhere and copy it over:'),
    pre('# on a machine with Docker, in the cpinfo-viewer checkout\ndocker build -t localhost/cpinfo-viewer:latest .\ndocker save localhost/cpinfo-viewer:latest | gzip > cpinfo-viewer-image.tar.gz\nscp cpinfo-viewer-image.tar.gz admin@<gaia>:/var/log/\n\n# on Gaia\npodman load -i /var/log/cpinfo-viewer-image.tar.gz'),
    h('h3', {}, '2. Run it'),
    pre('mkdir -p /var/log/cpinfo-viewer/data\npodman run -d --name cpinfo-viewer --network host --restart=always \\\n  -v /var/log/cpinfo-viewer/data:/data localhost/cpinfo-viewer:latest\ncurl_cli -s http://127.0.0.1:4434/api/health'),
    h('p', {}, 'Open ', code('http://<gaia address>:4434'), '. Data (and the editable global profile) live in ', code('/var/log/cpinfo-viewer/data'),
      ', on Gaia\'s large partition. If the machine is also a gateway, the policy must allow port 4434 from your network.'),
    h('h3', {}, '3. Start it after a reboot'),
    h('p', {}, 'Podman has no daemon to bring containers back, and Gaia mounts the cgroups only after its boot scripts run, so the start waits for them. Gaia runs ', code('/etc/rc.d/rc.local.user'), ' at boot (add the lines if the file already exists):'),
    pre("cat > /etc/rc.d/rc.local.user <<'EOT'\n( for i in $(seq 120); do [ -d /sys/fs/cgroup/cpu ] && break; sleep 5; done\n  podman start cpinfo-viewer ) >/var/log/cpinfo-viewer/boot.log 2>&1 &\nEOT\nchmod +x /etc/rc.d/rc.local.user"),
    h('p', {}, h('b', {}, 'Update'), ': load the new image, then ', code('podman rm -f cpinfo-viewer'), ' and run the same ', code('podman run'), ' line again; the data folder is kept.')]],
  ['setup', 'Setup: DiagnosticsView rules', () => [
    h('p', {}, 'cpinfo-viewer does not ship Check Point\'s DiagnosticsView rule files. If you have DiagnosticsView, give the server a copy of its XMLs and the ',
      h('b', {}, 'default'), ' profile uses them instead of the starter rules.'),
    h('h3', {}, '1. Copy the XMLs'),
    h('p', {}, 'From the folder of an installed DiagnosticsView that holds ', code('Categories.xml'), ', copy these into one folder (for example ', code('dv-config'), '):'),
    pre('Categories.xml\nGeneralInfo.xml\nSectionDefaults.xml\nTableViewPrefs.xml\nCPViewDbPredefined.xml'),
    h('p', {}, 'To find that folder on Windows (PowerShell):'),
    pre("Get-ChildItem 'C:\\Program Files*' -Recurse -Filter Categories.xml -ErrorAction SilentlyContinue |\n  Select-Object FullName"),
    h('p', {}, 'Only the base files are needed; ', code('*.user.xml'), ' files are your own changes and belong in a profile (Import .user.xml).'),
    h('h3', {}, '2. Point the server at the folder'),
    h('p', {}, 'The setting is ', code('CPV_DEFAULTS_DIR'), '. Restart the server after setting it.'),
    h('p', {}, h('b', {}, 'Docker Compose'), ': mount the folder read-only and set the variable in ', code('compose.yaml'), ':'),
    pre('services:\n  cpinfo-viewer:\n    volumes:\n      - ./data:/data\n      - /path/to/dv-config:/defaults:ro\n    environment:\n      CPV_DEFAULTS_DIR: /defaults'),
    pre('docker compose up -d'),
    h('p', {}, h('b', {}, 'docker run'), ':'),
    pre('docker run -d -p 4434:4434 -v "$PWD/data:/data" \\\n  -v /path/to/dv-config:/defaults:ro -e CPV_DEFAULTS_DIR=/defaults cpinfo-viewer:local'),
    h('p', {}, h('b', {}, 'Podman (Quadlet unit)'), ': in ', code('deploy/podman/cpinfo-viewer.container'), ' uncomment these two lines, then ',
      code('systemctl --user daemon-reload && systemctl --user restart cpinfo-viewer'), ':'),
    pre('Volume=%h/cpinfo-viewer-dv:/defaults:ro,Z\nEnvironment=CPV_DEFAULTS_DIR=/defaults'),
    h('p', {}, h('b', {}, 'Gaia (Podman)'), ': copy the folder to ', code('/var/log/cpinfo-viewer/dv-config'), ', then re-create the container with two more options (the data folder is kept):'),
    pre('podman rm -f cpinfo-viewer\npodman run -d --name cpinfo-viewer --network host --restart=always \\\n  -v /var/log/cpinfo-viewer/data:/data \\\n  -v /var/log/cpinfo-viewer/dv-config:/defaults:ro -e CPV_DEFAULTS_DIR=/defaults \\\n  localhost/cpinfo-viewer:latest'),
    h('p', {}, h('b', {}, 'Native install (Linux or Mac)'), ':'),
    pre('CPV_DEFAULTS_DIR=/path/to/dv-config cpinfo-viewer serve'),
    h('p', {}, 'For the systemd service (', code('deploy/install.sh'), '), add ', code('CPV_DEFAULTS_DIR=/path/to/dv-config'), ' to ', code('/etc/cpinfo-viewer.env'), '.'),
    h('p', {}, h('b', {}, 'Windows app'), ': set the variable for your account, then quit cpinfo-viewer (close its window) and start it again:'),
    pre('setx CPV_DEFAULTS_DIR "C:\\Users\\you\\dv-config"'),
    h('p', {}, 'Containers (Docker, Podman, Gaia) read the folder whatever its owner and permissions. A native install or service reads it as the account it runs as, so make it readable first: ', code('chmod -R a+rX /path/to/dv-config'), '.'),
    h('h3', {}, '3. Check'),
    h('p', {}, 'The line at the top of this page says which built-in rules this server loaded, or that it cannot read them. Other settings (port, data folder, retention, watchdog) are listed in the README.')]],
  ['api', 'API, for scripts and agents', () => [
    h('p', {}, 'Everything the page does goes through a JSON API, so a script or an AI agent can do anything a person can: upload, browse, search, read general info and tables, chart CPView history, and edit categories, profiles and CPView sections. There are no logins.'),
    h('ul', {},
      h('li', {}, 'The ', h('b', {}, 'API'), ' tab lists every endpoint of this server with its parameters. ', code('/api/docs'), ' lets you try calls in the browser; ', code('/api/openapi.json'), ' is the machine-readable description. The guide with workflows and examples is ', code('docs/api.md'), ' in the repository.'),
      h('li', {}, 'Only through the API (for now): one search across every cpinfo (', code('/api/search'), '). Regex search is in the Viewer and in the API (', code('mode=regex'), ').'),
      h('li', {}, 'Saves to a profile accept ', code('base_version'), ': if someone saved in between, the call is refused (409) instead of overwriting their change.')),
    pre("curl -s 'http://<server>:4434/api/search?q=(?i)fwk_.*crash&mode=regex&limit=50'")]],
  ['cpvdict', 'CPView history dictionary', cpviewDictionary],
];

// What each CPView history table is about, by feature area, with a filter. Shown last in How to.
function cpviewDictionary() {
  const groups = dictionary();
  const q = h('input', { class: 'field', type: 'search', placeholder: 'Filter: a name, a raw table or column name, or words from the text',
    'aria-label': 'Filter the CPView dictionary', style: { width: '100%', maxWidth: '560px' } });
  const count = h('span', { class: 'muted small' });
  const list = h('div', { class: 'cpvdict' });
  const draw = () => {
    clear(list);
    let shown = 0;
    for (const g of groups) {
      const hits = g.tables.filter((e) => !q.value.trim() || matches(g, e, q.value));
      if (!hits.length) continue;
      shown += hits.length;
      list.append(h('h3', {}, g.area), g.about ? h('p', {}, g.about) : null,
        h('dl', {}, hits.flatMap((e) => [
          h('dt', {}, h('b', {}, e.label), ' ', h('code', { class: 'muted' }, e.raw)),
          h('dd', {}, e.text ? h('div', {}, e.text) : null,
            e.columns.length ? h('details', {}, h('summary', { class: 'muted small' }, `${e.columns.length} columns`),
              h('ul', { class: 'small' }, e.columns.map(([label, raw]) => h('li', {}, label, ' ', h('code', { class: 'muted' }, raw))))) : null)])));
    }
    const total = groups.reduce((n, g) => n + g.tables.length, 0);
    count.textContent = q.value.trim() ? `${shown} of ${total} tables` : `${total} tables`;
    if (!shown) list.append(h('p', { class: 'muted' }, 'Nothing matches.'));
  };
  q.oninput = debounce(draw, 150);
  draw();
  return [
    h('p', { class: 'note' }, h('b', {}, 'Disclaimer: '), 'these explanations are Claude\'s (an AI\'s) interpretation of the table and column names, written from general Check Point knowledge and not checked against Check Point documentation. Some are likely incomplete or wrong; ones marked "(assessment)" are the least certain. Treat them as a starting point, not as a reference.'),
    h('p', {}, 'The tables CPView history records, as the Explorer in CPView history lists them (with readable names on), grouped by feature area. Each table shows its name in the database; open its columns to see what it records. Tables seen on R82 gateways, management servers, an MDS and a VSX; other versions and blades can have more, which the Explorer still names word by word.'),
    h('div', { class: 'row', style: { gap: '10px', alignItems: 'center', margin: '8px 0' } }, q, count),
    list];
}

// A guide page: contents on the left, sections on the right. Shared by How to and API.
// sections: [id, title, () => nodes]; route: the page's hash (contents links scroll, they do not navigate).
export function guidePage(root, { route, heading, intro = [], sections }) {
  const toc = h('nav', { class: 'howto-toc', 'aria-label': 'Guide sections' });
  const body = h('div', { class: 'howto-body' });
  body.append(h('h1', {}, heading), ...intro);
  for (const [id, title, content] of sections) {
    toc.append(h('a', { href: route, onclick: (e) => { e.preventDefault(); document.getElementById('howto-' + id)?.scrollIntoView({ behavior: 'smooth' }); } }, title));
    body.append(h('section', { id: 'howto-' + id }, h('h2', {}, title), ...content()));
  }
  clear(root).append(h('div', { class: 'howto' }, toc, body));
  return { toc, body };
}

export function render(root, ctx, section = '') {
  const status = h('p', { class: 'note' }, 'Checking this server...');
  api.health().then((r) => {
    status.textContent = r.builtin === 'checkpoint'
      ? 'This server uses Check Point\'s DiagnosticsView XMLs as its built-in rules.'
      : r.builtin === 'unreadable'
      ? 'This server was given DiagnosticsView XMLs (CPV_DEFAULTS_DIR) but cannot read them. Make the folder readable (chmod -R a+rX on it) and restart; see Setup.'
      : 'This server uses the starter rules shipped with cpinfo-viewer. To use DiagnosticsView\'s own rules, see Setup.';
  }).catch(() => { status.textContent = ''; });
  guidePage(root, { route: '#/howto', heading: 'How to use cpinfo-viewer', intro: [status], sections: SECTIONS });
  if (section) requestAnimationFrame(() => document.getElementById('howto-' + section)?.scrollIntoView());   // #/howto/<section>
}
