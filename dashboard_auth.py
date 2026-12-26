"""Local-only dashboard access token.

The dashboard is private. The server refuses requests without this token.
The token is stored in a local gitignored file so only this PC/user can use
the tool that opens it.
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SECRET_FILE = ROOT / "data" / "dashboard_secret.json"


def _load() -> dict:
    try:
        data = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_or_create_token() -> str:
    data = _load()
    token = str(data.get("token") or "").strip()
    if len(token) >= 24:
        return token
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    SECRET_FILE.write_text(json.dumps({"token": token}, indent=2) + "\n", encoding="utf-8")
    return token


def verify(token: str) -> bool:
    expected = get_or_create_token()
    got = str(token or "").strip()
    return bool(got) and secrets.compare_digest(got, expected)
