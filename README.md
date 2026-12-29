# cpinfo-viewer

A browser-based viewer and library for Check Point **cpinfo** diagnostic files. It runs as a small server
on a lab machine or your own computer, so it works the same from Windows, macOS and Linux browsers.

> **LAN only.** There are no logins: everyone who can reach the port can read every cpinfo on it.
> cpinfo files contain customer data. Never expose this server to the internet.

## What it does

- **Library**: uploaded cpinfos are kept for 15 days (configurable; **Keep** pins one), with a nickname, case number and notes. Download the original
  file back, re-index or delete it. Files copied into the server's `inbox/` folder are imported automatically.
- **Viewer**: General Info at a glance, sections grouped into categories and topics, embedded files bundled by
  folder, fast full-text search (whole word or substring) across the whole cpinfo, find within a section,
  line highlighting, table views, and read-only browsing of embedded SQLite databases.
- **Share links** that reopen the exact view: tabs, ticked categories, search, scroll position and highlighted lines.
- **How to** page (after Categories, and [below](#how-to)): a short guide to every page and to giving the server DiagnosticsView's own rule
  XMLs in Docker, Podman, a native install or the Windows app.
- **CPView history**: charts from the CPView database that comes with a cpinfo, with presets. One time window
  (date and time picker, quick spans, a scrollbar, wheel zoom and pan) is shared by every chart, and any chart
  opens in a large close-up. Charts with many cores load quickly: they share a point budget and load as you scroll.
  Times are shown in the machine's time zone by default, or yours, or UTC.
- **Logs history**: time series and events read from the logs in an entry (sar, API calls, Java heap, process
  restarts, syslog, policy installs, failovers, postgres, CPU spikes, health check charts, and from a SmartEvent
  collection Solr, log queries, SmartView SQL, RFL errors, blocked handlers, indexer and Log Exporter rates),
  charted in the same CPView history page.
- **Console view** of CPView history: CPView's own screen as `cpview -t` shows it, with the machine's own menus
  (gateway, management, log server, MDS and so on), moved through with CPView's keys or the mouse and stepped
  through time a minute or an hour at a time. The default in the Console theme, one click away in the others.
- **Performance**: one page that sums up acceleration, CoreXL, connections, licenses, identity sources and (on a
  management) cpm_doctor and health check results, each line linked to the section it came from. Below them,
  snapshots: CPView's own screen (`cpview -p`), vmstat, top threads, the slowest cpm_doctor tests and the
  SmartEvent diagnostics.
- **CloudGuard**: the CloudGuard Controller (`cgcontroller_info`, or `cloud_proxy.elg` in a cpinfo) as one page per
  data center: its status, failures and since when, the reasons, the errors, and when it recovered. Every data center
  object with what identifies it, its errors by type and its own log report, plus identifiers only the log mentions
  (security groups, interfaces, VPCs, Azure and GCP resources). Every `cloud_proxy.elg.N.gz` rotation is read once
  while the upload is indexed (about 5 minutes for 10GB of log); an upload indexed by an older version does this the
  first time its CloudGuard tab opens, with a note saying how long it should take.
- **Several machines in one upload**: a zip (or a tar with folders) holding a cpinfo per machine becomes one
  entry per machine, each with the files from its own folder or of its own host.
- **Support Data Collector**: `cpdata_collector` archives (from any Check Point machine) upload like a cpinfo.
- **Objects and policy**: object tables from `objects_5_0.C` with references in both directions,
  legacy rulebases, and a duplicate IP address check.
- **Categories you edit in the browser**: whole-word and substring pickers, exclusions and sections added by
  hand, with a live preview. Profiles keep every saved version.
- **Seven themes and eight colour schemes**, each with day and night modes. Every theme has the same functions.
- Large files are handled gracefully: a cpinfo is browsable within seconds, and search turns on while the
  rest of the index is still being built. The progress bar says what it is doing (unpacking, adding logs, reading
  sections...). Text that every cpinfo carries (schema and default files, often the same across versions) is
  stored once on the server, however many entries hold it. Files that differ in a few lines (the same table
  after an IPS update, a log that grew) share everything but those lines. The other files of an upload are not kept a
  second time: their download links read them out of the upload. The first start after an upgrade brings existing
  entries to this layout in the background, without a new index.

## Run it

### Windows app

Download `cpinfo-viewer-setup-<version>.exe` from the [Releases](https://github.com/coconautilus17/cpinfo-viewer/releases)
page and run it (no admin rights needed). Start **cpinfo-viewer** from the Start menu: it runs on this computer
only and opens in your browser. Your library is kept in `%LOCALAPPDATA%\cpinfo-viewer`, also after uninstalling.

### Docker

```sh
git clone https://github.com/coconautilus17/cpinfo-viewer && cd cpinfo-viewer
docker compose up -d --build
```

Open `http://<server>:4434`. Data lives in `./data`. The app runs as the user who owns the checkout.

### Podman, on the machine's own network

Host networking (no bridge, NAT or port forwarding), rootless, optionally started by systemd:
see [`deploy/podman/`](deploy/podman/README.md).

### Check Point Gaia (Podman on the appliance)

Gaia R82 has Podman. Load the image, run it with `--network host`, and start it from
`/etc/rc.d/rc.local.user` after a reboot: see [`deploy/podman/`](deploy/podman/README.md#check-point-gaia-r82).

### Ubuntu or Debian as a service (no Docker)

```sh
git clone https://github.com/coconautilus17/cpinfo-viewer && cd cpinfo-viewer
sudo ./deploy/install.sh        # run it again after `git pull` to update
```

Installs to `/opt/cpinfo-viewer` and runs as the `cpinfo` user under systemd, with data in
`/srv/cpinfo-viewer`. Settings are in `/etc/cpinfo-viewer.env`.

### From a checkout (development)

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
CPV_HOST=0.0.0.0 .venv/bin/cpinfo-viewer serve
.venv/bin/python -m pytest
```

Requires Python 3.11 or newer. Tests that need real cpinfo samples run when `CPINFO_SAMPLES_DIR` is set.

## How to

The same guide is in the app, on the **How to** page after Categories.

### Getting started

1. Open **Library**, type a nickname and a case number if you want them, then drop one or more cpinfo files
   on the drop area (or press **Choose file**). Every file of one drop or one file choice gets the same
   nickname and case number.
2. Wait for the status to show ready (indexing runs in the background), then click the cpinfo to open it in
   the **Viewer**.
3. Pick sections in the navigator on the left, search with <kbd>/</kbd>, tick categories to narrow the list.
4. Press **Share view** for a link that reopens exactly what you see.

Accepted files: `.info`, `.cpinfo`, `.info.gz`, `.info.tar.gz`, and CPView history databases (`CPViewDB.dat`)
on their own.

### Library

- **Find**: the search box matches nickname, case number, host, version and notes.
- **Edit** changes the nickname, case number and note. **Keep** pins a cpinfo so the retention clean-up never
  deletes it.
- **Full index** makes Contains and Regex searches of that cpinfo much faster, closer to how DiagnosticsView
  searches, but takes much more disk (a sixth to a quarter of the uncompressed cpinfo). Build it only when you need it;
  **Remove full index** frees the disk and goes back to the normal index. Results are the same either way.
- **Retention**: cpinfos are deleted after a number of days (15 by default, `CPV_RETENTION_DAYS`, `0` keeps
  everything). The expiry is shown on each cpinfo.
- **Inbox**: files copied into the server's `inbox/` folder (inside the data folder) are imported without
  uploading. Handy for large files already on the server.
- **Watchdog**: if the server stops responding for 30 seconds (`CPV_WATCHDOG_SECONDS`, `0` turns it off), for
  example a regex stuck on a pathological line, it is restarted automatically. Each open browser then shows a
  one-time pop-up with the time and the request that was running, and `watchdog.log` in the data folder records
  where each thread was stuck.
- **Action log**: every upload, added log, index, re-index, delete and retention pass is one line in the server's
  console (`docker logs`) and in `actions.log` in the data folder, failures with the reason. **Action log** in the
  Library shows it. Lines carry entry ids, never file or host names; **Debug mode** there (or `CPV_DEBUG=1`) makes
  failures verbose: the file name, where the error was raised and the full traceback.
- **CloudGuard build log**: each time a CloudGuard log is read, `cloudguard_builds.jsonl` in the data folder gets one
  line: how many bytes, files, lines and objects, how long it took, the estimate it was given and the CPU count. No
  entry, host, object or file names, so it can be shared as it is; the estimates use the speed of its recent builds.
- The look (Theme, Colours, Day/Night) is per browser and changes only the layout, never the data.

### Viewer

- **Navigator**: every section of the cpinfo, embedded files by their full path. Tick categories to show only
  their sections.
- **Search**: **Word** finds whole words, **Contains** finds any text, **Regex** takes a regular expression
  (Python syntax, per line, case-sensitive unless it starts with `(?i)`; press <kbd>Enter</kbd> to run it). A
  regex search stops after 20 seconds: make the pattern more specific, tick fewer categories, or build the Full
  index. Tick the scope box to search only the ticked categories. Results list file names that match first,
  then files that contain the text. <kbd>Ctrl+F</kbd> inside a section uses the same mode. One search across
  every cpinfo is available through the [API](#api).
- **Tabs**: each section opens in a tab. <kbd>Alt+←</kbd> / <kbd>Alt+→</kbd> move between tabs, middle-click
  closes one.
- **In a section**: <kbd>Ctrl+F</kbd> finds, <kbd>Enter</kbd> / <kbd>Shift+Enter</kbd> jump to the next or
  previous hit, click a line number to highlight the line, <kbd>Esc</kbd> clears.
- **General info** sums up the machine (host, version, build, Jumbo take, type) from rules in the profile.
  **Lines** lists every line with a tick box: untick one to hide it, tick it to show it again (saved in the
  current profile). The shared profile hides Management Version, which repeats Version on a management.
- **Tables**: sections with a table rule (or a detectable layout) can be shown as a sortable, filterable
  table. Embedded SQLite databases open read-only.
- **Objects & policy**: object tables from `objects_5_0.C` with references both ways, legacy rulebases, and a
  duplicate IP address check.
- **Performance**: acceleration (SecureXL paths, F2F share, templates), CoreXL (instances, dispatcher, heavy
  connections), connections against their limit, licenses (trial, expired, expiring within 30 days), identity
  sources, and on a management the cpm_doctor and health check tests, failures first, with SK links. Each line
  opens the section it came from.
- **HTML reports** (cpm_doctor, health check) open **Rendered** by default, in a sandbox that cannot reach the
  network or the viewer; Text shows the source.

- **Topology**: a map of the Check Point machines this cpinfo knows, built from its own files. Management servers
  on top (the secondary next to the primary), log servers and SmartEvent below, gateways and clusters at the bottom
  (members inside the cluster box, with their cphaprob state on a gateway), other objects with SIC (OPSEC
  applications such as Tufin) on the right; plain hosts are left out. Lines: solid = gets policy from, dashed =
  sends logs to, dotted = sends alerts to, faint dashed = backup logs, thin = managed by; the legend hides a kind.
  A red or amber dot marks a SIC problem: a SIC failure in the policy install log, an error code or a state
  other than communicating that no later log line contradicts (both are written only at SIC setup, so they go
  stale), a SIC name from another CA, or the three SIC names (certificate as seen in SIC sessions, registry `MySICname`, the object) not matching. Click a machine for its
  SIC names side by side, each finding and the file it came from. Each cpinfo draws its own map: a management, a
  gateway, a dedicated log server (every gateway and cluster that sends it logs, marked main or
  backup log server, and the management that manages it, from its installed database), an MDS, secondary MDS or MLM (the domain servers or domain log servers it hosts, their domains, the primary MDS, global objects) or one domain. API:
  [topology](docs/api.md#workflow-topology).
  **Tiers** draws rows; **Orbit** puts the management (or MDS) in the centre, the secondary beside it, log servers
  and SmartEvent as moons, everything else on an outer ring (layered rings with lanes between them on big maps) and cluster members as satellites, with one labelled
  line per pair of machines; machines can be dragged (kept per browser), the map pans and zooms.
  On both: **Show** checkboxes hide single gateways, clusters, VSX, log servers or SmartEvent; a find field (name or
  IP) or a click on a machine fades everything but it and its connections (click again to unselect); the red or
  amber findings count is a button that fades everything but the machines with problems, which are outlined and
  listed in the side panel.
  A VSX cpinfo draws the inside of the box from its VS0 capture (`local.vsall` and `vsx stat`): the box, its virtual
  switches and routers, its virtual systems, and the WRP links between them; devices managed from another domain
  are see-through, and each device lists its interfaces, WRPs and routes. On management and domain maps, VSX boxes
  and their virtual devices are marked, each device with a line to its box.
- **A whole MDS or VSX in one upload**: `cpinfo_collect.sh` (download it from How to, run `./cpinfo_collect.sh` in
  expert mode) finds out what it runs on and says what it collects as it goes, so you can judge what you share.
  - On an MDS: an MDS-level cpinfo plus, from every domain, its objects, policy names, CA, `fw1/log`, `CPshrd` logs
    and registry, log indexer and SmartLog logs (about 1 MB a domain).
  - On a VSX gateway: a cpinfo of VS0 (the box and its wiring) plus, from every virtual device (or only the VSIDs
    given), a few commands in its own context (routes, addresses, ARP, sockets, policy, kernel, SecureXL, VPN and
    cluster state) and its own logs and registry (well under 1 MB a VS; the lab box took 3 minutes).
  - Anywhere else: a plain cpinfo.

  Uploaded, the tar is one entry; the Viewer's **Show** list switches between everything, the MDS level or the box
  (VS0), and each domain or VS (navigator, search and topology follow). A full VS cpinfo taken by hand
  (`vsenv <id>`, then `cpinfo`) and uploaded on its own joins its box's VS0 entry (same host, box and device list,
  within 7 days); **Detach** makes it its own entry again.
- **Cases**: cpinfos with the same case number can be switched from the viewer (the search and open files stay), or
  opened together: one search over every machine, with the hostname on each result and tab.
- **Split view**: two files side by side with one find box, scrolling together by time (any two log formats, with a
  clock difference if needed) or by line with the differences marked. Double-click marks a word everywhere.
- **Log collections**: **Add logs** to a cpinfo, or upload one on its own (a **Logs only** entry; with a case number
  that already has an entry, it is added to that entry instead): SmartEventCollectLogs
  (under `/SmartEventCollectLogs/`), `api status -s`, the CPUSE Deployment Agent logs, `cpm_doctor`, `sho_debug.sh`,
  the CloudGuard Controller logs, or any other log: a plain file of any name, or a tar, zip, gz, bz2 or xz archive. Files of the entry's own machine keep their real
  paths, another machine's go under `/hosts/<host>/`. A file the entry already has (the same bytes, or a log that is
  a run of lines of a longer copy) is not added twice; a `Source <n>` section lists what each collection added and
  left out.

### CPView history

Opens from the **CPView history** button in the viewer (or directly for an uploaded CPView database).

- **Charts**: tick a preset on the left, or open a table in the Explorer, choose what to split by (per core,
  per interface...) and click a column.
- **Readable names**: the Explorer shows readable table and column names ("System: CPU, per core") by
  default; **Original names** switches to the database's own names and back, per browser. Hovering shows
  the other name, and the filter finds either.
- **Dictionary**: the button next to it opens How to > CPView history dictionary, a filterable list of what
  each table records, grouped by feature area. Its explanations are Claude's (an AI's) interpretation of the
  names, not Check Point documentation, and some may be wrong.
- **Sections**: Predefined (the built-in rules) come first, then User defined: your own sets of charts.
- **Make your own section**: in a profile you can edit (global or your own), get the charts you want on the
  right, press **Save charts as section**, then choose **New section** and a name, or **Add to** one of yours.
  It is saved in the profile, so everyone using that profile has it, for every cpinfo; a chart whose table a
  cpinfo lacks is left out for that cpinfo.
- **Order**: drag a user-defined section by its name (⋮⋮). The order is kept by your browser only, so nobody
  else's list changes.
- **Remove and undo**: × removes one chart, Delete a whole section; **Undo** in the message that follows (10
  seconds) puts it back as it was. Categories > History keeps every version too.
- **Starter sections**: the shared profile ships sections for drops, acceleration paths, kernel memory, CPU
  interrupts and spikes, disk I/O, process leaks, VPN health and the management server. When some are
  missing, **Restore starter sections** adds them back in one click (sections you still have stay as they
  are).
- **Time zone**: the picker on the bar shows times in the machine's zone (and where that was read: Show
  Configuration, the clock settings...), your browser's, UTC or any other zone; the axes, the window, the From / to
  picker and tooltips follow it. Kept per browser.
- **Logs history**: a second source next to the CPView database, built at index time from the entry's logs: sar
  (CPU, memory, network, disk), `api.csv` calls, Java heap from `cpm.elg` and friends, cpwd and fwd events, core
  files, failed tasks, `/var/log/messages` (cluster state changes, cluster policy installs, link up and down, hung
  tasks, segfaults, out of memory, file system errors, NTP, failed logins, CPU spikes), policy installs on the
  management (duration, targets, failure reason, phase timings) and fetches on the gateway, failovers
  (`cphaprob -h show_failover`, Maestro `sp_failover_data`), postgres (slow statements, checkpoints, restarts,
  errors per message per hour, in postgres' own zone), Spark's `dmesg`, `fwm.elg` blocked handlers, and from a
  Support Data Collector its spike detective CSV and health check charts. Its sections are under Predefined. A
  log that came twice (in the cpinfo and again in added logs) is counted once.
- **Time window**: one window for every chart. Set it with the From / to picker, a quick **Span** (15 min to
  7 days, centred on the current window), the arrows, **−** / **+**, or **Whole range**. The bar under the
  picker shows where the window sits in the whole history: drag it to move in time, click beside it to jump.
- **On a chart**: drag across it to zoom to that range, double-click for the whole range, <kbd>Ctrl</kbd>
  (<kbd>⌘</kbd> on a Mac) + wheel zooms at the pointer, <kbd>Shift</kbd> + wheel or a sideways swipe moves in
  time. A plain wheel scrolls the page.
- **Close-up**: ⤢ on a chart opens it large, with the same window and filters. There the plain wheel zooms,
  <kbd>←</kbd> <kbd>→</kbd> move, <kbd>+</kbd> <kbd>−</kbd> zoom, <kbd>Esc</kbd> closes.
- **Many cores or interfaces**: filter which ones are drawn, for example `0-3, 7`, `!0` or `eth*, !lo`; click
  a legend entry to hide or show one. With many series each line is drawn from fewer points; zoom in for
  every sample.

### Categories and profiles

Categories group sections (Performance, VPN, Licensing...). Profiles hold your changes to categories, general
info, table views and section defaults (see [Profiles](#profiles) below for the layers).

- **Make a category**: **+ New category**, then let it pick up sections automatically (whole words or any
  text in the section name, optionally content hits) or add sections by hand from the search. Tick **Regex**
  next to the search to type a regular expression on section names and add it as one rule (as typed, not
  escaped; DiagnosticsView `(?<name>...)` groups work). The preview shows what it catches in a real cpinfo; **Exclude** drops an automatic pick. Built-in categories are copied
  to My categories before you change them.
- **New profile** makes a personal profile. **Start from** picks empty (built-in rules only) or a copy of any
  profile, global or a personal one. A copy takes everything (categories, general info lines, tables, viewers,
  CPView sections) and is independent afterwards. The profile you pick is remembered by your browser only.
- **History** keeps every saved version and restores any of them. **Import .user.xml** and **Export**
  exchange profiles with DiagnosticsView.
- Never put customer names, addresses or case details in the shared **global** profile.

### Use DiagnosticsView's own rules

cpinfo-viewer does not ship Check Point's DiagnosticsView rule files. If you have DiagnosticsView, give the
server a copy of its XMLs and the **default** profile uses them instead of the starter rules.

1. **Copy the XMLs.** From the folder of an installed DiagnosticsView that holds `Categories.xml`, copy
   `Categories.xml`, `GeneralInfo.xml`, `SectionDefaults.xml`, `TableViewPrefs.xml` and
   `CPViewDbPredefined.xml` into one folder (for example `dv-config`). To find that folder on Windows
   (PowerShell):

   ```powershell
   Get-ChildItem 'C:\Program Files*' -Recurse -Filter Categories.xml -ErrorAction SilentlyContinue |
     Select-Object FullName
   ```

   Only the base files are needed; `*.user.xml` files are your own changes and belong in a profile
   (Import .user.xml).
2. **Point the server at the folder** with `CPV_DEFAULTS_DIR`, then restart it:

   - **Docker Compose**: in `compose.yaml`

     ```yaml
     services:
       cpinfo-viewer:
         volumes:
           - ./data:/data
           - /path/to/dv-config:/defaults:ro
         environment:
           CPV_DEFAULTS_DIR: /defaults
     ```

   - **docker run**: add `-v /path/to/dv-config:/defaults:ro -e CPV_DEFAULTS_DIR=/defaults`.
   - **Podman (Quadlet unit)**: uncomment the `Volume=...:/defaults:ro,Z` and
     `Environment=CPV_DEFAULTS_DIR=/defaults` lines in `deploy/podman/cpinfo-viewer.container`, then
     `systemctl --user daemon-reload && systemctl --user restart cpinfo-viewer`.
   - **Check Point Gaia (Podman)**: copy the folder to `/var/log/cpinfo-viewer/dv-config`, then re-create the
     container with `-v /var/log/cpinfo-viewer/dv-config:/defaults:ro -e CPV_DEFAULTS_DIR=/defaults` added
     (`podman rm -f cpinfo-viewer`, then the `podman run` line from
     [the Gaia steps](deploy/podman/README.md#check-point-gaia-r82); the data folder is kept).
   - **Native install (Linux or Mac)**: `CPV_DEFAULTS_DIR=/path/to/dv-config cpinfo-viewer serve`. For the
     systemd service, add `CPV_DEFAULTS_DIR=/path/to/dv-config` to `/etc/cpinfo-viewer.env`.
   - **Windows app**: `setx CPV_DEFAULTS_DIR "C:\Users\you\dv-config"`, then close cpinfo-viewer's window and
     start it again.
   Containers (Docker, Podman, Gaia) read the folder whatever its owner and permissions. A native install or
   service reads it as the account it runs as, so make it readable first: `chmod -R a+rX /path/to/dv-config`.
3. **Check**: the How to page says which built-in rules the server loaded, or that it cannot read them.

## API

Everything the page does goes through a JSON API, so scripts and AI agents can use the tool fully: upload,
browse, search (one cpinfo or all of them, including regular expressions), general info, tables, CPView,
policy, categories and profiles. The guide with examples is [docs/api.md](docs/api.md); the **API** tab in the
app lists every endpoint of the running server, `/api/docs` lets you try calls, and `/api/openapi.json` is the
machine-readable description.

What the viewer reads from each Check Point collection script (cpinfo, cpdata_collector, HCP, SmartEventCollectLogs,
cpm_doctor, mgmt_debug, cgcontroller_info and others), and what is not covered yet:
[docs/developer/collection-scripts.md](docs/developer/collection-scripts.md).

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `CPV_DATA_DIR` | `./data` | Library, indexes and the `inbox/` folder |
| `CPV_HOST` / `CPV_PORT` | `127.0.0.1` / `4434` | Where the server listens |
| `CPV_MAX_UPLOAD_BYTES` | 4 GB | Largest upload accepted |
| `CPV_DEFAULTS_DIR` | not set | Folder of DiagnosticsView rule XMLs to use as the built-in profile |
| `CPV_GLOBAL_DIR` | `cpinfo_viewer/global_profile` (container image: `/data/global_profile`) | Where the shared global profile is kept. A missing or empty folder is filled with the shipped profile on start |
| `CPV_RETENTION_DAYS` | `15` | Delete cpinfos this many days after they were added (`0` keeps them forever). **Keep** in the Library pins one |
| `CPV_DEBUG` | off | `1` starts in debug mode: failures in the action log and in error answers are verbose (also switchable in the Library's Action log) |
| `CPV_WATCHDOG_SECONDS` | `30` | Restart the server when it stops responding this long, and report it (`0` turns the watchdog off) |
| `CPV_DEV_PAGE` | off | `1` adds a **Dev** page for whoever runs the server: open browsers (a count, no addresses), the index queue, CPU and memory with the index workers, free disk, search times, the last failures, the data folder by part, 30 days of size and uploads, and a capacity calculator (what an upload of a given size and kind takes, and the partition a team needs) |

## Profiles

Rules (categories, general info, table views) come in layers:

- **default**: the built-in rules, read-only. This repository ships its own starter rules. If you have
  DiagnosticsView, point `CPV_DEFAULTS_DIR` at its rule XMLs to use those instead; they are not included here.
- **global**: the shared profile, used by default. It ships with cpinfo-viewer in
  [`cpinfo_viewer/global_profile/`](cpinfo_viewer/global_profile/README.md) and anyone can edit it in the
  browser. Saving writes those files, so improvements can be committed back to this repository. In Docker the
  container gives the mounted folder to the account it runs as (the owner of the checkout, else of the data
  folder), so a folder created by root no longer leaves the profile read-only.
- **personal profiles**: anyone can create one, empty or as a copy of any other profile; which profile you
  use is remembered by your browser.

Profiles import and export DiagnosticsView `.user.xml` files.

## License

MIT. cpinfo-viewer is not affiliated with or endorsed by Check Point Software Technologies.
