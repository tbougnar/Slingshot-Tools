"""Serve the private dashboard on localhost only.

This binds to 127.0.0.1 so only this PC can access it. Requests from
non-loopback addresses are rejected as a defense in depth.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import dashboard_auth
import make_dashboard
import manager_service


LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def is_loopback(addr: str) -> bool:
    if not addr:
        return False
    addr = addr.strip().lower()
    if addr in LOOPBACK:
        return True
    if addr.startswith("::ffff:"):
        return addr.split("::ffff:", 1)[1] in LOOPBACK
    return False


class Handler(BaseHTTPRequestHandler):
    server_version = "SlingshotDashboard/1.0"

    def _allowed(self) -> bool:
        client = (self.client_address[0] if self.client_address else "") or ""
        return is_loopback(client)

    def _authorized(self, parsed) -> bool:
        # The token is required so random local processes/ports scans cannot
        # read the dashboard by guessing localhost:port.
        qs = parse_qs(parsed.query or "")
        token = (qs.get("token") or [""])[0]
        if dashboard_auth.verify(token):
            return True
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return dashboard_auth.verify(auth[7:].strip())
        return False

    def _deny(self, code: int, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except Exception:
            n = 0
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def do_GET(self):  # noqa: N802
        if not self._allowed():
            self._deny(403, "Forbidden")
            return
        parsed = urlparse(self.path)
        if not self._authorized(parsed):
            self._deny(401, "Unauthorized. Open this dashboard with the private Slingshot Dashboard tool.")
            return

        if parsed.path in ("/", "/index.html", "/dashboard", "/dashboard.html"):
            try:
                body = make_dashboard.build_dashboard_html(dashboard_auth.get_or_create_token()).encode("utf-8")
            except Exception as e:
                msg = f"Dashboard error: {e}".encode("utf-8", "replace")
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # JSON APIs (local-only + token protected)
        try:
            if parsed.path == "/api/snapshot":
                self._json(200, manager_service.manager_snapshot())
                return
            if parsed.path == "/api/comments":
                self._json(200, manager_service.all_comments())
                return
            if parsed.path == "/api/impressions":
                self._json(200, {"items": manager_service.platform_impressions()})
                return
            if parsed.path == "/api/brain":
                import manager_brain
                self._json(200, manager_brain.load_brain())
                return
            if parsed.path == "/api/chat":
                import manager_brain
                self._json(200, manager_brain.load_chat())
                return
            if parsed.path == "/api/queues":
                self._json(200, {"publish": manager_service.load_publish_queue(), "security": manager_service.load_manager_state()})
                return
        except Exception as e:
            self._json(500, {"ok": False, "error": str(e)})
            return

        self.send_error(404, "Not Found")

    def do_POST(self):  # noqa: N802
        if not self._allowed():
            self._deny(403, "Forbidden")
            return
        parsed = urlparse(self.path)
        if not self._authorized(parsed):
            self._deny(401, "Unauthorized")
            return
        data = self._read_json()
        try:
            if parsed.path == "/api/chat":
                msg = str(data.get("message") or "").strip()
                if not msg:
                    self._json(400, {"ok": False, "error": "message required"})
                    return
                self._json(200, manager_service.ai_chat_reply(msg))
                return
            if parsed.path == "/api/learn":
                self._json(200, manager_service.learn_now(live=True))
                return
            if parsed.path == "/api/security/scan":
                self._json(200, manager_service.scan_security())
                return
            if parsed.path == "/api/security/queue-github":
                ids = data.get("ids") if isinstance(data.get("ids"), list) else None
                self._json(200, manager_service.queue_security_for_github(ids))
                return
            if parsed.path == "/api/publish/queue":
                q = manager_service.load_publish_queue()
                item = {
                    "id": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y%m%d%H%M%S"),
                    "created": manager_service._now(),
                    "type": "social_publish",
                    "status": "queued",
                    "platforms": data.get("platforms") or [],
                    "title": str(data.get("title") or "")[:200],
                    "description": str(data.get("description") or "")[:2000],
                    "link": str(data.get("link") or "https://tbougnar.github.io/Slingshot-Tools/")[:500],
                    "note": "Queued locally. Actual posting requires platform API credentials/connectors; no secrets stored here.",
                }
                q.setdefault("items", []).append(item)
                manager_service.save_publish_queue(q)
                self._json(200, {"ok": True, "item": item})
                return
            if parsed.path == "/api/build-app":
                plan = manager_service.get_active_plan()
                if not plan:
                    self._json(400, {"ok": False, "error": "No active app plan. Chat: 'make an app ...' first."})
                    return
                result = manager_service.run_local_build(plan)
                plan["last_build"] = {"at": manager_service._now(), "ok": result.get("ok"), "code": result.get("code")}
                plan["status"] = "built" if result.get("ok") else "ready"
                manager_service._save_active_plan(plan)
                self._json(200, result)
                return
            if parsed.path == "/api/app-plan/new":
                msg = str(data.get("message") or "new app")
                plan = manager_service.start_app_plan(msg)
                self._json(200, {"ok": True, "plan": plan})
                return
        except Exception as e:
            self._json(500, {"ok": False, "error": str(e)})
            return
        self._json(404, {"ok": False, "error": "Not found"})

    def log_message(self, fmt, *args):  # quieter
        client = self.client_address[0] if self.client_address else "?"
        sys.stdout.write(f"[dashboard] {client} - {fmt % args}\n")


class LocalOnlyServer(ThreadingHTTPServer):
    # Bind is controlled by caller; this keeps address reuse convenient.
    allow_reuse_address = True


def main() -> int:
    ap = argparse.ArgumentParser(description="Serve private dashboard on localhost only")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (keep 127.0.0.1 for local-only)")
    ap.add_argument("--port", type=int, default=8765, help="Port to listen on")
    ap.add_argument("--no-open", action="store_true", help="Do not open browser automatically")
    args = ap.parse_args()

    host = args.host
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("[dashboard] refusing to bind to non-localhost address. Use 127.0.0.1 to keep it private.")
        return 2
    if host == "localhost":
        host = "127.0.0.1"

    try:
        httpd = LocalOnlyServer((host, args.port), Handler)
    except OSError as e:
        print(f"[dashboard] could not start server: {e}")
        return 1

    url = f"http://127.0.0.1:{args.port}/"
    print(f"[dashboard] private dashboard running at {url}")
    print("[dashboard] accessible only from this PC (localhost). Press Ctrl+C to stop.")
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[dashboard] stopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
