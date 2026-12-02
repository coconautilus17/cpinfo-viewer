"""Profiles: named rule overrides on top of the built-in rules, with full version history.

The built-in profile `default` is read-only: Check Point's DiagnosticsView XMLs when a defaults dir is
configured, else the starter profile. Facts (library columns) always come from the starter profile.

The `global` profile is shared and shipped: its overrides are DiagnosticsView-style .user.xml files in
settings.global_dir (cpinfo_viewer/global_profile in the repo). The files are the source of truth (a git pull
updates it); saving writes them and also keeps a version in the history table. It is what a new browser uses.
Which profile a person uses is remembered by their browser, never here.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from . import config
from . import storage
from .config import Settings
from .rules import xmlio
from .rules.model import Ruleset, from_dict, to_dict, validate

STARTER_DIR = Path(__file__).resolve().parent / "starter_profile"
DEFAULT = "default"
GLOBAL = "global"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seed_global(bundled: Path, target: Path) -> bool:
    """Copy the shipped global profile into `target` when it is missing or empty (a fresh data folder, volume
    or bind mount). Never overwrites: once it has files, they are the users' edits."""
    if target.exists() and any(target.iterdir()):
        return False
    target.mkdir(parents=True, exist_ok=True)
    for f in Path(bundled).glob("*"):
        if f.is_file():
            shutil.copy2(f, target / f.name)
    return True


class ProfileStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        g = Path(settings.global_dir)
        if g.resolve() != config.GLOBAL_DIR.resolve():
            try:
                seed_global(config.GLOBAL_DIR, g)
            except OSError:
                pass   # an unwritable folder stays as it is; the profile then shows read-only with the reason
        self._lock = threading.RLock()
        self._con = sqlite3.connect(settings.data_dir / "library.db", check_same_thread=False)
        self._con.executescript(
            "create table if not exists profiles(name text primary key, created_at text);"
            "create table if not exists profile_versions(name text, version integer, saved_at text, overrides text,"
            " primary key(name, version));")
        self._con.execute("insert or ignore into profiles values (?,?)", (GLOBAL, _now()))
        self._con.commit()
        self._builtin: Ruleset | None = None

    def close(self) -> None:
        self._con.close()

    # ---------- built-in ----------
    def builtin_source(self) -> Literal["checkpoint", "starter", "unreadable"]:
        d = self.settings.defaults_dir
        if d is None or not Path(d).is_dir():
            return "starter"
        readable = os.access(d, os.R_OK | os.X_OK) and all(os.access(f, os.R_OK) for f in Path(d).glob("*.xml"))
        return "checkpoint" if readable else "unreadable"

    def defaults_problem(self) -> str:
        d = self.settings.defaults_dir
        return (f"The DiagnosticsView rules folder {d} (CPV_DEFAULTS_DIR) is not readable by the server ({storage.who()}). "
                f"Make it readable, for example `chmod -R a+rX {d}`, then restart cpinfo-viewer.")

    def builtin(self) -> Ruleset:
        if self.builtin_source() == "unreadable":
            raise PermissionError(self.defaults_problem())
        if self._builtin is None:
            starter = xmlio.load_dir(STARTER_DIR)
            if self.builtin_source() == "checkpoint":
                rs = xmlio.load_dir(Path(self.settings.defaults_dir))
                rs.facts = xmlio.merge(Ruleset(facts=starter.facts), Ruleset(facts=rs.facts)).facts
            else:
                rs = starter
            self._builtin = rs
        return self._builtin

    # ---------- queries ----------
    def _exists(self, name: str) -> bool:
        return self._con.execute("select 1 from profiles where name=?", (name,)).fetchone() is not None

    def _require(self, name: str) -> None:
        if name != DEFAULT and not self._exists(name):
            raise KeyError(name)

    # ---------- global (files) ----------
    def global_writable(self) -> bool:
        g = Path(self.settings.global_dir)
        try:
            g.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        return os.access(g, os.W_OK)

    def _write_global(self, rs: Ruleset) -> None:
        if not self.global_writable():
            raise PermissionError(f"The global profile folder {self.settings.global_dir} is read-only here. "
                                  "Point CPV_GLOBAL_DIR at a writable copy of cpinfo_viewer/global_profile to edit it.")
        g = Path(self.settings.global_dir)
        files = xmlio.dump_dir(rs, user=True)
        for name, text in files.items():
            tmp = g / (name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(g / name)
        for old in g.glob("*.user.xml"):
            if old.name not in files:
                old.unlink()

    def readonly(self, name: str) -> bool:
        return name == DEFAULT or (name == GLOBAL and not self.global_writable())

    def list(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "select p.name, count(v.version), max(v.saved_at) from profiles p left join profile_versions v "
                "on v.name=p.name group by p.name order by p.name collate nocase").fetchall()
        info = {n: (c, s) for n, c, s in rows}
        gc, gs = info.pop(GLOBAL, (0, None))
        return [{"name": GLOBAL, "versions": gc, "saved_at": gs, "readonly": self.readonly(GLOBAL), "shared": True},
                {"name": DEFAULT, "versions": 0, "saved_at": None, "readonly": True, "shared": False}] + \
            [{"name": n, "versions": c, "saved_at": s, "readonly": False, "shared": False} for n, (c, s) in info.items()]

    def overrides(self, name: str) -> Ruleset:
        if name == DEFAULT:
            return Ruleset()
        if name == GLOBAL:
            g = Path(self.settings.global_dir)
            return xmlio.load_overrides_dir(g) if g.is_dir() else Ruleset()
        with self._lock:
            self._require(name)
            row = self._con.execute("select overrides from profile_versions where name=? order by version desc limit 1",
                                    (name,)).fetchone()
        return from_dict(json.loads(row[0])) if row else Ruleset()

    def get(self, name: str) -> Ruleset:
        if name == DEFAULT:
            return self.builtin()
        return xmlio.merge(self.builtin(), self.overrides(name))

    def history(self, name: str) -> list[dict]:
        with self._lock:
            self._require(name)
            rows = self._con.execute("select version, saved_at from profile_versions where name=? order by version desc",
                                     (name,)).fetchall()
        return [{"version": v, "saved_at": s} for v, s in rows]

    # ---------- changes ----------
    def _check_name(self, name: str) -> None:
        if name in (DEFAULT, GLOBAL) or not NAME_RE.match(name or ""):
            raise ValueError("Profile names are 1-40 letters, digits, dots, dashes or underscores "
                             "(not 'default' or 'global').")

    def create(self, name: str, copy_from: str = DEFAULT) -> None:
        self._check_name(name)
        with self._lock:
            if self._exists(name):
                raise ValueError(f"Profile {name!r} already exists.")
            src = self.overrides(copy_from)
            self._con.execute("insert into profiles values (?,?)", (name, _now()))
            self._con.commit()
            if copy_from != DEFAULT and (src.categories or src.info or src.tables or src.viewers or src.facts):
                self.save(name, src)

    def save(self, name: str, overrides: Ruleset) -> int:
        if name == DEFAULT:
            raise PermissionError("The default profile is read-only. Copy it to a new profile to customize.")
        validate(overrides)
        with self._lock:
            self._require(name)
            if name == GLOBAL:
                self._write_global(overrides)
            cur = self._con.execute("select coalesce(max(version), 0) from profile_versions where name=?",
                                    (name,)).fetchone()[0]
            v = cur + 1
            self._con.execute("insert into profile_versions values (?,?,?,?)",
                              (name, v, _now(), json.dumps(to_dict(overrides))))
            self._con.commit()
        return v

    def restore(self, name: str, version: int) -> int:
        with self._lock:
            self._require(name)
            row = self._con.execute("select overrides from profile_versions where name=? and version=?",
                                    (name, version)).fetchone()
            if row is None:
                raise KeyError(f"{name} v{version}")
            return self.save(name, from_dict(json.loads(row[0])))

    def delete(self, name: str) -> None:
        if name in (DEFAULT, GLOBAL):
            raise PermissionError(f"The {name} profile can't be deleted.")
        with self._lock:
            self._require(name)
            self._con.execute("delete from profile_versions where name=?", (name,))
            self._con.execute("delete from profiles where name=?", (name,))
            self._con.commit()

    def rename(self, old: str, new: str) -> None:
        if old in (DEFAULT, GLOBAL):
            raise PermissionError(f"The {old} profile can't be renamed.")
        self._check_name(new)
        with self._lock:
            self._require(old)
            if self._exists(new):
                raise ValueError(f"Profile {new!r} already exists.")
            self._con.execute("update profiles set name=? where name=?", (new, old))
            self._con.execute("update profile_versions set name=? where name=?", (new, old))
            self._con.commit()

    def adopt_into_global(self, name: str) -> int:
        """Make a personal profile the global one: its history moves over, its latest version is written to the
        global files, and the personal profile is removed."""
        with self._lock:
            self._require(name)
            rows = self._con.execute("select saved_at, overrides from profile_versions where name=? order by version",
                                     (name,)).fetchall()
            if not rows:
                raise ValueError(f"Profile {name!r} has nothing saved.")
            self._write_global(from_dict(json.loads(rows[-1][1])))
            base = self._con.execute("select coalesce(max(version), 0) from profile_versions where name=?",
                                     (GLOBAL,)).fetchone()[0]
            self._con.executemany("insert into profile_versions values (?,?,?,?)",
                                  [(GLOBAL, base + i, s, o) for i, (s, o) in enumerate(rows, 1)])
            self._con.execute("delete from profile_versions where name=?", (name,))
            self._con.execute("delete from profiles where name=?", (name,))
            self._con.commit()
            return base + len(rows)

    def import_xml(self, name: str, files: dict[str, str]) -> int:
        return self.save(name, xmlio.load_files(files))

    def export_xml(self, name: str) -> bytes:
        files = xmlio.dump_dir(self.overrides(name), user=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for fname, text in files.items():
                z.writestr(fname, text)
        return buf.getvalue()
