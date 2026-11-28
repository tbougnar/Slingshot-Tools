"""Build the country-to-currency data the storefront needs.

The site is static, so it cannot ask a server where a visitor is. Instead it
ships one small JSON file with:

* every country and territory, mapped to its currency (250 entries),
* USD exchange rates for as many of those currencies as the rate provider has.

The browser detects the country from the visitor's IP, then formats the
catalogue's USD prices with that currency. Detection and rates are best-effort:
a failed lookup leaves prices in USD rather than showing a wrong number.

    python currency.py

Failures are persisted under errors/ so a broken feed cannot pass quietly.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
OUT = SITE / "currency.json"
ERRORS = ROOT / "errors"

COUNTRIES_URL = ("https://raw.githubusercontent.com/mledoze/countries/"
                 "master/countries.json")
RATES_URL = "https://open.er-api.com/v6/latest/USD"
UA = "Slingshot-Tools-currency/1.0 (+https://github.com/tbougnar/Slingshot-Tools)"
TIMEOUT = 30

# The rate feed covers 166 currencies. These two territories are the exceptions:
# Cook Islands dollars circulate at par with the New Zealand dollar, and the
# North Korean won has no free market feed. The won is deliberately shown as an
# estimate so nobody mistakes it for a live quote.
FALLBACK_PROXY = {"CKD": "NZD"}
FALLBACK_FIXED = {"KPW": 900.0}


def log(msg: str) -> None:
    print(f"[currency] {msg}", flush=True)


def log_failure(where: str, problem) -> None:
    """Keep a failed feed on disk, the same way shots/pricing record theirs."""
    try:
        ERRORS.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with (ERRORS / f"currency-{datetime.now().date().isoformat()}.log").open(
                "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {where}: {str(problem)[:500]}\n")
    except OSError:
        pass
    log(f"FAILED {where}: {str(problem)[:160]}")


def fetch(url: str) -> object:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def countries() -> dict:
    """cca2 -> name and primary currency, for the whole world."""
    raw = fetch(COUNTRIES_URL)
    if not isinstance(raw, list):
        raise ValueError("the country feed is not a list")
    out = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("cca2") or "").upper()
        if len(code) != 2:
            continue
        name = str((entry.get("name") or {}).get("common") or code)
        cur = entry.get("currencies") or {}
        codes = [str(c).upper() for c in cur if isinstance(c, str) and len(c) == 3]
        if not codes:
            # A handful of territories have no currency of their own; they use
            # a neighbour's. Keeping them in the map means the selector really
            # covers every country rather than silently dropping exceptions.
            codes = ["USD"]
        out[code] = {"name": name, "currency": codes[0],
                     "currencies": codes}
    if len(out) < 240:
        raise ValueError(f"only {len(out)} countries in the feed")
    return out


def rates() -> tuple[dict, str, list]:
    """USD-based rates, the provider's stamp, and estimated currency codes."""
    raw = fetch(RATES_URL)
    if not isinstance(raw, dict) or raw.get("result") != "success":
        raise ValueError(str(raw.get("error-type") if isinstance(raw, dict)
                             else raw))
    body = raw.get("rates") or {}
    out = {}
    for code, rate in body.items():
        try:
            value = float(rate)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out[str(code).upper()] = value
    out["USD"] = 1.0
    estimated = []
    for code, base in FALLBACK_PROXY.items():
        if code not in out and base in out:
            out[code] = out[base]
            estimated.append(code)
    for code, value in FALLBACK_FIXED.items():
        if code not in out:
            out[code] = value
            estimated.append(code)
    if len(out) < 100:
        raise ValueError(f"only {len(out)} rates in the feed")
    return out, str(raw.get("time_last_update_utc") or ""), sorted(estimated)


def build() -> dict:
    mapped, rate_map = {}, {}
    stamp, estimated = "", []
    problems = []
    try:
        mapped = countries()
        log(f"mapped {len(mapped)} countries")
    except Exception as e:  # noqa: BLE001
        log_failure("country feed", e)
        problems.append("countries")
    try:
        rate_map, stamp, estimated = rates()
        log(f"loaded {len(rate_map)} USD rates")
    except Exception as e:  # noqa: BLE001
        log_failure("rate feed", e)
        problems.append("rates")

    missing = sorted({v["currency"] for v in mapped.values()}
                     - set(rate_map)) if mapped else []
    if missing:
        # The site shows USD for a currency it cannot price. Recording the list
        # makes that visible instead of quietly advertising a wrong number.
        log(f"no live rate for {len(missing)} currencies: "
            + ", ".join(missing[:12]))

    return {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": COUNTRIES_URL,
        "rate_source": RATES_URL,
        "rate_updated": stamp,
        "countries": mapped,
        "rates": rate_map,
        "estimated_currencies": estimated,
        "unpriced_currencies": missing,
        "problems": problems,
    }


def main() -> int:
    data = build()
    if data["problems"] and OUT.exists():
        # A deploy must never replace yesterday's complete map with today's
        # half-empty one because a feed was down. Keep the last known good
        # file and let the failure log say why.
        log("kept the previous currency.json because a feed failed")
        return 1
    try:
        SITE.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    except OSError as e:
        log_failure("write currency.json", e)
        return 1
    log(f"wrote {OUT.relative_to(ROOT)}")
    return 0 if not data["problems"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
