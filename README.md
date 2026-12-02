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
- **How to** page (after Categories): a short guide to every page and to giving the server DiagnosticsView's own rule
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

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `CPV_DATA_DIR` | `./data` | Library, indexes and the `inbox/` folder |
| `CPV_HOST` / `CPV_PORT` | `127.0.0.1` / `4434` | Where the server listens |
| `CPV_MAX_UPLOAD_BYTES` | 4 GB | Largest upload accepted |
| `CPV_DEFAULTS_DIR` | not set | Folder of DiagnosticsView rule XMLs to use as the built-in profile |
| `CPV_GLOBAL_DIR` | `cpinfo_viewer/global_profile` | Where the shared global profile is kept |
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
