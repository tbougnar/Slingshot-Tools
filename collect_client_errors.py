"""Move browser-side store failures into the errors/ folder.

The static site cannot write to the repository, so ``site/store.js`` keeps a
short queue of failures in localStorage. This script opens the site in a real
browser, drains that queue, and appends every entry to ``errors/client-*.log``.
It also records console errors, including a rate-limited IP lookup, so a
visitor-visible failure is never only a line in a developer console.

Nothing here changes prices or checkout behaviour, and it needs no credentials.

    python collect_client_errors.py
    SITE_URL=http://127.0.0.1:8765 python collect_client_errors.py
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ERRORS = ROOT / "errors"
URL = os.environ.get("SITE_URL", "https://tbougnar.github.io/Slingshot-Tools/").strip()
QUEUE = "slingshot-client-errors-v1"


def log(msg: str) -> None:
    try:
        print(f"[client-errors] {msg}", flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(f"[client-errors] {msg}".encode(enc, "replace").decode(enc,
                                                                      "replace"),
              flush=True)


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        log(f"playwright is not installed: {e}")
        return 0

    lines: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        # Seed the queue key so a first visit with no failures is still honest.
        ctx.add_init_script(
            f"try {{ if (!localStorage.getItem({QUEUE!r})) "
            f"localStorage.setItem({QUEUE!r}, '[]'); }} catch (e) {{}}")
        page = ctx.new_page()
        page.on("console", lambda m: lines.append(
            "console." + m.type + ": " + m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: lines.append("pageerror: " + str(e)))
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
            queued = page.evaluate(
                "key => { const raw = localStorage.getItem(key) || '[]'; "
                "localStorage.setItem(key, '[]'); return raw; }", QUEUE)
            import json
            for item in json.loads(queued) if queued else []:
                lines.append(str(item.get("text") or item) if isinstance(
                    item, dict) else str(item))
        except Exception as e:  # noqa: BLE001
            lines.append(f"collector: {str(e)[:400]}")
        browser.close()

    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if lines:
        try:
            ERRORS.mkdir(parents=True, exist_ok=True)
            path = ERRORS / f"client-{datetime.now().date().isoformat()}.log"
            with path.open("a", encoding="utf-8") as fh:
                for line in lines:
                    fh.write(f"{stamp} {line[:800]}\n")
            log(f"recorded {len(lines)} browser failure(s) in "
                f"{path.relative_to(ROOT)}")
        except OSError as e:
            log(f"could not write the browser failure log: {e}")
    else:
        log("no browser failures to record")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
