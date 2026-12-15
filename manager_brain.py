"""AI brain for the local Slingshot Manager.

- Strict company/product context.
- Token minimizer: compresses input/context to keep prompts small.
- Learning store: records facts, weak points, and ideas for next runs.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BRAIN = DATA / "manager_brain.json"
CHAT = DATA / "manager_chat.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_brain() -> dict:
    d = _load(BRAIN, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("facts", [])
    d.setdefault("weak_points", [])
    d.setdefault("ideas", [])
    d.setdefault("lessons", [])
    d.setdefault("metrics_history", [])
    d.setdefault("updated", None)
    return d


def save_brain(d: dict) -> None:
    d["updated"] = _now()
    # keep bounded
    for k, n in (("facts", 80), ("weak_points", 60), ("ideas", 80), ("lessons", 120), ("metrics_history", 120)):
        v = d.get(k)
        if isinstance(v, list) and len(v) > n:
            d[k] = v[-n:]
    _save(BRAIN, d)


def load_chat() -> dict:
    d = _load(CHAT, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("messages", [])
    d.setdefault("state", {"mode": "chat"})
    return d


def save_chat(d: dict) -> None:
    msgs = d.get("messages")
    if isinstance(msgs, list) and len(msgs) > 60:
        d["messages"] = msgs[-60:]
    _save(CHAT, d)


STOPWORDS = {
    "the","a","an","and","or","to","of","for","in","on","with","is","it","this","that","be","as","are","i","you",
    "we","me","my","our","your","can","will","make","do","please","just","very","really","about","from","into",
    "then","than","so","if","but","at","by","up","out","all","more","add","new","now"
}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9_./$-]+", (text or "").lower())


def keywords(text: str, limit: int = 12) -> list[str]:
    out = []
    seen = set()
    for t in _tokens(text):
        if len(t) < 3 or t in STOPWORDS or t in seen:
            continue
        seen.add(t); out.append(t)
        if len(out) >= limit:
            break
    return out


def estimate_tokens(text: str) -> int:
    # rough but stable: ~4 chars/token
    return max(1, len(text or "") // 4)


def compress_text(text: str, max_chars: int = 1200, query: str = "") -> str:
    """Exact/transparent token minimizer.

    Steps: normalize whitespace, dedupe lines, keep query-relevant lines/sentences,
    then hard-trim to budget.
    """
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # normalize spaces
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw).strip()
    if not raw:
        return ""
    kws = set(keywords(query, 16))
    # split into candidates
    parts = re.split(r"(?<=[.!?])\s+|\n+", raw)
    seen = set()
    scored = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        key = re.sub(r"\W+", " ", p.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        score = 0
        low = p.lower()
        for k in kws:
            if k in low:
                score += 3
        if any(x in low for x in ("error", "fail", "warning", "revenue", "sales", "views", "click", "security")):
            score += 2
        if len(p) < 220:
            score += 1
        scored.append((score, p))
    # keep relevant first, but preserve some original order for top items
    scored.sort(key=lambda x: (-x[0], len(x[1])))
    chosen = []
    total = 0
    for _, p in scored:
        if total + len(p) + 1 > max_chars:
            continue
        chosen.append(p)
        total += len(p) + 1
        if total >= max_chars:
            break
    if not chosen:
        chosen = [raw[:max_chars]]
    out = "\n".join(chosen).strip()
    if len(out) > max_chars:
        out = out[:max_chars].rstrip() + "..."
    return out


def compact_history(messages: list[dict], max_turns: int = 8, max_chars: int = 1600, query: str = "") -> list[dict]:
    msgs = [m for m in (messages or []) if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    tail = msgs[-max_turns:]
    # compress assistant messages more aggressively
    out = []
    budget = max_chars
    for m in tail:
        role = m["role"]
        content = str(m.get("content") or "")
        cap = 260 if role == "user" else 420
        content = compress_text(content, max_chars=min(cap, budget), query=query)
        if not content:
            continue
        out.append({"role": role, "content": content})
        budget -= len(content)
        if budget <= 120:
            break
    return out


STRICT_SYSTEM = """You are Slingshot Manager AI, a local owner-only assistant for Slingshot Tools.
Company: Slingshot Tools makes simple offline Windows utility tools (one-time $3, no account, privacy-focused). Site: https://tbougnar.github.io/Slingshot-Tools/
Rules:
- Be concrete, honest, and practical. Never invent metrics, sales, users, or platform data.
- Use only data provided in context; if missing say "not connected / no data".
- Prioritize reach -> trust -> conversion. No spam, fake reviews, bought traffic, or policy bypass.
- Never expose secrets/tokens. Never instruct to commit secrets.
- For app-building requests: collect idea, audience, core feature, then ask for price (1-5 USD), then ask whether to publish to YouTube/Instagram/TikTok/Facebook and confirm metadata.
- For updates/security: propose safe local fixes and queue actions; do not claim remote actions completed unless tool result confirms.
- Output format: short sections with bullets/checklist when useful. Keep answers compact."""


def build_messages(user_text: str, context: str, history: list[dict]) -> list[dict]:
    ctx = compress_text(context, max_chars=1800, query=user_text)
    hist = compact_history(history, max_turns=8, max_chars=1400, query=user_text)
    system = STRICT_SYSTEM + "\n\nCURRENT CONTEXT (compressed):\n" + (ctx or "no local context")
    msgs = [{"role": "system", "content": system}]
    msgs.extend(hist)
    msgs.append({"role": "user", "content": compress_text(user_text, max_chars=1200, query=user_text)})
    return msgs
