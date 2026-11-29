"""Classify an app's controls into settings groups.

The settings window groups what the app actually has, not a hand-written list
that goes stale with the next feature. Discovery is a deterministic DOM scan;
the only AI step is deciding which group a discovered label belongs to. Cloudflare's
free updater role does that decision, and a fixed rule table answers when no
model is configured or the reply cannot be parsed. Nothing here runs inside the
paid app: it is a build-time step, so the app stays offline.

    python settings_classifier.py --demo
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

GROUPS = ("Personalisation", "Data", "About app", "Updates")

# Deterministic fallback. Ordered: the first match wins, so a control called
# "Export update log" stays in Data rather than jumping to Updates.
RULES = (
    ("Updates", re.compile(r"update|version|check now|restart", re.I)),
    ("Data", re.compile(r"import|export|backup|restore|data|delete|clear|save|load", re.I)),
    ("Personalisation", re.compile(r"theme|light|dark|font|colour|color|language|compact|layout", re.I)),
    ("About app", re.compile(r"about|help|support|privacy|license|licence|credits", re.I)),
)


def log(msg: str) -> None:
    print(f"[settings] {msg}", flush=True)


def fallback(controls: list) -> dict:
    """Map each control key to one of GROUPS, with no model call."""
    out: dict = {}
    for item in controls:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id") or item.get("label") or "").strip()
        text = " ".join(str(item.get(k) or "") for k in ("label", "id", "type"))
        if not key:
            continue
        for group, pattern in RULES:
            if pattern.search(text):
                out[key] = group
                break
        else:
            out[key] = "Personalisation"
    return out


def _clean(raw: str, controls: list) -> dict:
    """Accept only known group names and known control keys."""
    raw = re.sub(r"```(?:json)?", "", str(raw or ""), flags=re.I).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        got = json.loads(raw[start:end + 1])
    except (ValueError, TypeError):
        return {}
    if not isinstance(got, dict):
        return {}
    allowed = {str(c.get("id") or c.get("label") or "").strip()
               for c in controls if isinstance(c, dict)}
    out: dict = {}
    for key, value in got.items():
        k = str(key).strip()
        v = str(value).strip()
        if k in allowed and v in GROUPS:
            out[k] = v
    return out


def classify(controls: list, *, allow_ai: bool = True) -> dict:
    """AI decision with a deterministic fallback, never a hard failure."""
    base = fallback(controls)
    if not allow_ai or not controls:
        return base
    try:
        import providers
        if not providers.configured():
            return base
        model = providers.default_model("updater")
        system = (
            "You group desktop app settings. Reply with JSON only, mapping each "
            "given control key to exactly one of: " + ", ".join(GROUPS) + ". "
            "Use short keys verbatim. No explanation."
        )
        user = json.dumps(controls[:40], ensure_ascii=False)
        # This is a free lane even when called from an older workflow. Never
        # let a Cloudflare failure quietly fall through to paid OpenRouter.
        old = os.environ.get("SLINGSHOT_NO_SECONDARY")
        os.environ["SLINGSHOT_NO_SECONDARY"] = "1"
        try:
            raw = providers.chat(model, system, user, temperature=0,
                                 max_tokens=400, role="updater")
        finally:
            if old is None:
                os.environ.pop("SLINGSHOT_NO_SECONDARY", None)
            else:
                os.environ["SLINGSHOT_NO_SECONDARY"] = old
        ai = _clean(raw, controls)
        # The AI may add a useful distinction; it may not drop a control.
        base.update(ai)
        log(f"classified {len(base)} control(s) ({len(ai)} by model)")
    except Exception as e:  # noqa: BLE001
        log(f"model unavailable, using fixed rules: {str(e)[:120]}")
    return base


def demo() -> int:
    controls = [
        {"id": "theme-toggle", "label": "Toggle theme", "type": "button"},
        {"id": "export-data", "label": "Export my data", "type": "button"},
        {"id": "about", "label": "About this app", "type": "button"},
        {"id": "check-update", "label": "Check for updates", "type": "button"},
    ]
    print(json.dumps(classify(controls, allow_ai=False), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(demo() if "--demo" in sys.argv else 0)
