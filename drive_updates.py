"""Private Google Drive storage for paid update installers.

A public link to a paid installer gives the app away to everybody. This module
keeps the EXEs in a private Drive folder owned by a service account and puts
only a short-lived signed link in the public update manifest:

    app -> signed endpoint -> check HMAC -> Google Drive -> EXE

The signed check lives in update_worker/worker.js. The token names one file and
one version and expires; old files are deleted after a small number of
releases so the free 15 GB quota is not slowly eaten by every build. The token
is release-scoped, not per-buyer: it stops casual hotlinking and stale builds,
but a per-buyer licence check would need the store to hand the app a licence key.

No credential is ever printed or written to the repo. Missing secrets mean the
lane skips Drive and leaves the manifest's download URL unchanged.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

import update_state as us

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "site" / "apps.json"
PAID = ROOT / "paid"
KEEP = max(1, int((os.environ.get("SLINGSHOT_DRIVE_KEEP") or "2").strip() or 2))


def log(msg: str) -> None:
    print(f"[drive-updates] {msg}", flush=True)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def configured() -> bool:
    return all((_env("GOOGLE_SERVICE_ACCOUNT_JSON"),
                _env("GOOGLE_DRIVE_FOLDER_ID"),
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


def _service():
    """Google Drive client, imported only when a real upload is requested."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    raw = _env("GOOGLE_SERVICE_ACCOUNT_JSON")
    try:
        info = json.loads(raw)
    except ValueError as e:
        raise ValueError("the service account secret is not JSON") from e
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/drive.file"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _version_of(name: str) -> tuple[int, int, int]:
    return us.parse(name)


def prune_old(service, folder_id: str, slug: str, keep: int = KEEP) -> list:
    """Delete this app's old installers, never another app's files."""
    safe = re.escape(str(slug))
    pattern = re.compile(rf"^{safe}-\d+\.\d+\.\d+.*\.exe$", re.I)
    got = service.files().list(
        q=f"'{folder_id}' in parents and trashed = false",
        fields="files(id,name,createdTime)", pageSize=200).execute()
    files = [f for f in (got.get("files") or [])
             if isinstance(f, dict) and pattern.match(str(f.get("name") or ""))]
    files.sort(key=lambda f: (_version_of(str(f.get("name") or "")),
                              str(f.get("createdTime") or "")), reverse=True)
    gone = []
    for old in files[keep:]:
        service.files().delete(fileId=old["id"]).execute()
        gone.append(str(old.get("name") or ""))
    if gone:
        log(f"deleted {len(gone)} old installer(s) for {slug}")
    return gone


def upload_installer(service, folder_id: str, exe: Path, slug: str,
                     version: str) -> str:
    """Put one real installer in the private folder and return its file id."""
    from googleapiclient.http import MediaFileUpload

    if not exe.is_file() or exe.stat().st_size < 50_000:
        raise ValueError(f"{exe.name} is not a real installer")
    head = exe.read_bytes()[:200_000]
    if not head.startswith(b"MZ") or b"Nullsoft" not in head:
        raise ValueError(f"{exe.name} is not an NSIS installer")
    prune_old(service, folder_id, slug)
    name = f"{slug}-{version}-{int(time.time())}.exe"
    meta = {"name": name, "parents": [folder_id],
            "description": "Slingshot Tools paid update installer"}
    media = MediaFileUpload(str(exe), mimetype="application/octet-stream",
                            resumable=True)
    made = service.files().create(body=meta, media_body=media,
                                  fields="id").execute()
    file_id = str(made.get("id") or "")
    if not file_id:
        raise RuntimeError("Drive did not return a file id")
    log(f"stored {slug} {version} in the private folder")
    return file_id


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
        log("Drive secrets or endpoint missing; no update was announced")
        return 1
    if apps is None:
        try:
            apps = json.loads(CATALOG.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log(f"cannot read the catalog: {e}")
            return 1
    service = _service()
    folder = _env("GOOGLE_DRIVE_FOLDER_ID")
    state = us.load()
    summary = summary or {}
    done = 0
    for slug, exe in installers(apps).items():
        version = str(next((a.get("version") or "1.0.0" for a in apps
                            if isinstance(a, dict) and a.get("slug") == slug),
                           "1.0.0"))
        try:
            file_id = upload_installer(service, folder, exe, slug, version)
            token = signed_token(slug, version, file_id)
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
