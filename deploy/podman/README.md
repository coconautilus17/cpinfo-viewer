# Podman on the machine's own network

Runs cpinfo-viewer with Podman using **host networking**: no bridge, no NAT, no port forwarding and no
tunnel. The app listens directly on the machine's network interfaces, exactly like a native install, while
still running from a container image. Rootless works (port 8460 needs no privileges).

## Quick run

```sh
podman build -t localhost/cpinfo-viewer:latest .        # from the repo checkout
mkdir -p ~/cpinfo-viewer-data
podman run -d --name cpinfo-viewer --network host --userns keep-id \
  -e CPV_HOST=0.0.0.0 -e CPV_PORT=8460 -e CPV_DATA_DIR=/data \
  -v ~/cpinfo-viewer-data:/data:Z \
  localhost/cpinfo-viewer:latest
```

Open `http://<machine>:8460`.

## As a service that starts on boot (Quadlet, Podman 4.4+)

```sh
mkdir -p ~/.config/containers/systemd
cp deploy/podman/cpinfo-viewer.container ~/.config/containers/systemd/
systemctl --user daemon-reload
systemctl --user start cpinfo-viewer
loginctl enable-linger "$USER"      # keep it running when you are logged out
```

Logs: `journalctl --user -u cpinfo-viewer`. Update: `git pull`, rebuild the image, `systemctl --user restart cpinfo-viewer`.

## Notes

- **Which network it listens on.** `CPV_HOST=0.0.0.0` means every interface of the machine. To limit it to one
  network, set `CPV_HOST` to that interface's address (and use the same address in `HealthCmd`).
- **Firewall.** With host networking Podman adds no firewall rules, so open the port yourself if the machine
  filters inbound traffic, for example `sudo firewall-cmd --add-port=8460/tcp --permanent && sudo firewall-cmd --reload`,
  or `sudo ufw allow 8460/tcp`. Allow only your lab network if you can.
- **Files.** `--userns keep-id` makes everything in the data folder belong to you. `:Z` relabels it for SELinux.
- **DiagnosticsView rules.** Put Check Point's XMLs in a folder, mount it at `/defaults` and set `CPV_DEFAULTS_DIR=/defaults`
  (see the commented lines in the unit file).
- LAN only: anyone who can reach the port can read every cpinfo on it.
