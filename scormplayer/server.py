"""HTTP server for the SCORM player.

Routes
    GET  /                     player shell
    GET  /static/<file>        player assets (API adapter, UI)
    GET  /content/<path>       files from inside the package
    GET  /api/course           activity tree + per-item status
    POST /api/rpc              SCORM API calls proxied from the browser
    GET  /api/report           progress report
    POST /api/reset            clear this learner's attempts
"""
from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

from .cmi import CMIModel, ERROR_STRINGS, NO_ERROR, format_timespan
from .package import Package, Store

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class Session:
    """Server-side runtime state for one learner in one course."""

    def __init__(self, pkg: Package, store: Store, learner_id: str, learner_name: str):
        self.pkg = pkg
        self.store = store
        self.learner_id = learner_id
        self.learner_name = learner_name
        self.course_id = pkg.manifest.identifier
        self.lock = threading.RLock()
        self._models: dict[str, CMIModel] = {}
        store.ensure_learner(learner_id, learner_name)

    def item(self, item_id: str):
        for it in self.pkg.manifest.flatten():
            if it.identifier == item_id:
                return it
        return None

    def model(self, item_id: str) -> CMIModel:
        with self.lock:
            if item_id in self._models:
                return self._models[item_id]
            aid = self.store.attempt_id(self.course_id, self.learner_id, item_id)
            model = CMIModel(self.store.load_cmi(aid))
            self._seed(model, item_id)
            self._models[item_id] = model
            return model

    def _seed(self, model: CMIModel, item_id: str):
        it = self.item(item_id)
        d = model.data
        # "Prior session" means anything was loaded from the store, not that the
        # SCO set a status - a SCO may suspend without ever writing one.
        has_prior = bool(d)
        prior_exit = d.get("cmi.core.exit", "")
        if not has_prior:
            entry = "ab-initio"
        elif prior_exit == "suspend":
            entry = "resume"
        else:
            entry = ""
        # exit describes how the *previous* session ended; clear it so this
        # session's value is whatever this SCO writes.
        d.pop("cmi.core.exit", None)
        model.seed(**{
            "core.student_id": self.learner_id,
            "core.student_name": self.learner_name,
            "core.credit": "credit",
            "core.lesson_mode": "normal",
            "core.entry": entry,
        })
        d.setdefault("cmi.core.lesson_status", "not attempted")
        d.setdefault("cmi.core.total_time", "0000:00:00.00")
        d.setdefault("cmi.core.lesson_location", "")
        d.setdefault("cmi.suspend_data", "")
        if it is not None:
            model.seed(**{"launch_data": it.datafromlms})
            if it.mastery_score is not None:
                model.seed(**{"student_data.mastery_score": it.mastery_score})
            if it.max_time_allowed:
                model.seed(**{"student_data.max_time_allowed": it.max_time_allowed})
            if it.time_limit_action:
                model.seed(**{"student_data.time_limit_action": it.time_limit_action})

    def persist(self, item_id: str):
        with self.lock:
            model = self._models.get(item_id)
            if model is None:
                return
            aid = self.store.attempt_id(self.course_id, self.learner_id, item_id)
            self.store.save_cmi(aid, model.snapshot())

    def rpc(self, method: str, item_id: str, args: dict) -> dict:
        model = self.model(item_id)
        with self.lock:
            if method == "Initialize":
                r = model.initialize()
                self.store.log(
                    self.store.attempt_id(self.course_id, self.learner_id, item_id),
                    "initialize")
                return {"result": r, "error": model.last_error,
                        "data": model.snapshot()}

            if method == "GetValue":
                v = model.get(args.get("key", ""))
                return {"result": v, "error": model.last_error}

            if method == "SetValue":
                r = model.set(args.get("key", ""), args.get("value", ""))
                return {"result": r, "error": model.last_error}

            if method == "SetValues":
                # batched writes from the client-side buffer
                errors = []
                for k, v in args.get("pairs", []):
                    r = model.set(k, v)
                    if r != "true":
                        errors.append({"key": k, "error": model.last_error,
                                       "message": ERROR_STRINGS.get(model.last_error, "")})
                self.persist(item_id)
                return {"result": "true", "error": NO_ERROR, "rejected": errors}

            if method == "Commit":
                self.persist(item_id)
                model.last_error = NO_ERROR
                return {"result": "true", "error": NO_ERROR}

            if method == "Finish":
                for k, v in args.get("pairs", []):
                    model.set(k, v)
                r = model.finish()
                self.persist(item_id)
                self.store.log(
                    self.store.attempt_id(self.course_id, self.learner_id, item_id),
                    "finish", {"status": model.status, "score": model.score})
                with self.lock:
                    self._models.pop(item_id, None)
                return {"result": r, "error": model.last_error}

            return {"result": "false", "error": "101"}

    # ---- reporting ----
    def tree(self):
        man = self.pkg.manifest
        report = self.store.report(self.course_id, self.learner_id)
        nodes = []
        for it in man.flatten():
            cmi = report.get(it.identifier, {}).get("cmi", {})
            nodes.append({
                "id": it.identifier,
                "title": it.title or it.identifier,
                "depth": it.depth,
                "launchable": it.launchable,
                "isSco": it.is_sco,
                "visible": it.visible,
                "href": it.href,
                "mastery": it.mastery_score,
                "prerequisites": it.prerequisites,
                "status": cmi.get("cmi.core.lesson_status", "not attempted"),
                "score": cmi.get("cmi.core.score.raw", ""),
                "time": cmi.get("cmi.core.total_time", ""),
                "location": cmi.get("cmi.core.lesson_location", ""),
            })
        org = man.organization
        return {
            "title": org.title if org else "Course",
            "courseId": self.course_id,
            "scormVersion": man.scorm_version,
            "learner": {"id": self.learner_id, "name": self.learner_name},
            "items": nodes,
        }

    def report(self):
        rep = self.store.report(self.course_id, self.learner_id)
        out = []
        for it in self.pkg.manifest.launchable_items():
            entry = rep.get(it.identifier, {})
            cmi = entry.get("cmi", {})
            m = CMIModel(cmi)
            out.append({
                "id": it.identifier,
                "title": it.title,
                "status": m.status,
                "score": m.score,
                "mastery": it.mastery_score,
                "time": cmi.get("cmi.core.total_time", "0000:00:00.00"),
                "seconds": m.total_seconds,
                "interactions": m.interactions(),
                "suspend": cmi.get("cmi.suspend_data", ""),
            })
        done = [r for r in out if r["status"] in ("completed", "passed")]
        return {
            "course": self.pkg.title,
            "learner": self.learner_name,
            "items": out,
            "summary": {
                "total": len(out),
                "completed": len(done),
                "percent": round(100 * len(done) / len(out)) if out else 0,
                "totalTime": format_timespan(sum(r["seconds"] for r in out)),
            },
        }


def make_handler(session: Session):
    class Handler(BaseHTTPRequestHandler):
        server_version = "scormplayer/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            if getattr(self.server, "verbose", False):
                super().log_message(fmt, *args)

        # ---------- helpers ----------
        def _send(self, code, body: bytes, ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            # keep the SCO and the API adapter same-origin
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode("utf-8"))

        def _file(self, path):
            ctype, _ = mimetypes.guess_type(path)
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                return self._json({"error": "not found"}, 404)
            self._send(200, body, ctype or "application/octet-stream")

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return {}

        # ---------- routes ----------
        def do_GET(self):
            u = urlparse(self.path)
            p = unquote(u.path)

            if p in ("/", "/index.html"):
                return self._file(os.path.join(STATIC, "player.html"))

            if p.startswith("/static/"):
                name = posixpath.normpath(p[len("/static/"):]).lstrip("./")
                target = os.path.realpath(os.path.join(STATIC, name))
                if not target.startswith(os.path.realpath(STATIC)):
                    return self._json({"error": "forbidden"}, 403)
                if not os.path.isfile(target):
                    return self._json({"error": "not found"}, 404)
                return self._file(target)

            if p.startswith("/content/"):
                rel = p[len("/content/"):]
                target = session.pkg.content_path(rel)
                if not target:
                    return self._json({"error": "not found", "path": rel}, 404)
                return self._file(target)

            if p == "/api/course":
                return self._json(session.tree())

            if p == "/api/report":
                return self._json(session.report())

            return self._json({"error": "not found"}, 404)

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            u = urlparse(self.path)
            p = unquote(u.path)
            body = self._body()

            if p == "/api/rpc":
                method = body.get("method", "")
                item = body.get("item", "")
                if not session.item(item):
                    return self._json({"result": "false", "error": "101",
                                       "message": "unknown item"}, 400)
                try:
                    return self._json(session.rpc(method, item, body))
                except Exception as e:   # never let a bad SCO kill the server
                    return self._json({"result": "false", "error": "101",
                                       "message": str(e)}, 200)

            if p == "/api/reset":
                session.store.reset(session.course_id, session.learner_id)
                session._models.clear()
                return self._json({"ok": True})

            return self._json({"error": "not found"}, 404)

    return Handler


def serve(session: Session, host="127.0.0.1", port=8000, verbose=False):
    httpd = ThreadingHTTPServer((host, port), make_handler(session))
    httpd.verbose = verbose
    httpd.daemon_threads = True
    return httpd
