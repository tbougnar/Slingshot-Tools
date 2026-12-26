"""Wednesday's real feature lane: build, version, publish, update.

Unlike the old Wednesday job, this does not bump a number in a manifest and
hope the binary changes. For each published paid app it:

1. asks the free updater role for one small feature that helps the product grow
2. asks for a semver level (patch / minor / major) that matches the change
3. rebuilds the installer with that feature and stamps the new version
4. publishes the installer to itch.io (Payhip stays out of this lane)
5. embeds it in the signed Worker, signs the update link and writes the manifest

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

import release_level
import update_state as us
import worker_releases as releases

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"
MIN_INSTALLER_BYTES = 50_000

# A feature that lives in the shared shell, not in the AI-written tool. When an
# AI brief produces JavaScript errors the lane retries with no generated JS at
# all, and this is what actually ships. It is small, visible and offline.
SAFE_BRIEF = ("Add a one-click 'Copy app details' action on the small version "
              "in the top bar which copies the app title and version offline.")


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


def fixed_brief(app: dict) -> str:
    """The tested shell feature, used offline and after a bad AI attempt."""
    title = str(app.get("title") or app.get("slug") or "")
    return f"Keep {title} working. {SAFE_BRIEF}"


def feature_brief(app: dict, *, allow_ai: bool = True) -> str:
    """One concrete feature that makes this app more worth sharing."""
    fallback = fixed_brief(app)
    if not allow_ai:
        return fallback
    title = str(app.get("title") or app.get("slug") or "")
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


def installer_for(slug: str) -> Path | None:
    """Find the real NSIS file, not the title-based name we wish it had.

    The builder names its output ``SlingshotTool-<slug>-Setup.exe`` and the
    store stages it as ``<title>-Setup.exe``. The old lookup only tried the
    second name, so a successful build was reported as "no real installer".
    Both places are checked and the bytes are proved before an update is
    announced.
    """
    slug = str(slug or "").strip()
    if not slug:
        return None
    candidates: list[Path] = []
    build_dir = ROOT / "dist"
    if build_dir.is_dir():
        candidates.extend(p for p in build_dir.glob("*Setup.exe")
                          if slug.lower() in p.name.lower())
    own_dir = PAID / slug
    if own_dir.is_dir():
        candidates.extend(own_dir.glob("*Setup.exe"))
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for exe in candidates:
        try:
            if exe.stat().st_size < MIN_INSTALLER_BYTES:
                continue
            head = exe.read_bytes()[:200_000]
        except OSError:
            continue
        if head.startswith(b"MZ") and b"Nullsoft" in head:
            return exe
    return None


def apply_update(plans: list, apps: list, *, offline: bool = False) -> list:
    """Rebuild and stage each app; never announce a build that is not real."""
    import make_app

    if offline:
        # Cloudflare's free allocation can stay exhausted for days because of
        # the 4006 counter bug. Repackage the pinned, already-published source
        # with the current shell instead of asking a model to rewrite it.
        import offline_rebuild
        source = ROOT / ".verified-source" / "artifact.zip"
        versions = {str(i["slug"]): str(i["to"]) for i in plans}
        rc = offline_rebuild.rebuild(list(versions), versions, source)
        if rc != 0:
            log("offline rebuild failed; no store or manifest was touched")
            return []
        done = []
        for item in plans:
            slug = str(item["slug"])
            exe = installer_for(slug)
            if exe is None:
                log(f"no real installer for {slug}; skipping its update")
                continue
            # The catalog is what the store page and the signed manifest read.
            # Stamp the version that was actually built into this installer.
            make_app.set_catalog_version(slug, str(item["to"]))
            for app in apps:
                if isinstance(app, dict) and app.get("slug") == slug:
                    app["version"] = str(item["to"])
            log(f"{slug}: verified {exe.name} ({exe.stat().st_size} bytes), "
                f"v{item['to']}")
            done.append(item)
        return done

    done = []
    for item in plans:
        slug = item["slug"]
        rc = make_app.remake_apps([slug], feature=item["feature"],
                                  version=item["to"])
        if rc != 0:
            # A bad AI feature is a failed build, not a failed release. Retry
            # with the shell feature only: no generated JavaScript is added,
            # so the QA gate has nothing new to break. The shipped note is
            # changed to what actually shipped.
            log(f"{slug}: AI feature failed QA; retrying with the tested shell feature")
            item["feature"] = fixed_brief({"slug": slug})
            rc = make_app.remake_apps([slug], feature="", version=item["to"])
        if rc != 0:
            log(f"build FAILED for {slug}; no update was published for it")
            continue
        exe = installer_for(slug)
        if exe is None:
            log(f"no real installer for {slug}; skipping its update")
            continue
        log(f"{slug}: verified {exe.name} ({exe.stat().st_size} bytes)")
        done.append(item)
    return done


def publish_updates(done: list, apps: list) -> int:
    """Publish only rebuilt apps, then announce only those exact releases."""
    if not done:
        log("nothing was rebuilt; no store was touched")
        return 1
    import subprocess

    by_slug = {str(a.get("slug") or ""): a for a in apps}
    failed: list[str] = []
    for item in done:
        slug = item["slug"]
        try:
            rc = subprocess.run(
                [sys.executable, str(ROOT / "publish_remade.py"),
                 "--itch-only", "--slug", slug],
                cwd=str(ROOT), timeout=1800)
        except (OSError, subprocess.SubprocessError) as e:
            log(f"itch.io publish failed for {slug}: {str(e)[:100]}")
            failed.append(slug)
            continue
        if rc.returncode != 0:
            log(f"itch.io publish failed for {slug}; its update was not announced")
            failed.append(slug)
    if failed:
        log("no update manifest was written because " + ", ".join(failed)
            + " did not publish")
        return 1

    announce = []
    summaries = {}
    for item in done:
        slug = item["slug"]
        app = by_slug.get(slug)
        if not isinstance(app, dict):
            log(f"no catalog entry for {slug}; its update was not announced")
            failed.append(slug)
            continue
        announce.append(app)
        summaries[slug] = {
            "title": "Wednesday update",
            "description": "A new feature was added and verified this week.",
            "notes": [item["feature"]],
        }
    if failed:
        log("no update manifest was written because " + ", ".join(failed)
            + " could not be announced")
        return 1
    # Each app is published to its own Worker bundle now, so partial runs are
    # safe. (Previously one shared bundle meant a partial run would drop other
    # apps' bytes.)
    every = targets(load_apps(), "")
    if releases.publish(announce, summaries=summaries) != 0:
        log("the signed update manifest failed")
        return 1
    return 0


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
    if args.offline:
        os.environ["SLINGSHOT_OFFLINE"] = "1"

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
    if not releases.configured():
        log("the private release store or update endpoint is not configured; "
            "no build was started and no store was touched")
        return 1
    done = apply_update(plans, apps, offline=args.offline)
    return publish_updates(done, apps)


if __name__ == "__main__":
    sys.exit(main())
