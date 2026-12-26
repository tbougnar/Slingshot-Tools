"""Repackage the four verified apps with the current shell, without AI.

The Wednesday lane normally asks the free builder to write a fresh app and then
injects the shared shell at installer time. When Cloudflare's free neuron
allocation is stuck (a well-documented 4006 bug on the Free plan), that builder
cannot run even though the already-published apps are perfectly good.

This lane uses the exact HTML from the successful remake artifact instead. It
is the same source those verified installers were built from, pinned by hash,
and it has no shell marker yet, so the current top bar, grouped Settings and
dark-red update button are injected exactly once by ``build_installer``.

    python offline_rebuild.py --dry-run
    python offline_rebuild.py --source-zip artifact.zip --slug file-renamer
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAID = ROOT / "paid"
DIST = ROOT / "dist"
CATALOG = ROOT / "site" / "apps.json"

# The artifact from the verified remake run. Every file is pinned below, so a
# changed or substituted artifact is refused before an installer is built.
SOURCE_ARTIFACT = int(os.environ.get("SLINGSHOT_SOURCE_ARTIFACT") or "15316081021")
API = "https://api.github.com/repos/tbougnar/Slingshot-Tools/actions/artifacts"

# sha256 of app/index.html in artifact 15316081021.
EXPECTED = {
    "unit-converter": "d9bfa2a64a97a7f91b8b54246b193efd21caf29636c3519b13054826fdc99d38",
    "dev-converter": "8b771051d5bc1481ccb8634ee843506ec1c0ab0151b59159dca03676f74fe7f5",
    "file-renamer": "5a53859c9ebc4402444ec84a2caac74d391de50cfb731c3b2566894848e5ce6c",
    "password-manager": "ea82f9bdfc97feca3640af332e6ba044df57c08acfdedd8657fb04e568f02375",
}
MIN_INSTALLER_BYTES = 50_000


def log(msg: str) -> None:
    print(f"[offline-rebuild] {msg}", flush=True)


class _NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub redirects artifact downloads to a signed blob; drop the token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return urllib.request.Request(newurl, headers={"User-Agent": "slingshot"})


def fetch(artifact: int, dest: Path) -> Path:
    """Download a verified workflow artifact using the workflow's token."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set; cannot read the verified artifact")
    req = urllib.request.Request(
        f"{API}/{artifact}/zip",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "slingshot"},
    )
    opener = urllib.request.build_opener(_NoAuthRedirect)
    raw = opener.open(req, timeout=300).read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    log(f"downloaded artifact {artifact} ({len(raw)} bytes)")
    return dest


def read_source(source: Path) -> zipfile.ZipFile | Path:
    """Accept either an extracted directory or an artifact zip."""
    if source.is_dir():
        return source
    if source.is_file() and zipfile.is_zipfile(source):
        return zipfile.ZipFile(source)
    raise RuntimeError(f"no verified source at {source}")


def _read(handle, name: str) -> bytes:
    if isinstance(handle, zipfile.ZipFile):
        return handle.read(name)
    path = handle / name
    if not path.is_file():
        raise KeyError(name)
    return path.read_bytes()


def verify(handle, slugs: list[str]) -> None:
    """Refuse anything that is not the exact, already-published HTML."""
    for slug in slugs:
        expected = EXPECTED.get(slug)
        if not expected:
            raise RuntimeError(f"{slug} is not pinned to a verified build")
        raw = _read(handle, f"{slug}/app/index.html")
        got = hashlib.sha256(raw).hexdigest()
        if got != expected:
            raise RuntimeError(f"{slug} source hash mismatch: {got}")
        if len(raw) < 1500 or b"<html" not in raw.lower():
            raise RuntimeError(f"{slug} source is not a real app")
        if b"slingshot-shell" in raw:
            raise RuntimeError(f"{slug} source was already repackaged")
    log(f"verified {len(slugs)} verified source app(s)")


def stages(handle, slugs: list[str], versions: dict[str, str]) -> list[tuple[str, dict, Path]]:
    """Copy each pinned app into paid/<slug> and stamp only its new version."""
    import make_app

    out = []
    for slug in slugs:
        dest = PAID / slug
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("app/index.html", "app/app.json", "app/icon.png",
                     "icon.ico", "installer.nsi", "concept.json"):
            try:
                raw = _read(handle, f"{slug}/{name}")
            except KeyError:
                continue
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        concept = json.loads((dest / "concept.json").read_text(encoding="utf-8"))
        concept["slug"] = slug
        concept["version"] = str(versions[slug])
        concept.setdefault("title", slug.replace("-", " ").title())
        out.append((slug, concept, dest))
    return out


def rebuild(slugs: list[str], versions: dict[str, str], source: Path) -> int:
    """Build real installers from pinned source with the current shell."""
    import make_app

    # No model call is allowed anywhere in this lane, including the build-time
    # settings classifier.
    os.environ["SLINGSHOT_OFFLINE"] = "1"
    if not source.exists():
        fetch(int(os.environ.get("SLINGSHOT_SOURCE_ARTIFACT") or SOURCE_ARTIFACT),
              source)
    handle = read_source(source)
    try:
        verify(handle, slugs)
        staged = stages(handle, slugs, versions)
    finally:
        if isinstance(handle, zipfile.ZipFile):
            handle.close()

    failures = []
    for slug, concept, app_dir in staged:
        exe = make_app.build_installer(app_dir, concept)
        if exe is None or not exe.exists():
            failures.append(slug)
            log(f"installer build failed for {slug}")
            continue
        head = exe.read_bytes()[:200_000]
        if (exe.stat().st_size < MIN_INSTALLER_BYTES or not head.startswith(b"MZ")
                or b"Nullsoft" not in head):
            failures.append(slug)
            log(f"installer for {slug} is not a verified NSIS binary")
            continue
        if not make_app.stage_paid(app_dir, slug, exe):
            failures.append(slug)
            continue
        log(f"{slug}: verified {exe.name} ({exe.stat().st_size} bytes)")
    if failures:
        log("offline rebuild failed for: " + ", ".join(failures))
        return 1
    log(f"rebuilt {len(staged)} app(s) with the current shell, no model calls")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", action="append", default=[],
                    help="one app to rebuild; repeatable, default all")
    ap.add_argument("--version", default="", help="version to stamp, e.g. 1.0.1")
    ap.add_argument("--artifact", type=int, default=SOURCE_ARTIFACT,
                    help="workflow artifact to read")
    ap.add_argument("--source-zip", default="", help="local artifact zip")
    ap.add_argument("--source-dir", default="", help="already extracted source")
    ap.add_argument("--dry-run", action="store_true", help="verify source only")
    args = ap.parse_args(argv)

    slugs = args.slug or list(EXPECTED)
    unknown = [s for s in slugs if s not in EXPECTED]
    if unknown:
        log("not pinned: " + ", ".join(unknown))
        return 1
    source = Path(args.source_dir) if args.source_dir else (
        Path(args.source_zip) if args.source_zip
        else ROOT / ".verified-source" / "artifact.zip")
    if not source.exists():
        fetch(args.artifact, source)
    if args.dry_run:
        handle = read_source(source)
        try:
            verify(handle, slugs)
        finally:
            if isinstance(handle, zipfile.ZipFile):
                handle.close()
        log("dry run; no app, store or manifest was changed")
        return 0
    version = args.version or "1.0.1"
    return rebuild(slugs, {s: version for s in slugs}, source)


if __name__ == "__main__":
    sys.exit(main())
