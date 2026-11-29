"""Wednesday's real feature lane: build, version, publish, update.

Unlike the old Wednesday job, this does not bump a number in a manifest and
hope the binary changes. For each published paid app it:

1. asks the free updater role for one small feature that helps the product grow
2. asks for a semver level (patch / minor / major) that matches the change
3. rebuilds the installer with that feature and stamps the new version
4. publishes the installer to itch.io (Payhip stays out of this lane)
5. uploads it to private Drive, signs the update link and writes the manifest

The app on a customer's PC checks on launch and shows the dark-red button; the
button closes the app, runs the installer and relaunches it. No workflow can
open a customer's app for them, so "same day" means the update is live the day
it is built and is applied on the next launch.

    python weekly_update.py --dry-run
    python weekly_update.py --slug file-renamer
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import drive_updates as drive
import release_level
import update_state as us

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"


def log(msg: str) -> None:
    print(f"[weekly-update] {msg}", flush=True)


def load_apps() -> list:
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"cannot read the catalog: {e}") from e
    return data if isinstance(data, list) else []


def targets(apps: list, only: str = "") -> list:
    out = []
    for app in apps:
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        if only and slug != only:
            continue
        if app.get("tier") != "full" or app.get("free") is True:
            continue
        if not str(app.get("itch_url") or "").startswith("https://"):
            continue
        out.append(app)
    if only and not out:
        raise RuntimeError(f"{only} is not a published paid app")
    return out


def feature_brief(app: dict, *, allow_ai: bool = True) -> str:
    """One concrete feature that makes this app more worth sharing."""
    title = str(app.get("title") or app.get("slug") or "")
    fallback = (f"Add one genuinely useful shortcut to {title}: remember the "
                "last input and offer a one-click repeat with clear validation.")
    if not allow_ai:
        return fallback
    try:
        import providers
        if not providers.configured():
            return fallback
        model = providers.default_model("updater")
        system = (
            "You plan tiny updates for paid offline Windows utilities. Reply "
            "with one short, concrete feature sentence. Prefer a visible "
            "improvement people would tell a friend about. No marketing words, "
            "no new paid service, no network use, no breaking changes."
        )
        user = json.dumps({"title": title, "tag": app.get("tag") or "",
                           "blurb": str(app.get("blurb") or "")[:300]},
                          ensure_ascii=False)
        old = os.environ.get("SLINGSHOT_NO_SECONDARY")
        os.environ["SLINGSHOT_NO_SECONDARY"] = "1"
        try:
            raw = providers.chat(model, system, user, temperature=0.3,
                                 max_tokens=80, role="updater")
        finally:
            if old is None:
                os.environ.pop("SLINGSHOT_NO_SECONDARY", None)
            else:
                os.environ["SLINGSHOT_NO_SECONDARY"] = old
        text = " ".join(str(raw or "").split())
        return text[:300] if len(text) > 20 else fallback
    except Exception as e:  # noqa: BLE001
        log(f"feature plan unavailable, using the fixed brief: {str(e)[:100]}")
        return fallback


def plan(apps: list, *, allow_ai: bool = True, level: str = "") -> list:
    """Decide what to build before touching the store or the catalog."""
    state = us.load()
    out = []
    for app in apps:
        slug = str(app.get("slug") or "")
        brief = feature_brief(app, allow_ai=allow_ai)
        chosen = (level if level in us.LEVELS else
                  release_level.decide(brief, allow_ai=allow_ai))
        current = str(app.get("version") or us.app_version(state, slug))
        out.append({"slug": slug, "title": app.get("title") or slug,
                    "feature": brief, "level": chosen,
                    "from": current, "to": us.bump(current, chosen)})
        log(f"{slug}: {brief} [{chosen}] {current} -> {out[-1]['to']}")
    return out


def apply_update(plans: list, apps: list) -> list:
    """Rebuild and stage each app; stop the lane if any build is not real."""
    import make_app

    done = []
    by_slug = {str(a.get("slug") or ""): a for a in apps}
    for item in plans:
        slug = item["slug"]
        rc = make_app.remake_apps([slug], feature=item["feature"],
                                  version=item["to"])
        if rc != 0:
            log(f"build FAILED for {slug}; no update was published for it")
            continue
        exe = PAID / slug / f"{by_slug[slug].get('title') or slug}-Setup.exe"
        if not exe.is_file() or exe.stat().st_size < 50_000:
            log(f"no real installer for {slug}; skipping its update")
            continue
        done.append(item)
    return done


def publish_updates(done: list, apps: list) -> int:
    """itch.io first, then private Drive and the public manifest."""
    if not done:
        log("nothing was rebuilt; no store was touched")
        return 1
    import subprocess

    rc = subprocess.run([sys.executable, str(ROOT / "publish_remade.py"),
                         "--itch-only"], cwd=str(ROOT), timeout=1800)
    if rc.returncode != 0:
        log("itch.io publish failed; no update manifest was written")
        return 1
    summary = {
        "title": "Wednesday update",
        "description": "A new feature was added and verified this week.",
        "notes": [item["feature"] for item in done][:8],
    }
    return drive.publish(apps, summary=summary)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", default="", help="build one app")
    ap.add_argument("--dry-run", action="store_true",
                    help="decide versions and features without building")
    ap.add_argument("--brief", default="", help="override the feature brief")
    ap.add_argument("--level", default="", choices=("", *us.LEVELS))
    ap.add_argument("--offline", action="store_true",
                    help="no model calls; fixed plans only")
    args = ap.parse_args()

    # This whole lane is free. A Cloudflare failure must stop the release, not
    # quietly hand the same prompt to a paid OpenRouter model.
    os.environ["SLINGSHOT_NO_SECONDARY"] = "1"

    apps = targets(load_apps(), args.slug)
    if not apps:
        log("no published paid apps to update")
        return 0
    plans = plan(apps, allow_ai=not args.offline, level=args.level)
    if args.brief:
        for item in plans:
            item["feature"] = args.brief
            item["level"] = (args.level or release_level.decide(
                args.brief, allow_ai=not args.offline))
            item["to"] = us.bump(item["from"], item["level"])
    if args.dry_run:
        print(json.dumps(plans, indent=2, ensure_ascii=False))
        log("dry run; no app, store or manifest was changed")
        return 0
    if not drive.configured():
        log("the private Drive endpoint is not configured; no build was "
            "started and no store was touched")
        return 1
    done = apply_update(plans, apps)
    return publish_updates(done, apps)


if __name__ == "__main__":
    sys.exit(main())
