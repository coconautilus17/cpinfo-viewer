// How to: a short guide to every page, plus setup notes (DiagnosticsView rule XMLs for each way of running it).
import { api } from './api.js';
import { h, clear } from './util.js';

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
      ', and CPView history databases (', code('CPViewDB.dat'), ') on their own.')]],
  ['library', 'Library', () => [
    h('ul', {},
      h('li', {}, h('b', {}, 'Find'), ': the search box matches nickname, case number, host, version and notes.'),
      h('li', {}, h('b', {}, 'Edit'), ' changes the nickname, case number and note. ', h('b', {}, 'Keep'), ' pins a cpinfo so the retention clean-up never deletes it.'),
      h('li', {}, h('b', {}, 'Retention'), ': cpinfos are deleted after a number of days (15 by default, ', code('CPV_RETENTION_DAYS'), ', 0 keeps everything). The expiry is shown on each cpinfo.'),
      h('li', {}, h('b', {}, 'Inbox'), ': files copied into the server\'s ', code('inbox/'), ' folder (inside the data folder) are imported without uploading. Handy for large files already on the server.'),
      h('li', {}, 'The look (Theme, Colours, Day/Night) is per browser and changes only the layout, never the data.'))]],
  ['viewer', 'Viewer', () => [
    h('ul', {},
      h('li', {}, h('b', {}, 'Navigator'), ': every section of the cpinfo, embedded files by their full path. Tick categories to show only their sections.'),
      h('li', {}, h('b', {}, 'Search'), ': ', h('b', {}, 'Word'), ' finds whole words, ', h('b', {}, 'Contains'), ' finds any text. Tick the scope box to search only the ticked categories. Results list file names that match first, then files that contain the text.'),
      h('li', {}, h('b', {}, 'Tabs'), ': each section opens in a tab. ', ...keys('Alt+←', 'Alt+→'), ' move between tabs, middle-click closes one.'),
      h('li', {}, h('b', {}, 'In a section'), ': ', ...keys('Ctrl+F'), ' finds, ', ...keys('Enter'), ' / ', ...keys('Shift+Enter'), ' jump to the next or previous hit, click a line number to highlight the line, ', ...keys('Esc'), ' clears.'),
      h('li', {}, h('b', {}, 'General info'), ' sums up the machine (host, version, type) from rules in the profile.'),
      h('li', {}, h('b', {}, 'Tables'), ': sections with a table rule (or a detectable layout) can be shown as a sortable, filterable table. Embedded SQLite databases open read-only.'),
      h('li', {}, h('b', {}, 'Objects & policy'), ': object tables from ', code('objects_5_0.C'), ' with references both ways, legacy rulebases, and a duplicate IP address check.'))]],
  ['cpview', 'CPView history', () => [
    h('p', {}, 'Opens from the ', h('b', {}, 'CPView history'), ' button in the viewer (or directly for an uploaded CPView database).'),
    h('ul', {},
      h('li', {}, h('b', {}, 'Charts'), ': tick a preset on the left, or open a table in the Explorer, choose what to split by (per core, per interface...) and click a column.'),
      h('li', {}, h('b', {}, 'Time window'), ': one window for every chart. Set it with the From / to picker, a quick Span (15 min to 7 days, centred on the current window), the arrows, − / +, or Whole range. The bar under the picker shows where the window sits in the whole history: drag it to move in time, click beside it to jump.'),
      h('li', {}, h('b', {}, 'On a chart'), ': drag across it to zoom to that range, double-click for the whole range, ', ...keys('Ctrl'), ' (', ...keys('⌘'), ' on a Mac) + wheel zooms at the pointer, ', ...keys('Shift'), ' + wheel or a sideways swipe moves in time. A plain wheel scrolls the page.'),
      h('li', {}, h('b', {}, 'Close-up'), ': ⤢ on a chart opens it large, with the same window and filters. There the plain wheel zooms, ', ...keys('←', '→'), ' move, ', ...keys('+', '−'), ' zoom, ', ...keys('Esc'), ' closes.'),
      h('li', {}, h('b', {}, 'Many cores or interfaces'), ': filter which ones are drawn, for example ', code('0-3, 7'), ', ', code('!0'), ' or ', code('eth*, !lo'), '; click a legend entry to hide or show one. With many series each line is drawn from fewer points; zoom in for every sample.'))]],
  ['categories', 'Categories and profiles', () => [
    h('p', {}, 'Categories group sections (Performance, VPN, Licensing...). Profiles hold your changes to categories, general info, table views and section defaults:'),
    h('ul', {},
      h('li', {}, h('b', {}, 'default'), ': the built-in rules, read-only. Check Point\'s DiagnosticsView XMLs if the server has them (see Setup below), otherwise the starter rules shipped with cpinfo-viewer.'),
      h('li', {}, h('b', {}, 'global'), ': shared by everyone and used by default. Saved as ', code('.user.xml'), ' files, so improvements can be committed back. Never put customer names, addresses or case details in it.'),
      h('li', {}, h('b', {}, 'Personal profiles'), ': New profile makes one (optionally a copy of the current one). The profile you pick is remembered by your browser only.')),
    h('p', {}, h('b', {}, 'Make a category'), ': + New category, then either let it pick up sections automatically (whole words or any text in the section name, optionally content hits) or add sections by hand from the search. The preview shows what it catches in a real cpinfo; Exclude drops an automatic pick. Built-in categories are copied to My categories before you change them.'),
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
    h('p', {}, 'The line at the top of this page says which built-in rules this server loaded, or that it cannot read them. Other settings (port, data folder, retention) are listed in the README.')]],
];

export function render(root, ctx) {
  const toc = h('nav', { class: 'howto-toc', 'aria-label': 'Guide sections' });
  const body = h('div', { class: 'howto-body' });
  const status = h('p', { class: 'note' }, 'Checking this server...');
  api.health().then((r) => {
    status.textContent = r.builtin === 'checkpoint'
      ? 'This server uses Check Point\'s DiagnosticsView XMLs as its built-in rules.'
      : r.builtin === 'unreadable'
      ? 'This server was given DiagnosticsView XMLs (CPV_DEFAULTS_DIR) but cannot read them. Make the folder readable (chmod -R a+rX on it) and restart; see Setup.'
      : 'This server uses the starter rules shipped with cpinfo-viewer. To use DiagnosticsView\'s own rules, see Setup.';
  }).catch(() => { status.textContent = ''; });
  body.append(h('h1', {}, 'How to use cpinfo-viewer'), status);
  for (const [id, title, content] of SECTIONS) {
    toc.append(h('a', { href: '#/howto', onclick: (e) => { e.preventDefault(); document.getElementById('howto-' + id)?.scrollIntoView({ behavior: 'smooth' }); } }, title));
    body.append(h('section', { id: 'howto-' + id }, h('h2', {}, title), ...content()));
  }
  clear(root).append(h('div', { class: 'howto' }, toc, body));
}
