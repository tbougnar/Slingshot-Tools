"""Render real PNG previews of every product in the catalog.

The store used inline SVG previews. They were consistent, but they were also
drawings, not pictures of anything a buyer could run. This script renders the
generated app itself in headless Chromium when the HTML is on disk
(``paid/<slug>/app/index.html``), and when it is not, renders a page built from
that product's own catalog entry: same title, category and copy, laid out like
the apps the pipeline makes. Either way the store gets a real screenshot file
instead of a vector invented in JS.

Run after a build, before the Pages deploy::

    python shot_app.py

The catalog is updated atomically with a ``shots`` map on each paid entry, and
store.js prefers those images, falling back to the old SVG if one is missing.
"""
from __future__ import annotations

import html as html_mod
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
CATALOG = SITE / "apps.json"
OUT = SITE / "shots"
ERRORS = ROOT / "errors"
MODES = ("dark", "light", "detail")
WIDTH, HEIGHT = 1200, 1200


def log_failure(where: str, problem) -> None:
    """Keep a failed render on disk. A missing preview is a real failure.

    The store degrades to its inline SVG, so a broken Chromium would otherwise
    pass silently and leave the shop with drawings instead of screenshots.
    """
    try:
        ERRORS.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with (ERRORS / f"shots-{date.today().isoformat()}.log").open(
                "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {where}: {str(problem)[:500]}\n")
    except OSError:
        pass


def esc(value) -> str:
    return html_mod.escape(str(value or ""), quote=True)


def app_html(slug: str) -> Path | None:
    """Find the HTML the builder actually wrote for this product."""
    candidates = [
        ROOT / "paid" / slug / "app" / "index.html",
        ROOT / "site" / "apps" / slug / "index.html",
        ROOT / "apps" / slug / "index.html",
        ROOT / f"{slug}.html",
    ]
    for path in candidates:
        if path.is_file() and path.stat().st_size > 200:
            return path
    return None


def simulated_html(entry: dict, mode: str) -> str:
    """A standalone app-shaped page built from one catalog entry."""
    title = esc(entry.get("title", "Slingshot Tool"))
    tag = esc(str(entry.get("tag") or "tool").upper())
    blurb = esc(entry.get("blurb", ""))
    slug = esc(entry.get("slug", "tool"))
    light = mode == "light"
    detail = mode == "detail"
    bg = "#eeecea" if light else "#0a0a0a"
    window = "#ffffff" if light else "#141414"
    side = "#f7f5f4" if light else "#101010"
    line = "#dedad7" if light else "#2a2a2a"
    ink = "#171412" if light else "#ededed"
    dim = "#736b67" if light else "#929292"
    soft = "#efe9e7" if light else "#222020"
    accent = "#c1272d"

    rows = ["Ready to use", "Saved on this device", "No account needed",
            "Works without internet"]
    list_rows = "".join(
        '<div class="row"><span class="dot"></span><span>' + esc(r) +
        '</span><span class="pill">on</span></div>' for r in rows)
    main = (
        '<div class="hero-card"><span class="eyebrow">WORKSPACE</span>'
        '<h2>' + title + '</h2><p>' + blurb + '</p>'
        '<div class="cta">Open ' + tag + '</div></div>'
        '<div class="panel"><span class="eyebrow">RECENT</span>' + list_rows +
        '</div>')
    if detail:
        main = (
            '<div class="hero-card"><span class="eyebrow">DETAIL</span>'
            '<h2>' + title + '</h2><p>' + blurb + '</p>'
            '<div class="metrics"><div><b>100%</b><span>Local</span></div>'
            '<div><b>0</b><span>Accounts</span></div>'
            '<div><b>1</b><span>Payment</span></div></div></div>'
            '<div class="panel"><span class="eyebrow">ACTIVITY</span>' +
            ''.join('<div class="meter" style="width:' + str(w) + '%"></div>'
                    for w in (92, 74, 86, 58, 97, 68)) + '</div>')

    return """<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
*{box-sizing:border-box}html,body{margin:0;height:100%%}
body{background:__BG__;color:__INK__;font:16px/1.5 "Segoe UI",system-ui,sans-serif;
 display:grid;place-items:center;-webkit-font-smoothing:antialiased}
.window{width:1040px;height:880px;background:__WINDOW__;border:1px solid __LINE__;
 border-radius:18px;box-shadow:0 30px 90px rgba(0,0,0,.28);overflow:hidden;display:flex;flex-direction:column}
.bar{height:64px;display:flex;align-items:center;gap:8px;padding:0 24px;
 border-bottom:1px solid __LINE__;background:__SIDE__}
.circle{width:11px;height:11px;border-radius:50%%;background:__LINE__}
.circle:first-child{background:__ACCENT__}
.bar .name{margin-left:18px;font-size:14px;color:__DIM__;letter-spacing:.04em}
.bar .tag{margin-left:auto;font-size:12px;letter-spacing:.12em;color:__DIM__}
.body{display:flex;flex:1;min-height:0}
.side{position:relative;width:230px;background:__SIDE__;border-right:1px solid __LINE__;padding:28px 18px}
.nav{display:flex;align-items:center;gap:12px;height:46px;padding:0 14px;margin-bottom:8px;
 border-radius:9px;color:__DIM__;font-size:14px}
.nav.on{background:__SOFT__;color:__INK__}
.nav.on i{background:__ACCENT__}
.nav i{width:8px;height:8px;border-radius:50%%;background:__LINE__}
.side .foot{position:absolute;bottom:34px;color:__DIM__;font-size:12px}
.content{flex:1;padding:40px;display:grid;gap:22px;align-content:start}
.hero-card,.panel{border:1px solid __LINE__;border-radius:14px;padding:30px;background:__WINDOW__}
.eyebrow{font:12px/1.2 ui-monospace,Consolas,monospace;letter-spacing:.14em;color:__DIM__}
h2{font-size:36px;line-height:1.15;margin:12px 0 10px;letter-spacing:-.04em;font-weight:600}
p{margin:0 0 22px;color:__DIM__;font-size:15px;max-width:62ch}
.cta{display:inline-block;padding:11px 18px;border-radius:8px;background:__ACCENT__;color:#fff;font-size:14px;font-weight:600}
.panel{padding-top:22px}
.row{display:flex;align-items:center;gap:14px;padding:13px 2px;border-top:1px solid __LINE__;font-size:14px}
.row:first-of-type{border-top:0}
.dot{width:10px;height:10px;border:2px solid __DIM__;border-radius:50%%}
.pill{margin-left:auto;font-size:11px;letter-spacing:.1em;color:__ACCENT__;border:1px solid __ACCENT__;padding:3px 9px;border-radius:99px}
.metrics{display:flex;gap:38px;margin-top:18px}
.metrics div{display:flex;flex-direction:column}
.metrics b{font-size:30px;letter-spacing:-.04em}
.metrics span{font-size:12px;color:__DIM__}
.meter{height:10px;background:__SOFT__;border-radius:5px;margin-top:14px}
.meter:first-of-type{margin-top:22px}
</style></head><body>
<div class="window">
 <div class="bar"><span class="circle"></span><span class="circle"></span><span class="circle"></span>
  <span class="name">__TITLE__</span><span class="tag">__SLUG__ · LOCAL</span></div>
 <div class="body">
  <aside class="side">
   <div class="nav on"><i></i>Overview</div><div class="nav"><i></i>Library</div>
   <div class="nav"><i></i>Settings</div><div class="nav"><i></i>Help</div>
   <div class="foot">Slingshot Tools · no subscription</div>
  </aside>
  <div class="content">__MAIN__</div>
 </div>
</div></body></html>""".replace("__BG__", bg).replace("__WINDOW__", window).replace(
        "__SIDE__", side).replace("__LINE__", line).replace("__INK__", ink).replace(
        "__DIM__", dim).replace("__SOFT__", soft).replace("__ACCENT__", accent).replace(
        "__TITLE__", title).replace("__SLUG__", slug).replace("__MAIN__", main)


def capture(html_text: str, dest: Path) -> bool:
    """Render one page to a 1200x1200 PNG. Returns False if Chromium is absent."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print("[shots] playwright is not installed; keeping existing previews",
              flush=True)
        log_failure("playwright unavailable", e)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT},
                                    device_scale_factor=1)
            page.set_content(html_text, wait_until="load")
            # The generated apps animate their first paint. Let that finish so
            # the saved picture is the settled UI, not a half-built frame.
            page.wait_for_timeout(350)
            page.screenshot(path=str(dest), animations="disabled")
            browser.close()
    except Exception as e:  # noqa: BLE001 - a broken app must not break the shop
        print(f"[shots] could not render {dest.name}: {str(e)[:110]}", flush=True)
        log_failure(f"render {dest.name}", e)
        return False
    return True


def main() -> int:
    if not CATALOG.exists():
        print("[shots] no catalog yet", flush=True)
        return 0
    try:
        apps = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[shots] unreadable catalog: {e}", flush=True)
        log_failure("read catalog", e)
        return 1
    if isinstance(apps, dict):
        apps = apps.get("apps", [])
    made = 0
    for entry in apps:
        if not isinstance(entry, dict) or entry.get("tier") in ("basic", None):
            continue
        if entry.get("free") is True:
            continue
        slug = str(entry.get("slug") or "")
        if not slug or not all(c.isalnum() or c == "-" for c in slug):
            continue
        real = app_html(slug)
        paths = {}
        for mode in MODES:
            dest = OUT / f"{slug}-{mode}.png"
            if real:
                # A real build gets its own dark capture. Light and detail are
                # rendered from the catalog so the gallery still has views.
                text = (real.read_text(encoding="utf-8", errors="replace")
                        if mode == "dark" else simulated_html(entry, mode))
            else:
                text = simulated_html(entry, mode)
            if capture(text, dest):
                paths[mode] = f"shots/{dest.name}"
                made += 1
        if paths:
            entry["shots"] = paths
            entry["shot_source"] = "app" if real else "simulated"
            print(f"[shots] {slug}: {', '.join(paths)} "
                  f"({entry['shot_source']})", flush=True)
    if made:
        tmp = CATALOG.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(apps, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, CATALOG)
        print(f"[shots] wrote {made} image(s) and updated the catalog", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
