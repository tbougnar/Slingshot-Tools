"""Local manager backend logic (no secrets, local-first).

Provides context aggregation, learning/idea analysis, comment feeds, security
queue, publish queue, and app-build planning for the private manager UI.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import manager_brain

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SITE = ROOT / "site"
QUEUE = DATA / "manager_queue.json"
PUBLISH_QUEUE = DATA / "publish_queue.json"
APP_PLANS = DATA / "manager_app_plans.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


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


def _tail_text(path: Path, max_lines: int = 120, max_chars: int = 6000) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-max_lines:]
    except Exception:
        return ""
    out = "\n".join(lines)
    return out[-max_chars:]


def load_manager_state() -> dict:
    d = _load(QUEUE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("security", [])
    d.setdefault("updates", [])
    d.setdefault("notes", [])
    return d


def save_manager_state(d: dict) -> None:
    for k, n in (("security", 200), ("updates", 200), ("notes", 200)):
        v = d.get(k)
        if isinstance(v, list) and len(v) > n:
            d[k] = v[-n:]
    d["updated"] = _now()
    _save(QUEUE, d)


def load_publish_queue() -> dict:
    d = _load(PUBLISH_QUEUE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("items", [])
    return d


def save_publish_queue(d: dict) -> None:
    items = d.get("items")
    if isinstance(items, list) and len(items) > 200:
        d["items"] = items[-200:]
    d["updated"] = _now()
    _save(PUBLISH_QUEUE, d)


def load_app_plans() -> dict:
    d = _load(APP_PLANS, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("plans", [])
    d.setdefault("active", None)
    return d


def save_app_plans(d: dict) -> None:
    plans = d.get("plans")
    if isinstance(plans, list) and len(plans) > 100:
        d["plans"] = plans[-100:]
    d["updated"] = _now()
    _save(APP_PLANS, d)


def collect_signals(live: bool = False) -> dict:
    saved = _load(DATA / "signals.json", {})
    live_data = None
    if live:
        try:
            import signals as sig
            live_data = sig.gather(include_discord=True)
        except Exception:
            live_data = None
    if isinstance(live_data, dict) and live_data:
        out = saved if isinstance(saved, dict) else {}
        out.update(live_data)
        return out
    return saved if isinstance(saved, dict) else {}


def site_comments() -> list[dict]:
    d = _load(SITE / "comments.json", {})
    rows = d.get("comments") if isinstance(d, dict) else None
    items = []
    if isinstance(rows, list):
        for r in rows[-100:]:
            if not isinstance(r, dict):
                continue
            items.append({
                "platform": "site",
                "author": r.get("name") or r.get("author") or "visitor",
                "text": r.get("text") or r.get("comment") or "",
                "date": r.get("date") or r.get("created") or "",
                "status": r.get("status") or "visible",
            })
    return items


def discord_comments(signals: dict | None = None) -> list[dict]:
    sig = signals if isinstance(signals, dict) else collect_signals()
    dc = sig.get("discord", {}) if isinstance(sig, dict) else {}
    items = []
    if isinstance(dc, dict) and dc.get("available"):
        channels = dc.get("channels", {})
        if isinstance(channels, dict):
            for name, info in channels.items():
                recent = info.get("recent") if isinstance(info, dict) else None
                if not isinstance(recent, list):
                    continue
                for msg in recent[-30:]:
                    if not isinstance(msg, str) or not msg.strip():
                        continue
                    items.append({
                        "platform": "discord",
                        "channel": name,
                        "author": "discord user",
                        "text": msg.strip(),
                        "date": "",
                        "status": "imported",
                    })
    return items


def youtube_comments(signals: dict | None = None) -> list[dict]:
    sig = signals if isinstance(signals, dict) else collect_signals()
    yt = sig.get("youtube", {}) if isinstance(sig, dict) else {}
    items = []
    if isinstance(yt, dict) and yt.get("available"):
        for row in (yt.get("comments") or [])[:60]:
            if not isinstance(row, str):
                continue
            author, text = row.split(":", 1) if ":" in row else ("YouTube user", row)
            items.append({"platform": "youtube", "author": author.strip(), "text": text.strip(), "date": "", "status": "imported"})
    return items


def all_comments(signals: dict | None = None) -> dict:
    sig = signals if isinstance(signals, dict) else collect_signals(False)
    site = site_comments()
    dc = discord_comments(sig)
    yt = youtube_comments(sig)
    unavailable = [
        {"platform": "instagram", "reason": "No Instagram comments API/credentials connected in local config."},
        {"platform": "tiktok", "reason": "No TikTok comments API/credentials connected in local config."},
        {"platform": "facebook", "reason": "No Facebook comments API/credentials connected in local config."},
    ]
    yt_meta = sig.get("youtube", {}) if isinstance(sig, dict) else {}
    if not (isinstance(yt_meta, dict) and yt_meta.get("available")):
        unavailable.append({"platform": "youtube", "reason": (yt_meta.get("reason") if isinstance(yt_meta, dict) else None) or "YouTube not connected.", "needs": (yt_meta.get("needs") if isinstance(yt_meta, dict) else None)})
    dc_meta = sig.get("discord", {}) if isinstance(sig, dict) else {}
    if not (isinstance(dc_meta, dict) and dc_meta.get("available")):
        unavailable.append({"platform": "discord", "reason": (dc_meta.get("reason") if isinstance(dc_meta, dict) else None) or "Discord not connected."})
    items = site + dc + yt
    items.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return {"items": items[:120], "unavailable": unavailable, "counts": {"site": len(site), "discord": len(dc), "youtube": len(yt), "total": len(items)}}


def platform_impressions(signals: dict | None = None) -> list[dict]:
    sig = signals if isinstance(signals, dict) else collect_signals(False)
    prices = _load(DATA / "prices.json", {})
    apps = _load(SITE / "apps.json", [])
    app_rows = apps if isinstance(apps, list) else []
    total_views = 0
    for a in app_rows:
        if not isinstance(a, dict):
            continue
        slug = str(a.get("slug") or "")
        p = prices.get(slug, {}) if isinstance(prices, dict) else {}
        total_views += _safe_int(p.get("views", 0))
    out = []
    out.append({
        "platform": "website",
        "metric": "impressions_proxy",
        "value": total_views,
        "status": "recorded" if total_views > 0 or prices else "not connected",
        "note": "Recorded local product view metric from data/prices.json. Connect real web analytics for true impressions.",
    })
    yt = sig.get("youtube", {}) if isinstance(sig, dict) else {}
    if isinstance(yt, dict) and yt.get("available"):
        out.append({"platform": "youtube", "metric": "views", "value": _safe_int(yt.get("views", 0)), "status": "connected", "note": f"Channel views. Videos: {_safe_int(yt.get('videos',0))}, subscribers: {_safe_int(yt.get('subscribers',0))}."})
        out.append({"platform": "youtube", "metric": "subscribers", "value": _safe_int(yt.get("subscribers", 0)), "status": "connected", "note": "YouTube subscribers."})
    else:
        out.append({"platform": "youtube", "metric": "impressions/views", "value": None, "status": "not connected", "note": (yt.get("reason") if isinstance(yt, dict) else "No YouTube data.")})
    gh = sig.get("github", {}) if isinstance(sig, dict) else {}
    if isinstance(gh, dict) and gh.get("available"):
        out.append({"platform": "github", "metric": "stars", "value": _safe_int(gh.get("stars", 0)), "status": "connected", "note": "GitHub stars (reach proxy)."})
    else:
        out.append({"platform": "github", "metric": "reach", "value": None, "status": "not connected", "note": (gh.get("reason") if isinstance(gh, dict) else "No GitHub data.")})
    dc = sig.get("discord", {}) if isinstance(sig, dict) else {}
    if isinstance(dc, dict) and dc.get("available"):
        msg_count = sum((c.get("messages", 0) if isinstance(c, dict) else 0) for c in (dc.get("channels") or {}).values())
        out.append({"platform": "discord", "metric": "messages_seen", "value": _safe_int(msg_count), "status": "connected", "note": f"Recent messages scanned. Unique members: {_safe_int(dc.get('unique_members',0))}."})
    else:
        out.append({"platform": "discord", "metric": "impressions", "value": None, "status": "not connected", "note": (dc.get("reason") if isinstance(dc, dict) else "No Discord data.")})
    itch = sig.get("itch", {}) if isinstance(sig, dict) else {}
    if isinstance(itch, dict) and itch.get("available"):
        visits = itch.get("visits")
        v = visits.get("total_visits") if isinstance(visits, dict) else visits
        out.append({"platform": "itch.io", "metric": "visits", "value": _safe_int(v, 0) if v is not None else None, "status": "connected" if v is not None else "partial", "note": "itch.io visits/sales require API access; shown only when available."})
    else:
        out.append({"platform": "itch.io", "metric": "visits/impressions", "value": None, "status": "not connected", "note": (itch.get("reason") if isinstance(itch, dict) else "No itch.io data.")})
    for p in ("instagram", "tiktok", "facebook", "x"):
        out.append({"platform": p, "metric": "impressions", "value": None, "status": "not connected", "note": f"No {p} API/credentials connected in local config."})
    return out


def revenue_analytics() -> dict:
    earn = _load(DATA / "earnings.json", {})
    prices = _load(DATA / "prices.json", {})
    apps = _load(SITE / "apps.json", [])
    orders = _load(DATA / "orders.json", [])
    products = []
    total_views = total_sales = 0
    total_revenue = total_net = 0.0
    earn_products = earn.get("products", []) if isinstance(earn, dict) else []
    earn_by_slug = {str(p.get("slug")): p for p in earn_products if isinstance(p, dict)}
    for app in (apps if isinstance(apps, list) else []):
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        pe = prices.get(slug, {}) if isinstance(prices.get(slug), dict) else {}
        ee = earn_by_slug.get(slug, {})
        views = _safe_int(pe.get("views", ee.get("views", 0)))
        sales = _safe_int(pe.get("sales", ee.get("sales", 0)))
        price = _safe_float(app.get("price", pe.get("price", ee.get("price", 0))))
        revenue = _safe_float(ee.get("revenue", sales * price))
        net = _safe_float(ee.get("net", 0.0))
        total_views += views; total_sales += sales; total_revenue += revenue; total_net += net
        products.append({"slug": slug, "title": app.get("title") or slug, "views": views, "impressions": views, "sales": sales, "price": price, "revenue": round(revenue,2), "net": round(net,2), "version": app.get("version"), "published": app.get("published", True)})
    rec_revenue = _safe_float(earn.get("revenue", total_revenue), total_revenue) if isinstance(earn, dict) else total_revenue
    rec_net = _safe_float(earn.get("net_profit", total_net), total_net) if isinstance(earn, dict) else total_net
    ords = []
    if isinstance(orders, list):
        for o in orders[-100:]:
            if isinstance(o, dict):
                ords.append({"date": o.get("date") or o.get("created") or "", "product": o.get("product") or o.get("slug") or "", "amount": _safe_float(o.get("amount", o.get("price", 0))), "currency": o.get("currency") or "USD", "status": o.get("status") or "recorded"})
    return {"totals": {"views": total_views, "impressions": total_views, "sales": total_sales, "revenue": round(rec_revenue,2), "net": round(rec_net,2), "orders": len(ords), "company_worth": round(rec_net,2), "worth_basis": "Recorded net profit from local earnings/orders data only."}, "products": products, "orders": ords[-50:]}


def build_manager_context(signals: dict | None = None) -> str:
    sig = signals if isinstance(signals, dict) else collect_signals(False)
    analytics = revenue_analytics()
    comments = all_comments(sig)
    imps = platform_impressions(sig)
    backlog = _load(DATA / "growth_backlog.json", {})
    update = _load(SITE / "update.json", {})
    state = load_manager_state()
    brain = manager_brain.load_brain()
    parts = []
    parts.append("Company: Slingshot Tools (offline Windows utilities, one-time $3, no account).")
    parts.append(f"Totals: views={analytics['totals']['views']} sales={analytics['totals']['sales']} revenue=${analytics['totals']['revenue']} net=${analytics['totals']['net']} orders={analytics['totals']['orders']}")
    prods = sorted(analytics.get("products", []), key=lambda p: (-(p.get('views') or 0), -(p.get('sales') or 0)))[:6]
    if prods:
        parts.append("Products: " + "; ".join([f"{p['slug']} v{p.get('version')} views={p.get('views',0)} sales={p.get('sales',0)} ${p.get('price',0)}" for p in prods]))
    conv = sig.get("conversion", {}) if isinstance(sig, dict) else {}
    if isinstance(conv, dict):
        parts.append(f"Conversion known={conv.get('known')} visits={conv.get('visits')} sales={conv.get('sales')} rate={conv.get('rate')} reason={conv.get('reason','')}")
    for row in imps:
        parts.append(f"Impression {row['platform']}/{row['metric']}: {row['status']} value={row.get('value')} note={row.get('note','')}")
    parts.append(f"Comments total={comments['counts']['total']} site={comments['counts']['site']} discord={comments['counts']['discord']} youtube={comments['counts']['youtube']}")
    for c in comments.get('items', [])[:8]:
        parts.append(f"Comment {c.get('platform')}: {manager_brain.compress_text(c.get('text',''), 160)}")
    for u in comments.get('unavailable', [])[:6]:
        parts.append(f"Comments unavailable {u.get('platform')}: {u.get('reason')}")
    ideas = backlog.get('ideas', []) if isinstance(backlog, dict) else []
    todo = [i for i in ideas if isinstance(i, dict) and i.get('status') == 'todo'][:5]
    if todo:
        parts.append("Growth TODO: " + " | ".join([f"{i.get('id')} {i.get('title')}" for i in todo]))
    parts.append(f"Update manifest: version={update.get('version')} updated={update.get('updated')} phase={update.get('phase')} apps={len((update.get('apps') or {})) if isinstance(update.get('apps'), dict) else 0}")
    plan = get_active_plan()
    if plan:
        pub = plan.get('publish', {}) if isinstance(plan.get('publish'), dict) else {}
        parts.append(f"Active app plan: id={plan.get('id')} status={plan.get('status')} title={plan.get('title')} slug={plan.get('slug')} price={plan.get('price')} publish={pub.get('decision')} platforms={','.join(pub.get('platforms') or [])}")
    sec = state.get('security', [])[-5:]
    if sec:
        parts.append("Security queue: " + " | ".join([f"{x.get('severity','info')} {x.get('title','')}" for x in sec if isinstance(x, dict)]))
    for k in ('weak_points','lessons','ideas'):
        vals = brain.get(k, [])[-3:]
        if vals:
            parts.append(f"Brain {k}: " + " | ".join([manager_brain.compress_text(str(v), 120) for v in vals]))


def _guess_app_idea(text: str) -> dict:
    t = (text or "").strip()
    low = t.lower()
    low_clean = re.sub(r"\b(make|build|create|an|a|app|for|me|please|that|can|will|i want|i need)\b", " ", low)
    low_clean = re.sub(r"\s+", " ", low_clean).strip(" .:-")
    title = low_clean[:50].strip() or "New Slingshot Tool"
    title = " ".join(w.capitalize() for w in title.split()[:6]) or "New Slingshot Tool"
    slug = _slugify(title)
    audience = "Windows users who want a simple offline tool"
    for k, aud in [("pdf", "people working with PDF files"), ("image", "people working with images"), ("file", "people managing files/folders"), ("text", "people editing or cleaning text"), ("convert", "people converting formats/units"), ("password", "people who need local password utilities")]:
        if k in low:
            audience = aud
            break
    return {"title": title, "slug": slug, "audience": audience, "problem": t or "Solve one clear problem with a simple offline Windows tool.", "core_feature": t}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "new-tool"


def _extract_price(text: str):
    m = re.search(r"(?<!\d)([1-5])(?:\.0+)?\s*(?:usd|\$|dollars?)?(?!\d)", (text or "").lower())
    if m:
        return float(m.group(1))
    m = re.search(r"\$\s*([1-5](?:\.\d+)?)", (text or ""))
    if m:
        v = float(m.group(1))
        if 1 <= v <= 5:
            return v
    return None


def _extract_publish_platforms(text: str):
    low = (text or "").lower()
    found = []
    for name, keys in [("youtube", ["youtube", "yt"]), ("instagram", ["instagram", "ig", "reel", "reels"]), ("tiktok", ["tiktok", "tik tok"]), ("facebook", ["facebook", "fb"]) ]:
        if any(k in low for k in keys):
            found.append(name)
    return found


def _yesno(text: str):
    low = (text or "").strip().lower()
    if low in ("y", "yes", "sure", "ok", "okay", "publish", "do it", "yep", "yeah"):
        return True
    if low in ("n", "no", "nope", "not now", "don't", "dont", "skip"):
        return False
    return None


def _looks_like_plan_step(text: str, plan: dict | None) -> bool:
    """Only route chat into the app-plan state machine when it is a plan step."""
    if not isinstance(plan, dict):
        return False
    low = (text or "").strip().lower()
    status = plan.get("status")
    if status == "need_price":
        return _extract_price(text) is not None or any(k in low for k in ("price", "cost", "charge", "$"))
    if status == "need_publish":
        return (_yesno(text) is not None or bool(_extract_publish_platforms(text))
                or any(k in low for k in ("publish", "promo", "platform", "not now", "skip")))
    if status == "need_publish_confirm":
        return (any(k in low for k in ("confirm", "publish", "title:", "description:", "yes", "no"))
                or bool(_extract_publish_platforms(text)))
    if status == "ready":
        return any(k in low for k in ("build it", "build app", "generate app", "start build",
                                      "price", "change", "update", "title", "audience",
                                      "feature", "publish", "$"))
    return False


def _new_plan(text: str) -> dict:
    idea = _guess_app_idea(text)
    return {
        "id": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"),
        "created": _now(),
        "status": "need_price",
        "idea": idea["problem"],
        "title": idea["title"],
        "slug": idea["slug"],
        "audience": idea["audience"],
        "core_feature": idea["core_feature"],
        "price": None,
        "publish": {"decision": None, "platforms": [], "title": "", "description": "", "link": "https://tbougnar.github.io/Slingshot-Tools/"},
        "notes": [],
    }


def start_app_plan(text: str) -> dict:
    plans = load_app_plans()
    plan = _new_plan(text)
    plans.setdefault("plans", []).append(plan)
    plans["active"] = plan["id"]
    save_app_plans(plans)
    return plan


def get_active_plan() -> dict | None:
    plans = load_app_plans()
    active = plans.get("active")
    for p in reversed(plans.get("plans", [])):
        if isinstance(p, dict) and (active is None or p.get("id") == active):
            return p
    return None


def _save_active_plan(plan: dict) -> None:
    plans = load_app_plans()
    out = []
    found = False
    for p in plans.get("plans", []):
        if isinstance(p, dict) and p.get("id") == plan.get("id"):
            out.append(plan); found = True
        else:
            out.append(p)
    if not found:
        out.append(plan)
    plans["plans"] = out
    plans["active"] = plan.get("id")
    save_app_plans(plans)


def handle_app_plan_message(text: str) -> tuple[dict, str]:
    plan = get_active_plan()
    low = (text or "").lower()
    if plan is None or plan.get("status") in ("done", "cancelled"):
        plan = start_app_plan(text)
        return plan, (f"App idea captured: **{plan['title']}** (slug `{plan['slug']}`).\n"
                      f"Audience: {plan['audience']}\n"
                      f"Core feature: {plan['core_feature']}\n\n"
                      "What price should it be? Reply with a number from **$1 to $5** (one-time).")

    status = plan.get("status")
    if status == "need_price":
        price = _extract_price(text)
        if price is None:
            return plan, "I need a price before moving on. Reply with **$1-$5** (example: `$3`)."
        plan["price"] = price
        plan["status"] = "need_publish"
        _save_active_plan(plan)
        return plan, (f"Price set to **${price:g}** (one-time).\n\n"
                      "Do you want to publish promo for this app now? Reply with platforms: "
                      "**YouTube, Instagram, TikTok, Facebook** (or say `no` / `not now`).")

    if status == "need_publish":
        yn = _yesno(text)
        plats = _extract_publish_platforms(text)
        if yn is False and not plats:
            plan["publish"]["decision"] = "no"
            plan["status"] = "ready"
            _save_active_plan(plan)
            return plan, ("Publish: not now. The app plan is ready.\n"
                          "Say **build it** to generate a local app scaffold/build (uses existing make_app pipeline), or send changes.")
        if yn is True and not plats:
            plats = ["youtube", "instagram", "tiktok", "facebook"]
        if not plats:
            return plan, "Reply with platforms (YouTube/Instagram/TikTok/Facebook), or `no` / `not now`."
        plan["publish"]["decision"] = "yes"
        plan["publish"]["platforms"] = plats
        plan["publish"]["title"] = plan["publish"].get("title") or f"{plan['title']} - offline Windows tool"
        plan["publish"]["description"] = plan["publish"].get("description") or f"{plan['title']}: {plan['core_feature']}. One-time ${plan.get('price',3):g}. Offline, no account. {plan['publish'].get('link') or 'https://tbougnar.github.io/Slingshot-Tools/'}"
        plan["status"] = "need_publish_confirm"
        _save_active_plan(plan)
        return plan, ("Publish plan drafted (no posting done yet).\n"
                      f"Platforms: {', '.join(plats)}\n"
                      f"Title: {plan['publish']['title']}\n"
                      f"Description: {plan['publish']['description']}\n\n"
                      "Reply **confirm publish** to queue it, or send a new title/description.")

    if status == "need_publish_confirm":
        if "confirm" in low and "publish" in low:
            q = load_publish_queue()
            item = {
                "id": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"),
                "created": _now(),
                "type": "social_publish",
                "status": "queued",
                "app_slug": plan.get("slug"),
                "platforms": plan.get("publish", {}).get("platforms", []),
                "title": plan.get("publish", {}).get("title", ""),
                "description": plan.get("publish", {}).get("description", ""),
                "link": plan.get("publish", {}).get("link", ""),
                "note": "Queued locally. Actual posting requires platform API credentials/connectors; no secrets stored here.",
            }
            q.setdefault("items", []).append(item)
            save_publish_queue(q)
            plan["status"] = "ready"
            _save_active_plan(plan)
            return plan, ("Publish request queued locally (not posted). Missing/required connectors will be shown in Publish Queue.\n"
                          "Say **build it** to generate the app scaffold/build locally, or send changes.")
        # allow edits
        if low.startswith("title:"):
            plan["publish"]["title"] = text.split(":",1)[1].strip() or plan["publish"]["title"]
            _save_active_plan(plan)
            return plan, "Title updated. Reply **confirm publish** to queue it."
        if low.startswith("description:"):
            plan["publish"]["description"] = text.split(":",1)[1].strip() or plan["publish"]["description"]
            _save_active_plan(plan)
            return plan, "Description updated. Reply **confirm publish** to queue it."
        plats = _extract_publish_platforms(text)
        if plats:
            plan["publish"]["platforms"] = plats
            _save_active_plan(plan)
            return plan, f"Platforms updated to: {', '.join(plats)}. Reply **confirm publish** to queue it."
        return plan, "Reply **confirm publish** to queue the publish plan, or send `title:` / `description:` / platform names."

    if status == "ready":
        if any(k in low for k in ["build it", "build app", "generate app", "start build"]):
            return plan, "Ready to build. Use the Build button (or /api/build-app) to run the local make_app pipeline. I can also adjust price/title/features first."
        if "price" in low:
            p = _extract_price(text)
            if p:
                plan["price"] = p; _save_active_plan(plan)
                return plan, f"Price updated to ${p:g}."
        return plan, "Plan is ready. Say **build it**, or tell me what to change (title, audience, feature, price, publish)."

    return plan, "Plan state unclear. Say `new app` to start over."


def run_local_build(plan: dict) -> dict:
    # Uses existing make_app.py --make pipeline; local-first and may take long.
    idea = f"{plan.get('title','New Tool')}. {plan.get('core_feature','')}".strip()
    cmd = [os.environ.get("PYTHON", "python"), str(ROOT / "make_app.py"), "--make", idea]
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=60*25)
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "code": proc.returncode, "output": out[-12000:], "cmd": cmd}
    except Exception as e:
        return {"ok": False, "code": -1, "output": str(e), "cmd": cmd}


def scan_security() -> dict:
    state = load_manager_state()
    findings = []
    # tracked files basic scan
    try:
        proc = subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        files = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    except Exception:
        files = []
    patterns = [
        ("high", re.compile(r"AKIA[0-9A-Z]{16}"), "Possible AWS access key"),
        ("high", re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "Possible Google API key"),
        ("high", re.compile(r"ghp_[A-Za-z0-9]{20,}"), "Possible GitHub token"),
        ("high", re.compile(r"-----BEGIN (RSA|EC|OPENSSH|PRIVATE) KEY-----"), "Private key material"),
        ("med", re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]"), "Possible hardcoded secret"),
    ]
    for rel in files:
        p = ROOT / rel
        if not p.exists() or p.is_dir():
            continue
        if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".ico", ".exe", ".zip", ".pdf", ".mp4"}:
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for sev, rx, label in patterns:
            m = rx.search(txt)
            if m:
                snippet = m.group(0)
                if len(snippet) > 80: snippet = snippet[:40] + "..."
                findings.append({"id": f"sec-{abs(hash((rel,label,snippet)))%10**8}", "severity": sev, "title": label, "file": rel, "snippet": snippet, "status": "open", "created": _now()})
    # de-dupe by title+file+snippet
    uniq = {}
    for f in findings:
        uniq[(f["title"], f["file"], f["snippet"])] = f
    findings = list(uniq.values())[:200]
    # merge into queue
    existing = state.get("security", []) if isinstance(state.get("security"), list) else []
    seen = {(x.get("title"), x.get("file"), x.get("snippet")) for x in existing if isinstance(x, dict)}
    for f in findings:
        if (f["title"], f["file"], f["snippet"]) not in seen:
            existing.append(f)
    state["security"] = existing[-200:]
    state["last_security_scan"] = _now()
    save_manager_state(state)
    return {"ok": True, "found": len(findings), "queue_count": len(state["security"])}


def queue_security_for_github(item_ids: list[str] | None = None) -> dict:
    state = load_manager_state()
    items = state.get("security", []) if isinstance(state.get("security"), list) else []
    selected = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if item_ids is not None and it.get("id") not in item_ids:
            continue
        if it.get("status") in ("queued_for_github", "fixed"):
            continue
        it["status"] = "queued_for_github"
        it["queued_at"] = _now()
        selected.append(it)
    state["security"] = items
    save_manager_state(state)
    # write a GitHub Actions pickup file (local queue artifact)
    out = DATA / "security_github_queue.json"
    payload = {"updated": _now(), "items": [x for x in items if isinstance(x, dict) and x.get("status") == "queued_for_github"][-200:]}
    _save(out, payload)
    # A second local artifact is the Google Drive handoff queue. It contains no
    # credentials: a future Drive sync/API job can upload these pending items.
    drive_out = DATA / "google_drive_queue.json"
    drive_payload = {
        "updated": _now(),
        "status": "pending_manual_upload",
        "items": payload["items"],
        "note": "Local queue for Google Drive handoff. No Google credentials are stored in this repo.",
    }
    _save(drive_out, drive_payload)
    return {"ok": True, "queued": len(selected), "file": str(out), "drive_file": str(drive_out)}


def learn_now(signals: dict | None = None, live: bool = False) -> dict:
    sig = signals if isinstance(signals, dict) else collect_signals(live=live)
    analytics = revenue_analytics()
    comments = all_comments(sig)
    imps = platform_impressions(sig)
    brain = manager_brain.load_brain()

    # facts
    totals = analytics.get("totals", {})
    brain.setdefault("facts", []).append({
        "at": _now(),
        "views": totals.get("views", 0),
        "sales": totals.get("sales", 0),
        "revenue": totals.get("revenue", 0),
        "net": totals.get("net", 0),
        "comments": comments.get("counts", {}),
    })
    brain.setdefault("metrics_history", []).append({"at": _now(), "totals": totals, "impressions": imps})

    weak = []
    # compute weak points from real data
    if totals.get("views", 0) == 0:
        weak.append("No recorded website/product views. Distribution is the bottleneck; publish demos and SEO pages.")
    if totals.get("sales", 0) == 0:
        weak.append("No recorded sales. Improve trust + clear buy path + proof (screenshots, demo video, clear $3 one-time).")
    conv = sig.get("conversion", {}) if isinstance(sig, dict) else {}
    if isinstance(conv, dict) and conv.get("known") and (conv.get("rate") or 0) < 0.01:
        weak.append("Low conversion rate. Fix landing clarity, CTA, pricing/value message, and install trust.")
    for row in imps:
        if row.get("status") != "connected" and row.get("platform") in ("youtube", "instagram", "tiktok", "facebook", "website"):
            weak.append(f"{row['platform']} impressions not fully connected ({row.get('note')}).")
    # comment-driven weak points
    neg_words = ["bug", "broken", "crash", "slow", "confusing", "scam", "virus", "doesn't work", "doesnt work", "bad"]
    for c in comments.get("items", [])[:40]:
        text = str(c.get("text") or "").lower()
        if any(w in text for w in neg_words):
            weak.append(f"User feedback risk ({c.get('platform')}): {manager_brain.compress_text(c.get('text',''), 140)}")
    # dedupe while preserving order
    seen = set(); weak2 = []
    for w in weak:
        k = w.lower().strip()
        if k and k not in seen:
            seen.add(k); weak2.append(w)
    for w in weak2[:20]:
        if w not in brain.get("weak_points", []):
            brain.setdefault("weak_points", []).append(w)

    # ideas based on weak points + backlog
    backlog = _load(DATA / "growth_backlog.json", {})
    ideas = backlog.get("ideas", []) if isinstance(backlog, dict) else []
    todo = [i for i in ideas if isinstance(i, dict) and i.get("status") == "todo"]
    suggestions = []
    if totals.get("views", 0) == 0:
        suggestions.append("Make 15-20s real demo Short for Batch File Renamer (messy->clean folder) and post to YouTube/TikTok/Instagram/Facebook with same title/description/link.")
    if totals.get("sales", 0) == 0:
        suggestions.append("Add trust proof on site: real screenshots, 'offline/no account/no telemetry' badges near Buy, and a 30s install demo.")
    for t in todo[:3]:
        suggestions.append(f"Execute backlog {t.get('id')}: {t.get('title')} (metric: {t.get('metric')}).")
    for sgt in suggestions:
        if sgt not in brain.get("ideas", []):
            brain.setdefault("ideas", []).append(sgt)

    lesson = f"{_now()}: views={totals.get('views',0)} sales={totals.get('sales',0)} comments={comments.get('counts',{}).get('total',0)}. Focus next: distribution + trust + conversion."
    brain.setdefault("lessons", []).append(lesson)
    manager_brain.save_brain(brain)
    return {"ok": True, "weak_points": weak2[:12], "ideas": suggestions[:8], "lesson": lesson}


def ai_chat_reply(user_text: str) -> dict:
    chat = manager_brain.load_chat()
    sig = collect_signals(False)
    context = build_manager_context(sig)
    history = chat.get("messages", [])
    # special intent: build app
    low = (user_text or "").lower()
    if any(k in low for k in ["make app", "build app", "create app", "new app", "make an app", "build an app", "create an app"]):
        plan, reply = handle_app_plan_message(user_text)
        chat.setdefault("messages", []).append({"role": "user", "content": user_text, "at": _now()})
        chat.setdefault("messages", []).append({"role": "assistant", "content": reply, "at": _now(), "plan_id": plan.get("id")})
        chat["state"] = {"mode": "app_plan", "active_plan": plan.get("id")}
        manager_brain.save_chat(chat)
        return {"ok": True, "reply": reply, "mode": "app_plan", "plan": plan, "provider": "local"}

    # if active plan is waiting on a specific answer, route that step to the plan handler
    plan = get_active_plan()
    if plan and _looks_like_plan_step(user_text, plan):
        plan, reply = handle_app_plan_message(user_text)
        chat.setdefault("messages", []).append({"role": "user", "content": user_text, "at": _now()})
        chat.setdefault("messages", []).append({"role": "assistant", "content": reply, "at": _now(), "plan_id": plan.get("id")})
        chat["state"] = {"mode": "app_plan", "active_plan": plan.get("id")}
        manager_brain.save_chat(chat)
        return {"ok": True, "reply": reply, "mode": "app_plan", "plan": plan, "provider": "local"}

    messages = manager_brain.build_messages(user_text, context, history)
    provider = None
    model = None
    try:
        import providers
        provider_name, _send = providers.for_role("chat")[0], providers.for_role("chat")[2]
        model = providers.best_model("chat")
        reply = _send(model, messages[0]["content"], "\n\n".join([f"{m['role'].upper()}: {m['content']}" for m in messages[1:]]), 0.2, 900)
        provider = provider_name
    except (Exception, SystemExit) as e:
        # safe local fallback
        analytics = revenue_analytics()
        totals = analytics.get("totals", {})
        reply = ("AI provider not configured or unavailable. Local summary:\n"
                 f"- Views: {totals.get('views',0)} | Sales: {totals.get('sales',0)} | Revenue: ${totals.get('revenue',0)} | Net: ${totals.get('net',0)}\n"
                 f"- Comments: {all_comments(sig).get('counts',{}).get('total',0)}\n"
                 "- Next: connect Cloudflare/OpenRouter key, run Learn, then ask for a growth/app plan.\n"
                 f"Error: {str(e)[:180]}")
        provider = "local-fallback"
    chat.setdefault("messages", []).append({"role": "user", "content": user_text, "at": _now()})
    chat.setdefault("messages", []).append({"role": "assistant", "content": reply, "at": _now(), "model": model, "provider": provider})
    manager_brain.save_chat(chat)
    return {"ok": True, "reply": reply, "provider": provider, "model": model, "token_estimate": manager_brain.estimate_tokens("\n".join([m["content"] for m in messages]))}


def manager_snapshot(live: bool = False) -> dict:
    sig = collect_signals(live=live)
    return {
        "generated": _now(),
        "analytics": revenue_analytics(),
        "impressions": platform_impressions(sig),
        "comments": all_comments(sig),
        "brain": manager_brain.load_brain(),
        "chat": manager_brain.load_chat(),
        "plan": get_active_plan(),
        "publish_queue": load_publish_queue(),
        "security": load_manager_state(),
        "google_drive_queue": _load(DATA / "google_drive_queue.json", {}),
        "update": _load(SITE / "update.json", {}),
        "signals": sig,
        "prices": _load(DATA / "prices.json", {}),
        "goals": _load(DATA / "goals.json", {}),
        "reputation": _load(DATA / "reputation.json", {}),
        "fixbook": (_load(DATA / "fixbook.json", [])[-10:] if isinstance(_load(DATA / "fixbook.json", []), list) else []),
        "weekly_state": _load(DATA / "weekly_state.json", {}),
        "growth_backlog": _load(DATA / "growth_backlog.json", {}),
    }
