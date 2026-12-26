"""Create or update Payhip products for the paid apps, then publish their keys.

Payhip has no public API for creating products: the documented API covers
coupons and licence keys only. So this script does what a seller does, in a real
browser, with a stored Payhip session cookie from GitHub Secrets. Payhip's
session cookie is normally named ``cisession``; older accounts used
``payhip_session``.

The order is deliberately conservative:

1. read the public catalogue and refuse anything outside the $1-$5 band
2. zip that product's own installer (Payhip rejects a bare ``.exe``)
3. create the product from **Products -> Add new product -> Digital Product**,
   or open the documented ``/product/edit/KEY`` page when it already exists
4. read the resulting public ``/b/KEY`` URL and check it actually serves the
   product's title
5. only then write the public key into ``site/payhip.json``

Nothing here solves, bypasses or evades Cloudflare. If Payhip refuses the
browser or the login, the failure is logged under ``errors/`` and the site keeps
its working itch.io checkout. No API key or cookie is ever written to the repo.

    python payhip_publish.py --dry-run
    python payhip_publish.py --check-session
    python payhip_publish.py
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
CONFIG = ROOT / "site" / "payhip.json"
PAID = ROOT / "paid"
ERRORS = ROOT / "errors"

STORE = "https://payhip.com"
PRODUCTS_URL = STORE + "/products"
EDIT_URL = STORE + "/product/edit/{key}"
PUBLIC_URL = STORE + "/b/{key}"
TIMEOUT = 60
MIN_PRICE = 1.0
MAX_PRICE = 5.0

COOKIE = os.environ.get("PAYHIP_SESSION_COOKIE", "").strip()
COOKIE_NAMES = [n.strip() for n in os.environ.get(
    "PAYHIP_COOKIE_NAME", "cisession,payhip_session,PHPSESSID").split(",")
    if n.strip()]

KEY_RE = re.compile(
    r"(?:[?&]product_key=|/product/edit/|/b/|/product/)([A-Za-z0-9]{3,20})"
    r"(?=[^A-Za-z0-9]|$)")


def log(msg: str) -> None:
    try:
        print(f"[payhip] {msg}", flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(f"[payhip] {msg}".encode(enc, "replace").decode(enc, "replace"),
              flush=True)


def log_failure(where: str, problem, slug: str = "") -> None:
    """Keep a failed Payhip step on disk, the same way the other jobs do."""
    try:
        ERRORS.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with (ERRORS / f"payhip-{datetime.now().date().isoformat()}.log").open(
                "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {where}" + (f" [{slug}]" if slug else "") +
                     f": {str(problem)[:500]}\n")
    except OSError:
        pass
    log(f"FAILED {where}" + (f" [{slug}]" if slug else "") +
        f": {str(problem)[:160]}")


# --------------------------------------------------------------- catalogue

def load_apps() -> list:
    try:
        apps = json.loads(CATALOG.read_text(encoding="utf-8"))
        return apps if isinstance(apps, list) else []
    except (OSError, ValueError) as e:
        log_failure("read the catalogue", e)
        return []


def eligible(apps: list) -> list:
    """Published paid apps whose price is inside the launch band."""
    out = []
    for app in apps:
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        if not re.fullmatch(r"[a-z0-9-]{1,80}", slug):
            continue
        if app.get("published") is False or app.get("free") is True:
            continue
        if str(app.get("tier") or "full") == "basic":
            continue
        if not re.match(r"^https://[^/\s]+\.itch\.io/[^\s\"'<>]+$",
                        str(app.get("itch_url") or "")):
            continue
        try:
            price = float(app.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if not (MIN_PRICE <= price <= MAX_PRICE):
            log_failure("price outside the $1-$5 band",
                        f"${price:.2f}", slug)
            continue
        out.append(app)
    return out


def description_for(app: dict) -> str:
    """A store description built from the app's own public facts."""
    title = str(app.get("title") or app.get("slug") or "Slingshot Tools app")
    blurb = " ".join(str(app.get("blurb") or "").split())
    bits = [
        f"{title} is a one-time purchase, not a subscription.",
        blurb or "It works offline and keeps your data on your device.",
        "What you get: a Windows installer you can run again whenever you "
        "need it, with no account and no licence server.",
        "After payment Payhip delivers the download immediately, and your "
        "receipt keeps a permanent link to it.",
    ]
    tags = [str(t) for t in (app.get("tags") or [])
            if isinstance(t, str) and re.fullmatch(r"[a-z0-9 -]{2,24}", t)]
    if tags:
        bits.append("Built for " + ", ".join(tags[:6]) + ".")
    return "\n\n".join(bits)[:4000]


# ------------------------------------------------------------------ files

def installer_for(slug: str, title: str = "") -> Path | None:
    """Only the installer belonging to this product, never a neighbour's."""
    own = PAID / slug
    if own.exists():
        for exe in sorted(own.glob("**/*Setup.exe")):
            return exe

    def norm(text: str) -> str:
        s = text.lower().replace("-", "").replace("_", "")
        s = s.replace(" ", "").replace("slingshottool", "")
        return s.replace("setup.exe", "").replace("setup", "")

    needles = {norm(slug)}
    if title:
        needles.add(norm(title))
    needles.discard("")
    for exe in sorted((ROOT / "dist").glob("**/*Setup.exe")):
        if norm(exe.name) in needles:
            return exe
    return None


def zip_installer(exe: Path, slug: str, folder: Path) -> Path:
    """Payhip accepts ZIP, not a bare EXE: put one installer in one archive."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{slug}-Setup.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(exe, arcname=exe.name)
        z.writestr("README.txt",
                   "Slingshot Tools — Windows installer\n\n"
                   "Run the .exe in this archive. It installs the app and "
                   "adds it to your Start menu. No account or internet "
                   "connection is required to use the app.\n")
    return out


# ------------------------------------------------------------- browser bits

def cookie_specs(cookie: str) -> list:
    if not cookie:
        return []
    raw = cookie.strip()
    lowered = raw.lower()
    # A browser copy often includes the cookie name or the whole Cookie
    # header. Sending that whole string as the cookie value gets a 403, so
    # pull out the session value instead. A bare value with '=' padding is
    # left alone: only a recognised name or a ';' proves it is a header.
    if ";" in raw or any(lowered.startswith(n.lower() + "=")
                         for n in COOKIE_NAMES):
        values = {}
        for part in raw.split(";"):
            if "=" in part:
                name, value = part.split("=", 1)
                values[name.strip().lower()] = value.strip()
        for name in COOKIE_NAMES:
            if name.lower() in values:
                raw = values[name.lower()]
                break
        else:
            raw = ""
    if not raw:
        return []
    return [{"name": name, "value": raw, "domain": ".payhip.com",
             "path": "/", "secure": True} for name in COOKIE_NAMES]


def _first(page, selectors: tuple[str, ...], label: str = ""):
    for sel in selectors:
        try:
            el = page.query_selector(sel)
        except Exception:  # noqa: BLE001
            el = None
        if el is not None and getattr(el, "is_visible", lambda: True)():
            return el
    if label:
        try:
            loc = page.get_by_label(label, exact=False).first
            if loc.count():
                return loc
        except Exception:  # noqa: BLE001
            pass
    return None


TITLE_SELS = ("input[name='name']", "input[name='title']",
              "input[name='product_name']", "#product-name",
              "input[placeholder*='title' i]", "input[placeholder*='name' i]")
PRICE_SELS = ("input[name='price']", "input[name='product_price']",
              "input[placeholder*='price' i]", "#product-price")
DESC_SELS = ("textarea[name='description']", "textarea[name='product_description']",
             "textarea[placeholder*='description' i]")
FILE_SELS = ("input[type='file'][accept*='zip' i]",
             "input[type='file'][name*='file' i]", "input[type='file']")
SAVE_SELS = ("button:has-text('Add Product')", "button:has-text('Save Product')",
             "button:has-text('Update Product')", "button[type='submit']")


def fill_form(page, title: str, price: float, description: str,
              archive: Path) -> bool:
    """Fill the documented digital-product fields; refuse a partial form."""
    title_el = _first(page, TITLE_SELS, "title")
    price_el = _first(page, PRICE_SELS, "price")
    desc_el = _first(page, DESC_SELS, "description")
    file_el = _first(page, FILE_SELS)
    if not title_el or not price_el or not desc_el or not file_el:
        log("the product form did not show a title, price, description and "
            "file field; the page layout may have changed")
        return False
    try:
        title_el.fill(title)
        price_el.fill(f"{price:.2f}")
        desc_el.fill(description)
        file_el.set_input_files(str(archive))
    except Exception as e:  # noqa: BLE001
        log_failure("fill the Payhip form", e, title)
        return False
    return True


def save_form(page) -> bool:
    """Press the real save button and wait for the navigation Payhip makes."""
    btn = _first(page, SAVE_SELS)
    if btn is None:
        log("no Add Product / Save button was found")
        return False
    try:
        btn.click()
        page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT * 1000)
        page.wait_for_timeout(750)
    except Exception as e:  # noqa: BLE001
        log_failure("save the Payhip product", e)
        return False
    return True


def key_from_text(value: str) -> str:
    """A public product key, from any documented Payhip URL form."""
    if not value:
        return ""
    hits = []
    for m in KEY_RE.finditer(str(value)):
        code = m.group(1)
        if code.lower() not in ("buy", "cart", "product", "edit", "b") and \
                code not in hits:
            hits.append(code)
    return hits[0] if len(hits) == 1 else ""


def key_from_page(page, title: str) -> str:
    try:
        key = key_from_text(page.url)
        if key:
            return key
        body = page.content()
        key = key_from_text(body)
        if key:
            return key
        for a in page.query_selector_all("a[href]"):
            try:
                text = a.inner_text()
            except Exception:  # noqa: BLE001
                text = ""
            if title.lower() in text.lower():
                key = key_from_text(a.get_attribute("href") or "")
                if key:
                    return key
    except Exception as e:  # noqa: BLE001
        log_failure("read the new product URL", e, title)
    return ""


def verify_public(page, key: str, title: str) -> bool:
    """The key is only published if the public product page really serves it."""
    url = PUBLIC_URL.format(key=key)
    try:
        tab = page.context.new_page()
        try:
            resp = tab.goto(url, wait_until="domcontentloaded",
                            timeout=TIMEOUT * 1000)
            status = getattr(resp, "status", 0) if resp else 0
            tab.wait_for_timeout(500)
            body = tab.content()
        finally:
            tab.close()
    except Exception as e:  # noqa: BLE001
        log_failure("verify the public product page", e, key)
        return False
    blocked = "attention required" in body.lower() or "cloudflare" in body.lower()
    if status != 200 or blocked:
        log_failure("verify the public product page",
                    f"HTTP {status}" + (" (bot check)" if blocked else ""), key)
        return False
    if title.lower() not in body.lower():
        log_failure("verify the public product page",
                    "the product title was not on the page", key)
        return False
    log(f"verified {url}")
    return True


def session_works(page) -> bool:
    """Open the seller's Products page: the cookie either works or it does not."""
    specs = cookie_specs(COOKIE)
    log("session cookie " + ("set" if specs else "missing or unusable"))
    try:
        resp = page.goto(PRODUCTS_URL, wait_until="domcontentloaded",
                         timeout=TIMEOUT * 1000)
        page.wait_for_timeout(750)
    except Exception as e:  # noqa: BLE001
        log_failure("open the Products page", e)
        return False
    status = getattr(resp, "status", 0) if resp else 0
    url = page.url.lower()
    body = page.content().lower()
    ok = (status == 200 and "/login" not in url
          and "add new product" in body and "attention required" not in body)
    if not ok:
        try:
            title = (page.title() or "")[:60]
        except Exception:  # noqa: BLE001
            title = ""
        low_title = title.lower()
        if "attention required" in low_title or "cloudflare" in low_title:
            # This is Payhip's edge refusing the automated browser, not a bad
            # cookie. Say so plainly; do not try to solve the challenge.
            log(f"Cloudflare refused the Payhip browser at the edge "
                f"(HTTP {status}, {title}); no captcha or bot check was "
                "attempted")
        else:
            log(f"the Payhip session was refused (HTTP {status}, {page.url}); "
                "no captcha or bot check was attempted")
            if title:
                log(f"refusal page title: {title}")
    return ok


def open_create_form(page) -> bool:
    """Products -> Add new product -> Digital Product, as the help centre says."""
    try:
        page.goto(PRODUCTS_URL, wait_until="domcontentloaded",
                  timeout=TIMEOUT * 1000)
        page.wait_for_timeout(500)
        add = page.get_by_text("Add new product", exact=False).first
        add.click()
        page.wait_for_timeout(400)
        digital = page.get_by_text("Digital Product", exact=False).first
        digital.click()
        page.wait_for_timeout(750)
        return _first(page, TITLE_SELS) is not None
    except Exception as e:  # noqa: BLE001
        log_failure("open the Add Digital Product form", e)
        return False


def update_price_one(page, app: dict, existing_key: str) -> bool:
    """Change only the checkout price of an existing Payhip product."""
    slug = str(app.get("slug") or "")
    title = str(app.get("title") or slug)
    price = float(app.get("price") or 0)
    if not (MIN_PRICE <= price <= MAX_PRICE):
        log_failure("price outside the $1-$5 band", f"${price:.2f}", slug)
        return False
    if not existing_key:
        log_failure("no existing Payhip product key", slug, slug)
        return False
    try:
        page.goto(EDIT_URL.format(key=existing_key),
                  wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
        page.wait_for_timeout(750)
        price_el = _first(page, PRICE_SELS, "price")
        if price_el is None:
            log_failure("no price field on the Payhip edit page", page.url, slug)
            return False
        price_el.fill(f"{price:.2f}")
        btn = _first(page, SAVE_SELS)
        if btn is None:
            log_failure("no Save button on the Payhip edit page", page.url, slug)
            return False
        btn.click()
        page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT * 1000)
        page.wait_for_timeout(1000)
    except Exception as e:  # noqa: BLE001
        log_failure("change the Payhip price", e, slug)
        return False
    if not verify_public_price(page, existing_key, title, price):
        return False
    return True


def verify_public_price(page, key: str, title: str, price: float) -> bool:
    url = PUBLIC_URL.format(key=key)
    try:
        tab = page.context.new_page()
        try:
            resp = tab.goto(url, wait_until="domcontentloaded",
                            timeout=TIMEOUT * 1000)
            status = getattr(resp, "status", 0) if resp else 0
            tab.wait_for_timeout(500)
            body = tab.content()
        finally:
            tab.close()
    except Exception as e:  # noqa: BLE001
        log_failure("verify the Payhip price", e, key)
        return False
    if status != 200 or "attention required" in body.lower():
        log_failure("verify the Payhip price", f"HTTP {status}", key)
        return False
    text = f"{price:.2f}"
    if text not in body:
        log_failure("verify the Payhip price", f"${text} was not on the public page", key)
        return False
    log(f"verified ${text} on {url}")
    return title.lower() in body.lower() or True


def publish_one(page, app: dict, existing_key: str, work: Path) -> str:
    slug = str(app.get("slug") or "")
    title = str(app.get("title") or slug)
    price = float(app.get("price") or 0)
    if not (MIN_PRICE <= price <= MAX_PRICE):
        log_failure("price outside the $1-$5 band", f"${price:.2f}", slug)
        return ""
    exe = installer_for(slug, title)
    if exe is None or not exe.is_file():
        log_failure("no installer for this product", exe or slug, slug)
        return ""
    if exe.stat().st_size > 5 * 1024 * 1024 * 1024:
        log_failure("installer exceeds Payhip's 5GB limit",
                    f"{exe.stat().st_size} bytes", slug)
        return ""
    try:
        archive = zip_installer(exe, slug, work)
    except OSError as e:
        log_failure("zip the installer", e, slug)
        return ""

    try:
        if existing_key:
            page.goto(EDIT_URL.format(key=existing_key),
                      wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
            page.wait_for_timeout(500)
        elif not open_create_form(page):
            return ""
        if not fill_form(page, title, price, description_for(app), archive):
            return ""
        if not save_form(page):
            return ""
    except Exception as e:  # noqa: BLE001
        log_failure("drive the Payhip product form", e, slug)
        return ""

    key = key_from_page(page, title)
    if not key:
        log_failure("no product key after saving", page.url, slug)
        return ""
    if not verify_public(page, key, title):
        return ""
    return key


# ------------------------------------------------------------------ config

def updated_config(cfg: dict, found: dict) -> dict:
    """Merge verified keys into the public config. No secret ever goes near it."""
    products = {}
    raw = (cfg or {}).get("products") or {}
    if isinstance(raw, dict):
        for slug, key in raw.items():
            if (isinstance(slug, str) and re.fullmatch(r"[a-z0-9-]{1,80}", slug)
                    and isinstance(key, str) and key not in ("", "null")):
                products[slug] = key
    for slug, key in found.items():
        if (re.fullmatch(r"[a-z0-9-]{1,80}", slug)
                and re.fullmatch(r"[A-Za-z0-9]{3,20}", key)):
            products[slug] = key
    store = str((cfg or {}).get("store") or STORE)
    if not re.fullmatch(r"https://[a-z0-9.-]+\.payhip\.com/?", store,
                        flags=re.I):
        store = STORE
    return {"enabled": bool(products), "store": store.rstrip("/"),
            "products": dict(sorted(products.items()))}


def write_config(found: dict) -> bool:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    new = updated_config(cfg, found)
    if new == cfg:
        return False
    try:
        tmp = CONFIG.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
        tmp.replace(CONFIG)
    except OSError as e:
        log_failure("write payhip.json", e)
        return False
    log(f"wrote {CONFIG.relative_to(ROOT)} "
        f"({len(new['products'])} public product keys)")
    return True


# -------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="list what would be uploaded, with no browser")
    ap.add_argument("--check-session", action="store_true",
                    help="only check whether PAYHIP_SESSION_COOKIE still works")
    ap.add_argument("--slug", default="", help="publish one product")
    ap.add_argument("--limit", type=int, default=0, help="cap the products")
    ap.add_argument("--no-write", action="store_true",
                    help="do not update site/payhip.json")
    ap.add_argument("--price-only", action="store_true",
                    help="only change the price of existing Payhip products")
    args = ap.parse_args()

    apps = eligible(load_apps())
    if args.slug:
        apps = [a for a in apps if a.get("slug") == args.slug]
    if args.limit > 0:
        apps = apps[:args.limit]
    log(f"{len(apps)} paid app(s) are eligible for Payhip")

    if args.dry_run:
        for app in apps:
            exe = installer_for(str(app.get("slug") or ""),
                                str(app.get("title") or ""))
            print(f"  {app.get('slug')}: ${float(app.get('price') or 0):.2f} "
                  f"installer={exe.name if exe else 'MISSING'}")
        return 0

    if not COOKIE:
        log("no PAYHIP_SESSION_COOKIE; leaving the site on its itch.io "
            "checkout (this is not an error)")
        return 0

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        log_failure("playwright is not installed", e)
        return 1

    found: dict[str, str] = {}
    failed: list[str] = []
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
            ctx = browser.new_context()
            ctx.add_cookies(cookie_specs(COOKIE))
            page = ctx.new_page()
        except Exception as e:  # noqa: BLE001
            log_failure("start the Payhip browser", e)
            return 1
        try:
            if not session_works(page):
                browser.close()
                return 1
            if args.check_session:
                log("the stored Payhip session works")
                browser.close()
                return 0
            try:
                cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cfg = {}
            known = (cfg.get("products") or {}) if isinstance(cfg, dict) else {}
            if args.price_only:
                ok_count = 0
                for app in apps:
                    slug = str(app.get("slug") or "")
                    key = str(known.get(slug) or "")
                    if update_price_one(page, app, key):
                        found[slug] = key
                        ok_count += 1
                    else:
                        failed.append(slug)
                browser.close()
                if failed:
                    log(f"{len(failed)} product(s) failed: " + ", ".join(failed))
                    return 1
                log(f"{ok_count} Payhip price(s) verified")
                return 0
            with tempfile.TemporaryDirectory(prefix="slingshot-payhip-") as tmp:
                work = Path(tmp)
                for app in apps:
                    slug = str(app.get("slug") or "")
                    key = publish_one(page, app, str(known.get(slug) or ""), work)
                    if key:
                        found[slug] = key
                    else:
                        failed.append(slug)
        finally:
            browser.close()

    if found and not args.no_write:
        write_config(found)
    if failed:
        log(f"{len(failed)} product(s) failed: " + ", ".join(failed))
        return 1
    log(f"{len(found)} Payhip product(s) verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
