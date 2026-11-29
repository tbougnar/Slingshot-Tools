"""Choose a release level for an AI-made app change.

Version numbers are a promise to the customer, not a counter:

* patch (1.0.0 -> 1.0.1) for a fix or a small addition
* minor (1.0.0 -> 1.1.0) for a visible feature such as a new theme
* major (1.0.0 -> 2.0.0) for a rebuilt interface or a new product shape

Cloudflare's free updater role makes the call from the change brief. A fixed
rule table answers if no model is configured or the reply is unusable, so a
release never stalls because of wording. The old OpenRouter lane is never used
here: this is a free lane.
"""
from __future__ import annotations

import json
import os
import re

LEVELS = ("patch", "minor", "major")

# Ordered strongest first; the first match wins.
RULES = (
    ("major", re.compile(r"rebuild|rewrite|whole (new )?(interface|ui)|redesign|"
                         r"from scratch|new product|ground up", re.I)),
    ("minor", re.compile(r"theme|liquid glass|new feature|new tool|new mode|"
                         r"navigation|layout|new section", re.I)),
)


def fallback(brief: str) -> str:
    text = str(brief or "")
    for level, pattern in RULES:
        if pattern.search(text):
            return level
    return "patch"


def _parse(raw: str) -> str:
    text = str(raw or "").strip().lower()
    hit = re.search(r"\b(major|minor|patch)\b", text)
    if hit:
        return hit.group(1)
    try:
        obj = json.loads(re.sub(r"```(?:json)?", "", text))
        if isinstance(obj, dict) and str(obj.get("level") or "").lower() in LEVELS:
            return str(obj["level"]).lower()
    except (ValueError, TypeError):
        pass
    return ""


def decide(brief: str, *, allow_ai: bool = True) -> str:
    """The level for this change; always one of LEVELS."""
    base = fallback(brief)
    if not allow_ai or not brief:
        return base
    try:
        import providers
        if not providers.configured():
            return base
        model = providers.default_model("updater")
        system = (
            "You choose software release levels. Reply with one word only: "
            "patch, minor or major. Patch is a fix or tiny addition. Minor is a "
            "visible new feature or theme. Major is an interface rebuild. "
            "Choose what is best for a company trying to grow a loyal user base."
        )
        old = os.environ.get("SLINGSHOT_NO_SECONDARY")
        os.environ["SLINGSHOT_NO_SECONDARY"] = "1"
        try:
            raw = providers.chat(model, system, str(brief)[:600], temperature=0,
                                 max_tokens=20, role="updater")
        finally:
            if old is None:
                os.environ.pop("SLINGSHOT_NO_SECONDARY", None)
            else:
                os.environ["SLINGSHOT_NO_SECONDARY"] = old
        level = _parse(raw)
        return level or base
    except Exception:  # noqa: BLE001
        return base
