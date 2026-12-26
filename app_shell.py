"""The shared Slingshot shell for a paid desktop app.

The AI writes the tool itself; this module adds the parts every app must share
and must not get wrong on its own:

* a compact top bar with the local logo on the left and the small app version
  on the right; clicking the version copies the app details
* the system light/dark theme, applied before first paint and kept in step with
  the operating system
* the company palette for the dark-red update button, which replaces the
  version in the top bar the moment an update exists

Injection happens at build time, after the quality gates have passed. The
resulting HTML is still one offline file: the logo is inlined as a data URI and
the only bridge calls go to the native launcher, never to a network.

The shell replaces itself on every rebuild, so an app that shipped an older
shell (or the retired Settings window) comes back with the current one.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKER = "slingshot-shell"

HEAD_START = "<!-- slingshot-shell-head-start -->"
HEAD_END = "<!-- slingshot-shell-head-end -->"
BODY_START = "<!-- slingshot-shell-start -->"
BODY_END = "<!-- slingshot-shell-end -->"

CSS = """
<style id="slingshot-shell-css">
:root, html[data-theme="dark"], body[data-theme="dark"] {
  --bg: #14100F; --surface: #1E1817; --surface2: #272020;
  --border: #3A2F2E; --text: #F6EFEC; --muted: #A89996;
  --accent: #C1272D; --accent-hover: #A01F24;
  --ss-red: #78171D;
  --ss-red-hover: #5F1116;
  --ss-red-fg: #FFFFFF;
}
html[data-theme="light"] {
  --bg: #F7F4F3; --surface: #FFFFFF; --surface2: #F0EBEA;
  --border: #E2D9D7; --text: #1B1514; --muted: #6B5E5C;
  --accent: #C1272D; --accent-hover: #A01F24;
  --ss-red-fg: #1B1514;
}
body[data-theme="light"] { --ss-red-fg: #1B1514; }

/* The paid look is fixed here, not left to whatever the model wrote. A model
   may change the tool; it may not change the product's visual identity. */
body {
  padding-top: 56px !important; padding-bottom: 46px !important;
  margin: 0 !important;
  background: var(--bg) !important; color: var(--text) !important;
  font: 400 15px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif !important;
  transition: background .15s, color .15s;
  background-image:
    radial-gradient(900px 420px at 8% -10%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 60%),
    radial-gradient(700px 360px at 100% 0%, color-mix(in srgb, var(--ss-red) 12%, transparent), transparent 58%) !important;
}
.ss-topbar {
  position: fixed; top: 0; left: 0; right: 0; height: 56px; z-index: 99990;
  display: flex; align-items: center; gap: 10px; padding: 0 16px;
  background: rgba(30,24,23,.88) !important; color: var(--text) !important;
  -webkit-backdrop-filter: blur(14px) saturate(160%);
  backdrop-filter: blur(14px) saturate(160%);
  border-bottom: 1px solid var(--border) !important;
  font: 600 15px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
html[data-theme="light"] .ss-topbar,
body[data-theme="light"] .ss-topbar {
  background: rgba(255,255,255,.90) !important;
}
.ss-logo { width: 28px; height: 28px; border-radius: 7px; object-fit: contain; }
.ss-brand { font-size: 17px; font-weight: 650; letter-spacing: .01em; }
.ss-spacer { flex: 1; }
.ss-version {
  appearance: none; border: 0; background: transparent; padding: 0 2px;
  /* The tool's own CSS says `button { width: 100% }`, which would stretch this
     across the bar and squash the spacer; the version must stay a small pill
     pinned to the right. */
  width: auto !important; flex: 0 0 auto;
  color: var(--text) !important; opacity: .6;
  font: 500 12px/1 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  cursor: pointer; transition: opacity .15s;
}
.ss-version:hover { opacity: 1; }
.ss-version:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
body.ss-update-live .ss-version,
body:has(#slingshot-update:not([hidden])) .ss-version { visibility: hidden; }
.ss-footer {
  position: fixed; bottom: 0; left: 0; right: 0; z-index: 99990;
  padding: 12px 16px; text-align: center; pointer-events: none;
  color: var(--muted) !important; background: rgba(20,16,15,.72) !important;
  border-top: 1px solid var(--border) !important;
  font: 500 13px/1 system-ui, sans-serif;
}
html[data-theme="light"] .ss-footer,
body[data-theme="light"] .ss-footer { background: rgba(247,244,243,.84) !important; }

/* The update notice lives in the top bar, on the far side from the logo, and
   takes the version's place while an update exists. Its panel drops below. */
#slingshot-update {
  top: 0 !important; right: 16px !important;
  height: 56px; display: flex; align-items: center;
}
/* display:flex above beats the element's hidden attribute otherwise, and the
   button would sit in every launch with no update to show. */
#slingshot-update[hidden], #slingshot-update-panel[hidden] {
  display: none !important;
}
#slingshot-update-panel {
  position: absolute; top: 60px; right: 0; margin-top: 0 !important;
}
#slingshot-update-btn, #slingshot-update-download {
  background: var(--ss-red) !important; color: var(--ss-red-fg) !important;
  border: 1px solid var(--ss-red-hover) !important;
  /* the tool's `button { width: 100% }` must not stretch these either */
  width: auto !important;
}
#slingshot-update-btn:hover, #slingshot-update-download:hover {
  background: var(--ss-red-hover) !important;
}

/* Generated tool markup lives outside the shell ids. These rules make every
   rebuild use the same cards, type scale and controls, however the model
   chose to spell them. */
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) {
  max-width: 880px !important; margin: 0 auto !important;
  padding: 24px 24px 0 !important; box-sizing: border-box !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) section,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) .card,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) .panel,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) fieldset {
  background: var(--surface) !important; color: var(--text) !important;
  border: 1px solid var(--border) !important; border-radius: 12px !important;
  padding: 20px 22px !important; margin: 0 0 16px !important;
  box-shadow: 0 1px 3px rgba(0,0,0,.25) !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) h1 {
  font-size: 28px !important; font-weight: 650 !important; line-height: 1.2 !important;
  margin: 0 0 18px !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) h2 {
  font-size: 20px !important; font-weight: 650 !important; line-height: 1.25 !important;
  margin: 0 0 12px !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) h3 {
  font-size: 16px !important; font-weight: 650 !important; line-height: 1.3 !important;
  margin: 0 0 8px !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) p,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) li,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) label {
  color: var(--text) !important; font-size: 15px !important; line-height: 1.55 !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) label {
  font-size: 13px !important; color: var(--muted) !important; display: block; margin-bottom: 6px;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) select,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) textarea {
  background: var(--surface2) !important; color: var(--text) !important;
  border: 1px solid var(--border) !important; border-radius: 8px !important;
  padding: 10px 12px !important; font: 400 15px/1.4 system-ui, sans-serif !important;
  width: 100% !important; box-sizing: border-box !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) button,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) .button {
  appearance: none; border: 1px solid var(--border) !important; border-radius: 8px !important;
  padding: 10px 16px !important; background: transparent !important;
  color: var(--text) !important; font: 600 14px/1 system-ui, sans-serif !important;
  cursor: pointer; transition: .15s;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) button:hover,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) .button:hover {
  background: var(--surface2) !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) button:focus-visible,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input:focus-visible,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) select:focus-visible,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) textarea:focus-visible {
  outline: 2px solid var(--accent) !important; outline-offset: 2px;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input[type="checkbox"],
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input[type="radio"] {
  appearance: none; width: 18px !important; height: 18px !important; padding: 0 !important;
  border: 2px solid var(--border) !important; border-radius: 5px !important;
  background: var(--surface2) !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input[type="checkbox"]:checked,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) input[type="radio"]:checked {
  background: var(--accent) !important; border-color: var(--accent) !important;
}
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) footer,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) .footer,
body > :not(#slingshot-shell):not(#slingshot-update):not(#slingshot-update-loading):not(script):not(style) [class*="footer"] {
  position: static !important; width: auto !important; background: transparent !important;
  color: var(--muted) !important; text-align: center !important;
  padding: 18px 0 !important; border: 0 !important; box-shadow: none !important;
  font: 500 13px/1 system-ui, sans-serif !important;
}
</style>
"""

# Runs in <head>, before the body exists, so a light system theme never flashes
# the dark palette on the way in.
EARLY_THEME = """
<script>
(function(){
  try{
    var dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  }catch(e){}
})();
</script>
"""

SCRIPT = """
<script>
(function(){
  var brand = __BRAND__;
  var version = __VERSION__;
  var root = document.getElementById('slingshot-shell');
  if(!root) return;

  // The theme is the system's, not a guess stored months ago.
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function applySystem(){
    var t = (mq && mq.matches) ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', t);
    if(document.body) document.body.setAttribute('data-theme', t);
  }
  applySystem();
  if(mq){
    if(mq.addEventListener) mq.addEventListener('change', applySystem);
    else if(mq.addListener) mq.addListener(applySystem);
  }
  // The app's own startup code may have applied a stored theme; the system
  // wins once everything has parsed.
  window.addEventListener('load', function(){ setTimeout(applySystem, 0); });

  // The asynchronous Clipboard API logs a permission error in the QA browser
  // even when the rejection is handled, which made a working button look
  // broken. The offline copy path is synchronous and has no console noise.
  function fallbackCopy(text){
    try {
      var t = document.createElement('textarea');
      t.value = text; t.setAttribute('readonly', '');
      t.style.position = 'fixed'; t.style.opacity = '0';
      document.body.appendChild(t); t.select();
      if(document.execCommand) document.execCommand('copy');
      document.body.removeChild(t);
    } catch(e){}
  }
  function copyDetails(){
    fallbackCopy(brand + ' · Full edition · v' + version);
  }
  var ver = document.getElementById('ss-copy-details');
  if(ver) ver.addEventListener('click', copyDetails);

  // While an update exists it owns the far side of the top bar, so the small
  // version steps aside instead of sitting underneath the red button.
  function watchUpdate(){
    var upd = document.getElementById('slingshot-update');
    if(!upd || !document.body) return;
    function sync(){
      document.body.classList.toggle('ss-update-live', !upd.hidden);
    }
    sync();
    if(window.MutationObserver){
      new MutationObserver(sync).observe(
        upd, {attributes:true, attributeFilter:['hidden']});
    }
  }
  if(document.readyState === 'complete') watchUpdate();
  else window.addEventListener('load', watchUpdate);
})();
</script>
"""


def logo_uri(path: Path | None = None) -> str:
    """Inline the real company logo; no outside file or URL in the app."""
    src = Path(path) if path else ROOT / "site" / "logo.png"
    try:
        raw = src.read_bytes()
        return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    except OSError:
        # A 1x1 transparent PNG. A data URI keeps the app a single offline file.
        return ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB"
                "CAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def head_block() -> str:
    """Styles plus the pre-paint system-theme read, ready for <head>."""
    return HEAD_START + CSS + EARLY_THEME + HEAD_END


def body_block(brand: str, version: str, logo: Path | None = None) -> str:
    """The top bar, the quiet footer and the shell script, ready for <body>."""
    markup = (
        f'<div id="{MARKER}">\n'
        + '  <header class="ss-topbar">'
        + f'<img class="ss-logo" alt="" src="{logo_uri(logo)}">'
        + f'<span class="ss-brand">{_esc(brand)}</span>'
        + '<span class="ss-spacer"></span>'
        + '<button type="button" class="ss-version" id="ss-copy-details" '
          'title="Copy app details">'
        + f'v{_esc(version)}</button></header>\n'
        + '  <div class="ss-footer">Full edition · Offline · No tracking</div>\n'
        + '</div>\n'
        + SCRIPT
          .replace("__BRAND__", json.dumps(brand, ensure_ascii=False))
          .replace("__VERSION__", json.dumps(version, ensure_ascii=False))
    )
    return BODY_START + markup + BODY_END


def shell_html(brand: str, version: str, groups: dict | None = None,
               logo: Path | None = None) -> str:
    """The complete shell fragment, ready to insert into an app's HTML.

    ``groups`` is accepted and ignored: the Settings window it fed was removed
    because it could not be used reliably.
    """
    return head_block() + body_block(brand, version, logo)


def _esc(value) -> str:
    return (str(value or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


_HEAD_RE = re.compile(re.escape(HEAD_START) + r"[\s\S]*?" + re.escape(HEAD_END))
_BODY_RE = re.compile(re.escape(BODY_START) + r"[\s\S]*?" + re.escape(BODY_END))
# Shells injected before this design had no markers: a style block in <head>
# and a div plus the first script that follows it in <body>.
_LEGACY_HEAD_RE = re.compile(r'<style id="slingshot-shell-css">[\s\S]*?</style>')
_LEGACY_BODY_RE = re.compile(r'<div id="slingshot-shell"[\s\S]*?</script>')


def _strip(html: str) -> str:
    html = _HEAD_RE.sub("", html)
    html = _LEGACY_HEAD_RE.sub("", html, count=1)
    html = _BODY_RE.sub("", html)
    html = _LEGACY_BODY_RE.sub("", html, count=1)
    return html


def inject(html_path: Path, *, brand: str, version: str = "1.0.0",
           groups: dict | None = None, logo: Path | None = None) -> bool:
    """Put the current shell in the page, replacing any older one.

    Returns True when the file changed. Injecting the same shell twice changes
    nothing, so a rebuild refreshes an old shell without looping.
    """
    if not html_path.exists():
        return False
    original = html_path.read_text(encoding="utf-8")
    html = _strip(original)

    body = body_block(brand, version, logo)
    low = html.lower()
    body_at = low.find("<body")
    if body_at < 0:
        return False
    body_end = low.find(">", body_at)
    if body_end < 0:
        return False
    html = html[:body_end + 1] + body + html[body_end + 1:]

    head = head_block()
    low = html.lower()
    head_at = low.find("</head>")
    if head_at >= 0:
        html = html[:head_at] + head + html[head_at:]
    else:
        # No <head>: keep the styles before the shell markup so the fixed top
        # bar still wins the cascade.
        at = html.find(BODY_START)
        if at < 0:
            return False
        html = html[:at] + head + html[at:]

    if html == original:
        return False
    html_path.write_text(html, encoding="utf-8")
    return True


def controls_from_html(html: str) -> list:
    """Offline discovery used at build time to feed settings_classifier."""
    out: list = []
    for match in re.finditer(r"<(button|input|select|textarea)\b([^>]*)>", html,
                             re.I):
        tag, attrs = match.group(1).lower(), match.group(2)
        ident = re.search(r"\bid\s*=\s*['\"]([^'\"]+)['\"]", attrs, re.I)
        label = re.search(r"\baria-label\s*=\s*['\"]([^'\"]+)['\"]", attrs, re.I)
        name = re.search(r"\bname\s*=\s*['\"]([^'\"]+)['\"]", attrs, re.I)
        text = ""
        if tag == "button":
            tail = html[match.end():match.end() + 300]
            end = tail.lower().find("</button>")
            if end > 0:
                text = re.sub(r"<[^>]+>", "", tail[:end]).strip()
        key = ident.group(1) if ident else (name.group(1) if name else "")
        if key.startswith(("ss-", "slingshot-update")):
            continue
        value = label.group(1) if label else (text or key)
        if not value:
            continue
        out.append({"id": key, "label": value[:80], "type": tag})
    return out
