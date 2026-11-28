"""Price a new tool from how much attention it already has.

Two tools can cost the same to build and be worth very different amounts. A
renamer with a hundred Discord votes and an itch page people keep visiting is
not the same proposition as a tool nobody has heard of. This module turns the
signals we already record (sales, itch views, poll votes) into a price inside
the $1-$5 band, with the model making the final call when one is configured.

The rule-based fallback is deliberate: a pricing decision must still be safe
on a fresh runner, with no key, and must never stall a build waiting for a
model. Every decision returns its reason so data/price_log.json can explain it.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
VOTES = ROOT / "site" / "votes.json"
ERRORS = ROOT / "errors"


def log_failure(where: str, problem) -> None:
    """A model hiccup must leave a trace even though the price falls back."""
    try:
        ERRORS.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with (ERRORS / f"pricing-{date.today().isoformat()}.log").open(
                "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {where}: {str(problem)[:500]}\n")
    except OSError:
        pass

FLOOR = float((os.environ.get("PRICE_FLOOR") or "").strip() or "1.00")
CEILING = float((os.environ.get("PRICE_CEILING") or "").strip() or "5.00")
# Charm prices in the allowed band. The buyer sees $2.99, not $3.00 exactly;
# the ceiling is still $5.00 and nothing here can go below $1.00.
STEPS = [1.49, 1.99, 2.49, 2.99, 3.49, 3.99, 4.49, 4.99]

SYSTEM = (
    "You set the launch price of small Windows tools. The seller has a hard "
    "rule: every paid app costs between $1.00 and $5.00, never free, never "
    "more. You are given real demand signals from itch.io and Discord. A "
    "quiet tool with no attention should be cheap enough to try; a tool with "
    "strong votes, views and sales can carry a higher price. Reply with ONLY "
    'JSON: {"price": 2.99, "reason": "one short sentence"}. The price must be '
    "one of the allowed values and must be a number, not a string."
)


def clamp(price: float) -> float:
    return max(FLOOR, min(CEILING, round(float(price), 2)))


def load(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return value


def _words(value) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def votes_for(slug: str, tag: str = "", title: str = "",
              doc=None) -> tuple[int, int]:
    """Votes for this product, plus all votes in the active poll.

    Discord ballots are mirrored into site/votes.json. Option labels are human
    phrases ("batch file renamer"), so a word overlap is safer than looking
    for an exact slug: "password manager" must match password-manager.
    """
    doc = doc if doc is not None else load(VOTES, {})
    poll = (doc or {}).get("poll") if isinstance(doc, dict) else None
    options = (poll or {}).get("options") or []
    if not isinstance(options, list):
        return 0, 0
    needle = _words(slug) | _words(tag) | _words(title)
    needle.discard("tool")
    mine = 0
    total = 0
    for opt in options:
        if not isinstance(opt, dict):
            continue
        n = int(opt.get("votes") or 0)
        total += n
        label = _words(opt.get("label"))
        if needle and label & needle:
            mine += n
    return mine, total


def signals(slug: str, tag: str = "", title: str = "",
            prices=None, votes_doc=None) -> dict:
    """The numbers a price decision is allowed to see."""
    prices = prices if prices is not None else load(DATA / "prices.json", {})
    entry = (prices or {}).get(slug, {}) if isinstance(prices, dict) else {}
    entry = entry if isinstance(entry, dict) else {}
    sales = int(entry.get("sales") or 0)
    views = int(entry.get("views") or 0)
    mine, total = votes_for(slug, tag, title, votes_doc)
    # Sales are worth much more than a view; a vote is a stated intention to
    # use the tool, so it counts for more than a passive page view.
    score = sales * 12 + mine * 4 + math.sqrt(views) * 2
    if score >= 30 or sales >= 5:
        band = "popular"
    elif score >= 8:
        band = "steady"
    else:
        band = "quiet"
    return {"slug": slug, "sales": sales, "views": views,
            "votes": mine, "total_votes": total,
            "score": round(score, 2), "band": band}


def fallback_price(sig: dict) -> tuple[float, str]:
    """A safe, explainable price when no model is available."""
    if sig["band"] == "popular":
        return 4.99, (f"popular tool: {sig['sales']} sale(s), "
                      f"{sig['views']} view(s), {sig['votes']} vote(s)")
    if sig["band"] == "steady":
        return 3.49, (f"some demand: {sig['sales']} sale(s), "
                      f"{sig['views']} view(s), {sig['votes']} vote(s)")
    if sig["votes"] or sig["views"]:
        return 2.49, (f"low demand: {sig['views']} view(s), "
                      f"{sig['votes']} vote(s) - cheap enough to try")
    return 1.99, "no demand recorded yet - launch at a low try-it price"


def choose_price(slug: str, tag: str = "", title: str = "", blurb: str = "",
                 prices=None, votes_doc=None) -> dict:
    """Return price, reason, source and the signals behind the decision."""
    sig = signals(slug, tag, title, prices, votes_doc)
    price, why = fallback_price(sig)
    result = {"price": price, "reason": why, "source": "rule", "signals": sig}

    try:
        import providers
        if not providers.configured():
            return result
        user = json.dumps({"title": title or slug, "tag": tag,
                           "blurb": blurb[:300], "allowed_prices": STEPS,
                           "signals": sig}, ensure_ascii=False)
        raw = providers.chat(providers.best_model("chat"), SYSTEM, user,
                             0.2, 300, role="chat")
        m = re.search(r"\{[\s\S]*\}", raw or "")
        if not m:
            log_failure("model answered without JSON", (raw or "")[:300])
            return result
        parsed = json.loads(m.group())
        got = float(parsed.get("price"))
        # The model may not invent a price or leave the band. Rounding to a
        # step keeps the catalogue tidy and makes the price repeatable.
        if got < FLOOR or got > CEILING:
            log_failure("model left the $1-$5 band", got)
            return result
        chosen = min(STEPS, key=lambda s: abs(s - got))
        reason = str(parsed.get("reason") or "").strip()[:200]
        if not reason:
            reason = f"model priced demand as {sig['band']}"
        result.update(price=clamp(chosen), reason=reason, source="ai")
    except Exception as e:  # noqa: BLE001 - no key, bad JSON or a dead model is safe
        log_failure("price advisor", e)
    return result
