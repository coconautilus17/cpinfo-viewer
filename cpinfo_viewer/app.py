"""FastAPI app: JSON API for the library, viewers, rules and profiles, plus the static frontend."""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import actions, cgdigest, cgobjects, cloudguard, cpview, cpvlayout, devstats, perf, policy, sqlite_view, topology, watchdog
from . import history as logs_history
from .config import Settings
from .formats import FormatError
from .index import SearchNotReady
from . import mirror
from . import storage
from .inbox import Watcher
from .retention import Janitor
from .library import DuplicateSource, Library, NotReady
from .profiles import DEFAULT, Conflict, ProfileStore
from .shares import ShareStore
from .rules import categories as categories_mod
from .rules import general_info, tables, viewers
from .rules.model import Category, CpvCategory, RuleError, Ruleset, from_dict, to_dict, validate

WEB = Path(__file__).resolve().parent / "web"
MAX_LINES = 5000
MAX_DIFF_LINES = 200_000      # a side, in the mirror view's comparison
REGEX_SEARCH_S = 20          # time budget for one regex search request (all cpinfos together)
SEARCH_MODES = ("word", "contains", "regex")

API_DESCRIPTION = """\
JSON API behind the cpinfo-viewer web page: everything the page does goes through it.
The full guide with examples is docs/api.md in the repository.

**Conventions**
- Errors are JSON `{"error": "message"}`: 400 bad input or invalid rule/regex, 403 read-only, 404 unknown
  cpinfo/section/profile/category, 408 a regex search ran out of time, 409 the cpinfo is still being indexed
  (retry) or a `base_version` is stale, 422 a request body does not fit its schema (`detail` lists the fields).
- `eid` is a cpinfo id from `GET /api/entries`; `sid` is a section id from its `tree`.
- `profile` picks whose rules apply (categories, general info, tables, viewers); default `default`,
  the built-in rules. The page uses `global` unless a person picked another profile.
- Profile writes return the new `version`. Pass the version you read as `base_version` to get a 409 instead
  of silently overwriting someone else's save.
"""
TAGS = ["Library", "Sections", "Search", "Rules", "CPView", "Objects & policy", "Profiles", "Shares", "Server"]


def _tag(path: str) -> str:
    """Group an endpoint in the API docs by what it works on."""
    for tag, needle in (("Profiles", "/api/profiles"), ("Shares", "/api/shares"), ("Search", "/search"),
                        ("CPView", "/cpview"), ("Objects & policy", "/policy"), ("Objects & policy", "/topology"), ("Rules", "/categories"),
                        ("Rules", "/general-info"), ("Sections", "/sections/"), ("Sections", "/tree")):
        if needle in path:
            return tag
    return "Library" if path.startswith("/api/entries") else "Server"


def _app_version() -> str:
    try:
        from importlib.metadata import version
        return version("cpinfo-viewer")
    except Exception:   # running from a checkout that was never installed: read pyproject.toml
        m = re.search(r'^version = "([^"]+)"', _read(Path(__file__).resolve().parents[1] / "pyproject.toml"), re.M)
        return m.group(1) if m else "dev"


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


# ---------- request bodies (rule bodies reuse the rule dataclasses: Category, Ruleset) ----------
class EntryPatch(BaseModel):
    nickname: str | None = None
    case_number: str | None = None
    note: str | None = None
    keep: bool | None = Field(None, description="Pin: the retention clean-up never deletes a kept cpinfo")


class SqlQuery(BaseModel):
    sql: str = Field(description="One read-only SQL statement")
    limit: int = Field(1000, description="Rows returned, at most 1000")


class NewProfile(BaseModel):
    name: str = Field(description="1-40 letters, digits, dots, dashes or underscores")
    copy_from: str = Field(DEFAULT, description="Profile to copy: global, any personal profile, or default (empty: "
                           "built-in rules only). The copy takes all its overrides: categories, general info, "
                           "tables, viewers, facts and CPView sections")


class ProfileRename(BaseModel):
    name: str


class XmlFiles(BaseModel):
    files: dict[str, str] = Field(description="DiagnosticsView .user.xml files: file name to XML text")


class InfoVisibility(BaseModel):
    tab: str = Field(description="General info tab, for example Device")
    label: str = Field(description="Line label, for example Management Version")
    hidden: bool


class NewShare(BaseModel):
    entry: str = Field(description="cpinfo id")
    state: dict = Field(default_factory=dict, description="Page state the link reopens (opaque to the server)")


class DebugSwitch(BaseModel):
    on: bool = Field(description="true: verbose failures; false: normal")


def _attachment(name: str) -> dict:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}


def _attach(mw, app):
    mw.app = app
    return mw


def create_app(settings: Settings) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    actions.setup(settings.data_dir, settings.debug)
    state: dict = {}
    inflight = watchdog.InflightMiddleware(None) if settings.watchdog_child else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        profiles = ProfileStore(settings)
        state["profiles"] = profiles
        state["shares"] = ShareStore(settings)
        state["lib"] = Library(settings, profiles.builtin)
        if settings.dev_page:
            devstats.start(settings.data_dir, state["lib"], _app_version())
        else:
            devstats.stop()
        app.state.library = state["lib"]
        for msg in storage.check(settings.data_dir):
            logging.getLogger("cpinfo_viewer").error("%s", msg)
        if profiles.builtin_source() == "unreadable":
            logging.getLogger("cpinfo_viewer").error("%s", profiles.defaults_problem())
        watcher = Watcher(state["lib"], interval_s=settings.inbox_interval_s) if settings.inbox_interval_s > 0 else None
        if watcher:
            watcher.start()
        janitor = Janitor(state["lib"], settings.retention_check_s) if settings.retention_days > 0 else None
        if janitor:
            janitor.start()
        beat = None
        if settings.watchdog_child and settings.watchdog_s > 0:
            import asyncio
            beat = watchdog.Heartbeat(settings.data_dir, settings.watchdog_s, inflight)
            beat.start()
            beat_task = asyncio.create_task(beat.run())
        yield
        if beat:
            beat_task.cancel()
            beat.stop()
        if janitor:
            janitor.stop()
        if watcher:
            watcher.stop()
        devstats.stop()
        state["lib"].close()
        profiles.close()

    app = FastAPI(title="cpinfo-viewer", version=_app_version(), description=API_DESCRIPTION, lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json",
                  openapi_tags=[{"name": t} for t in TAGS])
    app.state.settings = settings
    if inflight is not None:
        app.add_middleware(lambda app: _attach(inflight, app))
    if settings.dev_page:
        app.add_middleware(lambda app: devstats.Middleware(app))

    def lib() -> Library:
        return state["lib"]

    def profiles() -> ProfileStore:
        return state["profiles"]

    def ruleset(profile: str | None):
        return profiles().get(profile or DEFAULT)

    # ---------- errors ----------
    def _err(status: int):
        async def handler(_req, exc):
            body = {"error": str(exc).strip("'\"") or exc.__class__.__name__}
            tb = actions.trace(exc)
            if tb:
                body["debug"] = tb
            return JSONResponse(body, status_code=status)
        return handler

    app.add_exception_handler(NotReady, _err(409))
    app.add_exception_handler(DuplicateSource, _err(409))
    app.add_exception_handler(Conflict, _err(409))

    async def invalid_body(_req, exc: RequestValidationError):
        detail = jsonable_encoder(exc.errors())
        msg = "; ".join(f"{'.'.join(str(x) for x in e.get('loc', ()))}: {e.get('msg')}" for e in detail)
        return JSONResponse({"error": msg or "Invalid request", "detail": detail}, status_code=422)

    app.add_exception_handler(RequestValidationError, invalid_body)
    for exc, status in ((FormatError, 400), (RuleError, 400), (ValueError, 400), (sqlite3.Error, 400),
                        (KeyError, 404), (PermissionError, 403), (TimeoutError, 408)):
        app.add_exception_handler(exc, _err(status))

    # ---------- health ----------
    @app.get("/api/health")
    def health():
        """Liveness. builtin: where the default rules come from (checkpoint = DiagnosticsView XMLs, starter,
        unreadable); version: the app's version; storage: problems writing the data folder (empty when all is well); incidents: times in the
        last 7 days the watchdog restarted a hung or crashed server (kind, time, back_at, requests running)."""
        # storage: problems writing the data folder (shown as a banner in the Library); empty when all is well
        # incidents: times the watchdog restarted a hung or crashed server (shown once as a pop-up in each browser)
        out = {"ok": True, "builtin": profiles().builtin_source(), "storage": storage.check(settings.data_dir),
               "incidents": watchdog.incidents(settings.data_dir), "version": _app_version()}
        if settings.dev_page:
            out["dev"] = True          # the hidden dev page is on (the menu shows its link)
        return out

    if settings.dev_page:
        @app.get("/api/dev/stats", include_in_schema=False)
        def dev_stats():
            """The dev page's numbers (CPV_DEV_PAGE=1 only)."""
            return devstats.current.snapshot() if devstats.current else Response(status_code=404)

        @app.post("/api/dev/beat", status_code=204, include_in_schema=False)
        def dev_beat(body: dict):
            """A browser tab's heartbeat: {tab: a random id the tab keeps}; counted, never stored or shown."""
            tab = str(body.get("tab", ""))
            if not (8 <= len(tab) <= 64) or not re.fullmatch(r"[A-Za-z0-9-]+", tab):
                raise ValueError("tab must be 8-64 letters, digits or dashes")
            if devstats.current:
                devstats.current.beat(tab)
            return Response(status_code=204)
    else:
        @app.api_route("/api/dev/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
        def dev_off(rest: str):
            """The dev page is off: its paths do not exist."""
            return JSONResponse({"error": "Not Found"}, status_code=404)

    @app.get("/api/usage")
    def usage():
        """Disk used by the library and the number of cpinfos."""
        return {"total_disk_bytes": lib().total_disk_bytes(), "entries": len(lib().list())}

    # ---------- library ----------
    @app.get("/api/entries")
    def list_entries(q: str = ""):
        """Every cpinfo in the library, newest first. q filters on nickname, case number, file name, host, version
        and note. status: indexing / ready / failed (browsable when ready); search_status: building /
        ready (search works when ready)."""
        return [asdict(e) for e in lib().list(q)]

    async def receive(request: Request) -> Path:
        """Stream a raw request body to a temp file under the data dir (size-limited); the caller removes it."""
        tmp_dir = settings.data_dir / "tmp"
        tmp = tmp_dir / uuid.uuid4().hex
        size = 0
        try:
            try:
                tmp_dir.mkdir(exist_ok=True)
                f = open(tmp, "wb")
            except PermissionError:
                raise PermissionError(storage.problem(tmp_dir, settings.data_dir)) from None
            with f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise FormatError(f"Upload too large (limit {settings.max_upload_bytes} bytes).")
                    f.write(chunk)
            if size == 0:
                raise FormatError("The upload is empty.")
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return tmp

    @app.post("/api/entries", status_code=201, openapi_extra={"requestBody": {"required": True, "content": {
        "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
        "description": "The file's bytes as the raw body (not multipart)"}})
    async def upload(request: Request, filename: str, nickname: str = "", case_number: str = "", note: str = ""):
        """Add a cpinfo: send the file's bytes as the raw body (Content-Type application/octet-stream) with filename
        in the query. Accepts .info, .cpinfo, .info.gz, .info.tar.gz and CPView databases; any other file (a tar, zip, gz, bz2 or xz archive, or a plain text
        file) becomes a log collection entry (kind collection). A log collection sent with a case_number that already
        has an entry joins that entry instead (as if added with POST .../attachments): the entry of the same host
        when the case has several, else its newest cpinfo; the answer is that entry, with "joined": true. An archive
        holding cpinfos (a bundle: fw1/<cpinfo>, fw1/<collector>, fw2/...) becomes one entry per cpinfo, each other
        member added to the cpinfo of its folder; the answer is the first entry with "bundle": true and "entries"
        (every new entry id). Answers at
        once with status indexing; poll GET /api/entries/{eid} until status is ready (browsing) and
        search_status is ready (search)."""
        started = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        try:
            tmp = await receive(request)
            size = tmp.stat().st_size
            try:
                e = await run_in_threadpool(lib().adopt, filename, tmp, nickname=nickname, case_number=case_number,
                                            note=note)
            finally:
                tmp.unlink(missing_ok=True)
        except Exception as ex:
            actions.failed("upload", "-", ex, type=actions.ext(filename), file=actions.name(filename))
            raise
        joined = e.uploaded_at < started
        actions.ok("upload", e.id, type=actions.ext(filename), bytes=size, joined="yes" if joined else None,
                   case="yes" if case_number.strip() else None, file=actions.name(filename))
        bundle = getattr(e, "bundle", None)
        if bundle:
            return {**asdict(e), "joined": False, "bundle": True, "entries": bundle}
        return {**asdict(e), "joined": joined}

    @app.post("/api/entries/{eid}/attachments", status_code=201, openapi_extra={"requestBody": {"required": True,
              "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
              "description": "The archive's bytes as the raw body (not multipart)"}})
    async def attach(eid: str, request: Request, filename: str, kind: str = "", host: str = "", reindex: bool = True):
        """Add a log collection to an entry (a cpinfo or a collection): raw body, filename in the query. Any tar,
        tar.gz, zip, gz or text file; the kind is detected (smecollect, api_data, da_logs, cpm_doctor, sho_debug,
        vsec_controller, else generic) or forced with kind, which then refuses an archive of another kind. Its text
        files become sections: SmartEventCollectLogs under /SmartEventCollectLogs/[<n>/]; files of the entry's own
        host at their real paths; another host's under /hosts/<host>/; an unknown host's under /sources/<n>/.
        Files the entry already has (byte-identical, or a log that is a run of lines of another copy) are listed
        in the source's manifest section instead of added twice. host overrides the detected host. reindex=false
        only stores it (the entry stays ready, unchanged): to add several, send all but the last that way. The entry
        re-indexes (status indexing until done) and lists it in attachments. 400 when the archive is unusable or
        not the forced kind, 409 while the entry is still indexing."""
        try:
            lib().get(eid)
            tmp = await receive(request)
            try:
                e = await run_in_threadpool(lib().attach, eid, filename, tmp, kind or None, host, reindex)
            finally:
                tmp.unlink(missing_ok=True)
        except Exception as ex:
            actions.failed("attach", eid, ex, type=actions.ext(filename), kind=kind, file=actions.name(filename))
            raise
        return asdict(e)

    @app.delete("/api/entries/{eid}/attachments/{n}")
    def detach(eid: str, n: int):
        """Remove attachment n (its n field in attachments) and re-index the entry without it (400 for 0: a collection entry's own upload)."""
        e = lib().detach(eid, n)
        actions.ok("detach", eid, source=n)
        return asdict(e)

    @app.post("/api/entries/{eid}/vs/{vsid}/detach")
    def detach_vs(eid: str, vsid: int):
        """Take VS vsid out of this VSX box entry: it becomes its own library entry (returned) and stays apart."""
        new = lib().detach_vs(eid, vsid)
        actions.ok("detach-vs", eid, vs=vsid, new=new.id)
        return asdict(new)

    @app.get("/api/entries/{eid}")
    def get_entry(eid: str):
        """One cpinfo's record: names, status and progress, facts (host, version, type...), extras, CPView databases,
        expiry."""
        return asdict(lib().get(eid))

    @app.patch("/api/entries/{eid}")
    def patch_entry(eid: str, body: EntryPatch):
        """Change nickname, case number, note or keep (pin). Only the fields sent change."""
        e = lib().update(eid, **body.model_dump(exclude_unset=True))
        return asdict(e)

    @app.get("/api/actions")
    def action_log(lines: int = 300):
        """The action log: the last lines (default 300) of actions.log in the data folder, one line per upload,
        attach, index, re-index, delete and retention pass, failures with their reason. debug: whether failures are
        verbose (file names, where the error was raised, tracebacks)."""
        return {"debug": actions.debug(), "lines": actions.tail(min(max(lines, 1), 5000)),
                "file": str((settings.data_dir / actions.FILE).resolve())}

    @app.put("/api/actions/debug")
    def action_debug(body: DebugSwitch):
        """Switch debug mode: failures in the action log carry the file name, where the error was raised and a
        traceback, and API error answers carry the traceback (field debug). Lasts across restarts."""
        return {"debug": actions.set_debug(body.on)}

    @app.get("/api/settings")
    def server_settings():
        """Server settings a client may need (retention days)."""
        return {"retention_days": settings.retention_days}

    @app.delete("/api/entries/{eid}", status_code=204)
    def delete_entry(eid: str):
        """Delete a cpinfo and everything built from it."""
        lib().delete(eid)
        actions.ok("delete", eid)
        return Response(status_code=204)

    @app.post("/api/entries/{eid}/reindex", status_code=202)
    def reindex(eid: str):
        """Rebuild a cpinfo's index from the stored original (after an upgrade changed the parser)."""
        lib().reindex(eid)
        actions.ok("reindex", eid)
        return asdict(lib().get(eid))

    @app.post("/api/entries/{eid}/full-index", status_code=202)
    def build_full_index(eid: str):
        """Build the optional full index for a cpinfo, in the background (full_status goes "building", then
        "ready"). It makes "contains" and regex searches read only the parts of the cpinfo that can match,
        closer to how DiagnosticsView searches, at the cost of more disk (a sixth to a quarter of the
        uncompressed cpinfo). 409 while the
        cpinfo is not ready."""
        return asdict(lib().build_full_index(eid))

    @app.delete("/api/entries/{eid}/full-index")
    def remove_full_index(eid: str):
        """Remove a cpinfo's full index and free its disk; searches use the normal index again. 409 while
        it is still being built."""
        return asdict(lib().remove_full_index(eid))

    @app.get("/api/entries/{eid}/original")
    def original(eid: str):
        """Download the original uploaded file."""
        e = lib().get(eid)
        return FileResponse(lib().original_path(eid), filename=e.filename)

    @app.get("/api/entries/{eid}/extras/{name:path}")
    def extra(eid: str, name: str):
        """Download a file that came with the upload (for example a CPView database inside a .tar.gz)."""
        cm = lib().open_extra(eid, name)
        f, size = cm.__enter__()                 # a wrong name answers 404 here, before the download starts

        def chunks():
            try:
                while b := f.read(1 << 20):
                    yield b
            finally:
                cm.__exit__(None, None, None)
        return StreamingResponse(chunks(), media_type="application/octet-stream",
                                 headers={**_attachment(Path(name).name), "Content-Length": str(size)})

    # ---------- browsing ----------
    def mirror_side(ref: str):
        """An "<entry id>:<section id>" side of the mirror view -> (index, section id, entry)."""
        eid, _, sid = ref.rpartition(":")
        if not eid or not sid.isdigit():
            raise ValueError("a and b must each be <entry id>:<section id>")
        e = lib().get(eid)
        idx = lib().index(eid)
        idx.section(int(sid))                    # 404 for an unknown section
        return idx, int(sid), e

    def mirror_text(ref: str) -> mirror.Text:
        idx, sid, e = mirror_side(ref)
        at = lib()._captured(e.facts)
        return mirror.Text(idx, sid, logs_history.tz_for(e.facts.get("Timezone", "")), at.date() if at else date.today())

    @app.get("/api/mirror/time")
    def mirror_time(a: str, b: str, line: int, offset: float = 0):
        """The line of log b at the time of line `line` of log a, whatever the two formats and machine time zones.
        a, b: <entry id>:<section id>; offset: seconds to add to a's clock. {time (a's, epoch seconds), line (b's);
        without: from | to when that side has no times}."""
        return mirror.follow(mirror_text(a), line, mirror_text(b), offset)

    @app.get("/api/mirror/diff")
    def mirror_diff(a: str, b: str, numbers: bool = True):
        """The differences between two sections (<entry id>:<section id>): {blocks: [[a from, a to, b from, b to]]},
        lines from 1, `to` not included. numbers=false ignores digits, so two machines' logs differ by their
        events and not by every clock and process id. too_big: true (and no blocks) over 200000 lines a side."""
        (ia, sa, _), (ib, sb, _) = mirror_side(a), mirror_side(b)
        na, nb = ia.section(sa).line_count, ib.section(sb).line_count
        if max(na, nb) > MAX_DIFF_LINES:
            return {"blocks": [], "too_big": True}
        la, lb = ia.lines(sa, 1, na), ib.lines(sb, 1, nb)
        if not numbers:
            la, lb = mirror.without_numbers(la), mirror.without_numbers(lb)
        return {"blocks": mirror.diff(la, lb), "too_big": False}

    @app.get("/api/entries/{eid}/case")
    def case(eid: str):
        """The entries with the same case number (spaces and case ignored), this one first: {case_number, entries:
        [{id, hostname, name, type, date, kind, status}]}; no entries when this one has no case number."""
        out = [{"id": e.id, "hostname": e.facts.get("Hostname", ""), "name": e.nickname or e.filename,
                "type": e.facts.get("Type", ""), "date": e.facts.get("Date", ""), "kind": e.kind, "status": e.status}
               for e in lib().case_entries(eid)]
        return {"case_number": lib().get(eid).case_number, "entries": out}

    @app.get("/api/entries/{eid}/tree")
    def tree(eid: str):
        """The section tree: sections and subsections in order, then embedded files under a Files folder by path.
        Nodes with an id are sections (id is the sid for other calls); folders have id null."""
        return lib().index(eid).tree()

    @app.get("/api/entries/{eid}/sections/{sid}/lines")
    def lines(eid: str, sid: int, start: int = 1, count: int = 2000):
        """Lines of a section, 1-based: start and count (at most 5000 per request); total is the section's line
        count."""
        if count > MAX_LINES:
            raise ValueError(f"count is limited to {MAX_LINES} lines per request")
        idx = lib().index(eid)
        s = idx.section(sid)
        return {"start": start, "total": s.line_count, "lines": idx.lines(sid, start, count)}

    @app.get("/api/entries/{eid}/sections/{sid}")
    def section_info(eid: str, sid: int, profile: str = DEFAULT):
        """A section's record (name, kind, line count, uue = embedded binary) with the viewer the profile picks, the
        viewers available and the table rule that applies."""
        idx = lib().index(eid)
        s = idx.section(sid)
        rs = ruleset(profile)
        return {**asdict(s), "viewer": viewers.default_for(s, rs.viewers, rs.tables),
                "viewers": viewers.available_for(s, rs.tables),
                "table_rule": asdict(r) if (r := tables.rule_for(s.name, rs.tables, categories_mod.name_index(idx))) else None}

    @app.get("/api/entries/{eid}/sections/{sid}/viewer")
    def viewer(eid: str, sid: int, profile: str = DEFAULT):
        """The viewer the profile picks for a section: Text Viewer, Table Viewer or Sqlite Viewer."""
        s = lib().index(eid).section(sid)
        rs = ruleset(profile)
        return {"viewer": viewers.default_for(s, rs.viewers, rs.tables)}

    @app.get("/api/entries/{eid}/sections/{sid}/export")
    def export(eid: str, sid: int):
        """Download a section's text."""
        idx = lib().index(eid)
        name = idx.section(sid).name.strip("/").replace("/", "_") or f"section-{sid}"
        return PlainTextResponse(idx.text(sid), headers=_attachment(name + ".txt"))

    @app.post("/api/entries/{eid}/sections/{sid}/export", openapi_extra={"requestBody": {"required": True, "content": {
        "text/plain": {"schema": {"type": "string"}}}, "description": "The edited text, returned as a download"}})
    async def export_edited(eid: str, sid: int, request: Request):
        """Send text back as a download named after the section (the page's Save edited copy)."""
        idx = lib().index(eid)
        name = idx.section(sid).name.strip("/").replace("/", "_") or f"section-{sid}"
        body = (await request.body()).decode("utf-8", "replace")
        return PlainTextResponse(body, headers=_attachment(name + ".edited.txt"))

    RENDER_CSP = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; default-src 'none'; "
                  "img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:")

    @app.get("/api/entries/{eid}/sections/{sid}/render", response_class=HTMLResponse)
    def render_html(eid: str, sid: int):
        """An HTML section (a cpm_doctor report, say) as a page, for a sandboxed frame: its own inline script and
        styles run, nothing is loaded from elsewhere, and the sandbox (no same-origin) keeps it away from the
        viewer's storage and API. Links open in a new tab. 404 for a section that is not a .html / .htm file."""
        idx = lib().index(eid)
        s = idx.section(sid)
        if not re.search(r"\.html?$", logs_history.SRC.sub("", s.name), re.I):
            raise HTTPException(404, "Only an .html section can be rendered")
        text = "\n".join(logs_history.strip_banner(logs_history._lines(idx, s)))
        m = re.search(r"<head[^>]*>", text, re.I)
        base = '<base target="_blank">'
        text = text[:m.end()] + base + text[m.end():] if m else base + text
        return HTMLResponse(text, headers={"Content-Security-Policy": RENDER_CSP, "X-Content-Type-Options": "nosniff",
                                           "Referrer-Policy": "no-referrer"})

    @app.get("/api/entries/{eid}/sections/{sid}/download")
    def download_embedded(eid: str, sid: int):
        """Download an embedded (uuencoded) file, decoded, for example a SQLite database."""
        p = sqlite_view.extract_embedded(lib(), eid, sid)
        return FileResponse(p, filename=sqlite_view.embedded_name(lib(), eid, sid))

    def section_list(spec: str) -> list[int]:
        """"4,7,10-250": ids and inclusive ranges (a long scope stays short enough for the request line)."""
        ids: list[int] = []
        for part in (x.strip() for x in spec.split(",")):
            if not part:
                continue
            lo, sep, hi = part.partition("-")
            if not sep:
                ids.append(int(part))
                continue
            if int(hi) < int(lo):
                raise ValueError(f"Section range {part!r} runs backwards")
            ids.extend(range(int(lo), int(hi) + 1))
        return ids

    def search_entry(eid: str, q: str, mode: str, category: str | None, profile: str, section: int | None,
                     sections: str | None, limit: int, deadline: float | None) -> dict:
        """One cpinfo's search, shared by the per-cpinfo and the all-cpinfos endpoints."""
        if mode not in SEARCH_MODES:
            raise ValueError("mode must be 'word', 'contains' or 'regex'")
        idx = lib().index(eid)
        scope = None
        if sections is not None:
            scope = section_list(sections)
        elif section is not None:
            scope = [section]
        elif category:
            cats = {c.name: c for c in ruleset(profile).categories}
            if category not in cats:
                raise KeyError(f"No category named {category!r} in profile {profile!r}")
            scope = categories_mod.resolve(cats[category], idx)
        limit = max(1, min(limit, 5000))
        t0 = time.monotonic()
        try:
            hits = idx.search(q, mode=mode, section_ids=scope, limit=limit, deadline=deadline)
            devstats.search(time.monotonic() - t0)
        except TimeoutError:
            devstats.search(time.monotonic() - t0, cut=True)
            raise
        except SearchNotReady:
            e = lib().get(eid)
            raise NotReady(f"The search index is still being built ({round(e.search_progress * 100)}%). "
                           "Browsing works already; search will be ready shortly.") from None
        secs = idx.sections()
        return {"hits": [{**asdict(h), "section": secs[h.section_id].name} for h in hits],
                "truncated": len(hits) >= limit}

    def deadline_for(mode: str) -> float | None:
        return time.monotonic() + REGEX_SEARCH_S if mode == "regex" else None

    @app.get("/api/entries/{eid}/search")
    def search(eid: str, q: str, mode: str = "word", category: str | None = None, profile: str = DEFAULT,
               section: int | None = None, sections: str | None = None, limit: int = 500):
        """Search one cpinfo's text. mode: word (whole words), contains (any text, case-insensitive) or regex
        (Python regular expression per line, case-sensitive unless it starts with (?i)). Scope with section,
        sections (comma-separated ids and a-b ranges, e.g. 4,10-250) or category (a category name in the profile). Snippets wrap each match in
        \\x02 ... \\x03."""
        return search_entry(eid, q, mode, category, profile, section, sections, limit, deadline_for(mode))

    @app.get("/api/search")
    def search_all(q: str, mode: str = "word", entries: str | None = None, category: str | None = None,
                   profile: str = DEFAULT, limit: int = 200):
        """Search several cpinfos at once: entries is a comma-separated list of ids (default: every cpinfo in the
        library). limit is per cpinfo. A cpinfo that cannot be searched (still indexing, a CPView database on its
        own, no such category) gets an error instead of hits; the others still answer."""
        if mode not in SEARCH_MODES:
            raise ValueError("mode must be 'word', 'contains' or 'regex'")
        if entries is not None:
            ids = [x.strip() for x in entries.split(",") if x.strip()]
            pick = [lib().get(i) for i in ids]   # 404 for an unknown id
        else:
            pick = [e for e in lib().list() if e.kind != "cpview"]
        deadline = deadline_for(mode)
        out = []
        for e in pick:
            head = {"entry": e.id, "nickname": e.nickname, "case_number": e.case_number, "filename": e.filename}
            try:
                if e.kind == "cpview":
                    raise ValueError("a CPView database on its own has no text to search")
                out.append({**head, **search_entry(e.id, q, mode, category, profile, None, None, limit, deadline)})
            except TimeoutError:
                raise
            except (NotReady, KeyError, ValueError) as err:
                out.append({**head, "hits": [], "truncated": False, "error": str(err).strip("'\"")})
        return {"results": out}

    @app.get("/api/entries/{eid}/general-info")
    def general(eid: str, profile: str = DEFAULT, include_hidden: bool = False):
        """General info for the cpinfo: the profile's rules evaluated (host, version, machine type and more), grouped
        by tab, as [label, value] rows. Lines the profile hides are left out; with include_hidden=true every line
        is listed as [label, value, hidden]."""
        if include_hidden:
            return general_info.evaluate_all(ruleset(profile).info, lib().index(eid))
        return general_info.evaluate(ruleset(profile).info, lib().index(eid))

    @app.get("/api/entries/{eid}/categories")
    def cats(eid: str, profile: str = DEFAULT):
        """Every category in the profile with the section ids it holds in this cpinfo."""
        idx = lib().index(eid)
        return {c.name: categories_mod.resolve(c, idx) for c in ruleset(profile).categories}

    @app.post("/api/entries/{eid}/categories/preview")
    def preview(eid: str, cat: Category):
        """Try a category on a cpinfo without saving it: which sections it picks (ids, why: how each was picked)
        and which its exclude list leaves out. A member with regex: true is a Python regular expression on
        section names. An invalid rule or regex is a 400 naming the problem."""
        validate(Ruleset(categories=[cat]))
        idx = lib().index(eid)
        why = categories_mod.explain(cat, idx)
        ex = categories_mod.excluded(cat, idx)
        secs = idx.sections()
        return {"ids": sorted(why), "why": {str(k): v for k, v in why.items()},
                "names": {str(k): secs[k].name for k in why},
                "excluded": [{"id": k, "name": secs[k].name, "why": v} for k, v in ex.items()]}

    @app.get("/api/entries/{eid}/sections/{sid}/table")
    def table(eid: str, sid: int, profile: str = DEFAULT, preview_rule: str | None = None):
        """A section rendered as table blocks by its table rule (or a detected layout). preview_rule: a table rule as
        JSON to try instead."""
        idx = lib().index(eid)
        s = idx.section(sid)
        rule = tables.rule_for(s.name, ruleset(profile).tables, categories_mod.name_index(idx))
        if preview_rule:
            import json
            rule = from_dict({"tables": [json.loads(preview_rule)]}).tables[0]
        blocks = tables.render(idx.text(sid).split("\n"), rule)
        return {"rule": asdict(rule) if rule else None, "blocks": [asdict(b) for b in blocks]}

    @app.get("/api/entries/{eid}/sections/{sid}/sqlite/structure")
    def sq_structure(eid: str, sid: int):
        """Tables, views, indices and triggers of an embedded SQLite database section."""
        return sqlite_view.structure(sqlite_view.extract_embedded(lib(), eid, sid))

    @app.post("/api/entries/{eid}/sections/{sid}/sqlite/query")
    def sq_query(eid: str, sid: int, body: SqlQuery):
        """Run a read-only SQL query on an embedded SQLite database section."""
        p = sqlite_view.extract_embedded(lib(), eid, sid)
        return sqlite_view.query(p, body.sql, limit=max(1, min(body.limit, 1000)))

    # ---------- profiles ----------
    @app.get("/api/profiles")
    def list_profiles():
        """Profiles: global (shared, default for the page), default (built-in, read-only) and personal ones, with
        version counts."""
        return profiles().list()

    @app.post("/api/profiles", status_code=201)
    def create_profile(body: NewProfile):
        """Make a personal profile, optionally as a copy of another one (copy_from: global or any personal profile;
        default starts empty). Later changes to either profile do not affect the other."""
        profiles().create(body.name, copy_from=body.copy_from)
        return {"name": body.name}

    @app.get("/api/profiles/{name}")
    def get_profile(name: str):
        """A profile: overrides (what it stores), effective (built-in rules plus overrides: what applies), version
        (pass as base_version when saving), readonly."""
        return {"name": name, "readonly": profiles().readonly(name), "shared": name == "global",
                "version": profiles().version(name) if name != DEFAULT else 0,
                "global_dir": str(profiles().settings.global_dir) if name == "global" else None,
                "overrides": to_dict(profiles().overrides(name)),
                "effective": to_dict(profiles().get(name))}

    @app.put("/api/profiles/{name}")
    def save_profile(name: str, overrides: Ruleset, base_version: int | None = None):
        """Replace all of a profile's overrides (the `overrides` of GET /api/profiles/{name}). Every save is a
        new version in the history. To change one category use the categories endpoints instead."""
        v = profiles().save(name, overrides, base_version)
        return {"name": name, "version": v}

    @app.patch("/api/profiles/{name}")
    def rename_profile(name: str, body: ProfileRename):
        """Rename a personal profile (its history moves with it)."""
        profiles().rename(name, body.name)
        return {"name": body.name}

    @app.get("/api/profiles/{name}/categories/{category:path}")
    def get_category(name: str, category: str):
        """One category in a profile: `effective` is what applies (built-in plus override), `override` is what
        the profile itself stores (null: the built-in category as is)."""
        eff = next((c for c in profiles().get(name).categories if c.name == category), None)
        ov = next((c for c in profiles().overrides(name).categories if c.name == category), None)
        if eff is None and ov is None:
            raise KeyError(f"No category named {category!r} in profile {name!r}")
        return {"profile": name, "version": profiles().version(name) if name != DEFAULT else 0,
                "effective": asdict(eff) if eff else None, "override": asdict(ov) if ov else None}

    @app.put("/api/profiles/{name}/categories/{category:path}")
    def put_category(name: str, category: str, cat: Category, base_version: int | None = None):
        """Create or change one category override. The path names the category being saved; a different
        `name` in the body renames it. replace: true replaces a built-in category of that name (false adds to
        it), hidden: true hides it. Returns the profile's new version."""
        v = profiles().put_category(name, cat, replaces=category, base_version=base_version)
        return {"profile": name, "category": cat.name, "version": v}

    @app.delete("/api/profiles/{name}/categories/{category:path}")
    def delete_category(name: str, category: str, base_version: int | None = None):
        """Remove a category override (a built-in category of the same name shows as built in again; to hide a
        built-in one, PUT it with hidden: true). Returns the profile's new version."""
        return {"profile": name, "version": profiles().delete_category(name, category, base_version)}

    @app.delete("/api/profiles/{name}", status_code=204)
    def delete_profile(name: str):
        """Delete a personal profile and its history (default and global cannot be deleted)."""
        profiles().delete(name)
        return Response(status_code=204)

    @app.get("/api/profiles/{name}/cpview/{section:path}")
    def get_cpview_section(name: str, section: str):
        """One user-defined CPView section of a profile: a named set of charts (series)."""
        sec = next((c for c in profiles().overrides(name).cpview if c.name == section), None)
        if sec is None:
            raise KeyError(f"No user-defined CPView section named {section!r} in profile {name!r}")
        return {"profile": name, "version": profiles().version(name) if name != DEFAULT else 0, "section": asdict(sec)}

    @app.put("/api/profiles/{name}/cpview/{section:path}")
    def put_cpview_section(name: str, section: str, body: CpvCategory, base_version: int | None = None):
        """Create or change a user-defined CPView section: a name and its charts. Each series is a table and a
        y column (x is Timestamp), optionally split per identifier column (per core, per interface). The path
        names the section being saved; a different name in the body renames it. Predefined section names are
        refused. A series whose table or columns a CPView database lacks is skipped for that database."""
        v = profiles().put_cpview_section(name, body, replaces=section, base_version=base_version)
        return {"profile": name, "section": body.name, "version": v}

    @app.delete("/api/profiles/{name}/cpview/{section:path}")
    def delete_cpview_section(name: str, section: str, base_version: int | None = None):
        """Remove a user-defined CPView section. Returns the profile's new version."""
        return {"profile": name, "version": profiles().delete_cpview_section(name, section, base_version)}

    @app.post("/api/profiles/{name}/cpview-starter")
    def restore_cpview_starter(name: str, base_version: int | None = None):
        """Add back the starter CPView sections that ship with cpinfo-viewer and are missing from the profile (by
        name; sections it still has are left as they are). restored: the names added (empty when none were
        missing)."""
        restored, v = profiles().restore_starter_cpview(name, base_version)
        return {"profile": name, "restored": restored, "version": v}

    @app.put("/api/profiles/{name}/general-info/hidden")
    def set_info_hidden(name: str, body: InfoVisibility, base_version: int | None = None):
        """Hide or show one General info line in a profile. Showing a line again removes an override that only
        hid a built-in line. Returns the profile's new version."""
        v = profiles().set_info_hidden(name, body.tab, body.label, body.hidden, base_version)
        return {"profile": name, "tab": body.tab, "label": body.label, "hidden": body.hidden, "version": v}

    @app.get("/api/profiles/{name}/history")
    def history(name: str):
        """Saved versions of a profile, newest first."""
        return profiles().history(name)

    @app.post("/api/profiles/{name}/restore/{version}")
    def restore(name: str, version: int):
        """Make an old version the current one (saved as a new version)."""
        return {"name": name, "version": profiles().restore(name, version)}

    @app.post("/api/profiles/{name}/import")
    def import_profile(name: str, body: XmlFiles):
        """Replace a profile's overrides with DiagnosticsView .user.xml files."""
        return {"name": name, "version": profiles().import_xml(name, body.files)}

    @app.get("/api/profiles/{name}/export")
    def export_profile(name: str):
        """Download a profile's overrides as DiagnosticsView .user.xml files in a zip."""
        return Response(profiles().export_xml(name), media_type="application/zip",
                        headers=_attachment(f"{name}.user-xml.zip"))

    # ---------- CPView history ----------
    def cpv_db(eid: str, source: str | None):
        e = lib().get(eid)
        if not e.cpview:
            return None, None
        src = source or e.cpview[0]
        if src not in e.cpview:
            raise KeyError(f"No CPView database {src!r} in this entry")
        return src, lib().cpview_db(eid, src)

    @app.get("/api/entries/{eid}/cpview")
    def cpv_overview(eid: str, source: str | None = None, profile: str = DEFAULT):
        """CPView history of a cpinfo: its databases (sources), the time range, sample count and the profile's chart
        sections resolved for this database (only series whose table has data). zone: the machine's time zone
        and where it was read ({zone, from}), null when the cpinfo does not say. user: true marks a user-defined
        section (from the profile), false a predefined one. starter_missing: starter sections (shipped with
        cpinfo-viewer) the profile lacks, which POST /api/profiles/{name}/cpview-starter adds back. sources is
        empty when there is none."""
        src, db = cpv_db(eid, source)
        if db is None:
            return {"sources": []}
        sch = cpview.schema(db)
        builtin = {c.name for c in profiles().builtin().cpview}
        e = lib().get(eid)
        zone = ({"zone": e.facts["Timezone"], "from": e.facts.get("Timezone from", "")}
                if e.facts.get("Timezone") else None)
        return {"sources": e.cpview, "source": src, "range": sch["range"], "samples": sch["samples"], "zone": zone,
                "presets": [{**p, "user": p["name"] not in builtin} for p in cpview.presets(db, ruleset(profile).cpview)],
                "starter_missing": profiles().missing_starter_cpview(profile)}

    @app.get("/api/entries/{eid}/perf-summary")
    def perf_summary(eid: str):
        """The Performance tab: rows {group, label, value, status: ok|info|warn|bad, source} read from the machine's
        command output (source: the section id to open), and checks: the results of the health check and
        cpm_doctor runs in the upload {tool, test, result: error|warning|info|ok|skipped, summary, fix, details,
        sk, group, source}, errors first. Rows whose source is not in the upload are left out."""
        return perf.summary(lib().index(eid), lib().get(eid).facts)

    @app.get("/api/entries/{eid}/cloudguard")
    def cloudguard_report(eid: str):
        """The CloudGuard Controller report: {available, controller: {status, counts, starts}, datacenters: [{name,
        type, url, status, since, health: ok|bad|unknown, imported, updates, failures, first_failure, last_failure,
        last_success, failing_since, recovered_after, reasons, errors, timeline: [[time, ok|fail, text]]}],
        gateways, sources: {cpstat, proxy}} read from cpstat vsec and cloud_proxy.elg (times are machine local)."""
        dg, building = cg_digest(eid)
        if building:
            return {"available": False, "building": building}
        r = cloudguard.report(perf.Finder.from_index(lib().index(eid)), dg)      # without a digest: cpstat vsec alone
        return {"available": r is not None, **(r or {})}

    cg_lock = threading.Lock()
    cg_builds: dict[str, dict] = {}            # entries whose digest is being built on first open

    def cg_digest(eid: str):
        """(the entry's CloudGuard digest or None, the build under way or None). An entry indexed before digests
        existed builds its own the first time it is asked, in the background: the caller shows the estimate."""
        d, idx = lib().entry_dir(eid), lib().index(eid)
        with cg_lock:
            b = cg_builds.get(eid)
            if b is None:
                p = cgdigest.plan(d, idx)
                if not p["needed"]:
                    return p["digest"], None
                log = settings.data_dir / cgdigest.BUILD_LOG
                b = cg_builds[eid] = {"bytes": p["bytes"], "files": p["files"], "progress": 0.0, "t0": time.monotonic(),
                                      "estimate_s": cgdigest.estimate(log, p["bytes"]),
                                      "started": time.strftime("%Y-%m-%d %H:%M:%S")}

                def run():
                    try:
                        cgdigest.ensure(d, idx, lambda f: b.update(progress=f), log=log, trigger="open")
                    except Exception as ex:   # noqa: BLE001 - shown on the page, the next open tries again
                        b["error"] = str(ex)
                        actions.failed("cloudguard", eid, ex)
                    finally:
                        b["done"] = True
                threading.Thread(target=run, name=f"cg-digest-{eid}", daemon=True).start()
            if b.get("done"):
                cg_builds.pop(eid, None)
                if b.get("error"):
                    raise RuntimeError(f"Reading the CloudGuard log failed: {b['error']}")
                return cgdigest.plan(d, idx)["digest"], None
        el = time.monotonic() - b["t0"]
        f = b["progress"]
        left = el * (1 - f) / f if f > 0.05 else max(b["estimate_s"] - el, 0)
        return None, {"bytes": b["bytes"], "files": b["files"], "progress": round(f, 3), "started": b["started"],
                      "estimate_s": b["estimate_s"], "estimate": cgdigest.about(b["estimate_s"]),
                      "remaining": cgdigest.about(left)}

    @app.get("/api/entries/{eid}/cloudguard/available")
    def cloudguard_available(eid: str):
        """Whether to offer the CloudGuard tab: {available, first_read}. Cheap: a big log that was never read is not
        read here (available, first_read true: opening the tab reads it); the built-in Online Services object alone
        does not count."""
        d, idx = lib().entry_dir(eid), lib().index(eid)
        with cg_lock:
            if eid in cg_builds:
                return {"available": True, "first_read": True}
            p = cgdigest.plan(d, idx)
            if p["needed"] and p["bytes"] > cgdigest.SMALL:
                return {"available": True, "first_read": True}
            dg = cgdigest.ensure(d, idx, log=settings.data_dir / cgdigest.BUILD_LOG, trigger="open") if p["needed"] else p["digest"]
        if dg is None:
            r = cloudguard.report(perf.Finder.from_index(idx))      # cpstat vsec alone
            return {"available": bool(r and r["datacenters"]), "first_read": False}
        return {"available": cloudguard.in_use(perf.Finder.from_index(idx), dg), "first_read": False}

    @app.get("/api/entries/{eid}/cloudguard/objects")
    def cloudguard_objects(eid: str):
        """CloudGuard data center objects: {available, objects: [{key, kind: datacenter | imported | query |
        application, name, uid, type, datacenter, cloud_id, ips, props, ids: [{label, value}] (UIDs, feed IDs, AWS,
        Azure, GCP and vCenter IDs), log_ids: [{label, value, count, first, last, how: named | thread}] (identifiers
        only the log mentions), log_ids_more, children, source, appearances, errors, warnings, first_seen, last_seen,
        last_problem, error_types: [{text, problem, count, first, last}]}], counts, sources}, from cmsDump.C,
        cloudShadowObjectsDump.C, DataCenterQueryObjectsDump.C, CloudApplication.C and every cloud_proxy.elg
        rotation. Secrets (passwords, keys, tokens) are never returned. While the log is read the first time:
        {available: false, building: {bytes, files, progress, started, estimate_s, estimate, remaining}}."""
        dg, building = cg_digest(eid)
        if building:
            return {"available": False, "building": building}
        r = cgobjects.objects(None, dg) if dg is not None else None
        return {"available": r is not None, **(r or {})}

    @app.get("/api/entries/{eid}/cloudguard/log")
    def cloudguard_log(eid: str, object: str, problem: str | None = None, type: str | None = None,
                       how: str | None = None, q: str | None = None, limit: int = 2000):
        """One object's lines in cloud_proxy.elg, oldest first: the newest `limit` (at most 5000) matching problem
        (error | warning | problems), type (an error type), how (named | thread) and q (text, any case). {key, name,
        kind, total, lines: [{time, level, logger, thread, text, detail (its trace), problem: error | warning | null,
        type, how: named | thread (its data center's scanner thread), sid, line (from 1 in the section)}]}. Every
        problem line is kept; of the others, the newest 20000."""
        dg, _ = cg_digest(eid)
        r = cgobjects.log(cgdigest.IndexSrc(lib().index(eid)), object, dg, problem, type, how, q,
                          max(1, min(limit, 5000))) if dg is not None else None
        if r is None:
            raise KeyError(f"No CloudGuard object {object!r} in this entry")
        return r

    @app.get("/api/entries/{eid}/cpview/schema")
    def cpv_schema(eid: str, source: str | None = None):
        """Tables and columns of a CPView history database, with the time range."""
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        return cpview.schema(db)

    @app.get("/api/entries/{eid}/cpview/series")
    def cpv_series(eid: str, table: str, y: str, x: str = "Timestamp", identifier: str | None = None,
                   start: int | None = None, end: int | None = None, points: int = 2000, source: str | None = None,
                   changes_only: bool = True):
        """Points for one chart: column y of table over x (Timestamp), split per identifier column when given (per
        core, per interface), between start and end (Unix seconds), thinned to about points. A text column keeps
        only its changes unless changes_only=false (marker charts, where every repeat is an event)."""
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        return cpview.series(db, table, y, x=x, identifier=identifier or None, start=start, end=end,
                             points=max(50, min(points, 10000)), changes_only=changes_only)

    cpv_conf_cache: dict = {}

    def cpv_conf(eid: str):
        """The entry's own cpview_conf.xml, parsed (None when the entry has none or no index)."""
        idx = lib().entry_dir(eid) / "index.db"
        key = (eid, idx.stat().st_mtime if idx.exists() else None)
        if key not in cpv_conf_cache:
            conf = None
            try:
                got = perf.Finder.from_index(lib().index(eid)).find("cpview_conf")
            except (NotReady, KeyError, OSError):
                got = None
            if got:
                text = "\n".join(got[1])
                start = min((i for i in (text.find("<?xml"), text.find("<CPViewConfig")) if i >= 0), default=-1)
                if start >= 0:
                    try:
                        conf = cpvlayout.parse(text[start:])
                    except Exception:            # a damaged file: fall back to the tables
                        conf = None
            cpv_conf_cache[key] = conf
        return cpv_conf_cache[key]

    @app.get("/api/entries/{eid}/cpview/screens")
    def cpv_screens(eid: str, source: str | None = None):
        """CPView's menu as the machine shows it: from the entry's cpview_conf.xml ("from": "cpview_conf.xml"),
        pruned by machine type (flags) and the database; menus are [{name, children}] and [{name, view}]. Without
        the file ("from": "tables") every table is a screen, under menus named by the table's first word."""
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        conf = cpv_conf(eid)
        if conf is None or _src == logs_history.DB_NAME:     # the logs history has no CPView screens
            return {"from": "tables", "flags": [], **cpvlayout.generic_layout(db)}
        fl = cpvlayout.machine_flags(cpvlayout.flags(lib().get(eid).facts), db)
        return {"from": "cpview_conf.xml", "flags": sorted(fl), **cpvlayout.layout(conf, db, fl)}

    @app.get("/api/entries/{eid}/cpview/screen")
    def cpv_screen(eid: str, view: str, t: int, source: str | None = None):
        """One CPView screen at moment t (Unix seconds): {at, prev, next, blocks: [{heading, items}]}; items are
        {kind: stat, name, value, hot[, epoch]} or {kind: table, columns, rows: [[{text, hot[, epoch]}]]}; epoch marks a
        time for the browser to show in its zone. view is a key from cpview/screens."""
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        if view.startswith("table:"):
            return cpvlayout.generic_screen(db, view, t)
        conf = cpv_conf(eid)
        if conf is None:
            raise KeyError("This entry has no cpview_conf.xml")
        fl = cpvlayout.machine_flags(cpvlayout.flags(lib().get(eid).facts), db)
        return cpvlayout.screen(conf, db, view, t, fl)

    @app.get("/api/entries/{eid}/cpview/moment")
    def cpv_moment(eid: str, tables: str, t: int, source: str | None = None):
        """The console view: every column of each table (comma separated) at one moment: at is the last sample at
        or before t (Unix seconds; the first one when t is earlier), prev and next the samples around it, and each
        table's rows from its own last sample at or before at, enum values resolved."""
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        return cpview.moment(db, [x for x in tables.split(",") if x][:40], t)

    # ---------- objects & policy (from objects_5_0.C / rulebases_5_0.fws) ----------
    policy_cache: dict[str, policy.Model] = {}
    parse_cache: dict[str, policy.Node] = {}      # one parse of a C file per cpinfo, shared by /policy and /topology
    PARSE_CACHE_MAX = 8

    def parsed_c(eid: str, sid: int) -> policy.Node:
        e = lib().get(eid)
        key = f"{eid}:{e.uploaded_at}:{e.search_status}:{sid}"
        if key in parse_cache:
            parse_cache[key] = parse_cache.pop(key)          # most recently used last
            return parse_cache[key]
        node = policy.parse_c(lib().index(eid).text(sid))
        for k in [k for k in parse_cache if k.startswith(eid + ":") and not k.startswith(key.rsplit(":", 1)[0] + ":")]:
            del parse_cache[k]                               # an older build of this cpinfo
        parse_cache[key] = node
        while len(parse_cache) > PARSE_CACHE_MAX:
            del parse_cache[next(iter(parse_cache))]
        return node
    OBJ_RX = re.compile(r"/conf/objects(_5_0)?\.C$")
    RB_RX = re.compile(r"/conf/rulebases_5_0\.fws$")

    def policy_model(eid: str) -> policy.Model | None:
        e = lib().get(eid)
        key = f"{eid}:{e.uploaded_at}:{e.search_status}"
        if key in policy_cache:
            return policy_cache[key]
        idx = lib().index(eid)
        # prefer the management database (objects_5_0.C) over a gateway's compiled objects.C
        cands = [s for s in idx.sections() if s.kind == "file" and OBJ_RX.search(s.name)]
        objs = min(cands, key=lambda s: (not s.name.endswith("/objects_5_0.C"), s.id), default=None)
        if objs is None:
            return None
        rb = next((s for s in idx.sections() if s.kind == "file" and RB_RX.search(s.name)), None)
        model = policy.Model(parsed_c(eid, objs.id), parsed_c(eid, rb.id) if rb else None)
        model.files = [objs.name] + ([rb.name] if rb else [])
        for k in [k for k in policy_cache if k.startswith(eid + ":")]:
            del policy_cache[k]
        policy_cache[key] = model
        return model

    def need_policy(eid: str) -> policy.Model:
        m = policy_model(eid)
        if m is None:
            raise KeyError("This cpinfo has no objects_5_0.C")
        return m

    @app.get("/api/entries/{eid}/policy")
    def policy_overview(eid: str):
        """Objects and legacy policy from objects_5_0.C / rulebases_5_0.fws: object tables with counts, rulebases and
        the number of duplicate IP addresses. available false when the cpinfo has none."""
        m = policy_model(eid)
        if m is None:
            return {"available": False}
        return {"available": True, "files": m.files,
                "tables": [{"name": k, "count": v} for k, v in m.table_counts().items()],
                "rulebases": m.rulebases(), "duplicates": len(m.duplicates())}

    @app.get("/api/entries/{eid}/policy/objects")
    def policy_objects(eid: str, table: str, q: str = ""):
        """Objects of one table (network_objects, services...), filtered by q."""
        return need_policy(eid).objects(table, q)

    @app.get("/api/entries/{eid}/policy/object")
    def policy_object(eid: str, table: str, name: str):
        """One object: attributes, members, and what it uses and what uses it."""
        return need_policy(eid).object(table, name)

    @app.get("/api/entries/{eid}/policy/duplicates")
    def policy_duplicates(eid: str):
        """Objects that share an IP address."""
        return need_policy(eid).duplicates()

    @app.get("/api/entries/{eid}/policy/rulebase")
    def policy_rulebase(eid: str, name: str):
        """The rules of one legacy rulebase."""
        return need_policy(eid).rulebase(name)

    # ---------- topology map (from objects files, registry, masters, cphaprob) ----------
    topology_cache: dict[str, dict | None] = {}

    def topology_for(eid: str, domain: str | None) -> dict | None:
        """One map, cached per cpinfo, index state and domain."""
        e = lib().get(eid)
        key = f"{eid}:{e.uploaded_at}:{e.search_status}:{e.status}:{domain or ''}"
        if key not in topology_cache:
            idx = lib().index(eid)
            by_name = {}
            for s in idx.sections():
                if s.kind == "file" or s.name:
                    by_name.setdefault(s.name, s.id)
            names = topology.sources.scope(list(by_name), domain)
            src = topology.sources.Sources(names, lambda n: idx.text(by_name[n]),
                                           parse=lambda n: parsed_c(eid, by_name[n]))
            stale = [k for k in topology_cache if k.startswith(eid + ":") and not k.startswith(key.rsplit(":", 1)[0] + ":")]
            for k in stale:
                del topology_cache[k]
            slots = {}
            if domain:                   # another domain's slots say where this domain's virtual devices live
                for n in by_name:
                    if re.search(topology.sources.KINDS[0][1], n) and f"/customers/{domain}/" not in n \
                            and not n.startswith(topology.sources.SME_ROOT):
                        slots.update(topology.model.slots_of(parsed_c(eid, by_name[n])))
            topology_cache[key] = topology.build(src, e.facts.get("Hostname") or None, domain=domain, slots=slots)
        return topology_cache[key]

    @app.get("/api/entries/{eid}/topology")
    def topology_map(eid: str, domain: str | None = None):
        """The Check Point machines this cpinfo knows and how they connect: kind (management, gateway, log_server,
        mds, domain), nodes with roles, tier, SIC names and findings, edges (policy, logs, alerts, backup_logs,
        managed_by, hosted_on, opsec_host), and the files used. available false when the cpinfo has nothing to
        draw. An MDS cpinfo that holds domain files (the MDS collection script, or cpinfo -c) also lists domains
        [{name, collected}]; domain=<server> draws that domain's map, and on the MDS map each domain node has
        collected and, when collected, summary {gateways, clusters, findings}. 404 for a domain with no files."""
        idx = lib().index(eid)
        collected = topology.sources.domains([s.name for s in idx.sections() if s.kind == "file"])
        if domain is not None and domain not in collected:
            raise KeyError(f"No files of domain {domain!r} in this cpinfo")
        data = topology_for(eid, domain)
        if not data:
            return {"available": False}
        if data.get("kind") == "vsx":                 # which devices have their own capture in this entry
            parts = {a["vsid"] for a in lib().get(eid).attachments if a.get("kind") == "vs"}
            return {**data, "nodes": [{**n, "collected": n["collected"] or n["vsid"] in parts} for n in data["nodes"]]}
        if not collected:
            return data
        data = dict(data)
        mds = data if domain is None else topology_for(eid, None)
        listed = [n["id"] for n in (mds or {}).get("nodes", []) if n["roles"][0] in ("domain_server", "domain_log_server")]
        data["domains"] = [{"name": d, "collected": d in collected} for d in dict.fromkeys(listed + collected)]
        if domain is None:
            nodes = []
            for n in data["nodes"]:
                if n["roles"][0] in ("domain_server", "domain_log_server"):
                    n = {**n, "collected": n["id"] in collected}
                    sub = topology_for(eid, n["id"]) if n["collected"] else None
                    if sub:
                        roles = [x["roles"][0] for x in sub["nodes"]]
                        n["summary"] = {"gateways": roles.count("gateway"), "clusters": roles.count("cluster"),
                                        "findings": sub["findings_count"]["error"] + sub["findings_count"]["warn"]}
                nodes.append(n)
            data["nodes"] = nodes
        return data

    # ---------- share links ----------
    @app.post("/api/shares", status_code=201)
    def create_share(body: NewShare):
        """Make a short link (/s/<code>) that reopens a cpinfo in a given page state."""
        eid = body.entry
        lib().get(eid)  # 404 if unknown
        code = state["shares"].create(eid, body.state)
        return {"code": code, "url": f"/s/{code}"}

    @app.get("/api/shares/{code}")
    def get_share(code: str):
        """A share link's cpinfo and page state; entry_exists is false when the cpinfo was deleted."""
        sh = state["shares"].get(code)
        try:
            lib().get(sh["entry"])
            sh["entry_exists"] = True
        except KeyError:
            sh["entry_exists"] = False
        return sh

    @app.get("/s/{code}", include_in_schema=False)
    def share_page(code: str):
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    for r in app.routes:
        if isinstance(r, APIRoute):
            r.tags = [_tag(r.path)]

    # ---------- frontend ----------
    class FrontendFiles(StaticFiles):
        """Always revalidate (ETag makes an unchanged file a cheap 304), so a redeploy is picked up on reload."""
        def file_response(self, *args, **kwargs):
            resp = super().file_response(*args, **kwargs)
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount("/", FrontendFiles(directory=WEB, html=True), name="web")
    return app
