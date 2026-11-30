"""Private Cloudflare Workers KV storage for paid update installers.

A public link to a paid installer gives the app away to everybody. This module
keeps the EXEs in a private KV namespace and puts only a short-lived signed link
in the public update manifest:

    app -> signed endpoint -> check HMAC -> Workers KV -> EXE

Google Drive service accounts cannot upload to a normal Drive folder any more:
they have no storage quota of their own. Workers KV is free on the Workers Free
plan and is the private store this project uses instead.

The signed check stays in ``update_worker/worker.js``. The token names one KV
key and one version and expires. Old versions are deleted after a small number
of releases so the namespace stays small.

No credential is ever printed or written to the repo. Missing secrets mean the
lane skips storage and leaves the manifest's download URL unchanged.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import update_state as us

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"
API = "https://api.cloudflare.com/client/v4"
TITLE = (os.environ.get("SLINGSHOT_KV_TITLE") or "slingshot-updates").strip()
KEEP = max(1, int((os.environ.get("SLINGSHOT_KV_KEEP") or "2").strip() or 2))


def log(msg: str) -> None:
    print(f"[kv-updates] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def configured() -> bool:
    return all((_env("CLOUDFLARE_API_TOKEN"),
                _env("CLOUDFLARE_ACCOUNT_ID"),
                _env("SLINGSHOT_UPDATE_ENDPOINT"),
                _env("LICENSE_SECRET")))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def signed_token(slug: str, version: str, file_id: str, *, secret: str = "",
                 ttl_days: int = 30, now: int | None = None) -> str:
    """HMAC over the one release this link is allowed to fetch."""
    key = (secret or _env("LICENSE_SECRET")).strip()
    if not key:
        raise ValueError("LICENSE_SECRET is not set")
    issued = int(now if now is not None else time.time())
    body = f"{slug}|{version}|{file_id}|{issued + ttl_days * 86400}"
    mac = hmac.new(key.encode("utf-8"), body.encode("utf-8"),
                   hashlib.sha256).digest()
    return _b64(mac) + "." + _b64(body.encode("utf-8"))


def signed_url(endpoint: str, slug: str, token: str) -> str:
    base = (endpoint or _env("SLINGSHOT_UPDATE_ENDPOINT")).strip().rstrip("/")
    return f"{base}?slug={quote(str(slug))}&token={quote(token)}"


def _request(method: str, path: str, body: dict | None = None,
             *, raw: bytes | None = None, content_type: str = "application/json",
             timeout: int = 120) -> dict:
    account = _env("CLOUDFLARE_ACCOUNT_ID")
    token = _env("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        raise RuntimeError("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are required")
    url = f"{API}/accounts/{account}{path}"
    data = raw if raw is not None else (
        json.dumps(body).encode("utf-8") if body is not None else None)
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/json",
                 "Content-Type": content_type,
                 "User-Agent": "slingshot-kv-updates"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as reply:
            payload = reply.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read(2_000).decode("utf-8", "replace") if e.fp else ""
        if e.code in (401, 403):
            raise RuntimeError(
                "Cloudflare refused the token (HTTP %d): %s. Give it the "
                "'Workers KV Storage:Edit' permission."
                % (e.code, detail[:300] or "no detail")) from e
        raise RuntimeError(f"Cloudflare {e.code}: {detail[:300]}") from e
    except (OSError, urllib.error.URLError) as e:
        raise RuntimeError(f"Cloudflare is unreachable: {e}") from e
    try:
        got = json.loads(payload) if payload.strip() else {}
    except ValueError as e:
        raise RuntimeError("Cloudflare returned a non-JSON reply") from e
    if isinstance(got, dict) and got.get("success") is False:
        errors = got.get("errors") or []
        raise RuntimeError(f"Cloudflare refused the request: {errors[:2]}")
    return got


def _namespaces() -> list:
    got = _request("GET", "/storage/kv/namespaces?per_page=100")
    return [n for n in (got.get("result") or []) if isinstance(n, dict)]


def ensure_namespace() -> str:
    """Find the release namespace, creating it once if it is missing."""
    for item in _namespaces():
        if str(item.get("title") or "") == TITLE and item.get("id"):
            return str(item["id"])
    got = _request("POST", "/storage/kv/namespaces", {"title": TITLE})
    made = got.get("result") or {}
    namespace = str(made.get("id") or "")
    if not namespace:
        raise RuntimeError("Cloudflare did not return a KV namespace id")
    log(f"created the private KV namespace {TITLE}")
    return namespace


def _keys(namespace: str) -> list:
    got = _request("GET", f"/storage/kv/namespaces/{namespace}/keys?limit=1000")
    return [str(k.get("name") or "") for k in (got.get("result") or [])
            if isinstance(k, dict)]


def _put(namespace: str, key: str, raw: bytes) -> None:
    _request("PUT", f"/storage/kv/namespaces/{namespace}/values/{quote(key, safe='')}",
             raw=raw, content_type="application/octet-stream")


def _delete(namespace: str, key: str) -> None:
    _request("DELETE",
             f"/storage/kv/namespaces/{namespace}/values/{quote(key, safe='')}")


def _version_and_time(key: str, slug: str) -> tuple[tuple[int, int, int], str]:
    rest = key[len(slug) + 1:] if key.startswith(slug + "-") else key
    rest = re.sub(r"\.exe$", "", rest, flags=re.I)
    version, _, stamp = rest.rpartition("-")
    return us.parse(version), stamp


def prune_old(namespace: str, slug: str, keep: int = KEEP) -> list:
    """Delete this app's old installers, never another app's keys."""
    prefix = f"{slug}-"
    keys = [k for k in _keys(namespace) if k.startswith(prefix)]
    keys.sort(key=lambda k: _version_and_time(k, slug), reverse=True)
    gone = []
    for old in keys[keep:]:
        _delete(namespace, old)
        gone.append(old)
    if gone:
        log(f"deleted {len(gone)} old installer(s) for {slug}")
    return gone


def upload_installer(namespace: str, exe: Path, slug: str, version: str) -> str:
    """Put one real installer in KV and return its key for the signed token."""
    if not exe.is_file() or exe.stat().st_size < 50_000:
        raise ValueError(f"{exe.name} is not a real installer")
    raw = exe.read_bytes()
    head = raw[:200_000]
    if not head.startswith(b"MZ") or b"Nullsoft" not in head:
        raise ValueError(f"{exe.name} is not an NSIS installer")
    prune_old(namespace, slug)
    key = f"{slug}-{version}-{int(time.time())}.exe"
    _put(namespace, key, raw)
    log(f"stored {slug} {version} in the private KV namespace")
    return key


def installers(apps: list) -> dict[str, Path]:
    """One staged installer per published app, already verified elsewhere."""
    out: dict[str, Path] = {}
    for app in apps:
        if not isinstance(app, dict):
            continue
        slug = str(app.get("slug") or "")
        own = PAID / slug
        if not own.is_dir():
            continue
        want = own / f"{app.get('title') or slug}-Setup.exe"
        exe = want if want.is_file() else next(
            iter(sorted(own.glob("*Setup.exe"))), None)
        if exe and exe.is_file():
            out[slug] = exe
    return out


def publish(apps: list | None = None, *, summary: dict | None = None) -> int:
    """Upload new builds, sign their links and write the public manifest."""
    if not configured():
        log("Cloudflare KV secrets or endpoint missing; no update was announced")
        return 1
    if apps is None:
        try:
            apps = json.loads(CATALOG.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log(f"cannot read the catalog: {e}")
            return 1
    try:
        namespace = ensure_namespace()
    except Exception as e:  # noqa: BLE001
        log(f"cannot open the private KV namespace: {str(e)[:600]}")
        return 1
    state = us.load()
    summary = summary or {}
    done = 0
    for slug, exe in installers(apps).items():
        version = str(next((a.get("version") or "1.0.0" for a in apps
                            if isinstance(a, dict) and a.get("slug") == slug),
                           "1.0.0"))
        try:
            key = upload_installer(namespace, exe, slug, version)
            token = signed_token(slug, version, key)
            url = signed_url(_env("SLINGSHOT_UPDATE_ENDPOINT"), slug, token)
            us.set_app_update(
                state, slug, version=version,
                title=str(summary.get("title") or f"{slug} update"),
                description=str(summary.get("description") or
                                "A new feature is ready to install."),
                notes=list(summary.get("notes") or [])[:8],
                download_url=url, restart_required=True)
            done += 1
        except Exception as e:  # noqa: BLE001
            log(f"FAILED {slug}: {str(e)[:600]}")
    if not done:
        log("no installer was uploaded; the old manifest stays as it was")
        return 1
    if not us.save(state):
        return 1
    if not us.publish_public(state):
        return 1
    log(f"published {done} signed update link(s)")
    return 0


def main() -> int:
    return publish()


if __name__ == "__main__":
    raise SystemExit(main())
