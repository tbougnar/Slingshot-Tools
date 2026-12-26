"""Native Windows shell for a Slingshot Tool.

Real native window (WebView2 via pywebview) showing the same single-file HTML:
no browser chrome, product name as the window title, and the company logo as the
window + taskbar icon instead of Python's.

The update check lives here rather than in the app, because the app is
forbidden from making network calls and that promise is worth more than a
convenience feature. See app_update.py.
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import webview

HERE = Path(__file__).resolve().parent
# When frozen with PyInstaller the app files live in the bundle's temp folder,
# so the customer does not need Python, pywebview, or the app folder installed.
BUNDLE = getattr(sys, "_MEIPASS", None)
BASE = Path(BUNDLE) if BUNDLE else HERE
APP = BASE / "app" / "index.html"
ICON_PNG = BASE / "app" / "icon.png"
ICON_ICO = BASE / "app" / "icon.ico"
WINDOW = None

# Make bundled updater modules importable in frozen and dev layouts.
for _p in (str(BASE), str(Path(getattr(sys, "executable", "") or "").resolve().parent), str(HERE)):
    if _p and _p not in sys.path:
        sys.path.insert(0, _p)

# Set to 0 to ship a build that never checks. The manifest is read from the
# installed bundle, not from the repo, so this works once frozen.
UPDATE_CHECK = os.environ.get("SLINGSHOT_UPDATE_CHECK", "1") not in (
    "0", "false", "no")


def _update_notice():
    """Whether to show the update UI, and what it should say.

    Every failure here returns nothing, because the window must open whether or
    not the check works. An app that cannot reach the update file is not a
    broken app, it is an app that opens.
    """
    if not UPDATE_CHECK:
        return None
    try:
        from importlib import import_module
        mod = import_module("app_update")
    except Exception:  # noqa: BLE001
        return None
    try:
        got = mod.check(BASE, slug=_meta_slug())
        if not got.get("update_available"):
            return None
        return got
    except Exception:  # noqa: BLE001
        return None


def _meta_slug() -> str:
    meta = BASE / "app" / "app.json"
    if not meta.exists():
        return ""
    try:
        return str(json.loads(
            meta.read_text(encoding="utf-8-sig")).get("slug") or "")
    except Exception:  # noqa: BLE001
        return ""


def _title():
    meta = BASE / "app" / "app.json"
    if meta.exists():
        try:
            return json.loads(meta.read_text(encoding="utf-8-sig")).get("title") or "Slingshot Tool"
        except Exception:  # noqa: BLE001
            pass
    return "Slingshot Tool"


def _download_file(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "slingshot-tools-updater"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    return dest


def _app_executable() -> str:
    # Frozen onedir exe path
    if getattr(sys, "frozen", False):
        return sys.executable
    # Dev fallback: relaunch launcher script if possible
    return sys.executable


def _relaunch_target() -> str:
    exe = _app_executable()
    if exe and Path(exe).exists():
        return exe
    return sys.executable


def _relaunch_command() -> str:
    """A cmd line that starts this exact install again after an update.

    Our shipped installers are not frozen PyInstaller apps: they install the
    launcher, the HTML and a small ``Start App.cmd``. Relaunching
    ``sys.executable`` used to start a bare pythonw.exe and show nothing, which
    made a successful update look like the app had vanished. The shortcut is
    the one thing we know is installed correctly for this app.
    """
    if getattr(sys, "frozen", False):
        exe = _relaunch_target()
        return f'start "" "{exe}"' if exe else ""
    install = Path(getattr(sys, "executable", "") or "").resolve().parent
    for candidate in (install / "Start App.cmd", HERE / "Start App.cmd"):
        if candidate.exists():
            return f'start "" "{candidate}"'
    launcher = HERE / "launcher.py"
    if launcher.exists():
        return f'start "" "{sys.executable}" "{launcher}"'
    return ""


def _spawn_updater(downloaded: Path, download_url: str) -> None:
    pid = os.getpid()
    launch = _relaunch_command()
    work = Path(tempfile.gettempdir()) / "slingshot-updates"
    work.mkdir(parents=True, exist_ok=True)
    error_log = work / "last-error.txt"
    is_installer = downloaded.suffix.lower() in (".exe", ".msi")

    if os.name == "nt":
        helper = work / f"apply-update-{pid}.cmd"
        lines = [
            "@echo off",
            "setlocal",
            f"set PID={pid}",
            ":waitloop",
            "timeout /t 1 /nobreak >nul",
            "tasklist /FI \"PID eq %PID%\" 2>nul | find \"%PID%\" >nul",
            "if %ERRORLEVEL%==0 goto waitloop",
        ]
        if is_installer:
            # The NSIS script is built with SilentInstall, so /S is the whole
            # experience: no wizard, no browser, no clicks. Never fall back to
            # the visible installer; a failed install must be reported in a log
            # and the old app must come back, not leave the customer stranded.
            lines += [
                f'"{downloaded}" /S',
                "if %ERRORLEVEL% NEQ 0 (",
                f'  echo update-install-failed > "{error_log}"',
                ")",
            ]
        else:
            lines += [f'"{downloaded}"']
        if launch:
            lines += [
                "timeout /t 2 /nobreak >nul",
                launch,
            ]
        lines += ["del \"%~f0\" >nul 2>&1", "endlocal"]
        helper.write_text("\r\n".join(lines), encoding="utf-8")
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["cmd", "/c", str(helper)], close_fds=True,
                         creationflags=creation)
    else:
        helper = work / f"apply-update-{pid}.sh"
        lines = [
            "#!/bin/sh",
            f"PID={pid}",
            "while kill -0 \"$PID\" 2>/dev/null; do sleep 1; done",
        ]
        if is_installer:
            lines += [f'"{downloaded}" /S >/dev/null 2>&1 || echo update-install-failed > "{error_log}"']
        else:
            lines += [f'"{downloaded}" >/dev/null 2>&1 || true']
        if launch:
            lines += ["sleep 2", launch.replace("start \"\" ", "") + " &"]
        lines += ['rm -f "$0"']
        helper.write_text("\n".join(lines), encoding="utf-8")
        try:
            os.chmod(helper, 0o755)
        except Exception:
            pass
        subprocess.Popen(["/bin/sh", str(helper)], close_fds=True)


class UpdateBridge:
    def check_update(self):
        """Let the app ask for a fresh update check on demand."""
        try:
            return _update_notice() or {"update_available": False}
        except Exception as e:  # noqa: BLE001
            return {"update_available": False, "error": str(e)}

    def apply_update(self, info=None):
        """Download and silently install an update. Never open a browser.

        The old fallback treated any URL without an .exe suffix as a product
        page and handed it to the browser. A signed Worker link deliberately
        has no suffix, and the result was a browser full of manual download
        steps. An update is now all-or-nothing: if the link is not a signed
        installer, return an error the loading screen can show instead.
        """
        try:
            info = info or {}
            url = str(info.get("download_url") or info.get("url") or "").strip()
            if not url:
                return {"ok": False,
                        "error": "No signed update link is published."}

            lower = url.lower().split("?")[0]
            signed_name = ""
            try:
                from importlib import import_module
                signed_name = import_module("app_update").signed_download_name(
                    url, info)
            except Exception:  # noqa: BLE001
                signed_name = ""
            if not lower.endswith((".exe", ".msi", ".zip")) and not signed_name:
                return {"ok": False,
                        "error": "This update link is not a signed installer."}

            name = signed_name or Path(lower).name or "Slingshot-Update.exe"
            dest_dir = Path(tempfile.gettempdir()) / "slingshot-updates"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / name
            _download_file(url, dest)
            # The updater keeps only the newest installers, so a long-lived
            # machine does not fill %TEMP% with every release it ever saw.
            try:
                old = sorted(
                    (p for p in dest_dir.glob("*.exe") if p.resolve() != dest.resolve()),
                    key=lambda p: p.stat().st_mtime, reverse=True)
                for stale in old[1:]:
                    stale.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            _spawn_updater(dest, url)

            def _quit():
                time.sleep(0.5)
                try:
                    if WINDOW is not None:
                        WINDOW.destroy()
                except Exception:
                    pass
                os._exit(0)

            threading.Thread(target=_quit, daemon=True).start()
            return {"ok": True, "downloaded": str(dest)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}


def _icon_file():
    """A .ico for the window. pywebview on Windows only honours an icon passed
    to webview.start(), and an .ico built once from the app logo is the only
    reliable way to stop the title bar and taskbar from showing pythonw.exe."""
    if ICON_ICO.exists():
        return str(ICON_ICO)
    if not ICON_PNG.exists():
        return None
    try:
        from PIL import Image
        tmp = BASE / "app" / "_icon.ico"
        if not tmp.exists() or tmp.stat().st_mtime < ICON_PNG.stat().st_mtime:
            Image.open(ICON_PNG).convert("RGBA").save(
                tmp, sizes=[(256, 256), (128, 128), (64, 64),
                            (48, 48), (32, 32), (16, 16)])
        return str(tmp)
    except Exception:  # noqa: BLE001
        return None


def _apply_icon(hwnd):
    """Windows draws the taskbar/titlebar icon from the process image, which is
    pythonw.exe. Override it with our own logo."""
    ico = None
    if ICON_ICO.exists():
        ico = str(ICON_ICO)
    elif ICON_PNG.exists():
        try:
            from PIL import Image
            tmp = BASE / "app" / "_icon.ico"
            Image.open(ICON_PNG).convert("RGBA").save(
                tmp, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
            ico = str(tmp)
        except Exception:  # noqa: BLE001
            ico = None
    if not ico or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        hicon = user32.LoadImageW(None, ico, 1, 0, 0, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if hicon:
            user32.SendMessageW(hwnd, 0x0080, 0, hicon)   # WM_SETICON, ICON_SMALL
            user32.SendMessageW(hwnd, 0x0081, 0, hicon)   # WM_SETICON, ICON_BIG
            user32.SendMessageW(hwnd, 0x0082, 0, hicon)   # WM_SETICON, ICON_SMALL2
    except Exception:  # noqa: BLE001
        pass


def main():
    global WINDOW
    if not APP.exists():
        print(f"missing {APP}", file=sys.stderr)
        return 1

    api = UpdateBridge()
    window = webview.create_window(
        title=_title(),
        url=APP.as_uri(),          # <-- the actual app; without this it is blank
        width=1180,
        height=820,
        min_size=(760, 560),
        js_api=api,
    )
    WINDOW = window

    def on_loaded():
        try:
            native = getattr(window, "native", None)
            handle = getattr(native, "Handle", None)
            if handle is not None:
                _apply_icon(int(handle))
        except Exception:  # noqa: BLE001
            pass
        # the update UI is triggered here, after the app has drawn, so the app
        # never has to know the network exists
        notice = _update_notice()
        if notice:
            try:
                window.evaluate_js(
                    f"window.__slingshotUpdate && "
                    f"window.__slingshotUpdate({json.dumps(notice)})")
            except Exception:  # noqa: BLE001
                pass

    try:
        window.events.loaded += on_loaded
    except Exception:  # noqa: BLE001
        pass

    try:
        webview.start(icon=_icon_file())
    except Exception as e:  # noqa: BLE001
        print(f"native window unavailable ({e}); falling back to the browser",
              file=sys.stderr)
        import webbrowser
        webbrowser.open(APP.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())