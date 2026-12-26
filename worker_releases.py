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
import re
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
WORKER_BASE = "slingshot-updates"

def worker_name_for(slug: str) -> str:
    safe = re.sub(r'[^a-z0-9-]+', '-', str(slug or 'app').lower()).strip('-')
    return f"{WORKER_BASE}-{safe}" if safe else WORKER_BASE

def config_for(slug: str) -> str:
    return f"""name = "{worker_name_for(slug)}"
main = "worker.js"
compatibility_date = "2026-01-01"
workers_dev = true
"""


def log(msg: str) -> None:
    print(f"[worker-releases] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def configured() -> bool:
    # SLINGSHOT_UPDATE_ENDPOINT is optional: each per-app Worker URL is resolved
    # after deploy. The endpoint/secret are still needed for signing.
    return all((_env("CLOUDFLARE_API_TOKEN"),
                _env("CLOUDFLARE_ACCOUNT_ID"),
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
                              encoding="utf-8", errors="replace",
                              capture_output=True, timeout=1500)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)[:300]
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def public_url(worker_name: str = WORKER_BASE) -> str:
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
    return f"https://{worker_name}.{subdomain}.workers.dev"


# The release job talks to its own public Worker. Cloudflare answers urllib's
# default User-Agent with `error code: 1010`, which looks exactly like a refused
# token; naming the client avoids that false alarm. The launcher and the app
# already send their own names, so customers are not affected.
HEADERS = {"User-Agent": "slingshot-tools-release", "Accept": "*/*"}


def refuses_bad_token(public: str) -> bool:
    """The live Worker must answer a forged token with 403, not a file."""
    if not public:
        return False
    probe = f"{public}?slug=unit-converter&token=invalid"
    last = ""
    for _ in range(8):
        try:
            urllib.request.urlopen(
                urllib.request.Request(probe, headers=HEADERS), timeout=20)
            return False
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code == 403:
                return True
            # 404/5xx/1010-like edges can appear briefly during propagation.
        except Exception as e:  # noqa: BLE001
            last = str(e)[:80]
        time.sleep(3)
    if last:
        log(f"forged-token probe did not get 403 ({last})")
    return False


def health(public: str) -> dict:
    """What the live Worker says it carries, or {} when it cannot answer."""
    if not public:
        return {}
    try:
        req = urllib.request.Request(f"{public}/health", headers=HEADERS)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read(50000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def verify_live(public: str, urls: dict[str, str], expected: int,
                *, attempts: int = 12, pause: int = 5) -> tuple[bool, str]:
    """The deployed bundle must serve exactly the links just written.

    A deploy can exit 0 and still leave an older script live, and a fresh
    upload takes a few seconds to reach every edge. Checking the count and
    prefixes first, with retries, then HEADing every signed URL, turns that
    mismatch into a failed release instead of dead update buttons.
    """
    want = {url.split("token=", 1)[-1][:6] for url in urls.values()
            if "token=" in url}
    seen: dict = {}
    for attempt in range(max(1, attempts)):
        seen = health(public)
        prefixes = {str(p) for p in (seen.get("prefixes") or [])}
        same = (seen.get("tokens") == expected
                and (not prefixes or prefixes == want))
        if same:
            break
        if attempt + 1 < attempts:
            time.sleep(pause)
    else:
        log(f"the live Worker reports {seen.get('tokens')!r} token(s), "
            f"expected {expected}")
        if seen.get("prefixes"):
            log(f"live token prefixes {sorted(seen['prefixes'])} != {sorted(want)}")
        return False, "the deployed Worker does not carry this release"
    for slug, url in urls.items():
        last = ""
        for _ in range(8):
            req = urllib.request.Request(url, headers=HEADERS, method="HEAD")
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    if r.status == 200:
                        break
                    last = f"HTTP {r.status}"
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                # 403/404/5xx/429 can appear briefly while a fresh Worker deploy
                # propagates to all edges. Only fail fast on clearly wrong
                # permanent responses.
                if e.code not in (403, 404, 408, 409, 425, 429) and e.code < 500:
                    return False, f"{slug} answered HTTP {e.code}"
            except Exception as e:  # noqa: BLE001
                last = str(e)[:80]
            time.sleep(3)
        else:
            return False, f"{slug} did not serve its signed installer ({last or 'no response'})"
    return True, public


def _safe(text: str) -> str:
    """Wrangler output without anything that could be a credential."""
    token = _env("CLOUDFLARE_API_TOKEN")
    if token:
        text = text.replace(token, "***")
    text = re.sub(r"(?i)(authorization|bearer)\s*[:=]?\s*\S+",
                  r"\1 ***", text)
    return text


def deploy(entries: dict[str, dict],
           access: dict[str, dict] | None = None) -> tuple[bool, str]:
    """Deploy the Worker with these bytes and their capability tokens.

    One installer per deploy: bundling multiple 13+ MB EXEs as base64 in a
    single Worker exceeds Cloudflare's uncompressed script size limit.
    """
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
        if not _env(name):
            return False, f"{name} is missing; the Worker was not deployed"
    if len(entries) != 1:
        return False, "deploy expects exactly one installer bundle"
    slug = str(next(iter(entries.values())).get("slug") or "app")
    name = worker_name_for(slug)
    with tempfile.TemporaryDirectory(prefix="slingshot-worker-") as raw:
        work = Path(raw)
        shutil.copy2(WORKER, work / "worker.js")
        (work / "releases.js").write_text(module_source(entries, access),
                                          encoding="utf-8")
        (work / "wrangler.toml").write_text(config_for(slug), encoding="utf-8")
        config = str(work / "wrangler.toml")
        npx = shutil.which("npx") or "npx"
        log(f"npx={npx}; worker={name}; {len(entries)} installer(s), "
            f"{len(access or {})} token(s), "
            f"releases.js={(work / 'releases.js').stat().st_size} B")
        code, out = _npx(["deploy", "--config", config])
        for line in _safe(out).splitlines()[-30:]:
            if line.strip():
                log(f"wrangler| {line.strip()[:320]}")
        if code != 0:
            return False, f"deploy failed with exit {code}"
    public = public_url(name)
    if not public:
        return True, ("the Worker is live, but its public URL could not be "
                      "read; open the Cloudflare Workers dashboard and copy it")
    if not refuses_bad_token(public):
        return False, f"{public} did not refuse a forged token"
    return True, public


def publish(apps: list | None = None, *, summaries: dict | None = None,
            summary: dict | None = None) -> int:
    """Embed current builds, sign links and write the manifest.

    Each app is deployed as its own Worker because one bundle containing
    multiple 13+ MB base64 EXEs exceeds Cloudflare's script size limit.
    """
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

    summaries = summaries or {}
    state = us.load()
    urls: dict[str, str] = {}
    published = 0
    for key, item in entries.items():
        one = {key: item}
        access = token_map(one)
        ok, detail = deploy(one, access)
        if not ok:
            log(detail)
            return 1
        public = detail.rstrip("/") if detail.startswith("http") else public_url(worker_name_for(str(item["slug"])))
        if not public:
            log("could not resolve public Worker URL; manifest not written")
            return 1
        token = next(iter(access))
        slug = str(item["slug"])
        version = str(item["version"])
        url = release_links.signed_url(public, slug, token)
        live, why = verify_live(public, {slug: url}, 1)
        if not live:
            log(why + "; the update manifest was not written")
            return 1
        urls[slug] = url
        note = summaries.get(slug) or summary or {}
        us.set_app_update(
            state, slug, version=version,
            title=str(note.get("title") or f"{slug} update"),
            description=str(note.get("description") or
                            "A new feature is ready to install."),
            notes=list(note.get("notes") or [])[:8],
            download_url=url, restart_required=True)
        published += 1

    if not us.save(state):
        return 1
    if not us.publish_public(state):
        return 1
    log(f"published {published} signed update link(s) across per-app Workers")
    return 0


def main() -> int:
    return publish()


if __name__ == "__main__":
    raise SystemExit(main())
