"""Local manager backend logic (no secrets, local-first).
Provides context aggregation, learning/idea analysis, comment feeds, security
queue, publish queue, and app-build planning for the private manager UI.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import manager_brain
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SITE = ROOT / "site"
QUEUE = DATA / "manager_queue.json"
PUBLISH_QUEUE = DATA / "publish_queue.json"
# Files that drive the Overview and Analytics screens. The dashboard watches
# these so a new order or a metrics update appears without a 30 second wait.
LIVE_FILES = (
    DATA / "orders.json",
    DATA / "earnings.json",
    DATA / "prices.json",
    DATA / "price_log.json",
    DATA / "signals.json",
    DATA / "goals.json",
    DATA / "reputation.json",
    DATA / "publish_queue.json",
    DATA / "manager_brain.json",
    DATA / "manager_chat.json",
    DATA / "manager_app_plans.json",
    DATA / "manager_queue.json",
    DATA / "work_ai_mistakes.json",
    DATA / "chat_progress.json",
    SITE / "apps.json",
    SITE / "update.json",
)
def live_signature() -> str:
    """Fingerprint of the dashboard data files for instant live updates."""
    h = hashlib.sha1()
    for path in LIVE_FILES:
        try:
            st = path.stat()
            h.update(f"{path.name}:{st.st_mtime_ns}:{st.st_size}".encode("utf-8"))
        except OSError:
            h.update(f"{path.name}:missing".encode("utf-8"))
    return h.hexdigest()
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default
def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, indent=2, ensure_ascii=False)
    last: Exception | None = None
    for attempt in range(8):
        tmp = path.with_name(
            f"{path.name}.{os.getpid()}.{threading.get_ident()}.{attempt}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))
    try:
        path.write_text(payload, encoding="utf-8")
    except OSError:
        if last is not None:
            raise last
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
                ords.append({"id": o.get("id") or o.get("order_id") or "", "date": o.get("date") or o.get("created") or "", "product": o.get("product") or o.get("slug") or "", "slug": o.get("slug") or "", "amount": _safe_float(o.get("amount", o.get("price", 0))), "currency": o.get("currency") or "USD", "status": o.get("status") or "recorded", "source": o.get("source") or ""})
    return {"totals": {"views": total_views, "impressions": total_views, "sales": total_sales, "revenue": round(rec_revenue,2), "net": round(rec_net,2), "orders": len(ords), "company_worth": round(rec_net,2), "worth_basis": "Recorded net profit from local earnings/orders data only."}, "products": products, "orders": ords[-50:]}
def published_apps() -> list[dict]:
    """Published apps with their live price and recorded metrics."""
    apps = _load(SITE / "apps.json", [])
    prices = _load(DATA / "prices.json", {})
    analytics = revenue_analytics()
    by_slug = {str(p.get("slug")): p for p in (analytics.get("products") or []) if isinstance(p, dict)}
    out = []
    for a in (apps if isinstance(apps, list) else []):
        if not isinstance(a, dict) or a.get("published") is False:
            continue
        slug = str(a.get("slug") or "").strip()
        if not slug:
            continue
        pe = prices.get(slug) if isinstance(prices.get(slug), dict) else {}
        prod = by_slug.get(slug, {})
        price = _safe_float(a.get("price", pe.get("price", prod.get("price", 0))), 0.0)
        free = bool(a.get("free") or str(a.get("tier") or "full") == "basic" or price <= 0)
        out.append({
            "slug": slug,
            "title": str(a.get("title") or slug),
            "price": round(price, 2),
            "free": free,
            "tier": str(a.get("tier") or "full"),
            "version": str(a.get("version") or ""),
            "published": True,
            "sales": _safe_int(prod.get("sales", 0)),
            "views": _safe_int(prod.get("views", 0)),
            "revenue": round(_safe_float(prod.get("revenue", 0.0)), 2),
            "net": round(_safe_float(prod.get("net", 0.0)), 2),
            "itch_url": str(a.get("itch_url") or ""),
            "price_source": str(a.get("price_source") or ""),
            "price_reason": str(a.get("price_reason") or ""),
        })
    return out
def _redact(text: str) -> str:
    return re.sub(r"https://[^/@\s]+@", "https://", str(text or ""))
def _publish_site_catalog(slug: str, old_price: float, new_price: float) -> dict:
    """Commit and push only site/apps.json so GitHub Pages shows the new price."""
    rel = "site/apps.json"
    try:
        add = subprocess.run(["git", "add", "--", rel], cwd=ROOT,
                             capture_output=True, text=True, timeout=20)
        if add.returncode != 0:
            return {"ok": False, "message": "Website not updated: " + _redact(add.stderr.strip())[-160:]}
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"],
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
        if rel not in (staged.stdout or ""):
            return {"ok": True, "message": "Website catalog has no new change to publish."}
        msg = f"price: {slug} ${old_price:.2f} -> ${new_price:.2f}"
        commit = subprocess.run(["git", "commit", "-m", msg, "--", rel],
                                cwd=ROOT, capture_output=True, text=True, timeout=30)
        if commit.returncode != 0:
            return {"ok": False, "message": "Website not updated: " + _redact(commit.stderr or commit.stdout)[-160:]}
        push = subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT,
                              capture_output=True, text=True, timeout=120)
        if push.returncode != 0:
            return {"ok": False, "message": "Website price saved locally, but the push failed: " + _redact(push.stderr or push.stdout).strip()[-160:]}
        return {"ok": True, "message": "Website catalog pushed. GitHub Pages deploys it in about 1 minute."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": "Website not updated: " + _redact(e)[-160:]}
def _local_env(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if val:
        return val
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""
def _sync_payhip_price(slug: str, new_price: float) -> dict:
    """Update the Payhip checkout price when a seller session cookie is set."""
    cookie = _local_env("PAYHIP_SESSION_COOKIE")
    if not cookie:
        return {"ok": False, "pending": True,
                "message": f"Payhip price not changed. Add PAYHIP_SESSION_COOKIE to slingshot_tools/.env, or change {slug} to ${new_price:.2f} in Payhip."}
    try:
        env = dict(os.environ)
        env["PAYHIP_SESSION_COOKIE"] = cookie
        r = subprocess.run([sys.executable, str(ROOT / "payhip_publish.py"),
                            "--price-only", "--slug", slug, "--no-write"],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        if r.returncode == 0:
            return {"ok": True, "message": f"Payhip price updated to ${new_price:.2f}."}
        tail = " ".join((r.stdout or r.stderr or "").splitlines()[-2:])[-200:]
        return {"ok": False, "message": "Payhip price not changed: " + _redact(tail)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": "Payhip price not changed: " + _redact(e)[-160:]}
def update_app_price(slug: str, price) -> dict:
    """Change one published paid app price in the local catalog and price files."""
    slug = str(slug or "").strip()
    if not slug:
        return {"ok": False, "error": "app slug is required"}
    try:
        new_price = round(float(price), 2)
    except (TypeError, ValueError):
        return {"ok": False, "error": "price must be a number"}
    if not math.isfinite(new_price):
        return {"ok": False, "error": "price must be a real number"}
    try:
        import pricing
        floor, ceiling = float(pricing.FLOOR), float(pricing.CEILING)
        per_sale = round(float(pricing.profit_per_sale(new_price)), 4)
    except Exception:
        floor, ceiling = 1.0, 5.0
        per_sale = new_price
    apps = _load(SITE / "apps.json", [])
    if not isinstance(apps, list):
        return {"ok": False, "error": "the app catalog could not be read"}
    app = next((a for a in apps if isinstance(a, dict) and str(a.get("slug") or "") == slug), None)
    if app is None:
        return {"ok": False, "error": f"app {slug!r} was not found"}
    if app.get("published") is False:
        return {"ok": False, "error": "this app is not published"}
    if new_price < floor or new_price > ceiling:
        return {"ok": False, "error": f"price must be between ${floor:.2f} and ${ceiling:.2f}"}
    old_price = round(_safe_float(app.get("price"), 0.0), 2)
    was_free = bool(app.get("free") or str(app.get("tier") or "full") == "basic" or old_price <= 0)
    if old_price == new_price and not was_free:
        return {"ok": True, "unchanged": True, "slug": slug, "old_price": old_price, "new_price": new_price,
                "message": f"{app.get('title') or slug} stays at ${new_price:.2f}. Website catalog already shows ${new_price:.2f}.",
                "website": {"ok": True, "message": f"Website catalog already shows ${new_price:.2f}."},
                "payhip": {"ok": False, "pending": True, "message": "Payhip was not changed in this request."},
                "apps": published_apps(), "analytics": revenue_analytics()}
    app["price"] = new_price
    if was_free:
        app["free"] = False
        app["tier"] = "full"
    app["price_source"] = "manual"
    app["price_reason"] = "price changed in Owners Monitor"
    _save(SITE / "apps.json", apps)
    today = _now()[:10]
    prices = _load(DATA / "prices.json", {})
    if not isinstance(prices, dict):
        prices = {}
    pe = prices.get(slug) if isinstance(prices.get(slug), dict) else {}
    pe["price"] = new_price
    if was_free:
        pe["tier"] = app.get("tier") or "full"
    pe.setdefault("tier", app.get("tier") or "full")
    pe.setdefault("sales", 0)
    pe.setdefault("views", 0)
    history = pe.get("history") if isinstance(pe.get("history"), list) else []
    history.append({"price": new_price, "date": today, "reason": "manual change in Owners Monitor"})
    pe["history"] = history[-100:]
    prices[slug] = pe
    _save(DATA / "prices.json", prices)
    price_log = _load(DATA / "price_log.json", [])
    if not isinstance(price_log, list):
        price_log = []
    price_log.append({"slug": slug, "old": old_price, "new": new_price, "date": today, "reason": "manual change in Owners Monitor"})
    _save(DATA / "price_log.json", price_log[-200:])
    earn = _load(DATA / "earnings.json", {})
    if isinstance(earn, dict):
        changed = False
        for ep in earn.get("products") or []:
            if isinstance(ep, dict) and str(ep.get("slug")) == slug:
                ep["price"] = new_price
                ep["per_sale"] = per_sale
                changed = True
        if changed:
            _save(DATA / "earnings.json", earn)
    website = _publish_site_catalog(slug, old_price, new_price)
    payhip = _sync_payhip_price(slug, new_price)
    message = (f"{app.get('title') or slug} price changed from ${old_price:.2f} to ${new_price:.2f}. "
               f"{website.get('message', '')} {payhip.get('message', '')}").strip()
    return {"ok": True, "unchanged": False, "slug": slug, "old_price": old_price, "new_price": new_price, "message": message, "website": website, "payhip": payhip, "apps": published_apps(), "analytics": revenue_analytics()}
def _purchase_amount(value) -> float:
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    cleaned = re.sub(r"[^0-9.\-]", "", str(value or ""))
    try:
        return round(float(cleaned), 2)
    except (TypeError, ValueError):
        return 0.0
def record_purchase(event: dict) -> dict:
    """Record one paid order and update the live analytics files at once.
    Accepts flexible field names so a payment webhook, a local script or a
    manual entry can use the same endpoint. The order id makes retries safe.
    """
    if not isinstance(event, dict):
        return {"ok": False, "error": "purchase data must be a JSON object"}
    if isinstance(event.get("purchase"), dict):
        event = event["purchase"]
    status = str(event.get("status") or "paid").strip().lower()
    if status not in ("paid", "completed", "complete", "success", "succeeded", "recorded"):
        return {"ok": False, "error": f"purchase status {status!r} is not paid"}
    apps = _load(SITE / "apps.json", [])
    app_rows = apps if isinstance(apps, list) else []
    payhip = _load(SITE / "payhip.json", {})
    key_map = {}
    if isinstance(payhip, dict) and isinstance(payhip.get("products"), dict):
        key_map = {str(v).lower(): str(k) for k, v in payhip["products"].items()}
    raw_slug = str(event.get("slug") or event.get("product_slug") or "").strip().lower()
    raw_title = str(event.get("title") or event.get("product_name") or event.get("product_title") or event.get("product") or "").strip().lower()
    product_key = str(event.get("product_key") or event.get("product_id") or event.get("key") or "").strip().lower()
    if product_key in key_map:
        raw_slug = key_map[product_key].lower()
    app = None
    for a in app_rows:
        if not isinstance(a, dict):
            continue
        s = str(a.get("slug") or "").lower()
        t = str(a.get("title") or "").lower()
        if (raw_slug and s == raw_slug) or (raw_title and (t == raw_title or raw_title in t or t in raw_title)):
            app = a
            break
    slug = str(app.get("slug") if app else raw_slug or _slugify(raw_title) or "unknown")
    title = str((app or {}).get("title") or event.get("title") or event.get("product_name") or event.get("product_title") or event.get("product") or slug)
    if event.get("amount_cents") is not None:
        amount = round(_safe_float(event.get("amount_cents"), 0.0) / 100.0, 2)
    else:
        amount = _purchase_amount(event.get("amount", event.get("price", event.get("total", event.get("sale_amount")))))
    if amount <= 0 and app:
        amount = _purchase_amount(app.get("price"))
    if amount <= 0:
        return {"ok": False, "error": "purchase amount must be greater than zero"}
    order_id = str(event.get("order_id") or event.get("sale_id") or event.get("transaction_id") or event.get("id") or "").strip()
    orders = _load(DATA / "orders.json", [])
    if not isinstance(orders, list):
        orders = []
    if order_id:
        for row in orders:
            if isinstance(row, dict) and str(row.get("id") or row.get("order_id") or "") == order_id:
                return {"ok": True, "duplicate": True, "order": row, "analytics": revenue_analytics(), "message": "This order was already recorded."}
    currency = str(event.get("currency") or "USD").upper()[:8]
    source = str(event.get("source") or event.get("provider") or "local")[:40]
    date = str(event.get("date") or event.get("created") or event.get("created_at") or _now())
    order = {"id": order_id or f"local-{int(time.time() * 1000)}", "date": date, "slug": slug, "product": title, "amount": round(amount, 2), "currency": currency, "status": "paid", "source": source}
    orders.append(order)
    _save(DATA / "orders.json", orders[-2000:])
    try:
        import pricing
        net = round(max(0.0, float(pricing.profit_per_sale(amount))), 2)
    except Exception:
        net = round(amount, 2)
    prices = _load(DATA / "prices.json", {})
    if not isinstance(prices, dict):
        prices = {}
    pe = prices.get(slug) if isinstance(prices.get(slug), dict) else {}
    pe["price"] = _safe_float(pe.get("price", (app or {}).get("price", amount)), amount)
    pe["sales"] = _safe_int(pe.get("sales", 0)) + 1
    pe.setdefault("views", 0)
    prices[slug] = pe
    _save(DATA / "prices.json", prices)
    earn = _load(DATA / "earnings.json", {})
    if not isinstance(earn, dict):
        earn = {}
    earn_products = earn.get("products")
    if not isinstance(earn_products, list):
        earn_products = []
    ep = next((x for x in earn_products if isinstance(x, dict) and str(x.get("slug")) == slug), None)
    if ep is None:
        ep = {"slug": slug, "title": title, "tier": (app or {}).get("tier", "full"), "sales": 0, "views": _safe_int(pe.get("views", 0)), "price": _safe_float(pe.get("price", amount), amount), "revenue": 0.0, "net": 0.0, "per_sale": net}
        earn_products.append(ep)
    ep["sales"] = _safe_int(ep.get("sales", 0)) + 1
    ep["revenue"] = round(_safe_float(ep.get("revenue", 0.0)) + amount, 2)
    ep["net"] = round(_safe_float(ep.get("net", 0.0)) + net, 2)
    ep["per_sale"] = net
    ep["price"] = _safe_float(ep.get("price", pe.get("price", amount)), amount)
    earn["products"] = earn_products
    earn["revenue"] = round(_safe_float(earn.get("revenue", 0.0)) + amount, 2)
    earn["net_profit"] = round(_safe_float(earn.get("net_profit", 0.0)) + net, 2)
    earn["date"] = date[:10]
    _save(DATA / "earnings.json", earn)
    return {"ok": True, "duplicate": False, "order": order, "analytics": revenue_analytics(), "message": f"Recorded sale for {title} (${amount:.2f})."}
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
    sec = state.get('security', [])[-5:]
    if sec:
        parts.append("Security queue: " + " | ".join([f"{x.get('severity','info')} {x.get('title','')}" for x in sec if isinstance(x, dict)]))
    weak = [str(x).strip() for x in (brain.get("weak_points") or []) if isinstance(x, str) and str(x).strip()]
    weak = list(dict.fromkeys(weak))[-4:]
    if weak:
        parts.append("Weak points: " + " | ".join(manager_brain.compress_text(w, 110) for w in weak))
    lessons = []
    for item in brain.get("lessons") or []:
        if isinstance(item, dict):
            text = item.get("fix") or item.get("reply") or item.get("mistake") or ""
        else:
            text = str(item)
        text = manager_brain.compress_text(str(text), 110)
        if text and text not in lessons:
            lessons.append(text)
    if lessons:
        parts.append("Recent lessons: " + " | ".join(lessons[-3:]))
    ideas_b = [str(x).strip() for x in (brain.get("ideas") or []) if str(x).strip()]
    ideas_b = [i for i in ideas_b if i][-2:]
    if ideas_b:
        parts.append("Ideas: " + " | ".join(manager_brain.compress_text(i, 110) for i in ideas_b))
    return "\n".join(parts)


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "new-tool"
def _extract_price(text: str):
    raw = str(text or "")
    m = re.search(r"\$\s*([1-5](?:\.\d+)?)\b", raw)
    if m:
        v = float(m.group(1))
        if 1 <= v <= 5:
            return v
    m = re.search(r"(?i)(?:price|cost|charge|sell(?:\s+for)?|for)\s*[:=]?\s*\$?\s*([1-5](?:\.\d+)?)\b", raw)
    if m:
        v = float(m.group(1))
        if 1 <= v <= 5:
            return v
    m = re.search(r"\b([1-5])(?:\.\d+)?\s*(?:usd|dollars?)\b", raw.lower())
    if m:
        return float(m.group(1))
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
    if low in ("y", "yes", "sure", "ok", "okay", "publish", "do it", "yep", "yeah", "build it", "build"):
        return True
    if low in ("n", "no", "nope", "not now", "don't", "dont", "skip", "cancel"):
        return False
    if "build" in low and "app" in low:
        return True
    return None
def _clamp_progress(progress) -> int:
    try:
        return max(0, min(100, int(progress)))
    except (TypeError, ValueError):
        return 0
def _read_task_from_text(text: str) -> str | None:
    m = re.search(r"(?i)\btask:\s*(.+)\r?\n", text or "")
    if m:
        return m.group(1).strip().splitlines()[0]
    low = (text or "").lower()
    kw = re.search(r"(?i)\b(task|doing|working on|step)\b[:\s]+(.{5,120})", low)
    if kw:
        return kw.group(0).strip()[:120]
    return None
def _read_progress_from_text(text: str) -> int | None:
    m = re.search(r"(?i)\bprogress:\s*([0-9]{1,3})\b", text or "")
    if m:
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            pass
    return None
def _looks_like_real_task(task) -> bool:
    if not isinstance(task, str) or not task.strip():
        return False
    low = task.strip().lower()
    filler = ("working...", "thinking...", "ai is thinking", "generating", "loading")
    return not any(low.startswith(f) or f in low for f in filler)
def _best_current_task_from_brain() -> str | None:
    try:
        brain = manager_brain.load_brain()
    except Exception:
        return None
    candidates = []
    for item in (brain.get("weak_points") or [])[:5]:
        if isinstance(item, str) and item.strip():
            candidates.append(f"Review weak point: {item.strip()}")
    for item in (brain.get("ideas") or [])[:5]:
        if isinstance(item, str) and item.strip():
            candidates.append(f"Develop idea: {item.strip()}")
    for item in (brain.get("lessons") or [])[:3]:
        if isinstance(item, dict):
            t = str((item.get("task") or item.get("mistake") or "")).strip()
            if t:
                candidates.append(f"Re-check lesson: {t[:90]}")
    return candidates[0] if candidates else None
def _refresh_learning_state() -> None:
    """Make sure the brain and buglog context are current so the AI uses what it has learned."""
    try:
        import buglog
        # re-read the latest lessons/mistakes so the next prompt uses them
        buglog.load_mistakes()
        brain = manager_brain.load_brain()
        brain["updated"] = _now()
        manager_brain.save_brain(brain)
    except Exception:
        pass


# ---------------------------------------------------------------- progress & app build

PROGRESS_FILE = DATA / "chat_progress.json"
QUESTION_FILE = DATA / "chat_question.json"
SITE_BASE_URL = "https://tbougnar.github.io/Slingshot-Tools"
_PROGRESS_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()
_BUILD_RUNNING = False
TOTAL_BUILD_STEPS = 5

NEW_APP_IDEAS = [
    {"title": "Habit Tracker", "tags": ["habit", "tracker"],
     "brief": "Track daily habits in a weekly grid, show streaks and today's checklist, and save all data in localStorage. Dark and light theme."},
    {"title": "Expense Splitter", "tags": ["expense", "splitter"],
     "brief": "Split shared bills between friends, show who owes what, settle balances, and save the history in localStorage."},
    {"title": "Meal Planner", "tags": ["meal", "planner"],
     "brief": "Plan meals for the week, save simple recipes, and build a shopping list with checkboxes saved in localStorage."},
    {"title": "Reading List", "tags": ["reading", "list"],
     "brief": "Save books to read, mark progress and notes, filter by status, and keep everything in localStorage."},
    {"title": "Focus Timer", "tags": ["focus", "timer"],
     "brief": "A Pomodoro focus timer with work and break lengths, task list, session count, and localStorage saving."},
    {"title": "Invoice Maker", "tags": ["invoice", "maker"],
     "brief": "Create simple invoices with client, line items and tax, show a printable preview, and save invoices in localStorage."},
    {"title": "Subscription Tracker", "tags": ["subscription", "tracker"],
     "brief": "Track monthly subscriptions with prices and renewal dates, show monthly total, and save in localStorage."},
    {"title": "Idea Board", "tags": ["notes", "ideas"],
     "brief": "A quick notes board with categories, search, pin and delete, dark and light theme, saved in localStorage."},
]


def _chat_append(role: str, content: str, **extra) -> None:
    try:
        chat = manager_brain.load_chat()
        msgs = chat.get("messages")
        if not isinstance(msgs, list):
            msgs = []
        item = {"role": role, "content": str(content or "")[:4000], "at": _now()}
        for key, val in extra.items():
            if val is not None:
                item[key] = val
        msgs.append(item)
        chat["messages"] = msgs[-200:]
        manager_brain.save_chat(chat)
    except Exception:
        pass


def _set_progress(task, progress, *, running=True, status="running", step=0,
                  steps=None, message="", slug="", title="", detail=""):
    state = {
        "ok": True,
        "task": str(task or "")[:200],
        "progress": _clamp_progress(progress),
        "step": _safe_int(step),
        "steps_total": _safe_int((steps or [{}])[-1].get("step", 0)) if steps else 0,
        "status": str(status or "running"),
        "running": bool(running),
        "steps": steps if isinstance(steps, list) else [],
        "message": str(message or "")[:1200],
        "detail": str(detail or "")[:300],
        "slug": str(slug or ""),
        "title": str(title or ""),
        "updated": _now(),
    }
    with _PROGRESS_LOCK:
        _save(PROGRESS_FILE, state)
    return state


def _get_progress() -> dict:
    d = _load(PROGRESS_FILE, {})
    base = {"ok": True, "task": "", "progress": 0, "step": 0, "steps_total": 0,
            "status": "idle", "running": False, "steps": [], "message": "",
            "detail": "", "slug": "", "title": "", "updated": ""}
    if isinstance(d, dict):
        for key in base:
            if key in d:
                base[key] = d[key]
    base["ok"] = True
    if base.get("running"):
        try:
            stamp = datetime.fromisoformat(str(base.get("updated") or ""))
            age = (datetime.now(timezone.utc) - stamp).total_seconds()
            if age > 900:
                base["running"] = False
                base["status"] = "failed"
                base["message"] = "The build stopped without a finish signal."
        except Exception:
            pass
    return base


def chat_progress_update(data: dict | None = None) -> dict:
    return _get_progress()


def clear_chat() -> dict:
    """Start a new chat: clear the message list and any open question."""
    try:
        manager_brain.save_chat({"messages": []})
    except Exception:
        pass
    q = _load_question()
    if q and q.get("status") == "open":
        q["status"] = "answered"
        q["answer"] = "New chat started"
        q["answered_at"] = _now()
        _save(QUESTION_FILE, q)
    _set_progress("New chat", 0, running=False, status="idle", step=0, steps=[], message="")
    return {"ok": True, "message": "New chat started."}


def _already_built_slugs() -> set[str]:
    slugs: set[str] = set()
    apps = _load(SITE / "apps.json", [])
    for a in (apps if isinstance(apps, list) else []):
        if isinstance(a, dict) and a.get("slug"):
            slugs.add(str(a.get("slug")))
    local = ROOT / "paid" / "_local"
    try:
        if local.is_dir():
            slugs.update(p.name for p in local.iterdir() if p.is_dir())
    except OSError:
        pass
    return slugs


WEB_IDEA_URLS = (
    "https://raw.githubusercontent.com/florinpop17/app-ideas/master/README.md",
)


def _web_app_ideas(limit: int = 40) -> list[dict]:
    """Read a public app-ideas list on the web and return candidate ideas."""
    out: list[dict] = []
    for url in WEB_IDEA_URLS:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 SlingshotTools/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                txt = resp.read(80000).decode("utf-8", "replace")
            for line in txt.splitlines():
                m = re.match(r"^\|\s*\[([^\]]+)\]\([^)]*\)\s*\|\s*([^|]+?)\s*\|", line)
                if not m:
                    continue
                name = " ".join(m.group(1).replace("App", "").split()).strip()
                desc = " ".join(m.group(2).split()).strip()
                if len(name) < 3 or len(desc) < 4:
                    continue
                low = name.lower()
                if any(bad in low for bad in ("first db", "christmas", "calculator")):
                    continue
                title = " ".join(w.capitalize() if w.isupper() else w for w in name.split()[:5])
                title = " ".join(w[:1].upper() + w[1:] for w in title.split())
                slug = _slugify(title)
                if not slug or any(x["slug"] == slug for x in out):
                    continue
                brief = (f"{title}: {desc}. Simple offline web app with clear inputs, "
                         "a working result and saved data in localStorage. Dark and light theme.")
                out.append({"title": title, "slug": slug, "audience": "people who want a simple offline tool",
                            "problem": brief, "core_feature": brief[:520],
                            "source": "web", "web_phrase": f"{name}: {desc}",
                            "tags": [slug.split("-")[0]]})
                if len(out) >= limit:
                    break
            if out:
                break
        except Exception:
            continue
    return out


def _find_new_app_idea() -> dict:
    """Choose a new app idea that is not built yet, using the web first."""
    built = _already_built_slugs()
    for item in _web_app_ideas():
        if item["slug"] not in built:
            item["tags"] = item.get("tags") or [item["slug"].split("-")[0]]
            return item
    picked = next((x for x in NEW_APP_IDEAS if _slugify(x["title"]) not in built), None)
    if picked is None:
        picked = NEW_APP_IDEAS[0]
    title = picked["title"]
    slug = _slugify(title)
    if slug in built:
        slug = f"{slug}-{datetime.now(timezone.utc).strftime('%H%M%S')}"
    return {
        "title": title, "slug": slug, "audience": "people who want a simple offline tool",
        "problem": picked["brief"], "core_feature": picked["brief"],
        "source": "local", "web_phrase": "",
        "tags": picked.get("tags") or [slug.split("-")[0]],
    }


def _app_public_files(slug: str) -> list[str]:
    return ["site/apps.json", f"site/apps/{slug}/index.html"]


def record_work_ai_lesson(data: dict) -> dict:
    if not isinstance(data, dict):
        return {"ok": False, "error": "lesson data must be a JSON object"}
    mistake = str(data.get("mistake") or "").strip()
    fix = str(data.get("fix") or "").strip()
    if not mistake or not fix:
        return {"ok": False, "error": "mistake and fix are required"}
    entry = {"id": "L???", "mistake": mistake[:280], "fix": fix[:360], "hits": 1}
    try:
        import buglog
        entry = buglog.record_mistake(
            mistake, fix, files=data.get("files") or [],
            task=str(data.get("task") or ""),
            source=str(data.get("source") or "dashboard"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
    try:
        brain = manager_brain.load_brain()
        lessons = brain.get("lessons")
        if not isinstance(lessons, list):
            lessons = []
        lessons.append({"task": mistake[:160], "mistake": mistake[:280],
                        "fix": fix[:360], "at": _now()})
        brain["lessons"] = lessons[-80:]
        brain["updated"] = _now()
        manager_brain.save_brain(brain)
    except Exception:
        pass
    return {"ok": True, "lesson": entry, "message": "Lesson saved. The AI will use it next time."}


def learn_now(signals: dict | None = None, live: bool = False) -> dict:
    sig = signals if isinstance(signals, dict) else collect_signals(live=live)
    analytics = revenue_analytics()
    comments = all_comments(sig)
    imps = platform_impressions(sig)
    brain = manager_brain.load_brain()
    totals = analytics.get("totals", {})
    facts = brain.get("facts")
    if not isinstance(facts, list):
        facts = []
    facts.append({"at": _now(), "views": totals.get("views", 0),
                  "sales": totals.get("sales", 0), "revenue": totals.get("revenue", 0),
                  "net": totals.get("net", 0), "comments": comments.get("counts", {})})
    brain["facts"] = facts[-60:]
    hist = brain.get("metrics_history")
    if not isinstance(hist, list):
        hist = []
    hist.append({"at": _now(), "totals": totals, "impressions": imps})
    brain["metrics_history"] = hist[-60:]
    weak = []
    if totals.get("views", 0) == 0:
        weak.append("No recorded website/product views. Distribution is the bottleneck; publish demos and SEO pages.")
    if totals.get("sales", 0) == 0:
        weak.append("No recorded sales. Improve trust, clear buy path and proof (screenshots, demo video, clear price).")
    conv = sig.get("conversion", {}) if isinstance(sig, dict) else {}
    if isinstance(conv, dict) and conv.get("known") and (conv.get("rate") or 0) < 0.01:
        weak.append("Low conversion rate. Fix landing clarity, CTA, pricing/value message, and install trust.")
    for row in imps:
        if row.get("status") == "not connected":
            weak.append(f"No {row.get('platform')} data connected for {row.get('metric')}.")
    for row in comments.get("unavailable", []):
        weak.append(f"Comments not connected: {row.get('platform')}.")
    if not weak:
        weak.append("All main signals are connected. Focus on weekly releases and demos to raise sales.")
    brain["weak_points"] = (brain.get("weak_points") or [])[-40:] + weak
    brain["weak_points"] = brain["weak_points"][-40:]
    learning = {}
    try:
        import buglog
        learning = buglog.learning_stats()
        for item in learning.get("recent_mistakes", [])[:3]:
            line = f"Lesson {item.get('id')}: {item.get('mistake')} -> {item.get('fix')}"
            lessons = brain.get("lessons") if isinstance(brain.get("lessons"), list) else []
            if line not in lessons:
                lessons.append(line)
            brain["lessons"] = lessons[-80:]
    except Exception:
        pass
    brain["updated"] = _now()
    manager_brain.save_brain(brain)
    return {"ok": True, "lesson": "Learned from local data and saved lessons.",
            "weak_points": weak, "totals": totals, "learning": learning}


def scan_security() -> dict:
    state = load_manager_state()
    findings = []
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
                if len(snippet) > 80:
                    snippet = snippet[:40] + "..."
                findings.append({"id": f"sec-{abs(hash((rel,label,snippet)))%10**8}", "severity": sev,
                                 "title": label, "file": rel, "snippet": snippet,
                                 "status": "open", "created": _now()})
    uniq = {}
    for f in findings:
        uniq[(f["title"], f["file"], f["snippet"])] = f
    findings = list(uniq.values())[:200]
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
    out = DATA / "security_github_queue.json"
    payload = {"updated": _now(), "items": [x for x in items if isinstance(x, dict) and x.get("status") == "queued_for_github"][-200:]}
    _save(out, payload)
    drive_out = DATA / "google_drive_queue.json"
    drive_payload = {
        "updated": _now(),
        "status": "pending_manual_upload",
        "items": payload["items"],
        "note": "Local queue for Google Drive handoff. No Google credentials are stored in this repo.",
    }
    _save(drive_out, drive_payload)
    return {"ok": True, "queued": len(selected), "file": str(out), "drive_file": str(drive_out)}


def auto_security_and_push() -> dict:
    """Scan security, queue every finding for GitHub, and push the queue files.

    Runs at dashboard boot so updates and security are handled on their own,
    without a manual tab. Returns a small result dict; never raises.
    """
    try:
        scan = scan_security()
    except Exception as e:  # noqa: BLE001
        scan = {"ok": False, "error": str(e)[:200]}
    try:
        queued = queue_security_for_github(None)
    except Exception as e:  # noqa: BLE001
        queued = {"ok": False, "error": str(e)[:200]}
    pushed = {"ok": False, "message": "nothing to push"}
    try:
        files = ["data/security_github_queue.json", "data/google_drive_queue.json",
                 "data/manager_queue.json", "site/update.json"]
        add = subprocess.run(["git", "add", "-f", "--"] + files, cwd=ROOT,
                             capture_output=True, text=True, timeout=30)
        if add.returncode != 0:
            pushed = {"ok": False, "message": _redact(add.stderr.strip())[-160:]}
        else:
            diff = subprocess.run(["git", "diff", "--cached", "--name-only"],
                                  cwd=ROOT, capture_output=True, text=True, timeout=20)
            if not (diff.stdout or "").strip():
                pushed = {"ok": True, "message": "no changes to push"}
            else:
                commit = subprocess.run(
                    ["git", "commit", "-m", "chore: auto security scan at boot"],
                    cwd=ROOT, capture_output=True, text=True, timeout=30)
                if commit.returncode != 0:
                    pushed = {"ok": False, "message": _redact(commit.stderr or commit.stdout)[-160:]}
                else:
                    push = subprocess.run(["git", "push", "origin", "HEAD:main"],
                                          cwd=ROOT, capture_output=True, text=True, timeout=120)
                    if push.returncode != 0:
                        pushed = {"ok": False, "message": _redact(push.stderr or push.stdout).strip()[-160:]}
                    else:
                        pushed = {"ok": True, "message": "pushed to GitHub"}
    except Exception as e:  # noqa: BLE001
        pushed = {"ok": False, "message": _redact(e)[-160:]}
    return {"ok": True, "scan": scan, "queued": queued, "push": pushed,
            "at": _now()}


def _strip_reply_markers(text: str) -> tuple[str, str | None, int | None]:
    raw = str(text or "")
    task = _read_task_from_text(raw)
    progress = _read_progress_from_text(raw)
    clean_lines = []
    for line in raw.splitlines():
        if re.match(r"(?i)^\s*(task|progress)\s*:", line):
            continue
        clean_lines.append(line)
    clean = "\n".join(clean_lines).strip() or raw.strip()
    if task:
        task = re.sub(r"(?i)\s*\bprogress:\s*[0-9]{1,3}\b.*$", "", task).strip()
    if task and not _looks_like_real_task(task):
        task = None
    return clean, task, (_clamp_progress(progress) if progress is not None else None)


_BASH_BLOCK_RE = re.compile(r"<bash>([\s\S]*?)</bash>", re.I)
_THINK_BLOCK_RE = re.compile(r"<think(?:ing)?>([\s\S]*?)</think(?:ing)?>", re.I)
_UNSAFE_CMD_RE = re.compile(
    r"(?i)(rm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(\s|$)|rm\s+-rf\s+/(\s|$)|rm\s+-fr\s+/(\s|$)|"
    r"mkfs|dd\s+if=|:\(\)\s*\{|\bsudo\b|\bsu\s|shutdown|reboot|poweroff|halt\b|"
    r"git\s+push\s+--force|git\s+reset\s+--hard|chown\s+-R\s+/|"
    r"(curl|wget)[^|]*\|\s*(ba)?sh\b|kill\s+-9\s+1\b|>\s*/dev/sd)")


def _run_shell_command(cmd: str, timeout: int = 60) -> dict:
    """Run one real shell command and return its real output."""
    import subprocess
    try:
        r = subprocess.run(cmd, shell=True, cwd=str(ROOT), capture_output=True,
                           text=True, timeout=timeout)
        return {"ok": r.returncode == 0, "code": r.returncode,
                "stdout": r.stdout or "", "stderr": r.stderr or ""}
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": -1, "stdout": "",
                "stderr": f"timed out after {timeout}s"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": -1, "stdout": "", "stderr": str(e)[:200]}


def _parse_ai_actions(text: str) -> tuple[str, str, list[str]]:
    """Split a model reply into (clean text, thinking, shell commands)."""
    raw = str(text or "")
    thinks = " ".join(m.group(1).strip() for m in _THINK_BLOCK_RE.finditer(raw)).strip()
    cmds = []
    for m in _BASH_BLOCK_RE.finditer(raw):
        block = m.group(1).strip()
        block = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", block).strip()
        if len(block) >= 2 and block[0] == "`" and block[-1] == "`":
            block = block.strip("`").strip()
        if block:
            cmds.append(block)
    clean = _BASH_BLOCK_RE.sub("", raw)
    clean = _THINK_BLOCK_RE.sub("", clean).strip()
    return clean, thinks, cmds


def _ai_status_line(instruction: str, facts: str, fallback: str = "") -> str:
    """A short status line written by the AI; falls back to a plain line."""
    line = _ai_phrase(instruction, facts, fallback=fallback, max_tokens=60)
    line = " ".join(str(line or "").split()).strip(" .")
    return (line or fallback)[:160]


def _think_line(user_text: str, question: str = "") -> str:
    """Think first: let the AI say what it will do before it acts."""
    try:
        import providers
        if not providers.fcc_available():
            return ""
        system = (
            "You are Slingshot Work AI. You think before you act. "
            "In ONE short line (max 16 words, plain words), say what the user wants "
            "and what you will do first. No headers, no list, no quotes, no markdown."
        )
        prompt = f"User message:\n{str(user_text)[:1500]}"
        if question:
            prompt = (f"You asked the user: {str(question)[:300]}\n"
                      f"The user answered: {str(user_text)[:800]}")
        out = providers.assistant_chat_system(
            system, prompt, temperature=0.3, max_tokens=80, timeout=25)
        line = " ".join(_strip_reply_markers(out)[0].split()).strip(" .")
        return line[:160]
    except Exception:
        return ""


_QUESTION_BLOCK_RE = re.compile(r"<question>([\s\S]*?)</question>", re.I)


def _load_question() -> dict:
    d = _load(QUESTION_FILE, {})
    return d if isinstance(d, dict) else {}


def _open_question() -> dict | None:
    q = _load_question()
    return q if q.get("status") == "open" and q.get("question") else None


def _save_question(q: dict | None) -> dict | None:
    """Store one open question from the AI so the page can show option buttons."""
    if not isinstance(q, dict) or not str(q.get("question") or "").strip():
        return None
    opts = q.get("options") if isinstance(q.get("options"), list) else []
    rec = {
        "id": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f"),
        "question": str(q.get("question") or "").strip()[:400],
        "options": [str(o).strip()[:160] for o in opts if str(o).strip()][:6],
        "multiple": bool(q.get("multiple")),
        "status": "open",
        "answer": "",
        "created": _now(),
        "answered_at": "",
    }
    _save(QUESTION_FILE, rec)
    return rec


def _answer_question(answer: str) -> None:
    """The user replied: close the open question and keep the answer."""
    q = _load_question()
    if not q or q.get("status") != "open":
        return
    q["status"] = "answered"
    q["answer"] = str(answer or "")[:600]
    q["answered_at"] = _now()
    _save(QUESTION_FILE, q)


def _extract_question(text: str) -> tuple[str, dict | None]:
    """Pull a <question>...</question> block out of an AI reply.

    The block is JSON: {"question": "...", "options": ["..."], "multiple": false}.
    A plain form is also accepted: Question text | Option A | Option B.
    """
    raw = str(text or "")
    found = None
    for m in _QUESTION_BLOCK_RE.finditer(raw):
        body = m.group(1).strip()
        q = None
        try:
            data = json.loads(body)
            if isinstance(data, dict):
                q = {"question": str(data.get("question") or data.get("text") or "").strip(),
                     "options": data.get("options") or data.get("choices") or [],
                     "multiple": bool(data.get("multiple"))}
        except Exception:
            parts = [p.strip(" -•\t*") for p in re.split(r"[|\n]+", body)
                     if p.strip(" -•\t*")]
            if parts:
                q = {"question": parts[0], "options": parts[1:], "multiple": False}
        if q and q.get("question"):
            found = q
            break
    if not found:
        return raw, None
    opts = found.get("options") if isinstance(found.get("options"), list) else []
    lines = [f"Question: {found.get('question')}"]
    if opts:
        lines.append("Options: " + " | ".join(str(o) for o in opts))
    clean = _QUESTION_BLOCK_RE.sub("", raw).strip()
    clean = (clean + "\n\n" + "\n".join(lines)).strip()
    found["options"] = [str(o).strip() for o in opts if str(o).strip()][:6]
    found["question"] = str(found.get("question")).strip()[:400]
    return clean, found


def _phrase_matches_facts(reply: str, facts: str) -> bool:
    """Reject model phrasing that adds URLs, numbers or claims not in facts."""
    low = (reply or "").lower()
    facts_low = (facts or "").lower()
    domains = set(re.findall(r"[a-z0-9-]+\.(?:com|app|io|org|net|dev|ai|co)\b", low))
    if any(d not in facts_low for d in domains):
        return False
    if not re.search(r"\b(payhip price updated|payhip price changed)\b", facts_low):
        if "payhip" in low and re.search(r"\b(updated|changed|reflects|also|done|set|synced)\b", low):
            return False
    return True


def _ai_phrase(instruction: str, facts: str, fallback: str = "",
               max_tokens: int = 110) -> str:
    """Let Free Claude Code phrase a short natural reply from exact facts; fall back at once."""
    try:
        import providers
        if not providers.fcc_available():
            return fallback
        system = (
            "You are Slingshot Work AI, a warm, sharp coding and productivity assistant. "
            "Write one short natural reply using only these facts. Keep names, prices and URLs exact. "
            "Never add a URL, website, number or status that is not in the facts. If a fact says not changed or pending, say that. "
            "No markdown headers. No invented data. 2-4 short lines."
        )
        out = providers.assistant_chat_system(system, f"Facts:\n{facts}\n\nTask: {instruction}",
                                              temperature=0.4, max_tokens=max_tokens, timeout=20)
        clean = _strip_reply_markers(out)[0].strip()
        if clean and _phrase_matches_facts(clean, facts):
            return clean[:900]
    except Exception:
        pass
    return fallback


def _find_published_app(target: str) -> dict | None:
    """Match a chat app name (title, slug or clear part) to the site catalog."""
    raw = str(target or "").strip().lower()
    cleaned = re.sub(r"(?i)\b(the|app|tool|utility|price|cost|to|at|of|for|please|now)\b", " ", raw)
    cleaned = " ".join(cleaned.split()).strip(" .,:;!-$")
    slug = _slugify(cleaned or raw)
    apps = _load(SITE / "apps.json", [])
    if not isinstance(apps, list):
        return None
    published = [a for a in apps if isinstance(a, dict) and a.get("published") is not False]
    for a in published:
        if str(a.get("slug") or "").lower() == slug:
            return a
    for a in published:
        if str(a.get("slug") or "").lower() in (cleaned, raw):
            return a
        title = str(a.get("title") or "").lower().strip()
        if title and (title == cleaned or title == raw):
            return a
    for a in published:
        title = str(a.get("title") or "").lower()
        aslug = str(a.get("slug") or "").lower()
        if (cleaned and (cleaned in title or title in cleaned)) or (cleaned and cleaned in aslug):
            return a
    return None


def _extract_price_action(text: str):
    """Return (app target, price) when the user asks to change an app price."""
    raw = str(text or "").strip()
    low = raw.lower()
    if not any(k in low for k in ("price", "cost", "$", "usd", "dollars")):
        return None
    has_verb = bool(re.search(r"\b(update|change|set|adjust|lower|raise|make|put|sell|move)\b", low))
    named_price = bool(re.search(r"\bprice\s+(?:of|for)\s+.+?\s+(?:to|at)\s+\$?\s*[0-9]", low))
    if not (has_verb or named_price):
        return None
    patterns = (
        r"\b(?:update|change|set|adjust|lower|raise|make|put|move)\s+(?:the\s+)?price\s+(?:of|for)?\s*(.+?)\s+(?:to|at)\s+\$?\s*([0-9]+(?:\.[0-9]+)?)\b",
        r"\b(?:update|change|set|adjust|lower|raise|make|put|move)\s+(.+?)\s+price\s+(?:to|at)\s+\$?\s*([0-9]+(?:\.[0-9]+)?)\b",
        r"\bprice\s+(?:of|for)\s+(.+?)\s+(?:to|at)\s+\$?\s*([0-9]+(?:\.[0-9]+)?)\b",
        r"\b(?:set|make|put|sell)\s+(.+?)\s+(?:to|at|for)\s+\$\s*([0-9]+(?:\.[0-9]+)?)\b",
    )
    for pat in patterns:
        m = re.search(pat, raw, re.I)
        if not m:
            continue
        target = m.group(1).strip(" .,:;!-$")
        try:
            price = float(m.group(2))
        except (TypeError, ValueError):
            continue
        if target:
            return target, price
    return None


# Real shell programs and paths. A sentence like "run the app via wine" is a
# request, not a command, so "the" must never be sent to /bin/sh.
_COMMAND_HEADS = {
    "python", "python3", "py", "node", "npm", "npx", "bun", "bash", "sh",
    "zsh", "git", "ls", "dir", "cat", "echo", "pwd", "cd", "cp", "mv", "rm",
    "mkdir", "rmdir", "touch", "chmod", "chown", "grep", "rg", "sed", "awk",
    "find", "head", "tail", "sort", "wc", "diff", "curl", "wget", "tar",
    "zip", "unzip", "pip", "pip3", "pytest", "ffmpeg", "ffprobe", "wine",
    "dotnet", "cargo", "rustc", "tauri", "playwright", "make", "cmake",
    "open", "xdg-open", "which", "env", "export", "source", "docker", "gh",
    "ssh", "scp", "ps", "kill", "pkill", "df", "du", "uname", "whoami",
    "date", "sleep", "printf", "tee", "xargs", "base64", "md5sum",
    "sha256sum", "true", "false", "test",
}
_CMD_WRAPPERS = {"sudo", "env", "nohup", "time", "nice", "timeout", "exec"}


def _looks_like_shell_command(cmd: str) -> bool:
    """True when the text is a real shell command, not English prose."""
    s = (cmd or "").strip()
    if not s:
        return False
    if s.startswith("#!"):
        return True
    lines = [ln.strip() for ln in s.splitlines()
             if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return False
    if len(lines) > 1:
        # A multi-line script is valid only when every line is a command.
        return all(_looks_like_shell_command(ln) for ln in lines[:20])
    first = lines[0].split()[0].strip("`\"'").lower()
    if first in ("!", "$"):
        return True
    path_like = ("/" in first or "\\" in first or first.startswith(".")
                 or re.search(r"\.(py|sh|js|mjs|ts|rb|pl|exe|bat|ps1|html|json|md)$", first))
    if path_like or first in _COMMAND_HEADS or first in _CMD_WRAPPERS:
        return True
    return bool(re.search(r"(\|\||&&|[|;<>]|\$\()", s))


def _direct_action(text: str) -> dict | None:
    """Run real local actions from chat so the AI does the task itself."""
    flat = str(text or "").strip()
    low = flat.lower()

    # Commands are not run here: every command request goes to the AI loop,
    # which runs the real command, reads the real error and fixes the cause.

    # Price change: update catalog, price files and website.
    price_req = _extract_price_action(flat)
    if price_req:
        target, price = price_req
        app = _find_published_app(target)
        if not app:
            msg = f"I could not find a published app named '{target}'. No price was changed."
            _chat_append("user", flat, at=_now())
            _chat_append("assistant", msg, task="Change app price", progress=100)
            return {"ok": True, "reply": msg, "message": msg, "mode": "action",
                    "task": "Change app price", "progress": 100}
        title = app.get("title") or app.get("slug") or target
        res = update_app_price(app.get("slug") or "", price)
        task = f"Update {title} price to ${price:.2f}"
        if res.get("ok"):
            web_msg = (res.get("website") or {}).get("message") or ""
            pay_msg = (res.get("payhip") or {}).get("message") or ""
            base_msg = res.get("message") or f"{title} price is now ${price:.2f}."
            parts = [base_msg]
            if web_msg and web_msg not in base_msg:
                parts.append(web_msg)
            if pay_msg and pay_msg not in base_msg:
                parts.append(pay_msg)
            facts = " ".join(parts)
            fallback = facts
            instruction = "Tell the user you changed the app price. Say the exact old and new price, the website result and the Payhip result. Do not give steps."
        else:
            facts = f"Could not change {title} price: {res.get('error') or res.get('message') or 'unknown error'}"
            fallback = facts
            instruction = "Tell the user the price change failed and the exact reason. Do not give steps."
        reply = _ai_phrase(instruction, facts, fallback=fallback)
        _chat_append("user", flat, at=_now())
        _chat_append("assistant", reply, task=task, progress=100)
        state = _set_progress(task, 100, running=False, status="done" if res.get("ok") else "failed",
                              step=1, steps=[{"step": 1, "task": task, "progress": 100,
                                             "status": "done" if res.get("ok") else "failed"}],
                              message=reply[:300])
        return {"ok": True, "reply": reply, "message": reply, "mode": "action",
                "task": task, "progress": 100, "running": False, "action": res,
                "state": state}

    # Learn or security scan actions.
    if re.search(r"\b(scan|check)\b", low) and "security" in low:
        res = scan_security()
        reply = _ai_phrase("Tell the user the security scan is done and give the exact count or result. No steps.",
                           str(res)[:500], fallback="Security scan is done.")
        _chat_append("user", flat, at=_now())
        _chat_append("assistant", reply, task="Run security scan", progress=100)
        return {"ok": True, "reply": reply, "message": reply, "mode": "action",
                "task": "Run security scan", "progress": 100}
    return None


def ai_chat_reply(user_text: str) -> dict:
    text = str(user_text or "").strip()
    _refresh_learning_state()
    if text in ("__progress__", "/progress"):
        return chat_progress_update()
    if not text:
        return {"ok": False, "error": "message required"}
    progress_now = _get_progress()
    if progress_now.get("running"):
        reply = (f"A build is running now: {progress_now.get('task')} "
                 f"({progress_now.get('progress', 0)}%). Wait for it to finish.")
        return {"ok": True, "reply": reply, "message": reply,
                "task": progress_now.get("task"), "progress": progress_now.get("progress", 0),
                "running": True}
    # The user replied: close any open question from the AI.
    pending_q = _open_question()
    _answer_question(text)
    chat = manager_brain.load_chat()
    history = chat.get("messages") if isinstance(chat.get("messages"), list) else []
    low = text.lower()

    # 1) Direct actions: price change, scan
    action = _direct_action(text)
    if action is not None:
        return action

    # 2) Normal chat with Free Claude Code: think first, act with real tools, answer
    _chat_append("user", text, at=_now())
    steps: list[dict] = []

    def stage(task: str, pct: int = 0, status: str = "running", detail: str = "",
              keep: bool = False) -> None:
        if keep and steps:
            steps[-1].update({"task": task[:160], "progress": _clamp_progress(pct),
                              "status": status, "detail": detail[:240]})
        else:
            steps.append({"step": len(steps) + 1, "task": task[:160],
                          "progress": _clamp_progress(pct), "status": status,
                          "detail": detail[:240]})
        _set_progress(task[:160], pct, running=status == "running", status=status,
                      step=len(steps), steps=[dict(s) for s in steps],
                      detail=detail[:240], message=detail[:300])

    stage("Thinking about what you asked", 10)
    think_line = _think_line(text, question=(pending_q or {}).get("question") or "")
    if think_line:
        stage(think_line, 30, detail=think_line, keep=True)
    reply = ""
    clean = ""
    task = think_line or f"Answer: {text[:60]}"
    provider = "free-claude-code"
    model = None
    token_estimate = 0
    last_err = ""
    found_question = None
    try:
        import providers
        model = providers.assistant_model()
        if not providers.fcc_available():
            last_err = ("Free Claude Code is not running. Start it with fcc-server "
                        "or open the Owners Monitor. Commands like 'run ls' still work now.")
        else:
            context = build_manager_context()
            messages = manager_brain.build_messages(text, context, history)
            token_estimate = manager_brain.estimate_tokens(
                "\n".join(str(m.get("content", "")) for m in messages))
            for round_no in range(1, 10):
                if round_no == 9:
                    messages.append({"role": "user", "content": (
                        "Give the final answer to the user now in 1-4 short lines. "
                        "Do not use any more <bash> tags. Say what you made or changed "
                        "and what the last command showed.")})
                reply = providers.assistant_chat(messages, temperature=0.3,
                                                 max_tokens=1600, timeout=120)
                clean_raw, thinks, cmds = _parse_ai_actions(reply)
                clean_raw, question = _extract_question(clean_raw)
                if question:
                    found_question = question
                clean, task_r, _pct = _strip_reply_markers(clean_raw)
                if task_r:
                    task = task_r
                elif thinks:
                    task = thinks[:160]
                if question:
                    break
                valid_cmds = [c for c in cmds if _looks_like_shell_command(c)][:4]
                if cmds and not valid_cmds and round_no < 9:
                    messages.extend([
                        {"role": "assistant", "content": reply},
                        {"role": "user", "content": (
                            "Inside <bash>...</bash> put ONLY one real shell command. "
                            "No words, no backticks, no markdown, no explanation inside "
                            "the tag. Reply again with a real command inside "
                            "<bash>...</bash>, or answer the user without a command.")},
                    ])
                    continue
                if not valid_cmds or round_no == 9:
                    break
                outputs = []
                for cmd in valid_cmds:
                    if _UNSAFE_CMD_RE.search(cmd):
                        outputs.append(f"$ {cmd}\nSkipped: this command is blocked for safety.")
                        continue
                    cmd_line = f"Running: {cmd[:110]}"
                    stage(cmd_line, 50, detail=cmd[:240])
                    res = _run_shell_command(cmd, timeout=60)
                    out = (res.get("stdout") or "").strip()
                    err = (res.get("stderr") or "").strip()
                    body = f"exit code {res.get('code')}"
                    if out:
                        body += "\n" + out[:4000]
                    if err:
                        body += "\n" + err[:1500]
                    outputs.append(f"$ {cmd}\n{body}")
                    if steps:
                        steps[-1]["progress"] = 100
                        steps[-1]["status"] = "done" if res.get("ok") else "failed"
                        steps[-1]["detail"] = ("OK" if res.get("ok")
                                               else "Failed: " + err[:160])[:240]
                        _set_progress(cmd_line, 100, running=True, status="running",
                                      step=len(steps), steps=[dict(s) for s in steps],
                                      detail=steps[-1]["detail"])
                stage("Reading the command result", 70)
                messages.extend([
                    {"role": "assistant", "content": reply},
                    {"role": "user", "content": (
                        "Real result from the command on this PC:\n"
                        + "\n\n".join(outputs)
                        + "\n\nNow answer the user with the real result in 1-4 short "
                          "lines. If the command failed, do not stop and do not say "
                          "you cannot do it: say in one line why it failed, then run "
                          "one corrected <bash> command that fixes the cause. Never "
                          "invent output. Never tell the user to run the step.")},
                ])
            clean = _parse_ai_actions(clean)[0]
            clean, question2 = _extract_question(clean)
            found_question = question2 or found_question
            clean, task_r, _pct = _strip_reply_markers(clean)
            if task_r:
                task = task_r
            clean = clean or " ".join(str(reply).split())[:600]
            if not re.search(r"[A-Za-z0-9]", clean or ""):
                done = [s for s in steps if s.get("status") == "done"]
                failed = [s for s in steps if s.get("status") == "failed"]
                if failed:
                    clean = "The last command failed: " + str(failed[-1].get("detail") or "see the activity card")
                elif done:
                    clean = "Done. I ran the real commands on this PC; see the activity card for the results."
                else:
                    clean = "Done. See the activity card for the results."
    except Exception as e:  # noqa: BLE001
        last_err = str(e)[:200]
    if not isinstance(clean, str) or not clean.strip():
        err = f"Free Claude Code did not answer: {last_err or 'empty reply'}"
        if steps:
            steps[-1]["status"] = "failed"
        state = _set_progress("Free Claude Code did not answer", 100, running=False, status="failed",
                              step=len(steps) or 1, steps=[dict(s) for s in steps],
                              message=err[:300], detail=err[:240])
        return {"ok": False, "error": err, "provider": provider, "model": model,
                "running": False, "state": state}
    try:
        manager_brain._remember(text, manager_brain._work_system_prompt()[:900], clean)
    except Exception:
        pass
    saved_q = _save_question(found_question) if found_question else None
    if saved_q:
        task = f"Waiting for your answer: {saved_q['question'][:90]}"
    _chat_append("assistant", clean, model=model, provider=provider, task=task, progress=100)
    if steps:
        steps[-1]["status"] = "done"
        steps[-1]["progress"] = 100
    detail = (f"Question for you: {saved_q['question']}" if saved_q else task)[:240]
    state = _set_progress(task, 100, running=False, status="done", step=len(steps) or 1,
                          steps=[dict(s) for s in steps], message=clean[:300],
                          detail=detail)
    return {"ok": True, "reply": clean, "message": clean, "provider": provider,
            "model": model, "token_estimate": token_estimate,
            "task": task, "progress": 100, "running": False, "state": state,
            "question": saved_q}


def manager_snapshot(live: bool = False) -> dict:
    sig = collect_signals(live=live)
    learning = {}
    try:
        import buglog
        learning = buglog.learning_stats()
    except Exception:
        learning = {}
    return {
        "generated": _now(),
        "analytics": revenue_analytics(),
        "impressions": platform_impressions(sig),
        "comments": all_comments(sig),
        "brain": manager_brain.load_brain(),
        "chat": manager_brain.load_chat(),
        "question": _open_question(),
        "apps": published_apps(),
        "progress": _get_progress(),
        "ai_learning": learning,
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

# On import (dashboard restart), a persisted "running" state from an old
# process can never finish, so clear it before the UI polls.
try:
    if _get_progress().get("running"):
        _set_progress("No task is running.", 0, running=False, status="idle",
                      step=0, steps=[], message="The last task stopped when the dashboard restarted.")
except Exception:
    pass
