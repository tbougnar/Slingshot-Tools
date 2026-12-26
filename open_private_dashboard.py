"""Private tool: open the Slingshot owner dashboard.

This is the only supported way to open the dashboard. The server runs on
localhost only and requires a local secret token that this tool reads from a
gitignored local file.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import dashboard_auth  # noqa: E402

HOST = "127.0.0.1"
PORT = 8765
URL_BASE = f"http://{HOST}:{PORT}/"


def server_up() -> bool:
    try:
        req = urllib.request.Request(URL_BASE, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as r:
            # 401 is expected (token required) and means our server is up.
            return r.status in (200, 401)
    except Exception as e:
        # urllib raises HTTPError for 401; treat as up.
        try:
            from urllib.error import HTTPError

            if isinstance(e, HTTPError) and e.code in (401, 403):
                return True
        except Exception:
            pass
        return False


def start_server() -> None:
    if server_up():
        return
    py = sys.executable
    cmd = [py, str(ROOT / "dashboard_server.py"), "--host", HOST, "--port", str(PORT), "--no-open"]
    creationflags = 0
    startupinfo = None
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        startupinfo=startupinfo,
    )
    for _ in range(30):
        if server_up():
            return
        time.sleep(0.2)


def dashboard_url() -> str:
    token = dashboard_auth.get_or_create_token()
    return URL_BASE + "?token=" + token


def install_autostart() -> Path:
    """Install per-user login autostart (no admin)."""
    if os.name != "nt":
        raise SystemExit("Autostart install is implemented for Windows login.")
    startup = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    startup.mkdir(parents=True, exist_ok=True)
    cmd_path = startup / "Slingshot Private Dashboard.cmd"
    py = Path(sys.executable)
    # Use pythonw when available to avoid a visible terminal at login.
    pyw = py.with_name("pythonw.exe")
    runner = pyw if pyw.exists() else py
    content = (
        "@echo off\r\n"
        f'start "" "{runner}" "{ROOT / "open_private_dashboard.py"}" --ensure-running --no-open\r\n'
    )
    cmd_path.write_text(content, encoding="utf-8")
    return cmd_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Open the private Slingshot dashboard (owner only).")
    ap.add_argument("--no-open", action="store_true", help="Start/ensure server but do not open browser")
    ap.add_argument("--ensure-running", action="store_true", help="Only ensure server is running")
    ap.add_argument("--install-autostart", action="store_true", help="Install Windows login autostart for this user")
    ap.add_argument("--open", action="store_true", help="Open the dashboard in browser (default when no flags)")
    args = ap.parse_args()

    if args.install_autostart:
        path = install_autostart()
        print(f"[dashboard] autostart installed: {path}")

    start_server()

    should_open = (not args.no_open and not args.ensure_running) or args.open
    if should_open:
        url = dashboard_url()
        print("[dashboard] opening private dashboard")
        webbrowser.open(url)
    else:
        print(f"[dashboard] running at {URL_BASE} (private token required)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
