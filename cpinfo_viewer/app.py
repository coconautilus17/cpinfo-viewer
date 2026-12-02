"""FastAPI app: JSON API for the library, viewers, rules and profiles, plus the static frontend."""
from __future__ import annotations

import logging
import re
import sqlite3
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import cpview, policy, sqlite_view
from .config import Settings
from .formats import FormatError
from .index import SearchNotReady
from . import storage
from .inbox import Watcher
from .retention import Janitor
from .library import Library, NotReady
from .profiles import DEFAULT, ProfileStore
from .shares import ShareStore
from .rules import categories as categories_mod
from .rules import general_info, tables, viewers
from .rules.model import RuleError, from_dict, to_dict

WEB = Path(__file__).resolve().parent / "web"
MAX_LINES = 5000


def _attachment(name: str) -> dict:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}


def create_app(settings: Settings) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    state: dict = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        profiles = ProfileStore(settings)
        state["profiles"] = profiles
        state["shares"] = ShareStore(settings)
        state["lib"] = Library(settings, profiles.builtin)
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
        yield
        if janitor:
            janitor.stop()
        if watcher:
            watcher.stop()
        state["lib"].close()
        profiles.close()

    app = FastAPI(title="cpinfo-viewer", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = settings

    def lib() -> Library:
        return state["lib"]

    def profiles() -> ProfileStore:
        return state["profiles"]

    def ruleset(profile: str | None):
        return profiles().get(profile or DEFAULT)

    # ---------- errors ----------
    def _err(status: int):
        async def handler(_req, exc):
            return JSONResponse({"error": str(exc).strip("'\"") or exc.__class__.__name__}, status_code=status)
        return handler

    app.add_exception_handler(NotReady, _err(409))
    for exc, status in ((FormatError, 400), (RuleError, 400), (ValueError, 400), (sqlite3.Error, 400),
                        (KeyError, 404), (PermissionError, 403), (TimeoutError, 408)):
        app.add_exception_handler(exc, _err(status))

    # ---------- health ----------
    @app.get("/api/health")
    def health():
        # storage: problems writing the data folder (shown as a banner in the Library); empty when all is well
        return {"ok": True, "builtin": profiles().builtin_source(), "storage": storage.check(settings.data_dir)}

    @app.get("/api/usage")
    def usage():
        return {"total_disk_bytes": lib().total_disk_bytes(), "entries": len(lib().list())}

    # ---------- library ----------
    @app.get("/api/entries")
    def list_entries(q: str = ""):
        return [asdict(e) for e in lib().list(q)]

    @app.post("/api/entries", status_code=201)
    async def upload(request: Request, filename: str, nickname: str = "", case_number: str = "", note: str = ""):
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
            e = lib().adopt(filename, tmp, nickname=nickname, case_number=case_number, note=note)
        finally:
            tmp.unlink(missing_ok=True)
        return asdict(e)

    @app.get("/api/entries/{eid}")
    def get_entry(eid: str):
        return asdict(lib().get(eid))

    @app.patch("/api/entries/{eid}")
    async def patch_entry(eid: str, request: Request):
        body = await request.json()
        e = lib().update(eid, **{k: body[k] for k in ("nickname", "case_number", "note", "keep") if k in body})
        return asdict(e)

    @app.get("/api/settings")
    def server_settings():
        return {"retention_days": settings.retention_days}

    @app.delete("/api/entries/{eid}", status_code=204)
    def delete_entry(eid: str):
        lib().delete(eid)
        return Response(status_code=204)

    @app.post("/api/entries/{eid}/reindex", status_code=202)
    def reindex(eid: str):
        lib().reindex(eid)
        return asdict(lib().get(eid))

    @app.get("/api/entries/{eid}/original")
    def original(eid: str):
        e = lib().get(eid)
        return FileResponse(lib().original_path(eid), filename=e.filename)

    @app.get("/api/entries/{eid}/extras/{name:path}")
    def extra(eid: str, name: str):
        return FileResponse(lib().extra_path(eid, name), filename=Path(name).name)

    # ---------- browsing ----------
    @app.get("/api/entries/{eid}/tree")
    def tree(eid: str):
        return lib().index(eid).tree()

    @app.get("/api/entries/{eid}/sections/{sid}/lines")
    def lines(eid: str, sid: int, start: int = 1, count: int = 2000):
        if count > MAX_LINES:
            raise ValueError(f"count is limited to {MAX_LINES} lines per request")
        idx = lib().index(eid)
        s = idx.section(sid)
        return {"start": start, "total": s.line_count, "lines": idx.lines(sid, start, count)}

    @app.get("/api/entries/{eid}/sections/{sid}")
    def section_info(eid: str, sid: int, profile: str = DEFAULT):
        idx = lib().index(eid)
        s = idx.section(sid)
        rs = ruleset(profile)
        return {**asdict(s), "viewer": viewers.default_for(s, rs.viewers, rs.tables),
                "viewers": viewers.available_for(s, rs.tables),
                "table_rule": asdict(r) if (r := tables.rule_for(s.name, rs.tables, categories_mod.name_index(idx))) else None}

    @app.get("/api/entries/{eid}/sections/{sid}/viewer")
    def viewer(eid: str, sid: int, profile: str = DEFAULT):
        s = lib().index(eid).section(sid)
        rs = ruleset(profile)
        return {"viewer": viewers.default_for(s, rs.viewers, rs.tables)}

    @app.get("/api/entries/{eid}/sections/{sid}/export")
    def export(eid: str, sid: int):
        idx = lib().index(eid)
        name = idx.section(sid).name.strip("/").replace("/", "_") or f"section-{sid}"
        return PlainTextResponse(idx.text(sid), headers=_attachment(name + ".txt"))

    @app.post("/api/entries/{eid}/sections/{sid}/export")
    async def export_edited(eid: str, sid: int, request: Request):
        idx = lib().index(eid)
        name = idx.section(sid).name.strip("/").replace("/", "_") or f"section-{sid}"
        body = (await request.body()).decode("utf-8", "replace")
        return PlainTextResponse(body, headers=_attachment(name + ".edited.txt"))

    @app.get("/api/entries/{eid}/sections/{sid}/download")
    def download_embedded(eid: str, sid: int):
        p = sqlite_view.extract_embedded(lib(), eid, sid)
        return FileResponse(p, filename=sqlite_view.embedded_name(lib(), eid, sid))

    @app.get("/api/entries/{eid}/search")
    def search(eid: str, q: str, mode: str = "word", category: str | None = None, profile: str = DEFAULT,
               section: int | None = None, sections: str | None = None, limit: int = 500):
        if mode not in ("word", "contains"):
            raise ValueError("mode must be 'word' or 'contains'")
        idx = lib().index(eid)
        scope = None
        if sections is not None:
            scope = [int(x) for x in sections.split(",") if x.strip()]
        elif section is not None:
            scope = [section]
        elif category:
            cats = {c.name: c for c in ruleset(profile).categories}
            if category not in cats:
                raise KeyError(f"No category named {category!r} in profile {profile!r}")
            scope = categories_mod.resolve(cats[category], idx)
        try:
            hits = idx.search(q, mode=mode, section_ids=scope, limit=min(limit, 5000))
        except SearchNotReady:
            e = lib().get(eid)
            raise NotReady(f"The search index is still being built ({round(e.search_progress * 100)}%). "
                           "Browsing works already; search will be ready shortly.") from None
        return {"hits": [asdict(h) for h in hits], "truncated": len(hits) >= min(limit, 5000)}

    @app.get("/api/entries/{eid}/general-info")
    def general(eid: str, profile: str = DEFAULT):
        return general_info.evaluate(ruleset(profile).info, lib().index(eid))

    @app.get("/api/entries/{eid}/categories")
    def cats(eid: str, profile: str = DEFAULT):
        idx = lib().index(eid)
        return {c.name: categories_mod.resolve(c, idx) for c in ruleset(profile).categories}

    @app.post("/api/entries/{eid}/categories/preview")
    async def preview(eid: str, request: Request):
        body = await request.json()
        cat = from_dict({"categories": [body]}).categories[0]
        from .rules.model import Ruleset, validate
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
        return sqlite_view.structure(sqlite_view.extract_embedded(lib(), eid, sid))

    @app.post("/api/entries/{eid}/sections/{sid}/sqlite/query")
    async def sq_query(eid: str, sid: int, request: Request):
        body = await request.json()
        p = sqlite_view.extract_embedded(lib(), eid, sid)
        return sqlite_view.query(p, str(body.get("sql", "")), limit=min(int(body.get("limit", 1000)), 1000))

    # ---------- profiles ----------
    @app.get("/api/profiles")
    def list_profiles():
        return profiles().list()

    @app.post("/api/profiles", status_code=201)
    async def create_profile(request: Request):
        body = await request.json()
        profiles().create(str(body.get("name", "")), copy_from=str(body.get("copy_from", DEFAULT)))
        return {"name": body["name"]}

    @app.get("/api/profiles/{name}")
    def get_profile(name: str):
        return {"name": name, "readonly": profiles().readonly(name), "shared": name == "global",
                "global_dir": str(profiles().settings.global_dir) if name == "global" else None,
                "overrides": to_dict(profiles().overrides(name)),
                "effective": to_dict(profiles().get(name))}

    @app.put("/api/profiles/{name}")
    async def save_profile(name: str, request: Request):
        v = profiles().save(name, from_dict(await request.json()))
        return {"name": name, "version": v}

    @app.patch("/api/profiles/{name}")
    async def rename_profile(name: str, request: Request):
        new = str((await request.json()).get("name", ""))
        profiles().rename(name, new)
        return {"name": new}

    @app.delete("/api/profiles/{name}", status_code=204)
    def delete_profile(name: str):
        profiles().delete(name)
        return Response(status_code=204)

    @app.get("/api/profiles/{name}/history")
    def history(name: str):
        return profiles().history(name)

    @app.post("/api/profiles/{name}/restore/{version}")
    def restore(name: str, version: int):
        return {"name": name, "version": profiles().restore(name, version)}

    @app.post("/api/profiles/{name}/import")
    async def import_profile(name: str, request: Request):
        files = (await request.json()).get("files", {})
        return {"name": name, "version": profiles().import_xml(name, files)}

    @app.get("/api/profiles/{name}/export")
    def export_profile(name: str):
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
        return src, cpview.prepare(lib().extra_path(eid, src), lib().entry_dir(eid) / "cpview")

    @app.get("/api/entries/{eid}/cpview")
    def cpv_overview(eid: str, source: str | None = None, profile: str = DEFAULT):
        src, db = cpv_db(eid, source)
        if db is None:
            return {"sources": []}
        sch = cpview.schema(db)
        return {"sources": lib().get(eid).cpview, "source": src, "range": sch["range"], "samples": sch["samples"],
                "presets": cpview.presets(db, ruleset(profile).cpview)}

    @app.get("/api/entries/{eid}/cpview/schema")
    def cpv_schema(eid: str, source: str | None = None):
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        return cpview.schema(db)

    @app.get("/api/entries/{eid}/cpview/series")
    def cpv_series(eid: str, table: str, y: str, x: str = "Timestamp", identifier: str | None = None,
                   start: int | None = None, end: int | None = None, points: int = 2000, source: str | None = None):
        _src, db = cpv_db(eid, source)
        if db is None:
            raise KeyError("This entry has no CPView history database")
        return cpview.series(db, table, y, x=x, identifier=identifier or None, start=start, end=end,
                             points=max(50, min(points, 10000)))

    # ---------- objects & policy (from objects_5_0.C / rulebases_5_0.fws) ----------
    policy_cache: dict[str, policy.Model] = {}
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
        model = policy.Model(policy.parse_c(idx.text(objs.id)), policy.parse_c(idx.text(rb.id)) if rb else None)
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
        m = policy_model(eid)
        if m is None:
            return {"available": False}
        return {"available": True, "files": m.files,
                "tables": [{"name": k, "count": v} for k, v in m.table_counts().items()],
                "rulebases": m.rulebases(), "duplicates": len(m.duplicates())}

    @app.get("/api/entries/{eid}/policy/objects")
    def policy_objects(eid: str, table: str, q: str = ""):
        return need_policy(eid).objects(table, q)

    @app.get("/api/entries/{eid}/policy/object")
    def policy_object(eid: str, table: str, name: str):
        return need_policy(eid).object(table, name)

    @app.get("/api/entries/{eid}/policy/duplicates")
    def policy_duplicates(eid: str):
        return need_policy(eid).duplicates()

    @app.get("/api/entries/{eid}/policy/rulebase")
    def policy_rulebase(eid: str, name: str):
        return need_policy(eid).rulebase(name)

    # ---------- share links ----------
    @app.post("/api/shares", status_code=201)
    async def create_share(request: Request):
        body = await request.json()
        eid = str(body.get("entry", ""))
        lib().get(eid)  # 404 if unknown
        code = state["shares"].create(eid, body.get("state", {}))
        return {"code": code, "url": f"/s/{code}"}

    @app.get("/api/shares/{code}")
    def get_share(code: str):
        sh = state["shares"].get(code)
        try:
            lib().get(sh["entry"])
            sh["entry_exists"] = True
        except KeyError:
            sh["entry_exists"] = False
        return sh

    @app.get("/s/{code}")
    def share_page(code: str):
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    # ---------- frontend ----------
    class FrontendFiles(StaticFiles):
        """Always revalidate (ETag makes an unchanged file a cheap 304), so a redeploy is picked up on reload."""
        def file_response(self, *args, **kwargs):
            resp = super().file_response(*args, **kwargs)
            resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount("/", FrontendFiles(directory=WEB, html=True), name="web")
    return app
