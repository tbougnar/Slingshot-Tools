"""Deploy the signed update Worker with secrets supplied by the environment.

This is a helper for the Wednesday lane and for a one-off manual run. It never
prints a secret: the HMAC key is handed to wrangler on stdin, not on a command
line, and the only output shown is the public URL wrangler reports.

The Worker streams installers from a private Workers KV namespace. This script
finds (or creates) that namespace, fills its id into a temporary wrangler
config, deploys, and then deletes the temporary file.

    python deploy_update_worker.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import kv_updates

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "update_worker" / "wrangler.toml"
DEPLOY_CONFIG = ROOT / "update_worker" / "wrangler.deploy.toml"
MARKER = "__SLINGSHOT_KV_NAMESPACE__"
SECRETS = ("LICENSE_SECRET",)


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
            data = json.loads(response.read(200000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception:  # noqa: BLE001
        return "unreachable"
    return str((data.get("result") or {}).get("status") or "unknown")


def _wrangler(args: list[str], *, stdin: str = "") -> tuple[int, str]:
    cmd = ["npx", "--yes", "wrangler@latest", *args]
    try:
        done = subprocess.run(cmd, cwd=str(ROOT), input=stdin, text=True,
                              capture_output=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)[:200]
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _write_deploy_config(namespace: str) -> None:
    text = CONFIG.read_text(encoding="utf-8")
    if MARKER not in text:
        raise RuntimeError(f"{CONFIG.name} has no {MARKER} marker")
    DEPLOY_CONFIG.write_text(text.replace(MARKER, namespace), encoding="utf-8")


def _refuses_bad_token(public: str) -> bool:
    """The live Worker must answer a forged token with 403, not a file."""
    if not public:
        return False
    probe = f"{public}?slug=unit-converter&token=invalid"
    for _ in range(4):
        try:
            urllib.request.urlopen(probe, timeout=20)
        except urllib.error.HTTPError as e:
            return e.code == 403
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
    return False


def main() -> int:
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", *SECRETS):
        if not _env(name):
            log(f"{name} is missing; the Worker was not deployed")
            return 1
    os.environ["CLOUDFLARE_API_TOKEN"] = _env("CLOUDFLARE_API_TOKEN")
    os.environ["CLOUDFLARE_ACCOUNT_ID"] = _env("CLOUDFLARE_ACCOUNT_ID")
    log(f"the token reports itself as {_token_status()}")

    try:
        namespace = kv_updates.ensure_namespace()
    except Exception as e:  # noqa: BLE001
        log(f"cannot open the private KV namespace: {str(e)[:600]}")
        return 1
    log(f"private KV namespace ready ({namespace[:8]}...)")

    try:
        _write_deploy_config(namespace)
        config = str(DEPLOY_CONFIG.relative_to(ROOT))
        code, out = _wrangler(["deploy", "--config", config])
        if code != 0:
            log(f"deploy failed: {out[-500:]}")
            return 1
        for name in SECRETS:
            code, out = _wrangler(["secret", "put", name, "--config", config],
                                  stdin=_env(name))
            if code != 0:
                log(f"could not install {name}: {out[-300:]}")
                return 1
    finally:
        DEPLOY_CONFIG.unlink(missing_ok=True)

    # Show only the harmless public URL, never a token or a key.
    public = worker_url()
    if not public:
        log("the Worker is live, but its public URL could not be read; "
            "open the Cloudflare Workers dashboard and copy it manually")
        return 1
    if not _refuses_bad_token(public):
        log(f"{public} did not refuse a forged token; check the KV binding")
        return 1
    log(f"Worker deployed: {public}")
    log("a forged token is refused with 403 and the KV binding is live")
    log("Set SLINGSHOT_UPDATE_ENDPOINT to that URL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
