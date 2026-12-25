"""Log-collection archives as sources of an entry, next to (or instead of) a cpinfo: Management API data, CPUSE
Deployment Agent logs, cpm_doctor reports, Shared Objects debug, CloudGuard Controller logs, SmartEventCollectLogs,
or any tar / zip / gz / text file. Each source lives under <entry>/attached/src-<n>/ (original.<ext>, files/,
meta.json) and its text files are appended to cpinfo.info as file sections at every index, deduplicated:
byte-identical files of the same host are written once, and a log whose lines are a contiguous run of another copy
of the same log (same host, directory and base name) is dropped. Everything here is deterministic from the stored
originals."""
from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import lzma
import re
import shutil
import stat
import tarfile
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import hcp, mgmtdebug, nulruns as nul
from .nulruns import is_binary
from .formats import CHUNK, RATIO_FLOOR, FormatError

FILE_MARK = b"-" * 66
SECTION_MARK = b"=" * 46
SRC_DIR = re.compile(r"^(?:src|smecollect)-(\d+)$")   # smecollect-<n>: SmartEvent attachments before sources
SME_ROOT = "/SmartEventCollectLogs"
NESTED_MAX = 300 * 1024 * 1024
MAX_MEMBERS = 50_000
MAX_DEPTH = 3
ARCHIVE = re.compile(r"\.(tar|tgz|tbz2?|txz|tar\.(gz|bz2|xz)|zip|gz|bz2|xz)$", re.I)
STREAMS = {"gzip": gzip.open, "bzip2": bz2.open, "xz": lzma.open}      # one compressed file, or a compressed tar
STREAM_ERRORS = (OSError, EOFError, zlib.error, lzma.LZMAError)
COMPRESSED_TAR = re.compile(r"\.(tgz|tbz2?|txz|tar\.(gz|bz2|xz))$", re.I)
UNSUPPORTED = {"7z": "7-Zip", "rar": "RAR"}
NESTED_SKIP = re.compile(r"(^|/)(upgrade-export[^/]*|migrate-export[^/]*|[^/]*_backup[^/]*\.tgz|my_trans\.tgz)$", re.I)
PEEK_MEMBERS = 500


@dataclass(frozen=True)
class Kind:
    id: str
    title: str
    name: str = ""       # regex on the archive's file name
    member: str = ""     # regex that some member name matches (names without a leading / or ./)
    root: str = ""       # flat archives: the virtual folder their files go under
    fixed: str = ""      # a fixed section prefix instead of host paths (SmartEvent, as before sources)


KINDS = [
    # Support Data Collector (cpdata_collector -r): any machine type. Trial CKs put colons in the name, which a browser
    # may rename, so the metadata member decides; first, as its opt/CPrt-R*/ logs would look like SmartEvent's
    Kind("cpsdc", "Support Data Collector (cpdata_collector)", name=r"^CK_.+_[A-Z][a-z]{2}_\d\d_\d{4}_\d\d_\d\d_\d\d_[0-9a-f]+\.tgz$",
         member=r"^cpsdc_metadata\.json$"),
    Kind("cpsdc_sp", "Support Data Collector, Maestro (cpdata_collector)", name=r"^cpdata_collector_sp_[\d_]+\.tar\.gz$",
         member=r"^cpdata_collector_sp/SGM_\d+_\d+/cpsdc_metadata\.json$"),
    Kind("api_data", "Management API data", name=r"^\d{4}\.\d\d\.\d\d_\d\d-\d\d-\d\d_api_data(_[^/]*)?\.tgz$",
         member=r"^tmp/api_status\.elg$"),
    Kind("da_logs", "CPUSE Deployment Agent logs", name=r"(^|_)DA_logs_collection_[^/]*\.tgz$",
         member=r"^opt/CPInstLog/DeploymentAgent\.log$|^opt/CPda/conf/"),
    Kind("cpm_doctor", "cpm_doctor report", name=r"^cpm_doctor_report[^/]*\.(tar\.gz|tgz)$",
         member=r"^opt/CPrt-R[^/]*/bin/cpm_doctor_report[^/]*\.html$"),
    Kind("sho_debug", "Shared Objects debug", name=r"^sho_debug\.[^/]*\.tgz$", member=r"^opt/CPSharedObjects/log/"),
    Kind("vsec_controller", "CloudGuard Controller logs",
         member=r"^(cloud_proxy\.elg|cpstat_vsec\.txt|vsec_controller_start\.txt)$", root="/CloudGuardController"),
    Kind("smecollect", "SmartEventCollectLogs", member=r"^opt/CPrt-R[^/]*/|^tmp/sme-diag/", fixed=SME_ROOT),
    # Health Check Point report: the web app layout (results/sample.js) or `hcp -r all`'s (<host>.js, <host>_hardening.json)
    Kind("hcp_report", "Health Check Point report", name=r"^hcp_report_.+\.(tar\.gz|tgz|tar)$",
         member=r"^results/sample\.js$|^[^/]+_hardening\.json$"),
    # management debug: the Go mgmt_debug (R82.10+) and the older bash $FWDIR/scripts/mgmt_debug.sh
    Kind("mgmt_debug", "Management debug (mgmt_debug)",
         name=r"^[a-z][a-z_-]*_debug_\d{4}-\d\d-\d\dT\d\d-\d\d\.(tgz|tar\.gz|tar|zip)$",
         member=r"^[a-z][a-z_-]*_debug_\d{4}-\d\d-\d\dT\d\d-\d\d/session\.log$"),
    Kind("mgmt_debug_sh", "Management debug (mgmt_debug.sh)", name=r"^mgmt\d\d-\d\d-\d{4}-\d\d-\d\d-\d\d\.tar\.gz$"),
    Kind("generic", "Log collection"),
]
BY_ID = {k.id: k for k in KINDS}


def _norm(name: str) -> str:
    return re.sub(r"^(\./|/)+", "", name)


def _magic(p: Path) -> str:
    with open(p, "rb") as f:
        head = f.read(512)
    if head[:2] == b"\x1f\x8b":
        return "gzip"
    if head[:3] == b"BZh":
        return "bzip2"
    if head[:6] == b"\xfd7zXZ\x00":
        return "xz"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if head[:4] == b"Rar!":
        return "rar"
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[257:262] == b"ustar":
        return "tar"
    return "file"


def member_names(p: Path, limit: int = PEEK_MEMBERS) -> list[str]:
    """The first member names of an archive (a lone tar inside a tar is looked into, as api_data has one)."""
    kind = _magic(p)
    try:
        if kind == "zip":
            with zipfile.ZipFile(p) as z:
                return [_norm(n) for n in z.namelist()[:limit]]
        if _single(p, kind) or kind in UNSUPPORTED:
            return []
        if kind == "tar" or kind in STREAMS:
            out = []
            with tarfile.open(p, "r:*") as tf:
                for m in tf:
                    out.append((_norm(m.name), m))
                    if len(out) >= limit:
                        break
                if len(out) == 1 and out[0][1].isreg() and out[0][0].endswith(".tar"):
                    inner = tf.extractfile(out[0][1])
                    with tarfile.open(fileobj=inner, mode="r|*") as it:
                        names = []
                        for m in it:
                            names.append(_norm(m.name))
                            if len(names) >= limit:
                                break
                        return names
            return [n for n, _ in out]
    except (tarfile.TarError, zipfile.BadZipFile, OSError, EOFError, zlib.error):
        return []
    return []


def _single(p: Path, kind: str) -> bool:
    """A gzip, bzip2 or xz file that holds one plain file rather than a tar."""
    if kind not in STREAMS:
        return False
    try:
        with STREAMS[kind](p, "rb") as f:
            head = f.read(512)
        return head[257:262] != b"ustar"
    except STREAM_ERRORS:
        return True


CPINFO_MEMBER = re.compile(r"\.(info|cpinfo)$", re.I)
CPINFO_NESTED = re.compile(r"\.(info|cpinfo)\.(tar\.gz|tgz|gz)$", re.I)
CPINFO_BANNER = b"Check Point Support Information"


def is_log_collection(p: Path) -> bool:
    """Whether an upload is a log collection rather than a cpinfo (or a CPView database): no cpinfo banner in it,
    and in an archive no member that is a cpinfo (a .info / .cpinfo with the banner, or a nested .info.tar.gz)."""
    kind = _magic(p)
    with open(p, "rb") as f:
        if f.read(16) == b"SQLite format 3\x00":
            return False
    if kind == "zip":
        return True
    if kind in UNSUPPORTED:
        return True              # the log path explains why it cannot be unpacked
    if kind == "file" or _single(p, kind):
        try:
            if kind in STREAMS:
                with STREAMS[kind](p, "rb") as g:
                    head = g.read(64 * 1024)
            else:
                head = _head(p)
        except STREAM_ERRORS:
            return True
        return CPINFO_BANNER not in head
    try:
        with tarfile.open(p, "r|*") as tf:
            for m in tf:
                if not m.isreg():
                    continue
                name = _norm(m.name)
                if CPINFO_NESTED.search(name):
                    return False
                if CPINFO_MEMBER.search(name):
                    fi = tf.extractfile(m)
                    if fi is not None and CPINFO_BANNER in fi.read(64 * 1024):
                        return False
    except (tarfile.TarError, OSError, EOFError, zlib.error):
        return False             # unreadable: let the normal upload path report it
    return True


def peek_host(p: Path, filename: str, settings, scratch: Path) -> str:
    """The host a log collection comes from, without storing it (unpacked into scratch, then removed)."""
    try:
        up = unpack_source(p, scratch, filename, settings.max_ratio, getattr(settings, "nested_max_bytes", NESTED_MAX))
        return host_of([(f.relative_to(scratch).as_posix(), f) for f in up.files if not is_binary(f)])
    except FormatError:
        return ""
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def detect(filename: str, members: list[str]) -> Kind:
    base = PurePosixPath(filename.replace("\\", "/")).name
    for k in KINDS[:-1]:
        if (k.name and re.search(k.name, base)) or (k.member and any(re.search(k.member, m) for m in members)):
            return k
    return BY_ID["generic"]


# ---------- unpacking ----------

@dataclass
class Unpacked:
    files: list[Path] = field(default_factory=list)
    nested_kept: list[str] = field(default_factory=list)
    newest: float = 0.0              # newest member mtime (the collection time when the name has none)


class _Budget:
    def __init__(self, archive: Path, max_ratio: int, max_members: int):
        self.limit, self.written, self.members = max(archive.stat().st_size, 1) * max_ratio, 0, 0
        self.max_ratio, self.max_members = max_ratio, max_members

    def add(self, n: int) -> None:
        self.written += n
        if self.written > RATIO_FLOOR and self.written > self.limit:
            raise FormatError(f"Unpacked size exceeds {self.max_ratio}x the archive (ratio limit); refusing to unpack.")

    def member(self) -> None:
        self.members += 1
        if self.members > self.max_members:
            raise FormatError(f"The archive has more than {self.max_members} files; refusing to unpack.")


def _safe(name: str) -> PurePosixPath | None:
    p = PurePosixPath(_norm(name))
    if not p.parts or ".." in p.parts or p.is_absolute():
        return None
    return p


def _copy(fi, dst: Path, budget: _Budget) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as fo:
        nul.copy(fi, fo, CHUNK, budget.add)       # NUL runs dropped: neither stored nor counted


def unpack_source(archive: Path, dest: Path, filename: str, max_ratio: int, nested_max: int = NESTED_MAX,
                  max_members: int = MAX_MEMBERS) -> Unpacked:
    """Extract an archive's regular files into dest (no absolute or .. paths, no links or devices). tar, tar.gz,
    zip and single-file gzip; nested archives are expanded into "<member>.d/" up to MAX_DEPTH levels unless they are
    on the skip list (database exports, backups) or bigger than nested_max, then kept as they are and listed in
    nested_kept; a single-file .gz member becomes the file without .gz; an archive holding nothing but one tar (the
    api_data bundle) is unwrapped in place. A plain file is kept as itself. One size budget and one member count
    for everything written."""
    budget = _Budget(archive, max_ratio, max_members)
    out = Unpacked()
    dest.mkdir(parents=True, exist_ok=True)
    kind = _magic(archive)
    if kind in UNSUPPORTED:
        raise FormatError(f"{UNSUPPORTED[kind]} archives cannot be unpacked here: repack the files as .zip, .tar.gz "
                          "or .tgz, or add them one by one.")
    if kind == "file" or _single(archive, kind):
        name = _safe(PurePosixPath(filename.replace("\\", "/")).name) or PurePosixPath("upload")
        if kind in STREAMS:
            name = PurePosixPath(re.sub(r"\.(gz|bz2|xz)$", "", name.name, flags=re.I) or "upload")
            try:
                with STREAMS[kind](archive, "rb") as fi:
                    _copy(fi, dest / name.name, budget)
            except STREAM_ERRORS as e:
                raise FormatError(f"The compressed file is truncated or corrupt ({e}).") from e
        else:
            with open(archive, "rb") as fi:
                _copy(fi, dest / name.name, budget)
        out.files.append(dest / name.name)
        return out
    _extract(archive, dest, kind, 1, budget, out, nested_max, PurePosixPath())
    entries = list(dest.iterdir())
    if len(entries) == 1 and entries[0].is_dir() and entries[0].name.endswith(".tar.d") and len(out.files) > 0 \
            and all(p.is_relative_to(entries[0]) for p in out.files):
        inner = entries[0]
        for child in list(inner.iterdir()):
            shutil.move(str(child), dest / child.name)
        inner.rmdir()
        out.files = [dest / p.relative_to(inner) for p in out.files]
    return out


def _extract(archive: Path, dest: Path, kind: str, depth: int, budget: _Budget, out: Unpacked, nested_max: int,
             where: PurePosixPath) -> None:
    try:
        if kind == "zip":
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                        continue
                    rel = _safe(info.filename)
                    if rel is None:
                        continue
                    budget.member()
                    with z.open(info) as fi:
                        _copy(fi, dest.joinpath(*rel.parts), budget)
                    out.newest = max(out.newest, datetime(*info.date_time).timestamp())
                    _after(dest.joinpath(*rel.parts), where / rel, depth, budget, out, nested_max)
            return
        with tarfile.open(archive, "r:*") as tf:
            for m in tf:
                if not m.isreg():
                    continue
                rel = _safe(m.name)
                if rel is None:
                    continue
                budget.member()
                fi = tf.extractfile(m)
                if fi is None:
                    continue
                _copy(fi, dest.joinpath(*rel.parts), budget)
                out.newest = max(out.newest, float(m.mtime or 0))
                _after(dest.joinpath(*rel.parts), where / rel, depth, budget, out, nested_max)
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, zlib.error, lzma.LZMAError) as e:
        raise FormatError(f"The archive is truncated or corrupt ({e}).") from e


def _after(dst: Path, rel: PurePosixPath, depth: int, budget: _Budget, out: Unpacked, nested_max: int) -> None:
    """A file just written: expand it when it is a nested archive, else record it."""
    name = dst.name
    if not ARCHIVE.search(name):
        out.files.append(dst)
        return
    kind = _magic(dst)
    if kind == "file" or kind in UNSUPPORTED:
        out.files.append(dst)
        return
    if _single(dst, kind) and not COMPRESSED_TAR.search(name):
        target = dst.with_name(re.sub(r"\.(gz|bz2|xz)$", "", name, flags=re.I))
        try:
            with STREAMS[kind](dst, "rb") as fi:
                _copy(fi, target, budget)
        except STREAM_ERRORS:
            target.unlink(missing_ok=True)
            out.files.append(dst)
            return
        dst.unlink()
        out.files.append(target)
        return
    if NESTED_SKIP.search(rel.as_posix()) or dst.stat().st_size > nested_max or depth >= MAX_DEPTH:
        out.nested_kept.append(rel.as_posix())
        out.files.append(dst)
        return
    inner = dst.with_name(name + ".d")
    try:
        _extract(dst, inner, kind, depth + 1, budget, out, nested_max, rel.parent / (name + ".d"))
    except FormatError as e:
        if "limit" in str(e) or "more than" in str(e):
            raise
        shutil.rmtree(inner, ignore_errors=True)      # not really an archive: keep it as a file
        out.files.append(dst)
        return
    dst.unlink()



# ---------- facts ----------

ELG_HOST = re.compile(rb"\]@([A-Za-z0-9._-]+)\[")
SYSLOG_HOST = re.compile(rb"^[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d (?:\d{4} )?([A-Za-z0-9._-]+) ", re.M)
VERSION = re.compile(r"(?:^|/)CP(?:suite|mds)-(R\d+(?:\.\d+)*)/")
TAKE = re.compile(rb"HOTFIX_R[\d_]*_?JUMBO_HF_MAIN\s+Take:\s*(\d+)|installer:installed_jumbo_take (\d+)")
NAME_DATES = (
    (re.compile(r"(\d{4})\.(\d\d)\.(\d\d)_(\d\d)-(\d\d)-(\d\d)"), "%Y %m %d %H %M %S"),
    (re.compile(r"(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)"), "%Y %m %d %H %M %S"),
    (re.compile(r"(\d{1,2})([A-Z][a-z]{2})(\d{4})-(\d\d)(\d\d)(\d\d)"), "%d %b %Y %H %M %S"),
    (re.compile(r"_(\d\d)_(\d\d)_(\d\d)_(\d\d)_(\d\d)(?=\.|$)"), "%d %m %y %H %M"),     # hcp_report_<host>_dd_mm_yy_HH_MM
    (re.compile(r"^mgmt(\d\d)-(\d\d)-(\d{4})-(\d\d)-(\d\d)-(\d\d)\."), "%d %m %Y %H %M %S"),   # mgmt_debug.sh
)


def _head(p: Path, n: int = 64 * 1024) -> bytes:
    with open(p, "rb") as f:
        return f.read(n)


def _declared(rel: str, p: Path) -> str:
    """The hostname a file states about its own machine, or ""."""
    base = rel.rsplit("/", 1)[-1]
    if base == "cpsdc_metadata.json":
        try:
            return str(json.loads(p.read_text(encoding="utf-8", errors="replace")).get("host_name") or "")
        except (ValueError, AttributeError):
            return ""
    if rel == "config/active" or rel.endswith("/config/active"):
        m = re.search(rb"^machine:hostname (\S+)", _head(p, 1 << 20), re.M)
        return m.group(1).decode(errors="replace") if m else ""
    if base == "mini_cpinfo.txt":
        m = re.search(rb"^Linux (\S+) ", _head(p, 1 << 20), re.M)
        return m.group(1).decode(errors="replace") if m else ""
    if base.endswith(".js") and hcp.is_data(p):
        return str(((hcp.load(p) or {}).get("metadata") or {}).get("hostname") or "")
    return ""


DECLARED_ORDER = ("cpsdc_metadata.json", "config/active", ".js", "mini_cpinfo.txt")


def declared_host(files: list[tuple[str, Path]]) -> str:
    """The host the source's own metadata names, in this order: collector metadata host_name, config/active
    machine:hostname, HCP report metadata.hostname, mini_cpinfo's uname line. The first (by path) of each wins."""
    def rank(rel: str) -> int:
        base = rel.rsplit("/", 1)[-1]
        for i, key in enumerate(DECLARED_ORDER):
            if base == key or rel.endswith("/" + key) or rel == key or (key == ".js" and base.endswith(".js")):
                return i
        return len(DECLARED_ORDER)
    for rel, p in sorted(files, key=lambda f: (rank(f[0]), f[0])):
        if rank(rel) == len(DECLARED_ORDER):
            break
        h = _declared(rel, p)
        if h:
            return h
    return ""


def host_of(files: list[tuple[str, Path]]) -> str:
    """The machine a source came from: what it declares (declared_host), else the most common host in .elg line
    prefixes ([proc pid tid]@host[date]), then in syslog lines (Gaia writes the year after the time). A renamed
    machine's logs keep its old name; its metadata has the new one."""
    declared = declared_host(files)
    if declared:
        return declared
    votes: Counter = Counter()
    for rel, p in files:
        base = rel.rsplit("/", 1)[-1]
        if ".elg" in base:
            votes.update(h.decode() for h in ELG_HOST.findall(_head(p, 16 * 1024)))
    if not votes:
        for rel, p in files:
            if re.search(r"(^|/)var/log/messages(\.\d+)?$", rel):
                votes.update(h.decode() for h in SYSLOG_HOST.findall(_head(p, 16 * 1024)))
    return votes.most_common(1)[0][0] if votes else ""


COLLECTOR_SKIP = re.compile(r"^\s+- /")
COLLECTOR_SGM = re.compile(r"^cpdata_collector_sp/(SGM_\d+_\d+)/")


def collector_facts(files: list[tuple[str, Path]], kind_id: str) -> dict:
    """A cpdata_collector archive's facts. Its metadata `type` says SGW on every machine, so the type comes from the
    machine's own files through the cpinfo classify rules (registry, cphaprob_stat, file names); unknown stays
    unknown. Maestro (_sp): one folder per SGM; the first SGM's metadata, and the SGM count."""
    from . import machine
    by = {r: p for r, p in files}
    if kind_id == "cpsdc_sp":
        sgms = sorted({m.group(1) for r in by if (m := COLLECTOR_SGM.match(r))})
        pre = f"cpdata_collector_sp/{sgms[0]}/" if sgms else ""
    else:
        sgms, pre = [], ""
    mine = [(r[len(pre):], p) for r, p in files if r.startswith(pre)]

    def read(rx: str) -> str:
        p = next((p for r, p in mine if re.search(rx, "/" + r)), None)
        return p.read_text(encoding="utf-8", errors="replace") if p else ""
    try:
        md = json.loads(read(r"^/cpsdc_metadata\.json$") or "{}")
    except ValueError:
        md = {}
    out: dict[str, str] = {}
    if md.get("host_name"):
        out["Hostname"] = md["host_name"]
    try:
        out["Date"] = datetime.strptime(md.get("date", ""), "%b %d %Y %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass
    cks = [v for k, v in sorted(md.items(), key=lambda kv: (len(kv[0]), kv[0])) if k.startswith("ck_number") and v]
    if cks:
        out["CK"] = ", ".join(cks)
    got = machine.classify(registry=read(r"/HKLM_registry\.data$"), cphaprob=read(r"^/commands/cphaprob_stat$"),
                           assets=f"Platform: {md.get('product_name', '')}\nModel: {md.get('manufacturer', '')}",
                           names=["/" + r for r, _ in mine], read=read, hostname=md.get("host_name", ""))
    title = BY_ID[kind_id].title
    if kind_id == "cpsdc_sp":
        out["Type"] = "Maestro (cpdata_collector)"
        out["SGMs"] = str(len(sgms))
    else:
        out["Type"] = f"{got['Type']} (cpdata_collector)" if got.get("Type") else title
    if got.get("Platform"):
        out["Platform"] = got["Platform"]
    skipped = read(r"^/cpsdc_skipped_items\.txt$")
    if skipped:
        n = sum(1 for ln in skipped.splitlines() if COLLECTOR_SKIP.match(ln))
        days = re.search(r"Last Modification Day Option = (\d+)", skipped)
        size = re.search(r"Max File Size Option = (\S+)", skipped)
        limits = ", ".join(x for x in ((f"last {days.group(1)} days" if days else ""),
                                       (f"files under {size.group(1)}" if size else "")) if x)
        out["Not collected"] = f"{n} files" + (f" (limits: {limits})" if limits else "")
    return out


def facts_of(kind: Kind, filename: str, files: list[tuple[str, Path]], host: str, newest: float) -> dict:
    out: dict[str, str] = {}
    rels = [r for r, _ in files]
    role = ("MDS" if any("CPmds-R" in r for r in rels) else
            "Management" if re.match(r"MGMT_", filename) or any(re.search(r"/fw1/log/(cpm|fwm)\.elg$|crs_MGMT\.xml$", r) for r in rels) else
            "Gateway" if re.match(r"GW_", filename) else "")
    out["Type"] = kind.title + (f" ({role})" if role and kind.id == "da_logs" else "")
    if host:
        out["Hostname"] = host
    versions = Counter(m.group(1) for r in rels if (m := VERSION.search("/" + r)))
    if versions:
        out["Version"] = versions.most_common(1)[0][0]
    for r, p in files:
        if re.search(r"(cpinfo\.elg\.elg|cpinfo_y_all\.txt|mgmt_version\.info|collected_da_data_[^/]*\.log|mini_cpinfo\.txt)$", r):
            m = TAKE.search(_head(p, 256 * 1024))
            if m:
                out["Jumbo take"] = (m.group(1) or m.group(2)).decode()
                break
    when = None
    for rx, fmt in NAME_DATES:
        m = rx.search(filename)
        if m:
            try:
                when = datetime.strptime(" ".join(m.groups()), fmt)
            except ValueError:
                continue
            break
    if when is None and newest:
        when = datetime.fromtimestamp(newest)
    if when is not None:
        out["Date"] = when.strftime("%Y-%m-%d %H:%M:%S")
    if role:
        out["Role"] = role
    if kind.id in ("cpsdc", "cpsdc_sp"):
        out.update(collector_facts(files, kind.id))
    return out


# ---------- storage ----------

def sources(entry_dir: Path) -> list[tuple[int, Path, dict]]:
    """Stored sources (and SmartEvent attachments from before sources), by n."""
    root = entry_dir / "attached"
    out = []
    for d in (root.iterdir() if root.is_dir() else []):
        m = SRC_DIR.match(d.name)
        if m and d.is_dir():
            meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
            if d.name.startswith("smecollect-"):
                meta = {"kind": "smecollect", "filename": meta.get("name", d.name), **meta}
            out.append((int(m.group(1)), d, meta))
    return sorted(out, key=lambda x: x[0])


def next_n(entry_dir: Path, first: int = 1) -> int:
    return max((n for n, _, _ in sources(entry_dir)), default=first - 1) + 1


def store(entry_dir: Path, n: int, filename: str, src: Path, settings, kind_id: str | None = None,
          host: str = "", move: bool = True, keep_original: bool = True) -> dict:
    """Unpack src as source n (attached/src-<n>/): detect its kind unless kind_id forces one, keep the original,
    write meta.json. Raises FormatError when the archive is unusable or the forced kind does not match."""
    root = entry_dir / "attached"
    root.mkdir(parents=True, exist_ok=True)
    d, tmp = root / f"src-{n}", root / f".src-{n}.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        members = member_names(src)
        found = detect(filename, members)
        if kind_id:
            want = BY_ID.get(kind_id)
            if want is None:
                raise FormatError(f"Unknown kind {kind_id}; known: {', '.join(BY_ID)}.")
            if want.id != "generic" and found.id != want.id:
                if want.id == "smecollect":
                    raise FormatError("This is not a SmartEventCollectLogs archive (no opt/CPrt-R*/ or tmp/sme-diag/ "
                                      "files).")
                raise FormatError(f"This does not look like {want.title} ({want.id}).")
            found = want
        up = unpack_source(src, tmp / "files", filename, settings.max_ratio,
                           getattr(settings, "nested_max_bytes", NESTED_MAX))
        reports, debugs = prepare_files(tmp / "files")
        if reports or debugs:
            up.files = sorted(p for p in (tmp / "files").rglob("*") if p.is_file())
        files = [(p.relative_to(tmp / "files").as_posix(), p) for p in up.files]
        text = [(r, p) for r, p in files if not is_binary(p)]
        if not text:
            raise FormatError("No text files in this upload: it is not a cpinfo and holds no logs.")
        h = hashlib.sha256()
        with open(src, "rb") as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
        name = PurePosixPath(filename.replace("\\", "/")).name or "upload"
        ext = "".join(PurePosixPath(name).suffixes[-2:]) if name.lower().endswith((".tar.gz",)) else PurePosixPath(name).suffix
        auto_host = host_of(text)
        meta = {"n": n, "kind": found.id, "filename": name,
                "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sha256": h.hexdigest(),
                "host": host or auto_host, "host_detected": auto_host, "files": len(files),
                "bytes": sum(p.stat().st_size for _, p in files),
                "skipped": {"binary": len(files) - len(text), "nested_kept": up.nested_kept},
                "text_sha256": sorted({_sha_file(p) for _, p in text if p.stat().st_size}),
                "facts": facts_of(found, name, text, host or auto_host, up.newest)}
        if found.id == "hcp_report" and reports:
            hf = hcp.facts(reports[0])
            if any(rx.search(name) for rx, _ in NAME_DATES):
                hf.pop("Date", None)            # the name's time is the machine's local time; the report's is UTC
            meta["facts"].update(hf)
        if found.id == "mgmt_debug" and debugs:
            meta["facts"].update(mgmtdebug.facts(debugs))
        if not keep_original:
            pass                  # source 0 of a collection entry: the entry's own original is the archive
        elif move:
            shutil.move(str(src), tmp / f"original{ext}")
        else:
            shutil.copyfile(src, tmp / f"original{ext}")
        (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        shutil.rmtree(d, ignore_errors=True)
        tmp.rename(d)
        return meta
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


# ---------- appending, with dedupe ----------

def _logical(path: str) -> str:
    """The log a file may be a copy of: its base name without .N / .gz. Not its folder: cpm_doctor's failed_tasks
    keep bare cpm.elg / fwm.elg inside <task>.tgz.d/, copies of the live $FWDIR/log files."""
    p = path.rsplit("/", 1)[-1]
    while True:
        q = re.sub(r"(\.\d+|\.gz)$", "", p)
        if q == p:
            return p
        p = q


def _line_hashes(data: bytes) -> list[bytes]:
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return [hashlib.blake2b(x, digest_size=8).digest() for x in lines]


def _contained(small: list[bytes], big: list[bytes]) -> int | None:
    if not small or len(small) > len(big):
        return None
    first = small[0]
    n = len(small)
    for i, h in enumerate(big):
        if h == first and i + n <= len(big) and big[i:i + n] == small:
            return i
    return None


@dataclass
class _Cand:
    n: int
    path: str            # section name
    rel: str
    file: Path
    host: str
    sha: str
    size: int
    drop: str = ""       # why it is not written ("same as X", "lines a-b of X")


def _cpinfo_files(info: Path) -> list[tuple[str, int, int]]:
    """(name, content start, end) of the cpinfo's own embedded files."""
    from .parser import parse
    return own_files(parse(info).sections, lambda a, z: _read(info, a, z))


def own_files(sections, read) -> list[tuple[str, int, int]]:
    """(name, content start, end) of the file sections among `sections`; read(start, end) gives their bytes."""
    out = []
    for s in sections:
        if s.kind != "file":
            continue
        head = read(s.start, min(s.end, s.start + 4096))
        cut = 0
        for _ in range(3):
            cut = head.find(b"\n", cut) + 1
        out.append((s.name, s.start + cut, s.end))
    return out


def _own_host(read, own: list[tuple[str, int, int]]) -> str:
    """The cpinfo's machine, from the host in its own .elg lines (read(start, end): the cpinfo's bytes)."""
    votes: Counter = Counter()
    for name, start, end in [o for o in own if ".elg" in o[0].rsplit("/", 1)[-1]][:40]:
        votes.update(h.decode() for h in ELG_HOST.findall(read(start, min(end, start + 16 * 1024))))
    return votes.most_common(1)[0][0] if votes else ""


def _read(info: Path, start: int, end: int) -> bytes:
    with open(info, "rb") as f:
        f.seek(start)
        return f.read(end - start)


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def duplicate_of(entry_dir: Path, n: int) -> int | None:
    """The earlier source that already holds every text file of source n (the same archive again, maybe in another
    wrapper: .tar after .tar.gz), or None. Compares the text_sha256 lists store() writes (a source's unpacked files
    are gone once it is indexed); sources stored before that list match by their original's sha256 only."""
    stored = sources(entry_dir)
    new = next((meta for m, _, meta in stored if m == n), None)
    if not new:
        return None
    mine = set(new.get("text_sha256") or [])
    for m, _, meta in stored:
        if m == n:
            continue
        if meta.get("sha256") and meta.get("sha256") == new.get("sha256"):
            return m
        if mine and mine <= set(meta.get("text_sha256") or []):
            return m
    return None


def section_path(kind: Kind, rel: str, n: int, host: str, main_host: str) -> str:
    base = f"{kind.root}/{rel}" if kind.root else f"/{rel}"
    if kind.fixed:
        return (kind.fixed if n <= 1 else f"{kind.fixed}/{n}") + f"/{rel}"
    if host and host == main_host:
        return base
    if host:
        return f"/hosts/{host}{base}"
    return f"/sources/{n}{base}"


INFER_MIN = 4096    # files this big that are byte-identical can only come from the same machine


def _infer_hosts(stored, cands: list[_Cand], own_sha: dict[str, str], main_host: str) -> None:
    """A source whose files name no host (Shared Objects debug, CloudGuard Controller) takes the host of the files
    it shares byte for byte (at least INFER_MIN bytes), when they all belong to one host. Its paths and dedupe
    then follow that host."""
    known: dict[str, set[str]] = {}
    for h in own_sha:
        known.setdefault(h, set()).add(main_host)
    for c in cands:
        if not c.host.startswith("#src") and c.size >= INFER_MIN:
            known.setdefault(c.sha, set()).add(c.host)
    for n, _, meta in stored:
        if meta.get("host"):
            continue
        hosts = set()
        for c in cands:
            if c.n == n and c.size >= INFER_MIN:
                hosts |= known.get(c.sha, set())
        hosts.discard("")
        if len(hosts) == 1:
            host = hosts.pop()
            meta["host"], meta["host_inferred"] = host, True
            kind = BY_ID.get(meta.get("kind", "generic"), BY_ID["generic"])
            for c in cands:
                if c.n == n:
                    c.host = host
                    c.path = section_path(kind, c.rel, n, host, main_host)


def host_aliases(main_host: str, read, own: list[tuple[str, int, int]]) -> set[str]:
    """The names the entry's machine goes by: its host, the host in its own .elg lines and its config/active
    hostname (they differ on a renamed machine)."""
    names = {main_host, _own_host(read, own)}
    for name, start, end in own:
        if name.endswith("/config/active"):
            m = re.search(rb"^machine:hostname (\S+)", read(start, min(end, start + (1 << 20))), re.M)
            if m:
                names.add(m.group(1).decode(errors="replace"))
    names.discard("")
    return names


def apply(entry_dir: Path, info: Path, main_host: str = "", out: Path | None = None, own=None, read=None,
          settings=None, aliases_out: set | None = None) -> list[dict]:
    """Append every stored source to info: a level-1 manifest section per source, then its kept text files. Returns
    the attachments' records. main_host: the entry's host (files of that host keep their real paths); without
    one, the host in the cpinfo's own .elg lines, else source 0's (a collection entry's own upload).
    For the logs part alone: out is the file written instead of info, own the cpinfo's file sections (own_files)
    and read(start, end) its bytes. settings: to unpack a source again whose files were dropped (ensure_files)."""
    stored = sources(entry_dir)
    if not stored:
        return []
    if settings is not None:
        ensure_files(entry_dir, settings)
    if read is None:
        read = lambda a, z: _read(info, a, z)                     # noqa: E731
    if own is None:
        own = _cpinfo_files(info) if info.exists() else []
    if not main_host:
        main_host = _own_host(read, own) or next((m.get("host", "") for n, _, m in stored if n == 0), "")
    aliases = host_aliases(main_host, read, own) if main_host else set()
    if aliases_out is not None:
        aliases_out |= aliases
    taken = {name for name, _, _ in own}
    seen: dict[tuple[str, str], str] = {}
    own_logical: dict[tuple[str, str], list[tuple[str, int, int]]] = {}
    cands: list[_Cand] = []
    empty: dict[int, list[str]] = {}
    binary: dict[int, int] = {}
    for n, d, meta in stored:
        kind = BY_ID.get(meta.get("kind", "generic"), BY_ID["generic"])
        host = meta.get("host", "")
        if host in aliases:
            host = main_host                    # the machine's old (or other) name: the entry's own files
        root = d / "files"
        for p in sorted(root.rglob("*")) if root.is_dir() else []:
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if p.stat().st_size == 0:
                empty.setdefault(n, []).append(rel)
                continue
            if is_binary(p):
                binary[n] = binary.get(n, 0) + 1
                continue
            path = section_path(kind, rel, n, host, main_host)
            cands.append(_Cand(n, path, rel, p, host if host else f"#src{n}", _sha_file(p), p.stat().st_size))
    # level 1: identical files of one host, the cpinfo's own first
    own_sha: dict[str, str] = {}
    sizes = {c.size for c in cands}
    if own:
        for name, start, end in own:
            own_logical.setdefault((main_host, _logical(name)), []).append((name, start, end))
            if end - start not in sizes:
                continue              # no source file of that size: it cannot be identical
            h = hashlib.sha256(read(start, end)).hexdigest()
            seen.setdefault((main_host, h), name)
            own_sha.setdefault(h, name)
    _infer_hosts(stored, cands, own_sha, main_host)
    any_sha = dict(own_sha)            # every file kept so far, whatever its host
    for c in cands:
        key = (c.host, c.sha)
        if key in seen:
            c.drop = f"same as {seen[key]}"
        elif c.host.startswith("#src") and c.sha in any_sha:
            c.drop = f"same as {any_sha[c.sha]}"      # a host-less source re-sending a file another source holds
        else:
            seen[key] = c.path
            any_sha.setdefault(c.sha, c.path)
    # level 2: a log contained in another copy of the same log (same host)
    groups: dict[tuple[str, str], list[_Cand]] = {}
    for c in cands:
        if not c.drop:
            groups.setdefault((c.host, _logical(c.path)), []).append(c)
    for key, group in groups.items():
        others = own_logical.get(key, [])
        if len(group) + len(others) < 2:
            continue
        hashes = {id(c): _line_hashes(c.file.read_bytes()) for c in group}
        own_hashes = [(name, _line_hashes(read(s, e))) for name, s, e in others]
        for c in sorted(group, key=lambda c: (c.size, c.n, c.path)):
            mine = hashes[id(c)]
            targets = [(name, h) for name, h in own_hashes] + \
                      [(o.path, hashes[id(o)]) for o in group if o is not c and not o.drop]
            for name, h in targets:
                if len(h) <= len(mine):
                    continue          # only a longer copy can hold this one (equal and different: neither does)
                at = _contained(mine, h)
                if at is not None:
                    c.drop = f"lines {at + 1}-{at + len(mine)} of {name}"
                    break
    # collisions: a different file at a path already taken keeps both, the later as <path>@src<n>
    for c in cands:
        if c.drop:
            continue
        if c.path in taken:
            c.path = f"{c.path}@src{c.n}"
        taken.add(c.path)
    records = []
    target = out or info
    with open(target, "ab") as out:
        if target.stat().st_size and not _ends_nl(target):
            out.write(b"\n")
        for n, d, meta in stored:
            kind = BY_ID.get(meta.get("kind", "generic"), BY_ID["generic"])
            mine = [c for c in cands if c.n == n]
            kept = [c for c in mine if not c.drop]
            dropped = [c for c in mine if c.drop]
            host = meta.get("host", "") or "host unknown"
            title = f"Source {n}: {kind.title} {meta.get('filename', '')} ({host})"
            body = [f"Kind: {kind.title} ({kind.id})", f"File: {meta.get('filename', '')}",
                    f"Host: {meta.get('host', '') or 'unknown'}"
                    + (" (inferred: it shares files byte for byte with that host's)" if meta.get("host_inferred") else ""),
                    f"Added: {meta.get('added_at', '')}",
                    f"Text files added: {len(kept)}",
                    f"Binary files skipped: {binary.get(n, 0)}",
                    f"Duplicates skipped: {len(dropped)} ({sum(c.size for c in dropped)} bytes)"]
            body += [f"  {c.path}: {c.drop}" for c in dropped]
            if empty.get(n):
                body.append(f"Empty files (not shown): {len(empty[n])}")
                body += [f"  {r}" for r in empty[n]]
            nested = (meta.get("skipped") or {}).get("nested_kept") or []
            if nested:
                body.append("Nested archives kept unexpanded (not searchable):")
                body += [f"  {r}" for r in nested]
            out.write(SECTION_MARK + b"\n" + title.encode() + b"\n" + SECTION_MARK + b"\n")
            out.write(("\n".join(body) + "\n").encode())
            for c in kept:
                out.write(FILE_MARK + b"\n" + c.path.encode() + b"\n" + FILE_MARK + b"\n")
                last = b"\n"
                with open(c.file, "rb") as fi:
                    while chunk := fi.read(CHUNK):
                        out.write(chunk)
                        last = chunk[-1:]
                if last != b"\n":
                    out.write(b"\n")
            records.append({"kind": kind.id, "title": kind.title, "n": n, "name": meta.get("filename", d.name),
                            "host": meta.get("host", ""), "host_inferred": bool(meta.get("host_inferred")),
                            "added_at": meta.get("added_at", ""),
                            "files": meta.get("files", 0), "bytes": meta.get("bytes", 0), "added": len(kept),
                            "dupes": len(dropped), "dupe_bytes": sum(c.size for c in dropped),
                            "nested_kept": nested, "facts": meta.get("facts", {})})
    return records


def prepare_files(root: Path) -> tuple[list[dict], list[dict]]:
    """An unpacked source made readable, on every unpack (store and ensure_files): health check reports keep one
    data copy plus text files, mgmt_debug tails move to the logs they tail. Returns (reports, debugs)."""
    return hcp.prepare(root), mgmtdebug.prepare(root)


def ensure_files(entry_dir: Path, settings, entry_original: Path | None = None) -> None:
    """Unpack again every source whose files/ were dropped (they are, once its sections are in the store), from
    its kept original; source 0 of a collection entry unpacks the entry's own upload."""
    for n, d, meta in sources(entry_dir):
        if (d / "files").is_dir() or d.name.startswith("smecollect-"):
            continue
        orig = next(iter(sorted(d.glob("original*"))), None)
        if orig is None and n == 0:
            orig = entry_original or next(iter(sorted(entry_dir.glob("original*"))), None)
        if orig is None:
            continue
        tmp = d / ".files.partial"
        shutil.rmtree(tmp, ignore_errors=True)
        unpack_source(orig, tmp, meta.get("filename", orig.name), settings.max_ratio,
                      getattr(settings, "nested_max_bytes", NESTED_MAX))
        prepare_files(tmp)                         # the same layout as when it was stored
        tmp.rename(d / "files")


def drop_files(entry_dir: Path) -> None:
    """Remove the sources' unpacked files (their text is in the store; ensure_files brings them back)."""
    for n, d, meta in sources(entry_dir):
        if not d.name.startswith("smecollect-") and (any(d.glob("original*")) or n == 0):
            shutil.rmtree(d / "files", ignore_errors=True)


def _ends_nl(p: Path) -> bool:
    with open(p, "rb") as f:
        f.seek(-1, 2)
        return f.read(1) == b"\n"


def synthetic_header(info: Path, stored: list[tuple[int, Path, dict]]) -> None:
    """A collection entry's cpinfo.info before its sources: the cpinfo banner and a level-1 Sources section."""
    lines = ["Check Point Support Information (log collection, no cpinfo)", SECTION_MARK.decode(), "Sources",
             SECTION_MARK.decode()]
    for n, _, meta in stored:
        kind = BY_ID.get(meta.get("kind", "generic"), BY_ID["generic"])
        lines.append(f"{n}: {kind.title} ({kind.id}), {meta.get('filename', '')}, host "
                     f"{meta.get('host', '') or 'unknown'}, {meta.get('files', 0)} files")
    info.write_text("\n".join(lines) + "\n", encoding="utf-8")


def merge_facts(stored: list[tuple[int, Path, dict]], facts: dict, collection: bool) -> dict:
    """Facts from the sources: a collection entry takes source 0's (or the first's); a cpinfo entry only fills what
    its own rules did not find. A collection of several sources gets a Sources fact."""
    out = dict(facts)
    first = stored[0][2].get("facts", {}) if stored else {}
    for k, v in first.items():
        if collection or k not in out:
            out[k] = v
    if collection:
        for _, _, meta in stored[1:]:
            for k, v in meta.get("facts", {}).items():
                out.setdefault(k, v)
    if collection and len(stored) > 1:
        kinds = Counter(m.get("kind", "generic") for _, _, m in stored)
        out["Sources"] = f"{len(stored)}: " + ", ".join(f"{k}" + (f" x{c}" if c > 1 else "") for k, c in kinds.items())
    return out
