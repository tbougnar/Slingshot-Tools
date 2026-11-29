"""Deploy the signed update Worker with secrets supplied by the environment.

This is a helper for the Wednesday lane and for a one-off manual run. It never
prints a secret: values are handed to wrangler on stdin, not on a command line,
and the only output shown is the public URL wrangler reports.

    python deploy_update_worker.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "update_worker" / "wrangler.toml"
SECRETS = ("LICENSE_SECRET", "GOOGLE_SERVICE_ACCOUNT_JSON")


def log(msg: str) -> None:
    print(f"[update-worker] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def worker_url() -> str:
    """The public workers.dev URL, read from Cloudflare without any secret."""
    account = _env("CLOUDFLARE_ACCOUNT_ID")
    token = _env("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        return ""
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/workers/subdomain",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/json",
                 "User-Agent": "slingshot-update-deploy"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read(200000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return ""
    subdomain = str((data.get("result") or {}).get("subdomain") or "").strip()
    if not subdomain:
        return ""
    return f"https://slingshot-updates.{subdomain}.workers.dev"


def _wrangler(args: list[str], *, stdin: str = "") -> tuple[int, str]:
    cmd = ["npx", "--yes", "wrangler@latest", *args]
    try:
        done = subprocess.run(cmd, cwd=str(ROOT), input=stdin, text=True,
                              capture_output=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)[:200]
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def main() -> int:
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", *SECRETS):
        if not _env(name):
            log(f"{name} is missing; the Worker was not deployed")
            return 1
    env = dict(os.environ)
    env["CLOUDFLARE_API_TOKEN"] = _env("CLOUDFLARE_API_TOKEN")
    env["CLOUDFLARE_ACCOUNT_ID"] = _env("CLOUDFLARE_ACCOUNT_ID")
    os.environ.update(env)

    code, out = _wrangler(["deploy", "--config", str(CONFIG.relative_to(ROOT))])
    if code != 0:
        log(f"deploy failed: {out[-500:]}")
        return 1
    for name in SECRETS:
        code, out = _wrangler(
            ["secret", "put", name, "--config", str(CONFIG.relative_to(ROOT))],
            stdin=_env(name))
        if code != 0:
            log(f"could not install {name}: {out[-300:]}")
            return 1
    # Show only the harmless public URL, never a token or a JSON key.
    public = worker_url()
    if not public:
        log("the Worker is live, but its public URL could not be read; "
            "open the Cloudflare Workers dashboard and copy it manually")
        return 1
    log(f"Worker deployed: {public}")
    log("Set SLINGSHOT_UPDATE_ENDPOINT to that URL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
