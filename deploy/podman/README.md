# Podman on the machine's own network

Runs cpinfo-viewer with Podman using **host networking**: no bridge, no NAT, no port forwarding and no
tunnel. The app listens directly on the machine's network interfaces, exactly like a native install, while
still running from a container image. Rootless works (port 4434 needs no privileges). On Check Point Gaia,
see [Check Point Gaia](#check-point-gaia-r82) below.

## Quick run

```sh
podman build -t localhost/cpinfo-viewer:latest .        # from the repo checkout
mkdir -p ~/cpinfo-viewer-data
podman run -d --name cpinfo-viewer --network host --userns keep-id \
  -e CPV_HOST=0.0.0.0 -e CPV_PORT=4434 -e CPV_DATA_DIR=/data \
  -v ~/cpinfo-viewer-data:/data:Z \
  localhost/cpinfo-viewer:latest
```

Open `http://<machine>:4434`.

## As a service that starts on boot (Quadlet, Podman 4.4+)

```sh
mkdir -p ~/.config/containers/systemd
cp deploy/podman/cpinfo-viewer.container ~/.config/containers/systemd/
systemctl --user daemon-reload
systemctl --user start cpinfo-viewer
loginctl enable-linger "$USER"      # keep it running when you are logged out
```

Logs: `journalctl --user -u cpinfo-viewer`. Update: `git pull`, rebuild the image, `systemctl --user restart cpinfo-viewer`.

## Check Point Gaia (R82)

Gaia R82 ships Podman 4.0.2 (Check Point's build) and runs it as root, with runc, cgroupfs and CNI. Gaia has no
systemd, so Quadlet and `systemctl` do not apply; the steps below were tested on an R82 JHF 132 management lab,
including a reboot. `admin` is root on Gaia, and Gaia's `podman-docker` package also answers to `docker`.

1. **Get the image onto Gaia.** Gaia usually has no internet access, so build on another machine and copy it:

   ```sh
   # on a machine with Docker or Podman, in the repo checkout
   docker build -t localhost/cpinfo-viewer:latest .
   docker save localhost/cpinfo-viewer:latest | gzip > cpinfo-viewer-image.tar.gz
   scp cpinfo-viewer-image.tar.gz admin@<gaia>:/var/log/
   # on Gaia (expert mode)
   podman load -i /var/log/cpinfo-viewer-image.tar.gz
   ```

   If Gaia can reach docker.io and PyPI, `podman build -t localhost/cpinfo-viewer:latest .` in a checkout on
   Gaia works too.

2. **Run it on the host network** (no bridge, no NAT, no tunnel). Keep the data under `/var/log`, the large
   partition on Gaia:

   ```sh
   mkdir -p /var/log/cpinfo-viewer/data
   podman run -d --name cpinfo-viewer --network host --restart=always \
     -v /var/log/cpinfo-viewer/data:/data localhost/cpinfo-viewer:latest
   curl_cli -s http://127.0.0.1:4434/api/health
   ```

   The container drops to its own account (uid 8460) and keeps the shared global profile in
   `data/global_profile`, so it is editable in the browser. Gaia's own containers use the CNI `podman` bridge;
   this one does not touch it.

3. **Start it after a reboot.** Podman has no daemon to restart containers, and Gaia mounts the cgroups after
   `rc.local` runs, so the start waits for them. Gaia's `rc.local` runs `/etc/rc.d/rc.local.user` if it exists:

   ```sh
   cat > /etc/rc.d/rc.local.user <<'EOT'
   ( for i in $(seq 120); do [ -d /sys/fs/cgroup/cpu ] && break; sleep 5; done
     podman start cpinfo-viewer ) >/var/log/cpinfo-viewer/boot.log 2>&1 &
   EOT
   chmod +x /etc/rc.d/rc.local.user
   ```

   (If the file already exists, add the two lines to it instead of replacing it.)

4. **DiagnosticsView rules (optional).** Copy the XMLs to `/var/log/cpinfo-viewer/dv-config` and add
   `-v /var/log/cpinfo-viewer/dv-config:/defaults:ro -e CPV_DEFAULTS_DIR=/defaults` to the `podman run` line
   (remove and re-create the container: `podman rm -f cpinfo-viewer`, then run it again; the data stays).
   The files may belong to root with any permissions: the container reads a private copy when it cannot
   read them directly.

**Update:** load the new image, then `podman rm -f cpinfo-viewer` and the same `podman run` line.
**Reach it:** `http://<gaia address>:4434`. On a management server nothing filters the port; if the machine
is also a gateway (standalone), the security policy must allow 4434 to it from your network.

## Notes

- **Which network it listens on.** `CPV_HOST=0.0.0.0` means every interface of the machine. To limit it to one
  network, set `CPV_HOST` to that interface's address (and use the same address in `HealthCmd`).
- **Firewall.** With host networking Podman adds no firewall rules, so open the port yourself if the machine
  filters inbound traffic, for example `sudo firewall-cmd --add-port=4434/tcp --permanent && sudo firewall-cmd --reload`,
  or `sudo ufw allow 4434/tcp`. Allow only your lab network if you can.
- **Files.** `--userns keep-id` makes everything in the data folder belong to you. `:Z` relabels it for SELinux.
- **DiagnosticsView rules.** Put Check Point's XMLs in a folder, mount it at `/defaults` and set `CPV_DEFAULTS_DIR=/defaults`
  (see the commented lines in the unit file).
- LAN only: anyone who can reach the port can read every cpinfo on it.
