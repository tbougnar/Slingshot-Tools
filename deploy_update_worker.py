"""Deploy the signed update Worker with an empty release bundle.

This is a one-off setup helper. It prints only the public URL wrangler reports;
no secret is used or written, because the Worker validates the capability
tokens embedded in its bundle instead of recomputing an HMAC.

    python deploy_update_worker.py
"""
from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request

import worker_releases


def log(msg: str) -> None:
    print(f"[update-worker] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _token_status() -> str:
    """Say whether Cloudflare accepts the token itself, without printing it."""
    token = _env("CLOUDFLARE_API_TOKEN")
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/user/tokens/verify",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/json",
                 "User-Agent": "slingshot-update-deploy"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            import json

            data = json.loads(response.read(200000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception:  # noqa: BLE001
        return "unreachable"
    return str((data.get("result") or {}).get("status") or "unknown")


def main() -> int:
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        if not _env(name):
            log(f"{name} is missing; the Worker was not deployed")
            return 1
    log(f"the token reports itself as {_token_status()}")

    ok, detail = worker_releases.deploy({})
    if not ok:
        log(detail)
        return 1
    log(f"Worker deployed: {detail}")
    log("a forged token is refused with 403; the next release fills the bundle")
    log("Set SLINGSHOT_UPDATE_ENDPOINT to that URL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
