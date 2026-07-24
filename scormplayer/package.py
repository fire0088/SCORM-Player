"""Loading a SCORM package from a .zip or directory, and persisting runtime data."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Optional

from . import manifest as mf


class PackageError(Exception):
    pass


def _safe_extract(zf: zipfile.ZipFile, dest: str) -> None:
    """Extract with zip-slip protection: refuse absolute paths and traversal."""
    dest_abs = os.path.realpath(dest)
    for info in zf.infolist():
        name = info.filename
        if name.startswith("/") or name.startswith("\\"):
            raise PackageError(f"unsafe absolute path in archive: {name}")
        target = os.path.realpath(os.path.join(dest, name))
        if not (target == dest_abs or target.startswith(dest_abs + os.sep)):
            raise PackageError(f"archive entry escapes the extraction root: {name}")
        if info.is_dir():
            os.makedirs(target, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


@dataclass
class Package:
    root: str
    manifest: mf.Manifest
    title: str
    temp: Optional[str] = None

    def cleanup(self):
        if self.temp and os.path.isdir(self.temp):
            shutil.rmtree(self.temp, ignore_errors=True)

    def content_path(self, rel: str) -> Optional[str]:
        """Resolve a package-relative path, refusing anything outside the root."""
        rel = rel.lstrip("/")
        root_abs = os.path.realpath(self.root)
        target = os.path.realpath(os.path.join(self.root, rel))
        if not (target == root_abs or target.startswith(root_abs + os.sep)):
            return None
        return target if os.path.isfile(target) else None


def _find_manifest(root: str) -> str:
    direct = os.path.join(root, "imsmanifest.xml")
    if os.path.isfile(direct):
        return direct
    # tolerate a package that was zipped from a parent folder
    for base, _dirs, files in os.walk(root):
        if "imsmanifest.xml" in files:
            return os.path.join(base, "imsmanifest.xml")
    raise PackageError(
        "imsmanifest.xml not found. A SCORM package must contain a manifest at "
        "the root of the archive.")


def load(path: str) -> Package:
    if os.path.isdir(path):
        root, temp = path, None
    elif zipfile.is_zipfile(path):
        temp = tempfile.mkdtemp(prefix="scormplayer-")
        with zipfile.ZipFile(path) as zf:
            _safe_extract(zf, temp)
        root, = (temp,)
    else:
        raise PackageError(f"{path} is neither a directory nor a .zip archive")

    mpath = _find_manifest(root)
    root = os.path.dirname(mpath)
    with open(mpath, "rb") as f:
        man = mf.parse(f.read())

    org = man.organization
    return Package(root=root, manifest=man,
                   title=(org.title if org else "SCORM Course"), temp=temp)


# ---------------------------------------------------------------- storage
SCHEMA = """
CREATE TABLE IF NOT EXISTS learner (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempt (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id   TEXT NOT NULL,
    learner_id  TEXT NOT NULL,
    item_id     TEXT NOT NULL,
    started_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    UNIQUE(course_id, learner_id, item_id)
);
CREATE TABLE IF NOT EXISTS cmi (
    attempt_id  INTEGER NOT NULL,
    key         TEXT NOT NULL,
    value       TEXT NOT NULL,
    PRIMARY KEY (attempt_id, key)
);
CREATE TABLE IF NOT EXISTS event (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id  INTEGER NOT NULL,
    ts          REAL NOT NULL,
    kind        TEXT NOT NULL,
    detail      TEXT
);
"""


class Store:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---- learner ----
    def ensure_learner(self, learner_id: str, name: str):
        self.conn.execute(
            "INSERT INTO learner(id,name) VALUES(?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name",
            (learner_id, name))
        self.conn.commit()

    # ---- attempts ----
    def attempt_id(self, course_id: str, learner_id: str, item_id: str) -> int:
        cur = self.conn.execute(
            "SELECT id FROM attempt WHERE course_id=? AND learner_id=? AND item_id=?",
            (course_id, learner_id, item_id))
        row = cur.fetchone()
        if row:
            return row["id"]
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO attempt(course_id,learner_id,item_id,started_at,updated_at) "
            "VALUES(?,?,?,?,?)", (course_id, learner_id, item_id, now, now))
        self.conn.commit()
        return cur.lastrowid

    def load_cmi(self, attempt_id: int) -> dict:
        cur = self.conn.execute(
            "SELECT key,value FROM cmi WHERE attempt_id=?", (attempt_id,))
        return {r["key"]: r["value"] for r in cur.fetchall()}

    def save_cmi(self, attempt_id: int, data: dict):
        with self.conn:
            self.conn.executemany(
                "INSERT INTO cmi(attempt_id,key,value) VALUES(?,?,?) "
                "ON CONFLICT(attempt_id,key) DO UPDATE SET value=excluded.value",
                [(attempt_id, k, v) for k, v in data.items()])
            self.conn.execute("UPDATE attempt SET updated_at=? WHERE id=?",
                              (time.time(), attempt_id))

    def log(self, attempt_id: int, kind: str, detail=None):
        self.conn.execute(
            "INSERT INTO event(attempt_id,ts,kind,detail) VALUES(?,?,?,?)",
            (attempt_id, time.time(), kind,
             json.dumps(detail) if detail is not None else None))
        self.conn.commit()

    def report(self, course_id: str, learner_id: str) -> dict:
        cur = self.conn.execute(
            "SELECT id,item_id,started_at,updated_at FROM attempt "
            "WHERE course_id=? AND learner_id=?", (course_id, learner_id))
        out = {}
        for row in cur.fetchall():
            out[row["item_id"]] = {
                "attempt_id": row["id"],
                "started_at": row["started_at"],
                "updated_at": row["updated_at"],
                "cmi": self.load_cmi(row["id"]),
            }
        return out

    def reset(self, course_id: str, learner_id: str):
        cur = self.conn.execute(
            "SELECT id FROM attempt WHERE course_id=? AND learner_id=?",
            (course_id, learner_id))
        ids = [r["id"] for r in cur.fetchall()]
        with self.conn:
            for aid in ids:
                self.conn.execute("DELETE FROM cmi WHERE attempt_id=?", (aid,))
                self.conn.execute("DELETE FROM event WHERE attempt_id=?", (aid,))
            self.conn.execute(
                "DELETE FROM attempt WHERE course_id=? AND learner_id=?",
                (course_id, learner_id))
