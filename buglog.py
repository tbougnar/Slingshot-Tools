"""The fixbook: every bug we have hit, why it happened, and how it was fixed.

This is the memory that stops the same failure coming back. Each entry records
the symptom, the real cause, the change that fixed it, and a check that would
catch it next time. The builder and the debugger both read it, and entries are
marked verified once a run completes without that failure.

It also builds the small learning context for the local work model:

- work_ai_coding.txt: coding rules that prevent repeated mistakes.
- data/work_ai_mistakes.json: mistakes recorded from failed local builds,
  rejected model output, and user corrections.
- data/fixbook.json: known project bugs and fixes, picked by relevance.

The local model has a 2048-token context, so the context is kept short and
relevant. New mistakes are saved so the next run avoids the same fault.

CLI:
    python buglog.py
    python buglog.py context --query "build an offline html app" --coding
    python buglog.py add --mistake "..." --fix "..."
    python buglog.py stats
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BOOK = DATA / "fixbook.json"
LESSONS = DATA / "lessons.txt"
CODING_FILE = ROOT / "work_ai_coding.txt"
MISTAKES_FILE = DATA / "work_ai_mistakes.json"
TRAIN_FILE = DATA / "work_ai_train_lessons.json"
MAX_MISTAKES = 60

SCHEMA = ["id", "date", "symptom", "cause", "fix", "files", "detects", "verified"]

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your",
    "you", "are", "was", "were", "have", "has", "not", "but", "all", "any",
    "can", "will", "use", "make", "new", "one", "out", "how", "what", "when",
    "where", "which", "who", "why", "app", "apps",
}

CODING_HINTS = (
    "code", "coding", "html", "css", "js", "javascript", "python", "script",
    "function", "bug", "error", "fix", "test", "check", "build", "feature",
    "make_app", "localstorage", "endpoint", "api", "file", "source", "compile",
    "model", "prompt", "context", "lesson", "mistake", "learn", "syntax",
)

DEFAULT_RULES = (
    "Return one complete HTML file: <!DOCTYPE html> to </html>. Inline CSS/JS only, no markdown.",
    "Offline only: no external URL, CDN, font, fetch, or network call.",
    "Use localStorage.setItem/getItem; save on change, load on open.",
    "Keep JS valid: close strings, braces, brackets; never double-escape quotes.",
    "Never hide a failed check: read the error, fix the cause, rerun that check.",
)

GATE_FIXES = (
    (("localstorage", "indexeddb"),
     "Include localStorage.setItem and localStorage.getItem. Save on every change and load saved state on page open."),
    (("external url", "external script", "http://", "https://", "fetch", "network", "cdn"),
     "Use inline CSS and JavaScript only. Do not use external URLs, CDN links, web fonts, images, or fetch."),
    (("javascript will not parse", "syntax", "escaped quote", "unbalanced", "parse error"),
     "Keep JavaScript valid: close every string, brace, and bracket. Check the script before returning."),
    (("address bar", "edition is read", "urlsearchparams", "?paid"),
     "Keep edition and limits fixed in the file. Never read paid status or limits from the URL, query string, or hash."),
    (("missing </html>", "complete html", "doctype", "no complete html", "markdown"),
     "Return one complete HTML file from <!DOCTYPE html> to </html>. No markdown fences and no commentary."),
    (("too small",),
     "Return a complete useful app, at least 1500 bytes, with real controls and localStorage."),
    (("button", "control", "handler", "label"),
     "Wire every visible button and input to a real handler. Give every input a label and no dead controls."),
)


def load() -> list[dict]:
    if not BOOK.exists():
        return []
    try:
        data = json.loads(BOOK.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        # A clean-start reset wrote {"entries": []}. Accept that shape too, so
        # an empty fixbook is a legitimate empty memory rather than a corrupt
        # file that silently discards every future entry.
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            return data["entries"]
        return []
    except Exception:  # noqa: BLE001
        return []


def save(entries: list[dict]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    BOOK.write_text(json.dumps(entries, indent=1), encoding="utf-8")


def record(symptom: str, cause: str, fix: str, files: list[str],
           detects: str = "", verified: bool = False) -> dict:
    entries = load()
    entry = {
        "id": f"B{len(entries) + 1:03d}",
        "date": date.today().isoformat(),
        "symptom": symptom.strip()[:300],
        "cause": cause.strip()[:300],
        "fix": fix.strip()[:400],
        "files": files[:8],
        "detects": detects.strip()[:200],
        "verified": verified,
    }
    entries.append(entry)
    save(entries)
    _append_lesson(entry)
    return entry


def verify(ids: list[str]) -> None:
    """Mark entries as holding after a clean run."""
    entries = load()
    changed = False
    for e in entries:
        if e["id"] in ids and not e.get("verified"):
            e["verified"] = True
            changed = True
    if changed:
        save(entries)


def digest(limit: int = 14) -> str:
    """Id plus symptom only. Enough to recognise a known fault, cheap to send."""
    entries = load()[-limit:]
    return "\n".join(f"{e['id']} {e['symptom'][:60]}" for e in entries)


def brief(limit: int = 14) -> str:
    """Compact form for prompts."""
    entries = load()
    if not entries:
        return "(no recorded bugs yet)"
    out = []
    for e in entries[-limit:]:
        mark = "verified" if e.get("verified") else "unverified"
        out.append(f"[{e['id']} {mark}] {e['symptom']} -> {e['fix']}")
    return "\n".join(out)


def match(text: str, limit: int = 3) -> str:
    """Fixes for entries whose symptom or files appear in this text.

    Costs nothing when nothing matches, which is the common case, so the
    builder can still read the answer to a fault it recognises without the
    whole fixbook being sent every time.
    """
    if not text:
        return ""
    t = text.lower()
    hits = []
    for e in load():
        hay = f"{e.get('symptom','')} {e.get('cause','')}".lower()
        words = [w for w in re.findall(r"[a-z']{5,}", hay)][:8]
        if words and sum(1 for w in words if w in t) >= 3:
            hits.append(f"[{e['id']}] {e['fix'][:160]}")
        if len(hits) >= limit:
            break
    return "\n".join(hits)


def open_entries() -> list[str]:
    return [e["id"] for e in load() if not e.get("verified")]


def _append_lesson(entry: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with LESSONS.open("a", encoding="utf-8") as fh:
        fh.write(f"- [{entry['id']}] {entry['symptom']} Cause: {entry['cause']} "
                 f"Fix: {entry['fix']}\n")


# ------------------------------------------------- learning context (AI)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(text, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) > limit:
        s = s[:limit].rstrip()
    return s


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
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


def _tokens(text: str) -> list[str]:
    out = []
    seen = set()
    for t in re.findall(r"[a-z0-9_./-]{3,}", (text or "").lower()):
        if t in STOPWORDS or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out[:24]


def coding_rules() -> list[str]:
    rules = []
    try:
        for line in CODING_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("- "):
                line = line[2:].strip()
            if line:
                rules.append(line[:260])
    except OSError:
        pass
    return rules or list(DEFAULT_RULES)


def select_rules(query: str = "", max_chars: int = 200) -> list[str]:
    rules = coding_rules()
    tokens = _tokens((query or "") + " html app offline code")
    scored = []
    for i, rule in enumerate(rules):
        low = rule.lower()
        hits = sum((2 if len(t) >= 6 else 1) for t in tokens if t in low)
        bonus = 6 if i < 5 else 0
        scored.append((hits * 3 + bonus, i, rule))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = []
    used = 0
    for _score, i, rule in scored:
        if len(rule) + 1 > max_chars:
            continue
        if used + len(rule) + 1 > max_chars:
            continue
        picked.append((i, rule))
        used += len(rule) + 1
    picked.sort()
    return [rule for _i, rule in picked]


def load_mistakes() -> list[dict]:
    raw = _load_json(MISTAKES_FILE, [])
    if isinstance(raw, dict):
        raw = raw.get("mistakes", [])
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        mistake = _clean(item.get("mistake", ""), 280)
        fix = _clean(item.get("fix", ""), 360)
        if not mistake or not fix:
            continue
        out.append({
            "id": _clean(item.get("id", ""), 20) or "L???",
            "mistake": mistake,
            "fix": fix,
            "files": [str(f) for f in (item.get("files") or []) if str(f).strip()][:6],
            "task": _clean(item.get("task", ""), 160),
            "source": _clean(item.get("source", "manual"), 40),
            "hits": max(1, int(item.get("hits") or 1)) if str(item.get("hits") or "1").isdigit() else 1,
            "created": str(item.get("created") or ""),
            "updated": str(item.get("updated") or item.get("created") or ""),
        })
    return out


def load_training_lessons() -> list[dict]:
    raw = _load_json(TRAIN_FILE, [])
    if isinstance(raw, dict):
        raw = raw.get("lessons", [])
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        tip = _clean(item.get("tip") or item.get("fix") or "", 220)
        topic = _clean(item.get("topic") or item.get("task") or "", 100) or "training"
        if not tip:
            continue
        hits_raw = str(item.get("hits") or "1")
        out.append({
            "id": _clean(item.get("id", ""), 20),
            "topic": topic,
            "tip": tip,
            "source": _clean(item.get("source", "training"), 40),
            "hits": int(hits_raw) if hits_raw.isdigit() else 1,
            "created": str(item.get("created") or ""),
            "updated": str(item.get("updated") or item.get("created") or ""),
        })
    return out


def training_tips(query: str = "", limit: int = 2, max_chars: int = 110) -> list[str]:
    entries = load_training_lessons()
    if not entries:
        return []
    tokens = _tokens(query)
    scored = []
    for entry in entries:
        hay = (entry["topic"] + " " + entry["tip"]).lower()
        overlap = sum(1 for t in tokens if t in hay)
        scored.append((overlap, entry.get("updated") or entry.get("created") or "", entry))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out = []
    for _overlap, _stamp, entry in scored[:limit]:
        text = (entry["topic"] + ": " + entry["tip"]) if entry["topic"] != "training" else entry["tip"]
        cleaned = _clean(text, max_chars)
        if cleaned:
            out.append(cleaned)
    return out


def record_mistake(mistake: str, fix: str, files=None, task: str = "",
                   source: str = "manual") -> dict:
    """Save one mistake and its fix. Same mistake again bumps its hit count."""
    mistake = _clean(mistake, 280)
    fix = _clean(fix, 360)
    task = _clean(task, 160)
    source = _clean(source or "manual", 40)
    files = [_clean(f, 120) for f in (files or []) if _clean(f, 120)][:6]
    if not mistake or not fix:
        raise ValueError("mistake and fix are required")
    entries = load_mistakes()
    now = _now()
    key = mistake.lower()
    for entry in entries:
        if entry["mistake"].lower() == key:
            entry["fix"] = fix
            entry["hits"] = int(entry.get("hits") or 1) + 1
            entry["updated"] = now
            if task:
                entry["task"] = task
            if source:
                entry["source"] = source
            for f in files:
                if f not in entry["files"]:
                    entry["files"].append(f)
            entry["files"] = entry["files"][:6]
            _save_json(MISTAKES_FILE, entries)
            return entry
    used_ids = []
    for entry in entries:
        m = re.fullmatch(r"L(\d+)", str(entry.get("id") or ""))
        if m:
            used_ids.append(int(m.group(1)))
    entry = {
        "id": f"L{max(used_ids, default=0) + 1:03d}",
        "mistake": mistake,
        "fix": fix,
        "files": files,
        "task": task,
        "source": source,
        "hits": 1,
        "created": now,
        "updated": now,
    }
    entries.append(entry)
    if len(entries) > MAX_MISTAKES:
        entries.sort(key=lambda e: (e.get("updated") or e.get("created") or ""))
        entries = entries[-MAX_MISTAKES:]
    _save_json(MISTAKES_FILE, entries)
    return entry


def _fix_for_issue(issue: str) -> str:
    low = (issue or "").lower()
    for keys, fix in GATE_FIXES:
        if any(k in low for k in keys):
            return fix
    return "Read the exact check error, fix its cause, then return the complete valid file."


def record_gate_mistakes(issues, task: str = "") -> list[dict]:
    """Record static-gate rejections from a local app build."""
    saved = []
    seen = set()
    for raw in issues or []:
        issue = _clean(raw, 220)
        if not issue or issue.lower() in seen:
            continue
        seen.add(issue.lower())
        try:
            saved.append(record_mistake(
                issue, _fix_for_issue(issue), files=["make_app.py"],
                task=task, source="html_gate",
            ))
        except ValueError:
            continue
    return saved


def relevant_mistakes(query: str = "", limit: int = 2,
                      allow_recent: bool = True) -> list[dict]:
    entries = load_mistakes()
    if not entries:
        return []
    tokens = _tokens(query)
    if tokens:
        scored = []
        for entry in entries:
            hay = " ".join([
                entry.get("mistake", ""), entry.get("fix", ""),
                entry.get("task", ""), " ".join(entry.get("files") or []),
            ]).lower()
            hits = sum((3 if len(t) >= 7 else (2 if len(t) >= 5 else 1))
                       for t in tokens if t in hay)
            scored.append((hits, entry.get("updated", ""), entry))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        picked = [entry for hits, _u, entry in scored if hits >= 2][:limit]
        if picked:
            return picked
    if not allow_recent:
        return []
    recent = sorted(entries, key=lambda e: e.get("updated") or e.get("created") or "",
                    reverse=True)
    return recent[:limit]


def relevant_fixbook(query: str = "", limit: int = 2) -> list[str]:
    tokens = _tokens(query)
    if not tokens:
        return []
    scored = []
    for entry in load():
        if not isinstance(entry, dict):
            continue
        core = " ".join([
            str(entry.get("symptom", "")), str(entry.get("fix", "")),
            " ".join(str(f) for f in (entry.get("files") or [])),
        ]).lower()
        cause = str(entry.get("cause", "")).lower()
        hits = sum((3 if len(t) >= 7 else (2 if len(t) >= 5 else 1))
                   for t in tokens if t in core or t in cause)
        core_hits = sum((3 if len(t) >= 7 else (2 if len(t) >= 5 else 1))
                        for t in tokens if t in core)
        if hits >= 3 and core_hits >= 3:
            scored.append((hits + (0.5 if entry.get("verified") else 0), entry))
    if not scored:
        return []
    scored.sort(key=lambda x: (x[0], str(x[1].get("id") or "")), reverse=True)
    out = []
    for _score, entry in scored[:limit]:
        symptom = _clean(entry.get("symptom", ""), 110)
        fix = _clean(entry.get("fix", ""), 150)
        if symptom and fix:
            out.append(f"{entry.get('id', '?')}: {symptom} -> {fix}")
    return out


def _pack(header: str, lines: list[str], max_chars: int) -> str:
    budget = max(160, int(max_chars))
    out_lines = [header]
    used = len(header)
    for raw in lines:
        line = _clean(raw, 260)
        if not line:
            continue
        remaining = budget - used - 1
        if remaining < 40:
            break
        if len(line) > remaining:
            line = line[:remaining].rstrip()
        out_lines.append(line)
        used += 1 + len(line)
    if len(out_lines) == 1:
        return ""
    return "\n".join(out_lines).strip()


def context_for_coding(query: str = "", max_chars: int = 420) -> str:
    """Small coding context: rules + local mistakes + relevant fixbook bugs."""
    budget = max(180, int(max_chars))
    header = "LEARNED CONTEXT (apply this; avoid past mistakes):"
    lines = []
    q = (query or "") + " html app offline code"
    rules = select_rules(q, max(60, int(budget * 0.36)))
    if rules:
        lines.append("Rules:")
        lines.extend("- " + r for r in rules)
    for tip in training_tips(query, limit=1, max_chars=100):
        lines.append("- Trained: " + _clean(tip, 100))
    for entry in relevant_mistakes(query, limit=1, allow_recent=False):
        lines.append("- Avoid: " + _clean(entry.get("mistake", ""), 60)
                     + " -> " + _clean(entry.get("fix", ""), 80))
    for bug in relevant_fixbook(query, limit=1):
        lines.append("- Fix: " + _clean(bug, 105))
    return _pack(header, lines, budget)


def context_for_chat(query: str = "", max_chars: int = 480) -> str:
    """Chat context: relevant mistakes and fixes; coding rules for code tasks."""
    low = (query or "").lower()
    if any(h in low for h in CODING_HINTS):
        return context_for_coding(query, max_chars=max_chars)
    header = "LEARNED CONTEXT (past mistakes; do not repeat):"
    lines = []
    for tip in training_tips(query, limit=1, max_chars=100):
        lines.append("- Trained: " + _clean(tip, 100))
    for entry in relevant_mistakes(query, limit=2):
        lines.append("- Avoid: " + _clean(entry.get("mistake", ""), 80)
                     + " -> " + _clean(entry.get("fix", ""), 110))
    for bug in relevant_fixbook(query, limit=2):
        lines.append("- Fix: " + _clean(bug, 160))
    return _pack(header, lines, max_chars)


def learning_stats() -> dict:
    mistakes = load_mistakes()
    recent = sorted(mistakes, key=lambda e: e.get("updated") or e.get("created") or "",
                    reverse=True)[:5]
    return {
        "coding_rules": len(coding_rules()),
        "mistakes": len(mistakes),
        "training_lessons": len(load_training_lessons()),
        "fixbook_entries": len(load()),
        "recent_mistakes": [
            {"id": e["id"], "mistake": e["mistake"], "fix": e["fix"],
             "hits": e["hits"], "source": e["source"]}
            for e in recent
        ],
    }


def _learning_cli(args_list: list[str]) -> int:
    ap = argparse.ArgumentParser(description="AI learning context")
    sub = ap.add_subparsers(dest="cmd")

    p_ctx = sub.add_parser("context", help="show the learning context for a query")
    p_ctx.add_argument("--query", default="")
    p_ctx.add_argument("--coding", action="store_true")
    p_ctx.add_argument("--max-chars", type=int, default=480)

    p_add = sub.add_parser("add", help="record a mistake and its fix")
    p_add.add_argument("--mistake", required=True)
    p_add.add_argument("--fix", required=True)
    p_add.add_argument("--files", nargs="*", default=[])
    p_add.add_argument("--task", default="")
    p_add.add_argument("--source", default="manual")

    sub.add_parser("list", help="list saved local mistakes")
    sub.add_parser("stats", help="show learning context counts")

    args = ap.parse_args(args_list)
    if args.cmd == "add":
        entry = record_mistake(args.mistake, args.fix, files=args.files,
                               task=args.task, source=args.source)
        print(f"saved {entry['id']} ({entry['hits']} hit(s))")
        return 0
    if args.cmd == "list":
        for entry in load_mistakes():
            print(f"{entry['id']} [x{entry['hits']}] {entry['mistake']}")
            print(f"  fix: {entry['fix']}")
        return 0
    if args.cmd == "stats":
        print(json.dumps(learning_stats(), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "context":
        if args.coding:
            print(context_for_coding(args.query, max_chars=args.max_chars))
        else:
            print(context_for_chat(args.query, max_chars=args.max_chars))
        return 0
    ap.print_help()
    return 0


def main(argv=None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] in ("context", "add", "list", "stats"):
        return _learning_cli(args_list)
    for e in load():
        v = "verified" if e.get("verified") else "unverified"
        print(f"{e['id']} [{v}] {e['symptom'][:70]}")
    print(f"\n{len(load())} entries, {len(open_entries())} unverified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
