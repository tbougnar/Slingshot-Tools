"""Announce a newly published Slingshot Tool in Discord.

Runs after the Windows installer publishes the paid edition, so the message
only goes out once the product is genuinely buyable. Posts a rich embed to a
Discord channel webhook.

The webhook is optional: with no DISCORD_WEBHOOK_URL configured this exits
cleanly and the publish pipeline carries on untouched.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import discord_data as dd

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PUBLISHED = ROOT / "data" / "published.json"
SENT = ROOT / "data" / "discord_sent.json"

import discord_data as dd
import discord_post as dp

SITE_URL = dd.SITE_URL

BRAND = 0xC1272D
OK = 0x2ECC71


def log(msg: str) -> None:
    dp.log(msg)


def _load(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _sent() -> set:
    data = _load(SENT, {})
    return set(data if isinstance(data, dict) else [])


def _remember(slug: str) -> None:
    data = _load(SENT, {})
    if not isinstance(data, dict):
        data = {}
    data[slug] = True
    SENT.parent.mkdir(parents=True, exist_ok=True)
    SENT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _product(slug: str) -> dict | None:
    """Collect the full and basic catalog entries for one product family."""
    catalog = _load(CATALOG, [])
    if not isinstance(catalog, list):
        return None
    family = [a for a in catalog
              if (a.get("base_slug") or a.get("slug")) == slug]
    if not family:
        return None
    full = next((a for a in family if a.get("tier") == "full"), None)
    basic = next((a for a in family if a.get("tier") == "basic"), None)
    return {"full": full, "basic": basic,
            "title": (full or basic).get("title", slug),
            "price": (full or {}).get("price", 0.0)}


def build_embed(prod: dict) -> dict:
    """Render the product as a Discord embed."""
    full = prod.get("full") or {}
    basic = prod.get("basic") or {}
    title = prod["title"]
    price = float(prod.get("price") or 0)

    fields = []
    if basic.get("url"):
        fields.append({
            "name": "Free edition",
            "value": f"[Download free]({basic['url']}) - $0",
            "inline": True,
        })
    if full.get("price") is not None and price > 0:
        fields.append({
            "name": "Full edition",
            "value": f"**${price:.2f}** - Windows installer",
            "inline": True,
        })
    if basic.get("url"):
        fields.append({
            "name": "Browse",
            "value": f"[All tools]({SITE_URL}/)",
            "inline": True,
        })

    tags = full.get("tags") or basic.get("tags") or []
    footer = "Slingshot Tools" + ("  |  " + " / ".join(tags[:3]) if tags else "")
    blurb = full.get("blurb") or basic.get("blurb") or ""

    embed = {
        "title": f"New tool: {title}",
        "description": blurb or "A new free tool is live.",
        "url": f"{SITE_URL}/",
        "color": OK,
        "fields": fields,
        "footer": {"text": footer},
    }
    # Discord rejects a null timestamp, so only send a real one
    if full.get("date"):
        embed["timestamp"] = full["date"]
    return dp.embed_message(embed)


def main() -> int:
    # --dry-run prints the payload instead of posting it, so the message can
    # be checked before a webhook is connected.
    explicit = next((a for a in sys.argv[1:] if not a.startswith("-")), "").strip()
    if "--dry-run" in sys.argv:
        if explicit:
            slug = explicit.lower()
        else:
            stage = _load(PUBLISHED, {})
            slug = stage.get("slug") if isinstance(stage, dict) else ""
        slug = str(slug or "").strip() or dd.latest_slug()
        if not slug:
            print("[discord] no published product to preview")
            return 0
        prod = _product(slug)
        if not prod:
            print(f"[discord] {slug} is not in the catalog")
            return 1
        print(json.dumps(build_embed(prod), indent=2, ensure_ascii=False))
        return 0

    if not dp.available():
        log(f"nothing configured ({dp.describe()}) - nothing to do")
        return 0

    # An explicit slug wins: it lets a recovered or re-announced release name
    # the product without relying on a stage file that was never committed.
    if explicit:
        slug = explicit.lower()
    else:
        stage = _load(PUBLISHED, {})
        slug = stage.get("slug") if isinstance(stage, dict) else ""
    slug = str(slug or "").strip()
    if not slug:
        slug = dd.latest_slug()
    if not slug:
        log("no published product to announce")
        return 0

    if slug in _sent():
        log(f"{slug} was already announced - skipping")
        return 0

    prod = _product(slug)
    if not prod:
        log(f"{slug} is not in the catalog - skipping")
        return 0

    if (prod.get("full") or {}).get("published") is not True:
        # never advertise a paid edition that is not actually on sale
        log(f"{slug} paid tier is not live yet - not announcing")
        return 0

    # The local sent marker is gitignored, so a fresh CI runner has no memory
    # of earlier runs. Ask the channel itself before posting: a retry must not
    # announce the same product twice.
    if dp.find_message("announcements", prod["title"]):
        _remember(slug)
        log(f"{prod['title']} is already in #announcements - skipping")
        return 0

    if dp.post("announcements", build_embed(prod)):
        _remember(slug)
        log(f"announced {slug} ({prod['title']})")
        return 0
    log("announcement failed - will retry next run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
