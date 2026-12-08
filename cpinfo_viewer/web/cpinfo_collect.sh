#!/bin/bash
# cpinfo_collect.sh - one upload for cpinfo-viewer, from a Multi-Domain Server or a VSX gateway.
#
# Run in expert mode:   chmod +x cpinfo_collect.sh; ./cpinfo_collect.sh [VSID ...]
#
# It finds out what it runs on and says what it collects as it goes:
#   MDS (or MLM): an MDS-level cpinfo, plus from every domain server only the files worth reading (about 1 MB a domain).
#   VSX gateway:  a cpinfo of VS0 (the box: its wiring, every VS's interfaces, WRPs and routes), plus from every
#                 virtual device a few commands in its context and its own logs (well under 1 MB a VS).
#                 With VSIDs as arguments, only those virtual devices (VS0 is always taken).
#   Anything else: a plain cpinfo.
# Output: /var/log/<host>_<mds|vsx|cpinfo>_<date>.tar, the only file it leaves. Look inside it (tar -tvf) before you
# send it if in doubt, then upload that one file to cpinfo-viewer.
set -u -o pipefail
shopt -s nullglob

die() { echo "cpinfo_collect: $*" >&2; exit 1; }
warn() { echo "cpinfo_collect: warning: $*" >&2; }
say() { echo "   $*"; }

command -v cpinfo >/dev/null || die "cpinfo not found (run it in expert mode on a Check Point machine)"
free_kb=$(df -Pk /var/log | awk 'NR==2 {print $4}')
[ "${free_kb:-0}" -ge 2097152 ] || die "less than 2 GB free in /var/log"

mode=cpinfo
if [ -n "${MDSDIR:-}" ] && [ -d "$MDSDIR/customers" ]; then
  mode=mds
elif [ -f /etc/profile.d/vsenv.sh ] && [ "$(cpprod_util FwIsVSX 2>/dev/null | tr -d ' ')" = "1" ]; then
  mode=vsx
  set +u                    # Check Point's vsenv reads variables it never sets
  # shellcheck source=/dev/null
  . /etc/profile.d/vsenv.sh
  set -u
fi
[ "$mode" != vsx ] && [ $# -gt 0 ] && die "VSIDs are only for a VSX gateway"

host=$(hostname)
name="${host}_${mode}_$(date +%Y%m%d_%H%M)"
dir="/var/log/$name"
[ -e "$dir" ] && die "$dir already exists"
mkdir -p "$dir" || die "cannot create $dir"
trap 'echo "cpinfo_collect: interrupted, removing $dir" >&2; rm -rf "$dir"; exit 130' INT TERM

case $mode in
  mds) echo "This is a Multi-Domain Server ($host)." ;;
  vsx) echo "This is a VSX gateway ($host)." ;;
  *)   echo "This is neither an MDS nor a VSX gateway ($host): taking a plain cpinfo." ;;
esac
echo "Everything below goes into $dir.tar. It holds IP addresses, host and object names, and administrator"
echo "names from the logs; it does not take the binary traffic or audit logs."
echo

# ---------- the cpinfo ----------
echo "1. cpinfo of $([ "$mode" = vsx ] && echo "VS0, the box itself" || echo "this machine") (a few minutes)"
say "Configuration, interfaces and routes, processes, Check Point status and logs, the registry, the objects"
say "database and CPView history: what a cpinfo always takes."
if [ "$mode" = vsx ]; then
  set +u; vsenv 0 >/dev/null; set -u
  cpinfo -i -d -D -z -o "$dir/${host}_vs0" </dev/null
else
  cpinfo -dDzx -o "$dir/$host" </dev/null
fi
ls "$dir"/*.info* >/dev/null 2>&1 || warn "cpinfo wrote no file, going on"

# ---------- MDS: domain files ----------
if [ "$mode" = mds ]; then
  echo
  echo "2. from every domain server under $MDSDIR/customers:"
  say "objects_5_0.C        the domain's objects: gateways, networks, hosts, their IPs and SIC names"
  say "rulebases_5_0.fws    policy package and layer names (not the rules' contents on R8x)"
  say "InternalCA.C         the domain CA's certificate list (public data, no private key)"
  say "fw1/log/*.elg        fwm, cpca, fwd, fwmha, cpdiag logs: object and administrator names, IPs"
  say "HKLM_registry.data   the domain server's registry: its SIC name"
  say "CPshrd/log, log_indexer, SmartLog *.elg   cpd, sic_info, quidapi, msgd, log indexing, SmartLog logs"
  cd / || die "cannot cd /"
  c="${MDSDIR#/}/customers"
  files=("$c"/*/CPsuite-R*/fw1/conf/objects_5_0.C "$c"/*/CPsuite-R*/fw1/conf/rulebases_5_0.fws "$c"/*/CPsuite-R*/fw1/conf/InternalCA.C
    "$c"/*/CPsuite-R*/fw1/log/*.elg* "$c"/*/CPshrd-R*/registry/HKLM_registry.data "$c"/*/CPshrd-R*/log/*.elg
    "$c"/*/CPrt-R*/log_indexer/log/*.elg "$c"/*/CPSmartLog-R*/log/*.elg)
  if [ "${#files[@]}" -gt 0 ]; then
    tar -czf "$dir/domains.tgz" "${files[@]}" || warn "some domain files could not be read"
    say "-> ${#files[@]} files from $(printf '%s\n' "${files[@]}" | cut -d/ -f4 | sort -u | wc -l) domains"
  else
    say "-> no domain servers found"
  fi
fi

# ---------- VSX: each virtual device ----------
if [ "$mode" = vsx ]; then
  if [ $# -gt 0 ]; then
    ids=()
    for v in "$@"; do
      [[ "$v" =~ ^[0-9]+$ ]] || die "not a VSID: $v"
      [ "$v" = 0 ] || ids+=("$v")
    done
  else
    mapfile -t ids < <(vsx stat -l 2>/dev/null | awk '/^VSID:/ && $2 != 0 {print $2}')
  fi
  cmds=("ip route" "ip addr" "arp -an" "netstat -nap" "fw stat" "fw ctl pstat" "fw ctl multik stat"
    "fwaccel stats -s" "fw tab -t connections -s" "cpstat fw" "cpstat vpn" "cphaprob state" "enabled_blades")
  shrd=${CPDIR%/CTX/*}; fw=${FWDIR%/CTX/*}
  echo
  echo "2. from each virtual device (${#ids[@]}: ${ids[*]:-none}), in its own context:"
  say "commands: ${cmds[*]}"
  say "          its routes, addresses, ARP and open sockets, policy name, kernel and SecureXL counters,"
  say "          connections table size, VPN and cluster state"
  say "files:    its own logs (CTX0000<id>/log/*.elg in CPshrd, fw1 and CPcvpn: cpd, sic_info, fwd, fwk, vpnd ...)"
  say "          and its registry (its SIC name)"
  for v in ${ids[@]+"${ids[@]}"}; do
    out="$dir/vs/$v"
    mkdir -p "$out/cmd" "$out/files"
    # vsenv switches the context of this shell ($$), so it runs here, never in a ( ) subshell
    set +u
    if ! vsenv "$v" >/dev/null; then set -u; warn "vsenv $v failed, skipping VS $v"; continue; fi
    set -u
    n=0
    for c in "${cmds[@]}"; do
      n=$((n + 1))
      { echo "$c"; timeout 60 bash -c "$c" 2>&1; } > "$out/cmd/$(printf %02d $n).txt" </dev/null
    done
    ctx=$(printf CTX%05d "$v")
    for f in "$shrd/CTX/$ctx"/log/*.elg* "$fw/CTX/$ctx"/log/*.elg* /opt/CPcvpn-R*/CTX/"$ctx"/log/*.elg* \
             "$shrd/CTX/$ctx/registry/HKLM_registry.data"; do
      cp --parents "$f" "$out/files/" 2>/dev/null || warn "could not copy $f"
    done
    say "-> VS $v: $(find "$out/files" -type f | wc -l) files"
  done
  set +u; vsenv 0 >/dev/null; set -u
  if [ -d "$dir/vs" ]; then
    if tar -C "$dir" -czf "$dir/vs.tgz" vs; then rm -rf "$dir/vs"; else warn "could not pack the virtual devices' files"; fi
  fi
fi

echo
echo "3. packing"
tar -C /var/log -cf "$dir.tar" "$name" || die "could not write $dir.tar (the files are still in $dir)"
rm -rf "$dir"
trap - INT TERM
ls -la "$dir.tar"
echo "Look inside with: tar -tvf $dir.tar"
echo "Send $dir.tar"
