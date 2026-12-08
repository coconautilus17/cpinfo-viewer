"""Extra text files appended to a cpinfo as ordinary file sections, so the parser, search, rules and topology treat
them like the cpinfo's own files: an MDS's per-domain files (from the MDS collection script) and SmartEventCollectLogs
archives attached to an entry. They live under <entry>/attached/ and are re-appended at every (re)index, since
cpinfo.info is rebuilt from the untouched original upload each time."""
from __future__ import annotations

import json
import re
import shutil
import tarfile
import zlib
from pathlib import Path

from .formats import CHUNK, RATIO_FLOOR, FormatError, _safe_member_path

FILE_MARK = b"-" * 66          # the parser's embedded-file marker
SECTION_MARK = b"=" * 46       # the parser's level-1 section marker
BINARY_PEEK = 8192
DOMAINS = "domains"
VS_LEAN = "vslean"            # <entry>/attached/vslean/vs/<id>/{cmd,files}: cpinfo_collect.sh's per-VS files
DOMAINS_TITLE = "Domain files collected by cpinfo_collect.sh"
SME_ROOT = "/SmartEventCollectLogs"
SME_DIR = re.compile(r"^smecollect-(\d+)$")
NESTED = (".tar.gz", ".tgz")
VS_DIR = "vs"                  # <entry>/attached/vs/<vsid>/: a VSX virtual system's own capture, a part of its box
PART_KEYS = ("nickname", "case_number", "note")
DETACHED = ".vsx-detached"      # in an entry folder: a VS taken out of its box, never joined back on its own


def _is_binary(p: Path) -> bool:
    with open(p, "rb") as f:
        return b"\x00" in f.read(BINARY_PEEK)


class _NotArchive(FormatError):
    """The file is not a readable tar archive (as opposed to one that breaks the size limit)."""


def unpack(archive: Path, dest: Path, max_ratio: int, _budget: list[int] | None = None) -> list[Path]:
    """Extract the regular files of a tar / tar.gz into dest, refusing paths that leave it (same rules as uploads),
    links and devices; an absolute name is taken relative to dest. A .tar.gz / .tgz member is unpacked one level,
    into "<member>.d/", and not kept itself. Everything written, nested archives included, counts against one
    budget: max_ratio times the archive's size. Returns the extracted files."""
    nested = _budget is not None
    budget = _budget if nested else [max(archive.stat().st_size, 1) * max_ratio, 0]   # [limit, written so far]
    out: list[Path] = []
    try:
        with tarfile.open(archive, "r:*") as tf:
            for m in tf:
                if not m.isreg():
                    continue
                rel = _safe_member_path(m.name.lstrip("/"))    # tar -P archives (SmartEventCollectLogs) keep "/"
                if rel is None:
                    continue
                fi = tf.extractfile(m)
                if fi is None:
                    continue
                dst = dest.joinpath(*rel.parts)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(dst, "wb") as fo:
                    while chunk := fi.read(CHUNK):
                        fo.write(chunk)
                        budget[1] += len(chunk)
                        if budget[1] > RATIO_FLOOR and budget[1] > budget[0]:
                            raise FormatError(f"Unpacked size exceeds {max_ratio}x the archive (ratio limit); "
                                              "refusing to unpack.")
                if not nested and rel.name.endswith(NESTED):
                    inner = dst.with_name(dst.name + ".d")
                    try:
                        out += unpack(dst, inner, max_ratio, budget)
                        dst.unlink()
                        continue
                    except _NotArchive:
                        shutil.rmtree(inner, ignore_errors=True)    # not really an archive: keep it as a file
                out.append(dst)
    except (tarfile.TarError, EOFError, zlib.error) as e:
        raise _NotArchive(f"The archive is truncated or corrupt ({e}).") from e
    return out


def append_sections(info: Path, title: str, files: list[tuple[str, Path]]) -> int:
    """Append a level-1 section named title, then each text file as a file section named by its path (which starts
    with /). Binary files are skipped. Returns how many files were written."""
    texts = [(name, p) for name, p in files if not _is_binary(p)]
    if not texts:
        return 0
    with open(info, "rb") as f:
        size = f.seek(0, 2)
        ends_nl = size == 0 or (f.seek(size - 1) == size - 1 and f.read(1) == b"\n")
    with open(info, "ab") as out:
        if not ends_nl:
            out.write(b"\n")
        out.write(SECTION_MARK + b"\n" + title.encode() + b"\n" + SECTION_MARK + b"\n")
        for name, p in texts:
            out.write(FILE_MARK + b"\n" + name.encode() + b"\n" + FILE_MARK + b"\n")
            last = b"\n"
            with open(p, "rb") as fi:
                while chunk := fi.read(CHUNK):
                    out.write(chunk)
                    last = chunk[-1:]
            if last != b"\n":
                out.write(b"\n")
    return len(texts)


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def store_vs_part(entry_dir: Path, original: Path, meta: dict) -> int:
    """Keep a VSX virtual system's capture as a part of its box's entry: the upload as it came, under
    <entry>/attached/vs/<vsid>/, with meta.json (vsid, name, type, filename, the labels it had). Returns the vsid."""
    vsid = int(meta["vsid"])
    d = entry_dir / "attached" / VS_DIR / str(vsid)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    filename = Path(meta.get("filename") or original.name).name
    if filename in ("", ".", ".."):
        filename = "capture.info"
    shutil.copyfile(original, d / filename)
    rec = {"vsid": vsid, "name": meta.get("name", ""), "type": meta.get("type", ""), "filename": filename,
           **{k: meta.get(k, "") for k in PART_KEYS}, "collected": meta.get("collected", ""),
           "source": meta.get("source", ""),
           "added_at": meta.get("added_at", "")}
    (d / "meta.json").write_text(json.dumps(rec))
    return vsid


def vs_parts(entry_dir: Path) -> list[tuple[int, Path, dict]]:
    """The stored parts: (vsid, folder, meta), by vsid."""
    root = entry_dir / "attached" / VS_DIR
    out = []
    for d in (root.iterdir() if root.is_dir() else []):
        if d.name.isdigit() and (d / "meta.json").exists():
            out.append((int(d.name), d, json.loads((d / "meta.json").read_text())))
    return sorted(out, key=lambda x: x[0])


def _append_prefixed(info: Path, part: Path, vsid: int, name: str) -> None:
    """Append a part's cpinfo text with every header the parser recognises renamed: titles and subsections get
    "[VS <id> <name>] ", embedded file paths "/vs/<id>" in front, so a part never mixes with the box's sections."""
    from .parser import parse
    title, path = f"[VS {vsid} {name}] ".encode(), f"/vs/{vsid}".encode()
    raw = part.read_bytes()
    inserts = []
    for s in parse(part).sections:
        nl = raw.find(b"\n", s.start)
        if nl != -1:
            inserts.append((nl + 1, path if s.kind == "file" else title))
    with open(info, "rb") as f:
        size = f.seek(0, 2)
        ends_nl = size == 0 or (f.seek(size - 1) == size - 1 and f.read(1) == b"\n")
    with open(info, "ab") as out:
        if not ends_nl:
            out.write(b"\n")
        pos = 0
        for off, prefix in sorted(inserts):
            out.write(raw[pos:off])
            out.write(prefix)
            pos = off
        out.write(raw[pos:])
        if raw and not raw.endswith(b"\n"):
            out.write(b"\n")


CPINFO_NAMES = (".info", ".cpinfo", ".info.gz", ".cpinfo.gz", ".info.tar.gz", ".info.tgz", ".tar.gz", ".tgz")


def collect_vs_parts(m, entry_dir: Path, settings):
    """A VSX tar of full cpinfos (one per VS): the other cpinfos in it are the box's virtual systems. When the box's
    VS0 is in the upload, each VS capture of the same box becomes a part (stored once; later indexes skip it by file
    name), and if the cpinfo the upload opened with is a VS, the VS0 takes its place. Without a VS0 nothing moves:
    a VS never holds other VSes. Returns m, updated."""
    from . import vsx
    from .formats import FormatError, materialize
    main = vsx.part_meta(m.info_path) if m.info_path else None
    if main is None or not m.extras:
        return m
    stored = {meta.get("source", "") for _, _, meta in vs_parts(entry_dir)}
    work = entry_dir / ".vsx-check"
    shutil.rmtree(work, ignore_errors=True)
    keep: list[Path] = []
    found = []                                   # (archive, its unpacked cpinfo, meta), same box only
    for i, x in enumerate(m.extras):
        if x.name in stored:
            x.unlink(missing_ok=True)
            continue
        if not x.name.lower().endswith(CPINFO_NAMES) or x in m.domain_archives:
            keep.append(x)
            continue
        try:
            inner = materialize(x, work / str(i), settings)
        except FormatError:
            keep.append(x)
            continue
        meta = vsx.part_meta(inner.info_path) if inner.info_path else None
        if meta is None or meta["box"] != main["box"] or meta["devices"] != main["devices"]:
            keep.append(x)
        else:
            found.append((x, inner, meta))
    box = next((f for f in found if f[2]["vsid"] == 0), None) if main["vsid"] != 0 else None
    if main["vsid"] != 0 and box is None:        # no VS0 here: the VS captures stay files of this upload
        keep += [f[0] for f in found]
        found = []
    if box is not None and main["vsid"] != 0:    # the VS0 becomes the entry, the VS it opened with a part
        x, inner, meta = box
        old = entry_dir / f".vs{main['vsid']}.info"
        m.info_path.replace(old)
        _store_new(entry_dir, old, main, f"{main['box']}_vs{main['vsid']}.info")
        old.unlink(missing_ok=True)
        inner.info_path.replace(m.info_path)
        for e in inner.extras:
            dst = entry_dir / "extras" / e.name
            dst.parent.mkdir(exist_ok=True)
            e.replace(dst)
            keep.append(dst)
        x.unlink(missing_ok=True)
    for x, inner, meta in found:
        if meta["vsid"] == 0:
            if box is None or x is not box[0]:
                keep.append(x)                   # a second VS0 of the same box stays a file
            continue
        _store_new(entry_dir, x, meta, x.name)
        x.unlink(missing_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    m.extras = keep
    return m


def _store_new(entry_dir: Path, src: Path, meta: dict, source: str) -> None:
    if not (entry_dir / "attached" / VS_DIR / str(meta["vsid"])).exists():
        store_vs_part(entry_dir, src, {**meta, "filename": source, "source": source})


def append_vs_parts(entry_dir: Path, info: Path, settings) -> list[dict]:
    """Unpack each stored VS capture (same limits as an upload) and append it with prefixed names."""
    from .formats import materialize
    records = []
    for vsid, d, meta in vs_parts(entry_dir):
        work = d / "work"
        shutil.rmtree(work, ignore_errors=True)
        try:
            m = materialize(d / meta["filename"], work, settings)
            if m.info_path is not None:
                _append_prefixed(info, m.info_path, vsid, meta.get("name", ""))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        records.append({"kind": "vs", "vsid": vsid, "name": meta.get("name", ""), "type": meta.get("type", ""),
                        "filename": meta["filename"], **{k: meta.get(k, "") for k in PART_KEYS}})
    return records


def apply(entry_dir: Path, info: Path, settings=None) -> list[dict]:
    """Append everything stored under <entry>/attached/ to the cpinfo text: VSX parts first (they need settings,
    for the upload limits), then domain files and SmartEvent archives. Domain files keep their absolute path;
    SmartEventCollectLogs files go under /SmartEventCollectLogs/ (/SmartEventCollectLogs/<n>/ from the second
    attachment on), so they never mix with the cpinfo's own files of the same path. Returns the attachments' records
    (kind, n, name, added_at, files, bytes)."""
    root = entry_dir / "attached"
    parts = append_vs_lean(entry_dir, info)
    parts += append_vs_parts(entry_dir, info, settings) if settings is not None else []
    doms = root / DOMAINS
    if doms.is_dir():
        append_sections(info, DOMAINS_TITLE, [("/" + p.relative_to(doms).as_posix(), p) for p in _files(doms)])
    found = []
    for d in (root.iterdir() if root.is_dir() else []):
        m = SME_DIR.match(d.name)
        if m and d.is_dir():
            found.append((int(m.group(1)), d))
    records = []
    for n, d in sorted(found):
        meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
        files_root = d / "files"
        prefix = SME_ROOT if n == 1 else f"{SME_ROOT}/{n}"
        append_sections(info, f"SmartEventCollectLogs {meta.get('name', d.name)}",
                        [(f"{prefix}/{p.relative_to(files_root).as_posix()}", p) for p in _files(files_root)]
                        if files_root.is_dir() else [])
        records.append({"kind": "smecollect", "n": n, "name": meta.get("name", d.name),
                        "added_at": meta.get("added_at", ""), "files": meta.get("files", 0),
                        "bytes": meta.get("bytes", 0)})
    return parts + records


def store_domains(archives: list[Path], entry_dir: Path, max_ratio: int, folder: str = DOMAINS) -> None:
    """Unpack the collection script's domain archives (or, folder VS_LEAN, its per-VS archive) into
    <entry>/attached/<folder> (first index only)."""
    dest = entry_dir / "attached" / folder
    if dest.exists() or not archives:
        return
    tmp = dest.with_name(folder + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    for a in archives:
        unpack(a, tmp, max_ratio)
    tmp.rename(dest)


def append_vs_lean(entry_dir: Path, info: Path) -> list[dict]:
    """cpinfo_collect.sh's per-VS files, appended like a VS capture's: each command's output as a section
    "[VS <id> <name>] <command>", each file under /vs/<id>/<path>. Names and types come from the box's own
    vsx stat (in info, read before anything is appended)."""
    from . import vsx
    root = entry_dir / "attached" / VS_LEAN / "vs"
    if not root.is_dir():
        return []
    devices = {d["vsid"]: d for d in vsx.vsx_stat(vsx.read_info_section(info))["devices"]}
    records = []
    for d in sorted((p for p in root.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name)):
        vsid = int(d.name)
        dev = devices.get(vsid, {})
        name = dev.get("name", "")
        prefix = f"[VS {vsid} {name}] " if name else f"[VS {vsid} ] "
        with open(info, "ab") as out:
            for c in sorted((d / "cmd").glob("*.txt")) if (d / "cmd").is_dir() else []:
                if _is_binary(c):
                    continue
                text = c.read_bytes()
                command, _, body = text.partition(b"\n")
                out.write(SECTION_MARK + b"\n" + prefix.encode() + command.strip() + b"\n" + SECTION_MARK + b"\n")
                out.write(body if body.endswith(b"\n") or not body else body + b"\n")
        files = d / "files"
        if files.is_dir():
            append_sections(info, f"{prefix}files collected by cpinfo_collect.sh",
                            [(f"/vs/{vsid}/{p.relative_to(files).as_posix()}", p) for p in _files(files)])
        records.append({"kind": "vs", "vsid": vsid, "name": name, "type": dev.get("type", ""), "filename": "vs.tgz",
                        "lean": True, "nickname": "", "case_number": "", "note": ""})
    return records
