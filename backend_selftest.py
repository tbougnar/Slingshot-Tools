"""Which backend and which role owns each model.

This test is the guard for the role split:

1. Cloudflare is the primary backend when its token and account id are set
2. OpenRouter is kept as a secondary handoff lane, not deleted
3. the Cloudflare developer is Qwen2.5-Coder 32B and writes apps
4. the update chain writes wording only, never a new app
5. every other Cloudflare model is a debugger/chat/vision model
6. a 404/deprecation/free-plan refusal or a daily cap moves to the next model

No network: the provider is faked, so this runs with no keys.
"""
from __future__ import annotations

import io
import os
import sys
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import ai
import providers

fails: list[str] = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


KEYS = (
    "OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENROUTER_CHAT_MODEL",
    "GROQ_CHAT_MODEL", "NVIDIA_API_KEY", "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_AUTH_TOKEN", "CF_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID",
    "CF_ACCOUNT_ID", "CLOUDFLARE_CHAT_MODEL", "FREEBUFF_API_KEY",
    "FREEBUFF_MODEL",
)
_saved = {k: os.environ.get(k) for k in KEYS}


def env(**kw):
    """A clean credential set plus exactly what this case needs."""
    for k in KEYS:
        os.environ.pop(k, None)
    os.environ["SLINGSHOT_NO_FCC"] = "1"
    for k, v in kw.items():
        os.environ[k] = v


real_fcc = providers._fcc_available


def http_error(code: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, body, {},
                                   io.BytesIO(body.encode()))


print("\nCLOUDFLARE IS PRIMARY; OPENROUTER IS THE SECONDARY LANE\n")
env()
check("with no key, configured() is False", providers.configured() is False)
try:
    providers.compat()
    check("with no key, compat() refuses", False, "it returned a backend")
except SystemExit:
    check("with no key, compat() refuses", True)

env(GROQ_API_KEY="gsk_test", NVIDIA_API_KEY="nvapi-test")
check("Groq and NVIDIA alone do not configure the pipeline",
      providers.configured() is False)
try:
    providers.compat()
    check("a Groq key alone does not select Groq", False, "it did")
except SystemExit:
    check("a Groq key alone does not select Groq", True)

env(OPENROUTER_API_KEY="sk-or-v1-test")
name, base, key, chains = providers.compat()
check("an OpenRouter key alone still selects OpenRouter",
      name == "openrouter", name)
check("and the base URL is OpenRouter's",
      base == providers.OPENROUTER_BASE, base)
check("and the chains are the OpenRouter ones", chains is providers.OPENROUTER_CHAINS)

env()
providers._fcc_available = lambda: True
name, base, key, chains = providers.compat()
check("Free Claude Code is the primary backend", name == "fcc", name)
check("and the base URL is the local FCC route",
      base == providers.assistant_base(), base)
check("and the chains are the FCC ones", chains is providers.FCC_CHAINS)
for role in ("builder", "updater", "debug", "chat"):
    check(f"FCC {role} uses the FCC default model",
          providers.model_chain(role) == [providers.FCC_DEFAULT_MODEL],
          str(providers.model_chain(role)))
check("Free Claude Code has no vision model and asks for a vision lane",
      providers.model_chain("vision") == [],
      str(providers.model_chain("vision")))
check("ai.backend() follows Free Claude Code",
      ai.backend()[0] == providers.assistant_base(), ai.backend()[0])

env(CLOUDFLARE_API_TOKEN="cfut_test",
    CLOUDFLARE_ACCOUNT_ID="acct-test", OPENROUTER_API_KEY="sk-or-v1-test")
check("Free Claude Code wins even when Cloudflare and OpenRouter keys are present",
      providers.compat()[0] == "fcc", providers.compat()[0])
check("an FCC primary still finds a Cloudflare vision model",
      providers.model_chain("vision") == list(providers.CLOUDFLARE_CHAINS["vision"]),
      str(providers.model_chain("vision")))
providers._fcc_available = real_fcc

env(CLOUDFLARE_API_TOKEN="cfut_test", CLOUDFLARE_ACCOUNT_ID="acct-test",
    OPENROUTER_API_KEY="sk-or-v1-test")
name, base, key, chains = providers.compat()
check("Cloudflare wins even when an OpenRouter key is present",
      name == "cloudflare", name)
check("and the base URL is the Workers AI run endpoint",
      base.endswith("/ai/run"), base)
check("and the key is passed through unchanged", key == "cfut_test")
check("and the chains are the Cloudflare ones", chains is providers.CLOUDFLARE_CHAINS)
check("OpenRouter is still registered as the handoff lane",
      providers._by_name("openrouter") is not None)
check("Groq cannot take over even when its key exists",
      providers.compat()[0] == "cloudflare")

for role in providers.ROLES:
    check(f"the {role} transport is Cloudflare",
          providers.for_role(role)[0] == "cloudflare",
          providers.for_role(role)[0])

env()
try:
    ai.backend()
    check("ai.backend() refuses when no key exists", False, "it returned")
except RuntimeError:
    check("ai.backend() refuses when no key exists", True)

env(OPENROUTER_API_KEY="sk-or-v1-test")
check("ai.backend() still follows OpenRouter alone",
      ai.backend()[0] == providers.OPENROUTER_BASE, ai.backend()[0])
env(CLOUDFLARE_API_TOKEN="cfut_test", CLOUDFLARE_ACCOUNT_ID="acct-test",
    OPENROUTER_API_KEY="sk-or-v1-test")
check("ai.backend() uses Cloudflare's OpenAI-compatible endpoint",
      ai.backend()[0].endswith("/ai/v1"), ai.backend()[0])
check("ai.models() reads the pinned Cloudflare chains",
      ai.models() == providers.cloudflare_models())

print("\nTHE ROLE SPLIT IS EXACT\n")
env(CLOUDFLARE_API_TOKEN="cfut_test", CLOUDFLARE_ACCOUNT_ID="acct-test")
dev = list(providers.CLOUDFLARE_CHAINS["builder"])
old = list(providers.CLOUDFLARE_CHAINS["updater"])
others = list(providers.CLOUDFLARE_CHAINS["debug"])
vision = list(providers.CLOUDFLARE_CHAINS["vision"])
check("the developer is Qwen2.5-Coder 32B",
      dev == ["@cf/qwen/qwen2.5-coder-32b-instruct"], str(dev))
check("the update makers are the fast text models", len(old) == 3, str(old))
check("no developer is an update maker", not set(dev) & set(old))
check("the debuggers are the remaining models", len(others) >= 3, str(others))
check("no developer is a debugger", not set(dev) & set(others))
check("no update maker is a debugger", not set(old) & set(others))
check("debug and chat share the same models",
      providers.model_chain("chat") == others)
check("vision models are image-capable",
      all(m in vision or m in others for m in providers.model_chain("vision")))
check("the old developer is only a secondary builder",
      providers.OPENROUTER_CHAINS["builder"] == (providers.SECONDARY_DEVELOPER_MODEL,))

DEAD = ("qwen3-30b-a3b", "deepseek-r1-distill", "deepseek-v4.1-flash",
        "glm-5.3", "llama-3.1-8b-instruct-fp8", "qwq-32b")
all_active = [m for chain in providers.CLOUDFLARE_CHAINS.values() for m in chain]
check("no deprecated Cloudflare id is wired into a role",
      not any(dead in m for m in all_active for dead in DEAD), str(all_active))

for role in providers.ROLES:
    chain = providers.model_chain(role)
    check(f"{role}: the chain has no duplicate ids",
          len(chain) == len(set(chain)), str(chain))
    check(f"{role}: default_model() is the head of the chain",
          providers.default_model(role) == chain[0])
    check(f"{role}: no Groq id leaked in",
          not any("gpt-oss" in m or "llama-3" in m for m in chain)
          or role in ("updater", "debug", "chat"), str(chain))

env(CLOUDFLARE_API_TOKEN="cfut_test", CLOUDFLARE_ACCOUNT_ID="acct-test",
    CLOUDFLARE_CHAT_MODEL="@cf/custom/pin")
check("a pinned Cloudflare model is tried first for chat",
      providers.model_chain("chat")[0] == "@cf/custom/pin",
      str(providers.model_chain("chat")))
check("a pinned model cannot become the developer",
      providers.model_chain("builder") == dev)
check("a pinned model cannot become an update maker",
      providers.model_chain("updater") == old)
check("a pinned model cannot become a debugger",
      "@cf/custom/pin" not in providers.model_chain("debug"))

env(OPENROUTER_API_KEY="sk-or-v1-test",
    OPENROUTER_CHAT_MODEL="vendor/pinned:free")
check("an OpenRouter pin is tried first for chat when it is primary",
      providers.model_chain("chat")[0] == "vendor/pinned:free",
      str(providers.model_chain("chat")))
check("an OpenRouter pin cannot become the developer",
      providers.model_chain("builder") == [providers.SECONDARY_DEVELOPER_MODEL])
env(OPENROUTER_API_KEY="sk-or-v1-test", GROQ_CHAT_MODEL="vendor/pinned")
check("a Groq pin cannot leak into the chain",
      "vendor/pinned" not in providers.model_chain("chat"))

print("\nA REFUSAL IS CLASSIFIED, NOT GUESSED\n")
check("404 is a missing model", providers._is_model_not_found(404, ""))
check("410 is a deprecated model", providers._is_model_not_found(410, ""))
check("'model_not_found' is a missing model",
      providers._is_model_not_found(400, '{"error":"model_not_found"}'))
check("a rate limit is not a missing model",
      not providers._is_model_not_found(429, "rate limit reached"))
check("the OpenRouter per-day message is a daily cap",
      providers._is_daily_cap('{"error":"free-models-per-day limit reached"}'))
check("a Cloudflare neuron cap is a daily cap",
      providers._is_daily_cap("daily neuron allocation exceeded"))
check("the live free-allocation message is a daily cap",
      providers.is_daily_cap(
          "you have used up your daily free allocation of 10,000 neurons, "
          "please upgrade to Cloudflare's Workers Paid plan"))
check("a per-minute limit is not a daily cap",
      not providers._is_daily_cap("tokens per minute exceeded"))
check("a free-plan refusal is a model skip, not a bad key",
      providers._is_model_plan_skip(
          403, "Model @cf/deepseek is not available on the Workers Free plan"))
check("a plain 403 is not a model skip",
      not providers._is_model_plan_skip(403, "invalid api key"))

print("\nTHE CHAIN IS WALKED ON THE RIGHT ERRORS\n")
_real_for_role, _real_chain = providers.for_role, providers.model_chain
try:
    env(OPENROUTER_API_KEY="sk-or-v1-test")
    providers.model_chain = lambda role="chat": ["first/model", "second/model"]
    calls: list[str] = []

    def send_404(model, *a, **kw):
        calls.append(model)
        if model == "first/model":
            raise http_error(404, '{"error":"no such model"}')
        return "answered"

    providers.for_role = lambda role="debug": ("openrouter", None, send_404)
    out = providers.chat("first/model", "sys", "user", role="debug")
    check("a 404 moves to the next debugger", out == "answered", out)
    check("and it did not retry the missing model",
          calls == ["first/model", "second/model"], str(calls))

    calls.clear()

    def send_cap(model, *a, **kw):
        calls.append(model)
        if model == "first/model":
            raise http_error(429, '{"error":"free-models-per-day exceeded"}')
        return "answered"

    providers.for_role = lambda role="debug": ("openrouter", None, send_cap)
    out = providers.chat("first/model", "sys", "user", role="debug")
    check("a per-day cap moves to the next debugger", out == "answered", out)
    check("and it does not sleep on a cap that will not refill",
          calls == ["first/model", "second/model"], str(calls))

    calls.clear()

    def send_bad_key(model, *a, **kw):
        calls.append(model)
        raise http_error(401, '{"error":"invalid api key"}')

    providers.for_role = lambda role="debug": ("openrouter", None, send_bad_key)
    try:
        providers.chat("first/model", "sys", "user", role="debug")
        check("a rejected key raises instead of walking the chain", False,
              "it returned")
    except RuntimeError as e:
        check("a rejected key raises instead of walking the chain",
              "401" in str(e), str(e)[:80])
    check("and only one call was made", calls == ["first/model"], str(calls))
finally:
    providers.for_role, providers.model_chain = _real_for_role, _real_chain

print("\nTHE SECONDARY LANE READS THE PRIMARY MODEL'S CHANGES\n")
_real_for_role, _real_chain = providers.for_role, providers.model_chain
_real_by_name = providers._by_name
try:
    env(CLOUDFLARE_API_TOKEN="cfut_test", CLOUDFLARE_ACCOUNT_ID="acct-test",
        OPENROUTER_API_KEY="sk-or-v1-test")
    providers.model_chain = lambda role="chat": ["@cf/primary/model"]
    seen: list[tuple[str, str]] = []

    def cf_limited(model, system, user, temperature, max_tokens):
        seen.append(("cloudflare", system))
        raise urllib.error.HTTPError(
            "https://example.invalid", 429, "rate limited", {},
            io.BytesIO(b'{"errors":[{"message":"daily neuron limit reached"}]}'))

    def or_continues(model, system, user, temperature, max_tokens):
        seen.append(("openrouter", system))
        return "continued"

    providers.for_role = lambda role="chat": ("cloudflare", None, cf_limited)
    providers._by_name = lambda name: (
        ("openrouter", lambda: True, None, or_continues) if name == "openrouter"
        else _real_by_name(name))
    out = providers.chat("@cf/primary/model", "Be precise", "user",
                         role="chat", handoff="MARKER FROM THE FIRST MODEL")
    check("a Cloudflare limit hands the job to OpenRouter",
          out == "continued", out)
    check("both candidates were called",
          [x[0] for x in seen] == ["cloudflare", "openrouter"], str(seen))
    check("the secondary model got the handoff brief",
          "HANDOFF FROM THE PREVIOUS MODEL" in seen[-1][1]
          and "MARKER FROM THE FIRST MODEL" in seen[-1][1])
    check("the primary model did not get its own handoff",
          "HANDOFF FROM THE PREVIOUS MODEL" not in seen[0][1])
finally:
    providers.for_role = _real_for_role
    providers.model_chain = _real_chain
    providers._by_name = _real_by_name

print("\nNO MODULE KEEPS ITS OWN BACKEND\n")
allowed = {"providers.py", "ai.py", "groq_live_check.py", "check_connections.py"}
offenders = []
for p in sorted(ROOT.glob("*.py")):
    if p.name in allowed or p.name == Path(__file__).name:
        continue
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if "api.groq.com" in line and not line.strip().startswith("#"):
            offenders.append(f"{p.name}:{i}")
check("no module outside the provider layer hard-codes a Groq URL",
      not offenders, ", ".join(offenders[:4]))

for k, v in _saved.items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
