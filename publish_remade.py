"""Publish the AI-remade paid installers to the live stores.

The remake lane builds private copies of the four paid apps and leaves them in
the ``remade-paid-builds`` artifact. This script takes those already-verified
installers and puts them on the stores the site already sells through:

1. stage each installer under the filename the store already lists
2. prove the file is a real NSIS installer before touching any store
3. push it to that product's own itch.io project with butler
4. update the existing Payhip product with a zip of the same installer

Step 1 matters: the remake names files ``SlingshotTool-<slug>-Setup.exe`` while
the live pages list ``<title>-Setup.exe``. Uploading a second name would leave
two installers on one page, so the remade file is staged under the existing
name and replaces that build on the same channel.

Nothing here reads, prints or writes a credential. It is meant to run in
GitHub Actions, where the itch.io and Payhip secrets already live.

    python publish_remade.py --dry-run
    python publish_remade.py
    python publish_remade.py --slug file-renamer
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"
MIN_PRICE = 1.0
MAX_PRICE = 5.0
MIN_BYTES = 50_000


class PublishError(RuntimeError):
    """A local check failed; no store was touched."""


def log(msg: str) -> None:
    try:
        print(f"[publish-remade] {msg}", flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(f"[publish-remade] {msg}".encode(enc, "replace").decode(enc,
                                                                       "replace"),
              flush=True)


def load_apps() -> list:
    try:
        apps = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PublishError(f"cannot read the catalog: {e}") from e
    if not isinstance(apps, list):
        raise PublishError("the catalog is not a list")
    return apps


def targets(apps: list, only: str = "") -> list:
    """The paid entries we are allowed to replace, in catalog order."""
    out = []
    for app in apps:
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        if only and slug != only:
            continue
        if str(app.get("tier") or "full") != "full":
            continue
        if app.get("free") is True:
            continue
        try:
            price = float(app.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if not (MIN_PRICE <= price <= MAX_PRICE):
            continue
        if not str(app.get("itch_url") or "").startswith("https://"):
            continue
        out.append(app)
    if only and not out:
        raise PublishError(f"{only} is not a published paid app")
    return out


def stage_installers(apps: list, paid: Path | None = None) -> dict[str, Path]:
    """Put one installer per product under the name the store already uses.

    The artifact holds one ``SlingshotTool-<slug>-Setup.exe`` per folder. The
    store pages hold ``<title>-Setup.exe``. Renaming before upload keeps one
    download per page and makes butler replace the existing build instead of
    adding a second one. Running this twice is safe: an already-staged title
    file is accepted as the source.
    """
    root = paid if paid is not None else PAID
    staged: dict[str, Path] = {}
    for app in apps:
        slug = str(app.get("slug") or "")
        title = str(app.get("title") or slug)
        own = root / slug
        if not own.is_dir():
            raise PublishError(f"no build folder for {slug}: {own}")

        expected = own / f"{title}-Setup.exe"
        if expected.is_file():
            # A previous step or a rerun already staged this product. Accept
            # that file rather than insisting on the artifact name again.
            source = expected
        else:
            remade = sorted(
                p for p in own.glob("*Setup.exe")
                if "slingshottool-" in p.name.lower()
                and slug.lower() in p.name.lower()
            )
            if len(remade) != 1:
                raise PublishError(
                    f"{slug}: expected one remade installer, found "
                    f"{len(remade)}")
            source = remade[0]

        # Remove any other setup in this folder so find_installer() and
        # installer_for() cannot pick a stale build for this product.
        for exe in own.glob("*Setup.exe"):
            if exe.resolve() != source.resolve():
                exe.unlink()
        if source.resolve() != expected.resolve():
            source.replace(expected)
        staged[slug] = expected
        log(f"staged {slug}: {expected.name}")
    return staged


def verify_installer(path: Path) -> None:
    """Refuse to upload anything that is not the real NSIS build."""
    if not path.is_file():
        raise PublishError(f"installer is missing: {path.name}")
    size = path.stat().st_size
    if size < MIN_BYTES:
        raise PublishError(f"{path.name} is only {size} bytes")
    head = path.read_bytes()[:200_000]
    if not head.startswith(b"MZ"):
        raise PublishError(f"{path.name} is not a Windows executable")
    if b"Nullsoft" not in head:
        raise PublishError(f"{path.name} is not an NSIS installer")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", default="", help="publish one product")
    ap.add_argument("--dry-run", action="store_true",
                    help="stage and verify the installers, then stop")
    ap.add_argument("--itch-only", action="store_true",
                    help="do not touch Payhip")
    ap.add_argument("--payhip-only", action="store_true",
                    help="do not touch itch.io")
    args = ap.parse_args()
    if args.itch_only and args.payhip_only:
        log("cannot be both itch-only and payhip-only")
        return 1

    try:
        apps = targets(load_apps(), args.slug)
        staged = stage_installers(apps)
        for slug, exe in staged.items():
            verify_installer(exe)
            log(f"verified {slug}: {exe.stat().st_size} bytes")
    except PublishError as e:
        log(f"FAILED {e}")
        return 1

    if args.dry_run:
        log(f"dry run: {len(staged)} paid app(s) ready, no store was touched")
        return 0

    failures: list[str] = []
    version = f"remake-{int(time.time())}"

    if not args.payhip_only:
        import itch_publish as ip

        for app in apps:
            slug = str(app.get("slug") or "")
            title = str(app.get("title") or slug)
            price = float(app.get("price") or 0)
            log(f"itch.io: {title} at ${price:.2f}")
            try:
                ok = ip.publish(slug, title, price, version=version)
            except Exception as e:  # noqa: BLE001
                log(f"FAILED itch.io {slug}: {str(e)[:160]}")
                ok = False
            if not ok:
                failures.append(f"itch.io:{slug}")

    if not args.itch_only:
        for app in apps:
            slug = str(app.get("slug") or "")
            if f"itch.io:{slug}" in failures:
                log(f"Payhip {slug}: skipped because itch.io did not succeed")
                continue
            log(f"Payhip: {app.get('title') or slug}")
            try:
                r = subprocess.run(
                    [sys.executable, str(ROOT / "payhip_publish.py"),
                     "--slug", slug],
                    cwd=str(ROOT), timeout=900)
            except (OSError, subprocess.SubprocessError) as e:
                log(f"FAILED Payhip {slug}: {str(e)[:160]}")
                failures.append(f"payhip:{slug}")
                continue
            if r.returncode != 0:
                failures.append(f"payhip:{slug}")

    if failures:
        log("FAILED " + ", ".join(failures))
        return 1
    log(f"published {len(apps)} remade paid app(s) to the live stores")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
