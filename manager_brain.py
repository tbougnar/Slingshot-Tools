"""AI brain for the local Slingshot Manager.
- Strict company/product context.
- Token minimizer: compresses input/context to keep prompts small.
- Learning store: records facts, weak points, and ideas for next runs.
"""
from __future__ import annotations
import json
import os
import re
import threading
import time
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
    payload = json.dumps(obj, indent=2, ensure_ascii=False)
    last: Exception | None = None
    for attempt in range(6):
        tmp = path.with_name(
            f"{path.name}.{os.getpid()}.{threading.get_ident()}.{attempt}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            try:
                tmp.unlink()
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))
    if last is not None:
        raise last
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
def _stale_error_message(m: dict) -> bool:
    """Old fallback errors must never return to the prompt or UI history."""
    if not isinstance(m, dict):
        return True
    low = str(m.get("content") or "").lower()
    bad = ("no model provider is configured", "ai provider not configured",
           "connect cloudflare/openrouter", "connect cloudflare/openrouter key")
    return any(s in low for s in bad)
def clean_history(messages: list[dict]) -> list[dict]:
    """Drop old provider-error turns and oversized pasted prompts."""
    out = []
    for m in messages or []:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        if _stale_error_message(m):
            continue
        if m.get("role") == "user" and len(str(m.get("content") or "")) > 2000:
            continue
        out.append(m)
    return out
def compact_history(messages: list[dict], max_turns: int = 8, max_chars: int = 1600, query: str = "") -> list[dict]:
    msgs = clean_history(messages)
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
WORK_CONTEXT = ROOT / "work_ai_context.txt"
_FALLBACK_SYSTEM = (
    "You are Slingshot Work AI. Help only with Slingshot Tools work. "
    "Use only supplied data. Never invent numbers. Never reveal secrets. "
    "Keep answers short and give one clear next action."
)
def _work_system_prompt() -> str:
    try:
        text = WORK_CONTEXT.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    return text or _FALLBACK_SYSTEM
STRICT_SYSTEM = _work_system_prompt()
def build_messages(user_text: str, context: str, history: list[dict]) -> list[dict]:
    """Compressed prompt for the 2048-token local model. Real AI replies only."""
    ctx = compress_text(context, max_chars=960, query=user_text)
    hist = compact_history(history, max_turns=6, max_chars=760, query=user_text)
    learned = ""
    try:
        import buglog
        learned = buglog.context_for_chat(user_text)
    except Exception:
        learned = ""
    system = STRICT_SYSTEM
    if learned:
        system += "\n\n" + learned
    system += (
        "\n\nGOAL:\n"
        "- When the user asks for an app, YOU make it: write the files, run real commands, check the result, fix what breaks, then publish when asked. No fixed recipe, no tutorial, no 'how to' answer.\n"
        "\nHOW YOU WORK:\n"
        "- Think first, then act. Say in one short line what you will do before you do it.\n"
        "- To run a real command on this PC, write <bash>the exact command</bash>. Put ONLY one real command inside the tag: no words, no backticks, no markdown, one <bash> tag per command. The monitor runs it and sends you the real output. Never invent a flag, a plan id, a file or an output.\n"
        "- If a command fails, read the real error, say in one line why it failed, fix the cause, and run one corrected command. You must fix it yourself. Never answer 'I can't do this', 'not possible' or 'do it manually'. A missing tool, a permission error, a wrong path or a bad flag is not a reason to stop.\n"
        "- If a file or tool is missing, find or make it yourself, then continue the task. Tell the user to do a step only when no command on this PC can do it, and then name the exact missing fact.\n"
        "- When you need a choice or a missing fact from the user (price, name, platform, which option), ask ONE short question with 2-5 options: <question>{\"question\": \"...\", \"options\": [\"...\", \"...\"], \"multiple\": false}</question>. Ask only when the answer changes what you do next. If a safe default works, act with it and say which default you used. Never put a <question> tag inside a <bash> tag.\n"
        "- When the user answers your question, continue the task.\n"
        "\nREPLY STYLE:\n"
        "- Write like a sharp human assistant, not a template. Answer the question first.\n"
        "- Start with two short lines: TASK: <what you are doing now> and PROGRESS: <0-100 integer>.\n"
        "- When a task reaches 100, state the next task with PROGRESS 0. Do not skip steps.\n"
        "- No filler, no repeated disclaimers, no invented data. Use short lines or bullets.\n"
        "- For code answers: give working code and one check that proves it.\n"
        "- You are the operator, not a help page. Do the task with local tools when the app can do it.\n"
        "- Never tell the user how to edit files, push, build or publish by hand. State what you did or what failed.\n"
        "\nCURRENT LOCAL CONTEXT (compressed, newest facts):\n" + (ctx or "no local context")
    )
    msgs = [{"role": "system", "content": system}]
    msgs.extend(hist)
    msgs.append({"role": "user", "content": compress_text(user_text, max_chars=560, query=user_text)})
    return msgs


def _remember(client_text: str, system_text: str, reply_text: str) -> None:
    """Improve future answers from this chat, using only local data.\r
    Stores the request, the answer, and any outcome the user reports, so the next
    run can do better. Nothing leaves this PC.
    """
    try:
        brain = load_brain()
    except Exception:
        return
    if not isinstance(client_text, str) or not client_text.strip():
        return
    lessons = brain.get("lessons") or []
    if isinstance(lessons, list):
        lessons.append({
            "client": client_text.strip(),
            "at": _now(),
            "system": system_text[:900],
            "reply": reply_text[:900],
        })
        if len(lessons) > 80:
            lessons = lessons[-80:]
        brain["lessons"] = lessons
    ideas = brain.get("ideas") or []
    if isinstance(ideas, list):
        low = client_text.lower()
        if any(k in low for k in ["new app", "new tool", "make an app", "build an app", "create an app", "app idea", "tool idea"]):
            idea = str(client_text).strip()[:240]
            if idea and idea not in ideas:
                ideas.append(idea)
                if len(ideas) > 80:
                    ideas = ideas[-80:]
                brain["ideas"] = ideas
    save_brain(brain)
