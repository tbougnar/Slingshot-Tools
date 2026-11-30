"""Private update storage inside the signed Worker bundle.

A public link to a paid installer gives the app away to everybody. This module
keeps the EXEs inside the deployed Worker bundle, which only the Worker can
read, and puts only a short-lived signed link in the public update manifest:

    app -> signed endpoint -> HMAC check -> bundled bytes -> EXE

Google now refuses Drive uploads from a service account with no storage quota
of its own, and a Cloudflare token without Workers KV permission cannot create
a KV namespace. Embedding the current release in the Worker needs only the
Workers Scripts permission this project already has, costs nothing, and never
exposes a public file URL. Each deploy replaces the bundle, so exactly the
current release for each app is kept.

No credential is ever printed or written to the repo. Missing secrets mean the
lane skips storage and leaves the manifest's download URL unchanged.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import release_links
import update_state as us

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"
WORKER = ROOT / "update_worker" / "worker.js"
WORKER_NAME = "slingshot-updates"

CONFIG = f"""name = "{WORKER_NAME}"
main = "worker.js"
compatibility_date = "2026-01-01"
workers_dev = true
"""


def log(msg: str) -> None:
    print(f"[worker-releases] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def configured() -> bool:
    return all((_env("CLOUDFLARE_API_TOKEN"),
                _env("CLOUDFLARE_ACCOUNT_ID"),
                _env("SLINGSHOT_UPDATE_ENDPOINT"),
                _env("LICENSE_SECRET")))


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


def _version_of(apps: list, slug: str) -> str:
    return str(next((a.get("version") or "1.0.0" for a in apps
                     if isinstance(a, dict) and a.get("slug") == slug),
                    "1.0.0"))


def entries_for(apps: list) -> dict[str, dict]:
    """The exact bytes and keys this deploy will carry."""
    out: dict[str, dict] = {}
    stamp = int(time.time())
    for slug, exe in installers(apps).items():
        if exe.stat().st_size < 50_000:
            raise ValueError(f"{exe.name} is not a real installer")
        raw = exe.read_bytes()
        if not raw.startswith(b"MZ") or b"Nullsoft" not in raw[:200_000]:
            raise ValueError(f"{exe.name} is not an NSIS installer")
        version = _version_of(apps, slug)
        key = f"{slug}-{version}-{stamp}.exe"
        out[key] = {"slug": slug, "version": version, "raw": raw}
    return out


def token_map(entries: dict[str, dict], *, secret: str = "",
              ttl_days: int = 30, now: int | None = None) -> dict[str, dict]:
    """The exact capability tokens this deploy will honour.

    The Worker compares a request token against this map, so it never needs a
    copy of the signing secret. The token still names one release and expires;
    it is embedded where only the Worker can read it, and the token itself is
    published in the manifest on purpose.
    """
    issued = int(time.time() if now is None else now)
    expires = issued + int(ttl_days) * 86400
    out: dict[str, dict] = {}
    for key, item in entries.items():
        token = release_links.signed_token(
            item["slug"], item["version"], key,
            secret=secret, ttl_days=ttl_days, now=issued)
        out[token] = {"slug": item["slug"], "fileId": key,
                      "version": item["version"], "expires": expires}
    return out


def module_source(entries: dict[str, dict],
                  access: dict[str, dict] | None = None) -> str:
    """A small ES module carrying the installer bytes and their tokens."""
    payload = {key: base64.b64encode(item["raw"]).decode("ascii")
               for key, item in entries.items()}
    return ("// Generated at release time; never committed.\n"
            "export const access = "
            + json.dumps(access or {}, separators=(",", ":")) + ";\n"
            "export default " + json.dumps(payload, separators=(",", ":"))
            + ";\n")


def _npx(args: list[str], *, stdin: str = "") -> tuple[int, str]:
    npx = shutil.which("npx") or "npx"
    cmd = [npx, "--yes", "wrangler@latest", *args]
    if os.name == "nt" and npx.lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c", *cmd]
    try:
        done = subprocess.run(cmd, cwd=str(ROOT), input=stdin, text=True,
                              capture_output=True, timeout=1500)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)[:300]
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def public_url() -> str:
    """The public workers.dev URL, read from Cloudflare without any secret."""
    account = _env("CLOUDFLARE_ACCOUNT_ID")
    token = _env("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        return ""
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/workers/subdomain",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/json",
                 "User-Agent": "slingshot-worker-releases"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read(200000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return ""
    subdomain = str((data.get("result") or {}).get("subdomain") or "").strip()
    if not subdomain:
        return ""
    return f"https://{WORKER_NAME}.{subdomain}.workers.dev"


def refuses_bad_token(public: str) -> bool:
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


def deploy(entries: dict[str, dict],
           access: dict[str, dict] | None = None) -> tuple[bool, str]:
    """Deploy the Worker with these bytes and their capability tokens."""
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        if not _env(name):
            return False, f"{name} is missing; the Worker was not deployed"
    with tempfile.TemporaryDirectory(prefix="slingshot-worker-") as raw:
        work = Path(raw)
        shutil.copy2(WORKER, work / "worker.js")
        (work / "releases.js").write_text(module_source(entries, access),
                                          encoding="utf-8")
        (work / "wrangler.toml").write_text(CONFIG, encoding="utf-8")
        config = str(work / "wrangler.toml")
        code, out = _npx(["deploy", "--config", config])
        if code != 0:
            return False, f"deploy failed: {out[-900:]}"
    public = public_url()
    if not public:
        return True, ("the Worker is live, but its public URL could not be "
                      "read; open the Cloudflare Workers dashboard and copy it")
    if not refuses_bad_token(public):
        return False, f"{public} did not refuse a forged token"
    return True, public


def publish(apps: list | None = None, *, summaries: dict | None = None,
            summary: dict | None = None) -> int:
    """Embed the current builds, sign their links and write the manifest."""
    if not configured():
        log("Cloudflare secrets or update endpoint missing; no update was announced")
        return 1
    if apps is None:
        try:
            apps = json.loads(CATALOG.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log(f"cannot read the catalog: {e}")
            return 1
    expected = {str(a.get("slug") or "") for a in apps if isinstance(a, dict)}
    try:
        entries = entries_for(apps)
    except (OSError, ValueError) as e:
        log(f"cannot stage the installers: {e}")
        return 1
    got = {str(item["slug"]) for item in entries.values()}
    missing = sorted(expected - got)
    if missing:
        log("no staged installer for " + ", ".join(missing)
            + "; no release was deployed")
        return 1
    access = token_map(entries)
    ok, detail = deploy(entries, access)
    if not ok:
        log(detail)
        return 1

    by_file = {grant["fileId"]: token for token, grant in access.items()}
    summaries = summaries or {}
    state = us.load()
    endpoint = _env("SLINGSHOT_UPDATE_ENDPOINT")
    for key, item in entries.items():
        slug = str(item["slug"])
        version = str(item["version"])
        token = by_file[key]
        url = release_links.signed_url(endpoint, slug, token)
        note = summaries.get(slug) or summary or {}
        us.set_app_update(
            state, slug, version=version,
            title=str(note.get("title") or f"{slug} update"),
            description=str(note.get("description") or
                            "A new feature is ready to install."),
            notes=list(note.get("notes") or [])[:8],
            download_url=url, restart_required=True)
    if not us.save(state):
        return 1
    if not us.publish_public(state):
        return 1
    log(f"published {len(entries)} signed update link(s) in the Worker bundle")
    return 0


def main() -> int:
    return publish()


if __name__ == "__main__":
    raise SystemExit(main())
