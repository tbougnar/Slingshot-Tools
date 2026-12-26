"""One HTTP path for the AI calls that still use an OpenAI-shaped transport.

Free Claude Code (local 127.0.0.1:8082) is selected first when it is
installed, then Cloudflare Workers AI when its token and account id are
present. Both expose OpenAI-compatible endpoints; providers.py remains the
authority for role chains and for the secondary fallback lanes.
"""
from __future__ import annotations

import json
import os


def backend() -> tuple[str, str]:
    """(base, key) for the primary backend. No Groq fallback."""
    try:
        import fcc_cli
        import providers
        if providers._fcc_available():
            if fcc_cli.status() is None:
                fcc_cli.start_server()
            return f"{fcc_cli.BASE}/v1", fcc_cli.TOKEN
    except Exception:  # noqa: BLE001
        pass
    token, account = "", ""
    try:
        import providers
        token, account = providers.cloudflare_credential()
    except Exception:  # noqa: BLE001
        pass
    if token and account:
        return (f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
                token)
    or_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if or_key:
        return "https://openrouter.ai/api/v1", or_key
    raise RuntimeError("no model provider is configured")


def key() -> str:
    return backend()[1]


def _headers() -> dict:
    base, _ = backend()
    h = {
        "Authorization": f"Bearer {key()}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "keep-alive",
    }
    if "openrouter.ai" in base:
        h["HTTP-Referer"] = "https://tbougnar.github.io/Slingshot-Tools/"
        h["X-Title"] = "Slingshot Tools"
    return h


def _read(resp) -> bytes:
    """urllib does not decompress, so a gzipped reply has to be handled here."""
    import gzip as _gz
    import zlib as _zl
    raw = resp.read()
    enc = (resp.headers.get("Content-Encoding") or "").lower()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        try:
            raw = _gz.decompress(raw)
        except Exception:  # noqa: BLE001
            try:
                raw = _zl.decompress(raw, 16 + _zl.MAX_WBITS)
            except Exception:  # noqa: BLE001
                pass
    return raw


def post(path: str, payload: dict, timeout: int = 180) -> dict:
    import requests
    base, _ = backend()
    r = requests.post(base + path, headers=_headers(), data=json.dumps(payload),
                      timeout=timeout)
    if r.status_code != 200:
        # The provider explains refusals in the body (token limits, rate
        # limits, retired models). Losing that turns every fault into
        # "nothing came back".
        raise RuntimeError(f"ai {path} -> {r.status_code}: {r.text[:500]}")
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        raise RuntimeError(
            f"ai {path} returned non-JSON ({r.headers.get('Content-Type')}): "
            f"{r.text[:200]}") from None


def get(path: str, timeout: int = 60) -> dict:
    import requests
    base, _ = backend()
    r = requests.get(base + path, headers=_headers(), timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"ai {path} -> {r.status_code}: {r.text[:500]}")
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        raise RuntimeError(
            f"ai {path} returned non-JSON ({r.headers.get('Content-Type')}): "
            f"{r.text[:200]}") from None


def models() -> list[str]:
    base, _ = backend()
    if "cloudflare" in base:
        import providers
        return providers.cloudflare_models()
    return sorted(m["id"] for m in get("/models").get("data", []))


def _groq_reasoning(model: str) -> bool:
    """Does this Groq model accept reasoning_effort?"""
    low = (model or "").lower()
    return any(s in low for s in ("gpt-oss", "qwen", "deepseek", "kimi",
                                   "reasoning"))


def chat(model: str, system: str, user: str, temperature: float = 0.2,
         max_tokens: int = 6000, reasoning: bool = False) -> str:
    payload = {
        "model": model, "temperature": temperature, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    if not reasoning and "api.groq.com" in backend()[0] \
            and _groq_reasoning(model):
        payload["reasoning_effort"] = "low"
    d = post("/chat/completions", payload)
    return d["choices"][0]["message"]["content"] or ""
