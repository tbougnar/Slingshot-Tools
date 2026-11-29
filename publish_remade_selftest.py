"""Offline checks for the private-artifact to live-store publish lane.

The publish step must never upload a placeholder, a wrong product's build or a
second installer under a new filename. These checks stage fake artifact
installers in a temporary folder and prove that the remade file is renamed to
the name the store already lists, that a bad file is refused, and that only
paid, in-band products are selected.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import publish_remade as pr  # noqa: E402

fails = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


APPS = [
    {"slug": "unit-converter", "title": "Unit converter", "tier": "full",
     "price": 3.0, "itch_url": "https://slingshot-tools.itch.io/unit-converter"},
    {"slug": "dev-converter", "title": "Developer unit converter",
     "tier": "full", "price": 3.0,
     "itch_url": "https://slingshot-tools.itch.io/dev-converter"},
    {"slug": "file-renamer", "title": "Batch file renamer", "tier": "full",
     "price": 3.0, "itch_url": "https://slingshot-tools.itch.io/file-renamer"},
    {"slug": "password-manager", "title": "Offline password manager",
     "tier": "full", "price": 3.0,
     "itch_url": "https://slingshot-tools.itch.io/password-manager"},
]

print("ONLY PAID, IN-BAND PRODUCTS ARE SELECTED\n")
picked = pr.targets(APPS + [
    {"slug": "free-tool", "title": "Free", "tier": "basic", "price": 0,
     "itch_url": "https://slingshot-tools.itch.io/free-tool"},
    {"slug": "pricey", "title": "Pricey", "tier": "full", "price": 9.0,
     "itch_url": "https://slingshot-tools.itch.io/pricey"},
    {"slug": "no-page", "title": "No page", "tier": "full", "price": 3.0,
     "itch_url": ""},
])
check("four paid apps survive the filter", len(picked) == 4, str(len(picked)))
check("a single slug can be selected",
      len(pr.targets(APPS, "file-renamer")) == 1)
try:
    pr.targets(APPS, "not-a-product")
    check("an unknown slug is refused", False)
except pr.PublishError:
    check("an unknown slug is refused", True)

print("\nTHE ARTIFACT IS STAGED UNDER THE LIVE FILENAME\n")
with tempfile.TemporaryDirectory(prefix="slingshot-publish-") as tmp:
    paid = Path(tmp)
    for app in APPS:
        own = paid / app["slug"]
        own.mkdir(parents=True)
        exe = own / f"SlingshotTool-{app['slug']}-Setup.exe"
        exe.write_bytes(b"MZ" + b"x" * 60_000 + b"Nullsoft" + b"tail")

    staged = pr.stage_installers(APPS, paid)
    check("one staged installer per product", len(staged) == 4)
    for app in APPS:
        slug = app["slug"]
        expected = paid / slug / f"{app['title']}-Setup.exe"
        check(f"{slug} uses the store's filename", staged[slug] == expected)
        check(f"{slug} has no second setup file",
              len(list((paid / slug).glob("*Setup.exe"))) == 1)
        try:
            pr.verify_installer(staged[slug])
            check(f"{slug}'s staged file is a real NSIS build", True)
        except pr.PublishError as e:
            check(f"{slug}'s staged file is a real NSIS build", False, str(e))

    again = pr.stage_installers(APPS, paid)
    check("staging twice does not lose the installers", again == staged)
    for app in APPS:
        check(f"{app['slug']} still has one setup after rerun",
              len(list((paid / app["slug"]).glob("*Setup.exe"))) == 1)

    bad = paid / "unit-converter" / "bad-Setup.exe"
    bad.write_bytes(b"MZnot-an-installer")
    try:
        pr.verify_installer(bad)
        check("a placeholder is refused", False)
    except pr.PublishError:
        check("a placeholder is refused", True)

print("\nFAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
