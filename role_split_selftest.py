"""The developer / update maker / debugger split is real, not just documented.

A comment can say Qwen is the sole developer while a caller still passes an old
free model to providers.chat(). This test checks both the provider guard and the
call sites that write code, updates and fixes.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import providers

fails: list[str] = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


saved = os.environ.get("OPENROUTER_API_KEY")
os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-test"

print("\nPROVIDERS ENFORCE THE ROLE, NOT THE CALLER'S MODEL ID\n")
real_for_role = providers.for_role
seen: list[str] = []


def spy(model, system, user, temperature, max_tokens):
    seen.append(model)
    return "ok"


providers.for_role = lambda role="debug": ("openrouter", None, spy)
try:
    providers.chat("baidu/ernie-5.5-flash-preview:free", "s", "u",
                   role="builder", tries=1)
    check("an old dev id cannot build an app",
          seen == [providers.DEVELOPER_MODEL], str(seen))

    seen.clear()
    providers.chat(providers.DEVELOPER_MODEL, "s", "u",
                   role="updater", tries=1)
    check("the developer cannot write update notes",
          seen and seen[0] in providers.OLD_DEVELOPERS, str(seen))

    seen.clear()
    providers.chat(providers.DEVELOPER_MODEL, "s", "u",
                   role="debug", tries=1)
    check("the developer cannot join the debug team",
          seen and seen[0] in providers.REMAINING_MODELS, str(seen))
finally:
    providers.for_role = real_for_role
    if saved is None:
        os.environ.pop("OPENROUTER_API_KEY", None)
    else:
        os.environ["OPENROUTER_API_KEY"] = saved

print("\nCALL SITES USE THE RIGHT ROLE\n")
expect = {
    "make_app.py": ['role="builder"'],
    "self_upgrade.py": ['model_chain("builder")', 'role="builder"'],
    "design_gate.py": ['role="debug"'],
    "update_plan.py": ['best_model("updater")', 'role="updater"'],
    "update_trailer_script.py": ['best_model("updater")', 'role="updater"'],
    "learning_day_scan.py": ['best_model("updater")', 'role="updater"'],
    "kerit_ai_monitor.py": ['best_model("updater")', 'role="updater"'],
    "debug_team.py": ['role="debug"'],
}
for name, needles in expect.items():
    text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
    for needle in needles:
        check(f"{name} uses {needle}", needle in text)

check("make_app's builder call did not fall back to chat",
      'role="chat"' not in (ROOT / "make_app.py").read_text(encoding="utf-8"))

print("\nREMAKE REPLACES THE SOFTWARE, NOT THE SALE\n")
maker = (ROOT / "make_app.py").read_text(encoding="utf-8")
for needle in ('--remake', 'price_override=price',
               'merged["price"] = float(original.get("price") or 3.0)'):
    check(f"the remake lane keeps {needle}", needle in maker)
check("the remake lane preserves the itch URL", '"itch_url"' in maker)
check("the builder budget is capped for the paid key",
      'BUILDER_MAX_TOKENS = _builder_budget()' in maker
      and 'max_tokens=budget' in maker)
check("the builder follows OpenRouter's stated allowance",
      'can only afford' in maker and 'int(afford.group(1)) - 200' in maker)
check("the remake uses a compact prompt on a small balance",
      'def compact_builder_prompt' in maker and 'compact=True' in maker)
check("the builder lowers output when the prompt itself is too costly",
      'maximum cost exceeds' in maker and 'int(budget * 0.7)' in maker)
check("the compact prompt names the exact storage API the gate requires",
      "identifier localStorage" in maker and "localStorage.setItem" in maker)
check("a rejected remake feeds its exact fault to the next attempt",
      "feedback=feedback" in maker and "feedback = \"; \".join(issues)" in maker)
flow = (ROOT / ".github" / "workflows" / "remake-paid.yml").read_text(
    encoding="utf-8")
check("the workflow sets a 3000-token builder budget",
      "BUILDER_MAX_TOKENS: '3000'" in flow)
check("the remake waits out a transient credit hold",
      '"in-flight" in last' in maker and "attempts=4" in maker)
check("an in-flight hold gets a real cooldown",
      "min(240, 90 + call * 60)" in maker)
check("the builder prompt forbids URL-based editions",
      "HARD RULE" in maker and "adding ?paid" in maker)
provider = (ROOT / "providers.py").read_text(encoding="utf-8")
check("an OpenRouter reply without choices explains itself",
      "OpenRouter reply without choices" in provider)
check("the builder client waits for the 480B model",
      "TIMEOUT = 600" in provider)
check("the remake lets credit reservations settle",
      "time.sleep(20)" in maker)
check("the remake does not block on unpatchable control warnings",
      "accept_unpatched_controls=True" in maker)
qa = (ROOT / "qa_loop.py").read_text(encoding="utf-8")
check("a remake skips rate-limited debug votes when the page has no errors",
      "remake accepted without debug votes" in qa
      and "not _n(scan.get(\"errors\"))" in qa)
check("a partial remake still commits finished catalog entries",
      flow.count("if: always()") >= 4)
apps = json.loads((ROOT / "site" / "apps.json").read_text(encoding="utf-8"))
paid = [a for a in apps if isinstance(a, dict) and a.get("published")
        and a.get("tier") == "full"]
check("all four sold apps are targeted", len(paid) == 4, str(len(paid)))
check("every sold app is still $3.00",
      all(float(a.get("price") or 0) == 3.0 for a in paid))
check("every sold app still has a store URL",
      all(str(a.get("itch_url") or "").startswith("https://") for a in paid))

print("\nNO GROQ KEY IS WIRED INTO A WORKFLOW\n")
bad = []
for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
    text = p.read_text(encoding="utf-8", errors="replace")
    if "GROQ_API_KEY" in text:
        bad.append(p.name)
check("no workflow supplies a Groq key", not bad, ", ".join(bad))

print("\nNO SCHEDULED JOB MAY SPEND THE PAID BUILDER BLIND\n")
builder_markers = ("self_upgrade.py", "stage_app.py", "--remake")
scheduled_builder = []
for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
    text = p.read_text(encoding="utf-8", errors="replace")
    active_cron = any(line.strip().startswith("- cron:")
                      for line in text.splitlines())
    if active_cron and any(marker in text for marker in builder_markers):
        scheduled_builder.append(p.name)
check("paid-builder lanes are manual while credits are low",
      not scheduled_builder, ", ".join(scheduled_builder))
conn = (ROOT / "check_connections.py").read_text(encoding="utf-8")
check("connection check reports the remaining OpenRouter balance",
      "limit_remaining" in conn and "budget left" in conn)

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
