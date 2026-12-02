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
- **Objects and policy**: object tables from `objects_5_0.C` with references in both directions,
  legacy rulebases, and a duplicate IP address check.
- **Categories you edit in the browser**: whole-word and substring pickers, exclusions and sections added by
  hand, with a live preview. Profiles keep every saved version.
- **Seven themes and eight colour schemes**, each with day and night modes. Every theme has the same functions.
- Large files are handled gracefully: a cpinfo is browsable within seconds, and search turns on while the
  rest of the index is still being built.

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
- **Retention**: cpinfos are deleted after a number of days (15 by default, `CPV_RETENTION_DAYS`, `0` keeps
  everything). The expiry is shown on each cpinfo.
- **Inbox**: files copied into the server's `inbox/` folder (inside the data folder) are imported without
  uploading. Handy for large files already on the server.
- The look (Theme, Colours, Day/Night) is per browser and changes only the layout, never the data.

### Viewer

- **Navigator**: every section of the cpinfo, embedded files by their full path. Tick categories to show only
  their sections.
- **Search**: **Word** finds whole words, **Contains** finds any text. Tick the scope box to search only the
  ticked categories. Results list file names that match first, then files that contain the text.
- **Tabs**: each section opens in a tab. <kbd>Alt+←</kbd> / <kbd>Alt+→</kbd> move between tabs, middle-click
  closes one.
- **In a section**: <kbd>Ctrl+F</kbd> finds, <kbd>Enter</kbd> / <kbd>Shift+Enter</kbd> jump to the next or
  previous hit, click a line number to highlight the line, <kbd>Esc</kbd> clears.
- **General info** sums up the machine (host, version, type) from rules in the profile.
- **Tables**: sections with a table rule (or a detectable layout) can be shown as a sortable, filterable
  table. Embedded SQLite databases open read-only.
- **Objects & policy**: object tables from `objects_5_0.C` with references both ways, legacy rulebases, and a
  duplicate IP address check.

### CPView history

Opens from the **CPView history** button in the viewer (or directly for an uploaded CPView database).

- **Charts**: tick a preset on the left, or open a table in the Explorer, choose what to split by (per core,
  per interface...) and click a column.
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
  text in the section name, optionally content hits) or add sections by hand from the search. The preview
  shows what it catches in a real cpinfo; **Exclude** drops an automatic pick. Built-in categories are copied
  to My categories before you change them.
- **New profile** makes a personal profile (optionally a copy of the current one). The profile you pick is
  remembered by your browser only.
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

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `CPV_DATA_DIR` | `./data` | Library, indexes and the `inbox/` folder |
| `CPV_HOST` / `CPV_PORT` | `127.0.0.1` / `4434` | Where the server listens |
| `CPV_MAX_UPLOAD_BYTES` | 4 GB | Largest upload accepted |
| `CPV_DEFAULTS_DIR` | not set | Folder of DiagnosticsView rule XMLs to use as the built-in profile |
| `CPV_GLOBAL_DIR` | `cpinfo_viewer/global_profile` (container image: `/data/global_profile`) | Where the shared global profile is kept. A missing or empty folder is filled with the shipped profile on start |
| `CPV_RETENTION_DAYS` | `15` | Delete cpinfos this many days after they were added (`0` keeps them forever). **Keep** in the Library pins one |

## Profiles

Rules (categories, general info, table views) come in layers:

- **default**: the built-in rules, read-only. This repository ships its own starter rules. If you have
  DiagnosticsView, point `CPV_DEFAULTS_DIR` at its rule XMLs to use those instead; they are not included here.
- **global**: the shared profile, used by default. It ships with cpinfo-viewer in
  [`cpinfo_viewer/global_profile/`](cpinfo_viewer/global_profile/README.md) and anyone can edit it in the
  browser. Saving writes those files, so improvements can be committed back to this repository. In Docker the
  container gives the mounted folder to the account it runs as (the owner of the checkout, else of the data
  folder), so a folder created by root no longer leaves the profile read-only.
- **personal profiles**: anyone can create one; which profile you use is remembered by your browser.

Profiles import and export DiagnosticsView `.user.xml` files.

## License

MIT. cpinfo-viewer is not affiliated with or endorsed by Check Point Software Technologies.
