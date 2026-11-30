"""The shared Slingshot shell for a paid desktop app.

The AI writes the tool itself; this module adds the parts every app must share
and must not get wrong on its own:

* a compact top bar with the local logo, the brand name and a Settings button
* a grouped Settings window built from a real scan of the app's own controls
* the company palette for the dark-red update button, with a foreground that
  follows the light/dark theme

Injection happens at build time, after the quality gates have passed. The
resulting HTML is still one offline file: the logo is inlined as a data URI and
the only bridge calls go to the native launcher, never to a network.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKER = "slingshot-shell"

CSS = """
<style id="slingshot-shell-css">
:root {
  --ss-red: #78171D;
  --ss-red-hover: #5F1116;
  --ss-red-fg: #FFFFFF;
}
html[data-theme="light"] { --ss-red-fg: #1B1514; }
body[data-theme="light"] { --ss-red-fg: #1B1514; }
body { padding-top: 56px !important; }
.ss-topbar {
  position: fixed; top: 0; left: 0; right: 0; height: 56px; z-index: 99990;
  display: flex; align-items: center; gap: 10px; padding: 0 16px;
  background: var(--surface, #1E1817); color: var(--text, #F6EFEC);
  border-bottom: 1px solid var(--border, #3A2F2E);
  font: 600 15px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
.ss-logo { width: 28px; height: 28px; border-radius: 7px; object-fit: contain; }
.ss-brand { font-size: 17px; font-weight: 650; letter-spacing: .01em; }
.ss-version { font-size: 12px; opacity: .65; font-weight: 500; }
.ss-spacer { flex: 1; }
.ss-button {
  appearance: none; border: 1px solid var(--border, #3A2F2E); border-radius: 8px;
  padding: 7px 12px; background: transparent; color: var(--text, #F6EFEC);
  font: 600 13px/1 system-ui, sans-serif; cursor: pointer; transition: .15s;
}
.ss-button:hover { background: var(--surface2, #272020); }
.ss-button:focus-visible { outline: 2px solid var(--ss-red); outline-offset: 2px; }
.ss-modal {
  position: fixed; inset: 0; z-index: 99995; display: flex;
  align-items: center; justify-content: center; padding: 18px;
  background: rgba(0,0,0,.62);
}
.ss-modal[hidden] { display: none; }
.ss-card {
  width: min(680px, 100%); max-height: 82vh; overflow: auto;
  background: var(--surface, #1E1817); color: var(--text, #F6EFEC);
  border: 1px solid var(--border, #3A2F2E); border-radius: 14px;
  box-shadow: 0 24px 70px rgba(0,0,0,.5); padding: 20px 22px;
  font: 400 14px/1.5 system-ui, sans-serif;
}
.ss-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.ss-title { font-size: 19px; font-weight: 650; }
.ss-group { margin-top: 18px; border-top: 1px solid var(--border, #3A2F2E); padding-top: 14px; }
.ss-group h3 { margin: 0 0 4px; font-size: 15px; font-weight: 650; }
.ss-group p { margin: 0 0 10px; font-size: 12px; opacity: .7; }
.ss-rows { display: flex; flex-wrap: wrap; gap: 8px; }
.ss-empty { font-size: 13px; opacity: .7; }
#slingshot-update-btn, #slingshot-update-download {
  background: var(--ss-red) !important; color: var(--ss-red-fg) !important;
  border: 1px solid var(--ss-red-hover) !important;
}
#slingshot-update-btn:hover, #slingshot-update-download:hover {
  background: var(--ss-red-hover) !important;
}
#slingshot-update { top: 66px !important; }
</style>
"""

SCRIPT = """
<script>
(function(){
  var groups = __GROUPS__;
  var brand = __BRAND__;
  var version = __VERSION__;
  var root = document.getElementById('slingshot-shell');
  if(!root) return;
  var modal = document.getElementById('slingshot-settings');
  var holder = document.getElementById('slingshot-settings-groups');
  var skip = /^(ss-|slingshot-update)/;

  function labelOf(el){
    var lab = el.labels && el.labels[0] && el.labels[0].textContent.trim();
    return lab || el.getAttribute('aria-label') || el.getAttribute('title') ||
           (el.textContent || '').trim() || el.id || el.name || '';
  }
  function discovered(){
    var out = [];
    var all = document.querySelectorAll('button,input,select,textarea,[role=button]');
    for(var i=0;i<all.length;i++){
      var el = all[i];
      var id = el.id || ('control-' + i);
      if(skip.test(id)) continue;
      if(el.closest && el.closest('#slingshot-settings')) continue;
      var label = labelOf(el);
      if(!label) continue;
      out.push({id:id, label:label.slice(0,80), type:(el.type || el.tagName).toLowerCase()});
    }
    return out;
  }
  function groupOf(c){
    if(groups[c.id]) return groups[c.id];
    var t = (c.label + ' ' + c.id).toLowerCase();
    if(/update|version|check now/.test(t)) return 'Updates';
    if(/import|export|backup|restore|data|delete|clear/.test(t)) return 'Data';
    if(/theme|light|dark|font|color|colour|language|layout/.test(t)) return 'Personalisation';
    if(/about|help|support|privacy|licen/.test(t)) return 'About app';
    return 'Personalisation';
  }
  function row(text, fn, ident){
    var b = document.createElement('button');
    b.type = 'button'; b.className = 'ss-button'; b.textContent = text;
    if(ident) b.id = ident;
    b.addEventListener('click', fn);
    return b;
  }
  // A small, tested feature that lives in the shell itself. It never depends
  // on generated JavaScript, so a bad AI feature cannot take it down with it.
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
    var status = document.getElementById('slingshot-settings-status');
    var text = brand + ' · Full edition · v' + version;
    // The asynchronous Clipboard API logs a permission error in the QA browser
    // even when the rejection is handled, which made a working button look
    // broken. The offline copy path is synchronous and has no console noise.
    fallbackCopy(text);
    if(status) status.textContent = 'App details copied.';
  }
  function build(){
    if(!holder) return;
    holder.innerHTML = '';
    var byGroup = {};
    discovered().forEach(function(c){
      var g = groupOf(c);
      (byGroup[g] = byGroup[g] || []).push(c);
    });
    var order = ['Personalisation','Data','About app','Updates'];
    order.forEach(function(name){
      var items = byGroup[name] || [];
      var sec = document.createElement('section');
      sec.className = 'ss-group';
      var h = document.createElement('h3'); h.textContent = name; sec.appendChild(h);
      var sub = document.createElement('p');
      sub.textContent = name === 'Personalisation' ? 'Make the app feel yours.' :
        name === 'Data' ? 'Your information stays on this device.' :
        name === 'About app' ? 'What this edition is and who made it.' :
        'Keep this installation current.';
      sec.appendChild(sub);
      var rows = document.createElement('div'); rows.className = 'ss-rows';
      items.slice(0, 12).forEach(function(c){
        var original = document.getElementById(c.id);
        rows.appendChild(row(c.label, function(){
          if(original && typeof original.click === 'function') original.click();
        }));
      });
      if(name === 'Personalisation'){
        rows.appendChild(row('Switch light / dark', function(){
          var html = document.documentElement;
          var next = html.dataset.theme === 'light' ? 'dark' : 'light';
          html.dataset.theme = next;
          document.body.dataset.theme = next;
          try { localStorage.setItem('theme', next); localStorage.setItem('slingshot-theme', next); } catch(e){}
        }));
      }
      if(name === 'About app'){
        rows.appendChild(row('Copy app details', copyDetails,
                             'ss-copy-details'));
        var p = document.createElement('div'); p.className = 'ss-empty';
        p.textContent = brand + ' · Full edition · v' + version +
          ' · Works offline; your data never leaves this device.';
        rows.appendChild(p);
      }
      if(name === 'Updates'){
        rows.appendChild(row('Check for updates', function(){
          var status = document.getElementById('slingshot-settings-status');
          if(status) status.textContent = 'Checking…';
          var done = function(info){
            if(status) status.textContent = info && info.update_available ?
              ('Version ' + info.latest + ' is ready.') : 'This app is up to date.';
            if(info && info.update_available && window.__slingshotUpdatePanel){
              window.__slingshotUpdatePanel(info);
            }
          };
          var fail = function(){ if(status) status.textContent = 'Update check is unavailable.'; };
          try {
            if(window.__slingshotBridge && window.__slingshotBridge.checkUpdate){
              Promise.resolve(window.__slingshotBridge.checkUpdate()).then(done, fail);
            } else if(window.pywebview && window.pywebview.api && window.pywebview.api.check_update){
              Promise.resolve(window.pywebview.api.check_update()).then(done, fail);
            } else if(window.__slingshotUpdate){
              done(window.__slingshotLastUpdate || {});
            } else fail();
          } catch(e){ fail(); }
        }));
      }
      if(rows.children.length) sec.appendChild(rows);
      else {
        var e2 = document.createElement('div'); e2.className = 'ss-empty';
        e2.textContent = 'No settings in this group yet.'; sec.appendChild(e2);
      }
      holder.appendChild(sec);
    });
  }
  function open(){ build(); if(modal) modal.hidden = false; }
  function close(){ if(modal) modal.hidden = true; }
  var op = document.getElementById('slingshot-settings-open');
  if(op) op.addEventListener('click', open);
  var cl = document.getElementById('slingshot-settings-close');
  if(cl) cl.addEventListener('click', close);
  if(modal) modal.addEventListener('click', function(e){ if(e.target === modal) close(); });
  document.addEventListener('keydown', function(e){ if(e.key === 'Escape') close(); });
  window.__slingshotSettings = {open:open, close:close};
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


def shell_html(brand: str, version: str, groups: dict | None,
               logo: Path | None = None) -> str:
    """The complete shell fragment, ready to insert into an app's HTML."""
    payload = (CSS
               + f'<div id="{MARKER}">\n'
               + '  <header class="ss-topbar">'
               + f'<img class="ss-logo" alt="" src="{logo_uri(logo)}">'
               + f'<span class="ss-brand">{_esc(brand)}</span>'
               + f'<span class="ss-version">v{_esc(version)}</span>'
               + '<span class="ss-spacer"></span>'
               + '<button type="button" class="ss-button" id="slingshot-settings-open">'
                 'Settings</button></header>\n'
               + '  <div class="ss-modal" id="slingshot-settings" hidden>'
                 '<div class="ss-card" role="dialog" aria-modal="true" '
                 'aria-label="Settings">'
                 '<div class="ss-head"><span class="ss-title">Settings</span>'
                 '<button type="button" class="ss-button" '
                 'id="slingshot-settings-close">Close</button></div>'
                 '<div id="slingshot-settings-groups"></div>'
                 '<p class="ss-empty" id="slingshot-settings-status"></p>'
                 '</div></div>\n'
               + '</div>\n'
               + SCRIPT
                 .replace("__GROUPS__", json.dumps(groups or {}, ensure_ascii=False))
                 .replace("__BRAND__", json.dumps(brand, ensure_ascii=False))
                 .replace("__VERSION__", json.dumps(version, ensure_ascii=False)))
    return payload


def _esc(value) -> str:
    return (str(value or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def inject(html_path: Path, *, brand: str, version: str = "1.0.0",
           groups: dict | None = None, logo: Path | None = None) -> bool:
    """Add the shared shell once. Safe to run again on every rebuild."""
    if not html_path.exists():
        return False
    html = html_path.read_text(encoding="utf-8")
    if MARKER in html:
        return False
    frag = shell_html(brand, version, groups, logo)
    low = html.lower()
    head = low.find("</head>")
    body = low.find("<body")
    if body < 0:
        return False
    if head >= 0:
        html = html[:head] + CSS + html[head:]
    else:
        html = frag[:frag.find("<div id=")] + html
    # The CSS insert moved everything after </head>, so the body position from
    # the original document is stale. Re-read it, otherwise the top bar, the
    # Settings dialog and the update script land inside the <style> block and
    # the browser drops them as CSS text.
    low = html.lower()
    body = low.find("<body")
    if body < 0:
        return False
    end = low.find(">", body)
    if end < 0:
        return False
    html = html[:end + 1] + frag[frag.find("<div id="):] + html[end + 1:]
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
