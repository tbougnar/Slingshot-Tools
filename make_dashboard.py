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
            "plan": None,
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
    .footer{margin-top:14px;color:var(--muted);font-size:12px;text-align:center}
  </style>
</head>
<body>
  <div class="app">
    <div class="top">
      <div class="brand"><div class="logo">S</div><div><h1>Slingshot Manager</h1><div class="sub" id="subtitle">Private local manager</div></div></div>
      <div class="chips"><span class="chip good">Local-only</span><span class="chip">Token protected</span><span class="chip" id="chipUpdated">Loading...</span></div>
    </div>
    <div class="layout">
      <aside class="side">
        <button class="navbtn active" data-page="overview">Overview</button>
        <button class="navbtn" data-page="analytics">Analytics</button>
        <button class="navbtn" data-page="comments">Comments / Chats</button>
        <button class="navbtn" data-page="chat">AI Chatbot</button>
        <button class="navbtn" data-page="ideas">Idea Maker / Learn</button>
        <button class="navbtn" data-page="updates">Update / Security</button>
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
          <div class="two">
            <div class="card"><h2>AI Chatbot (Build / Price / Publish)</h2>
              <div class="muted" style="margin-bottom:10px">Strict Slingshot context. Token-minimized prompts. Plans app, asks price ($1-$5), asks publish platforms, queues actions.</div>
              <div id="chatBox" class="chatbox"></div>
              <div class="composer"><textarea id="chatInput" placeholder="Example: make an app that renames photos by date taken..."></textarea>
                <div style="display:flex;flex-direction:column;gap:8px;min-width:140px"><button class="action" id="sendChat">Send</button><button class="action secondary" id="newPlan">New App Plan</button></div>
              </div>
              <div class="small" style="margin-top:8px">Tip: Ctrl+Enter to send.</div>
            </div>
            <div class="card"><h2>Active App Plan</h2><div id="planBox" class="list"></div>
              <div class="toolbar" style="margin-top:10px"><button class="action secondary" id="buildApp">Build App (local)</button><button class="action secondary" id="queuePublish">Queue Publish</button></div>
              <div class="small">Build uses existing local make_app pipeline (can take minutes). Publish is queued locally; actual posting needs platform credentials/connectors.</div>
              <h2 style="margin-top:14px">Publish Queue</h2><div id="publishQueue" class="list"></div>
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
        <section class="page" id="page-updates">
          <div class="two">
            <div class="card"><h2>Update / Security Queue</h2>
              <div class="muted" style="margin-bottom:10px">Scans local tracked files for obvious security issues and queues them for GitHub Actions pickup. Website/update workflows remain in GitHub Actions.</div>
              <div class="toolbar"><button class="action" id="scanSecurity">Scan Security</button><button class="action secondary" id="queueSecurity">Queue Selected for GitHub</button></div>
              <div id="securityList" class="list"></div>
            </div>
            <div class="card"><h2>Update System Status</h2><div id="updateBox" class="list"></div>
              <h2 style="margin-top:14px">Google Drive Handoff (Manual Setup)</h2>
              <div class="item"><div class="muted">Auto-send to Google Drive is not enabled because no Google Drive credentials are configured in this repo. Security findings are queued locally to <code>data/security_github_queue.json</code> (GitHub Actions pickup) and <code>data/google_drive_queue.json</code> (Drive handoff). Add credentials in local config/secrets when ready.</div></div>
            </div>
          </div>
        </section>
      </main>
    </div>
    <div class="footer">Slingshot Tools Manager • local private app • dark red</div>
  </div>
<script>
const INITIAL = __DASHBOARD_DATA__;
let SNAP = INITIAL;
const $ = (id)=>document.getElementById(id);
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,m=>({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[m]));}
function money(n){n=Number(n||0); try{return new Intl.NumberFormat(undefined,{style:'currency',currency:'USD',maximumFractionDigits:2}).format(n);}catch(e){return '$'+n.toFixed(2);} }
function num(n){return Number(n||0).toLocaleString();}
const TOKEN = '__DASHBOARD_TOKEN__';
async function apiGet(path){ const sep = path.includes('?') ? '&' : '?'; return api(path + sep + 'token=' + encodeURIComponent(TOKEN), {method:'GET'}); }
async function apiPost(path, obj){ const sep = path.includes('?') ? '&' : '?'; return api(path + sep + 'token=' + encodeURIComponent(TOKEN), {method:'POST', body: JSON.stringify(obj||{})}); }
async function api(url, opts={}){ const r=await fetch(url,{headers:{'Content-Type':'application/json'},...opts}); const t=await r.text(); let d={}; try{d=JSON.parse(t);}catch(e){d={raw:t};} if(!r.ok) throw new Error(d.error||d.raw||('HTTP '+r.status)); return d; }
function setPage(name){ document.querySelectorAll('.navbtn').forEach(b=>b.classList.toggle('active', b.dataset.page===name)); document.querySelectorAll('.page').forEach(p=>p.classList.toggle('active', p.id==='page-'+name)); }
document.querySelectorAll('.navbtn').forEach(b=>b.addEventListener('click',()=>setPage(b.dataset.page)));
function bars(rows, valueKey, labelKey, fmt){ const max=Math.max(1,...rows.map(r=>Number(r[valueKey]||0))); return rows.length?rows.map(r=>{const v=Number(r[valueKey]||0); const w=Math.max(2,Math.round(v/max*100)); return `<div class="barrow"><div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r[labelKey]||'')}</div><div class="bar"><i style="width:${w}%"></i></div><div style="text-align:right;color:#f0d7d6">${esc(fmt?fmt(v,r):String(v))}</div></div>`;}).join(''):'<div class="muted">No data.</div>'; }
function render(){
  const a = SNAP.analytics || {totals:{},products:[],orders:[]};
  const t = a.totals || {};
  $('chipUpdated').textContent = 'Updated: ' + (SNAP.generated || 'n/a');
  $('subtitle').textContent = 'Private local manager • ' + (SNAP.update && SNAP.update.version ? ('update v'+SNAP.update.version) : 'no update manifest');
  const kpis = [['Company Worth', money(t.company_worth||0), t.worth_basis || 'Recorded net only'],['Revenue', money(t.revenue||0), (t.orders||0)+' recorded order(s)'],['Net Profit', money(t.net||0), 'Recorded'],['Views', num(t.views||0), 'Recorded app views'],['Impressions', num(t.impressions||0), 'Proxy/connected metrics'],['Sales', num(t.sales||0), 'Recorded']];
  const kpiHtml = kpis.map(k=>`<div class="card"><div class="label">${esc(k[0])}</div><div class="stat">${esc(k[1])}</div><div class="muted">${esc(k[2])}</div></div>`).join('');
  $('kpis').innerHTML = kpiHtml; $('kpis2').innerHTML = kpiHtml;
  const impRows = (SNAP.impressions||[]).map(x=>({label: x.platform + ' • ' + x.metric, value: x.value==null?0:Number(x.value||0), status:x.status, note:x.note, raw:x.value}));
  $('impressionsChart').innerHTML = bars(impRows.filter(r=>r.raw!=null), 'value', 'label', (v)=>num(v));
  $('impressionsTable').innerHTML = `<div style="overflow:auto"><table><thead><tr><th>Platform</th><th>Metric</th><th>Status</th><th>Value</th><th>Note</th></tr></thead><tbody>${(SNAP.impressions||[]).map(r=>`<tr><td>${esc(r.platform)}</td><td>${esc(r.metric)}</td><td><span class="pill ${r.status==='connected'||r.status==='recorded'?'good':(r.status==='partial'?'warn':'bad')}">${esc(r.status)}</span></td><td>${r.value==null?'<span class="muted">n/a</span>':esc(num(r.value))}</td><td class="muted">${esc(r.note||'')}</td></tr>`).join('')}</tbody></table></div>`;
  const prods = a.products || [];
  $('salesChart').innerHTML = bars(prods,'sales','title',v=>num(v));
  $('viewsChart').innerHTML = bars(prods,'views','title',v=>num(v));
  $('revenueChart').innerHTML = bars(prods,'revenue','title',v=>money(v));
  $('appsTable').innerHTML = prods.length ? `<div style="overflow:auto"><table><thead><tr><th>App</th><th>Version</th><th>Views</th><th>Sales</th><th>Price</th><th>Revenue</th><th>Net</th></tr></thead><tbody>${prods.map(p=>`<tr><td><strong>${esc(p.title)}</strong><div class="small">${esc(p.slug)}</div></td><td>${esc(p.version||'')}</td><td>${esc(num(p.views||0))}</td><td>${esc(num(p.sales||0))}</td><td>${esc(money(p.price||0))}</td><td>${esc(money(p.revenue||0))}</td><td>${esc(money(p.net||0))}</td></tr>`).join('')}</tbody></table></div>` : '<div class="muted">No app data.</div>';
  const sig = SNAP.signals || {}; const site=sig.site||{}; const gh=sig.github||{}; const dc=sig.discord||{}; const yt=sig.youtube||{};
  $('statusBox').innerHTML = [['Website', site.available?`Online • ${num(site.bytes||0)} bytes • catalog live ${site.catalog_live||0}`:(site.reason||'Not available'), site.available?'good':'bad'],['GitHub', gh.available?`Connected • stars ${num(gh.stars||0)}`:(gh.reason||'Not connected'), gh.available?'good':'warn'],['Discord', dc.available?`Connected • members ${num(dc.unique_members||0)}`:(dc.reason||'Not connected'), dc.available?'good':'warn'],['YouTube', yt.available?`Connected • views ${num(yt.views||0)} • subs ${num(yt.subscribers||0)}`:(yt.reason||'Not connected'), yt.available?'good':'warn'],['Update/Actions','GitHub Actions update workflows kept active (pages + 4 update workflows).','good']].map(r=>`<div class="item"><div class="row"><strong>${esc(r[0])}</strong><span class="pill ${r[2]}">${esc(r[2])}</span></div><div class="muted" style="margin-top:6px">${esc(r[1])}</div></div>`).join('');
  renderComments(); renderChat(); renderPlan(); renderBrain(); renderSecurity();
}
function renderComments(){ const c=SNAP.comments||{items:[],unavailable:[],counts:{}}; const filter=$('commentFilter'); const keep=filter.value||'all'; const platforms=['all',...Array.from(new Set((c.items||[]).map(x=>x.platform).filter(Boolean)))]; filter.innerHTML=platforms.map(p=>`<option value="${esc(p)}"${p===keep?' selected':''}>${esc(p==='all'?'All platforms':p)}</option>`).join(''); const items=(c.items||[]).filter(x=>keep==='all'||x.platform===keep); $('commentsList').innerHTML = items.length?items.slice(0,80).map(x=>`<div class="item"><div class="row"><strong>${esc(x.platform||'')}</strong><span class="pill">${esc(x.channel||x.status||'')}</span></div><div class="muted" style="margin-top:4px">${esc(x.author||'user')}${x.date?' • '+esc(x.date):''}</div><div style="margin-top:8px;white-space:pre-wrap">${esc(x.text||'')}</div></div>`).join(''):'<div class="muted">No comments/chats imported yet.</div>'; const un=c.unavailable||[]; $('commentStatus').innerHTML = `<div class="item"><div class="row"><strong>Imported comments</strong><span class="pill good">${esc(String(c.counts?.total||0))}</span></div><div class="muted" style="margin-top:6px">Site: ${esc(String(c.counts?.site||0))} • Discord: ${esc(String(c.counts?.discord||0))} • YouTube: ${esc(String(c.counts?.youtube||0))}</div></div>` + un.map(u=>`<div class="item"><div class="row"><strong>${esc(u.platform)}</strong><span class="pill warn">not connected</span></div><div class="muted" style="margin-top:6px">${esc(u.reason||'No connector')}</div>${u.needs?`<div class="small" style="margin-top:6px">Needs: ${esc(u.needs)}</div>`:''}</div>`).join(''); }
function renderChat(){ const msgs=(SNAP.chat&&SNAP.chat.messages)||[]; const box=$('chatBox'); box.innerHTML = msgs.length?msgs.slice(-60).map(m=>`<div class="msg ${esc(m.role||'assistant')}"><div class="bubble">${esc(m.content||'')}</div></div>`).join(''):'<div class="muted">No messages yet. Try: "make an app that converts images to webp" or "what should I improve this week?"</div>'; box.scrollTop = box.scrollHeight; }
function renderPlan(){ const p=SNAP.plan; if(!p){ $('planBox').innerHTML='<div class="muted">No active app plan. Use chat or "New App Plan".</div>'; } else { const pub=p.publish||{}; $('planBox').innerHTML = `<div class="item"><div class="row"><strong>${esc(p.title||'App plan')}</strong><span class="pill">${esc(p.status||'')}</span></div><div class="muted" style="margin-top:6px">Slug: ${esc(p.slug||'')} • Price: ${p.price?('$'+p.price):'not set'}</div></div><div class="item"><div class="label">Core feature</div><div class="muted" style="margin-top:6px">${esc(p.core_feature||p.idea||'')}</div></div><div class="item"><div class="label">Publish</div><div class="muted" style="margin-top:6px">Decision: ${esc(pub.decision||'pending')} • Platforms: ${esc((pub.platforms||[]).join(', ')||'none')}</div>${pub.title?`<div class="small" style="margin-top:6px">Title: ${esc(pub.title)}</div>`:''}</div>${p.last_build?`<div class="item"><div class="label">Last build</div><div class="muted" style="margin-top:6px">${esc(p.last_build.at||'')} • ok=${esc(String(p.last_build.ok))} • code=${esc(String(p.last_build.code))}</div></div>`:''}`; } const q=(SNAP.publish_queue&&SNAP.publish_queue.items)||[]; $('publishQueue').innerHTML = q.length? q.slice().reverse().slice(0,8).map(it=>`<div class="item"><div class="row"><strong>${esc(it.title||it.type||'publish')}</strong><span class="pill ${it.status==='queued'?'warn':'good'}">${esc(it.status||'')}</span></div><div class="muted" style="margin-top:6px">${esc((it.platforms||[]).join(', '))}</div><div class="small" style="margin-top:6px">${esc(it.note||'')}</div></div>`).join(''):'<div class="muted">No publish items queued.</div>'; }
function renderBrain(){ const b=SNAP.brain||{}; const weak=(b.weak_points||[]).slice(-8).reverse(); const ideas=(b.ideas||[]).slice(-8).reverse(); const lessons=(b.lessons||[]).slice(-6).reverse(); $('brainBox').innerHTML = `<div class="item"><div class="label">Weak points</div>${weak.length?`<ul style="margin:8px 0 0 18px;color:#f0d9d8">${weak.map(x=>`<li style="margin:6px 0">${esc(x)}</li>`).join('')}</ul>`:'<div class="muted" style="margin-top:6px">No weak points learned yet. Click Learn Now.</div>'}</div><div class="item"><div class="label">Ideas / next actions</div>${ideas.length?`<ul style="margin:8px 0 0 18px;color:#f0d9d8">${ideas.map(x=>`<li style="margin:6px 0">${esc(x)}</li>`).join('')}</ul>`:'<div class="muted" style="margin-top:6px">No ideas yet.</div>'}</div><div class="item"><div class="label">Recent lessons</div>${lessons.length?`<div class="list" style="margin-top:8px">${lessons.map(x=>`<div class="small">${esc(x)}</div>`).join('')}</div>`:'<div class="muted" style="margin-top:6px">No lessons yet.</div>'}</div>`; }
function renderSecurity(){ const sec=(SNAP.security&&SNAP.security.security)||[]; $('securityList').innerHTML = sec.length?sec.slice().reverse().slice(0,30).map(it=>`<label class="item" style="display:block;cursor:pointer"><div class="row"><div><input type="checkbox" class="secbox" value="${esc(it.id||'')}" ${it.status==='queued_for_github'?'checked':''}> <strong>${esc(it.title||'Issue')}</strong></div><span class="pill ${it.severity==='high'?'bad':(it.severity==='med'?'warn':'good')}">${esc(it.severity||'info')}</span></div><div class="muted" style="margin-top:6px">${esc(it.file||'')} ${it.snippet?('• '+esc(it.snippet)):''}</div><div class="small" style="margin-top:6px">Status: ${esc(it.status||'open')}</div></label>`).join(''):'<div class="muted">No security findings queued. Run Scan Security.</div>'; const up=SNAP.update||{}; const gq=SNAP.google_drive_queue||{}; const gcount=(gq.items||[]).length; const apps=up.apps && typeof up.apps==='object'?Object.keys(up.apps).length:0; $('updateBox').innerHTML = `<div class="item"><div class="row"><strong>Update manifest</strong><span class="pill good">local + GH Actions</span></div><div class="muted" style="margin-top:6px">Version ${esc(up.version||'n/a')} • updated ${esc(up.updated||'n/a')} • phase ${esc(up.phase||'n/a')} • app entries ${apps}</div></div><div class="item"><div class="row"><strong>Workflows kept active</strong><span class="pill good">4 + pages</span></div><div class="muted" style="margin-top:6px">pages.yml, weekly-patch.yml, monthly-update.yml, wednesday-review.yml, deploy-update-worker.yml</div></div><div class="item"><div class="row"><strong>Auto-update</strong><span class="pill warn">partial</span></div><div class="muted" style="margin-top:6px">In-app update checks exist. Full auto-apply depends on signed manifests/release pipeline; security/fix items can be queued locally for Actions.</div></div><div class="item"><div class="row"><strong>Google Drive handoff queue</strong><span class="pill ${gcount?'warn':'good'}">${gcount?gcount+' pending':'empty'}</span></div><div class="muted" style="margin-top:6px">Status: ${esc(gq.status||'not configured')}. Saved locally to data/google_drive_queue.json; no credentials are stored here.</div></div>`; }
async function refreshSnapshot(){ SNAP = await apiGet('/api/snapshot'); render(); }
$('refreshComments').onclick = refreshSnapshot; $('refreshAll').onclick = refreshSnapshot;
$('learnNow').onclick = async ()=>{ $('learnNow').disabled=true; try{ const r=await apiPost('/api/learn',{}); $('learnResult').innerHTML = `<div class="item"><div class="label">Learn result</div><div class="muted" style="margin-top:6px">${esc(r.lesson||'Learned.')}</div></div>` + (r.weak_points||[]).map(x=>`<div class="item"><strong>Weak point</strong><div class="muted" style="margin-top:6px">${esc(x)}</div></div>`).join(''); await refreshSnapshot(); } catch(e){ alert(e.message); } finally { $('learnNow').disabled=false; } };
$('scanSecurity').onclick = async ()=>{ $('scanSecurity').disabled=true; try{ await apiPost('/api/security/scan',{}); await refreshSnapshot(); } catch(e){ alert(e.message);} finally { $('scanSecurity').disabled=false; } };
$('queueSecurity').onclick = async ()=>{ const ids=[...document.querySelectorAll('.secbox:checked')].map(x=>x.value).filter(Boolean); try{ await apiPost('/api/security/queue-github',{ids}); await refreshSnapshot(); alert('Security items queued locally for GitHub Actions pickup.'); } catch(e){ alert(e.message);} };
$('sendChat').onclick = async ()=>{ const t=$('chatInput'); const msg=t.value.trim(); if(!msg) return; $('sendChat').disabled=true; t.value=''; try{ await apiPost('/api/chat',{message:msg}); await refreshSnapshot(); } catch(e){ alert(e.message);} finally { $('sendChat').disabled=false; } };
$('chatInput').addEventListener('keydown',(e)=>{ if(e.key==='Enter' && (e.ctrlKey||e.metaKey)){ $('sendChat').click(); }});
$('newPlan').onclick = async ()=>{ const msg=prompt('Describe the app to plan:','Make an app that '); if(!msg) return; await apiPost('/api/app-plan/new',{message:msg}); await refreshSnapshot(); setPage('chat'); };
$('buildApp').onclick = async ()=>{ if(!confirm('Run local app build now? This can take several minutes.')) return; $('buildApp').disabled=true; try{ const r=await apiPost('/api/build-app',{}); alert((r.ok?'Build completed.':'Build failed.') + '\n\n' + String(r.output||'').slice(-1200)); await refreshSnapshot(); } catch(e){ alert(e.message);} finally { $('buildApp').disabled=false; } };
$('queuePublish').onclick = async ()=>{ const p=SNAP.plan; const platforms=prompt('Platforms (comma separated):','youtube,instagram,tiktok,facebook'); if(!platforms) return; const title=prompt('Title:', p?.publish?.title || p?.title || 'Slingshot Tools app'); if(title===null) return; const description=prompt('Description:', p?.publish?.description || ''); if(description===null) return; await apiPost('/api/publish/queue',{platforms:platforms.split(',').map(s=>s.trim()).filter(Boolean), title, description, link:'https://tbougnar.github.io/Slingshot-Tools/'}); await refreshSnapshot(); alert('Publish queued locally.'); };
render();
setInterval(()=>{ refreshSnapshot().catch(()=>{}); }, 30000);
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
