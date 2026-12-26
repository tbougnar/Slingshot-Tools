"""Post the Short's link to Discord, or say plainly that nothing went up.

Announcements run on success and on failure, because a silent pipeline is
indistinguishable from a working one. The message names which step stopped.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import discord_post as dp

ROOT = Path(__file__).resolve().parent


def log(m: str) -> None:
    print(f"[announce] {m}", flush=True)


def read(name: str) -> dict | None:
    p = ROOT / "data" / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def main() -> int:
    # A dry run renders a preview and must never post anything publicly. The
    # workflow runs this step with if: always(), so without this guard a
    # default (dry) run announced "Short not published" to #announcements.
    # data/dry_run.json is written by the workflow before the render steps.
    recorded = read("dry_run.json")
    dry = bool((recorded or {}).get("dry")) if isinstance(recorded, dict) else False
    if (os.environ.get("DRY_RUN", "") or "").strip().lower() in ("1", "true",
                                                                 "yes"):
        dry = True
    if dry:
        log("dry run: nothing was published, so nothing is announced")
        return 0

    script = read("shorts_script.json")
    if not script:
        log("no script, so there is nothing to announce")
        return 0

    done = read("shorts_published.json")
    video = read("shorts_video.json")

    name = script.get("name") or "A new tool"
    price = script.get("price") or ""
    secs = (video or {}).get("seconds")
    import links

    if done and done.get("id"):
        fields = [
            {"name": "Price", "value": str(price), "inline": True},
            {"name": "Length", "value": f"{secs:.0f}s", "inline": True}
            if secs else {"name": "Length", "value": "?", "inline": True},
            {"name": "Watch", "value": f"[YouTube]({done.get('url')})",
             "inline": True},
        ]
        # every platform in the announcement, so one post is a whole map
        where = "\n".join(
            f"[{c['label']}]({c['url']})" for c in links.all_links()
            if c["key"] in ("website", "itch", "youtube", "discord"))
        payload = dp.embed_message({
            "title": f"New Short: {name}",
            "url": done.get("url", ""),
            "description": (script.get("blurb") or "")[:700] + "\n\n" + where,
            "fields": fields,
            "color": 0xD6582E,
            "footer": {"text": "slingshot.tools"},
        })
        ok = dp.post("announcements", payload)
        log("announced" if ok else "the announcement did not send")
        return 0

    # nothing published: say what stage it reached, so the failure is legible
    stage = "rendered" if video else "no video"
    payload = dp.embed_message({
        "title": f"Short not published: {name}",
        "description": f"{stage}. The pipeline will not retry on its own.\n"
                       f"Run **Shorts — publish the Short** by hand to "
                       f"try again.",
        "color": 0x9B3A2E,
        "footer": {"text": "slingshot.tools"},
    })
    dp.post("announcements", payload)
    log(f"announced that the run stopped at: {stage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())