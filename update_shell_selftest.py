"""Offline checks for the shared app shell, release levels and signed updates.

    python update_shell_selftest.py
"""
from __future__ import annotations

import base64
import inspect
import json
import sys
import tempfile
import types
from pathlib import Path

# The launcher's GUI dependency is not a test dependency. Stub it so the
# updater logic can be checked on a machine without pywebview installed.
sys.modules.setdefault("webview", types.ModuleType("webview"))

import app_shell
import app_update
import native_launcher as launcher
import release_links as links
import release_level
import settings_classifier
import update_state as us
import weekly_update as wu
import worker_releases as store

fails = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


print("\nTHE SHARED SHELL AND TOP BAR\n")
with tempfile.TemporaryDirectory() as td:
    page = Path(td) / "index.html"
    page.write_text(
        "<!DOCTYPE html><html><head><title>x</title></head>"
        "<body><main><button id='theme-toggle'>Toggle theme</button>"
        "<button id='export-data'>Export my data</button>"
        "<button id='about-app'>About</button></main></body></html>",
        encoding="utf-8")
    controls = app_shell.controls_from_html(page.read_text(encoding="utf-8"))
    check("the scan finds the app's own controls", len(controls) == 3,
          ", ".join(c["id"] for c in controls))
    groups = settings_classifier.classify(controls, allow_ai=False)
    check("fixed rules group the controls",
          groups.get("theme-toggle") == "Personalisation"
          and groups.get("export-data") == "Data"
          and groups.get("about-app") == "About app")
    check("a first shell inject works", app_shell.inject(
        page, brand="PassPal", version="1.2.0", groups=groups))
    html = page.read_text(encoding="utf-8")
    check("the top bar carries the real brand and version",
          'class="ss-brand">PassPal' in html and ">v1.2.0<" in html)
    check("the logo is local, not a web link",
          'src="data:image/png;base64,' in html and "http" not in html)
    check("the retired Settings window is gone",
          'slingshot-settings' not in html and 'ss-modal' not in html
          and 'slingshot-settings-open' not in html)
    css_at = html.find('<style id="slingshot-shell-css">')
    css_end = html.find("</style>", css_at)
    shell_at = html.find('<div id="slingshot-shell">')
    check("the shell styles stay inside their own style block",
          css_at >= 0 and css_end > css_at and shell_at > css_end,
          f"style {css_at}-{css_end}, shell {shell_at}")
    check("the shell markup comes after the app's body opens",
          shell_at > html.lower().find("<body"))
    check("the update button is dark red and theme aware",
          "--ss-red: #78171D" in html
          and "--ss-red-fg: #1B1514" in html
          and 'html[data-theme="light"]' in html)
    check("the version sits on the far side of the logo",
          html.find('class="ss-brand"') < html.find('id="ss-copy-details"'))
    check("the theme follows the system light/dark setting",
          "prefers-color-scheme: dark" in html
          and "applySystem" in html
          and html.find("prefers-color-scheme") < html.find("<body"))
    check("an update takes the version's place in the top bar",
          "ss-update-live" in app_shell.CSS
          and "#slingshot-update-panel" in app_shell.CSS
          and 'id="slingshot-update"' not in html)
    check("the update button cannot show when there is no update",
          "#slingshot-update[hidden]" in app_shell.CSS
          and "display: none !important" in app_shell.CSS)
    check("the version pill ignores the tool's full-width button rule",
          "width: auto !important; flex: 0 0 auto;" in app_shell.CSS
          and "#slingshot-update-btn, #slingshot-update-download" in app_shell.CSS)
    check("the tested Copy app details feature is present",
          "ss-copy-details" in html and "Copy app details" in html
          and "copyDetails" in html)
    check("the copy feature cannot log a clipboard permission error",
          "navigator.clipboard" not in html and "execCommand('copy')" in html)
    check("a second inject changes nothing", not app_shell.inject(
        page, brand="PassPal", version="1.2.0", groups=groups))
    check("the app content survived", "<main>" in html)

print("\nRELEASE LEVELS FOLLOW THE CHANGE\n")
check("a fix is a patch", release_level.fallback("fix a crash") == "patch")
check("a theme is a minor", release_level.fallback("add liquid glass theme") == "minor")
check("a rebuild is a major",
      release_level.fallback("whole interface rebuild") == "major")
check("patch stays inside one minor",
      us.bump("1.2.9", release_level.fallback("small fix")) == "1.2.10")
check("minor clears the patch", us.bump("1.2.9", "minor") == "1.3.0")
check("major clears minor and patch", us.bump("1.2.9", "major") == "2.0.0")

print("\nSIGNED UPDATE LINKS\n")
secret = "test-only-secret"
tok = links.signed_token("unit-converter", "1.0.1", "file123",
                         secret=secret, now=1_000_000)
check("a token is slug, version and file scoped", tok.count(".") == 1)
check("the same release signs the same way",
      tok == links.signed_token("unit-converter", "1.0.1", "file123",
                                secret=secret, now=1_000_000))
check("a different file cannot reuse the token",
      tok != links.signed_token("unit-converter", "1.0.1", "file999",
                                secret=secret, now=1_000_000))
url = links.signed_url("https://updates.example.com/download",
                       "unit-converter", tok)
check("the endpoint gets the documented query",
      url.startswith("https://updates.example.com/download?slug=unit-converter&token="))
check("a missing release store refuses to announce an update",
      store.publish([]) == 1)
check("a signed Worker URL is treated as an installer",
      app_update.signed_download_name(
          url, {"slug": "unit-converter", "latest": "1.0.1"})
      == "unit-converter-1.0.1.exe")
check("a product page is not treated as an installer",
      app_update.signed_download_name(
          "https://slingshot-tools.itch.io/unit-converter", {}) == "")

print("\nTHE PRIVATE WORKER BUNDLE\n")
with tempfile.TemporaryDirectory() as td:
    paid = Path(td) / "paid"
    own = paid / "unit-converter"
    own.mkdir(parents=True)
    raw = b"MZ" + b"Nullsoft" + bytes(range(256)) * 300
    exe = own / "SlingshotTool-unit-converter-Setup.exe"
    exe.write_bytes(raw)
    one = [{"slug": "unit-converter", "title": "Unit converter",
            "version": "1.0.1"}]
    real_paid = store.PAID
    try:
        store.PAID = paid
        entries = store.entries_for(one)
        access = store.token_map(entries, secret="test-only-secret",
                                 now=1_000_000)
        module = store.module_source(entries, access)
    finally:
        store.PAID = real_paid
    key = next(iter(entries))
    token = next(iter(access))
    check("the bundle key names the app and version",
          key.startswith("unit-converter-1.0.1-"))
    check("the bundle carries the exact installer bytes",
          base64.b64encode(raw).decode("ascii") in module)
    check("the bundle is a real ES module",
          module.lstrip().startswith("//") and "export default {" in module)
    check("the bundle carries the exact tokens, not a secret",
          "export const access = {" in module and token in module
          and "test-only-secret" not in module)
    check("a token names one file, one app and an expiry",
          access[token]["fileId"] == key
          and access[token]["slug"] == "unit-converter"
          and access[token]["expires"] == 1_000_000 + 30 * 86400)
    check("an empty bundle is still valid JavaScript",
          store.module_source({}).strip().endswith("export default {};"))
    exe.rename(own / "real.exe")
    (own / "fake-Setup.exe").write_bytes(b"MZ" + b"x" * 60_000)
    try:
        store.PAID = paid
        refused = False
        try:
            store.entries_for(one)
        except ValueError:
            refused = True
    finally:
        store.PAID = real_paid
    check("a file that is not NSIS is not bundled", refused)

print("\nA RELEASE MUST PROVE ITSELF LIVE\n")
_real_health = store.health
_real_urlopen = store.urllib.request.urlopen


class _Ok:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


try:
    store.health = lambda public: {"tokens": 1, "prefixes": ["abcdef"]}
    store.urllib.request.urlopen = lambda req, timeout=0: _Ok()
    live, why = store.verify_live(
        "https://updates.example.com",
        {"unit-converter":
         "https://updates.example.com?slug=unit-converter&token=abcdefXYZ"}, 1,
        attempts=1)
    check("a matching live release passes", live)
    live, why = store.verify_live(
        "https://updates.example.com",
        {"unit-converter":
         "https://updates.example.com?slug=unit-converter&token=zzzzzzXYZ"}, 1,
        attempts=1)
    check("a manifest with stale tokens is refused", not live)
    store.health = lambda public: {"tokens": 0, "prefixes": []}
    live, why = store.verify_live(
        "https://updates.example.com",
        {"unit-converter":
         "https://updates.example.com?slug=unit-converter&token=abcdefXYZ"}, 1,
        attempts=1)
    check("a Worker without the release is refused", not live)
finally:
    store.health = _real_health
    store.urllib.request.urlopen = _real_urlopen

print("\nWEDNESDAY PLANS REAL BUILDS\n")
apps = [{"slug": "unit-converter", "title": "Unit converter",
         "tier": "full", "price": 3.0, "version": "1.0.0",
         "itch_url": "https://slingshot-tools.itch.io/unit-converter",
         "blurb": "convert units"}]
plans = wu.plan(apps, allow_ai=False)
check("a plan names an app and a new version",
      plans[0]["slug"] == "unit-converter" and us.is_newer(plans[0]["to"], "1.0.0"))
check("an offline plan has a feature brief", len(plans[0]["feature"]) > 20)
check("the offline brief describes the shipped shell feature",
      wu.SAFE_BRIEF in plans[0]["feature"])
_real_root, _real_paid = wu.ROOT, wu.PAID
try:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        paid = root / "paid"
        own = paid / "unit-converter"
        own.mkdir(parents=True)
        exe = own / "SlingshotTool-unit-converter-Setup.exe"
        exe.write_bytes(b"MZ" + b"Nullsoft" + b"x" * 60_000)
        wu.ROOT, wu.PAID = root, paid
        check("the builder's installer name is accepted",
              wu.installer_for("unit-converter") == exe)
        exe.unlink()
        fake = own / "fake-Setup.exe"
        fake.write_bytes(b"MZ" + b"x" * 60_000)
        check("a file that is not NSIS is refused",
              wu.installer_for("unit-converter") is None)
finally:
    wu.ROOT, wu.PAID = _real_root, _real_paid
try:
    wu.targets([{"slug": "x", "tier": "full"}], "unit-converter")
    refused = False
except RuntimeError:
    refused = True
check("a missing published app is refused", refused)

print("\nONE CLICK: LOADING SCREEN, SILENT INSTALL, AUTOMATIC RESTART\n")
apply_src = inspect.getsource(launcher.UpdateBridge.apply_update)
check("the updater never opens a browser",
      "webbrowser.open(" not in apply_src and '"opened": True' not in apply_src)
check("a non-installer link is refused, not shown as a page",
      "This update link is not a signed installer." in apply_src)
banner = app_update.BANNER_HTML
check("a loading screen covers the app during an update",
      "slingshot-update-loading" in banner
      and "Installing update and restarting" in banner)
check("the loading screen paints before the bridge blocks",
      "setTimeout(r, 60)" in banner)
check("a failed update hides the loader and re-enables the button",
      "hideLoading();" in banner and "dl.disabled=false;" in banner)
check("the loading screen cannot ignore its hidden attribute",
      "display:none !important" in banner)
check("the window asks pywebview for the app icon, not pythonw's",
      "webview.start(icon=_icon_file())" in inspect.getsource(launcher))
nsi = (Path(__file__).resolve().parent / "make_app.py").read_text(
    encoding="utf-8")
check("the installer is silent, so no wizard can appear",
      "SilentInstall silent" in nsi and "SilentUnInstall silent" in nsi)
check("Add/Remove Programs shows the version that was built",
      '"DisplayVersion" "__VERSION__"' in nsi
      and '.replace("__VERSION__", str(concept.get("version")' in nsi)
check("the no-Python fallback finds the real Edge executable",
      '"%ProgramFiles%\\\\Microsoft\\\\Edge\\\\Application\\\\msedge.exe"' in nsi
      and '%Microsoft%' not in nsi)
check("the start command checks pywebview before choosing Python",
      'pythonw -c "import webview"' in nsi
      and 'python  -c "import webview"' in nsi)
check("the installer ships the icon the window needs",
      'shutil.copy2(ico, app_dir / "app" / "icon.ico")' in nsi)
check("every rebuild uses the fixed paid design",
      all(token in app_shell.CSS for token in (
          "--bg: #14100F", "--accent: #C1272D",
          "system-ui, -apple-system", "border-radius: 12px !important",
          "backdrop-filter: blur(14px) saturate(160%)")))
check("the shell carries the quiet full-edition footer",
      'class="ss-footer">Full edition · Offline · No tracking' in
      app_shell.shell_html("Demo", "1.0.0", {}))

with tempfile.TemporaryDirectory() as td:
    old_page = Path(td) / "old.html"
    old_page.write_text(
        "<!DOCTYPE html><html><head></head><body>\n"
        "<!-- Slingshot Tools update notice. -->\n"
        '<div id="slingshot-update"><button id="slingshot-update-download">'
        "Download</button></div>\n"
        "<script>var oldBanner=1;</script>\n"
        "<main>the tool</main></body></html>", encoding="utf-8")
    check("a pinned old banner is refreshed on rebuild",
          app_update.inject(old_page))
    refreshed = old_page.read_text(encoding="utf-8")
    check("the shipped HTML has the real loading screen",
          'id="slingshot-update-loading"' in refreshed
          and "var oldBanner" not in refreshed)
    check("the refreshed banner stays idempotent",
          not app_update.inject(old_page))
    check("the tool markup survived the banner refresh",
          "<main>the tool</main>" in refreshed)

with tempfile.TemporaryDirectory() as td:
    real_here = launcher.HERE
    real_gettempdir = launcher.tempfile.gettempdir
    real_popen = launcher.subprocess.Popen
    launch_calls = []

    class _NoProcess:
        def __init__(self, args, **kwargs):
            launch_calls.append(args)

    install = Path(td) / "install"
    install.mkdir()
    (install / "Start App.cmd").write_text("@echo off\n", encoding="utf-8")
    fake_exe = Path(td) / "update.exe"
    fake_exe.write_bytes(b"MZ")
    launcher.HERE = install
    launcher.tempfile.gettempdir = lambda: td
    launcher.subprocess.Popen = _NoProcess
    try:
        relaunch = launcher._relaunch_command()
        launcher._spawn_updater(fake_exe, "https://example.test/?token=x")
        helper_path = next((Path(td) / "slingshot-updates").glob(
            "apply-update-*.cmd"))
        helper = helper_path.read_text(encoding="utf-8")
    finally:
        launcher.HERE = real_here
        launcher.tempfile.gettempdir = real_gettempdir
        launcher.subprocess.Popen = real_popen
    check("an installed app relaunches through its own Start App.cmd",
          "Start App.cmd" in relaunch and relaunch.startswith('start ""'))
    check("the background helper installs with /S only",
          f'"{fake_exe}" /S' in helper and "webbrowser" not in helper)
    check("a failed silent install is logged, not shown as a wizard",
          "update-install-failed" in helper
          and f'\n  "{fake_exe}"\n' not in helper)
    check("the helper restarts the app after the installer exits",
          "Start App.cmd" in helper and len(launch_calls) == 1)

print()
if fails:
    print(f"FAILURES: {len(fails)} ({', '.join(fails)})")
    raise SystemExit(1)
print("FAILURES: none")
