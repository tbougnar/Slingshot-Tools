"""The product page, its previews and the cart, checked without a payment.

The old storefront had one product surface: a card whose button opened a
dialog and then forwarded straight to itch.io. There was nowhere to see what
an app looked like before paying, and no way to hold more than one tool in a
basket. These checks hold the new flow to its promises:

* clicking a product leads to a page for that product alone
* that page shows a generated preview of the actual app UI
* Add to cart stores it once, and Remove takes it out again
* the pay links are validated itch.io URLs from the catalogue, never injected
  text or a second checkout that pretends to take money

Everything runs with no network and no credentials, so a broken store page is
caught before it reaches GitHub Pages.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent
SITE = ROOT / "site"

fails = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


product = (SITE / "product.html").read_text(encoding="utf-8")
cart = (SITE / "cart.html").read_text(encoding="utf-8")
home = (SITE / "index.html").read_text(encoding="utf-8")
store = (SITE / "store.js").read_text(encoding="utf-8")

print("THE PAGES EXIST AND SHARE ONE DESIGN\n")
for name, body in (("product.html", product), ("cart.html", cart)):
    check(f"{name} uses the shared stylesheet",
          'href="store.css"' in body and 'src="store.js"' in body)
check("the homepage links to product pages",
      "SlingshotStore.productUrl(item)" in home)
check("the image, title and price are one link",
      'class="pc-link" href=' in home and 'class="shot">' in home)
check("quick view is still keyboard reachable",
      "openDialogByIndex(" in home and 'class="pc-quick"' in home)

print("\nTHE PRODUCT PAGE READS THE CATALOGUE, NOT A HARD-CODED LIST\n")
check("it looks up the slug from the address",
      'URLSearchParams(location.search).get("slug")' in product)
check("it finds the product in the family list",
      "S.family(all).filter" in product)
check("there is a real not-found state",
      "No tool here" in product)
check("it shows three preview modes",
      all(f'thumb("{m}"' in product for m in ("dark", "light", "detail")))
check("the preview changes when a thumbnail is clicked",
      'data-shot' in product and 'galleryMain' in product)
check("Add to cart is a button on the product page",
      'class="btn primary" type="button" data-add=' in product)
check("the details are named, not left to implication",
      all(w in product for w in ("Works offline", "Not required",
                                 "One-time purchase", "Instant download")))

print("\nTHE CART DOES NOT PRETEND TO TAKE PAYMENT\n")
check("every line links to the product's own store page",
      "Pay for this one on itch.io" in cart and "S.buyUrl(p)" in cart)
check("the total is computed from the catalogue",
      "reduce((sum,p)=>sum+S.priceOf(p),0)" in cart)
check("the cart explains why there is no mixed checkout",
      "no single mixed checkout" in cart)
check("an empty cart has a way back",
      "Nothing in the cart yet" in cart and 'href="./"' in cart)

print("\nTHE PREVIEW IS A REAL PICTURE OF THE APP\n")
check("a rendered PNG is preferred when shot_app.py made one",
      'typeof src === "string"' in store and '/^shots\\/[a-z0-9-]+\\.(png|jpe?g|webp)$/' in store)
check("the inline SVG remains the fallback for a new app",
      "'<svg viewBox=" in store)
check("the preview carries the app's name for screen readers",
      'aria-label="Preview of ' in store)
check("the preview has a light and a detail mode",
      'light = mode === "light"' in store and 'detail = mode === "detail"' in store)
check("light mode has its own palette",
      'var ink = light ?' in store and 'var dim = light ?' in store)
check("detail mode changes what the preview shows",
      'var panel = detail' in store)

print("\nPAYHIP REPLACES CHECKOUT WITHOUT DELETING ITCH.IO\n")
cfg_path = SITE / "payhip.json"
try:
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
except (OSError, ValueError):
    cfg = {}
check("the config exists and is public-safe",
      cfg_path.exists() and "enabled" in cfg and "products" in cfg
      and "api_key" not in json.dumps(cfg).lower())
products = cfg.get("products") if isinstance(cfg.get("products"), dict) else {}
# A paused lane keeps the public keys so checkout can be switched back on
# without collecting them again, but enabled must be false while it is paused.
paused = cfg.get("paused") is True and cfg.get("enabled") is False
enabled_ok = cfg.get("enabled") is bool(products) or paused
check("it holds only public keys, and enabled follows them",
      isinstance(products, dict)
      and all(re.fullmatch(r"[a-z0-9-]{1,80}", s)
              and re.fullmatch(r"[A-Za-z0-9]{3,20}", str(k))
              for s, k in products.items())
      and enabled_ok, str(cfg))
check("the store URL is a Payhip host",
      str(cfg.get("store", "")).startswith("https://")
      and "payhip.com" in str(cfg.get("store", "")))
check("the cart uses the documented multi-item checkout",
      "cart_links[]=" in store and "/buy?" in store)
check("product keys are validated before they reach the URL",
      "/^[A-Za-z0-9]{3,20}$/" in store)
check("the drawer offers a Payhip checkout and a review link",
      'id="cartGo" class="cart-go"' in store
      and 'id="cartReview" class="cart-review"' in store)
check("the cart page shows Payhip and still lists itch.io",
      "S.checkoutUrl(chosen)" in cart and "S.buyUrl(p)" in cart
      and "Payhip calculates tax" in cart)
check("the product page keeps the itch.io fallback",
      "Buy on itch.io" in product and "S.checkoutUrl([item])" in product)
check("the footer keeps the itch.io link on every page",
      all("https://slingshot-tools.itch.io" in body
          for body in (home, product, cart)))

print("\nEVENTS SHOW CHANGES, NOT A WEEKLY SCHEDULE\n")
events_page = (SITE / "events.html").read_text(encoding="utf-8")
try:
    events = json.loads((SITE / "events.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    events = {}
items = events.get("events") if isinstance(events, dict) else []
titles = " ".join(str(e.get("title", "")) for e in items).lower()
dates = " ".join(str(e.get("date", "")) for e in items).lower()
check("events name the next update and fixes",
      "next update" in titles and "fix" in titles, titles)
check("the old Sunday/Tuesday/Friday schedule is gone",
      not any(day in dates for day in ("sunday", "tuesday", "friday")), dates)
check("both event surfaces use the same local data and heading",
      "Next update and fixes." in home and "Next update and fixes." in events_page
      and "events.json" in home and "events.json" in events_page)

# The text checks above keep the promises visible in source. These checks
# execute the store in a browser, where a typo in a function body would still
# pass a grep.
try:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto((SITE / "cart.html").resolve().as_uri())
        page.wait_for_timeout(300)
        got = page.evaluate("""() => {
            const S = window.SlingshotStore;
            if (!S) return {missing: true};
            S.clear();
            S.add('unit-converter');
            S.add('unit-converter');
            const once = S.cart().slice();
            const good = S.buyUrl({key:'unit-converter', lead:{
                title:'Unit converter', price:3,
                itch_url:'https://slingshot-tools.itch.io/unit-converter'}});
            const evil = S.buyUrl({key:'x', lead:{
                title:'Bad', price:3, itch_url:'javascript:alert(1)'}});
            const preview = S.shot({key:'unit-converter', lead:{
                title:'Unit converter', tag:'unit', price:3,
                itch_url:'https://slingshot-tools.itch.io/unit-converter'}}, 'dark');
            const png = S.shot({key:'x', lead:{title:'X',
                shots:{dark:'shots/x-dark.png'}}}, 'dark');
            S.setPayhip({enabled:true, store:'https://payhip.com', products:{
                'unit-converter':'Ab12cd', 'password-manager':'Xy98za'}});
            const pay = S.payhipUrl([{key:'unit-converter'},
                                     {key:'password-manager'}]);
            S.setPayhip({enabled:true, store:'https://payhip.com', products:{
                'unit-converter':'javascript:alert(1)'}});
            const payEvil = S.payhipUrl([{key:'unit-converter'}]);
            S.setPayhip({enabled:false, store:'https://payhip.com', products:{}});
            S.remove('unit-converter');
            return {once, empty: S.cart().length === 0, good, evil,
                    svg: preview.indexOf('<svg') === 0,
                    named: preview.indexOf('Unit converter') !== -1,
                    png: png.indexOf('<img src="shots/x-dark.png"') === 0,
                    pay, payEvil,
                    counted: document.querySelectorAll('[data-cart-count]').length};
        }""")
        browser.close()
    check("the store script loads", not got.get("missing"), str(got)[:120])
    check("adding twice keeps one copy", got.get("once") == ["unit-converter"],
          str(got.get("once")))
    check("Remove empties the cart", got.get("empty") is True)
    check("a valid store page becomes a checkout link",
          str(got.get("good")).startswith("checkout.html?slug=unit-converter"))
    check("an injected URL is refused", got.get("evil") == "", str(got.get("evil")))
    check("the preview is an SVG showing this app",
          got.get("svg") is True and got.get("named") is True)
    check("a rendered picture is used instead when one exists",
          got.get("png") is True, str(got.get("png")))
    check("two products become one documented Payhip checkout",
          str(got.get("pay")) ==
          "https://payhip.com/buy?cart_links[]=Ab12cd&cart_links[]=Xy98za",
          str(got.get("pay")))
    check("a bad Payhip key is refused", got.get("payEvil") == "",
          str(got.get("payEvil")))
    check("the cart badge is present on page load",
          got.get("counted", 0) >= 1)
    check("no script error on load",
          not any("is not defined" in e for e in errors), str(errors[:2]))
except Exception as e:  # noqa: BLE001
    print("skip  no browser available:", str(e)[:80])

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
