"""Load test: simulated people browsing a cpinfo-viewer server at once.

Each simulated user does what the page does: opens a cpinfo (record, tree, general info and categories in
parallel), reads sections, pages through big ones, searches, opens tables, CPView charts and policy objects.
Every section read and search is checked against answers fetched one at a time before the load, so wrong data
counts as a failure, not only errors. The server process is sampled for memory, threads and open files.

    python tests/load/stress.py http://127.0.0.1:4434 --users 20 --seconds 60 [--think 0.5] [--pid <server pid>]

Needs cpinfos in the library (it uses all of them) and httpx (already a test dependency).
Do not point it at a server people are using.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import statistics
import time
from collections import defaultdict
from pathlib import Path

import httpx

WORDS = ["error", "interface", "fwk", "cpd", "eth0", "license", "cluster", "sic", "memory", "failed"]
REGEXES = [r"(?i)err(or)?\s*[:=]", r"^\s*eth\d+", r"\d+\.\d+\.\d+\.\d+", r"(?i)fwk\d*_?\w*"]


def digest(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()


class Stats:
    def __init__(self):
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, int] = defaultdict(int)
        self.error_samples: list[str] = []
        self.mismatches: list[str] = []
        self.requests = 0

    def report(self, seconds: float) -> dict:
        rows = {}
        for k, v in sorted(self.lat.items()):
            v = sorted(v)
            q = lambda p: v[min(len(v) - 1, int(p * len(v)))] * 1000
            rows[k] = {"n": len(v), "p50": round(q(.5)), "p95": round(q(.95)), "p99": round(q(.99)),
                       "max": round(v[-1] * 1000)}
        return {"requests": self.requests, "rps": round(self.requests / seconds, 1), "actions": rows,
                "errors": dict(self.errors), "error_samples": self.error_samples[:8],
                "mismatches": len(self.mismatches), "mismatch_samples": self.mismatches[:8]}


class Load:
    def __init__(self, base: str, client: httpx.AsyncClient, stats: Stats, think: float):
        self.base, self.c, self.st, self.think = base, client, stats, think
        self.entries: list[dict] = []
        self.secs: dict[str, list[dict]] = {}
        self.expect_lines: dict[tuple, str] = {}
        self.expect_search: dict[tuple, str] = {}
        self.cpv: dict[str, list[dict]] = {}
        self.policy: dict[str, list[str]] = {}
        self.has_all_search = False

    async def get(self, url: str, **params):
        self.st.requests += 1
        r = await self.c.get(self.base + url, params=params)
        if r.status_code != 200:
            key = f"{r.status_code} {url.split('?')[0].split('/')[-1]}"
            self.st.errors[key] += 1
            if len(self.st.error_samples) < 20:
                self.st.error_samples.append(f"{r.status_code} {url} {params} {r.text[:200]}")
            return None
        return r.json()

    # ---------- discovery and expected answers (one request at a time) ----------
    async def prepare(self):
        self.entries = [e for e in (await self.get("/api/entries")) if e["kind"] == "cpinfo" and e["status"] == "ready"]
        self.has_all_search = (await self.c.get(self.base + "/api/search", params={"q": "x", "limit": 1})).status_code == 200
        for e in self.entries:
            eid = e["id"]
            flat = []

            def walk(nodes):
                for n in nodes:
                    if n["id"] is not None and n.get("lines", 0) > 3 and not n.get("uue"):
                        flat.append({"id": n["id"], "lines": n["lines"]})
                    walk(n.get("children", []))
            walk(await self.get(f"/api/entries/{eid}/tree"))
            self.secs[eid] = flat
            pick = sorted(flat, key=lambda s: -s["lines"])[:10] + random.sample(flat, min(30, len(flat)))
            for s in pick:
                for start in {1, max(1, s["lines"] // 2)}:
                    r = await self.get(f"/api/entries/{eid}/sections/{s['id']}/lines", start=start, count=500)
                    self.expect_lines[(eid, s["id"], start)] = digest(r)
            for w in WORDS[:5]:
                for mode in ("word", "contains"):
                    r = await self.get(f"/api/entries/{eid}/search", q=w, mode=mode, limit=300)
                    self.expect_search[(eid, w, mode)] = digest(r)
            ov = await self.get(f"/api/entries/{eid}/cpview", profile="global")
            if ov and ov.get("sources"):
                self.cpv[eid] = [s for p in ov["presets"] for s in p["series"] if s.get("available")][:12]
            pol = await self.get(f"/api/entries/{eid}/policy")
            if pol and pol.get("available"):
                self.policy[eid] = [t["name"] for t in pol["tables"] if t["count"]][:6]
        n_exp = len(self.expect_lines) + len(self.expect_search)
        return {"cpinfos": len(self.entries), "sections": sum(len(v) for v in self.secs.values()),
                "expected_answers": n_exp, "cross_search": self.has_all_search}

    # ---------- what a person does ----------
    async def timed(self, name: str, coro):
        t = time.perf_counter()
        out = await coro
        self.st.lat[name].append(time.perf_counter() - t)
        return out

    async def open_cpinfo(self, eid):
        await asyncio.gather(self.get(f"/api/entries/{eid}"), self.get(f"/api/entries/{eid}/tree"),
                             self.get(f"/api/entries/{eid}/general-info", profile="global"),
                             self.get(f"/api/entries/{eid}/categories", profile="global"))

    async def read_section(self, eid):
        keys = [k for k in self.expect_lines if k[0] == eid]
        _, sid, start = random.choice(keys)
        await self.get(f"/api/entries/{eid}/sections/{sid}", profile="global")
        r = await self.get(f"/api/entries/{eid}/sections/{sid}/lines", start=start, count=500)
        if r is not None and digest(r) != self.expect_lines[(eid, sid, start)]:
            self.st.mismatches.append(f"lines {eid[:6]} sid={sid} start={start}")

    async def page_big(self, eid):
        s = max(random.sample(self.secs[eid], min(5, len(self.secs[eid]))), key=lambda x: x["lines"])
        for start in range(1, min(s["lines"], 6000) + 1, 2000):
            await self.get(f"/api/entries/{eid}/sections/{s['id']}/lines", start=start, count=2000)

    async def search(self, eid):
        w, mode = random.choice(WORDS[:5]), random.choice(["word", "contains"])
        r = await self.get(f"/api/entries/{eid}/search", q=w, mode=mode, limit=300)
        if r is not None and digest(r) != self.expect_search[(eid, w, mode)]:
            self.st.mismatches.append(f"search {eid[:6]} {mode} {w}")

    async def search_regex(self, eid):
        await self.get(f"/api/entries/{eid}/search", q=random.choice(REGEXES), mode="regex", limit=300)

    async def search_all(self, _eid):
        await self.get("/api/search", q=random.choice(WORDS), mode="contains", limit=50)

    async def table(self, eid):
        s = random.choice(self.secs[eid])
        await self.get(f"/api/entries/{eid}/sections/{s['id']}/table", profile="global")

    async def cpview(self, eid):
        if eid not in self.cpv:
            return
        s = random.choice(self.cpv[eid])
        await self.get(f"/api/entries/{eid}/cpview/series", table=s["table"], y=s["axis_y"], x=s["axis_x"],
                       identifier=s.get("identifier") or "", points=1500)

    async def policy_objects(self, eid):
        if eid not in self.policy:
            return
        await self.get(f"/api/entries/{eid}/policy/objects", table=random.choice(self.policy[eid]))

    def actions(self):
        acts = [("open_cpinfo", self.open_cpinfo, 10), ("read_section", self.read_section, 30),
                ("page_big_section", self.page_big, 8), ("search", self.search, 14), ("table", self.table, 6),
                ("cpview_chart", self.cpview, 8), ("policy_objects", self.policy_objects, 4)]
        if self.has_all_search:
            acts += [("search_regex", self.search_regex, 3), ("search_all_cpinfos", self.search_all, 2)]
        return acts

    async def user(self, until: float, rng: random.Random):
        acts = self.actions()
        names, fns, weights = zip(*acts)
        while time.monotonic() < until:
            eid = rng.choice(self.entries)["id"]
            i = rng.choices(range(len(acts)), weights)[0]
            try:
                await self.timed(names[i], fns[i](eid))
            except Exception as e:   # connection errors, timeouts
                self.st.errors[f"{type(e).__name__} {names[i]}"] += 1
                if len(self.st.error_samples) < 20:
                    self.st.error_samples.append(f"{names[i]}: {e!r}"[:200])
            if self.think:
                await asyncio.sleep(rng.uniform(0, 2 * self.think))


def proc_sample(pid: int) -> dict:
    p = Path(f"/proc/{pid}")
    status = dict(l.split(":", 1) for l in (p / "status").read_text().splitlines() if ":" in l)
    return {"rss_mb": int(status["VmRSS"].split()[0]) // 1024, "threads": int(status["Threads"]),
            "fds": len(list((p / "fd").iterdir()))}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--think", type=float, default=0.0, help="mean pause between actions, seconds")
    ap.add_argument("--pid", type=int, help="server process id, to sample memory, threads and open files")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    random.seed(a.seed)
    stats = Stats()
    # keepalive_expiry under uvicorn's 5 s keep-alive: with equal timeouts the client sometimes reuses a
    # connection the server is closing and gets ReadError (browsers retry those; httpx does not)
    limits = httpx.Limits(max_connections=a.users * 4, max_keepalive_connections=a.users * 4, keepalive_expiry=2)
    async with httpx.AsyncClient(timeout=120, limits=limits) as c:
        load = Load(a.base.rstrip("/"), c, stats, a.think)
        info = await load.prepare()
        stats.__init__()                       # measure only the load phase
        samples = []

        async def sampler(until):
            while time.monotonic() < until:
                if a.pid:
                    samples.append(proc_sample(a.pid))
                await asyncio.sleep(1)
        t0 = time.monotonic()
        until = t0 + a.seconds
        await asyncio.gather(sampler(until), *(load.user(until, random.Random(a.seed * 1000 + i)) for i in range(a.users)))
        took = time.monotonic() - t0
    out = {"setup": info, "users": a.users, "think_s": a.think, "seconds": round(took, 1), **stats.report(took)}
    if samples:
        out["server"] = {k: {"start": samples[0][k], "max": max(s[k] for s in samples), "end": samples[-1][k]}
                         for k in samples[0]}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
