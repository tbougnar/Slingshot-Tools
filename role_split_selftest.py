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
import workflow_paths as wp

fails: list[str] = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


saved = os.environ.get("OPENROUTER_API_KEY")
saved_cf = {k: os.environ.get(k) for k in
            ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")}
saved_fb = os.environ.pop("FREEBUFF_API_KEY", None)
saved_fcc_off = os.environ.get("SLINGSHOT_NO_FCC")
os.environ["SLINGSHOT_NO_FCC"] = "1"
os.environ["OPENROUTER_API_KEY"] = "sk-or-v1-test"
os.environ["CLOUDFLARE_API_TOKEN"] = "cfut-test"
os.environ["CLOUDFLARE_ACCOUNT_ID"] = "acct-test"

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
          seen and seen[0] in providers.CLOUDFLARE_CHAINS["updater"], str(seen))

    seen.clear()
    providers.chat(providers.DEVELOPER_MODEL, "s", "u",
                   role="debug", tries=1)
    check("the developer cannot join the debug team",
          seen and seen[0] in providers.CLOUDFLARE_CHAINS["debug"], str(seen))
finally:
    providers.for_role = real_for_role
    if saved is None:
        os.environ.pop("OPENROUTER_API_KEY", None)
    else:
        os.environ["OPENROUTER_API_KEY"] = saved
    for k, v in saved_cf.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    if saved_fb is not None:
        os.environ["FREEBUFF_API_KEY"] = saved_fb
    if saved_fcc_off is None:
        os.environ.pop("SLINGSHOT_NO_FCC", None)
    else:
        os.environ["SLINGSHOT_NO_FCC"] = saved_fcc_off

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
flow = wp.source("remake-paid.yml")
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
check("the builder client waits for a long generation",
      "TIMEOUT = 600" in provider)
check("Cloudflare is wired in as the primary role chain",
      "CLOUDFLARE_CHAINS" in provider
      and 'DEVELOPER_MODEL = "@cf/qwen/qwen2.5-coder-32b-instruct"' in provider)
check("the old models are kept as a handoff lane",
      "_secondary_candidates" in provider and "handoff_brief" in provider)
check("a replacement reads the earlier model's changes",
      "HANDOFF FROM THE PREVIOUS MODEL" in provider
      and "Private build" in provider)
check("the remake workflow supplies Cloudflare credentials",
      "CLOUDFLARE_API_TOKEN" in flow and "CLOUDFLARE_ACCOUNT_ID" in flow)
check("the remake lets reservations settle",
      "time.sleep(20)" in maker)
check("the remake does not block on unpatchable control warnings",
      "accept_unpatched_controls=True" in maker)
qa = (ROOT / "qa_loop.py").read_text(encoding="utf-8")
check("a remake skips rate-limited debug votes when the page has no errors",
      "remake accepted without debug votes" in qa
      and "not _n(scan.get(\"errors\"))" in qa)
check("a partial remake still commits finished catalog entries",
      flow.count("if: always()") >= 4)
check("the real installer is kept where itch_publish.py looks",
      "kept_dir = PAID_DIR / slug" in maker
      and "shutil.copy2(src, kept)" in maker)
check("the remake artifact keeps the real installers", "path: paid/" in flow)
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

print("\nSCHEDULED BUILDERS ARE FREE-ONLY\n")
# The user approved re-enabling Wednesday as a real feature lane. A scheduled
# builder is now allowed only when it cannot fall back to paid OpenRouter credit.
builder_markers = ("self_upgrade.py", "stage_app.py", "--remake",
                   "weekly_update.py")
unsafe = []
for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
    text = p.read_text(encoding="utf-8", errors="replace")
    active_cron = any(line.strip().startswith("- cron:")
                      for line in text.splitlines())
    if not active_cron or not any(m in text for m in builder_markers):
        continue
    if ("SLINGSHOT_NO_SECONDARY: \"1\"" not in text
            or "OPENROUTER_API_KEY" in text):
        unsafe.append(p.name)
check("every scheduled builder refuses paid fallback", not unsafe,
      ", ".join(unsafe))
conn = (ROOT / "check_connections.py").read_text(encoding="utf-8")
check("connection check reports the remaining OpenRouter balance",
      "limit_remaining" in conn and "budget left" in conn)
check("connection check also verifies Cloudflare",
      "CLOUDFLARE_API_TOKEN" in conn and "Workers AI" in conn)
roles_doc = (ROOT / "MODEL_ROLES.md").read_text(encoding="utf-8")
check("the role document explains the Free Claude Code primary and Cloudflare handoff",
      "Free Claude Code" in roles_doc and "127.0.0.1:8082" in roles_doc
      and "Cloudflare" in roles_doc and "handoff" in roles_doc)

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
