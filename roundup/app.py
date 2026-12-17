"""Desktop app: a small local web server plus the browser as its window.

Double-click the app -> it starts on 127.0.0.1 and opens your browser. Every request
must carry a random per-launch token in the URL, so other websites can't talk to it.
It quits from the Quit button, or by itself 15 minutes after the page is closed.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets as pysecrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import settings as st
from . import suggest
from .pipeline import data_dir, gather, run
from .textutil import fmt

VERSION = "1.2.0"
IDLE_LIMIT = 15 * 60
log = logging.getLogger("roundup.app")


class State:
    def __init__(self):
        self.token = pysecrets.token_urlsafe(16)
        self.last_seen = time.time()
        self.lock = threading.Lock()
        self.job: dict | None = None
        self.server: ThreadingHTTPServer | None = None


S = State()


# ---------------------------------------------------------------- jobs

def _issue(i):
    return {"severity": i.severity, "message": i.message, "event": i.event_name}


def _start_job(params: dict, kind: str = "run") -> dict:
    with S.lock:
        if S.job and not S.job.get("done"):
            return {"error": "Something is already running; wait for it to finish"}
        S.job = {"id": pysecrets.token_hex(4), "kind": kind, "log": [], "done": False,
                 "result": None, "error": None}
        job = S.job

    def work():
        try:
            cfg = st.load()
            common = dict(start=params.get("start") or None, end=params.get("end") or None,
                          sample=bool(params.get("sample")), history=cfg["choices"],
                          progress=lambda m: job["log"].append(m))
            if kind == "suggest":
                g = gather(cfg["config"], cfg["secrets"], **common)
                job["result"] = {
                    "window": [fmt(g.window[0], "%a %b %-d"), fmt(g.window[1], "%a %b %-d, %Y")],
                    "candidates": [c.as_dict() for c in g.candidates],
                    "remembered": len(cfg["choices"]),
                }
                return
            selected = params.get("selected")
            res = run(cfg["config"], cfg["secrets"], out_root=st.reports_dir(),
                      dry_run=params.get("mode") != "draft",
                      force=bool(params.get("force")),
                      link_check=not params.get("skip_links"),
                      extra_words=cfg["extra_words"],
                      selected=list(selected) if isinstance(selected, list) else None,
                      asset_cache=cfg.get("asset_urls", {}),
                      **common)
            if res.asset_cache != cfg.get("asset_urls", {}):
                st.save_extra("asset_urls", res.asset_cache)
            if isinstance(selected, list) and res.candidates:
                st.save_choices(suggest.remember(cfg["choices"], res.candidates, set(selected)))
            job["result"] = {
                "subject": res.rendered.subject,
                "preview_text": res.rendered.preview_text,
                "window": [fmt(res.window[0], "%a %b %-d"), fmt(res.window[1], "%a %b %-d, %Y")],
                "events": len(res.items),
                "left_out": len(res.left_out),
                "errors": [_issue(i) for i in res.errors],
                "warnings": [_issue(i) for i in res.warnings],
                "campaign": ({"id": res.campaign["id"],
                              "ready": (res.campaign.get("checklist") or {}).get("is_ready")}
                             if res.campaign else None),
                "blocked": res.blocked,
                "blocked_by_errors": bool(not res.campaign and res.errors and params.get("mode") == "draft"
                                          and not params.get("sample")),
                "report": res.out_dir.name,
            }
        except Exception as exc:  # shown to the user in plain words
            log.exception("%s failed", kind)
            job["error"] = _friendly(exc)
            job["detail"] = traceback.format_exc()
        finally:
            job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return {"id": job["id"]}


def _friendly(exc: Exception) -> str:
    import requests
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        url, code = exc.response.url, exc.response.status_code
        app = ("Planning Center" if "planningcenteronline" in url else
               "Mailchimp" if "mailchimp" in url else "Google Calendar" if "google" in url else url)
        if code in (401, 403):
            return f"{app} refused the login ({code}). Check the key in Settings."
        if code == 404:
            return f"{app} couldn't find that address (404). Check the link in Settings."
        return f"{app} returned an error ({code})."
    if isinstance(exc, requests.ConnectionError):
        return "Couldn't reach the internet or one of the services. Check your connection."
    return str(exc) or type(exc).__name__


def _test_connections() -> dict:
    import requests

    from .mailchimp import Mailchimp
    from .sources.pco import BASE
    sec = st.load()["secrets"]
    out = {}
    try:
        r = requests.get(f"{BASE}/calendar/v2", auth=(sec["PCO_APP_ID"], sec["PCO_SECRET"]), timeout=20)
        r2 = requests.get(f"{BASE}/registrations/v2/signups", params={"per_page": 1},
                          auth=(sec["PCO_APP_ID"], sec["PCO_SECRET"]), timeout=20)
        out["Planning Center Calendar"] = "OK" if r.ok else f"Failed ({r.status_code})"
        out["Planning Center Registrations"] = "OK" if r2.ok else f"Failed ({r2.status_code})"
    except Exception as exc:
        out["Planning Center"] = _friendly(exc)
    urls = [u.strip() for u in sec["GOOGLE_ICS_URLS"].replace("\n", ",").split(",") if u.strip()]
    if not urls:
        out["Google Calendar"] = "Not set"
    for i, u in enumerate(urls, 1):
        label = "Google Calendar" + (f" {i}" if len(urls) > 1 else "")
        try:
            r = requests.get(u, timeout=20)
            out[label] = "OK" if r.ok and b"BEGIN:VCALENDAR" in r.content[:500] else f"Failed ({r.status_code})"
        except Exception as exc:
            out[label] = _friendly(exc)
    try:
        Mailchimp(sec["MAILCHIMP_API_KEY"]).ping()
        out["Mailchimp"] = "OK"
    except Exception as exc:
        out["Mailchimp"] = _friendly(exc)
    return out


def _history() -> list[dict]:
    rows = []
    for d in sorted(st.reports_dir().iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        rj = d / "report.json"
        if not rj.exists():
            continue
        try:
            data = json.loads(rj.read_text(encoding="utf-8"))
        except ValueError:
            continue
        issues = data.get("other_issues", []) + [i for e in data.get("events", []) for i in e.get("issues", [])]
        rows.append({"name": d.name, "subject": data.get("subject"), "events": len(data.get("events", [])),
                     "errors": sum(i["severity"] == "error" for i in issues),
                     "draft": bool(data.get("campaign")),
                     "modified": time.strftime("%b %d, %I:%M %p", time.localtime(rj.stat().st_mtime))})
    return rows[:30]


def _open_folder(p: Path) -> None:
    if sys.platform == "win32":
        os.startfile(p)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "EventRoundup"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _route(self) -> str | None:
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return None
        path = urlparse(self.path).path
        prefix = f"/{S.token}"
        if not (path == prefix or path.startswith(prefix + "/")):
            return None
        S.last_seen = time.time()
        return path[len(prefix):] or "/"

    def do_GET(self):
        route = self._route()
        if route is None:
            return self._send(404, b"Not found", "text/plain")
        if route == "/":
            return self._send(302, b"", "text/plain", {"Location": f"/{S.token}/app"})
        if route == "/app":
            html = (data_dir() / "ui" / "index.html").read_text(encoding="utf-8")
            return self._send(200, html.replace("__VERSION__", VERSION).encode(), "text/html; charset=utf-8",
                              {"Content-Security-Policy": "default-src 'self' 'unsafe-inline'; img-src * data:; "
                                                          "frame-src 'self'; connect-src 'self'"})
        if route == "/api/ping":
            return self._json({"ok": True, "app": "event-roundup"})
        if route == "/api/settings":
            return self._json(st.masked(st.load()))
        if route == "/api/status":
            return self._json(S.job or {})
        if route == "/api/history":
            return self._json(_history())
        if route.startswith("/static/"):
            rel = unquote(route[len("/static/"):])
            roots = {"brand": data_dir() / "brand", "fonts": data_dir() / "ui" / "fonts"}
            folder, _, name = rel.partition("/")
            base = roots.get(folder)
            if base is None or "/" in name or name.startswith("."):
                return self._send(404, b"Not found", "text/plain")
            target = (base / name).resolve()
            if target.parent != base.resolve() or not target.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = {"png": "image/png", "woff2": "font/woff2"}.get(target.suffix[1:], "application/octet-stream")
            return self._send(200, target.read_bytes(), ctype, {"Cache-Control": "max-age=86400"})
        if route.startswith("/reports/"):
            rel = unquote(route[len("/reports/"):])
            base = st.reports_dir().resolve()
            target = (base / rel).resolve()
            if base not in target.parents or not target.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            return self._send(200, target.read_bytes(), ctype)
        return self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        route = self._route()
        if route is None or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(404, b"Not found", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json({"error": "Bad request"}, 400)
        if route == "/api/settings":
            st.save(body)
            return self._json(st.masked(st.load()))
        if route == "/api/run":
            return self._json(_start_job(body, "run"))
        if route == "/api/suggest":
            return self._json(_start_job(body, "suggest"))
        if route == "/api/forget-choices":
            st.forget_choices()
            return self._json(st.masked(st.load()))
        if route == "/api/test":
            return self._json(_test_connections())
        if route == "/api/open-folder":
            _open_folder(st.reports_dir() / body["name"] if body.get("name") else st.reports_dir())
            return self._json({"ok": True})
        if route == "/api/quit":
            self._json({"ok": True})
            threading.Thread(target=S.server.shutdown, daemon=True).start()
            return None
        return self._send(404, b"Not found", "text/plain")


# ---------------------------------------------------------------- launch

def _existing_instance() -> str | None:
    lock = st.app_dir() / "running.json"
    if not lock.exists():
        return None
    try:
        info = json.loads(lock.read_text(encoding="utf-8"))
        url = f"http://127.0.0.1:{info['port']}/{info['token']}"
        with urllib.request.urlopen(url + "/api/ping", timeout=2) as r:
            if json.loads(r.read()).get("app") == "event-roundup":
                return url + "/app"
    except Exception:
        return None
    return None


def _idle_watchdog():
    while True:
        time.sleep(30)
        busy = S.job and not S.job.get("done")
        if not busy and time.time() - S.last_seen > IDLE_LIMIT:
            S.server.shutdown()
            return


def main(open_browser: bool = True, port: int = 0) -> None:
    logging.basicConfig(filename=str(st.app_dir() / "app.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    existing = _existing_instance()
    if existing:
        if open_browser:
            webbrowser.open(existing)
        return
    for candidate in ([port] if port else [8765, 8766, 8767, 0]):
        try:
            S.server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            break
        except OSError:
            continue
    actual = S.server.server_address[1]
    url = f"http://127.0.0.1:{actual}/{S.token}/app"
    lock = st.app_dir() / "running.json"
    lock.write_text(json.dumps({"port": actual, "token": S.token, "pid": os.getpid()}))
    try:
        os.chmod(lock, 0o600)
    except OSError:
        pass
    print(f"Event Roundup is running at {url}", flush=True) if sys.stdout else None
    threading.Thread(target=_idle_watchdog, daemon=True).start()
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        S.server.serve_forever()
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
