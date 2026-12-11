"""Generate a private local dashboard (never published).

Writes ./dashboard.html with embedded data so it can be opened locally
without any server and without exposing anything on GitHub Pages.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _safe_float(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


def _safe_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def dashboard_data() -> dict:
    earn = load(ROOT / "data/earnings.json", {})
    prices = load(ROOT / "data/prices.json", {})
    reputation = load(ROOT / "data/reputation.json", {})
    goals = load(ROOT / "data/goals.json", {})
    fixbook = load(ROOT / "data/fixbook.json", [])
    wrev = load(ROOT / "data/weekly_reviews.json", {})
    apps = load(ROOT / "site/apps.json", [])
    votes = load(ROOT / "site/votes.json", {})
    events = load(ROOT / "site/events.json", {})
    weekly_state = load(ROOT / "data/weekly_state.json", {})
    signals = load(ROOT / "data/signals.json", {})
    update = load(ROOT / "site/update.json", {})
    orders = load(ROOT / "data/orders.json", [])
    licenses = load(ROOT / "data/licenses.json", {})
    latest_week = sorted(wrev.keys())[-1] if wrev else None
    latest_review = wrev.get(latest_week) if latest_week else None
    latest_fix = fixbook[-1] if fixbook else None

    # Views/impressions: real recorded signals only.
    products = []
    total_views = 0
    total_sales = 0
    total_revenue = 0.0
    total_net = 0.0
    price_entries = prices if isinstance(prices, dict) else {}
    earn_products = earn.get("products", []) if isinstance(earn, dict) else []
    earn_by_slug = {str(p.get("slug")): p for p in earn_products if isinstance(p, dict)}

    for app in (apps if isinstance(apps, list) else []):
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        pe = price_entries.get(slug, {}) if isinstance(price_entries.get(slug), dict) else {}
        ee = earn_by_slug.get(slug, {})
        views = _safe_int(pe.get("views", ee.get("views", 0)))
        sales = _safe_int(pe.get("sales", ee.get("sales", 0)))
        price = _safe_float(app.get("price", pe.get("price", ee.get("price", 0))))
        revenue = _safe_float(ee.get("revenue", sales * price))
        net = _safe_float(ee.get("net", 0.0))
        conv = (sales / views * 100.0) if views > 0 else None
        total_views += views
        total_sales += sales
        total_revenue += revenue
        total_net += net
        products.append({
            "slug": slug,
            "title": app.get("title") or slug,
            "version": app.get("version"),
            "price": price,
            "views": views,
            "impressions": views,  # best available recorded impression proxy
            "sales": sales,
            "conversion_pct": round(conv, 2) if conv is not None else None,
            "revenue": round(revenue, 2),
            "net": round(net, 2),
            "itch_url": app.get("itch_url") or pe.get("itch_url") or "",
            "published": app.get("published", True),
            "source": "data/prices.json + site/apps.json + data/earnings.json",
        })

    # Orders/customers from local records (no PII exposed beyond counts).
    order_list = orders if isinstance(orders, list) else []
    paid_orders = []
    for o in order_list:
        if not isinstance(o, dict):
            continue
        paid_orders.append({
            "id": str(o.get("id") or o.get("order_id") or ""),
            "product": o.get("product") or o.get("slug") or o.get("title") or "",
            "amount": _safe_float(o.get("amount", o.get("price", 0))),
            "currency": o.get("currency") or "USD",
            "status": o.get("status") or "recorded",
            "date": o.get("date") or o.get("created") or o.get("paid_at") or "",
        })

    recorded_revenue = _safe_float(earn.get("revenue", total_revenue)) if isinstance(earn, dict) else total_revenue
    recorded_net = _safe_float(earn.get("net_profit", total_net)) if isinstance(earn, dict) else total_net
    company_worth = recorded_net  # conservative: recorded net only

    return {
        "generated": datetime.now(timezone.utc).isoformat(),
        "revenue": earn,
        "prices": prices,
        "reputation": reputation,
        "goals": goals,
        "products": apps,
        "votes": votes,
        "events": events,
        "weekly_state": weekly_state,
        "latest_week": latest_week,
        "latest_review": latest_review,
        "latest_fixbook_entry": latest_fix,
        "known_problems_count": len(fixbook),
        "recent_fixbook": fixbook[-10:] if fixbook else [],
        "metrics": {
            "total_views": total_views,
            "total_impressions": total_views,
            "total_sales": total_sales,
            "total_revenue": round(recorded_revenue, 2),
            "total_net": round(recorded_net, 2),
            "company_worth": round(company_worth, 2),
            "company_worth_basis": "Recorded net profit from local earnings/orders data. External store payouts not connected unless recorded locally.",
            "products": products,
            "orders_count": len(paid_orders),
            "orders": paid_orders[-50:],
            "signals_available": {
                "prices_json": bool(price_entries),
                "earnings_json": bool(earn),
                "orders_json": bool(paid_orders),
                "reputation_json": bool(reputation),
                "signals_json": bool(signals),
                "itch_api": bool((reputation or {}).get("itch", {}).get("available")) if isinstance(reputation, dict) else False,
                "github": bool((reputation or {}).get("github", {}).get("available")) if isinstance(reputation, dict) else False,
            },
            "signals": signals,
            "update": update,
            "licenses_present": bool(licenses),
        },
    }


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Private Dashboard — Slingshot Tools</title>
  <style>
    :root{
      --bg:#0a0a0c; --bg2:#111114; --card:#16161a; --card2:#1b1b20;
      --ink:#f6f6f8; --sub:#a8a8b3; --muted:#7e7e89; --line:#2a2a31; --line2:#3a3a44;
      --accent:#ff5a4e; --accent2:#ff8a65; --green:#4ade80; --amber:#fbbf24; --blue:#7dd3fc;
      --shadow:0 10px 30px rgba(0,0,0,.28);
    }
    *{box-sizing:border-box}
    html,body{margin:0;padding:0}
    body{
      font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
      background:
        radial-gradient(900px 500px at 10% -10%, rgba(255,90,78,.18), transparent 60%),
        radial-gradient(700px 400px at 90% 0%, rgba(125,211,252,.10), transparent 60%),
        linear-gradient(180deg,#0b0b0e 0%, #0a0a0c 100%);
      color:var(--ink); min-height:100vh;
    }
    .wrap{max-width:1280px;margin:0 auto;padding:28px 20px 40px}
    .topbar{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:18px;flex-wrap:wrap}
    .brand{display:flex;align-items:center;gap:14px}
    .logo{width:44px;height:44px;border-radius:14px;background:linear-gradient(135deg,var(--accent),#ff9966);display:grid;place-items:center;font-weight:900;color:#140a09;box-shadow:0 8px 24px rgba(255,90,78,.28);font-size:20px}
    h1{margin:0;font-size:30px;line-height:1.1;letter-spacing:-.02em}
    h2{margin:0 0 14px;font-size:16px;letter-spacing:-.01em}
    .sub{color:var(--sub);margin:6px 0 0;font-size:14px}
    .topmeta{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
    .chip{font-size:12px;padding:7px 10px;border:1px solid var(--line);border-radius:999px;color:var(--sub);background:rgba(255,255,255,.03)}
    .chip.good{color:#bff3cf;border-color:rgba(74,222,128,.25);background:rgba(74,222,128,.07)}
    .note{border:1px solid rgba(255,186,90,.25);background:linear-gradient(180deg,rgba(255,186,90,.10),rgba(255,186,90,.04));color:#ffe3b0;padding:12px 14px;border-radius:14px;margin-bottom:18px;font-size:14px}
    .grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:14px;margin-bottom:16px}
    @media (max-width:1100px){.grid{grid-template-columns:repeat(3,minmax(0,1fr));}}
    @media (max-width:700px){.grid{grid-template-columns:repeat(2,minmax(0,1fr));}}
    @media (max-width:480px){.grid{grid-template-columns:1fr;}}
    .card{background:linear-gradient(180deg,rgba(255,255,255,.035),rgba(255,255,255,.01));border:1px solid var(--line);border-radius:18px;padding:18px;box-shadow:var(--shadow)}
    .stat{font-size:30px;font-weight:800;margin:6px 0 4px;letter-spacing:-.02em}
    .label{color:var(--sub);font-size:12px;text-transform:uppercase;letter-spacing:.08em;font-weight:600}
    .muted{color:var(--sub)}
    .kpi-good{color:var(--green)} .kpi-accent{color:#ffb0a8}
    .section-grid{display:grid;grid-template-columns:1.4fr 1fr;gap:16px;margin-bottom:16px}
    .section-grid > .card{min-width:0}
    @media (max-width:980px){.section-grid{grid-template-columns:1fr;}}
    pre{white-space:pre-wrap;word-break:break-word;background:#101013;border:1px solid var(--line);border-radius:12px;padding:14px;color:#e8e8ea;font-size:12px;line-height:1.55;margin:0;max-height:320px;overflow:auto}
    .list{display:grid;gap:10px}
    .item{border:1px solid var(--line);border-radius:14px;padding:14px;background:rgba(255,255,255,.02)}
    .row{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
    .pill{font-size:11px;padding:4px 9px;border:1px solid var(--line);border-radius:999px;color:var(--sub);background:#121216;white-space:nowrap}
    .pill.good{color:#bff3cf;border-color:rgba(74,222,128,.25);background:rgba(74,222,128,.08)}
    .pill.warn{color:#ffe3b0;border-color:rgba(251,191,36,.25);background:rgba(251,191,36,.08)}
    .table-wrap{overflow:auto;border:1px solid var(--line);border-radius:14px}
    table{width:100%;border-collapse:collapse;font-size:14px;min-width:760px}
    th{text-align:left;color:var(--sub);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.05em;padding:12px 12px;border-bottom:1px solid var(--line);background:#131317;position:sticky;top:0}
    td{padding:12px;border-bottom:1px solid #232328;vertical-align:middle}
    tr:hover td{background:rgba(255,255,255,.015)}
    .app-name{font-weight:600;color:var(--ink)}
    .app-slug{font-size:12px;color:var(--muted);margin-top:2px}
    .num{font-variant-numeric:tabular-nums}
    .empty{padding:18px;color:var(--sub);text-align:center;border:1px dashed var(--line);border-radius:14px;background:rgba(255,255,255,.01)}
    .footer{margin-top:18px;color:var(--muted);font-size:12px;text-align:center}
    a{color:#ffb0a8}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div class="brand">
        <div class="logo">S</div>
        <div>
          <h1>Slingshot Owner Dashboard</h1>
          <p class="sub" id="updated"></p>
        </div>
      </div>
      <div class="topmeta">
        <span class="chip good">Private</span>
        <span class="chip">Localhost only</span>
        <span class="chip">Token required</span>
        <span class="chip">Owner view</span>
      </div>
    </div>
    <div class="note"><strong>Private owner dashboard.</strong> Served only on this PC and protected by a local token. Real recorded metrics are shown; missing external sources are clearly marked as not connected (no fake numbers).</div>

    <div class="grid" id="stats"></div>

    <div class="section-grid">
      <div class="card"><h2>Company Worth & Payments</h2><div id="worth" class="muted"></div></div>
      <div class="card"><h2>Signal Status</h2><div id="signalStatus" class="muted"></div></div>
    </div>

    <div class="card" style="margin-bottom:16px"><h2>Views, Impressions & Sales by App</h2><div id="metricsTable" class="muted"></div></div>

    <div class="section-grid">
      <div class="card"><h2>Latest Learning</h2><div id="latestLearn" class="muted"></div></div>
      <div class="card"><h2>Votes & Events</h2><div id="votesEvents" class="muted"></div></div>
    </div>

    <div class="section-grid">
      <div class="card"><h2>Products</h2><div id="products" class="muted"></div></div>
      <div class="card"><h2>Recent Fixbook / Status</h2><div id="fixbook" class="muted"></div></div>
    </div>

    <div class="card"><h2>Goals, Revenue & State</h2><div id="goalsState" class="muted"></div></div>
    <div class="footer">Slingshot Tools private dashboard · local data only</div>
  </div>  </div>

<script>
const d = __DASHBOARD_DATA__;
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,m=>({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[m]));}
function money(n, cur){ cur = cur || 'USD'; const v = Number(n||0); try { return new Intl.NumberFormat(undefined,{style:'currency',currency:cur,maximumFractionDigits:2}).format(v); } catch(e){ return '$' + v.toFixed(2); } }
function render(){
  const m = d.metrics || {};
  document.getElementById('updated').textContent = 'Generated: ' + (d.generated || 'unknown') + ' | Latest week: ' + (d.latest_week || 'n/a');
  const rev = d.revenue || {};
  const orders = (m.orders_count ?? rev.orders ?? rev.total_orders ?? 0);
  const total = (m.total_revenue ?? rev.total ?? rev.revenue ?? 0);
  const productsCount = Array.isArray(d.products) ? d.products.length : 0;
  const known = d.known_problems_count ?? 0;
  const stats = [
    ['Company Worth', money(m.company_worth ?? 0), 'recorded net basis'],
    ['Revenue', money(total), orders + ' recorded order(s)'],
    ['Views / Impressions', String(m.total_views ?? 0), 'recorded across apps'],
    ['Sales', String(m.total_sales ?? 0), 'recorded across apps'],
    ['Products', String(productsCount), 'catalog entries on site'],
    ['Known Problems', String(known), 'fixbook entries'],
  ];
  document.getElementById('stats').innerHTML = stats.map(s=>`<div class="card"><div class="label">${esc(s[0])}</div><div class="stat">${esc(s[1])}</div><div class="muted">${esc(s[2])}</div></div>`).join('');

  const worth = m;
  const sa = worth.signals_available || {};
  const srcRows = [
    ['Views/impressions source', 'data/prices.json / product records', sa.prices_json ? 'connected' : 'not connected'],
    ['Payments/orders source', 'data/orders.json / earnings records', (sa.orders_json || sa.earnings_json) ? 'connected (local records)' : 'not connected'],
    ['itch.io API', 'ITCH_API_KEY reputation sync', sa.itch_api ? 'connected' : 'not connected'],
    ['GitHub signals', 'public repo signals', sa.github ? 'connected' : 'not connected'],
    ['Live update manifest', 'site/update.json', worth.update ? 'present' : 'not present'],
  ];
  const ordersList = Array.isArray(worth.orders) ? worth.orders.slice().reverse() : [];
  document.getElementById('worth').innerHTML = `
    <div class="grid" style="grid-template-columns:repeat(3,minmax(0,1fr));margin:0 0 12px">
      <div class="item"><div class="label">Current worth</div><div class="stat kpi-good">${money(worth.company_worth||0)}</div><div class="muted">${esc(worth.company_worth_basis||'')}</div></div>
      <div class="item"><div class="label">Recorded revenue</div><div class="stat">${money(worth.total_revenue||0)}</div><div class="muted">Net: ${money(worth.total_net||0)}</div></div>
      <div class="item"><div class="label">Payments</div><div class="stat">${esc(String(worth.orders_count||0))}</div><div class="muted">recorded local orders</div></div>
    </div>
    <div class="item"><strong>Recent payments / orders</strong>${ordersList.length ? '<div class="list" style="margin-top:10px">' + ordersList.slice(0,20).map(o=>`<div class="row" style="padding:10px 0;border-bottom:1px solid var(--line)"><span>${esc(o.date||'—')} <span class="muted">${esc(o.product||'order')}</span></span><span class="pill ${esc((o.status||'').toLowerCase()==='paid'?'good':'')}">${esc(o.status||'recorded')} ${money(o.amount||0,o.currency||'USD')}</span></div>`).join('') + '</div>' : '<div class="empty" style="margin-top:10px">No local order records yet. Connect your payment source (Payhip/itch.io/order sync) to populate this automatically.</div>'}</div>`;
  document.getElementById('signalStatus').innerHTML = `<div class="list">${srcRows.map(r=>`<div class="item"><div class="row"><strong>${esc(r[0])}</strong><span class="pill ${r[2].includes('not connected')?'warn':'good'}">${esc(r[2])}</span></div><div class="muted" style="margin-top:6px">${esc(r[1])}</div></div>`).join('')}</div>`;

  const rows = Array.isArray(worth.products) ? worth.products : [];
  document.getElementById('metricsTable').innerHTML = rows.length ? `<div style="overflow:auto"><table style="width:100%;border-collapse:collapse;font-size:14px">
    <thead><tr style="text-align:left;color:var(--sub)"><th style="padding:8px;border-bottom:1px solid var(--line)">App</th><th style="padding:8px;border-bottom:1px solid var(--line)">Views</th><th style="padding:8px;border-bottom:1px solid var(--line)">Impressions</th><th style="padding:8px;border-bottom:1px solid var(--line)">Sales</th><th style="padding:8px;border-bottom:1px solid var(--line)">Conversion</th><th style="padding:8px;border-bottom:1px solid var(--line)">Price</th><th style="padding:8px;border-bottom:1px solid var(--line)">Revenue</th></tr></thead>
    <tbody>${rows.map(p=>`<tr><td style="padding:8px;border-bottom:1px solid var(--line)"><strong>${esc(p.title||p.slug)}</strong><div class="muted">${esc(p.slug||'')}</div></td><td style="padding:8px;border-bottom:1px solid var(--line)">${esc(String(p.views||0))}</td><td style="padding:8px;border-bottom:1px solid var(--line)">${esc(String(p.impressions||0))}</td><td style="padding:8px;border-bottom:1px solid var(--line)">${esc(String(p.sales||0))}</td><td style="padding:8px;border-bottom:1px solid var(--line)">${p.conversion_pct==null?'n/a':esc(String(p.conversion_pct))+'%'}</td><td style="padding:8px;border-bottom:1px solid var(--line)">${money(p.price||0)}</td><td style="padding:8px;border-bottom:1px solid var(--line)">${money(p.revenue||0)}</td></tr>`).join('')}</tbody></table></div>
    <div class="muted" style="margin-top:8px">Impressions are shown from the best available recorded view metric. If a platform gives separate impressions, connect that source and it will appear here.</div>` : '<div class="muted">No app metrics found yet.</div>';

  const lr = d.latest_review;
  if(lr && lr.text){
    document.getElementById('latestLearn').innerHTML = `<div class="row" style="margin-bottom:10px"><span class="pill">${esc(lr.week||d.latest_week||'')}</span><span class="muted">Revenue: $${Number((lr.revenue||{}).total||0).toFixed(2)} | Votes: ${esc(lr.ballot_votes||0)} | Products: ${esc((lr.products||[]).length)}</span></div><pre>${esc(lr.text)}</pre>`;
  } else if(d.latest_fixbook_entry){
    const f = d.latest_fixbook_entry;
    document.getElementById('latestLearn').innerHTML = `<div class="row" style="margin-bottom:10px"><span class="pill">${esc(f.id||'')}</span><span class="muted">${esc(f.date||'')}</span></div><div><strong>${esc(f.symptom||'')}</strong></div><div class="muted" style="margin-top:8px">${esc(f.cause||'')}</div>`;
  } else { document.getElementById('latestLearn').textContent = 'No learning data found.'; }

  const prods = Array.isArray(d.products) ? d.products : [];
  document.getElementById('products').innerHTML = prods.length ? '<div class="list">' + prods.map(p=>`<div class="item"><div class="row"><strong>${esc(p.title||p.slug||'Product')}</strong><span class="pill">${esc(p.tier||'')}</span></div><div class="muted">${esc(p.tag||'')} | $${Number(p.price||0).toFixed(2)} ${p.published===false?'| hidden':''}</div></div>`).join('') + '</div>' : '<div class="muted">No products in site/apps.json yet.</div>';

  let ve = '';
  const poll = d.votes && d.votes.poll ? d.votes.poll : null;
  if(poll){
    const totalVotes = (poll.options||[]).reduce((s,o)=>s+(o.votes||0),0);
    ve += `<div class="item"><div class="row"><strong>Current Vote</strong><span class="pill">${esc(poll.id||'')}</span></div><div class="muted" style="margin:6px 0">${esc(poll.question||'')}</div>` + (poll.options||[]).map(o=>{const pct=totalVotes?Math.round((o.votes||0)/totalVotes*100):0; return `<div style="margin:6px 0"><div class="row"><span>${esc(o.label)}</span><span class="muted">${pct}% (${o.votes||0})</span></div><div style="height:6px;background:#222;border-radius:999px;overflow:hidden"><div style="height:100%;width:${pct}%;background:#ff6b6b"></div></div></div>`;}).join('') + `</div>`;
  } else { ve += '<div class="item muted">No active vote data.</div>'; }
  const evs = (d.events && d.events.events) ? d.events.events : [];
  if(evs.length){ ve += '<div class="item"><strong>Events</strong>' + evs.map(e=>`<div style="margin-top:8px"><div>${esc(e.title||'')}</div><div class="muted">${esc(e.date||'')} - ${esc(e.description||'')}</div></div>`).join('') + '</div>'; }
  document.getElementById('votesEvents').innerHTML = ve;

  const recent = Array.isArray(d.recent_fixbook) ? d.recent_fixbook.slice().reverse() : [];
  document.getElementById('fixbook').innerHTML = recent.length ? '<div class="list">' + recent.map(f=>`<div class="item"><div class="row"><strong>${esc(f.id||'')}</strong><span class="pill">${esc(f.date||'')}</span></div><div style="margin-top:6px"><strong>${esc(f.symptom||'')}</strong></div><div class="muted" style="margin-top:6px">${esc((f.cause||'').slice(0,400))}</div><div class="muted" style="margin-top:6px">Fix: ${esc(f.fix||'')}</div><div class="muted">Status: ${esc(f.verified ? 'verified' : 'untested')}</div></div>`).join('') + '</div>' : 'No fixbook entries.';

  document.getElementById('goalsState').innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr));margin:0"><div class="item"><strong>Goals</strong><pre>${esc(JSON.stringify(d.goals||{}, null, 2))}</pre></div><div class="item"><strong>Weekly State</strong><pre>${esc(JSON.stringify(d.weekly_state||{}, null, 2))}</pre></div><div class="item"><strong>Revenue Detail</strong><pre>${esc(JSON.stringify(d.revenue||{}, null, 2))}</pre></div><div class="item"><strong>Reputation</strong><pre>${esc(JSON.stringify(d.reputation||{}, null, 2))}</pre></div><div class="item" style="grid-column:1/-1"><strong>Prices</strong><pre>${esc(JSON.stringify(d.prices||{}, null, 2))}</pre></div></div>`;
}
render();
</script>
</body>
</html>"""


def build_dashboard_html() -> str:
    data_json = json.dumps(dashboard_data(), ensure_ascii=False)
    return TEMPLATE.replace("__DASHBOARD_DATA__", data_json)


def main() -> int:
    out = ROOT / "dashboard.html"
    out.write_text(build_dashboard_html(), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
