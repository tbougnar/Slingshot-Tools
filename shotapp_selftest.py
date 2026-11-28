"""The preview script has to produce a picture, not just another drawing.

This runs the renderer on one invented product in a temporary directory. No
catalog file is touched and nothing reaches the network; the only thing being
proved is that a catalog entry becomes a real PNG that the store can show.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import shot_app

fails = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


print("THE SOURCE IS CHOSEN HONESTLY\n")
real = shot_app.app_html("password-manager")
check("a generated app is found when its HTML exists",
      real is not None and real.is_file(), str(real))
check("a product with no HTML falls back to simulation",
      shot_app.app_html("a-tool-that-does-not-exist-xyz") is None)

entry = {"slug": "sample-tool", "title": "Sample tool", "tag": "sample",
         "blurb": "A small offline Windows tool.", "price": 2.49,
         "tier": "full", "free": False, "published": True,
         "itch_url": "https://slingshot-tools.itch.io/sample-tool"}
page = shot_app.simulated_html(entry, "dark")
check("the simulated page carries this product's name", "Sample tool" in page)
check("it does not fetch anything from the internet",
      "http://" not in page and "https://" not in page)
check("light mode has a different palette",
      shot_app.simulated_html(entry, "light") != page)
check("detail mode shows different content",
      "DETAIL" in shot_app.simulated_html(entry, "detail"))

print("\nIT ACTUALLY RENDERS A PNG\n")
with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    old_cat, old_out = shot_app.CATALOG, shot_app.OUT
    cat = tmp / "apps.json"
    cat.write_text(json.dumps([entry]), encoding="utf-8")
    shot_app.CATALOG, shot_app.OUT = cat, tmp / "shots"
    try:
        rc = shot_app.main()
        written = json.loads(cat.read_text(encoding="utf-8"))[0]
        files = sorted((tmp / "shots").glob("*.png"))
        check("the script succeeds", rc == 0)
        check("it wrote one image per gallery view", len(files) == 3,
              str([f.name for f in files]))
        check("the catalog points at those images",
              set(written.get("shots", {})) == set(shot_app.MODES),
              str(written.get("shots")))
        check("the first bytes are a PNG",
              bool(files) and files[0].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
        check("it says the picture is simulated",
              written.get("shot_source") == "simulated",
              str(written.get("shot_source")))
        check("the source catalog is not left with a temp file",
              not list(tmp.glob("*.tmp")))
    except Exception as e:  # noqa: BLE001
        check("the script succeeds", False, str(e)[:100])
    finally:
        shot_app.CATALOG, shot_app.OUT = old_cat, old_out

print("\nA FAILED RENDER LEAVES A RECORD\n")
with tempfile.TemporaryDirectory() as td:
    old_errors = shot_app.ERRORS
    shot_app.ERRORS = Path(td) / "errors"
    try:
        shot_app.log_failure("render sample.png", "Chromium missing")
        logs = list(shot_app.ERRORS.glob("shots-*.log"))
        check("the failure is written under errors/",
              bool(logs) and "Chromium missing" in logs[0].read_text(
                  encoding="utf-8"), str(logs))
    finally:
        shot_app.ERRORS = old_errors

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
