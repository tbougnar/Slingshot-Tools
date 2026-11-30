"""Signed, release-scoped links shared by every private release store.

A public link to a paid installer gives the app away to everybody. The stores
keep the EXE private and put only a short-lived signed link in the public
manifest:

    app -> signed endpoint -> HMAC check -> private bytes -> EXE

The token names one release and expires. It is release-scoped, not per-buyer:
it stops casual hotlinking and stale builds, but a per-buyer licence check
would need the store to hand the app a licence key, which itch.io and Payhip do
not currently do.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from urllib.parse import quote


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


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
