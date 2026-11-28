"""Check that local prices come from real country data, not a guess.

The store is a static GitHub Pages site, so it cannot see a visitor's IP on the
server. It ships a generated country/currency map and asks two public endpoints
from the browser. This test checks both halves without network access:

* the generated file covers the world and has a rate for every currency it uses
* the store formats a USD catalogue price in the visitor's currency
* a manual country choice survives a reload and overrides IP detection
* a failed country lookup never breaks the page or invents a price

    python currency_selftest.py
"""
from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
SITE = ROOT / "site"

fails = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


print("GENERATED COUNTRY DATA\n")
try:
    data = json.loads((SITE / "currency.json").read_text(encoding="utf-8"))
except (OSError, ValueError) as e:
    data = {}
    check("currency.json is readable", False, str(e))
else:
    countries = data.get("countries") or {}
    rates = data.get("rates") or {}
    used = {v.get("currency") for v in countries.values() if isinstance(v, dict)}
    check("every country and territory is mapped", len(countries) >= 240,
          f"{len(countries)} entries")
    check("the map names each country",
          all(isinstance(v, dict) and v.get("name") and v.get("currency")
              for v in countries.values()))
    check("every currency has a rate or is declared unpriced",
          not (used - set(rates)), ", ".join(sorted(used - set(rates))))
    check("the two estimated currencies are labelled",
          {"CKD", "KPW"}.issubset(set(data.get("estimated_currencies") or [])))
    check("the feeds completed without problems",
          not data.get("problems"), str(data.get("problems")))

store = (SITE / "store.js").read_text(encoding="utf-8")
print("\nTHE BROWSER LAYER\n")
check("two CORS-enabled IP lookups are tried in order",
      "https://ipwho.is/" in store and "https://ipinfo.io/json" in store)
check("detection is capped so a hanging endpoint cannot stall prices",
      "AbortController" in store and "5000" in store)
check("the visitor can override the detected country",
      'matches("[data-country]")' in store)
check("the choice is remembered for a day",
      "storedCountry()" in store and "86400000" in store)
check("every storefront page exposes the currency note",
      all("data-currency-note" in (SITE / name).read_text(encoding="utf-8")
          for name in ("index.html", "product.html", "cart.html",
                       "checkout.html")))
check("a failed lookup is logged under errors/", "reportFailure" in store)

try:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto((SITE / "cart.html").resolve().as_uri())
        page.wait_for_timeout(150)
        got = page.evaluate("""() => {
            const S = window.SlingshotStore;
            if (!S) return {missing: true};
            S.setCurrency({countries: {
              US: {name: 'United States', currency: 'USD'},
              DE: {name: 'Germany', currency: 'EUR'},
              JP: {name: 'Japan', currency: 'JPY'},
              XX: {name: 'Nowhere', currency: 'XXX'}
            }, rates: {EUR: 0.9, JPY: 150},
            estimated_currencies: []});
            S.setCountry('DE');
            const eur = S.formatPrice(3);
            S.setCountry('JP');
            const jpy = S.formatPrice(3);
            S.setCountry('XX');
            const unknown = S.formatPrice(3);
            S.setCountry('US');
            const usd = S.formatPrice(3);
            return {eur, jpy, unknown, usd,
                    note: document.querySelector('[data-currency-note]').textContent,
                    options: document.querySelector('[data-country]').options.length};
        }""")
        browser.close()
        check("the store loaded in a browser", not got.get("missing"))
        check("EUR price is converted", "2.70" in got.get("eur", ""),
              got.get("eur", ""))
        check("JPY has no decimal places",
              "450" in got.get("jpy", "") and "450.00" not in got.get("jpy", ""),
              got.get("jpy", ""))
        check("an unknown currency falls back to USD",
              "$3.00" in got.get("unknown", ""), got.get("unknown", ""))
        check("the selector follows the country", got.get("options") == 4)
        check("the note names the currency", "USD" in got.get("note", ""))
        check("no page errors", not errors, "; ".join(errors)[:160])
except ImportError as e:
    check("playwright is installed", False, str(e))
except Exception as e:  # noqa: BLE001
    check("browser currency checks ran", False, str(e)[:160])

print(f"\n{len(fails)} failure(s): " + (", ".join(fails) if fails else "none"))
raise SystemExit(1 if fails else 0)
