"""Generate the private local Slingshot Manager dashboard/app (never published).

Local-first, token-protected localhost app. The server injects live snapshot data;
this file provides the HTML/JS UI and initial embedded snapshot.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def dashboard_data() -> dict:
    # Local-first snapshot; no live network calls during static generation.
    try:
        import manager_service
        return manager_service.manager_snapshot(live=False)
    except Exception:
        # minimal fallback
        return {
            "generated": None,
            "analytics": {"totals": {}, "products": [], "orders": []},
            "impressions": [],
            "comments": {"items": [], "unavailable": [], "counts": {}},
            "brain": _load(ROOT / "data/manager_brain.json", {}),
            "chat": _load(ROOT / "data/manager_chat.json", {}),
            "publish_queue": _load(ROOT / "data/publish_queue.json", {}),
            "security": _load(ROOT / "data/manager_queue.json", {}),
            "update": _load(ROOT / "site/update.json", {}),
            "signals": _load(ROOT / "data/signals.json", {}),
        }


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" href="data:,">
  <title>Slingshot Manager</title>
  <style>
    :root{--bg:#12090a;--bg2:#1a0d0f;--card:#1b1113;--line:#3a1f22;--line2:#5a2a2f;--ink:#f8f3f2;--sub:#d7c6c5;--muted:#a68f8f;--red:#d63b3b;--red2:#ff6a5a;--good:#7ee28b;--warn:#ffcf6a;--shadow:0 14px 40px rgba(0,0,0,.35)}
    *{box-sizing:border-box} html,body{margin:0;padding:0}
    body{font-family:Inter,system-ui,Segoe UI,Roboto,Arial,sans-serif;color:var(--ink);background:radial-gradient(900px 500px at 10% -10%, rgba(214,59,59,.28), transparent 60%),radial-gradient(700px 420px at 90% 0%, rgba(255,106,90,.12), transparent 60%),linear-gradient(180deg,#14090b 0%, #100809 100%);min-height:100vh}
    .app{max-width:1520px;margin:0 auto;padding:20px}
    .top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap;margin-bottom:14px}
    .brand{display:flex;gap:14px;align-items:center}.logo{width:46px;height:46px;border-radius:14px;background:linear-gradient(135deg,var(--red),#ff8a65);display:grid;place-items:center;font-weight:900;color:#1a0808;box-shadow:0 10px 28px rgba(214,59,59,.35)}
    h1{margin:0;font-size:30px;letter-spacing:-.02em}.sub{color:var(--sub);margin:5px 0 0;font-size:13px}
    .chips{display:flex;gap:8px;flex-wrap:wrap}.chip{padding:7px 10px;border-radius:999px;border:1px solid var(--line2);background:rgba(255,255,255,.03);color:var(--sub);font-size:12px}.chip.good{color:#c8f3cd;border-color:rgba(126,226,139,.25);background:rgba(126,226,139,.08)}
    .layout{display:grid;grid-template-columns:260px minmax(0,1fr);gap:16px}@media (max-width:980px){.layout{grid-template-columns:1fr}}
    .side,.card{background:linear-gradient(180deg,rgba(255,255,255,.035),rgba(255,255,255,.01));border:1px solid var(--line);border-radius:18px;box-shadow:var(--shadow)}
    .side{padding:14px;position:sticky;top:12px;align-self:start}.navbtn{width:100%;text-align:left;padding:12px;margin-bottom:8px;border-radius:12px;border:1px solid transparent;background:transparent;color:var(--sub);cursor:pointer;font-size:14px}
    .navbtn:hover{background:rgba(214,59,59,.10);color:var(--ink)} .navbtn.active{background:linear-gradient(180deg,rgba(214,59,59,.28),rgba(214,59,59,.12));border-color:rgba(255,106,90,.35);color:#fff}
    .main{min-width:0}.page{display:none}.page.active{display:block}
    .grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px;margin-bottom:14px}@media (max-width:1300px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}@media (max-width:700px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media (max-width:480px){.grid{grid-template-columns:1fr}}
    .card{padding:16px}.label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;font-weight:700}.stat{font-size:28px;font-weight:800;margin:6px 0 4px;letter-spacing:-.02em}.muted{color:var(--sub);font-size:13px;line-height:1.45}
    .two{display:grid;grid-template-columns:1.3fr 1fr;gap:14px;margin-bottom:14px}.two>*{min-width:0}@media (max-width:1100px){.two{grid-template-columns:1fr}} h2{margin:0 0 12px;font-size:16px}
    .barrow{display:grid;grid-template-columns:150px 1fr 78px;gap:10px;align-items:center;margin:8px 0;font-size:13px}.bar{height:10px;background:#2a1719;border-radius:999px;overflow:hidden;border:1px solid #3a2023}.bar>i{display:block;height:100%;background:linear-gradient(90deg,var(--red),var(--red2))}
    table{width:100%;border-collapse:collapse;font-size:13px} th,td{padding:10px 8px;border-bottom:1px solid #331d20;text-align:left;vertical-align:top} th{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.05em}
    .pill{display:inline-block;padding:4px 8px;border-radius:999px;border:1px solid var(--line2);font-size:11px;color:var(--sub);background:#1a1112}.pill.good{color:#c8f3cd;border-color:rgba(126,226,139,.25);background:rgba(126,226,139,.08)}.pill.warn{color:#ffe6a8;border-color:rgba(255,207,106,.25);background:rgba(255,207,106,.08)}.pill.bad{color:#ffb7b0;border-color:rgba(255,106,90,.25);background:rgba(255,106,90,.08)}
    .list{display:grid;gap:10px}.item{padding:12px;border:1px solid #341d20;border-radius:14px;background:rgba(0,0,0,.12)}.row{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
    .chatbox{height:430px;overflow:auto;border:1px solid #341d20;border-radius:14px;padding:12px;background:#120b0c}.msg{margin:0 0 10px;max-width:92%}.msg .bubble{padding:10px 12px;border-radius:14px;line-height:1.45;font-size:14px;white-space:pre-wrap}
    .msg.user{margin-left:auto}.msg.user .bubble{background:linear-gradient(180deg,#8f2424,#6f1c1c);border:1px solid #b84545}.msg.assistant .bubble{background:#1d1315;border:1px solid #3a2023}
    .composer{display:flex;gap:10px;margin-top:10px}.composer textarea{flex:1;min-height:76px;resize:vertical;background:#140d0e;color:var(--ink);border:1px solid #3a2023;border-radius:12px;padding:10px;font:inherit}
    button.action{background:linear-gradient(180deg,#d84a45,#ad2f2f);color:white;border:1px solid #e06a63;border-radius:12px;padding:10px 14px;font-weight:700;cursor:pointer}
    button.action.secondary{background:#221315;border-color:#4a262a;color:#f2dedd} button.action:disabled{opacity:.6;cursor:wait}
    .toolbar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px} input,select{background:#140d0e;color:var(--ink);border:1px solid #3a2023;border-radius:10px;padding:9px 10px;font:inherit}
    .small{font-size:12px;color:var(--muted)} pre{white-space:pre-wrap;word-break:break-word;background:#120b0c;border:1px solid #341d20;border-radius:12px;padding:12px;color:#eadfdf;font-size:12px;line-height:1.5;max-height:260px;overflow:auto}
    /* ---- AI chat workspace (Open WebUI style) ---- */
    .chat-shell{display:flex;flex-direction:column;height:min(74vh,880px);min-height:520px;border-radius:18px;overflow:hidden;background:radial-gradient(700px 300px at 85% -20%, rgba(214,59,59,.14), transparent 60%),#100a0b}
    .chat-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;border-bottom:1px solid #2c191c;background:rgba(255,255,255,.02);flex-wrap:wrap}
    .chat-who{display:flex;align-items:center;gap:10px;min-width:0}
    .avatar{width:34px;height:34px;border-radius:12px;display:grid;place-items:center;font-weight:800;font-size:12px;flex:0 0 auto}
    .avatar.ai{background:linear-gradient(135deg,var(--red),#ff8a65);color:#1a0808;box-shadow:0 8px 22px rgba(214,59,59,.3)}
    .avatar.me{background:#2a181b;border:1px solid #4a262a;color:#f2dedd}
    .chat-title{font-weight:700;font-size:14px;line-height:1.2}
    .chat-sub{font-size:11px;color:var(--muted);margin-top:2px}
    .chat-actions{display:flex;gap:8px;flex-wrap:wrap}
    .chat-actions .action{padding:8px 11px;border-radius:10px;font-size:12px}
    .chat-scroll{flex:1;overflow:auto;padding:18px 16px 8px}
    .chat-scroll .chatbox{height:auto;overflow:visible;border:0;padding:0;background:transparent}
    .chat-empty{max-width:640px;margin:7vh auto 0;text-align:center}
    .chat-empty .big{width:56px;height:56px;border-radius:18px;margin:0 auto 14px;display:grid;place-items:center;background:linear-gradient(135deg,var(--red),#ff8a65);color:#1a0808;font-weight:900;font-size:20px;box-shadow:0 14px 34px rgba(214,59,59,.35)}
    .chat-empty h3{margin:0 0 6px;font-size:22px;letter-spacing:-.02em}
    .suggests{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:18px;text-align:left}
    @media (max-width:700px){.suggests{grid-template-columns:1fr}}
    .suggest{padding:12px 14px;border:1px solid #3a2023;border-radius:14px;background:#1a1012;color:var(--sub);cursor:pointer;font-size:12.5px;text-align:left;line-height:1.35}
    .suggest:hover{border-color:rgba(255,106,90,.45);color:var(--ink);background:#241215}
    .suggest b{display:block;color:var(--ink);font-size:13px;margin-bottom:2px}
    #chatBox .msg{display:flex;gap:10px;margin:0 0 16px;max-width:min(790px,94%);align-items:flex-start}
    #chatBox .msg.user{margin-left:auto;flex-direction:row-reverse}
    #chatBox .msg .avatar{margin-top:2px}
    #chatBox .msg .body{min-width:0}
    #chatBox .msg .meta{font-size:11px;color:var(--muted);margin:0 4px 4px}
    #chatBox .msg.user .meta{text-align:right}
    #chatBox .msg .bubble{padding:11px 14px;border-radius:16px;line-height:1.55;font-size:14px;overflow-wrap:anywhere;white-space:normal}
    #chatBox .msg.user .bubble{background:linear-gradient(180deg,#8f2424,#6f1c1c);border:1px solid #b84545;border-bottom-right-radius:6px}
    #chatBox .msg.assistant .bubble{background:#1a1114;border:1px solid #3a2023;border-bottom-left-radius:6px}
    #chatBox .bubble p{margin:0 0 8px}#chatBox .bubble p:last-child{margin-bottom:0}
    #chatBox .bubble ul{margin:4px 0 8px 18px;padding:0}
    #chatBox .bubble li{margin:3px 0}
    #chatBox .bubble code{background:#2a1719;border:1px solid #3a2023;border-radius:6px;padding:1px 5px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px}
    #chatBox .bubble pre{margin:8px 0;background:#0c0708;border:1px solid #341d20;border-radius:10px;padding:10px 12px;overflow:auto;font-size:12.5px;max-height:320px}
    #chatBox .bubble pre code{background:transparent;border:0;padding:0}
    .task-chip{display:inline-flex;align-items:center;gap:6px;font-size:11px;color:#f0d7d6;background:#231315;border:1px solid #442327;border-radius:999px;padding:3px 9px;margin-bottom:6px}
    .activity{display:none;margin:0 0 14px 44px;max-width:min(790px,94%);border:1px solid #3a2023;border-radius:16px;background:#160e10;padding:12px 14px}
    .activity.show{display:block}
    .activity .a-head{display:flex;justify-content:space-between;gap:10px;align-items:center;font-size:13px;font-weight:700}
    .activity .steps{margin-top:8px;font-size:12px;color:var(--sub);display:grid;gap:4px}
    .activity .steps .st-done{color:#c8f3cd}.activity .steps .st-failed{color:#ffb7b0}
    .qcard{margin:4px 0 16px 44px;max-width:min(740px,94%);border:1px solid rgba(255,106,90,.35);border-radius:16px;background:linear-gradient(180deg,rgba(214,59,59,.12),rgba(214,59,59,.04));padding:14px}
    .qcard .q-title{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:700}
    .qcard .q-text{font-size:15px;font-weight:650;margin:6px 0 10px;line-height:1.4}
    .qopts{display:flex;flex-wrap:wrap;gap:8px}
    .qopt{padding:8px 12px;border-radius:10px;border:1px solid #5a2a2f;background:#1d1113;color:var(--ink);cursor:pointer;font-size:13px;text-align:left}
    .qopt:hover{border-color:rgba(255,106,90,.6);background:#2a1518}
    .qcard .q-other{display:flex;gap:8px;margin-top:10px}
    .qcard .q-other input{flex:1;border-radius:10px;background:#140d0e;border:1px solid #3a2023;color:var(--ink);padding:8px 10px}
    .qcard .q-other button{padding:8px 12px;border-radius:10px}
    .composer-wrap{padding:10px 16px 14px;border-top:1px solid #2c191c;background:rgba(255,255,255,.015)}
    .composer-wrap .composer{display:flex;gap:10px;align-items:flex-end;margin:0;padding:8px 10px 8px 14px;border:1px solid #3a2023;border-radius:16px;background:#140d0e}
    .composer-wrap .composer:focus-within{border-color:rgba(255,106,90,.55);box-shadow:0 0 0 3px rgba(214,59,59,.12)}
    .composer-wrap textarea{flex:1;min-height:46px;max-height:180px;resize:none;border:0;background:transparent;color:var(--ink);padding:8px 0;font:inherit;outline:none}
    .composer-wrap .hint{font-size:11px;color:var(--muted);margin:6px 4px 0}
    .footer{margin-top:14px;color:var(--muted);font-size:12px;text-align:center}
    .chip.warn{color:#ffe6a8;border-color:rgba(255,207,106,.25);background:rgba(255,207,106,.08)}.chip.bad{color:#ffb7b0;border-color:rgba(255,106,90,.25);background:rgba(255,106,90,.08)}
    @keyframes cardFlash{0%{box-shadow:0 0 0 2px rgba(255,106,90,.75),var(--shadow);border-color:rgba(255,106,90,.85)}100%{box-shadow:var(--shadow);border-color:var(--line)}}
    .card.flash{animation:cardFlash 1.2s ease-out}.bar>i{transition:width .4s ease}
    .toast{position:fixed;right:18px;bottom:18px;max-width:380px;padding:12px 14px;border-radius:12px;border:1px solid rgba(126,226,139,.35);background:#151f18;color:#d7f5dc;font-size:13px;box-shadow:var(--shadow);opacity:0;transform:translateY(8px);transition:opacity .25s ease,transform .25s ease;pointer-events:none;z-index:99}
    .toast.show{opacity:1;transform:none}
  </style>
</head>
<body>
  <div class="app">
    <div class="top">
      <div class="brand"><div class="logo">S</div><div><h1>Slingshot Manager</h1><div class="sub" id="subtitle">Private local manager</div></div></div>
      <div class="chips"><span class="chip good">Local-only</span><span class="chip">Token protected</span><span class="chip" id="liveChip">Live updates: connecting...</span><span class="chip" id="aiChip">Free Claude Code: checking...</span><span class="chip" id="chipUpdated">Loading...</span></div>
    </div>
    <div class="layout">
      <aside class="side">
        <button class="navbtn active" data-page="overview">Overview</button>
        <button class="navbtn" data-page="analytics">Analytics</button>
        <button class="navbtn" data-page="apps">Apps</button>
        <button class="navbtn" data-page="comments">Comments / Chats</button>
        <button class="navbtn" data-page="chat">AI Chatbot</button>
        <button class="navbtn" data-page="ideas">Idea Maker / Learn</button>
        <button class="navbtn" data-page="terminal">Terminal</button>
        <div class="item" style="margin-top:12px"><div class="label">Manager</div><div class="muted" style="margin-top:8px">Dark red local control app for Slingshot Tools. Real actions run on this PC. No fake metrics.</div></div>
      </aside>
      <main class="main">
        <section class="page active" id="page-overview">
          <div class="grid" id="kpis"></div>
          <div class="two">
            <div class="card"><h2>Platform Impressions / Reach</h2><div id="impressionsChart"></div></div>
            <div class="card"><h2>Sales by App</h2><div id="salesChart"></div></div>
          </div>
          <div class="two">
            <div class="card"><h2>App Performance</h2><div id="appsTable"></div></div>
            <div class="card"><h2>System Status</h2><div id="statusBox" class="list"></div></div>
          </div>
        </section>
        <section class="page" id="page-analytics">
          <div class="grid" id="kpis2"></div>
          <div class="two">
            <div class="card"><h2>Views / Impressions by App</h2><div id="viewsChart"></div></div>
            <div class="card"><h2>Revenue / Net by App</h2><div id="revenueChart"></div></div>
          </div>
          <div class="card"><h2>All Platform Metrics</h2><div id="impressionsTable"></div></div>
          <div class="card" style="margin-top:14px"><h2>Recent Orders (live)</h2><div id="ordersTable"></div></div>
        </section>
        <section class="page" id="page-apps">
          <div class="card">
            <h2>Apps</h2>
            <div class="muted" style="margin-bottom:12px">All published apps. Change the price of a paid app at any time from $1.00 to $5.00 and click Save Price.</div>
            <div id="appsManager" class="list"></div>
            <div class="small" style="margin-top:12px">Save Price saves the local files, commits and pushes site/apps.json so the website updates in about 1 minute, and updates the Payhip checkout price when PAYHIP_SESSION_COOKIE is set on this PC. If it is not set, the app tells you that Payhip still needs the new price.</div>
          </div>
        </section>
        <section class="page" id="page-comments">
          <div class="two">
            <div class="card"><h2>Comments / Chats (Connected Platforms)</h2>
              <div class="toolbar"><select id="commentFilter"><option value="all">All platforms</option></select><button class="action secondary" id="refreshComments">Refresh</button></div>
              <div id="commentsList" class="list"></div>
            </div>
            <div class="card"><h2>Connection Status</h2><div id="commentStatus" class="list"></div>
              <div class="item" style="margin-top:10px"><div class="label">Note</div><div class="muted" style="margin-top:6px">Voting removed. Comments/chats are used for learning. Missing platforms are shown as not connected (no fake data).</div></div>
            </div>
          </div>
        </section>
        <section class="page" id="page-chat">
          <div class="card" style="padding:0;overflow:hidden;margin-bottom:14px">
            <div class="chat-shell">
              <div class="chat-head">
                <div class="chat-who">
                  <div class="avatar ai">AI</div>
                  <div><div class="chat-title">Slingshot Work AI</div><div class="chat-sub" id="chatHeadSub">Free Claude Code • thinks first, then acts on this PC</div></div>
                </div>
                <div class="chat-actions">
                  <button class="action secondary" id="teachAi">Teach AI</button>
                  <button class="action secondary" id="clearChat">New chat</button>
                </div>
              </div>
              <div class="chat-scroll" id="chatScroll">
                <div id="chatBox" class="chatbox"></div>
                <div id="chatQuestion"></div>
                <div id="chatLoader" class="activity">
                  <div class="a-head"><span id="chatLoaderTask">Thinking...</span><span id="chatLoaderPct" class="muted">0%</span></div>
                  <div class="bar" style="margin-top:8px;height:6px"><i id="chatLoaderBar" style="width:0%"></i></div>
                  <div id="chatSteps" class="steps"></div>
                </div>
                <div id="chatProgress" class="small" style="display:none"></div>
              </div>
              <div class="composer-wrap">
                <div class="composer">
                  <textarea id="chatInput" rows="1" placeholder="Ask anything. Make an app, change a price, run a command..."></textarea>
                  <button class="action send" id="sendChat">Send</button>
                </div>
                <div class="hint">Enter to send • Shift+Enter for a new line • The AI thinks first, then acts on this PC.</div>
              </div>
            </div>
          </div>
          <div class="two">
            <div class="card"><h2>AI Work</h2>
              <div class="muted">The AI makes apps itself: it writes the files, runs real commands on this PC, checks the result and publishes it. It reports what it did, not a plan or a tutorial.</div>
            </div>
            <div class="card"><h2>Publish Queue</h2><div id="publishQueue" class="list"></div>
              <h2 style="margin-top:14px">AI Connection</h2><div id="aiStatus" class="item"><div class="muted">Checking Free Claude Code status...</div></div>
            </div>
          </div>
        </section>
        <section class="page" id="page-ideas">
          <div class="two">
            <div class="card"><h2>Idea Maker / Learning</h2>
              <div class="muted" style="margin-bottom:10px">Pulls available local/platform data, finds weak points, and stores lessons for next chatbot answers.</div>
              <div class="toolbar"><button class="action" id="learnNow">Learn Now</button><button class="action secondary" id="refreshAll">Refresh Data</button></div>
              <div id="learnResult" class="list"></div>
            </div>
            <div class="card"><h2>AI Learning Brain</h2><div id="brainBox" class="list"></div></div>
          </div>
        </section>
        <section class="page" id="page-terminal">
          <div class="card">
            <h2>Terminal (local)</h2>
            <div class="muted" style="margin-bottom:12px">Run commands on this PC. Local only. Use with care.</div>
            <div id="termOutput" style="background:#0a0606;border:1px solid #341d20;border-radius:12px;padding:12px;height:400px;overflow:auto;font-family:monospace;font-size:12px;color:#eadfdf;white-space:pre-wrap;"></div>
            <div class="composer" style="margin-top:10px">
              <textarea id="termInput" placeholder="Enter command..."></textarea>
              <div style="display:flex;flex-direction:column;gap:8px;min-width:140px">
                <button class="action" id="runTerm">Run</button>
                <button class="action secondary" id="clearTerm">Clear</button>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
    <div class="footer">Slingshot Tools Manager • local private app • dark red</div>
    <div id="liveToast" class="toast" role="status" aria-live="polite"></div>
  </div>
<script>
const INITIAL = __DASHBOARD_DATA__;
let SNAP = INITIAL;
const INITIAL_TOTALS = (INITIAL.analytics && INITIAL.analytics.totals) || {};
let LAST_KPIS = {};
let LAST_SALES = Number(INITIAL_TOTALS.sales || 0);
let LAST_REVENUE = Number(INITIAL_TOTALS.revenue || 0);
let LIVE_VERSION = null, LIVE_POLL = null, LIVE_SSE = null, SNAP_REFRESHING = false, SNAP_DIRTY = false, TOAST_TIMER = null;
const $ = (id)=>document.getElementById(id);
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,m=>({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[m]));}
function money(n){n=Number(n||0); try{return new Intl.NumberFormat(undefined,{style:'currency',currency:'USD',maximumFractionDigits:2}).format(n);}catch(e){return '$'+n.toFixed(2);} }
function num(n){return Number(n||0).toLocaleString();}
const TOKEN = '__DASHBOARD_TOKEN__';
async function apiGet(path){ const sep = path.includes('?') ? '&' : '?'; return api(path + sep + 'token=' + encodeURIComponent(TOKEN), {method:'GET'}); }
async function apiPost(path, obj){ const sep = path.includes('?') ? '&' : '?'; return api(path + sep + 'token=' + encodeURIComponent(TOKEN), {method:'POST', body: JSON.stringify(obj||{})}); }
let RECONNECT_TIMER = null;
function dashboardReconnect(){
  setLiveChip('bad', 'Local server offline. Reconnecting...');
  if (RECONNECT_TIMER) return;
  RECONNECT_TIMER = setInterval(async ()=>{
    try { const r = await fetch(location.pathname + location.search, {method:'GET', cache:'no-store'}); if (r.ok) { clearInterval(RECONNECT_TIMER); RECONNECT_TIMER = null; location.reload(); } } catch(e) {}
  }, 2500);
}
async function api(url, opts={}){ let r; try { r=await fetch(url,{headers:{'Content-Type':'application/json'},...opts}); } catch(e){ dashboardReconnect(); throw new Error('Cannot reach the local dashboard server. Reconnecting...'); } const t=await r.text(); let d={}; try{d=JSON.parse(t);}catch(e){d={raw:t};} if(!r.ok) throw new Error(d.error||d.raw||('HTTP '+r.status)); return d; }
function setPage(name){ document.querySelectorAll('.navbtn').forEach(b=>b.classList.toggle('active', b.dataset.page===name)); document.querySelectorAll('.page').forEach(p=>p.classList.toggle('active', p.id==='page-'+name)); }
document.querySelectorAll('.navbtn').forEach(b=>b.addEventListener('click',()=>setPage(b.dataset.page)));
function bars(rows, valueKey, labelKey, fmt){ const max=Math.max(1,...rows.map(r=>Number(r[valueKey]||0))); return rows.length?rows.map(r=>{const v=Number(r[valueKey]||0); const w=Math.max(2,Math.round(v/max*100)); return `<div class="barrow"><div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r[labelKey]||'')}</div><div class="bar"><i style="width:${w}%"></i></div><div style="text-align:right;color:#f0d7d6">${esc(fmt?fmt(v,r):String(v))}</div></div>`;}).join(''):'<div class="muted">No data.</div>'; }
let AI_STATUS = {state:'checking', model:'free-claude-code', message:'Checking Free Claude Code status...'};
function renderAiStatus(s){
  AI_STATUS = s || {state:'offline', model:'free-claude-code', message:'Free Claude Code is not running.'};
  const state = String(AI_STATUS.state || 'offline');
  const ready = state === 'ready';
  const label = state === 'ready' ? 'Running' : state === 'needs_key' ? 'Set key' : state === 'missing' ? 'Model missing' : state === 'checking' ? 'Checking' : 'Offline';
  const chip = $('aiChip');
  if (chip) { chip.className = 'chip ' + (ready ? 'good' : (state === 'checking' ? '' : 'bad')); chip.textContent = 'Free Claude Code: ' + label; }
  const box = $('aiStatus');
  if (box) {
    const model = AI_STATUS.model || 'free-claude-code';
    const bits = [];
    if (AI_STATUS.url) bits.push(AI_STATUS.url);
    if (AI_STATUS.version) bits.push(AI_STATUS.version);
    if (AI_STATUS.detail) bits.push(AI_STATUS.detail);
    box.innerHTML = `<div class="row"><strong>Free Claude Code: ${esc(label)}</strong><span class="pill ${ready ? 'good' : (state === 'checking' ? '' : 'bad')}">${esc(model)}</span></div><div class="muted" style="margin-top:6px">${esc(AI_STATUS.message || '')}</div>` + (bits.length ? `<div class="small" style="margin-top:6px">${esc(bits.join(' • '))}</div>` : '');
  }
  const chs = $('chatHeadSub'); if (chs) chs.textContent = 'Free Claude Code: ' + label + ' • ' + (AI_STATUS.model || 'free-claude-code');
}
async function refreshAiStatus(){ try { renderAiStatus(await apiGet('/api/ai-status')); } catch(e) { renderAiStatus({state:'offline', model:'free-claude-code', message:'AI status check failed: ' + e.message}); } }
function showToast(text){ const el=$('liveToast'); if(!el) return; el.textContent=text; el.classList.add('show'); clearTimeout(TOAST_TIMER); TOAST_TIMER=setTimeout(()=>el.classList.remove('show'), 6000); }
function render(){
  const a = SNAP.analytics || {totals:{},products:[],orders:[]};
  const t = a.totals || {};
  $('chipUpdated').textContent = 'Updated: ' + (SNAP.generated || 'n/a');
  $('subtitle').textContent = 'Private local manager • ' + (SNAP.update && SNAP.update.version ? ('update v'+SNAP.update.version) : 'no update manifest');
  const kpis = [['Company Worth', money(t.company_worth||0), t.worth_basis || 'Recorded net only'],['Revenue', money(t.revenue||0), (t.orders||0)+' recorded order(s)'],['Net Profit', money(t.net||0), 'Recorded'],['Views', num(t.views||0), 'Recorded app views'],['Impressions', num(t.impressions||0), 'Proxy/connected metrics'],['Sales', num(t.sales||0), 'Recorded']];
  const changed = new Set();
  kpis.forEach(k=>{ if (Object.prototype.hasOwnProperty.call(LAST_KPIS,k[0]) && LAST_KPIS[k[0]] !== k[1]) changed.add(k[0]); LAST_KPIS[k[0]] = k[1]; });
  const kpiHtml = kpis.map(k=>`<div class="card${changed.has(k[0]) ? ' flash' : ''}"><div class="label">${esc(k[0])}</div><div class="stat">${esc(k[1])}</div><div class="muted">${esc(k[2])}</div></div>`).join('');
  $('kpis').innerHTML = kpiHtml; $('kpis2').innerHTML = kpiHtml;
  const impRows = (SNAP.impressions||[]).map(x=>({label: x.platform + ' • ' + x.metric, value: x.value==null?0:Number(x.value||0), status:x.status, note:x.note, raw:x.value}));
  $('impressionsChart').innerHTML = bars(impRows.filter(r=>r.raw!=null), 'value', 'label', (v)=>num(v));
  $('impressionsTable').innerHTML = `<div style="overflow:auto"><table><thead><tr><th>Platform</th><th>Metric</th><th>Status</th><th>Value</th><th>Note</th></tr></thead><tbody>${(SNAP.impressions||[]).map(r=>`<tr><td>${esc(r.platform)}</td><td>${esc(r.metric)}</td><td><span class="pill ${r.status==='connected'||r.status==='recorded'?'good':(r.status==='partial'?'warn':'bad')}">${esc(r.status)}</span></td><td>${r.value==null?'<span class="muted">n/a</span>':esc(num(r.value))}</td><td class="muted">${esc(r.note||'')}</td></tr>`).join('')}</tbody></table></div>`;
  const prods = a.products || [];
  $('salesChart').innerHTML = bars(prods,'sales','title',v=>num(v));
  $('viewsChart').innerHTML = bars(prods,'views','title',v=>num(v));
  $('revenueChart').innerHTML = bars(prods,'revenue','title',v=>money(v));
  $('appsTable').innerHTML = prods.length ? `<div style="overflow:auto"><table><thead><tr><th>App</th><th>Version</th><th>Views</th><th>Sales</th><th>Price</th><th>Revenue</th><th>Net</th></tr></thead><tbody>${prods.map(p=>`<tr><td><strong>${esc(p.title)}</strong><div class="small">${esc(p.slug)}</div></td><td>${esc(p.version||'')}</td><td>${esc(num(p.views||0))}</td><td>${esc(num(p.sales||0))}</td><td>${esc(money(p.price||0))}</td><td>${esc(money(p.revenue||0))}</td><td>${esc(money(p.net||0))}</td></tr>`).join('')}</tbody></table></div>` : '<div class="muted">No app data.</div>';
  const orderRows = (a.orders || []).slice().reverse();
  const ot = $('ordersTable');
  if (ot) { ot.innerHTML = orderRows.length ? `<div style="overflow:auto"><table><thead><tr><th>Time</th><th>Product</th><th>Amount</th><th>Source</th><th>Status</th></tr></thead><tbody>${orderRows.slice(0, 25).map(o=>`<tr><td class="small">${esc(o.date||'')}</td><td><strong>${esc(o.product||o.slug||'')}</strong></td><td>${esc(money(o.amount||0))} ${esc(o.currency||'USD')}</td><td class="muted">${esc(o.source||'recorded')}</td><td><span class="pill good">${esc(o.status||'paid')}</span></td></tr>`).join('')}</tbody></table></div>` : '<div class="muted">No orders yet. New purchases show here immediately.</div>'; }
  const salesNow = Number(t.sales || 0), revNow = Number(t.revenue || 0);
  if (salesNow > LAST_SALES || revNow > LAST_REVENUE) {
    const dSales = salesNow - LAST_SALES;
    const latest = orderRows[0];
    showToast('New sale' + (dSales > 1 ? 's: +' + dSales : '') + ' • ' + (latest ? (latest.product || '') + ' • ' : '') + 'Revenue ' + money(revNow));
  }
  LAST_SALES = salesNow; LAST_REVENUE = revNow;
  const sig = SNAP.signals || {}; const site=sig.site||{}; const gh=sig.github||{}; const dc=sig.discord||{}; const yt=sig.youtube||{};
  $('statusBox').innerHTML = [['Website', site.available?`Online • ${num(site.bytes||0)} bytes • catalog live ${site.catalog_live||0}`:(site.reason||'Not available'), site.available?'good':'bad'],['GitHub', gh.available?`Connected • stars ${num(gh.stars||0)}`:(gh.reason||'Not connected'), gh.available?'good':'warn'],['Discord', dc.available?`Connected • members ${num(dc.unique_members||0)}`:(dc.reason||'Not connected'), dc.available?'good':'warn'],['YouTube', yt.available?`Connected • views ${num(yt.views||0)} • subs ${num(yt.subscribers||0)}`:(yt.reason||'Not connected'), yt.available?'good':'warn'],['Update/Actions','GitHub Actions update workflows kept active (pages + 4 update workflows).','good']].map(r=>`<div class="item"><div class="row"><strong>${esc(r[0])}</strong><span class="pill ${r[2]}">${esc(r[2])}</span></div><div class="muted" style="margin-top:6px">${esc(r[1])}</div></div>`).join('');
  renderApps(); renderComments(); renderChat(); renderPlan(); renderBrain();
}
function renderApps(){
  const box = $('appsManager'); if (!box) return;
  const apps = SNAP.apps || [];
  if (!apps.length) { box.innerHTML = '<div class="muted">No published apps found.</div>'; return; }
  box.innerHTML = apps.map(a=>{
    const free = !!a.free || Number(a.price || 0) <= 0;
    const input = free ? '<span class="pill">Free</span>' : `<input type="number" class="price-input" data-slug="${esc(a.slug)}" min="1" max="5" step="0.01" value="${Number(a.price || 0).toFixed(2)}" style="width:100px">`;
    const button = free ? '' : `<button class="action save-price" data-slug="${esc(a.slug)}">Save Price</button>`;
    return `<div class="item"><div class="row"><div><strong>${esc(a.title)}</strong><div class="small">${esc(a.slug)} • v${esc(a.version || '')} • ${esc(a.tier || 'full')} tier</div></div><span class="pill good">Published</span></div><div class="row" style="margin-top:10px"><div class="muted">Sales: ${num(a.sales || 0)} • Views: ${num(a.views || 0)} • Revenue: ${money(a.revenue || 0)}</div><div style="display:flex;gap:8px;align-items:center"><span class="small">Price</span>${input}${button}</div></div></div>`;
  }).join('');
  box.querySelectorAll('.save-price').forEach(btn=>btn.addEventListener('click', async ()=>{
    const slug = btn.dataset.slug;
    const input = box.querySelector(`.price-input[data-slug="${CSS.escape(slug)}"]`);
    if (!input) return;
    const value = Number(input.value);
    if (!Number.isFinite(value)) { alert('Enter a valid price.'); return; }
    btn.disabled = true;
    try {
      const r = await apiPost('/api/apps/price', {slug, price: value});
            showToast(r.message || 'Price updated.');
      await refreshSnapshot();
    } catch(e) { alert(e.message); } finally { btn.disabled = false; }
  }));
  box.querySelectorAll('.price-input').forEach(input=>input.addEventListener('keydown',(e)=>{
    if(e.key==='Enter') {
      const btn = box.querySelector(`.save-price[data-slug="${CSS.escape(input.dataset.slug)}"]`);
      if(btn) btn.click();
    }
  }));
}
function renderComments(){ const c=SNAP.comments||{items:[],unavailable:[],counts:{}}; const filter=$('commentFilter'); const keep=filter.value||'all'; const platforms=['all',...Array.from(new Set((c.items||[]).map(x=>x.platform).filter(Boolean)))]; filter.innerHTML=platforms.map(p=>`<option value="${esc(p)}"${p===keep?' selected':''}>${esc(p==='all'?'All platforms':p)}</option>`).join(''); const items=(c.items||[]).filter(x=>keep==='all'||x.platform===keep); $('commentsList').innerHTML = items.length?items.slice(0,80).map(x=>`<div class="item"><div class="row"><strong>${esc(x.platform||'')}</strong><span class="pill">${esc(x.channel||x.status||'')}</span></div><div class="muted" style="margin-top:4px">${esc(x.author||'user')}${x.date?' • '+esc(x.date):''}</div><div style="margin-top:8px;white-space:pre-wrap">${esc(x.text||'')}</div></div>`).join(''):'<div class="muted">No comments/chats imported yet.</div>'; const un=c.unavailable||[]; $('commentStatus').innerHTML = `<div class="item"><div class="row"><strong>Imported comments</strong><span class="pill good">${esc(String(c.counts?.total||0))}</span></div><div class="muted" style="margin-top:6px">Site: ${esc(String(c.counts?.site||0))} • Discord: ${esc(String(c.counts?.discord||0))} • YouTube: ${esc(String(c.counts?.youtube||0))}</div></div>` + un.map(u=>`<div class="item"><div class="row"><strong>${esc(u.platform)}</strong><span class="pill warn">not connected</span></div><div class="muted" style="margin-top:6px">${esc(u.reason||'No connector')}</div>${u.needs?`<div class="small" style="margin-top:6px">Needs: ${esc(u.needs)}</div>`:''}</div>`).join(''); }
const CHAT_JOB = {poll:null};
function showChatProgress(state){
  const loader=$('chatLoader'), loaderTask=$('chatLoaderTask'), loaderPct=$('chatLoaderPct'), loaderBar=$('chatLoaderBar'), stepsBox=$('chatSteps');
  if(!loader) return;
  const task = state && state.task ? String(state.task) : '';
  const pct = Math.max(0, Math.min(100, Number(state && state.progress || 0)));
  const running = !!(state && (state.running || state.status === 'running'));
  if(task && running){
    loader.classList.add('show');
    if(loaderTask) loaderTask.innerHTML = '<span class="muted" style="font-weight:500">AI is working: </span>'+esc(task);
    if(loaderPct) loaderPct.textContent = pct + '%';
    if(loaderBar) loaderBar.style.width = pct + '%';
    if(stepsBox) stepsBox.innerHTML = (state.detail ? '<div><span class="muted">AI: </span>'+esc(String(state.detail))+'</div>' : '') + (state.steps||[]).map(s=>{
      const mark = s.status==='done' ? '✓' : (s.status==='failed' ? '✗' : '•');
      const cls = s.status==='done' ? 'st-done' : (s.status==='failed' ? 'st-failed' : '');
      return '<div class="'+cls+'">'+mark+' '+esc(String(s.task||''))+' — '+esc(String(s.progress??0))+'%'+(s.detail?' <span class="muted">('+esc(String(s.detail))+')</span>':'')+'</div>';
    }).join('');
    scrollChat();
  } else {
    loader.classList.remove('show');
    if(loaderBar) loaderBar.style.width='0%';
    if(stepsBox) stepsBox.innerHTML='';
    if(loaderTask) loaderTask.textContent='Thinking...';
    if(loaderPct) loaderPct.textContent='0%';
  }
}
function updateChatLoader(){ showChatProgress(SNAP.progress || null); }
async function pollChatProgress(){
  try { const st = await apiPost('/api/chat/progress', {}); showChatProgress(st); return st; } catch(e){ return null; }
}
function scrollChat(){ const sc=$('chatScroll'); if(sc) sc.scrollTop=sc.scrollHeight; }
let Q_KEY = '';
function renderQuestion(){
  const box=$('chatQuestion'); if(!box) return;
  const q=SNAP.question;
  const key = (q && q.status==='open' && q.question) ? String(q.id||q.created||q.question) : '';
  if(key === Q_KEY) return;
  Q_KEY = key;
  if(!key){ box.innerHTML=''; return; }
  const opts=Array.isArray(q.options)?q.options:[];
  box.innerHTML = '<div class="qcard">'
    + '<div class="q-title">Question from the AI</div>'
    + '<div class="q-text">'+esc(q.question)+'</div>'
    + (opts.length ? '<div class="qopts">'+opts.map((o,i)=>'<button class="qopt" data-i="'+i+'">'+esc(o)+'</button>').join('')+'</div>' : '')
    + '<div class="q-other"><input id="qOther" placeholder="Or type your own answer..."><button class="action secondary" id="qSend">Answer</button></div>'
    + '</div>';
  box.querySelectorAll('.qopt').forEach(b=>b.addEventListener('click',()=>{
    const v=opts[Number(b.dataset.i)]||'';
    if(v) sendChatMessage(v);
  }));
  const sendOther=()=>{ const el=$('qOther'); const v=el?el.value.trim():''; if(v) sendChatMessage(v); };
  const qs=$('qSend'); if(qs) qs.addEventListener('click', sendOther);
  const qo=$('qOther'); if(qo) qo.addEventListener('keydown',(e)=>{ if(e.key==='Enter' && !e.isComposing){ e.preventDefault(); sendOther(); }});
  scrollChat();
}
function md(text){
  let s = esc(text || '');
  const blocks = [];
  s = s.replace(/```[a-zA-Z0-9_-]*\r?\n([\s\S]*?)```/g, (m, code)=>{ blocks.push('<pre><code>'+code.replace(/\n$/,'')+'</code></pre>'); return '\n@@CODE'+(blocks.length-1)+'@@\n'; });
  s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/^#{1,6}\s+(.+)$/gm, '<strong>$1</strong>');
  s = s.replace(/^\s*[-*•]\s+(.+)$/gm, '<li>$1</li>');
  s = s.replace(/(<li>[\s\S]*?<\/li>)(\s*<li>[\s\S]*?<\/li>)*/g, m => '<ul>'+m+'</ul>');
  s = s.split(/\n{2,}/).map(p=>{
    const t = p.trim();
    if(!t) return '';
    if(/^@@CODE\d+@@$/.test(t)) return t;
    if(/^<ul>/.test(t)) return t;
    if(/^<pre>/.test(t)) return t;
    return '<p>'+t.replace(/\n/g,'<br>')+'</p>';
  }).join('');
  return s.replace(/@@CODE(\d+)@@/g, (m,i)=>blocks[Number(i)] || '');
}
function renderChat(){
  const msgs=(SNAP.chat&&SNAP.chat.messages)||[];
  const box=$('chatBox'); if(!box) return;
  if(!msgs.length){
    const tips=[['Make a new app','Plan, build, check and publish a new tool'],['Run a command','Run a real command on this PC'],['Fix a problem','Find the bug, fix it and check it again'],['What should I improve?','Look at weak points and next actions']];
    box.innerHTML = '<div class="chat-empty"><div class="big">AI</div><h3>How can I help with Slingshot today?</h3><div class="muted">I think first, then act on this PC. I can plan and build an app, change a price, run a command or check your data.</div><div class="suggests">'
      + tips.map(x=>'<button class="suggest" data-fill="'+esc(x[0])+'"><b>'+esc(x[0])+'</b>'+esc(x[1])+'</button>').join('')
      + '</div></div>';
    box.querySelectorAll('.suggest').forEach(b=>b.addEventListener('click',()=>{ const i=$('chatInput'); if(!i) return; i.value=b.dataset.fill||''; i.focus(); autoSize(); }));
  } else {
    box.innerHTML = msgs.slice(-60).map(m=>{
      const role = m.role === 'user' ? 'user' : 'assistant';
      const avatar = role==='user' ? '<div class="avatar me">You</div>' : '<div class="avatar ai">AI</div>';
      const meta = role==='user' ? 'You' : ('Slingshot Work AI' + (m.model ? ' • ' + m.model : ''));
      const chip = (role==='assistant' && m.task) ? '<div class="task-chip">'+esc(String(m.task))+'</div>' : '';
      const body = role==='user' ? esc(m.content||'').replace(/\n/g,'<br>') : md(m.content||'');
      return '<div class="msg '+role+'">'+avatar+'<div class="body"><div class="meta">'+esc(meta)+'</div>'+chip+'<div class="bubble">'+body+'</div></div></div>';
    }).join('');
  }
  renderQuestion();
  updateChatLoader();
  scrollChat();
}
function renderPlan(){ const q=(SNAP.publish_queue&&SNAP.publish_queue.items)||[]; $('publishQueue').innerHTML = q.length? q.slice().reverse().slice(0,8).map(it=>`<div class="item"><div class="row"><strong>${esc(it.title||it.type||'publish')}</strong><span class="pill ${it.status==='queued'?'warn':'good'}">${esc(it.status||'')}</span></div><div class="muted" style="margin-top:6px">${esc((it.platforms||[]).join(', '))}</div><div class="small" style="margin-top:6px">${esc(it.note||'')}</div></div>`).join(''):'<div class="muted">No publish items queued.</div>'; }
function renderBrain(){ const b=SNAP.brain||{}; const weak=(b.weak_points||[]).slice(-8).reverse(); const ideas=(b.ideas||[]).slice(-8).reverse(); const lessons=(b.lessons||[]).slice(-6).reverse(); $('brainBox').innerHTML = `<div class="item"><div class="label">Weak points</div>${weak.length?`<ul style="margin:8px 0 0 18px;color:#f0d9d8">${weak.map(x=>`<li style="margin:6px 0">${esc(x)}</li>`).join('')}</ul>`:'<div class="muted" style="margin-top:6px">No weak points learned yet. Click Learn Now.</div>'}</div><div class="item"><div class="label">Ideas / next actions</div>${ideas.length?`<ul style="margin:8px 0 0 18px;color:#f0d9d8">${ideas.map(x=>`<li style="margin:6px 0">${esc(x)}</li>`).join('')}</ul>`:'<div class="muted" style="margin-top:6px">No ideas yet.</div>'}</div><div class="item"><div class="label">Recent lessons</div>${lessons.length?`<div class="list" style="margin-top:8px">${lessons.map(x=>`<div class="small">${esc(x)}</div>`).join('')}</div>`:'<div class="muted" style="margin-top:6px">No lessons yet.</div>'}</div>` + ((SNAP.ai_learning&&(SNAP.ai_learning.recent_mistakes||[]).length)?`<div class="item"><div class="label">AI mistakes learned (${esc(String(SNAP.ai_learning.mistakes||0))})</div><div class="list" style="margin-top:8px">${SNAP.ai_learning.recent_mistakes.map(x=>`<div class="small"><strong>${esc(x.id||'')}</strong> ${esc(x.mistake||'')}${Number(x.hits||1)>1?' (x'+esc(String(x.hits))+')':''}<br>Fix: ${esc(x.fix||'')}</div>`).join('')}</div></div>`:''); }
function setLiveChip(cls, text){ const c=$('liveChip'); if(!c) return; c.className='chip ' + cls; c.textContent=text; }
async function refreshSnapshot(){ if (SNAP_REFRESHING) { SNAP_DIRTY = true; return; } SNAP_REFRESHING = true; try { do { SNAP_DIRTY = false; SNAP = await apiGet('/api/snapshot'); render(); } while (SNAP_DIRTY); } finally { SNAP_REFRESHING = false; } }
async function pollLive(){ try { const st = await apiGet('/api/live?once=1'); if (LIVE_VERSION === null) LIVE_VERSION = st.version; else if (st.version !== LIVE_VERSION) { LIVE_VERSION = st.version; await refreshSnapshot(); } } catch(e) { setLiveChip('bad', 'Live: offline'); } }
function startPolling(){ if (LIVE_POLL) return; pollLive(); LIVE_POLL = setInterval(pollLive, 1000); }
function stopPolling(){ if (LIVE_POLL) { clearInterval(LIVE_POLL); LIVE_POLL = null; } }
function connectLive(){
  if (!window.EventSource) { setLiveChip('warn', 'Live: polling'); startPolling(); return; }
  try { LIVE_SSE = new EventSource('/api/live?token=' + encodeURIComponent(TOKEN)); } catch(e) { setLiveChip('warn', 'Live: polling'); startPolling(); return; }
  LIVE_SSE.onopen = () => { setLiveChip('good', 'Live updates: on'); stopPolling(); };
  LIVE_SSE.addEventListener('change', async (ev) => { try { const d = JSON.parse(ev.data || '{}'); if (d.version) LIVE_VERSION = d.version; } catch(e) {} try { await refreshSnapshot(); } catch(e) { setLiveChip('warn', 'Live: retrying...'); } });
  LIVE_SSE.onerror = () => { setLiveChip('warn', 'Live: reconnecting...'); startPolling(); };
}
$('refreshComments').onclick = refreshSnapshot; $('refreshAll').onclick = refreshSnapshot;
$('learnNow').onclick = async ()=>{ $('learnNow').disabled=true; try{ const r=await apiPost('/api/learn',{}); $('learnResult').innerHTML = `<div class="item"><div class="label">Learn result</div><div class="muted" style="margin-top:6px">${esc(r.lesson||'Learned.')}</div></div>` + (r.weak_points||[]).map(x=>`<div class="item"><strong>Weak point</strong><div class="muted" style="margin-top:6px">${esc(x)}</div></div>`).join(''); await refreshSnapshot(); } catch(e){ alert(e.message); } finally { $('learnNow').disabled=false; } };
function autoSize(){ const t=$('chatInput'); if(!t) return; t.style.height='auto'; t.style.height=Math.min(180, Math.max(46, t.scrollHeight || 46))+'px'; }
$('chatInput').addEventListener('input', autoSize);
async function sendChatMessage(msgArg){
  const t=$('chatInput');
  const msg=(msgArg!==undefined ? String(msgArg) : '').trim() || (t.value||'').trim();
  if(!msg) return;
  const btn=$('sendChat'); if(btn.disabled) return; btn.disabled=true;
  if(msgArg===undefined) t.value='';
  autoSize();
  SNAP.question = null; renderQuestion();
  SNAP.chat = SNAP.chat || {messages:[]};
  SNAP.chat.messages = (SNAP.chat.messages||[]).concat([{role:'user', content: msg}]);
  renderChat();
  let finished=false, pollTimer=null;
  const stopPolling=()=>{ if(pollTimer){ clearInterval(pollTimer); pollTimer=null; } };
  const finish=async ()=>{ if(finished) return; finished=true; stopPolling(); await refreshSnapshot(); await refreshAiStatus(); };
  pollTimer=setInterval(async ()=>{ if(finished) return; const st=await pollChatProgress(); if(st) showChatProgress(st); }, 700);
  try {
    const r = await apiPost('/api/chat', {message: msg});
    if(r && r.ok === false) throw new Error(r.error || 'Free Claude Code did not answer.');
    if(r.question){ SNAP.question = r.question; renderQuestion(); }
    if(r.task) showChatProgress({task:r.task, progress:r.progress??0, running:!!r.running, status: r.running?'running':'done', detail:(r.state&&r.state.detail)||r.detail||'', steps:(r.state&&r.state.steps)||[], steps_total:(r.state&&r.state.steps_total)||0, step:(r.state&&r.state.step)||0});
    if(r.running){
      for(let i=0;i<900 && !finished;i++){
        const st = await pollChatProgress();
        if(st && !st.running){ showChatProgress(st); break; }
        await new Promise(res=>setTimeout(res, 800));
      }
    }
    await finish();
  } catch(e){
    finished=true; stopPolling();
    SNAP.chat.messages = (SNAP.chat.messages||[]).slice(0, -1);
    renderChat();
    if(msgArg===undefined){ t.value=msg; autoSize(); }
    alert(e.message);
  } finally { btn.disabled=false; }
}
$('sendChat').onclick = ()=>sendChatMessage();
$('chatInput').addEventListener('keydown',(e)=>{ if(e.key==='Enter' && !e.shiftKey && !e.isComposing){ e.preventDefault(); $('sendChat').click(); }});
$('clearChat').onclick = async ()=>{ if(!confirm('Start a new chat? The current messages will be cleared.')) return; try{ await apiPost('/api/chat/clear',{}); SNAP.chat={messages:[]}; SNAP.question=null; SNAP.progress={}; showChatProgress(null); renderChat(); } catch(e){ alert(e.message); } };
$('teachAi').onclick = async ()=>{ const mistake=prompt('What mistake did the AI make?'); if(!mistake) return; const fix=prompt('What is the correct rule or fix?'); if(!fix) return; try{ const r=await apiPost('/api/work-ai/learn',{mistake,fix,source:'dashboard'}); alert('Saved lesson '+(r.lesson?.id||'')+'. The AI will use it in the next answer.'); await refreshSnapshot(); } catch(e){ alert(e.message); } };
$('runTerm').onclick = async ()=>{
  const cmd = $('termInput').value.trim(); if(!cmd) return;
  const out = $('termOutput'); out.textContent += '$ ' + cmd + '\n'; out.scrollTop = out.scrollHeight;
  try {
    const r = await apiPost('/api/terminal/run', {command: cmd});
    if (r.stdout) out.textContent += r.stdout;
    if (r.stderr) out.textContent += r.stderr;
    out.textContent += '\n[exit ' + (r.code ?? '?') + ']\n';
  } catch(e) { out.textContent += '\nError: ' + e.message + '\n'; }
  out.scrollTop = out.scrollHeight;
};
$('clearTerm').onclick = ()=>{ $('termOutput').textContent=''; };
$('termInput').addEventListener('keydown', (e)=>{ if(e.key==='Enter' && (e.ctrlKey||e.metaKey)){ $('runTerm').click(); } });
render();
refreshAiStatus();
refreshSnapshot().catch(()=>{});
connectLive();
setInterval(()=>{ refreshSnapshot().catch(()=>dashboardReconnect()); }, 30000);
setInterval(()=>{ refreshAiStatus(); }, 5000);
</script>
</body>
</html>"""


def build_dashboard_html(token: str = "") -> str:
    data_json = json.dumps(dashboard_data(), ensure_ascii=False).replace("</", "<\\/")
    # Replace the token placeholder first: snapshot data can itself contain the
    # literal "__DASHBOARD_TOKEN__" string (e.g. a security-scan snippet), and
    # replacing it afterwards would inject the live token into embedded data.
    return TEMPLATE.replace("__DASHBOARD_TOKEN__", token or "").replace("__DASHBOARD_DATA__", data_json)


def main() -> int:
    out = ROOT / "dashboard.html"
    out.write_text(build_dashboard_html(), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
