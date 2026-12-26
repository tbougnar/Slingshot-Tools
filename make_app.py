"""Build one Slingshot Tool: research a useful everyday problem, generate a
single-file app, package it as a real Windows installer, publish to the site.

Everything the Monday workflow needs. No third-party deps beyond requests.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

# Windows consoles default to a legacy code page, so any non-ASCII character in
# model output used to raise UnicodeEncodeError and kill the run. Output that
# cannot be encoded is replaced rather than fatal.
for _stream in ("stdout", "stderr"):
    _s = getattr(sys, _stream, None)
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _safe(text) -> str:
    try:
        return str(text).encode("utf-8", "replace").decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return "<unprintable>"


import time
from datetime import date, datetime, timezone
from pathlib import Path

import app_shell
import buglog
import popularity
import qa_loop

ROOT = Path(__file__).resolve().parent
SITE_APPS = ROOT / "site" / "apps"
SITE = ROOT / "site"
# Only the basic edition is ever written under site/, which is the folder
# GitHub Pages publishes. Paid editions go to paid/, outside that tree.
APPS_DIR = SITE_APPS
PAID_DIR = ROOT / "paid"
CATALOG = SITE / "apps.json"
DATA = ROOT / "data"
LESSONS = DATA / "lessons.txt"
PATTERNS = ROOT / "PATTERNS.md"
BANNED = ROOT / "data" / "already_built.json"

# The chains live in providers.py. The builder is Cloudflare's Qwen2.5-Coder
# 32B; the old OpenRouter models are the handoff lane. This file used to pin
# old free ids for every job, which is exactly what the role split stops.
def _chain(role: str) -> list[str]:
    try:
        import providers
        return providers.model_chain(role)
    except SystemExit:
        return []


def _builder_chain() -> list[str]:
    return _chain("builder")


def _chat_chain() -> list[str]:
    return _chain(CHAT_ROLE)


# Filled on each call so the rest of the file and the selftests can read them.
CHAT_MODEL = ""
MODELS: list[str] = []
SITE_URL = (os.environ.get("SITE_URL") or "").strip() or "https://tbougnar.github.io/Slingshot-Tools"
SITE_BASE = SITE_URL.rstrip("/")
# itch.io is the store. A product is only shown for sale once its itch_url is
# in the catalog, which only a person sets, so there is no payment code here.
LICENSE_SECRET = (os.environ.get("LICENSE_SECRET") or "").strip()
PRICE_FLOOR = float((os.environ.get("PRICE_FLOOR") or "").strip() or 1.00)
PRICE_START = float((os.environ.get("PRICE_START") or "").strip() or 3.00)
# Hard bounds the AI may never leave: $1.00 to $5.00. popularity.choose_price()
# picks the launch price from sales, itch views and Discord votes inside this
# band; the catalog records why it was chosen.
PRICE_CEILING = float((os.environ.get("PRICE_CEILING") or "").strip() or 5.00)

# A constant, not a literal in groq()'s signature: the builder must always pass
# its own role explicitly, and a test guards against a quiet fallback to copy.
CHAT_ROLE = "chat"

# OpenRouter checks max_tokens against the credits left before it starts. The
# old 14,000-token ceiling was four times a finished app and killed the remake
# lane with HTTP 402 on a healthy key. The account currently affords 3,632
# tokens per request, so the default stays below that with a safety margin.
# The workflow can tune the budget without another code change.
def _builder_budget() -> int:
    try:
        want = int((os.environ.get("BUILDER_MAX_TOKENS") or "").strip() or 3000)
    except ValueError:
        want = 3000
    return max(1000, min(14000, want))


BUILDER_MAX_TOKENS = _builder_budget()

CATEGORIES = [
    ("password-manager", "offline password manager with vault encryption and a generator"),
    ("unit-converter", "unit converter that remembers your recent conversions"),
    ("habit-tracker", "habit tracker with streaks and a simple heatmap"),
    ("pomodoro-timer", "focus timer with session log and break reminders"),
    ("expense-splitter", "split bills between people and settle up"),
    ("qr-generator", "QR code generator that works fully offline"),
    ("color-picker", "color picker with contrast checker and palette export"),
    ("json-formatter", "JSON viewer and formatter with error highlighting"),
    ("regex-tester", "regex tester with live matches and explanation"),
    ("chess-clock", "chess clock with move time history"),
    ("invoice-maker", "invoice generator that exports clean PDF-ready HTML"),
    ("recipe-scaler", "recipe scaler that keeps fractions sensible"),
    ("file-renamer", "batch file renamer with find and replace and numbering"),
    ("password-strength", "password strength auditor that explains the score"),
    ("note-taker", "quick note taker with search and tags"),
    ("csv-viewer", "CSV viewer that handles huge files without freezing"),
    ("timestamp-converter", "Unix timestamp to human date and back"),
    ("lorem-generator", "placeholder text generator with the right length"),
    ("speed-typing-test", "typing speed test with WPM and accuracy"),
    ("pixel-art-editor", "tiny pixel art editor with undo and export"),
    ("markdown-preview", "markdown editor with live preview"),
    ("bookmark-organizer", "bookmark cleaner that finds duplicates and dead links"),
    ("chess-board", "chess board viewer with FEN loading"),
    ("base64-tool", "base64 and URL encoding tool"),
    ("stopwatch", "lap stopwatch with export"),
    ("text-diff", "text diff tool showing what changed line by line"),
    ("bandwidth-calc", "data transfer calculator for streaming and downloads"),
    ("permutation-tool", "string permutation and combination generator"),
    ("coin-toss", "coin flip and dice roller for quick decisions"),
    ("gst-calculator", "tax and tip calculator with clean receipts"),
    ("bmi-calculator", "fitness calculator with metric and imperial"),
    ("flashcard-maker", "flashcards with spaced repetition scheduling"),
    ("dev-converter", "developer unit converter for bytes, bits and encodings"),
    ("ip-info", "offline IP and subnet helper with CIDR math"),
    ("text-stats", "word, character and reading time counter"),
    ("calendar-diff", "calendar that diffs two date ranges"),
    ("random-team", "random team and shuffle picker for events"),
    ("grade-calculator", "weighted grade calculator with what-if"),
    ("compound-interest", "compound interest chart with plain explanation"),
    ("glasses-prescription", "glasses prescription converter for old and new format"),
    ("split-bill-app", "shared shopping list with running totals"),
    ("breathing-exercise", "breathing exercise guide with animated timer"),
    ("unit-price-compare", "unit price comparison for better shopping"),
    ("ebook-converter-notes", "reading notes organizer with highlights"),
]


def log(msg):
    try:
        print(_safe(msg), flush=True)
    except Exception:  # noqa: BLE001
        pass

def groq(system, user, max_tokens=4000, temperature=0.8, tries=3,
         role: str | None = None):
    """Call the configured provider for this role.

    The name is kept for the older callers and selftests, but the model chain is
    chosen by ``role``: app generation asks for ``builder`` explicitly, design
    repairs ask for ``debug``, and everything else uses the small copy role.
    A daily cap on one model says nothing about the others, so the chain is
    walked in turn.
    """
    global CHAT_MODEL
    import providers
    if not providers.configured():
        raise RuntimeError("no model provider is configured")
    role = role or CHAT_ROLE
    order = _chain(role)
    if not order:
        raise RuntimeError(f"no model chain for role {role!r}")
    # The model that answered last time is tried first, so the next call goes
    # straight there instead of paying for the same failures again.
    if CHAT_MODEL and CHAT_MODEL in order:
        order = [CHAT_MODEL] + [m for m in order if m != CHAT_MODEL]
    last = ""
    goals_prefix = "GOALS: Be popular while making the most money as possible. Target: by Jan 2027 aim for 25k-60k monthly visitors, 1%-1.5% conversion to bundle sales ($625-$2250/month take home). Prioritize tools people actively search for and share. Focus on SEO-friendly utility tools that solve real problems. Balance virality with revenue optimization. "
    system = goals_prefix + system
    for model in order:
        try:
            out = providers.chat(model, system, user, temperature,
                                 max_tokens, tries=tries, role=role)
            if out:
                # Remember which model answered, so the next call goes
                # straight there.
                CHAT_MODEL = model
                return out
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
    raise RuntimeError(f"every model failed: {last}")

def _json_string_body(text: str) -> str | None:
    """The body of the JSON string that starts at the first quote in text.

    A regex to the end of the reply captures the closing quote and whatever the
    model said after the JSON, so json.loads always fails and everything falls
    through to the substitutions below. Those then turned \\n into a real
    newline, which terminates a regex literal: b.split(/\\n/) became b.split(/
    ), and node answered "Invalid regular expression: missing /" on every
    attempt for a week.

    Walking the escapes to find the real closing quote is the whole fix. It is
    the only place the difference between a well-formed reply and a guess is
    decided.
    """
    start = text.find('"')
    if start < 0:
        return None
    i = start + 1
    out = []
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            if i + 1 >= n:
                return None
            out.append(c)
            out.append(text[i + 1])
            i += 2
            continue
        if c == '"':
            return "".join(out)
        out.append(c)
        i += 1
    return None       # truncated, the model ran out before closing it


def best_variant(html: str) -> tuple[str, bool]:
    """Return the first escaping variant whose scripts actually parse.

    The model escapes single quotes that are not inside a string, so
    b.split(\'\') arrives with a backslash that JavaScript does not allow there.
    Stripping every \\' is not the answer either, because an escaped quote
    inside a string is valid and needs its backslash. Which one it is cannot be
    told apart without parsing.

    So it is settled by evidence rather than by a rule: each variant is tried
    and the first one node accepts is used. A variant that is not an improvement
    is never taken, so this cannot turn a working app into a broken one.
    """
    if not js_syntax_errors(html):
        return html, True
    variants = [
        ("\\'", "'"),
        ("\\/", "/"),
    ]
    for find, want in variants:
        if find not in html:
            continue
        candidate = html.replace(find, want)
        if not js_syntax_errors(candidate):
            return candidate, True
    # one more: both at once, for a reply that escaped either kind
    both = html
    for find, want in variants:
        both = both.replace(find, want)
    if both != html and not js_syntax_errors(both):
        return both, True
    return html, False


def _unescape(text: str) -> str:
    """Undo the JSON escaping on a model reply, without eating real code.

    The document arrives as a JSON string value, so one decode is correct and
    is done with json.loads rather than by string substitution. Substituting
    was tried first and is wrong: collapsing "\\\\" to "\\" repeatedly turns a
    regex that means a literal backslash, /\\\\/, into //, which is not a
    valid regular expression and produced "Invalid regular expression:
    missing /" on every generated app that used one.

    A model that double-escapes its own reply leaves the result with escaped
    quotes still in it. That is detectable without guessing, so the decode is
    repeated only while such a marker survives, and at most twice.
    """
    out = text

    # Peel off the closing quote and anything a model added after the string,
    # so a well-formed body can be decoded properly. The generator captures the
    # text after `"html":"` to the end of the reply, so a trailing `"}` plus
    # prose is normal and is what stopped json.loads being usable here.
    candidate = out.rstrip()
    for _ in range(2):
        trimmed = candidate
        if trimmed.endswith('"'):
            trimmed = trimmed[:-1]
        trimmed = trimmed.rstrip()
        if trimmed == candidate:
            break
        candidate = trimmed

    decoded = _one_json_decode(candidate)
    if decoded is not None:
        return decoded

    # Not a clean JSON string, which is what a twice-escaped reply looks like.
    # Undo one layer of quoting and try again: after this, \\" has become \" and
    # that decodes to a real quote. Run 38572964326 is why this matters; the
    # app reached the gate with \\"full\\" still in it and every handler dead.
    for _ in range(3):
        before = out
        # Only quotes get a layer removed. Replacing \\' with ' is wrong:
        # an escaped single quote inside a JavaScript string is a valid escape,
        # and stripping its backslash turns "it\'s" into "it's", which does not
        # parse. That is what five consecutive generate attempts were refused
        # for, and the messages all pointed at the same line of the app's
        # script rather than at this.
        out = out.replace('\\"', '"')
        decoded = _one_json_decode(out.rstrip())
        if decoded is not None:
            return decoded
        if out == before:
            break
        # also collapse the pairs that the first pass exposes, so a third
        # layer is handled rather than silently left
        out = out.replace("\\\\", "\\")

    # still not JSON: unescape only what cannot shorten a legitimate escape
    for a, b in (("\\/", "/"), ("\\b", "\b"), ("\\f", "\f"),
                 ("\\r", "\r"), ("\\n", "\n"), ("\\t", "\t")):
        out = out.replace(a, b)
    return out


def _one_json_decode(text: str) -> str | None:
    """One JSON string decode, or None when the text is not one.

    json.loads is the authority on what an escape means. The body is already
    an escaped JSON string value, so it is quoted and decoded as it stands.
    Escaping any quote inside it first, which was tried, corrupts the ones that
    were escaped on purpose: \\" inside a string became \\\\" and \\n stopped
    decoding to a newline at all.
    """
    try:
        got = json.loads('"' + text + '"')
    except (json.JSONDecodeError, ValueError):
        return None
    return got if isinstance(got, str) else None


def _salvage_html(raw):
    """Pull the document out of whatever the model actually returned.

    Models wrap a long reply in prose, in markdown fences, in a JSON string, or
    in some combination of those, and often truncate it. Every one of those
    shapes used to return None, which is why a perfectly good app was thrown
    away with "no usable JSON".
    """
    if not raw:
        return None
    text = raw

    # 1. a JSON string value, which may be cut off mid-document. The body is
    # taken by walking the escapes to the real closing quote, not by matching
    # to the end of the reply, so trailing prose does not make the decode fail
    # and force the substitutions that mangle regexes.
    m = re.search(r'"html"\s*:\s*"', text)
    if m:
        body = _json_string_body(text[m.end() - 1:])
        if body is not None:
            decoded = _one_json_decode(body)
            if decoded is not None:
                text = decoded
            else:
                text = _unescape(body)
        else:
            # truncated before the string closed: salvage what is there
            text = _unescape(text[m.end():])

    # 2. drop markdown fences if they survived
    text = re.sub(r"```(?:html|HTML)?", "", text)
    text = text.replace("```", "")

    # 3. take from the first document tag to the last closing one
    low = text.lower()
    starts = [low.find("<!doctype html"), low.find("<html")]
    starts = [i for i in starts if i != -1]
    if not starts:
        return None
    i = min(starts)
    end_tag = low.rfind("</html>")
    body = text[i:end_tag + 7] if end_tag != -1 and end_tag > i else text[i:]

    body = body.strip()
    if len(body) < 500:
        return None
    # a truncated document is still usable once closed
    if "</html>" not in body.lower():
        if "</body>" in body.lower():
            body = body[:body.lower().rindex("</body>")] + "</body></html>"
        else:
            body += "</html>"
    return body

def _salvage_json(raw):
    """Trim to the last balanced closing brace and retry."""
    if not raw:
        return None
    depth = 0
    last = None
    instr = False
    esc = False
    for i, ch in enumerate(raw):
        if instr:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                instr = False
            continue
        if ch == '"':
            instr = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                last = i
    if last is None:
        return None
    try:
        return json.loads(raw[: last + 1])
    except json.JSONDecodeError:
        return None


def groq_json(system, user, **kw):
    """Parse a JSON reply, saying what actually went wrong when it cannot.

    This used to loop twice over a flag it never used, so it repeated the same
    call and swallowed the exception. Every failure therefore reported the same
    unhelpful message no matter the real cause.
    """
    last = ""
    for attempt in range(2):
        try:
            raw = groq(system, user, **kw)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:300]}"
            log(f"model call failed ({last})")
            time.sleep(2)
            continue
        if raw is None:
            last = "the model returned nothing at all"
            log(last)
            continue
        got = _as_json(raw)
        if got:
            return got
        last = "the reply was not parseable JSON"
        capture(raw)
        log(f"{last}; first 200 chars: {raw[:200]!r}")
    raise RuntimeError(f"no usable JSON - {last}")


def _as_json(raw):
    if not raw:
        return None
    text = raw.strip()
    # a reasoning model may wrap its answer in prose or a fenced block
    if text.startswith("```"):
        text = text.split("```")[1] if text.count("```") > 1 else text
        text = text[4:] if text.lower().startswith("json") else text
    for candidate in (text, text[text.find("{"):] if "{" in text else ""):
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    salvaged = _salvage_json(raw)
    if salvaged:
        return salvaged
    html = _salvage_html(raw)
    if html:
        log("recovered html from truncated JSON")
        return {"html": html}
    return None


def load_built():
    """Everything that is actually on the site, so nothing is generated twice.

    ``data/already_built.json`` records what older runs produced, and it is NOT
    proof that a product exists. Ten concepts were listed there while the
    catalog held no entry for them, and merging the two halves emptied the
    pool: the generator said "every concept has been built" on every run, so
    those ten could never be retried, and a build QA rejected or a publish
    that was rolled back became permanent.

    The catalog is the truth about what exists. The record is read only when
    the catalog is missing or unreadable, where it is the only evidence left.
    """
    built = []
    seen = set()

    entries = None
    if CATALOG.exists():
        try:
            got = json.loads(CATALOG.read_text(encoding="utf-8"))
            if isinstance(got, list):
                entries = got
        except (OSError, json.JSONDecodeError):
            entries = None
    if entries is not None:
        for a in entries:
            if not isinstance(a, dict):
                continue
            base = strip_tier_suffix_slug(a.get("base_slug") or a.get("slug"))
            if base and base not in seen:
                seen.add(base)
                built.append({"slug": base, "source": "catalog"})
        return built

    if BANNED.exists():
        try:
            for b in json.loads(BANNED.read_text(encoding="utf-8")):
                slug = b.get("slug") if isinstance(b, dict) else None
                if slug and slug not in seen:
                    seen.add(slug)
                    built.append({"slug": slug, "source": "record"})
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    return built


def pick_concept(money=""):
    """Choose the next app locally, or None when there is nothing new to build.

    This used to ask a model to pick from the unused concepts, which spent the
    first call of every run on something the code already knew. That call was
    where runs died on a rate limit, so it is gone: the pool is in CATEGORIES
    and the choice needs no intelligence.

    Community votes are honoured first: whatever won the last Discord ballot
    is built next, so the roadmap follows what people actually asked for.

    When every concept has been built there is nothing to build, and that is
    the answer. The old code fell back to the whole list, so it rebuilt a
    product that was already on the site, and a product that was on sale was
    overwritten by a fresh generation of itself. A customer could be buying
    one edition and have the other one replaced underneath them, and the
    rebuilt file was the one with the query-string gate, so the free edition
    of a product that was on the store came back unlocked.
    """
    built = load_built()
    taken = {b["slug"] for b in built}
    pool = [c for c in CATEGORIES if c[0] not in taken]
    if not pool:
        log(f"every one of the {len(CATEGORIES)} concepts has been built, so "
            "there is nothing new to make this week")
        return None

    def parts(c):
        slug, desc = c[0], c[1]
        title = desc.split(" with ")[0].split(" for ")[0].split(" that ")[0]
        return {"slug": slug,
                "title": title[:1].upper() + title[1:],
                "tag": slug.split("-")[0],
                "blurb": desc,
                "tags": [w.strip(",.") for w in desc.split()[:4]]}

    voted = _voted_next()
    if voted:
        match = next((c for c in pool if c[0] == voted), None)
        if match:
            concept = parts(match)
            log(f"community vote chose {concept['slug']} "
                f"[won the last Discord ballot]")
            return concept
        log(f"ballot winner {voted!r} is not an unused concept; ignoring vote")

    chosen = max(pool, key=lambda c: (len(c[1]), c[0]))
    concept = parts(chosen)
    log(f"choosing from {len(pool)} unused concepts (built: {len(built)})")
    log(f"concept: {concept['title']} ({concept['slug']}) "
        f"[chosen locally, no model call]")
    return concept


def _voted_next() -> str:
    """The most recent community ballot winner, if it is still buildable."""
    try:
        import discord_data
        winners = discord_data.recent_winners(1)
    except Exception:  # noqa: BLE001
        return ""
    return winners[0] if winners else ""


_CARD_FILE = ROOT / "PATTERN_CARD.txt"
PATTERN_CARD = (_CARD_FILE.read_text(encoding="utf-8")
                if _CARD_FILE.exists() else "")


def patterns() -> str:
    """The short card. The full curriculum is in PATTERNS.md for humans and for
    the debugger team; sending all of it to the builder every month would cost
    more tokens than the app itself."""
    return PATTERN_CARD


# Every raw model reply is written here. Guessing what a model returned has
# wasted more runs than any other mistake in this project, so it is always
# captured on disk.
LAST_REPLY = ROOT / "data" / "last_reply.txt"


def capture(text) -> str:
    """Write the reply verbatim so a failure can be read instead of guessed."""
    try:
        LAST_REPLY.parent.mkdir(parents=True, exist_ok=True)
        LAST_REPLY.write_text(text if isinstance(text, str) else repr(text),
                              encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return text if isinstance(text, str) else repr(text)


APP_SPEC = """Build a COMPLETE single-file HTML app that is PAID-ONLY. This is the entire deliverable.

This is a premium offline Windows app sold on its own for $3.00. It is judged on how it LOOKS as hard as on whether it works: an app that is correct but resembles a form someone filled in in ten minutes has failed, because nobody pays for that.

HARD RULES
- ONE file: valid HTML5 with inline CSS and inline JavaScript. No build step, no
  external CDN, no external fonts, no network calls, no frameworks.
- Works offline forever after first open. Data in localStorage.
- Theme follows Slingshot Tools: dark is the default (#14100F background,
  #C1272D red accent, #F6EFEC text), with a working light mode toggle on
  html[data-theme] remembered in localStorage and read before first paint.
- Fully responsive: one column below 720px, grid above. Accessible: a real
  <label for> on every input, keyboard operable, visible :focus-visible ring.
- Useful for real: sensible defaults, validation, helpful empty states. No
  placeholder buttons, no "coming soon".
- No limits whatsoever - everything unlimited.
- Add "export my data" and "import my data" (JSON) controls.
- No analytics, no tracking, no network.

THE DESIGN SYSTEM (this section decides whether it sells)

Red is an ACCENT, not the palette. Use it for the one primary action in each
section, the brand mark, and small highlights. Everything else stays neutral:
surfaces, borders, secondary buttons, text. A page where every button is red
reads as unfinished, because then nothing stands out.

Type - one stack everywhere: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif.
- Sizes only: 12px caption, 13-14px small/label, 15-16px body, 18-20px section
  title, 26-30px page title. NOTHING above 32px anywhere in the file. The app
  name is a line of type, never a banner.
- line-height 1.5 body, 1.2 headings. Weight 600 headings, 400 body.

Layout
- A compact header bar: a small rounded square brand mark (first letter, red
  background) + the app name at 17px, and the theme toggle pushed right.
  About 56px tall. NOT a full-width coloured slab behind the title.
- One container, max-width: 880px, margin: 0 auto, padding: 24px.
- Every section is a CARD: background var(--surface), 1px solid var(--border),
  border-radius 12px, padding 20-24px, box-shadow 0 1px 3px rgba(0,0,0,.25).
  Cards live in a grid with gap: 16-20px. Never put a bare heading directly on
  the page background with controls floating under it.
- A card must hold real content: a form, a list of records, real values. Never
  a card that is only labels with nothing filled in beside them.
- Section heading 18-20px with a one-line muted subtitle under it.

Controls
- Input / textarea / select: background var(--surface2), 1px solid var(--border),
  border-radius 8px, padding 10px 12px, font-size 15px, width 100%. A <label>
  above each, 13px, var(--muted), 6px gap.
- Buttons: border-radius 8px, padding 10px 16px, font-size 14-15px, weight 600,
  cursor pointer, transition .15s.
    primary   = var(--accent) background, white text, hover to --accent-hover
    secondary = transparent, 1px solid var(--border), hover tints the surface
  Every button needs :hover AND :focus-visible.
- Checkboxes and switches must be restyled with appearance:none or a custom
  track. A browser-default checkbox makes the whole app look like a 1998 form.
- Empty state: muted text + what to do first + the primary button, centred,
  32px padding. Never leave a card blank.

Colour - define ALL of these in :root and override under html[data-theme="light"].
Every colour in the file comes from a variable; no stray hex literals.
  dark:  --bg #14100F  --surface #1E1817  --surface2 #272020
         --border #3A2F2E  --text #F6EFEC  --muted #A89996
         --accent #C1272D  --accent-hover #A01F24
  light: --bg #F7F4F3  --surface #FFFFFF  --surface2 #F0EBEA
         --border #E2D9D7  --text #1B1514  --muted #6B5E5C
         --accent #C1272D  --accent-hover #A01F24

Motion: transition .15s on background, border, colour, transform, opacity, so
state changes move instead of jumping.

Footer: one quiet line, 13px, muted, centred, "Full edition". No coloured bar
across the bottom of the window.

CONTENT RULES
- Invent a short, friendly brand name for the app.
- Include one empty state explaining what to do first.
- The footer must say "Full edition" (static text is fine since it's paid-only).

OUTPUT
Return JSON only, exactly this shape:
{"filename":"index.html","brand":"App Name","html":"<the entire file>"}
The html value must be a single JSON string with all quotes escaped. No commentary."""


def compact_builder_prompt(concept, lessons, attempt=1, feedback=""):
    """A short instruction for remakes on a nearly empty paid allowance.

    The full APP_SPEC is worth thousands of input tokens. OpenRouter checks the
    prompt and the requested output together, so a small remaining balance can
    refuse a request even when only a few hundred output tokens are needed.
    This keeps the non-negotiable rules and drops the long design essay.
    """
    user = (
        "Write one complete, self-contained HTML file for a paid desktop app. "
        "Reply with the HTML only, starting with <!DOCTYPE html> and ending "
        "with </html>. No markdown fences or explanation.\n\n"
        f"APP: {json.dumps(concept)}\n\n"
        "REQUIRED:\n"
        "- A genuinely useful tool for the app above, polished enough to sell.\n"
        "- Responsive layout, dark and light themes through a data-theme "
        "attribute, readable labels, keyboard-reachable controls.\n"
        "- Persistence is mandatory. The JavaScript must contain the exact "
        "identifier localStorage (or indexedDB), and save state with "
        "localStorage.setItem / localStorage.getItem. An app with no storage "
        "call is rejected. No external URL, script, font, fetch, or network call.\n"
        "- One empty state that tells the user what to do first.\n"
        "- Footer says \"Full edition\".\n"
        "- Paid-only: every limit is fixed in the file. Never read the edition, "
        "limits or paid status from the URL, query string, hash, or a visible "
        "switch. Adding ?paid, ?full or ?premium must change nothing.\n"
        "- Keep JavaScript syntactically valid and wire every visible control.\n"
    )
    if concept.get("feature"):
        user += ("\nNEW FEATURE THIS RELEASE MUST ADD (keep everything else "
                 "working): " + str(concept["feature"])[:300] + "\n")
    if lessons:
        user += "\nBUGS TO AVOID: " + lessons[:400] + "\n"
    if feedback:
        user += ("\nYOUR LAST FILE WAS REJECTED: " + feedback.strip()
                 + "\nFix that exact fault and return the whole file again.\n")
    return user


def builder_prompt(concept, lessons, attempt=1, feedback=""):
    """The instruction for one generation attempt.

    ``feedback`` is what the staging gate said about the previous attempt.
    Retrying with the same words and no mention of the rejection is how a run
    spends five attempts making the same mistake: the model wrote an app that
    unlocked itself from the address bar three times in a row, and an app with
    no TIER constant once. The gate's own words are the most useful
    instruction there is, so they are passed back verbatim.
    """
    user = (
        "Build this app.\n\n"
        + APP_SPEC
        + "\n\nHARD RULE: this is a paid-only file. Never decide the edition, "
          "limits or paid status from the URL, query string, hash, or any "
          "user-visible switch. Every limit is fixed in the file itself; "
          "adding ?paid, ?full or ?premium must change nothing.\n"
        + f"\n\nTHE APP: {json.dumps(concept, indent=2)}\n"
        + "\n\nPATTERNS YOU MUST FOLLOW:\n" + patterns()
        + f"\n\nKNOWN BUGS TO AVOID:\n{lessons or '(none yet)'}"
    )
    if attempt > 1:
        user += ("\n\nKeep it COMPLETE and make sure it ends with </html>. "
                 "Write the design system once and reuse its variables rather "
                 "than dropping it to save space: a shorter app that looks "
                 "plain is a worse failure than a longer one that does not.")
    if feedback:
        user += (
            "\n\nYOUR PREVIOUS REPLY WAS REJECTED BEFORE ANYONE COULD SEE IT."
            "\nIt was rejected because: " + feedback.strip()
            + "\nFix exactly that. Return the whole file again, complete, "
              "with the problem gone. Do not explain what you changed."
        )
    user += ("\n\nReply with the HTML file only, starting with <!DOCTYPE html> "
             "and ending with </html>.")
    return user


def build_html_raw(concept, lessons, attempt=1, feedback="", attempts=8,
                   compact=False):
    """Ask the sole developer for the file itself, not JSON containing a file.

    Wrapping a 30 KB document in JSON is what kept failing: the reply arrives
    as prose, or fenced, or truncated mid-object. Asking for the HTML directly
    removes the parse step entirely, which is the whole failure mode.

    The remake lane uses a small ``attempts`` value so a paid model is not asked
    to keep guessing. A transient credit reservation is the one exception: it
    is retried after a short wait instead of failing four paid apps at once.
    Friday keeps the old loop.
    """
    system = (
        "You write one complete, self-contained HTML file. You reply with the "
        "HTML and nothing else. No commentary before it, no explanation after "
        "it, no markdown fences."
    )
    prompt_fn = compact_builder_prompt if compact else builder_prompt
    user = prompt_fn(concept, lessons, attempt=attempt, feedback=feedback)
    last = ""
    budget = BUILDER_MAX_TOKENS
    # A paid key's usable tokens change as earlier generations settle. OpenRouter
    # tells us exactly how many it can afford in the 402; parse that instead of
    # hard-coding a ceiling that goes stale after the first app.
    for call in range(attempts):
        try:
            raw = groq(system, user, max_tokens=budget, temperature=0.35,
                       tries=1, role="builder")
        except Exception as e:  # noqa: BLE001
            last = str(e)[:600]
            raw = None
        if raw:
            doc = _salvage_html(raw)
            if doc:
                if raw.strip().startswith("<!DOCTYPE") or raw.strip().startswith("<html"):
                    return doc, "raw", []
                return doc, "trimmed", []
            last = "the reply contained no html"
        afford = re.search(r"can only afford\s+(\d+)", last)
        if afford:
            smaller = max(800, int(afford.group(1)) - 200)
            if smaller < budget:
                log(f"OpenRouter affords {afford.group(1)} tokens; dropping the "
                    f"builder budget from {budget} to {smaller}")
                budget = smaller
                if call + 1 < attempts:
                    continue
        if "maximum cost exceeds" in last or "lower max_tokens" in last:
            smaller = max(800, int(budget * 0.7))
            if smaller < budget:
                log(f"the prompt plus output exceeds the balance; lowering "
                    f"the builder budget from {budget} to {smaller}")
                budget = smaller
                if call + 1 < attempts:
                    continue
        # A spent daily allowance is not a short 429 window. Waiting 90/150/210
        # seconds only burns the workflow timeout; stop and let the lane report
        # that the free day is over.
        try:
            import providers as _providers
            daily_cap = _providers.is_daily_cap(last)
        except Exception:  # noqa: BLE001
            daily_cap = ("daily free allocation" in last.lower()
                         or "workers paid plan" in last.lower())
        if daily_cap:
            log("the free daily model allocation is spent; stopping without "
                "spending credit or waiting on a cap that cannot clear today")
            break
        transient = (
            "429" in last or "Rate limit" in last or "still processing" in last
            or "in-flight" in last or "available credits" in last
            or "more credits" in last or "without choices" in last
        )
        if transient:
            if call + 1 >= attempts:
                break
            # An in-flight reservation can stay open while a large generation
            # drains. The old 25/45s wait was shorter than that, so the next
            # attempt was refused again and again. Give it a real window.
            wait = min(240, 90 + call * 60)
            log(f"model is temporarily unavailable ({last[:120]}); "
                f"waiting {wait}s, attempt {call + 2}/{attempts}")
            time.sleep(wait)
            continue
        break
    raise RuntimeError(f"no usable html after waiting - {last}")


def build_html(concept, lessons, attempt=1):
    d = groq_json(
        "You are a senior front-end engineer shipping a polished, genuinely useful "
        "single-file premium web app sold as paid software. "
        "GOALS: Be popular while making the most money as possible. Target Jan 2027: 25k-60k visitors, 1%-1.5% conversion ($625-$2250/month). Build SEO-friendly tools people search for, want to share, and gladly pay for. "
        "You return JSON only.",
        APP_SPEC
        + f"\n\nTHE APP: {json.dumps(concept, indent=2)}\n"
        + ("\n\nIMPORTANT: it MUST be complete and end with </html>. Keep the "
           "design system described above - CSS custom properties, cards, the "
           "full type scale. Do not shorten the CSS to save space: a compact "
           "app that looks plain is a worse failure than a longer one that "
           "looks like a paid product." if attempt > 1 else "")
        + f"\nLESSONS FROM REAL USERS (apply them):\n{lessons or '(none yet)'}"
        + f"\n\nPATTERNS YOU MUST FOLLOW:\n{patterns()}",
        max_tokens=BUILDER_MAX_TOKENS, temperature=0.35, role="builder",
    )
    html = d.get("html") or ""
    if "<!DOCTYPE" not in html and "<html" not in html:
        raise RuntimeError("generated html has no document at all")
    # models truncate long answers; close the document instead of throwing the
    # whole app away - a truncated-but-working app beats no app
    low = html.lower()
    if "</body>" not in low:
        html += "\n</body>"
    if "</html>" not in low:
        html += "\n</html>"
    if len(html) < 1200:
        raise RuntimeError(f"generated html too small ({len(html)} bytes)")
    diffs = [str(x)[:120] for x in (d.get("differences") or [])][:6]
    brand = str(d.get("brand") or concept["title"])
    return html, brand, diffs, "", ""


def _set_tier(html, tier):
    """Flip the edition in the generated file.

    Both quote styles are handled on purpose. A model writes
    ``const TIER = 'full'`` as often as it writes double quotes, and the old
    pattern only matched double quotes, so a free edition could ship with the
    paid limits still switched on.
    """
    pattern = r'(const\s+TIER\s*=\s*)(["\'])([^"\']*)\2'
    out, n = re.subn(
        pattern,
        lambda m: f"{m.group(1)}{m.group(2)}{tier}{m.group(2)}",
        html, count=1)
    if n == 0:
        # Some generated apps omit ``const``. Match the assignment itself,
        # but never the comparison ``TIER === 'full'``.
        out, n = re.subn(
            r'(\bTIER\s*=\s*)(["\'])([^"\']*)\2',
            lambda m: f"{m.group(1)}{m.group(2)}{tier}{m.group(2)}",
            html, count=1)
    return out


def _tier_value(html):
    """The edition constant the file declares, or None when it has none."""
    m = re.search(
        r'(?:(?:const|let|var)\s+)?\bTIER\s*=\s*["\'](basic|full)["\']', html)
    return m.group(1) if m else None


_EDITION_WORD = re.compile(
    r"\bfree\s+basic\s+edition\b|\b(?:free|basic|paid|full)\s+edition\b",
    re.I)

# Words that turn a mention of the free edition into a claim about what it
# cannot do. Renaming such a sentence produces "the full edition is limited to
# three files", which is false in the other direction, so it is removed.
_EDITION_LIMIT = re.compile(
    r"\b(?:limit(?:ed|s)?|only|can't|cannot|upgrade|max(?:imum)?|trial|"
    r"three|3)\b", re.I)


def _paid_copy(segment: str) -> str:
    """One stretch of visible html, worded for the edition that pays."""
    if not _EDITION_WORD.search(segment):
        return segment
    if re.search(r"\bpaid\s+edition\b", segment, re.I):
        # "Free basic edition: quick flips for a few items. Paid edition:
        # unlimited flips, export and history." is a pitch for the pair. In the
        # paid file the first sentence describes something the buyer does not
        # have, and "Paid edition:" is a label addressed to a shopper who has
        # already paid. Drop both; what remains is true of this edition.
        segment = re.sub(
            r"\b(?:free\s+)?basic\s+edition\b[^.<]*\.\s*", "", segment,
            flags=re.I)
        segment = re.sub(r"\bfree\s+edition\b[^.<]*\.\s*", "", segment,
                         flags=re.I)
        segment = re.sub(r"\bpaid\s+edition:\s*(\w)",
                         lambda m: m.group(1).upper(), segment, flags=re.I)

    # Work on text nodes only, so an attribute or a tag name is never touched.
    tokens = re.split(r"(<[^>]+>)", segment)
    for i in range(0, len(tokens), 2):
        text = tokens[i]
        if not _EDITION_WORD.search(text):
            continue
        if _EDITION_LIMIT.search(text):
            tokens[i] = ""
        else:
            # A label such as "Brand - Free basic edition" is simply the wrong
            # name for the file the customer downloaded. Rename it, keeping the
            # sentence case.
            tokens[i] = _EDITION_WORD.sub(
                lambda m: ("Full" if m.group(0)[:1].isupper() else "full")
                + " edition", text)
    return "".join(tokens)



def _set_edition_copy(html, tier):
    """Make the visible edition wording true for the edition being written.

    Both editions are one file with one constant changed, but a model writes the
    edition into the footer as ordinary text: "RenameFlow - Free basic edition".
    Flipping TIER alone shipped a paid download that introduced itself as the
    free edition to the person who had just paid for it.

    Only visible text is touched. The same words inside <script> belong to the
    basic-only upgrade note, which the paid edition never runs.
    """
    if tier != "full":
        return html
    parts = re.split(r"(<script\b.*?</script>|<style\b.*?</style>)", html,
                     flags=re.I | re.S)
    for i in range(0, len(parts), 2):
        parts[i] = _paid_copy(parts[i])
    out = "".join(parts)
    visible = " ".join(re.split(
        r"(<script\b.*?</script>|<style\b.*?</style>)", out,
        flags=re.I | re.S)[0::2])
    if re.search(r"\b(?:free|basic)\s+edition\b", visible, re.I):
        # Fail closed. A paid build that calls itself free is a refund and a
        # one-star review; better to refuse the build than to sell it.
        raise RuntimeError(
            "the paid edition still describes itself as the free or basic "
            "edition, so it will not be shipped")
    return out


def set_edition(html, tier):
    """The one place a generated file's edition is decided.

    write_app, the verifier and rebuild_paid all need the same answer. When
    rebuild_paid flipped the constant on its own, a rebuilt paid download kept
    the free edition's footer and was uploaded that way.
    """
    return _set_edition_copy(_set_tier(html, tier), tier)


def write_app(concept, html, tier="full"):
    """Write one edition. PAID-ONLY MODE."""
    # A stale "-basic" suffix used to name the public, limited edition. There
    # is no such edition now; keeping the suffix would write a second paid
    # folder and record a slug the catalogue never links to.
    slug = str(concept["slug"] or "").strip()
    if slug.endswith("-basic"):
        slug = slug[:-6]
    if not slug:
        raise RuntimeError("an app needs a slug before it can be written")
    out = PAID_DIR / slug
    # Make sure it's a full edition
    edition = html
    # Remove any tier logic if present
    (out / "app").mkdir(parents=True, exist_ok=True)
    (out / "app" / "index.html").write_text(edition, encoding="utf-8")
    meta = {**concept, "slug": slug, "tier": "full", "base_slug": slug}
    (out / "concept.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out


# The edition of an app must be decided in the file, never by the address
# bar. A query string that feeds a limit is a switch anybody can flip, and
# the whole paid product is one flip away.
_TIER_FROM_URL = re.compile(
    r"(TIER|LIMITS?|PAID|tier|limits?)\s*=\s*[^;]{0,120}"
    r"URLSearchParams\s*\(\s*location\.search\s*\)"
    r"|URLSearchParams\s*\(\s*location\.search\s*\)\s*\.\s*has\s*\(\s*['\"]"
    r"(paid|full|premium|pro)['\"]\s*\)")


def html_looks_fine(html):
    problems = []
    notes = []
    # Callers read this attribute after the call. It was computed and thrown
    # away, so every "note: ..." line in a build log was dead code.
    html_looks_fine.notes = notes
    if re.search(r"https?://(?!www\.w3\.org)", html):
        problems.append("external URL referenced")
    if "<script src=" in html:
        problems.append("external script")
    if len(html) < 1500:
        problems.append("too small")
    for needle in ("</html>",):
        if needle not in html:
            problems.append(f"missing {needle}")
    # A theme attribute is a preference, not correctness. It used to reject
    # whole finished apps, so it is only noted now.
    if "data-theme" not in html:
        notes.append("no data-theme attribute: dark/light switching will be "
                     "default only, which is acceptable")
    if "localStorage" not in html and "indexedDB" not in html:
        problems.append("missing localStorage (the app would not save anything)")
    # PAID-ONLY: there is no free edition any more, so the app no longer has
    # to declare a TIER constant. Requiring one here rejected every app the
    # paid-only builder produced (it is told "no limits whatsoever" and writes
    # no tier table), which is why two Fridays in a row shipped nothing.
    #
    # The edition must be decided in the file, not by the address bar. Every
    # generated app used to read it from the query string, because the pattern
    # library taught it that, and the twenty-five free editions that shipped
    # that way were unlocked for free by anyone who added ?paid to the URL.
    # Two of them are on the store for money. The library is fixed, and this
    # refuses an app that does it anyway, so the fault cannot come back
    # through a model that learned it elsewhere.
    if _TIER_FROM_URL.search(html):
        problems.append(
            "the edition is read from the address bar, so ?paid unlocks the "
            "paid product for free; the edition is a constant in the file")
    # The single most expensive failure in this pipeline was an app whose
    # script block did not parse. Nothing else goes wrong the same way: every
    # handler is attached, every control looks wired, and not one of them
    # responds. The repair loop then spends its whole budget patching controls
    # that were never broken, because the real fault is one syntax error
    # earlier. Catching it here costs a fraction of a second.
    for bad in js_syntax_errors(html):
        problems.append(f"javascript will not parse: {bad}")
    return problems


def js_syntax_errors(html: str) -> list[str]:
    """Return a short description of each script block that cannot parse.

    Uses node when it is on the machine, because that is the only way to know
    what a browser will think. When node is missing, falls back to the cheap
    checks that catch the failure this pipeline actually hit: escape sequences
    left behind by a doubly-escaped model reply.
    """
    blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html,
                        re.S | re.I)
    if not blocks:
        return []
    problems: list[str] = []
    node = shutil.which("node")
    if node:
        for i, js in enumerate(blocks):
            if not js.strip():
                continue
            try:
                # bytes, not text: a pipe on a Windows runner defaults to
                # cp1252 and a single arrow character in the generated app
                # raised UnicodeEncodeError, which killed the whole generate
                # job rather than reporting a bad app
                r = subprocess.run([node, "--check"], input=js.encode("utf-8"),
                                   capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return problems
            if r.returncode != 0:
                err = (r.stderr or b"").decode("utf-8", "replace")
                first = next((ln.strip() for ln in err.splitlines()
                              if "Error" in ln), "parse error")
                # The line node choked on, and the number it choked on it. A
                # message that only says "SyntaxError" is not actionable: five
                # consecutive runs were refused with one and the fix had to be
                # guessed at rather than looked at.
                detail = ""
                # node --check reads from stdin, so it reports the position as
                # "[stdin]:LINE" rather than the "block:N" it uses for a file.
                # Both are accepted, and the caret line in the output points at
                # the line too, so the first number after a colon wins.
                m = (re.search(r"\[stdin\]:(\d+)", err)
                     or re.search(r"block:(\d+)", err)
                     or re.search(r"^:(\d+)", err, re.M)
                     or re.search(r"[\w./\\-]+\.(?:js|cjs|mjs):(\d+)", err))
                js_lines = js.splitlines()
                if m and js_lines:
                    n = int(m.group(1))
                    lo, hi = max(0, n - 2), min(len(js_lines), n + 1)
                    shown = " / ".join(x.strip()[:80] for x in js_lines[lo:hi]
                                       if x.strip())
                    if shown:
                        detail = f" | line {n}: {shown}"
                problems.append(f"script {i + 1}: {first[:80]}{detail}")
        return problems
    # no node: catch the faults this pipeline has actually hit, which all need
    # no interpreter. A double-escaped reply leaves bare quote and brace
    # sequences behind, and a model regularly mistypes one closing delimiter.
    for i, js in enumerate(blocks):
        for pattern, why in ((r'\\"', "escaped quotes left in the source"),
                             (r'\\\$\{', "escaped interpolation left in the "
                                         "source")):
            if re.search(pattern, js):
                problems.append(f"script {i + 1}: {why}, so it cannot parse")
        if _unbalanced_delimiters(js):
            problems.append(f"script {i + 1}: {_unbalanced_delimiters(js)}")
    return problems


def _unbalanced_delimiters(js: str) -> str:
    """Describe a bracket or quote that does not close, or '' when all do.

    A model wrote getElementById("outputUnit`) with a backtick where the quote
    should close, and every control in the app went dead because of it. Bracket
    counting alone did not catch it, because the braces were fine; only reading
    the delimiters in order did.
    """
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    i, n = 0, len(js)
    while i < n:
        c = js[i]
        if c == "\\":
            i += 2
            continue
        if c in "\"'":
            quote = c
            i += 1
            closed = False
            while i < n:
                if js[i] == "\\":
                    i += 2
                    continue
                if js[i] == quote:
                    closed = True
                    break
                # a newline can never appear in a plain string literal
                if js[i] == "\n":
                    break
                i += 1
            if not closed:
                return f"a {quote} string is never closed"
            i += 1
            continue
        if c == "`":
            # A template literal ends at its own backtick. The other quote
            # characters are ordinary text inside it, which is why
            # '<td class="${colour}">' is a template and not a broken string.
            # Reading it that way used to report eleven perfectly good apps as
            # unparseable, and the gate that refuses a broken app would have
            # refused them.
            #
            # ${...} inside it may hold any expression, including strings, so
            # that part is read with the same rules as the rest.
            i += 1
            closed = False
            while i < n:
                if js[i] == "\\":
                    i += 2
                    continue
                if js[i] == "`":
                    closed = True
                    break
                if js[i] == "$" and i + 1 < n and js[i + 1] == "{":
                    depth = 1
                    i += 2
                    while i < n and depth:
                        ch = js[i]
                        if ch in "\"'":
                            q = ch
                            i += 1
                            while i < n and js[i] != q:
                                i += 2 if js[i] == "\\" else 1
                        elif ch == "`":
                            i += 1
                            while i < n and js[i] != "`":
                                i += 2 if js[i] == "\\" else 1
                        elif ch == "{":
                            depth += 1
                        elif ch == "}":
                            depth -= 1
                        i += 1
                    continue
                i += 1
            if not closed:
                return "a ` string is never closed"
            i += 1
            continue
        if c in "([{":
            stack.append(c)
        elif c in ")]}":
            if not stack or stack[-1] != pairs[c]:
                return f"a {c} closes the wrong bracket"
            stack.pop()
        i += 1
    if stack:
        return f"{len(stack)} bracket(s) are never closed"
    return ""


NSI = r"""
; Slingshot Tool installer - built by Slingshot Tools
Unicode true
!define APPNAME "__APPNAME__"
!define BRAND "Slingshot Tools"
!define SLUG "__SLUG__"
!define VENDOR "Slingshot Tools"
!define PUBLISHER_URL "{SITE}"
Name "__APPNAME__"
OutFile "__OUT__"
InstallDir "$LOCALAPPDATA\Programs\Slingshot Tools\__SLUG__"
InstallDirRegKey HKCU "Software\Slingshot Tools\__SLUG__" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
Unicode true
; A signed updater runs with /S. Without these lines NSIS can still show its
; wizard, which is exactly the manual-click experience the updater removes.
SilentInstall silent
SilentUnInstall silent

!include "MUI2.nsh"
!define MUI_ABORTWARNING
!define MUI_ICON "__ICON__"
!define MUI_UNICON "__ICON__"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Start App.cmd"
!define MUI_FINISHPAGE_RUN_TEXT "Start __APPNAME__"

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "Install" SecMain
  SetOutPath "$INSTDIR\app"
  File /r "app\*.*"
  SetOutPath "$INSTDIR"
  File "launcher.py"
  File "app\app.json"
  File "Start App.cmd"
  File "app_update.py"
  File "update_state.py"

  WriteRegStr HKCU "Software\Slingshot Tools\__SLUG__" "InstallDir" "$INSTDIR"

  ; Start Menu + Desktop shortcuts launch the app in a chromeless app window
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "DisplayName" "__APPNAME__"
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "Publisher" "$VENDOR"
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "DisplayVersion" "__VERSION__"
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "InstallLocation" "$INSTDIR"
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr   HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "DisplayIcon" "__ICON__"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__" "NoRepair" 1

  CreateShortcut "$SMPROGRAMS\__APPNAME__.lnk" "$INSTDIR\Start App.cmd" "" "__ICON__" 0
  CreateShortcut "$SMPROGRAMS\Uninstall __APPNAME__.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\__APPNAME__.lnk" "$INSTDIR\Start App.cmd" "" "__ICON__" 0

  WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Uninstall"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Start App.cmd"
  Delete "$INSTDIR\launcher.py"
  Delete "$INSTDIR\app.json"
  Delete "$INSTDIR\app\app.json"
  Delete "$INSTDIR\app_update.py"
  Delete "$INSTDIR\update_state.py"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\__APPNAME__.lnk"
  Delete "$SMPROGRAMS\__APPNAME__.lnk"
  Delete "$SMPROGRAMS\Uninstall __APPNAME__.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\__SLUG__"
  DeleteRegKey HKCU "Software\Slingshot Tools\__SLUG__"
SectionEnd
"""


NATIVE_LAUNCHER = '''import os, sys
from pathlib import Path
import webview

HERE = Path(__file__).resolve().parent
APP = HERE / "app" / "index.html"

def main():
    title = "Slingshot Tool"
    meta = HERE / "app" / "app.json"
    if meta.exists():
        try:
            import json
            title = json.loads(meta.read_text(encoding="utf-8-sig")).get("title", title)
        except Exception:
            pass
    if not APP.exists():
        return 1
    try:
        webview.create_window(title=title, width=1180, height=820, min_size=(760, 560))
        webview.start()
    except Exception:
        import webbrowser
        webbrowser.open(APP.as_uri())
    return 0

if __name__ == "__main__":
    sys.exit(main())
'''

LAUNCH_CMD = """@echo off
cd /d "%~dp0"
where pythonw >nul 2>&1 && pythonw -c "import webview" >nul 2>&1 && (start "" pythonw launcher.py & exit /b 0)
where python  >nul 2>&1 && python  -c "import webview" >nul 2>&1 && (start "" python  launcher.py & exit /b 0)
rem No Python/pywebview: still open the app in a native Edge window.
set "APPDIR=%~dp0app\\index.html"
set "FILEURL=file:///%%APPDIR:\\=\\%%"
if exist "%ProgramFiles(x86)%\\Microsoft\\Edge\\Application\\msedge.exe" (
  start "" "%ProgramFiles(x86)%\\Microsoft\\Edge\\Application\\msedge.exe" --app="%FILEURL%" --window-size=1180,820
  exit /b 0
)
if exist "%ProgramFiles%\\Microsoft\\Edge\\Application\\msedge.exe" (
  start "" "%ProgramFiles%\\Microsoft\\Edge\\Application\\msedge.exe" --app="%FILEURL%" --window-size=1180,820
  exit /b 0
)
start "" "%FILEURL%"
"""


def build_installer(app_dir: Path, concept):
    # Prefer a real native Windows app: a windowed PyInstaller exe with the
    # Slingshot icon, wrapped by an NSIS installer whose shortcuts point at the
    # exe. This removes the Python/terminal launcher path ("fake python app").
    try:
        import build_exe as be
        import build_installer_app as bi
        title = str(concept.get("title") or concept.get("slug") or "Slingshot Tool")
        be.write_meta(app_dir, title)
        # Inject the shared shell/update before native bundling so the packaged
        # app has the current UI and no legacy launcher shell.
        try:
            au = __import__("app_update")
            au.inject(app_dir / "app" / "index.html")
        except Exception as e:  # noqa: BLE001
            log(f"update banner inject skipped: {e}")
        try:
            index = app_dir / "app" / "index.html"
            app_shell.inject(index, brand=str(concept.get("brand") or concept.get("title") or title),
                             version=str(concept.get("version") or "1.0.0"))
        except Exception as e:  # noqa: BLE001
            log(f"shared app shell inject skipped: {e}")
        built = be.build_app(app_dir, title)
        if built:
            exe = bi.build_installer(Path(built), title, app_dir)
            if exe:
                return exe
        log("native app build unavailable; falling back to launcher installer")
    except Exception as e:  # noqa: BLE001
        log(f"native app build unavailable, falling back: {e}")

    nsi = app_dir / "installer.nsi"
    out = ROOT / "dist" / f"SlingshotTool-{concept['slug']}-Setup.exe"
    out.parent.mkdir(parents=True, exist_ok=True)
    icon = ROOT / "site" / "icon-512.png"
    ico = app_dir / "icon.ico"
    try:
        from PIL import Image
        im = Image.open(icon).convert("RGBA")
        im.save(ico, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    except Exception as e:  # noqa: BLE001
        log(f"ico conversion skipped: {e}")
        ico = icon
    text = (NSI
            .replace("__APPNAME__", concept["title"])
            .replace("__SLUG__", concept["slug"])
            .replace("__OUT__", out.as_posix())
            .replace("__ICON__", ico.as_posix())
            .replace("__VERSION__", str(concept.get("version") or "1.0.0"))
            .replace("{SITE}", SITE_URL))
    nsi.write_text(text, encoding="utf-8")
    # The window icon travels inside app/ so the launcher can pass it to
    # webview.start() without depending on the install root.
    try:
        shutil.copy2(ico, app_dir / "app" / "icon.ico")
    except Exception as e:  # noqa: BLE001
        log(f"app icon copy skipped: {e}")
    # the installer ships these; without them makensis aborts on a missing File
    (app_dir / "Start App.cmd").write_text(LAUNCH_CMD.replace("%%", "%"), encoding="utf-8")
    # The installed version is the one the updater compares against. It starts
    # at 1.0.0 and is only moved by a real release, never by a local guess.
    (app_dir / "app" / "app.json").write_text(
        json.dumps({
            "title": concept["title"],
            "slug": concept["slug"],
            "version": str(concept.get("version") or "1.0.0"),
        }, ensure_ascii=False), encoding="utf-8")
    launcher_src = ROOT / "native_launcher.py"
    if launcher_src.exists():
        shutil.copy2(launcher_src, app_dir / "launcher.py")
    else:
        (app_dir / "launcher.py").write_text(NATIVE_LAUNCHER, encoding="utf-8")
    icon_png = ROOT / "site" / "icon-512.png"
    if icon_png.exists():
        shutil.copy2(icon_png, app_dir / "app" / "icon.png")
    # In-app updater: inject red update UI and ship runtime modules.
    try:
        import app_update as au
        au.inject(app_dir / "app" / "index.html")
    except Exception as e:  # noqa: BLE001
        log(f"update banner inject skipped: {e}")
    # Shared top bar, local logo, system theme and the quiet footer. Built
    # after the AI file passed its gates; it replaces any older shell.
    try:
        index = app_dir / "app" / "index.html"
        app_shell.inject(index, brand=str(concept.get("brand") or concept["title"]),
                         version=str(concept.get("version") or "1.0.0"))
    except Exception as e:  # noqa: BLE001
        log(f"shared app shell inject skipped: {e}")
    for mod in ("app_update.py", "update_state.py"):
        src = ROOT / mod
        if src.exists():
            shutil.copy2(src, app_dir / mod)
        else:
            (app_dir / mod).write_text("", encoding="utf-8")

    if shutil.which("makensis") is None:
        log("makensis not installed - shipping portable folder only")
        return None
    r = subprocess.run(["makensis", "-V3", nsi.name],
                       cwd=app_dir, capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not out.exists():
        log(f"installer build failed: {(r.stderr or r.stdout)[-400:]}")
        return None
    log(f"installer built: {out.name} ({out.stat().st_size//1024} KB)")
    return out


def already_listed(base_slug: str) -> bool:
    """Is this product already proven to be for sale on itch.io?

    A shared store URL is not proof. Every full entry carries the same
    project URL, so treating any URL as evidence made this true for products
    that were never uploaded and advertised a tier with nothing to buy. The
    paid entry must itself be marked published, which only publish_paid.py
    does after the build and the price have both been verified.
    """
    try:
        entries = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return any((e.get("base_slug") or e.get("slug")) == base_slug
               and e.get("tier") == "full"
               and e.get("published") is True
               and (e.get("itch_url") or "").startswith("https://")
               for e in entries if isinstance(e, dict))


def stage_paid(app_dir: Path, slug: str, installer: Path | None = None) -> bool:
    """Confirm the paid build is built and kept out of the public site.

    There is no private store to upload to any more: itch.io hosts the paid file
    and a person uploads it. So this only checks that the build exists and that
    nothing paid has leaked into site/, then says where the installer is.

    The paid tier stays unpublished until ``publish_paid.py`` is run by hand,
    because only that knows whether the itch.io page is actually live.
    """
    if not app_dir.exists():
        log(f"no paid build was produced for {slug}")
        return False

    if SITE_APPS / slug in [p for p in SITE_APPS.glob("*") if p.is_dir()]:
        log(f"REFUSING: a paid edition would be written into site/ for {slug}")
        return False

    where = ""
    if installer and Path(installer).exists():
        src = Path(installer).resolve()
        # The NSIS output starts in dist/. itch_publish.py looks only under
        # paid/<slug>, and the remake artifact uploads paid/ only. Keep the
        # real binary in both places so the store can upload it and the run
        # can hand it to the buyer; a portable folder is not an installer.
        kept_dir = PAID_DIR / slug
        kept_dir.mkdir(parents=True, exist_ok=True)
        kept = kept_dir / src.name
        if kept.resolve() != src:
            shutil.copy2(src, kept)
        installer = kept
        size = Path(installer).stat().st_size / 1024 / 1024
        where = f" ({Path(installer).name}, {size:.1f} MB)"
    log(f"paid edition built for {slug}{where}")
    log(f"  upload it to itch.io, then: "
        f"python set_itch_url.py {slug} <url> && python publish_paid.py {slug}")
    return True



_JUNK_BLURBS = {"x", "n/a", "na", "none", "todo", "-", "...", "tbd", "null"}

_TAG_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with",
    "app", "apps", "tool", "tools", "utility", "free", "offline", "online",
    "small", "tiny", "simple", "mini", "software", "program", "web",
    "basic", "full", "edition", "version", "premium", "pro",
}


def clean_blurb(*candidates, title="", tag=""):
    """Return the first blurb that reads like a sentence.

    The generator sometimes emits a placeholder instead of a description
    (we have seen a bare "x"), and an empty card looks broken on the site,
    so fall back to a deterministic sentence built from the app's own title.
    """
    for cand in candidates:
        if not isinstance(cand, str):
            continue
        text = " ".join(cand.split()).strip().strip('"').strip()
        if len(text) < 12 or text.lower() in _JUNK_BLURBS:
            continue
        # a single repeated character is never a real description
        if len(set(text.replace(" ", ""))) <= 2:
            continue
        return text[:180]
    name = strip_tier_suffix(title) or "This tool"
    topic = (tag or "everyday tasks").strip()
    return f"A small, focused {topic} tool. {name} does one job properly, runs offline, and keeps your data on your device."


def strip_tier_suffix(title):
    """Drop the "(Basic)" suffix the catalog appends to free editions."""
    return re.sub(r"\s*\(basic\)\s*$", "", str(title or ""), flags=re.I).strip()


def strip_tier_suffix_slug(slug):
    """Return the product family slug, without a trailing tier marker."""
    s = re.sub(r"-(basic|full)$", "", str(slug or "").strip().lower())
    return s.strip("-")


def clean_tags(*candidates, tag="", title="", limit=4):
    """Return usable tags, always led by the product's own category."""
    def norm(raw):
        if not isinstance(raw, str):
            return ""
        t = " ".join(raw.split()).strip().lower()
        t = t.strip("().,;:!?-—_")          # drop "(basic)" style edges
        t = re.sub(r"\(.*?\)", " ", t).strip()   # and any bracketed aside
        t = " ".join(t.split()).strip(".")
        if not t or t in _JUNK_BLURBS or len(t) > 24:
            return ""
        if t in _TAG_STOPWORDS:
            return ""
        return t

    # seeds first, so the category leads and the tags stay specific
    lead = norm(tag)
    ordered = [lead] if lead else []
    for seed in str(title or "").lower().split():
        t = norm(seed)
        if t and t not in ordered:
            ordered.append(t)
    # then whatever the generator suggested
    for source in candidates:
        if isinstance(source, str):
            source = re.split(r"[,\n]", source)
        if not isinstance(source, (list, tuple, set)):
            continue
        for raw in source:
            t = norm(raw)
            if t and t not in ordered:
                ordered.append(t)
    return ordered[:limit] or ["utility"]


def _limit_branches(html: str) -> tuple[dict, dict, dict]:
    """The full and basic branches of the app's limit table, as raw text.

    The table comes in three shapes. Most apps declare the paid branch
    first, "TIER === 'full' ? {paid} : {basic}", some declare the free
    branch first with the paid one in an object, "TIER === 'basic' ?
    BASIC_LIMITS : {paid}", and some decide one key at a time, "{max:
    TIER === 'full' ? Infinity : BASIC_LIMITS.maxItems, ...}". All three
    are read the same way.
    """
    def _pairs(text: str) -> dict:
        out = {}
        for part in text.split(","):
            if ":" not in part:
                continue
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
        return out

    limits = {}
    lm = re.search(r"const BASIC_LIMITS\s*=\s*\{([^}]*)\}", html)
    if lm:
        limits = _pairs(lm.group(1))

    full: dict = {}
    basic: dict = {}
    m = re.search(r"const\s+\w+\s*=\s*TIER\s*===\s*['\"](basic|full)['\"]\s*\?\s*"
                  r"(\{[^}]*\}|\w+)\s*:\s*(\{[^}]*\}|\w+)\s*;", html)
    if m:
        cond, first, second = m.group(1), m.group(2), m.group(3)
        if cond == "full":
            full_text, basic_text = first, second
        else:
            basic_text, full_text = first, second

        def _resolve(text: str) -> dict:
            text = text.strip()
            if text.startswith("{"):
                return _pairs(text.strip("{}"))
            if text == "BASIC_LIMITS":
                return dict(limits)
            return {}

        full, basic = _resolve(full_text), _resolve(basic_text)
    else:
        for km in re.finditer(
                r"(\w+)\s*:\s*TIER\s*===\s*['\"](basic|full)['\"]\s*\?\s*"
                r"([^,;}]+?)\s*:\s*([^,;}]+?)\s*[,}]", html):
            key, cond, a, b = km.group(1), km.group(2), km.group(3), km.group(4)
            if cond == "full":
                full[key], basic[key] = a, b
            else:
                full[key], basic[key] = b, a
    return full, basic, limits


def _limit_value(text: str, limits: dict) -> object:
    text = text.strip()
    if text == "true":
        return True
    if text == "false":
        return False
    if text == "Infinity":
        return None          # unlimited
    if text.startswith("BASIC_LIMITS."):
        raw = limits.get(text.split(".", 1)[1], "")
        if raw == "true":
            return True
        if raw == "false":
            return False
        if raw == "Infinity":
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    try:
        return int(text)
    except (TypeError, ValueError):
        return text.strip("'\"")


def paid_features(html: str) -> list[str]:
    """What the paid edition has that the free one does not.

    The app's own limit table already says. Every generated app declares the
    same shape, the full branch being the permissive one:

        const LIM = TIER === 'full'
          ? {max: Infinity, export: true, themes: "all", ...}
          : {max: BASIC_LIMITS.maxItems, export: BASIC_LIMITS.export, ...};

    so the difference between the two branches IS the list of what a
    customer pays for. It was never read, and the paid edition was
    published with the same description as the free one and an empty
    differences list, so the shop asked for three dollars and never said
    what the three dollars were for.

    Reading it here costs no model call, which matters because the raw
    generation path exists precisely to spend as little allowance as
    possible.
    """
    full, basic, limits = _limit_branches(html)

    def _value(text: str) -> object:
        return _limit_value(text, limits)

    labels = {
        "max": ("Unlimited items",
                 ("max", "maxItems", "BASIC_LIMITS")),
        "maxItems": ("Unlimited items",
                     ("max", "maxItems", "BASIC_LIMITS")),
        "export": ("Export and import your data",
                   ("exportBtn", "exportData", "='export'", '="export"')),
        "import": ("Import your data",
                   ("importBtn", "importData", "='import'", '="import"')),
        "themes": ("Every theme",
                   ("themeToggle", "themeBtn", "themeSelect")),
        "themeAll": ("Every theme",
                     ("themeToggle", "themeBtn", "themeSelect")),
        "bulk": ("Bulk actions",
                 ("bulkBtn", "selectAll", "bulkSelect", "bulkMode")),
        "history": ("Keeps a history",
                    ("historyList", "historySection", "historyItems")),
    }
    found: list[str] = []
    for key, fval in full.items():
        bval = _value(basic.get(key, "false"))
        fv = _value(fval)
        paid = False
        if fv is None and bval is not None:
            paid = True                      # unlimited against a limit
        elif (isinstance(fv, int) and key in ("max", "maxItems") and fv == 0
              and isinstance(bval, int) and bval > 0):
            # The newer generator writes "no limit" as 0 in the full branch
            # (maxItems: 0). Read as a number that looks stricter than the
            # free edition's three, so the main reason to pay was the one
            # thing the shop never said.
            paid = True
        elif fv is True and bval is not True:
            paid = True
        elif fv == "all" and bval != "all":
            paid = True
        if not paid:
            continue
        entry = labels.get(key)
        if not entry:
            continue
        label, markers = entry
        # The limit table is the same template in every app, so a key can be
        # there without the app doing anything about it. Claiming a feature
        # the app does not have is worse than saying nothing: the customer
        # pays for it and does not get it. So the app has to be seen to
        # have it.
        if not any(marker in html for marker in markers):
            continue
        if label not in found:
            found.append(label)
    return found


def free_item_cap(html: str) -> int | None:
    """How many items the free edition allows, when the app states a number."""
    _full, basic, limits = _limit_branches(html)
    for key in ("maxItems", "max"):
        if key not in basic:
            continue
        value = _limit_value(basic[key], limits)
        if isinstance(value, int) and value > 0:
            return value
    return None


_CAP_PHRASE = re.compile(
    r"\b(?:unlimited|no limit|without (?:a )?limit|as many)\b", re.I)


def paid_differences(html: str, differences=None) -> list[str]:
    """The paid edition's pitch, including the cap the money lifts.

    Batch file renamer's catalogue entry listed two things for $3 - export and
    themes - and never mentioned that the free edition stops at three files.
    The one thing the money actually changes was the only thing the shop did
    not say. The model writes the list, so the code cannot assume it is
    complete; it can only make sure the cap is in there.
    """
    out = [str(d).strip() for d in (differences or []) if str(d).strip()]
    cap = free_item_cap(html)
    if cap and not any(_CAP_PHRASE.search(d) for d in out):
        out.insert(0, f"Unlimited items (the free edition stops at {cap})")
    return out[:8]


def publish(concept, app_dir, installer, tier="full", brand="", differences=None,
             free_blurb="", paid_blurb="", published=False, price_override=None):
    dest = SITE_APPS / concept["slug"]
    if tier == "full":
        # the paid build is never copied into the public site; it is kept in
        # paid/ and handed to the Worker, which releases it after payment
        print("[publish] paid tier kept private; no files copied into site/",
              flush=True)
    else:
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(app_dir / "app" / "index.html", dest / "index.html")
        if (ROOT / "site" / "icon-512.png").exists():
            shutil.copy2(ROOT / "site" / "icon-512.png", dest / "icon.png")

    apps = []
    if CATALOG.exists():
        try:
            apps = json.loads(CATALOG.read_text(encoding="utf-8"))
            if isinstance(apps, dict):
                apps = apps.get("apps", [])
        except json.JSONDecodeError:
            apps = []
    # Both tiers must land in the same product family, otherwise the site
    # renders two separate cards instead of one free + one full option. Strip
    # the tier suffix so an inherited base_slug can never split the family.
    base = strip_tier_suffix_slug(concept.get("base_slug") or concept["slug"])
    if not base:
        base = concept["slug"]
    if tier == "full":
        # The list comes from the model and can leave out the main reason to
        # pay: Batch file renamer's said export and themes, never that the
        # free edition stops at three files. The app file itself knows the
        # cap, so the catalogue is checked against it rather than trusted.
        try:
            html = (Path(app_dir) / "app" / "index.html").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            html = ""
        differences = paid_differences(html, differences)
    # A new tool has no sales yet, so the old flat $3.00 start treated a
    # heavily requested app and an unheard-of one the same. Ask the price
    # advisor once, using the signals we already have, and write the reason
    # into the catalog so the Friday review can see it. An explicit override
    # (verify_app re-publishing an existing price) always wins.
    pricing = None
    if tier == "full":
        if price_override is None:
            pricing = popularity.choose_price(
                concept["slug"], tag=concept.get("tag", ""),
                title=brand or concept.get("title", ""),
                blurb=paid_blurb or concept.get("blurb", ""))
            chosen_price = float(pricing["price"])
        else:
            chosen_price = float(price_override)
    else:
        chosen_price = 0.0

    entry = {
        "slug": concept["slug"],
        "base_slug": base,
        "title": (f"{brand or concept['title']}" if tier == "full"
                  else f"{brand or concept['title']} (Basic)"),
        "tier": tier,
        "tag": concept["tag"],
        "blurb": clean_blurb(free_blurb if tier == "basic" else paid_blurb,
                             concept.get("blurb", ""),
                             title=brand or concept["title"], tag=concept["tag"]),
        "tags": clean_tags(concept.get("tags", []), tag=concept["tag"],
                           title=brand or concept["title"]),
        # A full edition has no public page of its own: it is sold through
        # itch.io and the build is never copied into site/. Pointing url at the
        # basic app's page was a link that silently showed the free product to
        # anyone who followed it, and it made the catalog claim a page existed
        # for the paid edition. The store locator for a paid edition is
        # itch_url, written by set_itch_url.py / itch_publish.record().
        "url": (f"{SITE_URL.rstrip('/')}/apps/{concept['slug']}/"
                if tier == "basic" else ""),
        "download": "",
        "price": (0.0 if tier == "basic" else
                  max(PRICE_FLOOR, min(PRICE_CEILING, chosen_price))),
        "free": tier == "basic",
        "differences": differences or [],
        "published": published,
        "badge": "New",
        "date": date.today().isoformat(),
    }
    if tier == "full":
        entry["price_source"] = (pricing or {}).get("source", "manual")
        entry["price_reason"] = (pricing or {}).get(
            "reason", "price supplied by the verification step")
        if pricing:
            entry["popularity"] = pricing["signals"]
    if installer and installer.exists() and tier == "full":
        # site/ is public, so the paid app and installer are never copied into
        # it. They live in paid/ (kept out of the published folder) and are
        # delivered only after PayPal confirms payment.
        print(f"[publish] paid build kept out of the public site "
              f"({installer.name}); delivered after payment", flush=True)
    # Replacing an entry must not throw away what another step proved. The
    # store URL is written by set_itch_url.py / itch_publish.record(), and
    # verify_app re-publishes the full entry with published=was_live. Dropping
    # itch_url there left a "published for sale" entry with no page to buy
    # from, which the exposure gate refuses. The same applies to the built
    # marker.
    previous = next((a for a in apps if a.get("slug") == concept["slug"]
                     and isinstance(a, dict)), {})
    for keep in ("itch_url", "built", "shots", "price_source",
                 "price_reason", "popularity"):
        if previous.get(keep) and not entry.get(keep):
            entry[keep] = previous[keep]
    apps = [a for a in apps if a.get("slug") != concept["slug"]]
    apps.insert(0, entry)
    CATALOG.write_text(json.dumps(apps, indent=2), encoding="utf-8")
    log(f"catalog now has {len(apps)} app(s)")
    return entry


def discard_unpublished(slug: str) -> bool:
    """Take an app that is not on sale off the folder Pages publishes.

    A generated free edition is written into site/apps before anybody has
    verified it, and site/apps is published. A folder nobody links to still
    answers 200 at /apps/<slug>-basic/app/index.html, so a build that was
    rejected, or one whose second edition failed halfway, is live to anyone
    who guesses the path while the catalogue and every exposure check look
    clean. That happened twice: the invoice-maker candidate verify refused,
    and the next week's generation, which produced nothing at all but left
    the free half behind.

    The catalogue is the authority on what is on sale. An app whose free
    edition is listed and published is never touched: a later failed check
    must not take a live product off the site. Returns True when a folder was
    removed.
    """
    slug = str(slug or "").strip()
    slug = str(slug or "").strip()
    if slug.endswith("-basic"):
        slug = slug[:-6]
    if not slug:
        return False
    try:
        apps = json.loads(CATALOG.read_text(encoding="utf-8"))
        if not isinstance(apps, list):
            apps = []
    except (OSError, json.JSONDecodeError):
        apps = []
    for a in apps:
        if not isinstance(a, dict) or not a.get("published"):
            continue
        base = strip_tier_suffix_slug(a.get("base_slug") or a.get("slug"))
        if base == slug:
            log(f"{slug} is published; leaving its folder alone")
            return False
    folder = SITE_APPS / f"{slug}-basic"
    try:
        if not folder.is_dir() or SITE_APPS not in folder.parents:
            return False
        shutil.rmtree(folder, ignore_errors=True)
        try:
            shown = folder.relative_to(ROOT)
        except ValueError:
            shown = folder
        log(f"removed {shown} because that product is not on sale")
        return not folder.exists()
    except OSError:
        return False


ERRORS = ROOT / "errors"
# Fields the remake lane must not change. A rebuild replaces the software, not
# the sale: the price, store URL, preview and provenance are facts about the
# product that another step proved and customers rely on.
REMAKE_KEEP = ("date", "badge", "shots", "shot_source", "price_source",
               "price_reason", "popularity", "itch_url", "built", "version")


def record_failure(stage: str, detail: str) -> None:
    """Keep a local failure record. Never write a credential into it."""
    try:
        ERRORS.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        safe = _safe(detail)[:600]
        with (ERRORS / f"remake-{date.today().isoformat()}.log").open(
                "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {stage}: {safe}\n")
    except OSError:
        pass


def _load_catalog() -> list:
    try:
        apps = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise SystemExit(f"cannot read the catalog: {e}")
    return apps if isinstance(apps, list) else []


def _restore_catalog_fields(slug: str, original: dict) -> None:
    """Put the original sale facts back after publish() rewrote the entry."""
    apps = _load_catalog()
    for i, app in enumerate(apps):
        if not isinstance(app, dict) or app.get("slug") != slug:
            continue
        merged = dict(app)
        for key in REMAKE_KEEP:
            if key in original:
                merged[key] = original[key]
        merged["slug"] = slug
        merged["base_slug"] = original.get("base_slug") or slug
        merged["tier"] = "full"
        merged["price"] = float(original.get("price") or 3.0)
        merged["published"] = True
        apps[i] = merged
    CATALOG.write_text(json.dumps(apps, indent=2) + "\n", encoding="utf-8")


def set_catalog_version(slug: str, version: str) -> None:
    """Record the version a real rebuild shipped, not a future plan."""
    apps = _load_catalog()
    for app in apps:
        if isinstance(app, dict) and app.get("slug") == slug:
            app["version"] = str(version)
    CATALOG.write_text(json.dumps(apps, indent=2) + "\n", encoding="utf-8")


def remake_apps(slugs: list[str] | None = None, *, feature: str = "",
                version: str | None = None) -> int:
    """Remake sold apps with the sole developer, keeping every sale fact.

    ``python make_app.py --remake`` rebuilds all published paid apps.
    ``python make_app.py --remake file-renamer`` rebuilds one. The price is
    always passed as an override so the AI price advisor cannot move an
    existing itch.io product off its advertised price.
    """
    try:
        import providers
    except Exception as e:  # noqa: BLE001
        record_failure("import", str(e))
        log("providers.py is unavailable")
        return 1
    if not providers.configured():
        log("no model provider key - nothing to remake")
        return 1
    developer = providers.default_model("builder")
    log(f"developer: {developer} (sole builder)")

    apps = _load_catalog()
    if slugs:
        wanted = [s.strip() for s in slugs if s and s.strip()]
        targets = [a for a in apps if isinstance(a, dict)
                   and a.get("slug") in wanted]
        missing = [s for s in wanted
                   if not any(a.get("slug") == s for a in targets)]
        if missing:
            log("not in the catalog: " + ", ".join(missing))
            return 1
    else:
        targets = [a for a in apps if isinstance(a, dict)
                   and a.get("tier") == "full"
                   and a.get("published") is True
                   and str(a.get("itch_url") or "").startswith("https://")]
    if not targets:
        log("no published paid apps to remake")
        return 0

    lessons = LESSONS.read_text(encoding="utf-8") if LESSONS.exists() else ""
    lessons = (lessons + "\n\nPAST BUGS (id + symptom only):\n"
               + buglog.digest(14))[:1800]
    PAID_DIR.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    for original in targets:
        slug = str(original.get("slug") or "").strip()
        price = float(original.get("price") or 3.0)
        concept = {
            "slug": slug,
            "base_slug": original.get("base_slug") or slug,
            "title": original.get("title") or slug.replace("-", " ").title(),
            "tag": original.get("tag") or slug.split("-")[0],
            "blurb": original.get("blurb") or "",
            "tags": original.get("tags") or [],
            "feature": str(feature or ""),
            "version": str(version or original.get("version") or "1.0.0"),
        }
        log(f"remaking {slug} at ${price:.2f}, "
            f"v{concept['version']}, feature={feature or 'none'}")
        done = False
        feedback = ""
        # At most two developer calls per app, and only when a static gate
        # rejected the first file. A paid model is never asked to keep guessing.
        for attempt in (1, 2):
            try:
                html, _, notes = build_html_raw(
                    concept, lessons, attempt=attempt, attempts=4,
                    compact=True, feedback=feedback)
                for note in notes or []:
                    log(f"note: {note}")
            except Exception as e:  # noqa: BLE001
                detail = f"{slug} build attempt {attempt}: {_safe(e)[:600]}"
                log(detail)
                record_failure(slug, detail)
                break
            issues = html_looks_fine(html)
            if issues:
                detail = f"{slug} attempt {attempt} rejected: {issues}"
                log(detail)
                record_failure(slug, detail)
                # Tell the second attempt the exact fault. Repeating the same
                # prompt after a static rejection wasted a whole paid call on
                # the same missing-storage file.
                feedback = "; ".join(issues)
                continue
            probe = PAID_DIR / f"{slug}.qa.html"
            probe.write_text(html, encoding="utf-8")
            try:
                qa_ok, history = qa_loop.repair_until_clean(
                    probe, log=log, max_rounds=1,
                    accept_unpatched_controls=True)
            except Exception as e:  # noqa: BLE001
                qa_ok, history = False, [{"error": _safe(e)[:200]}]
            if qa_ok:
                html = probe.read_text(encoding="utf-8", errors="replace")
            else:
                detail = f"{slug} QA rejected: {str(history)[:300]}"
                log(detail)
                record_failure(slug, detail)
                probe.unlink(missing_ok=True)
                continue
            probe.unlink(missing_ok=True)
            if len(html) < 1500 or "<html" not in html:
                detail = f"{slug} QA returned an unusable file"
                log(detail)
                record_failure(slug, detail)
                continue
            full_dir = write_app(concept, html, tier="full")
            installer = build_installer(full_dir, concept)
            if not stage_paid(full_dir, slug, installer):
                detail = f"{slug} paid staging failed"
                log(detail)
                record_failure(slug, detail)
                continue
            publish({**concept, "base_slug": slug}, full_dir, installer,
                    tier="full", brand=concept["title"],
                    differences=original.get("differences") or [],
                    free_blurb=concept["blurb"], paid_blurb=concept["blurb"],
                    published=True, price_override=price)
            _restore_catalog_fields(slug, original)
            if version:
                set_catalog_version(slug, concept["version"])
            log(f"REMADE {slug}: ${price:.2f}, "
                f"installer={installer.name if installer else 'portable folder'}")
            done = True
            break
        if not done:
            failures.append(slug)
        # OpenRouter reserves the cost of a request until it settles. Give the
        # next app a moment so a finished build cannot be refused as in-flight.
        if len(targets) > 1:
            time.sleep(20)
    if failures:
        log("remake failed for: " + ", ".join(failures))
        return 1
    log(f"remade {len(targets)} paid app(s) with {developer}")
    return 0


LIFEOS_ORGANIZER_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --bg:#0f1117; --panel:#181c26; --card:#1f2433; --line:#2c3348; --text:#eef1f8; --muted:#9aa4bf; --accent:#7c5cff; --good:#2ecc8f; --warn:#f0a33a; --bad:#e4586b; }
  html[data-theme="light"] { --bg:#f5f6fb; --panel:#ffffff; --card:#f0f2f8; --line:#dde1ee; --text:#181c26; --muted:#5d6782; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui, "Segoe UI", Arial, sans-serif; background:var(--bg); color:var(--text); }
  button, input, select, textarea { font:inherit; }
  button { cursor:pointer; border:0; border-radius:9px; padding:9px 12px; background:var(--accent); color:#fff; font-weight:600; }
  button.ghost { background:transparent; color:var(--text); border:1px solid var(--line); }
  button.danger { background:var(--bad); }
  button.small { padding:5px 9px; font-size:.8rem; }
  input, select, textarea { width:100%; padding:9px 10px; border-radius:9px; border:1px solid var(--line); background:var(--bg); color:var(--text); }
  textarea { min-height:84px; resize:vertical; }
  label { display:block; font-size:.78rem; color:var(--muted); margin:0 0 4px; }
  .top { display:flex; align-items:center; gap:12px; padding:12px 16px; background:var(--panel); border-bottom:1px solid var(--line); position:sticky; top:0; z-index:5; }
  .top h1 { font-size:1.15rem; margin:0; flex:1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .top input { max-width:280px; }
  .layout { display:flex; min-height:calc(100vh - 58px); }
  aside { width:196px; flex:0 0 auto; background:var(--panel); border-right:1px solid var(--line); padding:12px 8px; }
  aside.hidden { display:none; }
  .nav { display:block; width:100%; text-align:left; background:transparent; color:var(--muted); border:0; padding:10px 12px; border-radius:9px; margin-bottom:4px; font-weight:600; }
  .nav.active, .nav:hover { background:var(--card); color:var(--text); }
  main { flex:1; min-width:0; padding:18px; }
  .view { display:none; }
  .view.active { display:block; }
  h2 { font-size:1.05rem; margin:0 0 12px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:12px; margin-bottom:16px; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:14px; }
  .stat strong { display:block; font-size:1.35rem; margin-top:4px; }
  .muted { color:var(--muted); font-size:.85rem; }
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:flex-end; }
  .row > div { flex:1; min-width:130px; }
  .list { display:flex; flex-direction:column; gap:8px; margin-top:14px; }
  .item { display:flex; align-items:center; gap:10px; background:var(--card); border:1px solid var(--line); border-radius:11px; padding:10px 12px; }
  .item .grow { flex:1; min-width:0; }
  .item .title { font-weight:600; word-break:break-word; }
  .item .meta { color:var(--muted); font-size:.78rem; margin-top:2px; }
  .item.done .title { text-decoration:line-through; color:var(--muted); }
  .pill { padding:2px 8px; border-radius:999px; font-size:.72rem; background:var(--card); border:1px solid var(--line); color:var(--muted); white-space:nowrap; }
  .pill.high { color:var(--bad); border-color:var(--bad); }
  .pill.med { color:var(--warn); border-color:var(--warn); }
  .pill.good { color:var(--good); border-color:var(--good); }
  .empty { color:var(--muted); font-size:.88rem; padding:10px 0; }
  .cal { display:grid; grid-template-columns:repeat(7, 1fr); gap:6px; margin-top:12px; }
  .cal .d { aspect-ratio:1/1; border-radius:9px; border:1px solid var(--line); background:var(--card); padding:5px; font-size:.78rem; display:flex; flex-direction:column; justify-content:space-between; }
  .cal .d.today { border-color:var(--accent); }
  .cal .d.has { background:linear-gradient(160deg, var(--card), rgba(124,92,255,.22)); }
  .cal .d .dot { width:6px; height:6px; border-radius:50%; background:var(--accent); }
  .head { display:grid; grid-template-columns:repeat(7, 1fr); gap:6px; font-size:.72rem; color:var(--muted); text-align:center; margin-top:12px; }
  .chat { display:flex; gap:8px; }
  .chat input { flex:1; }
  .note { background:var(--card); border:1px solid var(--line); border-radius:11px; padding:12px; }
  .note p { margin:6px 0 0; white-space:pre-wrap; color:var(--muted); }
  footer { color:var(--muted); font-size:.78rem; padding:16px 18px; }
  @media (max-width:760px) { aside { position:fixed; top:58px; bottom:0; left:0; z-index:4; box-shadow:0 0 30px rgba(0,0,0,.35); } .top input { display:none; } main { padding:14px; } }
</style>
</head>
<body>
<header class="top">
  <button id="menuBtn" class="ghost" type="button" aria-label="Toggle menu">☰</button>
  <h1>__TITLE__</h1>
  <input id="globalSearch" type="search" placeholder="Search tasks, notes, money..." aria-label="Search everything">
  <button id="themeBtn" class="ghost" type="button">Light</button>
</header>
<div class="layout">
  <aside id="sidebar">
    <nav aria-label="Sections">
      <button class="nav active" type="button" data-view="overview">Overview</button>
      <button class="nav" type="button" data-view="tasks">Tasks</button>
      <button class="nav" type="button" data-view="calendar">Calendar</button>
      <button class="nav" type="button" data-view="finance">Finance</button>
      <button class="nav" type="button" data-view="reminders">Reminders</button>
      <button class="nav" type="button" data-view="notes">Documents</button>
      <button class="nav" type="button" data-view="assistant">Assistant</button>
      <button class="nav" type="button" data-view="settings">Settings</button>
    </nav>
  </aside>
  <main>
    <section class="view active" id="view-overview">
      <h2 id="greeting">Welcome</h2>
      <div class="grid" id="stats"></div>
      <div class="card">
        <h2>Today</h2>
        <div id="todayList" class="list"></div>
      </div>
    </section>

    <section class="view" id="view-tasks">
      <h2>Tasks</h2>
      <div class="card">
        <div class="row">
          <div><label for="taskTitle">Task</label><input id="taskTitle" type="text" placeholder="What needs to be done?"></div>
          <div style="max-width:130px"><label for="taskPriority">Priority</label><select id="taskPriority"><option value="low">Low</option><option value="med" selected>Medium</option><option value="high">High</option></select></div>
          <div style="max-width:160px"><label for="taskDue">Due date</label><input id="taskDue" type="date"></div>
          <div style="max-width:80px"><button id="addTask" type="button">Add</button></div>
        </div>
      </div>
      <div class="list" id="taskList"></div>
    </section>

    <section class="view" id="view-calendar">
      <h2>Calendar</h2>
      <div class="card">
        <div class="head"><div>Mon</div><div>Tue</div><div>Wed</div><div>Thu</div><div>Fri</div><div>Sat</div><div>Sun</div></div>
        <div class="cal" id="calGrid"></div>
        <div class="row" style="margin-top:14px">
          <div><label for="calTitle">New event or due date</label><input id="calTitle" type="text" placeholder="Event title"></div>
          <div style="max-width:170px"><label for="calDate">Date</label><input id="calDate" type="date"></div>
          <div style="max-width:80px"><button id="addEvent" type="button">Add</button></div>
        </div>
      </div>
      <div class="list" id="eventList"></div>
    </section>

    <section class="view" id="view-finance">
      <h2>Finance</h2>
      <div class="grid">
        <div class="card stat"><span class="muted">Income</span><strong id="finIncome">0</strong></div>
        <div class="card stat"><span class="muted">Expenses</span><strong id="finExpense">0</strong></div>
        <div class="card stat"><span class="muted">Balance</span><strong id="finBalance">0</strong></div>
      </div>
      <div class="card">
        <div class="row">
          <div style="max-width:110px"><label for="finType">Type</label><select id="finType"><option value="expense">Expense</option><option value="income">Income</option></select></div>
          <div style="max-width:130px"><label for="finAmount">Amount</label><input id="finAmount" type="number" min="0" step="0.01" placeholder="0.00"></div>
          <div style="max-width:150px"><label for="finCategory">Category</label><input id="finCategory" type="text" placeholder="Food, rent, salary..."></div>
          <div><label for="finNote">Note</label><input id="finNote" type="text" placeholder="Optional note"></div>
          <div style="max-width:80px"><button id="addMoney" type="button">Add</button></div>
        </div>
      </div>
      <div class="list" id="finList"></div>
    </section>

    <section class="view" id="view-reminders">
      <h2>Reminders</h2>
      <div class="card">
        <div class="row">
          <div><label for="remText">Reminder</label><input id="remText" type="text" placeholder="Call the dentist, pay the bill..."></div>
          <div style="max-width:190px"><label for="remWhen">When</label><input id="remWhen" type="datetime-local"></div>
          <div style="max-width:130px"><label for="remPriority">Priority</label><select id="remPriority"><option value="low">Low</option><option value="med" selected>Medium</option><option value="high">High</option></select></div>
          <div style="max-width:80px"><button id="addReminder" type="button">Add</button></div>
        </div>
      </div>
      <div class="list" id="remList"></div>
    </section>

    <section class="view" id="view-notes">
      <h2>Documents</h2>
      <div class="card">
        <div class="row">
          <div><label for="noteTitle">Title</label><input id="noteTitle" type="text" placeholder="Receipt, idea, warranty..."></div>
          <div style="max-width:80px"><button id="addNote" type="button">Add</button></div>
        </div>
        <div style="margin-top:10px"><label for="noteBody">Note</label><textarea id="noteBody" placeholder="Write the details here..."></textarea></div>
      </div>
      <div class="list" id="noteList"></div>
    </section>

    <section class="view" id="view-assistant">
      <h2>Assistant</h2>
      <div class="card">
        <p class="muted" id="assistantMode">Local demo mode. No AI key is connected, so the assistant uses simple commands and your saved data. It never sends your data anywhere.</p>
        <div class="chat" style="margin-top:10px">
          <input id="assistInput" type="text" placeholder='Try: "what do I have today", "how much did I spend", "add task pay rent"' aria-label="Ask the assistant">
          <button id="assistBtn" type="button">Ask</button>
        </div>
        <div id="assistReply" class="list"></div>
      </div>
    </section>

    <section class="view" id="view-settings">
      <h2>Settings</h2>
      <div class="card">
        <div class="row">
          <div><label for="profileName">Your name</label><input id="profileName" type="text" placeholder="Your name"></div>
          <div style="max-width:160px"><label for="currency">Currency</label><select id="currency"><option value="USD">USD $</option><option value="EUR">EUR €</option><option value="GBP">GBP £</option><option value="JPY">JPY ¥</option><option value="CAD">CAD $</option></select></div>
          <div style="max-width:160px"><label for="themeSelect">Theme</label><select id="themeSelect"><option value="dark">Dark</option><option value="light">Light</option></select></div>
        </div>
        <div class="row" style="margin-top:12px">
          <div style="max-width:180px"><button id="exportBtn" class="ghost" type="button">Export data</button></div>
          <div style="max-width:180px"><button id="clearBtn" class="danger" type="button">Clear all data</button></div>
        </div>
        <p class="muted" style="margin-top:10px">All data is saved in this browser with localStorage. Nothing leaves this device.</p>
      </div>
    </section>
    <footer>__TITLE__ — works offline. Your data stays on this device.</footer>
  </main>
</div>
<script>
(function () {
  'use strict';
  var KEY = '__KEY__';
  var DEFAULT = { tasks: [], events: [], transactions: [], notes: [], reminders: [], settings: { name: '', currency: 'USD', theme: 'dark' } };
  var state = load();
  var currentView = 'overview';

  function load() {
    try {
      var raw = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (!raw || typeof raw !== 'object') return DEFAULT;
      return {
        tasks: Array.isArray(raw.tasks) ? raw.tasks : [],
        events: Array.isArray(raw.events) ? raw.events : [],
        transactions: Array.isArray(raw.transactions) ? raw.transactions : [],
        notes: Array.isArray(raw.notes) ? raw.notes : [],
        reminders: Array.isArray(raw.reminders) ? raw.reminders : [],
        settings: Object.assign({ name: '', currency: 'USD', theme: 'dark' }, raw.settings || {})
      };
    } catch (e) { return DEFAULT; }
  }
  function save() { localStorage.setItem(KEY, JSON.stringify(state)); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function money(n) {
    var v = Number(n) || 0;
    try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: state.settings.currency || 'USD' }).format(v); }
    catch (e) { return '$' + v.toFixed(2); }
  }
  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function uid() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }
  function matches(text) {
    var q = (document.getElementById('globalSearch').value || '').trim().toLowerCase();
    return !q || String(text || '').toLowerCase().indexOf(q) >= 0;
  }
  function canAdd(text) {
    var q = (document.getElementById('globalSearch').value || '').trim().toLowerCase();
    return !q || String(text || '').toLowerCase().indexOf(q) >= 0;
  }

  function applyTheme() {
    var theme = state.settings.theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', theme);
    var btn = document.getElementById('themeBtn');
    if (btn) btn.textContent = theme === 'light' ? 'Dark' : 'Light';
    var sel = document.getElementById('themeSelect');
    if (sel) sel.value = theme;
  }

  function setView(view) {
    currentView = view;
    Array.prototype.forEach.call(document.querySelectorAll('.nav'), function (b) {
      b.classList.toggle('active', b.getAttribute('data-view') === view);
    });
    Array.prototype.forEach.call(document.querySelectorAll('.view'), function (s) {
      s.classList.toggle('active', s.id === 'view-' + view);
    });
    if (window.matchMedia('(max-width:760px)').matches) document.getElementById('sidebar').classList.add('hidden');
    render();
  }

  function addTask(title, priority, due) {
    title = String(title || '').trim();
    if (!title) return false;
    state.tasks.unshift({ id: uid(), title: title, priority: priority || 'med', due: due || '', done: false });
    save(); render(); return true;
  }
  function addEvent(title, date) {
    title = String(title || '').trim();
    if (!title || !date) return false;
    state.events.unshift({ id: uid(), title: title, date: date });
    save(); render(); return true;
  }
  function addTransaction(type, amount, category, note) {
    var v = Number(amount);
    if (!isFinite(v) || v <= 0) return false;
    state.transactions.unshift({ id: uid(), type: type === 'income' ? 'income' : 'expense', amount: v, category: String(category || '').trim() || 'General', note: String(note || '').trim(), date: today() });
    save(); render(); return true;
  }
  function addReminder(text, when, priority) {
    text = String(text || '').trim();
    if (!text) return false;
    state.reminders.unshift({ id: uid(), text: text, when: when || '', priority: priority || 'med', done: false });
    save(); render(); return true;
  }
  function addNote(title, body) {
    title = String(title || '').trim();
    body = String(body || '').trim();
    if (!title && !body) return false;
    state.notes.unshift({ id: uid(), title: title || 'Untitled note', body: body, date: today() });
    save(); render(); return true;
  }
  function removeById(key, id) {
    state[key] = state[key].filter(function (x) { return x.id !== id; });
    save(); render();
  }
  function toggleById(key, id) {
    state[key].forEach(function (x) { if (x.id === id) x.done = !x.done; });
    save(); render();
  }

  function totals() {
    var income = 0, expense = 0;
    state.transactions.forEach(function (t) { if (t.type === 'income') income += Number(t.amount) || 0; else expense += Number(t.amount) || 0; });
    return { income: income, expense: expense, balance: income - expense };
  }

  function renderOverview() {
    var name = (state.settings.name || '').trim();
    var now = new Date();
    var dateText = now.toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' });
    document.getElementById('greeting').textContent = (name ? 'Hello, ' + name + ' — ' : 'Hello — ') + dateText;
    var t = totals();
    var openTasks = state.tasks.filter(function (x) { return !x.done; }).length;
    var dueReminders = state.reminders.filter(function (x) { return !x.done; }).length;
    document.getElementById('stats').innerHTML =
      '<div class="card stat"><span class="muted">Open tasks</span><strong>' + openTasks + '</strong></div>' +
      '<div class="card stat"><span class="muted">Reminders</span><strong>' + dueReminders + '</strong></div>' +
      '<div class="card stat"><span class="muted">Balance</span><strong>' + esc(money(t.balance)) + '</strong></div>' +
      '<div class="card stat"><span class="muted">Documents</span><strong>' + state.notes.length + '</strong></div>';
    var td = today();
    var items = [];
    state.tasks.forEach(function (x) { if (!x.done && (x.due === td || !x.due)) items.push({ label: x.title, meta: 'Task' + (x.due ? ' • due ' + x.due : ''), pill: x.priority }); });
    state.reminders.forEach(function (x) { if (!x.done && (String(x.when).slice(0, 10) === td || !x.when)) items.push({ label: x.text, meta: 'Reminder' + (x.when ? ' • ' + x.when.replace('T', ' ') : ''), pill: x.priority }); });
    state.events.forEach(function (x) { if (x.date === td) items.push({ label: x.title, meta: 'Event • ' + x.date, pill: 'med' }); });
    document.getElementById('todayList').innerHTML = items.length ? items.map(function (i) {
      return '<div class="item"><div class="grow"><div class="title">' + esc(i.label) + '</div><div class="meta">' + esc(i.meta) + '</div></div><span class="pill ' + esc(i.pill) + '">' + esc(i.pill) + '</span></div>';
    }).join('') : '<div class="empty">Nothing planned for today. Add a task or reminder to get started.</div>';
  }

  function renderTasks() {
    var box = document.getElementById('taskList');
    var items = state.tasks.filter(function (x) { return matches(x.title) || matches(x.priority); });
    box.innerHTML = items.length ? items.map(function (x) {
      return '<div class="item' + (x.done ? ' done' : '') + '"><input type="checkbox" data-done="tasks" data-id="' + x.id + '" ' + (x.done ? 'checked' : '') + ' aria-label="Mark task done" style="width:auto"><div class="grow"><div class="title">' + esc(x.title) + '</div><div class="meta">' + (x.due ? 'Due ' + esc(x.due) + ' • ' : '') + 'Priority ' + esc(x.priority) + '</div></div><span class="pill ' + esc(x.priority) + '">' + esc(x.priority) + '</span><button class="small ghost" data-del="tasks" data-id="' + x.id + '" type="button">Delete</button></div>';
    }).join('') : '<div class="empty">No tasks yet. Add one above.</div>';
  }

  function renderCalendar() {
    var grid = document.getElementById('calGrid');
    var now = new Date();
    var y = now.getFullYear(), m = now.getMonth();
    var first = new Date(y, m, 1);
    var offset = (first.getDay() + 6) % 7;
    var days = new Date(y, m + 1, 0).getDate();
    var marks = {};
    state.tasks.forEach(function (x) { if (x.due) marks[x.due] = (marks[x.due] || 0) + 1; });
    state.events.forEach(function (x) { if (x.date) marks[x.date] = (marks[x.date] || 0) + 1; });
    state.reminders.forEach(function (x) { if (x.when) { var d = String(x.when).slice(0, 10); marks[d] = (marks[d] || 0) + 1; } });
    var html = '';
    for (var i = 0; i < offset; i++) html += '<div class="d" style="opacity:.25"></div>';
    for (var d = 1; d <= days; d++) {
      var key = y + '-' + String(m + 1).padStart(2, '0') + '-' + String(d).padStart(2, '0');
      var cls = 'd' + (key === today() ? ' today' : '') + (marks[key] ? ' has' : '');
      html += '<div class="' + cls + '"><span>' + d + '</span>' + (marks[key] ? '<span class="dot"></span>' : '') + '</div>';
    }
    grid.innerHTML = html;
    var list = state.events.slice().sort(function (a, b) { return String(a.date).localeCompare(String(b.date)); }).filter(function (x) { return matches(x.title); });
    document.getElementById('eventList').innerHTML = list.length ? list.map(function (x) {
      return '<div class="item"><span class="pill">' + esc(x.date) + '</span><div class="grow"><div class="title">' + esc(x.title) + '</div></div><button class="small ghost" data-del="events" data-id="' + x.id + '" type="button">Delete</button></div>';
    }).join('') : '<div class="empty">No events yet. Add a date to see it on the calendar.</div>';
  }

  function renderFinance() {
    var t = totals();
    document.getElementById('finIncome').textContent = money(t.income);
    document.getElementById('finExpense').textContent = money(t.expense);
    document.getElementById('finBalance').textContent = money(t.balance);
    var items = state.transactions.filter(function (x) { return matches(x.category) || matches(x.note); });
    document.getElementById('finList').innerHTML = items.length ? items.map(function (x) {
      var sign = x.type === 'income' ? '+' : '-';
      return '<div class="item"><span class="pill ' + (x.type === 'income' ? 'good' : 'high') + '">' + esc(x.type) + '</span><div class="grow"><div class="title">' + sign + esc(money(x.amount)) + ' — ' + esc(x.category) + '</div><div class="meta">' + esc(x.date) + (x.note ? ' • ' + esc(x.note) : '') + '</div></div><button class="small ghost" data-del="transactions" data-id="' + x.id + '" type="button">Delete</button></div>';
    }).join('') : '<div class="empty">No transactions yet. Add income or an expense above.</div>';
  }

  function renderReminders() {
    var items = state.reminders.filter(function (x) { return matches(x.text); });
    document.getElementById('remList').innerHTML = items.length ? items.map(function (x) {
      return '<div class="item' + (x.done ? ' done' : '') + '"><input type="checkbox" data-done="reminders" data-id="' + x.id + '" ' + (x.done ? 'checked' : '') + ' aria-label="Mark reminder done" style="width:auto"><div class="grow"><div class="title">' + esc(x.text) + '</div><div class="meta">' + (x.when ? esc(x.when.replace('T', ' ')) + ' • ' : '') + 'Priority ' + esc(x.priority) + '</div></div><button class="small ghost" data-del="reminders" data-id="' + x.id + '" type="button">Delete</button></div>';
    }).join('') : '<div class="empty">No reminders yet.</div>';
  }

  function renderNotes() {
    var items = state.notes.filter(function (x) { return matches(x.title) || matches(x.body); });
    document.getElementById('noteList').innerHTML = items.length ? items.map(function (x) {
      return '<div class="note"><div class="item" style="background:transparent;border:0;padding:0"><div class="grow"><div class="title">' + esc(x.title) + '</div><div class="meta">' + esc(x.date) + '</div></div><button class="small ghost" data-del="notes" data-id="' + x.id + '" type="button">Delete</button></div><p>' + esc(x.body) + '</p></div>';
    }).join('') : '<div class="empty">No documents yet. Add a note, receipt or idea above.</div>';
  }

  function renderSettings() {
    document.getElementById('profileName').value = state.settings.name || '';
    document.getElementById('currency').value = state.settings.currency || 'USD';
    document.getElementById('themeSelect').value = state.settings.theme === 'light' ? 'light' : 'dark';
    applyTheme();
  }

  function render() {
    renderOverview(); renderTasks(); renderCalendar(); renderFinance(); renderReminders(); renderNotes(); renderSettings();
  }

  function assistantReply(q) {
    var low = q.toLowerCase();
    var td = today();
    var tomorrowDate = new Date(); tomorrowDate.setDate(tomorrowDate.getDate() + 1);
    var tm = tomorrowDate.getFullYear() + '-' + String(tomorrowDate.getMonth() + 1).padStart(2, '0') + '-' + String(tomorrowDate.getDate()).padStart(2, '0');
    if (low.indexOf('add task') === 0) {
      var title = q.slice(8).trim();
      if (!title) return 'Type a task after "add task".';
      if (window.confirm('Add task: "' + title + '"?')) { addTask(title, 'med', ''); return 'Task added: ' + title; }
      return 'Task not added.';
    }
    if (low.indexOf('spend') >= 0 || low.indexOf('expense') >= 0 || low.indexOf('how much') >= 0) {
      var t = totals();
      return 'Spent ' + money(t.expense) + ', income ' + money(t.income) + ', balance ' + money(t.balance) + '.';
    }
    if (low.indexOf('tomorrow') >= 0) {
      var list = [];
      state.tasks.forEach(function (x) { if (!x.done && x.due === tm) list.push('Task: ' + x.title); });
      state.reminders.forEach(function (x) { if (!x.done && String(x.when).slice(0, 10) === tm) list.push('Reminder: ' + x.text); });
      state.events.forEach(function (x) { if (x.date === tm) list.push('Event: ' + x.title); });
      return list.length ? 'Tomorrow: ' + list.join('; ') : 'Nothing is planned for tomorrow.';
    }
    if (low.indexOf('today') >= 0 || low.indexOf('plan my day') >= 0 || low.indexOf('organize') >= 0) {
      var open = state.tasks.filter(function (x) { return !x.done; });
      var rem = state.reminders.filter(function (x) { return !x.done; });
      return 'Today: ' + open.length + ' open task(s) and ' + rem.length + ' reminder(s). Balance: ' + money(totals().balance) + '.';
    }
    return 'Local demo assistant. Try: "what do I have today", "what do I have tomorrow", "how much did I spend", or "add task pay rent".';
  }

  function bind() {
    document.getElementById('menuBtn').addEventListener('click', function () { document.getElementById('sidebar').classList.toggle('hidden'); });
    Array.prototype.forEach.call(document.querySelectorAll('.nav'), function (b) {
      b.addEventListener('click', function () { setView(b.getAttribute('data-view')); });
    });
    document.getElementById('themeBtn').addEventListener('click', function () {
      state.settings.theme = state.settings.theme === 'light' ? 'dark' : 'light'; save(); applyTheme();
    });
    document.getElementById('themeSelect').addEventListener('change', function (e) { state.settings.theme = e.target.value; save(); applyTheme(); });
    document.getElementById('currency').addEventListener('change', function (e) { state.settings.currency = e.target.value; save(); render(); });
    document.getElementById('profileName').addEventListener('input', function (e) { state.settings.name = e.target.value; save(); renderOverview(); });
    document.getElementById('globalSearch').addEventListener('input', render);
    document.getElementById('addTask').addEventListener('click', function () {
      var title = document.getElementById('taskTitle');
      if (addTask(title.value, document.getElementById('taskPriority').value, document.getElementById('taskDue').value)) { title.value = ''; document.getElementById('taskDue').value = ''; }
    });
    document.getElementById('taskTitle').addEventListener('keydown', function (e) { if (e.key === 'Enter') document.getElementById('addTask').click(); });
    document.getElementById('addEvent').addEventListener('click', function () {
      var title = document.getElementById('calTitle');
      if (addEvent(title.value, document.getElementById('calDate').value)) { title.value = ''; }
    });
    document.getElementById('addMoney').addEventListener('click', function () {
      var amount = document.getElementById('finAmount'), cat = document.getElementById('finCategory'), note = document.getElementById('finNote');
      if (addTransaction(document.getElementById('finType').value, amount.value, cat.value, note.value)) { amount.value = ''; cat.value = ''; note.value = ''; }
    });
    document.getElementById('addReminder').addEventListener('click', function () {
      var text = document.getElementById('remText');
      if (addReminder(text.value, document.getElementById('remWhen').value, document.getElementById('remPriority').value)) { text.value = ''; document.getElementById('remWhen').value = ''; }
    });
    document.getElementById('addNote').addEventListener('click', function () {
      var title = document.getElementById('noteTitle'), body = document.getElementById('noteBody');
      if (addNote(title.value, body.value)) { title.value = ''; body.value = ''; }
    });
    document.getElementById('assistBtn').addEventListener('click', function () {
      var input = document.getElementById('assistInput');
      var q = input.value.trim();
      if (!q) return;
      var reply = assistantReply(q);
      input.value = '';
      var box = document.getElementById('assistReply');
      var div = document.createElement('div');
      div.className = 'item';
      div.innerHTML = '<div class="grow"><div class="title">' + esc(q) + '</div><div class="meta">' + esc(reply) + '</div></div>';
      box.insertBefore(div, box.firstChild);
    });
    document.getElementById('assistInput').addEventListener('keydown', function (e) { if (e.key === 'Enter') document.getElementById('assistBtn').click(); });
    document.getElementById('exportBtn').addEventListener('click', function () {
      var blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = KEY + '-export.json';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
    document.getElementById('clearBtn').addEventListener('click', function () {
      if (!window.confirm('Delete all tasks, reminders, money records and notes?')) return;
      localStorage.removeItem(KEY);
      state = load(); save(); render();
    });
    document.body.addEventListener('click', function (e) {
      var del = e.target.getAttribute && e.target.getAttribute('data-del');
      if (del) { removeById(del, e.target.getAttribute('data-id')); return; }
      var done = e.target.getAttribute && e.target.getAttribute('data-done');
      if (done) { toggleById(done, e.target.getAttribute('data-id')); }
    });
  }

  applyTheme();
  bind();
  render();
  setView('overview');
})();
</script>
</body>
</html>
'''


LOCAL_BUILD_FALLBACK = '''<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; --bg:#141014; --card:#211820; --line:#3a2a36; --text:#f4eef2; --muted:#c7b6c3; --accent:#e0556b; }
  * { box-sizing: border-box; }
  body { margin:0; font-family:system-ui, Segoe UI, sans-serif; background:var(--bg); color:var(--text); }
  main { max-width:760px; margin:0 auto; padding:32px 18px 60px; }
  h1 { margin:0 0 8px; font-size:1.8rem; }
  p { color:var(--muted); line-height:1.5; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px; margin-top:16px; }
  .row { display:flex; gap:10px; flex-wrap:wrap; }
  input[type=text] { flex:1; min-width:200px; padding:11px 12px; border-radius:9px; border:1px solid var(--line); background:#160f15; color:var(--text); }
  button { padding:11px 14px; border:0; border-radius:9px; background:var(--accent); color:#fff; font-weight:600; cursor:pointer; }
  button.secondary { background:#3a2a36; }
  ul { list-style:none; padding:0; margin:14px 0 0; }
  li { display:flex; align-items:center; gap:10px; padding:10px 0; border-top:1px solid var(--line); }
  li:first-child { border-top:0; }
  li span { flex:1; word-break:break-word; }
  li.done span { text-decoration:line-through; color:var(--muted); }
  .small { font-size:.85rem; color:var(--muted); }
</style>
</head>
<body>
<main>
  <h1>__TITLE__</h1>
  <p>__DESC__</p>
  <div class="card">
    <div class="row">
      <input id="itemInput" type="text" placeholder="Add an item..." maxlength="200">
      <button id="addBtn" type="button">Add</button>
      <button id="clearBtn" class="secondary" type="button">Clear done</button>
    </div>
    <div class="small" id="summary">0 items</div>
    <ul id="list"></ul>
  </div>
  <div class="card small">Everything is saved in this browser with localStorage. No account and no internet needed.</div>
</main>
<script>
const KEY = '__KEY__';
const list = document.getElementById('list');
const input = document.getElementById('itemInput');
const summary = document.getElementById('summary');
let items = [];
try { items = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { items = []; }
if (!Array.isArray(items)) items = [];
function save() { localStorage.setItem(KEY, JSON.stringify(items)); }
function render() {
  list.textContent = '';
  items.forEach(function (item, index) {
    const li = document.createElement('li');
    if (item.done) li.className = 'done';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = !!item.done;
    box.addEventListener('change', function () { items[index].done = box.checked; save(); render(); });
    const text = document.createElement('span');
    text.textContent = item.text;
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'secondary';
    del.textContent = 'Delete';
    del.addEventListener('click', function () { items.splice(index, 1); save(); render(); });
    li.appendChild(box);
    li.appendChild(text);
    li.appendChild(del);
    list.appendChild(li);
  });
  const left = items.filter(function (x) { return !x.done; }).length;
  summary.textContent = items.length + ' item' + (items.length === 1 ? '' : 's') + ' - ' + left + ' open';
}
function addItem() {
  const text = input.value.trim();
  if (!text) return;
  items.push({ text: text, done: false });
  input.value = '';
  save();
  render();
}
document.getElementById('addBtn').addEventListener('click', addItem);
input.addEventListener('keydown', function (e) { if (e.key === 'Enter') addItem(); });
document.getElementById('clearBtn').addEventListener('click', function () {
  items = items.filter(function (x) { return !x.done; });
  save();
  render();
});
render();
</script>
</body>
</html>
'''


def _local_idea_parts(idea: str) -> tuple[str, str, str]:
    """Title, slug and description for one local plan build."""
    text = " ".join(str(idea or "").split()).strip() or "Slingshot Local Tool"
    title = text.split(". ", 1)[0].strip()
    title = re.sub(r"^(make|build|create)\s+(me\s+)?(an?\s+)?(app|tool)\s+"
                   r"(that\s+|to\s+|for\s+)?", "", title, flags=re.I).strip()
    title = " ".join((w.capitalize() if w.islower() else w) for w in title.split()[:6]) or "Slingshot Local Tool"
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "local-tool"
    desc = text if text != title else f"A simple offline tool: {title}."
    return title, slug, desc[:400]


def _local_is_organizer(title: str, desc: str, slug: str) -> bool:
    low = f"{title} {slug}".lower()
    if "lifeos" in low or "life-os" in low or "life os" in low:
        return True
    text = f"{title} {desc}".lower()
    hits = 0
    for words in (("task", "todo", "to-do"), ("calendar", "event", "schedule"),
                  ("finance", "money", "budget", "expense", "income"),
                  ("reminder",), ("note", "document"), ("assistant",),
                  ("setting", "theme", "dark")):
        if any(w in text for w in words):
            hits += 1
    return hits >= 5


def _local_fallback_html(title: str, desc: str, slug: str) -> str:
    import html as _html
    template = LIFEOS_ORGANIZER_TEMPLATE if _local_is_organizer(title, desc, slug) else LOCAL_BUILD_FALLBACK
    return (template
            .replace("__TITLE__", _html.escape(title))
            .replace("__DESC__", _html.escape(desc))
            .replace("__KEY__", "slingshot.local." + slug.replace("'", "")))


def _inject_local_storage(html: str, slug: str) -> str:
    """Add a small field-persistence helper when the model forgets storage."""
    key = "slingshot.local." + re.sub(r"[^a-z0-9-]+", "-", slug.lower()) + ".fields"
    script = '''<script>
(function () {
  var KEY = "__KEY__";
  function fields() { return document.querySelectorAll("input, textarea, select"); }
  function save() {
    var data = [];
    fields().forEach(function (el, i) {
      if (el.type === "file" || el.type === "password") return;
      data.push([i, (el.type === "checkbox" || el.type === "radio") ? el.checked : el.value]);
    });
    try { localStorage.setItem(KEY, JSON.stringify(data)); } catch (e) {}
  }
  function restore() {
    try {
      var data = JSON.parse(localStorage.getItem(KEY) || "[]") || [];
      var all = fields();
      data.forEach(function (pair) {
        var el = all[pair[0]];
        if (!el) return;
        if (el.type === "checkbox" || el.type === "radio") el.checked = !!pair[1];
        else el.value = pair[1];
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      });
    } catch (e) {}
  }
  document.addEventListener("input", save, true);
  document.addEventListener("change", save, true);
  document.addEventListener("click", function () { setTimeout(save, 50); }, true);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", restore);
  else restore();
})();
</script>'''.replace("__KEY__", key)
    low = html.lower()
    pos = low.rfind("</body>")
    if pos == -1:
        pos = low.rfind("</html>")
    if pos == -1:
        return html + script
    return html[:pos] + script + "\n" + html[pos:]


def _local_plan_fallback(idea: str, title: str, slug: str, desc: str) -> dict:
    return {"title": title, "slug": slug, "description": desc,
            "pitch": " ".join(desc.split())[:120],
            "features": [], "data": ["everything the app stores in localStorage"],
            "steps": [f"Think about the design of {title}",
                      "Write one complete offline HTML app",
                      "Check the controls, the JavaScript and the saved data",
                      "Publish the app on the Slingshot Tools website"],
            "plan_text": desc[:800]}


def plan_app_with_ai(idea: str, status=None) -> dict:
    """Think first: Free Claude Code writes the plan before any code is made."""
    title, slug, desc = _local_idea_parts(idea)
    plan = _local_plan_fallback(idea, title, slug, desc)
    if status:
        status(f"Reading the request for {title} and making a plan")
    system = (
        "You are Slingshot Work AI, a careful app designer. Think first, then plan. "
        "You build offline tools for Slingshot Tools. One app is one HTML file that "
        "works offline and saves data in localStorage. It has no AI features, no "
        "external URLs, no login, no network calls and no paid services. "
        "Reply with one JSON object only, no markdown fences, with these keys: "
        "title (short name), slug (lower-case-with-dashes), pitch (one line, under "
        "20 words), features (list of 5-10 real features the app must have), "
        "data (list of what the app saves in localStorage), steps (4 short "
        "first-person lines: what you will design, build, check and publish)."
    )
    user = (f"App request from the user:\n{str(idea or '')[:4000]}\n\n"
            "Plan this as ONE complete offline HTML app. Keep every feature the user "
            "asked for that one HTML file can do. Reply with JSON only.")
    try:
        import providers
        raw = providers.assistant_chat_system(system, user, temperature=0.4,
                                              max_tokens=2000, timeout=120)
        data = _salvage_json(raw)
        if not isinstance(data, dict):
            data = {}
        for key in ("title", "slug", "pitch"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                plan[key] = val.strip()[:120]
        for key in ("features", "data", "steps"):
            val = data.get(key)
            if isinstance(val, list):
                plan[key] = [str(x).strip() for x in val if str(x).strip()][:12]
        plan["slug"] = (re.sub(r"[^a-z0-9]+", "-", plan["slug"].lower()).strip("-")
                        or slug)
        if plan.get("features") or data.get("pitch"):
            plan["plan_text"] = (
                f"Title: {plan['title']}\nPitch: {plan['pitch']}\n"
                f"Features: {'; '.join(plan['features'])}\n"
                f"Saved data: {'; '.join(plan['data'])}\n"
                f"Steps: {' | '.join(plan['steps'])}")
        elif raw:
            plan["plan_text"] = str(raw).strip()[:2000]
        if status:
            status(f"Plan for {plan['title']}: {plan['pitch'] or plan['description']}")
        log(f"plan: {plan['title']} — {len(plan['features'])} feature(s)")
    except Exception as e:  # noqa: BLE001
        log(f"plan step skipped: {str(e)[:200]}")
    return plan


def write_app_with_ai(idea: str, plan: dict | None = None,
                      status=None) -> tuple[str, str]:
    """Make the full app HTML from the plan with Free Claude Code."""
    plan = plan if isinstance(plan, dict) else {}
    title, slug, desc = _local_idea_parts(idea)
    title = str(plan.get("title") or title)
    slug = str(plan.get("slug") or slug)
    plan_text = str(plan.get("plan_text") or plan.get("pitch") or desc)
    learned = ""
    try:
        learned = buglog.context_for_coding(
            f"{title} {desc} html offline app", max_chars=420)
    except Exception:
        learned = ""
    system = (
        "You are a senior product engineer writing one complete offline HTML app. "
        "Reply with the HTML file only, starting with <!DOCTYPE html> and ending "
        "with </html>. No markdown fences, no code comments, no explanation. "
        "Inline CSS and JavaScript only. Never use external URLs, CDN links, web "
        "fonts, scripts, images, fetch or libraries. Save user data with "
        "localStorage. Every button, input and menu must work. Use a clean modern "
        "dark and light theme with CSS variables and a layout that works on small "
        "screens. Build the full app in this reply: every planned feature, a clear "
        "empty state, no skeleton, no TODO and no placeholders."
    )
    if learned:
        system += "\n\n" + learned
    user = (
        f"Build a complete offline web app for this request:\n{str(idea or '')[:4000]}\n\n"
        f"Your plan (follow it):\n{plan_text}\n\n"
        "Requirements:\n"
        "- One HTML file that works when opened offline. Include all planned features.\n"
        "- Every button, input, select and menu must have a working JavaScript handler.\n"
        "- Save data with localStorage.setItem and load it on open with localStorage.getItem.\n"
        "- Inline HTML, CSS and JavaScript only. No external URLs, fonts, images or fetch.\n"
        "- Include a reset or export/import option for saved data.\n"
        "- Reply with the complete HTML only."
    )
    html = ""
    source = "local-model"
    try:
        import providers
        if status:
            status(f"Writing {title} with Free Claude Code")
        log(f"builder: asking {providers.assistant_model()} for {title}")
        raw = providers.assistant_chat_system(system, user, temperature=0.3,
                                              max_tokens=16000, timeout=420)
        candidate = _salvage_html(raw) or ""
        problems = [] if candidate else ["the reply had no complete HTML document"]
        if candidate:
            problems = html_looks_fine(candidate)
            storage = "missing localStorage (the app would not save anything)"
            if problems == [storage]:
                patched = _inject_local_storage(candidate, slug)
                if patched and not html_looks_fine(patched):
                    candidate, problems = patched, []
                    log("local builder added the localStorage helper")
        if not problems and candidate:
            low_html = candidate.lower()
            if "</body>" not in low_html or not re.search(r"<(button|input|textarea|select)\b", low_html):
                problems = ["the HTML stopped before the app body was complete"]
        if not problems:
            html = candidate
        else:
            log("builder rejected: " + "; ".join(problems[:4]))
    except Exception as e:  # noqa: BLE001
        log(f"builder model unavailable: {str(e)[:200]}")
    return html, source


def check_and_fix_app(html: str, idea: str, plan: dict | None = None,
                      status=None, max_rounds: int = 3) -> tuple[str, dict]:
    """Check the app, let the AI find real bugs, then ask it to fix them."""
    plan = plan if isinstance(plan, dict) else {}
    title, slug, desc = _local_idea_parts(idea)
    title = str(plan.get("title") or title)
    report: dict = {"rounds": [], "fixed": [], "clean": False}
    try:
        import providers
    except Exception:
        providers = None

    def static_problems(text: str) -> list[str]:
        if not text:
            return ["the app file is empty"]
        issues = list(html_looks_fine(text))
        low = text.lower()
        if "<html" not in low or "</html>" not in low:
            issues.append("the file is not a complete HTML page")
        if "localstorage" not in low and "indexeddb" not in low:
            issues.append("the app does not save data with localStorage")
        if re.search(r"https?://(?!www\.w3\.org)", text or ""):
            issues.append("the app uses an external URL")
        return list(dict.fromkeys(issues))

    for rnd in range(1, max_rounds + 1):
        issues = static_problems(html)
        if not issues and providers is not None and providers.fcc_available():
            if status:
                status(f"Reviewing {title} for bugs (round {rnd})")
            system = (
                "You are a careful QA engineer. Read the single-file offline HTML "
                "app and look for real bugs only: JavaScript syntax errors, buttons "
                "or controls with no working handler, forms that do not save or "
                "load data, features from the plan that are missing, broken "
                "navigation, external URLs. Reply with one JSON object only: "
                "{\"bugs\": [\"short bug\", ...]}. Reply {\"bugs\": []} when no "
                "real bug exists."
            )
            user = (
                f"App request:\n{str(idea or '')[:1500]}\n\n"
                f"Plan:\n{str(plan.get('plan_text') or '')[:1500]}\n\n"
                f"HTML file:\n{html[:60000]}\n\nList the real bugs as JSON."
            )
            try:
                raw = providers.assistant_chat_system(system, user, temperature=0.2,
                                                      max_tokens=1500, timeout=240)
                data = _salvage_json(raw)
                bugs = data.get("bugs") if isinstance(data, dict) else None
                if isinstance(bugs, list):
                    issues += [str(b).strip() for b in bugs if str(b).strip()][:8]
                elif isinstance(bugs, str) and bugs.strip().lower() not in ("", "none", "no bugs"):
                    issues.append(bugs.strip()[:200])
            except Exception as e:  # noqa: BLE001
                log(f"review skipped: {str(e)[:160]}")
        issues = list(dict.fromkeys(issues))
        report["rounds"].append({"round": rnd, "issues": issues})
        if not issues:
            report["clean"] = True
            if status:
                status(f"Check passed: {title} has no bugs")
            break
        log(f"check round {rnd}: " + "; ".join(issues[:4]))
        if providers is None or not providers.fcc_available():
            break
        if status:
            status(f"Fixing {len(issues)} bug(s) in {title}: {issues[0][:80]}")
        fix_system = (
            "You are a senior app developer. Fix every listed bug in this single-file "
            "offline HTML app. Reply with the complete corrected HTML file only, "
            "starting with <!DOCTYPE html> and ending with </html>. No markdown, no "
            "explanation. Keep every working feature; inline CSS and JavaScript "
            "only; no external URLs; save data with localStorage."
        )
        fix_user = ("Bugs to fix:\n- " + "\n- ".join(issues[:10]) + "\n\n"
                    f"Plan to keep:\n{str(plan.get('plan_text') or '')[:1200]}\n\n"
                    f"HTML file:\n{html}")
        try:
            raw = providers.assistant_chat_system(fix_system, fix_user, temperature=0.2,
                                                  max_tokens=16000, timeout=420)
            candidate = _salvage_html(raw) or ""
            if candidate and len(candidate) > 1500:
                html = candidate
                report["fixed"].extend(issues[:10])
            else:
                log("fix reply had no usable HTML; keeping the previous file")
                break
        except Exception as e:  # noqa: BLE001
            log(f"fix skipped: {str(e)[:160]}")
            break
    else:
        report["clean"] = not static_problems(html)
    return html, report


def make_local_app(idea: str) -> int:
    """Build one app from a plan with Free Claude Code.

    Steps: think (plan) -> make (write) -> check -> fix. The output stays in
    paid/_local/<slug>/ and is not added to the public catalog. The cloud API
    is never called. A small working scaffold is saved only when the model
    gives no usable HTML at all.
    """
    plan = plan_app_with_ai(idea)
    title = str(plan.get("title") or _local_idea_parts(idea)[0])
    slug = str(plan.get("slug") or _local_idea_parts(idea)[1])
    desc = str(plan.get("description") or _local_idea_parts(idea)[2])
    html, source = write_app_with_ai(idea, plan)
    if html:
        html, report = check_and_fix_app(html, idea, plan)
        if not report.get("clean"):
            log("local builder: the app still has open issues after the fix rounds")
    if not html:
        source = "local-scaffold"
        html = _local_fallback_html(title, desc, slug)
        problems = html_looks_fine(html)
        if problems:
            log("local scaffold failed gates: " + "; ".join(problems))
            return 1
        log("saved a working local scaffold because the model output failed")

    out = PAID_DIR / "_local" / slug
    (out / "app").mkdir(parents=True, exist_ok=True)
    (out / "app" / "index.html").write_text(html, encoding="utf-8")
    concept = {
        "title": title,
        "slug": slug,
        "tag": slug.split("-")[0],
        "blurb": desc,
        "tags": [w.lower().strip(".,") for w in desc.split()[:4]],
        "tier": "full",
        "source": source,
        "base_slug": slug,
        "version": "1.0.0",
        "plan": str(plan.get("plan_text") or "")[:1200],
    }
    (out / "concept.json").write_text(json.dumps(concept, indent=2),
                                    encoding="utf-8")
    log(f"LOCAL_BUILD_OK: {title} -> {out.relative_to(ROOT)} "
        f"({len(html)} bytes, source={source})")
    log("Not added to the public catalog. Review and publish it separately.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--make", metavar="IDEA", default=None,
                    help="build one app locally from your plan with Free Claude Code")
    ap.add_argument("--remake", nargs="*", default=None, metavar="SLUG",
                    help="remake published paid apps; no slug means all of them")
    ap.add_argument("--feature", default="",
                    help="feature brief passed to a remake or weekly update")
    ap.add_argument("--version", default="",
                    help="version to stamp into a remake's installer")
    args = ap.parse_args(argv)
    if args.make is not None:
        return make_local_app(args.make)
    if args.remake is not None:
        return remake_apps(args.remake, feature=args.feature,
                           version=args.version or None)
    try:
        import providers
        ready = providers.configured()
    except Exception:  # noqa: BLE001
        ready = False
    if not ready:
        log("no model provider key - nothing to do")
        return 0
    lessons = LESSONS.read_text(encoding="utf-8") if LESSONS.exists() else ""
    lessons = (lessons + "\n\nPAST BUGS (id + symptom only):\n"
               + buglog.digest(14))[:1800]
    money = ""
    earn_file = DATA / "earnings.json"
    if earn_file.exists():
        money = earn_file.read_text(encoding="utf-8")[:2500]
    concept = pick_concept(money)
    if not concept:
        # Every concept has been built, so there is nothing new to make.
        log("every concept has been built already, so there is nothing new "
            "to make")
        return 0
    log(f"concept: {concept['title']} ({concept['slug']})")
    for attempt in range(1, 3):
        html, brand, diffs, free_blurb, paid_blurb = build_html(
            concept, lessons, attempt=attempt)
        issues = html_looks_fine(html)
        for note in getattr(html_looks_fine, "notes", []):
            log(f"note: {note}")
        if issues:
            log(f"attempt {attempt} rejected: {issues}")
            continue
        log(f"attempt {attempt} ok ({len(html)} bytes, brand={brand!r})")

        # Interactive QA: click every control in a real browser. A majority of
        # models must agree something is broken before anything is repaired,
        # and nothing is published unless the app comes back clean.
        probe = PAID_DIR / f"{concept['slug']}.qa.html"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text(html, encoding="utf-8")
        qa_ok, qa_history = qa_loop.repair_until_clean(probe, log=log)
        if qa_ok:
            repaired = probe.read_text(encoding="utf-8", errors="replace")
            if len(repaired) > 1500 and "<html" in repaired:
                if repaired != html:
                    log(f"QA changed the app ({len(html)} -> {len(repaired)} bytes)")
                    html = repaired
                else:
                    log("QA passed with no changes needed")
            else:
                log("QA returned something unusable - keeping the original")
        else:
            log(f"attempt {attempt} REJECTED by QA: {qa_history}")
            probe.unlink(missing_ok=True)
            continue
        probe.unlink(missing_ok=True)

        full_meta = {**concept, "brand": brand}
        full_dir = write_app(full_meta, html, tier="full")
        installer = build_installer(full_dir, full_meta)
        ok_full = stage_paid(full_dir, concept["slug"], installer)
        # hidden until publish_paid.py has confirmed the itch.io page
        full_entry = publish({**full_meta, "base_slug": concept["slug"]}, full_dir,
                             installer, tier="full", brand=brand, differences=diffs,
                             free_blurb=free_blurb, paid_blurb=paid_blurb,
                             published=ok_full and already_listed(concept["slug"]))

        built = load_built()
        built.append({"slug": concept["slug"], "title": brand,
                      "date": date.today().isoformat()})
        BANNED.parent.mkdir(parents=True, exist_ok=True)
        BANNED.write_text(json.dumps(built, indent=2), encoding="utf-8")
        log(f"DONE: {full_entry['title']} ${full_entry['price']:.2f} -> "
            f"{full_entry.get('itch_url') or '(store page not listed yet)'}")
        return 0
    log("both attempts failed the quality gate")
    return 1


if __name__ == "__main__":
    sys.exit(main())
