"""Check every credential the weekly cycle depends on.

Run this after changing a secret. It answers one question: is each connection
actually usable, right now, without building or posting anything.

Values are never printed, only whether they work and, where useful, what they
belong to. A credential that fails is reported with what to do about it, not
just that it failed.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TIMEOUT = 30

# Cloudflare refuses requests that look like a bare script, answering 403 with
# code 1010 to anything using urllib's default User-Agent. That is a refusal of
# the fingerprint, not of the address, and it looks exactly like a blocked IP.
# Presenting an ordinary browser string gets through and lets a real 401 or 403
# mean what it says.
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# Discord is the exception: presenting a browser User-Agent with a Bot token
# makes its edge return 403/40333 before the token is even checked. Discord's
# own API docs ask clients to identify as DiscordBot (url, version), so guild
# and channel calls must override the browser UA above with this one.
DISCORD_UA = "DiscordBot (https://github.com/tbougnar/Slingshot-Tools, 1.0)"


def get(url: str, headers: dict | None = None, data: bytes | None = None,
         timeout: int = TIMEOUT, retry_429: bool = True):
    """urllib with the User-Agent Cloudflare expects.

    Discord rate limits hard, and answers a burst with 429. Waiting out the
    retry_after it asks for is the difference between a truthful report and a
    cascade of 403s that look like a permissions fault.
    """
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)

    for attempt in range(4):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            # The model probe needs the original body: a 429 there often says
            # "free-models-per-day" and tells us which limit actually fired.
            if e.code != 429 or not retry_429:
                raise
            try:
                raw = json.loads(e.read().decode("utf-8", "replace"))
                wait = min(float(raw.get("retry_after", 1.0)) + 0.2, 8.0)
            except Exception:  # noqa: BLE001
                wait = 1.5 * (attempt + 1)
            time.sleep(wait)
            # a 429 body is consumed, so rebuild the request
            req = urllib.request.Request(url, data=data, headers=h)
    # out of retries: let the caller see the original condition
    raise urllib.error.HTTPError(url, 429, "rate limited", {}, None)


def log(msg: str) -> None:
    print(f"[check] {msg}", flush=True)


def ok(label: str, detail: str = "") -> bool:
    print(f"  PASS  {label}" + (f" - {detail}" if detail else ""))
    return True


def bad(label: str, why: str, fix: str = "") -> bool:
    print(f"  FAIL  {label} - {why}")
    if fix:
        print(f"        {fix}")
    return False


# --------------------------------------------------------------------- groq

def blocked_by_cloudflare(e: urllib.error.HTTPError) -> bool:
    """Still a 403/1010? Then something upstream is refusing, not the key.

    With a browser User-Agent in place this should not happen for the common
    services, so treat it as a network-level block rather than a bad secret.
    """
    try:
        body = e.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return e.code == 403
    return e.code == 403 and ("1010" in body or "banned" in body.lower())


PLACEHOLDERS = {
    "paste", "<paste>", "your_real", "your real", "changeme", "change_me",
    "todo", "xxx", "test", "example", "placeholder", "none", "null",
    "here", "replace_me", "your_token", "your_key", "token_here",
}


def looks_fake(value: str) -> bool:
    """Catch a copied example that was never replaced with a real value.

    Far too easy to paste the sample line out of the instructions and spend
    an hour debugging a 403 for a credential that was never really there.
    """
    v = value.strip().lower()
    if not v:
        return False
    if any(p in v for p in PLACEHOLDERS):
        return True
    # a real key is long and dense; an example is short or dashed prose
    if len(v) < 20:
        return True
    if v.count("_") > 2 or "your" in v:
        return True
    return False


def require_real(name: str, value: str, how: str) -> bool:
    if not value.strip():
        return bad(name, "not set", how)
    if looks_fake(value):
        print(f"  FAIL  {name} - this is still the example text, not a real "
              f"value")
        print(f"        {how}")
        return False
    return True


# ------------------------------------------------------------------- model
# Cloudflare Workers AI is the primary backend; OpenRouter is the secondary
# handoff lane. Both answer an OpenAI-shaped chat call, but OpenRouter's /models
# call is PUBLIC on
# OpenRouter: it returns 200 with a bogus token, so it can never tell a good key
# from a revoked one. The authenticated endpoints below are what actually prove
# a key works.
MODEL_BACKENDS = {
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/key",
                   "https://openrouter.ai/keys"),
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1/models",
             "https://console.groq.com/keys"),
}


def _live_backend() -> tuple[str, str, str, str]:
    """(name, key, models url, key page) for the preferred configured backend."""
    for name in ("openrouter", "groq"):
        env, url, keys_page = MODEL_BACKENDS[name]
        key = os.environ.get(env, "").strip()
        if key:
            return name, key, url, keys_page
    return "", "", "", ""


def check_fcc() -> bool | None:
    """Probe the local Free Claude Code server. None means it is not installed."""
    try:
        import fcc_cli
    except Exception:  # noqa: BLE001
        return None
    if not fcc_cli.available():
        return None
    st = fcc_cli.status()
    if st is None and fcc_cli.start_server():
        st = fcc_cli.status()
    if not isinstance(st, dict):
        return bad("Free Claude Code", "the local server is not running",
                   "start it with fcc-server, or open the Owners Monitor")
    return ok("Free Claude Code",
              f"local server ready ({st.get('provider')} / {st.get('model')})")


def check_cloudflare() -> bool | None:
    """Probe the primary backend. None means it is not configured at all."""
    token = (os.environ.get("CLOUDFLARE_API_TOKEN")
             or os.environ.get("CLOUDFLARE_AUTH_TOKEN")
             or os.environ.get("CF_API_TOKEN") or "").strip()
    account = (os.environ.get("CLOUDFLARE_ACCOUNT_ID")
               or os.environ.get("CF_ACCOUNT_ID") or "").strip()
    if not token and not account:
        return None
    if not token:
        return bad("Cloudflare Workers AI", "account id set but token missing",
                   "gh secret set CLOUDFLARE_API_TOKEN --repo "
                   "tbougnar/Slingshot-Tools")
    if not account:
        return bad("Cloudflare Workers AI", "token set but account id missing",
                   "gh variable set CLOUDFLARE_ACCOUNT_ID --body <account-id> "
                   "--repo tbougnar/Slingshot-Tools")
    if not require_real("Cloudflare Workers AI", token,
                        "make a Workers AI token, then gh secret set "
                        "CLOUDFLARE_API_TOKEN --repo tbougnar/Slingshot-Tools"):
        return False
    try:
        import providers
        chains = providers.CLOUDFLARE_CHAINS
    except Exception:  # noqa: BLE001
        return bad("Cloudflare Workers AI", "providers.py could not be imported")
    candidates = list(dict.fromkeys(
        [chains["builder"][0], chains["updater"][0],
         chains["debug"][0], chains["chat"][0], chains["vision"][0]]))
    headers = {"Authorization": f"Bearer {token}",
               "Content-Type": "application/json"}
    good: list[str] = []
    for model in candidates:
        payload = json.dumps({
            "messages": [{"role": "user", "content": "Reply with ok."}],
            "max_tokens": 32, "temperature": 0,
        }).encode("utf-8")
        url = (f"https://api.cloudflare.com/client/v4/accounts/{account}"
               f"/ai/run/{model}")
        try:
            with get(url, headers, payload, retry_429=False) as r:
                data = json.loads(r.read().decode("utf-8"))
            result = data.get("result") or {}
            choices = result.get("choices") or []
            reply = ((choices[0].get("message") or {}).get("content")
                     if choices else result.get("response"))
            if not str(reply or "").strip():
                raise ValueError("empty reply")
            print(f"  PASS  Workers AI model {model} - {str(reply)[:20]!r}")
            good.append(model)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:180]
            print(f"  FAIL  Workers AI model {model} - HTTP {e.code} {body}")
        except Exception as e:  # noqa: BLE001
            print(f"  FAIL  Workers AI model {model} - {str(e)[:120]}")
    if not good:
        return bad("Cloudflare Workers AI",
                   "no role model answered a tiny completion",
                   "rotate the token, confirm Workers AI is enabled for the "
                   "account, and update providers.CLOUDFLARE_CHAINS")
    return ok("Cloudflare Workers AI",
              f"authenticated; {len(good)}/{len(candidates)} role models replied")


def check_model() -> bool:
    fcc = check_fcc()
    if fcc is not None:
        return fcc
    cloudflare = check_cloudflare()
    if cloudflare is not None:
        return cloudflare
    name, key, url, keys_page = _live_backend()
    if not name:
        return bad("model", "no backend is set",
                   "start Free Claude Code (fcc-server), or set up "
                   "Cloudflare Workers AI")
    var = MODEL_BACKENDS[name][0]
    if not require_real(name, key,
                        f"gh secret set {var} --repo tbougnar/Slingshot-Tools"):
        return False
    try:
        with get(url, {"Authorization": f"Bearer {key}"}) as r:
            data = json.loads(r.read().decode("utf-8"))
        if name == "openrouter":
            info = data.get("data") or {}
            detail = "authenticated"
            if info.get("is_free_tier"):
                detail += " (free tier)"
            limit = info.get("limit")
            if limit is not None:
                detail += f", ${limit} credit limit"
            remaining = info.get("limit_remaining")
            if remaining is not None:
                detail += f", ${remaining} remaining"
            budget = info.get("effective_budget") or {}
            budget_left = budget.get("remaining_usd")
            if budget_left is not None:
                detail += f", ${budget_left} budget left"
            free_left = (info.get("free_model_daily_requests") or {}).get("remaining")
            if free_left is not None:
                detail += f", {free_left} free requests left"
            # A good key says nothing about the chain: the builder can still
            # point at a retired or temporarily throttled id and fail five
            # minutes into every build. Probe every currently free model with
            # one tiny completion and print which ones actually answer. On a
            # free-tier key the paid ids are useless, so this is the only
            # reliable way to choose a chain head.
            try:
                import providers
                base = providers.OPENROUTER_BASE
            except Exception:  # noqa: BLE001
                base = "https://openrouter.ai/api/v1"
            candidates: list[str] = []
            try:
                with get("https://openrouter.ai/api/v1/models") as r:
                    catalogue = json.loads(r.read().decode("utf-8"))
                candidates = [m["id"] for m in catalogue.get("data", [])
                              if str(m.get("id", "")).endswith(":free")]
            except Exception:  # noqa: BLE001
                try:
                    import providers
                    candidates = list(providers.model_chain("builder"))
                except Exception:  # noqa: BLE001
                    candidates = []
            candidates = candidates[:12]
            if candidates:
                good = []
                headers = {"Authorization": f"Bearer {key}",
                           "Content-Type": "application/json",
                           "HTTP-Referer": "https://tbougnar.github.io/Slingshot-Tools/",
                           "X-Title": "Slingshot Tools"}
                for model_id in candidates:
                    probe = json.dumps({
                        "model": model_id,
                        "messages": [{"role": "user", "content": "Reply with "
                                                         "the single word: ok"}],
                        "max_tokens": 128,
                        "temperature": 0,
                    }).encode("utf-8")
                    try:
                        with get(f"{base}/chat/completions", headers, probe,
                                 retry_429=False) as r:
                            reply = json.loads(r.read().decode("utf-8"))
                        content = ((reply.get("choices") or [{}])[0]
                                   .get("message", {}).get("content") or "")
                        if not content.strip():
                            raise ValueError("empty reply")
                        print(f"  PASS  free model {model_id} - {content[:20]!r}")
                        good.append(model_id)
                    except urllib.error.HTTPError as e:
                        body = e.read().decode("utf-8", "replace")[:180]
                        print(f"  FAIL  free model {model_id} - HTTP {e.code} "
                              f"{body}")
                    except Exception as e:  # noqa: BLE001
                        print(f"  FAIL  free model {model_id} - {str(e)[:120]}")
                if not good:
                    return bad("model",
                               "no free model answered a tiny completion",
                               "the free tier may have rotated its ids; "
                               "pick a working one from openrouter.ai/models "
                               "and update providers.OPENROUTER_CHAINS")
                detail += f", {len(good)}/{len(candidates)} free models replied"
            return ok(name, detail)
        return ok(name, f"{len(data.get('data') or [])} models reachable")
    except urllib.error.HTTPError as e:
        if blocked_by_cloudflare(e):
            return bad(name,
                       "refused by Cloudflare (403/1010) even with a browser "
                       "header",
                       "this is a network block on the way out, not a bad "
                       "key")
        if e.code in (401, 403):
            return bad(name, "the key was rejected",
                       f"make a new one at {keys_page}, then "
                       f"gh secret set {var} --repo "
                       "tbougnar/Slingshot-Tools")
        return bad(name, f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return bad(name, str(e)[:80])


# -------------------------------------------------------------------- itch

def check_itch_api() -> bool:
    key = os.environ.get("ITCH_API_KEY", "").strip()
    if not require_real("itch.io api", key,
                        "https://itch.io/settings/user, then "
                        "gh secret set ITCH_API_KEY --repo "
                        "tbougnar/Slingshot-Tools"):
        return False
    try:
        with get("https://api.itch.io/profile",
                 {"Authorization": f"Bearer {key}"}) as r:
            user = json.loads(r.read().decode("utf-8"))["user"]
        name = user.get("username", "?")
        detail = f"account {name}"
        if not user.get("developer"):
            detail += " (not a developer account yet)"
        return ok("itch.io api", detail)
    except urllib.error.HTTPError as e:
        if blocked_by_cloudflare(e):
            return bad("itch.io api", "refused by Cloudflare (403/1010)")
        if e.code in (401, 403):
            return bad("itch.io api", "the key was rejected",
                       "make a new one at https://itch.io/settings/user, then "
                       "gh secret set ITCH_API_KEY --repo "
                       "tbougnar/Slingshot-Tools")
        return bad("itch.io api", f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return bad("itch.io api", str(e)[:80])


def check_itch_session() -> bool:
    """Only matters for creating a project; uploads do not need it."""
    raw = os.environ.get("ITCH_SESSION_COOKIE", "").strip()
    if not raw:
        # Uploads go through the API key, which is checked separately. A
        # missing session cookie used to fail this gate even though nothing
        # the pipeline does needs it, so a working store looked broken.
        return ok("itch.io session",
                  "not set (only needed to create a new project; uploads use "
                  "the API key)")
    if not require_real("itch.io session", raw,
                        "log in at itch.io, F12, Application > Cookies > "
                        "https://itch.io, copy the VALUE of itchio_token "
                        "(it is HttpOnly, so the Console's document.cookie "
                        "can never show it), then gh secret set "
                        "ITCH_SESSION_COOKIE --repo tbougnar/Slingshot-Tools"):
        return False

    cookie = ""
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith("itchio_token="):
            cookie = part.split("=", 1)[1].strip()
            break
        if "=" not in part and len(part) > 20:
            cookie = part
            break
    if not cookie:
        return bad("itch.io session", "no itchio_token found in the value",
                   "copy only the itchio_token cookie from the browser")

    try:
        with get("https://itch.io/game/new",
                 {"Cookie": f"itchio_token={cookie}"}) as r:
            r.read()
            landed = r.geturl()
    except urllib.error.HTTPError as e:
        # Cloudflare challenges a plain request to this page and hands it to a
        # browser instead, so a 403 says nothing about the cookie at all. The
        # publisher is the thing that can answer this, because it opens the
        # form in a real browser; reporting a good session as broken here made
        # a healthy store look sick every week.
        if e.code in (403, 429):
            return ok("itch.io session",
                      "set; not verifiable from a plain request (Cloudflare "
                      "challenges scripts) - the publisher checks it in a "
                      "browser")
        # a 404 on the new-game form means the cookie worked and that page
        # moved; the sign-in page is the only real failure
        if e.code == 404:
            return ok("itch.io session", "accepted (the form moved)")
        return bad("itch.io session", f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return bad("itch.io session", str(e)[:80])

    if "/login" in landed:
        return bad("itch.io session",
                   "the cookie was refused, so it has expired",
                   "log out and in at itch.io, then "
                   "gh secret set ITCH_SESSION_COOKIE --repo "
                   "tbougnar/Slingshot-Tools")
    return ok("itch.io session", "can create projects")


def check_itch_user() -> bool:
    user = os.environ.get("ITCH_USER", "").strip()
    if not user:
        return bad("itch.io user", "ITCH_USER is not set",
                   "gh variable set ITCH_USER --body <yoursubdomain> "
                   "--repo tbougnar/Slingshot-Tools")
    if user != user.lower():
        return bad("itch.io user", f"{user!r} is not lowercase",
                   "butler targets are lowercase; reset the variable")
    return ok("itch.io user", user)


# ----------------------------------------------------------------- discord

def check_discord() -> bool:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    guild = os.environ.get("DISCORD_GUILD_ID", "").strip()

    if not require_real("discord bot", token,
                        "the Discord Developer Portal, your app, Bot, "
                        "Reset Token; then gh secret set "
                        "DISCORD_BOT_TOKEN --repo tbougnar/Slingshot-Tools"):
        return False
    if not guild:
        return bad("discord server", "DISCORD_GUILD_ID is not set",
                   "right-click the server name, Copy Server ID, then "
                   "gh secret set DISCORD_GUILD_ID --repo "
                   "tbougnar/Slingshot-Tools")

    head = {"Authorization": f"Bot {token}", "User-Agent": DISCORD_UA}
    try:
        with get("https://discord.com/api/v10/users/@me", head) as r:
            me = json.loads(r.read().decode("utf-8"))
        if not ok("discord bot", f"{me['username']}#{me['discriminator']}"):
            return False
    except urllib.error.HTTPError as e:
        if blocked_by_cloudflare(e):
            return bad("discord bot", "refused by Cloudflare (403/1010)")
        if e.code == 401:
            return bad("discord bot", "the token was rejected (401)",
                       "reset it in the Developer Portal under Bot, then "
                       "gh secret set DISCORD_BOT_TOKEN --repo "
                       "tbougnar/Slingshot-Tools")
        return bad("discord bot", f"HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return bad("discord bot", str(e)[:80])

    try:
        with get("https://discord.com/api/v10/users/@me/guilds",
                 head) as r:
            guilds = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return bad("discord server", str(e)[:80])

    names = {g["id"]: g["name"] for g in guilds}
    if guild not in names:
        return bad("discord server", f"the bot is not in {guild}",
                   f"it is in: {', '.join(names.values()) or 'nothing'}")
    if not ok("discord server", names[guild]):
        return False

    # the channels the pipeline posts into
    try:
        with get(f"https://discord.com/api/v10/guilds/{guild}/channels",
                 head) as r:
            json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        if code == 403:
            bad("discord channels",
                "the bot is in the server but cannot list its channels")
            describe_discord_permissions(token, guild)
            return False
        return bad("discord channels", str(e)[:80])

    import discord_post as dp
    wanted = ("announcements", "polls", "results", "articles", "catalog",
              "roadmap")
    missing = [w for w in wanted if not dp.find_channel(w, fresh=True)]
    if missing:
        return bad("discord channels",
                   f"not found: {', '.join(missing)}",
                   "python discord_setup_server.py rebuilds the layout")
    return ok("discord channels", f"all {len(wanted)} found")


# ------------------------------------------------------------------- site

def check_site() -> bool:
    url = "https://tbougnar.github.io/Slingshot-Tools/"
    try:
        with get(url) as r:
            body = r.read().decode("utf-8", "replace")
        return ok("website", f"{r.status}, {len(body)} bytes")
    except Exception as e:  # noqa: BLE001
        return bad("website", str(e)[:80])


def describe_discord_permissions(token: str, guild: str) -> None:
    """Print what Discord actually says, instead of inferring a cause.

    Guessing wrong here wastes the user's time: they grant permissions that
    were never the problem, see no change, and lose faith in the report. Every
    endpoint below is called with the status and body recorded, so the next
    round of guessing is grounded in what the API returned.
    """
    head = {"Authorization": f"Bot {token}", "User-Agent": DISCORD_UA}
    base = "https://discord.com/api/v10"

    print("        --- what discord actually returned ---")

    def probe(label: str, path: str) -> object | None:
        time.sleep(1.2)  # Discord's limit is tight; stay well under it
        try:
            with get(f"{base}{path}", head) as r:
                body = r.read().decode("utf-8", "replace")
                print(f"        {label}: {r.status}")
                return json.loads(body)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                body = ""
            print(f"        {label}: HTTP {e.code} {body[:120]}")
        except Exception as e:  # noqa: BLE001
            print(f"        {label}: {str(e)[:90]}")
        return None

    gs = probe("guilds this token belongs to", "/users/@me/guilds")
    if isinstance(gs, list):
        print(f"          count: {len(gs)}")
        for g in gs:
            mark = "   <- the guild the secret names" \
                if g.get("id") == guild else ""
            print(f"          {g.get('id')}  {g.get('name')}{mark}")

    probe("bot member record (users route)",
          f"/users/@me/guilds/{guild}/member")
    probe("bot member record (guild route)",
          f"/guilds/{guild}/members/@me")
    probe("channel list", f"/guilds/{guild}/channels")
    probe("role list", f"/guilds/{guild}/roles")
    print("        --- end ---")


def check_webhook() -> bool:
    """The webhook path, which needs no bot permissions at all.

    Worth checking separately from the bot: it is the transport that works
    while Discord's guild endpoints are failing, so a green bot and a red
    webhook would be the wrong way round.
    """
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        log("DISCORD_WEBHOOK_URL is not set; announcements fall back to "
            "the bot")
        return True
    if not require_real("discord webhook", url,
                        "Server Settings, edit the channel, Integrations, "
                        "Webhooks, New Webhook, Copy URL"):
        return False

    # read the webhook itself rather than posting: this proves the URL and
    # token are good without putting a test message in front of the members
    try:
        with get(url) as r:
            data = json.loads(r.read().decode("utf-8"))
        return ok("discord webhook",
                  f"posts as {data.get('name', '?')} in "
                  f"#{data.get('channel_id', '?')}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return bad("discord webhook",
                       "rejected (404)",
                       "the webhook was deleted; make a new one and "
                       "gh secret set DISCORD_WEBHOOK_URL")
        return bad("discord webhook", f"HTTP {e.code}",
                   "the URL is wrong or the token was rotated")
    except Exception as e:  # noqa: BLE001
        return bad("discord webhook", str(e)[:80])


def check_youtube() -> bool:
    """Is the upload credential good, and which channel would it publish to?

    Worth proving on its own: the first thing anyone learns from a bad refresh
    token is that the video went nowhere, and by then the render is already
    done. Reading the channel costs no quota against the upload allowance.
    """
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    tok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()

    if not (cid and csec and tok):
        missing = [n for n, v in (("YOUTUBE_CLIENT_ID", cid),
                                  ("YOUTUBE_CLIENT_SECRET", csec),
                                  ("YOUTUBE_REFRESH_TOKEN", tok)) if not v]
        # Missing upload credentials used to pass silently, so CI stayed green
        # while every Short was rendered and thrown away. Accept a render-only
        # channel only when that is stated, not by accident.
        if (os.environ.get("ALLOW_FREE_ONLY", "") or "").strip().lower() in (
                "1", "true", "yes"):
            return ok("youtube", f"{', '.join(missing)} not set; Shorts will "
                                 "render but not upload (ALLOW_FREE_ONLY)")
        return bad("youtube", f"{', '.join(missing)} not set, so Shorts "
                              "cannot upload",
                   "set the three YOUTUBE_* secrets, or set "
                   "ALLOW_FREE_ONLY=1 to accept a render-only channel")

    body = urllib.parse.urlencode({
        "client_id": cid, "client_secret": csec, "refresh_token": tok,
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"})

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            access = json.loads(r.read().decode("utf-8"))["access_token"]
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")) \
                .get("error_description", "")[:100]
        except Exception:  # noqa: BLE001
            detail = ""
        # A 400 is not always a revoked token: an old client id/secret paired
        # with a fresh token gives the same status, and hiding the reason made
        # every one of those look like "revoked". Show Google's own text.
        short_detail = (detail or "no error description")[:120]
        # A client id is public in the OAuth URL, so a prefix is a safe
        # fingerprint. Token length is also safe: it catches a secret stored
        # with quotes or placeholder text without revealing the token.
        token_shape = (f"{len(tok)} chars"
                       + (", starts 1//" if tok.startswith("1//")
                          else ", unexpected prefix")
                       + (", has whitespace" if any(c.isspace()
                                                    for c in tok) else ""))
        # Only the shape is printed, never the value. A secret from a
        # different OAuth client is the usual cause of a bare 400 here.
        secret_shape = ("GOCSPX- shape" if csec.startswith("GOCSPX-")
                        else "unexpected shape")
        fix = (f"client id starts {cid[:24]}; client secret has {secret_shape}; "
               f"token is {token_shape}. Make sure YOUTUBE_CLIENT_ID and "
               "YOUTUBE_CLIENT_SECRET are the same OAuth client that minted "
               "this refresh token, and that the secret is only the token "
               "with no quotes; then run python shorts_auth.py again")
        return bad("youtube",
                   f"token rejected (HTTP {e.code}: {short_detail})", fix)
    except Exception as e:  # noqa: BLE001
        return bad("youtube", str(e)[:80])

    # The channel read is a nicety, not the point. youtube.upload is the whole
    # scope we asked for, and reading a channel needs youtube.readonly as
    # well. A 403 here means the upload is fine and the lookup was refused,
    # which must not be reported as a broken credential.
    try:
        with get("https://www.googleapis.com/youtube/v3/channels",
                 {"Authorization": f"Bearer {access}",
                  "part": "snippet,statistics"}) as r:
            d = json.loads(r.read().decode("utf-8"))
        items = d.get("items") or []
        if not items:
            return bad("youtube", "the token works but has no channel",
                       "it must be authorised as the account that owns the "
                       "channel")
        it = items[0]
        st = it.get("statistics") or {}
        return ok("youtube",
                  f"publishes to {it['snippet']['title']} "
                  f"({st.get('videoCount', '0')} videos up)")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            # the access token was issued, so the credential is sound
            return ok("youtube",
                      "upload credential is good; channel name not readable "
                      "because only youtube.upload was granted")
        return bad("youtube", f"token ok, but the channel read failed "
                              f"(HTTP {e.code})")
    except Exception as e:  # noqa: BLE001
        return bad("youtube", str(e)[:80])


def check_paid_build() -> bool:
    """Is there an installer ready for itch.io?

    Worth knowing before Friday: a product with no build cannot be published,
    and the paid tier stays hidden until one exists.
    """
    try:
        import itch_publish as ip
    except ImportError:
        return bad("installer", "itch_publish.py could not be imported")

    stage = ROOT / "data" / "published.json"
    if not stage.exists():
        return ok("installer", "nothing built yet, which is expected "
                               "between releases")
    try:
        slug = json.loads(stage.read_text(encoding="utf-8"))["slug"]
    except (json.JSONDecodeError, KeyError, OSError):
        return ok("installer", "no readable build record")

    found = ip.find_installer(slug)
    if found:
        mb = found.stat().st_size / 1024 / 1024
        return ok("installer", f"{found.name} ({mb:.1f} MB)")
    return ok("installer",
              f"{slug} has no installer yet; Friday's run builds it")


ROOT = Path(__file__).resolve().parent


def main() -> int:
    log("checking every connection the weekly cycle needs")
    log("")

    results = {
        "model": check_model(),
        "itch user": check_itch_user(),
        "itch api": check_itch_api(),
        "itch session": check_itch_session(),
        "discord": check_discord(),
        "webhook": check_webhook(),
        "youtube": check_youtube(),
        "website": check_site(),
        "installer": check_paid_build(),
    }

    log("")
    failed = [k for k, v in results.items() if not v]
    if failed:
        log(f"{len(failed)} connection(s) need attention: "
            f"{', '.join(failed)}")
        return 1
    log("everything is connected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())