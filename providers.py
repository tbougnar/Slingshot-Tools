"""One place that talks to any model provider.

Cloudflare Workers AI is the primary backend. The old OpenRouter models are
kept, not deleted: they are the secondary lane. When a Cloudflare model is
deprecated, refuses a free-plan request or hits a daily/neuron limit, the next
candidate receives a short handoff describing what the earlier model already
changed, so the job continues instead of starting over.

The roles are enforced here rather than left to each caller:

  builder   Qwen2.5-Coder 32B on Cloudflare. It writes and remakes apps.
  updater   GPT-OSS-20B, then Gemma/Mistral. Writes update wording only.
  debug     Llama 3.3 70B, Qwen 3.8 27B, Mistral, Gemma, GPT-OSS-20B.
            They diagnose and patch, never write a new app or an update.
  chat      The same lightweight models, for ordinary copy jobs.
  vision    Image-capable models for the design gate.

Groq is deliberately never selected. A stray key cannot move a job onto a
retired key or a different set of model ids.

Callers should use:

  compat()          the primary OpenAI-compatible backend
  model_chain()     the models to try, best first, for a role
  best_model()      one safe model id for a role
  chat()/vision()   role-enforced calls with secondary handoff
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

# The old 180s client timeout cut a long generation while the provider was
# still thinking; the next app then hit a reservation/in-flight error. A long
# timeout keeps the client alive until the model actually answers.
TIMEOUT = 600
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36")
ROOT = Path(__file__).resolve().parent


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


def _post(url: str, payload: dict, headers: dict, timeout: int = TIMEOUT) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", BROWSER_UA)
    req.add_header("Accept", "application/json")
    req.add_header("Accept-Encoding", "identity")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = _read(r).decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        raise RuntimeError(f"non-JSON reply: {raw[:200]}") from None


def _account(d: dict, model: str, provider: str) -> None:
    """Providers report usage; record it so the run knows its budget."""
    try:
        import tokenmeter
    except ImportError:
        return
    u = d.get("usage") or {}
    tokenmeter.add(int(u.get("prompt_tokens") or 0),
                   int(u.get("completion_tokens") or 0), model, provider)


def _account_gemini(d: dict, model: str) -> None:
    try:
        import tokenmeter
    except ImportError:
        return
    m = d.get("usageMetadata") or {}
    tokenmeter.add(int(m.get("promptTokenCount") or 0),
                   int(m.get("candidatesTokenCount") or 0), model, "gemini")


def _get(url: str, headers: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", BROWSER_UA)
    req.add_header("Accept", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(_read(r).decode("utf-8", "replace"))


try:
    import fcc_cli
except Exception:  # noqa: BLE001
    fcc_cli = None  # type: ignore[assignment]


def _fcc_available() -> bool:
    """True when the local Free Claude Code server can be used on this PC."""
    if (os.environ.get("SLINGSHOT_NO_FCC") or "").strip().lower() in ("1", "true", "yes"):
        return False
    try:
        return bool(fcc_cli and fcc_cli.available())
    except Exception:  # noqa: BLE001
        return False

# The Owners Monitor chat and app maker use Free Claude Code, the local AI
# gateway on this PC (127.0.0.1:8082 only). Its free provider keys live in
# ~/.fcc/.env and are managed in its Admin UI. No key is needed here.
DEFAULT_TIMEOUT = 45


def _load_env_file() -> None:
    """Read simple KEY=VALUE lines from slingshot_tools/.env once."""
    env_file = ROOT / ".env"
    try:
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


_load_env_file()


def assistant_base() -> str:
    return f"{(os.environ.get('FCC_BASE_URL') or FCC_BASE).strip().rstrip('/')}/v1"


def _fcc_status() -> dict | None:
    try:
        return fcc_cli.status() if fcc_cli else None
    except Exception:  # noqa: BLE001
        return None


def assistant_model() -> str:
    st = _fcc_status() or {}
    model = str(st.get("model") or "").strip()
    if model:
        return model
    return (os.environ.get("FCC_MODEL") or FCC_DEFAULT_MODEL).strip() or FCC_DEFAULT_MODEL


def assistant_models() -> list[str]:
    return [assistant_model()]


def ai_status(timeout: float = 5.0) -> dict:
    """Status for the dashboard AI chip. Free Claude Code runs on this PC."""
    status = {
        "provider": "free-claude-code",
        "backend": "fcc",
        "model": assistant_model(),
        "url": fcc_cli.BASE if fcc_cli else "http://127.0.0.1:8082",
        "state": "offline",
        "ready": False,
        "loaded": False,
        "message": "Free Claude Code is not running. Start it with fcc-server.",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    st = _fcc_status()
    if st is None and fcc_cli is not None and _fcc_available():
        try:
            if fcc_cli.start_server():
                st = fcc_cli.status()
        except Exception:  # noqa: BLE001
            st = None
    if isinstance(st, dict):
        provider = str(st.get("provider") or "local")
        model = str(st.get("model") or assistant_model())
        status.update(state="ready", ready=True, loaded=True, model=model,
                      provider_name=provider, version="Free Claude Code",
                      message=(f"Free Claude Code is ready on this PC "
                               f"({provider} / {model}). No API key needed."))
    return status


def assistant_chat(messages: list[dict], temperature: float = 0.2,
                   max_tokens: int | None = 1200,
                   timeout: int | None = None) -> str:
    """Ask Free Claude Code (local server) with the full message list."""
    if fcc_cli is None or not fcc_cli.available():
        raise RuntimeError("Free Claude Code is not installed. Start it with fcc-server.")
    system = "\n\n".join(
        str(m.get("content") or "") for m in (messages or [])
        if isinstance(m, dict) and m.get("role") == "system").strip()
    user = "\n\n".join(
        str(m.get("content") or "") for m in (messages or [])
        if isinstance(m, dict) and m.get("role") != "system").strip()
    if not user:
        raise RuntimeError("Free Claude Code got an empty prompt")
    wait = max(60, int(timeout or DEFAULT_TIMEOUT))
    return fcc_cli.ask(user, system=system, timeout=wait, max_tokens=max_tokens)


def assistant_chat_system(system: str, user: str, temperature: float = 0.2,
                          max_tokens: int | None = 1200,
                          timeout: int | None = None) -> str:
    """One system message plus one user message to Free Claude Code."""
    return assistant_chat(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        temperature=temperature, max_tokens=max_tokens, timeout=timeout)


# -------------------------------------------------------------- backends
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
GROQ_BASE = "https://api.groq.com/openai/v1"  # legacy only; never selected
CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4"
CLOUDFLARE_OPENAI_BASE = f"{CLOUDFLARE_API_BASE}/accounts/{{account}}/ai/v1"

# Free Claude Code (FCC) is the local AI gateway on this PC. Its server listens
# on 127.0.0.1:8082 only. FCC picks the provider and model from the free keys
# saved in ~/.fcc/.env, so one model id here is enough.
FCC_BASE = (os.environ.get("FCC_BASE_URL") or "http://127.0.0.1:8082").rstrip("/")
FCC_DEFAULT_MODEL = "free-claude-code"

# Live-checked on 2026-11-29 against the supplied Cloudflare account. The
# newer Qwen A3B, DeepSeek and GLM-5 ids are either deprecated or paid-plan
# only, so Qwen2.5-Coder 32B is the strongest free coding model on this account.
DEVELOPER_MODEL = "@cf/qwen/qwen2.5-coder-32b-instruct"
UPDATER_MODELS = (
    "@cf/openai/gpt-oss-20b",
    "@cf/google/gemma-4-26b-a4b-it",
    "@cf/mistralai/mistral-small-3.1-24b-instruct",
)
DEBUG_MODELS = (
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "@cf/qwen/qwen3.8-27b",
    "@cf/openai/gpt-oss-120b",
    "@cf/zai-org/glm-4.7-flash",
    "@cf/meta/llama-3.2-3b-instruct",
)
VISION_MODELS = (
    "@cf/meta/llama-4-scout-17b-16e-instruct",
    "@cf/mistralai/mistral-small-3.1-24b-instruct",
)

# The old developer chain. Still present as secondary update makers, never as
# the primary builder. They write update titles, notes and trailer lines only.
OLD_DEVELOPERS = (
    "baidu/ernie-5.5-flash-preview:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "inclusionai/ling-3.2-flash:free",
)

# Everyone else on OpenRouter stays as a secondary debugger/chat/vision lane.
REMAINING_MODELS = (
    "recursive/flint-v1.0:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "particle-ai/particle-1:free",
)

# The old OpenRouter developer, kept only as a secondary builder for the
# handoff lane. It must never be tried before the Cloudflare coder.
SECONDARY_DEVELOPER_MODEL = "qwen/qwen3-coder"

CLOUDFLARE_CHAINS = {
    "builder": (DEVELOPER_MODEL,),
    "updater": UPDATER_MODELS,
    "debug": DEBUG_MODELS,
    "chat": DEBUG_MODELS,
    "vision": VISION_MODELS,
}
OPENROUTER_CHAINS = {
    "builder": (SECONDARY_DEVELOPER_MODEL,),
    "updater": OLD_DEVELOPERS,
    "debug": REMAINING_MODELS,
    "chat": REMAINING_MODELS,
    "vision": ("nvidia/nemotron-3.5-super-vl:free",
               "google/gemma-4-31b-it:free",
               "google/gemma-4-26b-a4b-it:free",
               "particle-ai/particle-1:free"),
}
GROQ_CHAINS = {role: () for role in CLOUDFLARE_CHAINS}
FCC_CHAINS = {
    "builder": (FCC_DEFAULT_MODEL,),
    "updater": (FCC_DEFAULT_MODEL,),
    "debug": (FCC_DEFAULT_MODEL,),
    "chat": (FCC_DEFAULT_MODEL,),
    "vision": (),  # the text route only; vision stays on Cloudflare/OpenRouter
}
ROLES = ("builder", "updater", "debug", "chat", "vision")


def cloudflare_credential() -> tuple[str, str]:
    """(token, account) without ever printing or storing either."""
    token = ((os.environ.get("CLOUDFLARE_API_TOKEN")
              or os.environ.get("CLOUDFLARE_AUTH_TOKEN")
              or os.environ.get("CF_API_TOKEN") or "").strip())
    account = ((os.environ.get("CLOUDFLARE_ACCOUNT_ID")
                or os.environ.get("CF_ACCOUNT_ID") or "").strip())
    return token, account


def cloudflare_available() -> bool:
    token, account = cloudflare_credential()
    return bool(token and account)


def cloudflare_base() -> str:
    _, account = cloudflare_credential()
    return f"{CLOUDFLARE_API_BASE}/accounts/{account}/ai/run"


def cloudflare_openai_base() -> str:
    _, account = cloudflare_credential()
    return CLOUDFLARE_OPENAI_BASE.format(account=account)


def cloudflare_models() -> list[str]:
    """The Workers AI catalogue endpoint is not readable with all tokens.

    The chains are live-checked and pinned here instead, so a listing failure
    cannot quietly widen a role or pull in a deprecated model.
    """
    return list(dict.fromkeys(m for chain in CLOUDFLARE_CHAINS.values()
                              for m in chain))


def _cloudflare_reply(d: dict) -> str:
    result = d.get("result") or {}
    choices = result.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content
    response = result.get("response")
    if isinstance(response, str) and response.strip():
        return response
    return ""


def cloudflare_chat(model: str, system: str, user: str, temperature: float,
                    max_tokens: int) -> str:
    token, _ = cloudflare_credential()
    payload = {
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    d = _post(f"{cloudflare_base()}/{model}", payload,
              {"Authorization": f"Bearer {token}"})
    result = d.get("result") or {}
    _account({"usage": result.get("usage") or {}}, model, "cloudflare")
    return _cloudflare_reply(d)


def compat() -> tuple[str, str, str, dict]:
    """Primary backend: (name, base, key, chains).

    Free Claude Code (local 127.0.0.1:8082) wins whenever it is installed.
    Cloudflare Workers AI stays the next choice and still owns vision;
    OpenRouter remains the last handoff lane. A provider is selected only when
    it is configured.
    """
    if _fcc_available():
        return "fcc", assistant_base(), "freecc", FCC_CHAINS
    token, account = cloudflare_credential()
    if token and account:
        return "cloudflare", cloudflare_base(), token, CLOUDFLARE_CHAINS
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        return "openrouter", OPENROUTER_BASE, key, OPENROUTER_CHAINS
    raise SystemExit("no model provider is configured")


def configured() -> bool:
    """True when a primary backend can actually be reached."""
    return (_fcc_available() or cloudflare_available()
            or bool((os.environ.get("OPENROUTER_API_KEY") or "").strip()))


def model_chain(role: str = "chat") -> list[str]:
    """Model ids to try, best first, for this role.

    The pin is deliberately limited to ``chat``: a variable meant for small
    copy jobs must never replace the developer, an update maker, a debugger or
    a vision model.
    """
    name, _, _, chains = compat()
    if role == "vision" and name == "fcc":
        token, account = cloudflare_credential()
        if token and account:
            return list(CLOUDFLARE_CHAINS["vision"])
        if openrouter_available():
            return list(OPENROUTER_CHAINS["vision"])
        return []
    chain = list(chains.get(role) or chains["chat"])
    if role == "chat":
        var = ("CLOUDFLARE_CHAT_MODEL" if name == "cloudflare"
               else "FCC_MODEL" if name == "fcc"
               else "OPENROUTER_CHAT_MODEL")
        pinned = (os.environ.get(var) or "").strip()
        if pinned:
            chain = [pinned] + [m for m in chain if m != pinned]
    return chain


def default_model(role: str = "chat") -> str:
    return model_chain(role)[0]


def _is_model_not_found(code: int, body: str) -> bool:
    low = (body or "").lower()
    return (code in (404, 410) or "model_not_found" in low
            or "not a valid model" in low or "has been deprecated" in low
            or "no route for that uri" in low)


def _is_model_plan_skip(code: int, body: str) -> bool:
    """A 403 that means 'this model, not this key' on Cloudflare."""
    low = (body or "").lower()
    return code == 403 and any(s in low for s in (
        "not available on the workers free plan", "upgrade to access",
        "not allowed to access", "paid access required"))


def _is_daily_cap(body: str) -> bool:
    low = (body or "").lower()
    return any(s in low for s in ("free-models-per-day", "per-day", "per day",
                                   "daily limit", "tokens per day", "tpd",
                                   "daily neuron", "neuron allocation",
                                   "daily free allocation", "free allocation",
                                   "used up your daily", "workers paid plan",
                                   "quota", "usage cap", "limit reached"))


def is_daily_cap(body: str) -> bool:
    """Public form for callers outside this module, so the phrase list has one home."""
    return _is_daily_cap(body)


# -------------------------------------------------------------- providers
def groq_available() -> bool:
    return bool((os.environ.get("GROQ_API_KEY") or "").strip())


def groq_models() -> list[str]:
    key = os.environ["GROQ_API_KEY"].strip()
    d = _get(f"{GROQ_BASE}/models", {"Authorization": f"Bearer {key}"})
    out = sorted(m["id"] for m in d.get("data", []))
    chat = [m for m in out if any(s in m for s in
                                   ("gpt-oss", "qwen", "llama-3.3", "kimi", "mistral"))]
    return chat or out


def _groq_reasoning(model: str) -> bool:
    low = (model or "").lower()
    return any(s in low for s in ("gpt-oss", "qwen", "deepseek", "kimi",
                                   "reasoning"))


def groq_chat(model: str, system: str, user: str, temperature: float,
              max_tokens: int) -> str:
    key = os.environ["GROQ_API_KEY"].strip()
    payload = {"model": model, "temperature": temperature,
               "max_tokens": max_tokens,
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}]}
    if _groq_reasoning(model):
        payload["reasoning_effort"] = "low"
    d = _post(f"{GROQ_BASE}/chat/completions", payload,
              {"Authorization": f"Bearer {key}"})
    _account(d, model, "groq")
    return d["choices"][0]["message"]["content"] or ""


def gemini_available() -> bool:
    return bool((os.environ.get("GEMINI_API_KEY") or "").strip()
                or (os.environ.get("GOOGLE_API_KEY") or "").strip())


def gemini_models() -> list[str]:
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")).strip()
    d = _get(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", {})
    out = []
    for m in d.get("models", []):
        name = m.get("name", "")
        if "generateContent" in str(m.get("supportedGenerationMethods", [])):
            out.append(name.split("/")[-1])
    return sorted(out)


def gemini_chat(model: str, system: str, user: str, temperature: float,
                max_tokens: int) -> str:
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")).strip()
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={key}")
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": temperature,
                             "maxOutputTokens": max_tokens},
    }
    d = _post(url, payload, {})
    parts = (d.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    _account_gemini(d, model)
    return "".join(p.get("text", "") for p in parts)


def openrouter_available() -> bool:
    return bool((os.environ.get("OPENROUTER_API_KEY") or "").strip())


def openrouter_models() -> list[str]:
    key = os.environ["OPENROUTER_API_KEY"].strip()
    d = _get(f"{OPENROUTER_BASE}/models",
             {"Authorization": f"Bearer {key}"})
    return sorted(m["id"] for m in d.get("data", []))


def openrouter_chat(model: str, system: str, user: str, temperature: float,
                    max_tokens: int) -> str:
    key = os.environ["OPENROUTER_API_KEY"].strip()
    payload = {"model": model, "temperature": temperature,
               "max_tokens": max_tokens,
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}]}
    d = _post(f"{OPENROUTER_BASE}/chat/completions", payload,
              {"Authorization": f"Bearer {key}",
               "HTTP-Referer": "https://tbougnar.github.io/Slingshot-Tools/",
               "X-Title": "Slingshot Tools"})
    choices = d.get("choices") or []
    if not choices or "message" not in choices[0]:
        raise RuntimeError(f"OpenRouter reply without choices: {str(d)[:500]}")
    _account(d, model, "openrouter")
    return choices[0]["message"].get("content") or ""


# -------------------------------------------------------- free claude code

def fcc_available() -> bool:
    return _fcc_available()


def fcc_models() -> list[str]:
    st = _fcc_status() or {}
    model = str(st.get("model") or "").strip()
    return [model] if model else [FCC_DEFAULT_MODEL]


def fcc_chat(model: str, system: str, user: str, temperature: float,
             max_tokens: int) -> str:
    """Send a role request through the local Free Claude Code server."""
    if fcc_cli is None or not fcc_cli.available():
        raise RuntimeError("Free Claude Code is not installed. Start it with fcc-server.")
    return fcc_cli.ask(user, system=system, timeout=TIMEOUT, max_tokens=max_tokens)


def cerebras_available() -> bool:
    return bool((os.environ.get("CEREBRAS_API_KEY") or "").strip())


def cerebras_models() -> list[str]:
    key = os.environ["CEREBRAS_API_KEY"].strip()
    d = _get("https://api.cerebras.ai/v1/models",
             {"Authorization": f"Bearer {key}"})
    return sorted(m["id"] for m in d.get("data", []))


def cerebras_chat(model: str, system: str, user: str, temperature: float,
                   max_tokens: int) -> str:
    key = os.environ["CEREBRAS_API_KEY"].strip()
    payload = {"model": model, "temperature": temperature,
               "max_tokens": max_tokens,
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}]}
    d = _post("https://api.cerebras.ai/v1/chat/completions", payload,
              {"Authorization": f"Bearer {key}"})
    _account(d, model, "cerebras")
    return d["choices"][0]["message"]["content"] or ""


# ---------------------------------------------------------------- registry
# Order matters: Free Claude Code first, Cloudflare next, OpenRouter last.
PROVIDERS = [
    ("fcc", fcc_available, fcc_models, fcc_chat),
    ("cloudflare", cloudflare_available, cloudflare_models, cloudflare_chat),
    ("openrouter", openrouter_available, openrouter_models, openrouter_chat),
]


def _by_name(name: str):
    for entry in PROVIDERS:
        if entry[0] == name:
            return entry
    return None


def _pick(names, skip: str = "") -> tuple | None:
    for name in names:
        if name == skip:
            continue
        entry = _by_name(name)
        if entry and entry[1]():
            return name, entry[2], entry[3]
    return None


def active() -> tuple:
    for name, avail, models_fn, chat_fn in PROVIDERS:
        if avail():
            return name, models_fn, chat_fn
    raise SystemExit("no model provider is configured")


def provider_name() -> str:
    return active()[0]


def for_role(role: str) -> tuple:
    """The primary backend for a job. One backend, so ids and transport agree."""
    entry = _by_name(compat()[0])
    if not entry:
        raise SystemExit("no model provider is configured")
    return entry[0], entry[2], entry[3]


def models(role: str = "debug") -> list[str]:
    """The configured models for a role, never a fallback to another role."""
    name, list_models, _ = for_role(role)
    chain = model_chain(role)
    try:
        found = list_models()
    except Exception as e:  # noqa: BLE001
        print(f"[ai] {name} could not list models: {str(e)[:120]}")
        found = []
    limit = len(chain) if role in ("builder", "debug", "chat", "vision") else 1
    if not found:
        return chain[:limit]
    usable = [m for m in chain if m in found]
    if usable:
        return usable[:limit]
    return chain[:limit]


def best_model(role: str = "debug") -> str:
    got = models(role)
    return got[0] if got else model_chain(role)[0]


def _rate_limit_wait(attempt: int) -> int:
    """How long to sit out a short 429 window before another attempt."""
    window = 60.0
    try:
        import tokenmeter
        window = float(tokenmeter.WINDOW)
    except (ImportError, AttributeError, TypeError, ValueError):
        pass
    return min(90, int(window + 5) * (attempt + 1))


def handoff_brief() -> str:
    """What the replacement model should read before it continues.

    Only sale metadata, private builds and build logs are read. Credential
    files, workflows and .env are deliberately never touched. The result is
    capped so a handoff cannot turn a small copy job into a huge prompt.
    """
    parts: list[str] = []
    catalog = ROOT / "site" / "apps.json"
    if catalog.exists():
        try:
            diff = subprocess.run(
                ["git", "diff", "--", "site/apps.json"], cwd=ROOT,
                capture_output=True, text=True, timeout=10).stdout.strip()
            if diff:
                parts.append("Catalog changes:\n" + diff[:1200])
        except Exception:  # noqa: BLE001
            pass
    paid = ROOT / "paid"
    if paid.is_dir():
        try:
            files = sorted(paid.glob("*.html"),
                           key=lambda p: p.stat().st_mtime, reverse=True)[:2]
            for p in files:
                text = p.read_text(encoding="utf-8", errors="replace")
                snippet = text[:500] + "\n...\n" + text[-500:]
                parts.append(f"Private build {p.name}:\n{snippet}")
        except Exception:  # noqa: BLE001
            pass
    logs: list[Path] = []
    generate = ROOT / "data" / "generate-log.txt"
    if generate.exists():
        logs.append(generate)
    logs.extend(sorted((ROOT / "errors").glob("remake-*.log"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:2])
    for p in logs:
        try:
            tail = "\n".join(p.read_text(encoding="utf-8",
                                         errors="replace").splitlines()[-30:])
            if tail.strip():
                parts.append(f"Build log {p.name}:\n{tail}")
        except Exception:  # noqa: BLE001
            pass
    return "\n\n".join(parts)[:3500]


def _with_handoff(system: str, user: str, handoff: str | None,
                  needed: bool) -> tuple[str, str]:
    if not needed:
        return system, user
    brief = handoff if handoff is not None else handoff_brief()
    block = ("HANDOFF FROM THE PREVIOUS MODEL: it hit a limit or a refused "
             "model. Read what it already changed below and continue from "
             "that work. Do not restart or undo it.\n")
    if brief:
        block += brief + "\n"
    return system + "\n\n" + block, user


def _secondary_candidates(role: str, primary: str):
    """Models that may take over after the primary lane fails.

    Free Claude Code falls back to Cloudflare (free allocation) and then
    OpenRouter; Cloudflare falls back to OpenRouter. SLINGSHOT_NO_SECONDARY=1
    keeps a free lane from quietly spending OpenRouter credit when the free
    model is unavailable.
    """
    if os.environ.get("SLINGSHOT_NO_SECONDARY", "").strip() in ("1", "true", "yes"):
        return []
    if primary not in ("fcc", "cloudflare"):
        return []
    out: list[tuple[str, object, str]] = []
    if primary == "fcc":
        token, account = cloudflare_credential()
        if token and account:
            out.extend(("cloudflare", cloudflare_chat, m)
                       for m in CLOUDFLARE_CHAINS.get(role, ()))
    entry = _by_name("openrouter")
    if entry and entry[1]():
        out.extend(("openrouter", entry[3], m)
                   for m in OPENROUTER_CHAINS.get(role,
                                                   OPENROUTER_CHAINS["chat"]))
    return out


def chat(model: str, system: str, user: str, temperature: float = 0.2,
         max_tokens: int = 4000, tries: int = 2, role: str = "debug",
         handoff: str | None = None) -> str:
    """Ask the role's backend; hand off to the secondary lane on a limit.

    A model id from another role is ignored: the role chain is the authority.
    The Cloudflare chain is always tried first. A per-day cap, a deprecated id
    or a free-plan refusal moves to the next candidate; after the Cloudflare
    chain is spent, the old OpenRouter models take over with a handoff brief.
    """
    try:
        name, _, send = for_role(role)
    except SystemExit as e:
        raise RuntimeError(str(e) or "no model provider is configured") from None
    chain = model_chain(role)
    if role in ("builder", "updater"):
        order = list(chain)
    else:
        order = list(dict.fromkeys([m for m in [model] + chain if m in chain]))
        if not order:
            order = list(chain)
    candidates = [(name, send, m) for m in order]
    candidates.extend(_secondary_candidates(role, name))
    last = ""
    for index, (provider, sender, m) in enumerate(candidates):
        sys_text, user_text = _with_handoff(
            system, user, handoff, needed=index > 0)
        for attempt in range(tries):
            try:
                out = sender(m, sys_text, user_text, temperature, max_tokens)
                if out:
                    return out
                last = f"{provider}:{m}: empty reply"
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                last = f"{provider}:{m}: {e.code}: {body[:200]}"
                if e.code in (401, 403) and not _is_model_plan_skip(e.code, body):
                    raise RuntimeError(f"{e.code}: {body[:200]}") from None
                if _is_model_not_found(e.code, body):
                    break
                if e.code == 429:
                    if _is_daily_cap(body):
                        break
                    time.sleep(_rate_limit_wait(attempt))
            except Exception as e:  # noqa: BLE001
                last = f"{provider}:{m}: {str(e)[:200]}"
                if _is_model_not_found(0, last):
                    break
                if "429" in last or "Rate limit" in last:
                    if _is_daily_cap(last):
                        break
                    time.sleep(_rate_limit_wait(attempt))
    raise RuntimeError(last or "no reply")


def vision(model: str, system: str, user: str, image_png: bytes,
           temperature: float = 0.2, max_tokens: int = 900, tries: int = 2,
           role: str = "vision", handoff: str | None = None) -> str:
    """Ask the role's vision backend with a screenshot attached."""
    import base64

    try:
        name, base, key, _ = compat()
    except SystemExit as e:
        raise RuntimeError(str(e) or "no model provider is configured") from None
    if name == "fcc":
        # The FCC text route has no vision model; use Cloudflare/OpenRouter.
        token, account = cloudflare_credential()
        if token and account:
            name = "cloudflare"
            base = f"{CLOUDFLARE_API_BASE}/accounts/{account}/ai/run"
            key = token
        elif openrouter_available():
            name = "openrouter"
            base = OPENROUTER_BASE
            key = os.environ["OPENROUTER_API_KEY"].strip()
        else:
            raise RuntimeError("Free Claude Code has no vision provider configured")
    b64 = base64.b64encode(image_png).decode("ascii")
    data_url = f"data:image/png;base64,{b64}"
    chain = model_chain(role)
    order = list(dict.fromkeys([m for m in [model] + chain if m in chain]))
    if not order:
        order = list(chain)
    plans: list[tuple[str, str, str, dict]] = []
    for m in order:
        plans.append((name, base, m, {"Authorization": f"Bearer {key}"}))
    if name == "cloudflare" and openrouter_available():
        or_key = os.environ["OPENROUTER_API_KEY"].strip()
        for m in OPENROUTER_CHAINS.get("vision", ()):
            plans.append(("openrouter", OPENROUTER_BASE, m, {
                "Authorization": f"Bearer {or_key}",
                "HTTP-Referer": "https://tbougnar.github.io/Slingshot-Tools/",
                "X-Title": "Slingshot Tools",
            }))
    last = ""
    for index, (provider, url_base, m, headers) in enumerate(plans):
        sys_text, user_text = _with_handoff(
            system, user, handoff, needed=index > 0)
        payload = {
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url",
                     "image_url": {"url": data_url}},
                ]},
            ],
        }
        if provider == "cloudflare":
            endpoint = f"{url_base}/{m}"
            payload["model"] = m
        else:
            endpoint = f"{url_base}/chat/completions"
            payload["model"] = m
        for attempt in range(tries):
            try:
                d = _post(endpoint, payload, headers)
                if provider == "cloudflare":
                    result = d.get("result") or {}
                    _account({"usage": result.get("usage") or {}}, m, "cloudflare")
                    out = _cloudflare_reply(d)
                else:
                    _account(d, m, provider)
                    out = ((d.get("choices") or [{}])[0]
                           .get("message", {}).get("content") or "")
                if out:
                    return out
                last = f"{provider}:{m}: empty reply"
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                last = f"{provider}:{m}: {e.code}: {body[:200]}"
                if e.code in (401, 403) and not _is_model_plan_skip(e.code, body):
                    raise RuntimeError(f"{e.code}: {body[:200]}") from None
                if _is_model_not_found(e.code, body):
                    break
                if e.code == 429:
                    if _is_daily_cap(body):
                        break
                    time.sleep(_rate_limit_wait(attempt))
            except Exception as e:  # noqa: BLE001
                last = f"{provider}:{m}: {str(e)[:200]}"
                if _is_model_not_found(0, last):
                    break
                if "429" in last or "Rate limit" in last:
                    if _is_daily_cap(last):
                        break
                    time.sleep(_rate_limit_wait(attempt))
    raise RuntimeError(last or "no reply")


# ------------------------------------------------------------------ tools
def bash_exec(command: str, timeout: int = 30) -> dict:
    """Run a bash command and return stdout/stderr and the exit code."""
    try:
        result = subprocess.run(
            ["bash", "-c", command],
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    except Exception as exc:  # noqa: BLE001
        return {"returncode": -1, "stdout": "", "stderr": str(exc)}


def read_file(path: str) -> str:
    """Read a file as UTF-8 text and return its contents."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return p.read_text(encoding="utf-8")


def write_file(path: str, content: str) -> None:
    """Write text to a file, creating parent directories if needed."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def search_query(query: str, limit: int = 5) -> list[dict]:
    """Query DuckDuckGo instant answers and return a list of results."""
    import urllib.parse
    url = "https://api.duckduckgo.com/?q=" + urllib.parse.quote(query) + "&format=json&no_html=1"
    try:
        d = _get(url, {})
    except Exception:  # noqa: BLE001
        return []
    results = []
    if d.get("AbstractText"):
        results.append({
            "title": d.get("Heading", ""),
            "snippet": d.get("AbstractText", ""),
            "url": d.get("AbstractURL", ""),
        })
    for r in (d.get("RelatedTopics") or [])[:limit]:
        if isinstance(r, dict) and "Text" in r:
            results.append({
                "title": r.get("Text", "")[:80],
                "snippet": r.get("Text", ""),
                "url": r.get("FirstURL", ""),
            })
    return results[:limit]


if __name__ == "__main__":
    print("active provider:", provider_name())
    print("primary:", compat()[0])
    for m in models("builder"):
        print("  builder model:", m)
    for m in models("updater"):
        print("  update maker:", m)
    for m in models("debug"):
        print("  debugger model:", m)
    for m in models("vision"):
        print("  vision model:", m)
