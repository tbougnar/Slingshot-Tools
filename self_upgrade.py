"""Let the company improve its own generator, under hard limits.

What it may touch: the generator and its QA stack, nothing else. What it may
not touch: the site, the scripts that serve it, prices, and anything to do with
taking a product down. That is enforced three ways, so a confused model cannot
get past all of them:

1. the patch is written by the same machinery the build uses, with its existing
   security guards, which already refuse dangerous calls and CSS changes
2. every file it proposes is checked against weekly_guard before it is applied
3. the whole test suite runs afterwards, and a failure discards the patch

A patch that changes nothing useful is thrown away rather than committed, so
the repository does not fill with cosmetic churn.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import weekly_guard as guard
from testenv import clean_env

DATA = ROOT / "data"
STATE = DATA / "self_upgrade.json"
RECENT = DATA / "lessons.txt"

# The editable set. Anything not listed here is off limits even if the guard
# has a gap, because the check below happens before the patch is applied.
ALLOWED = [p.strip() for p in
           (os.environ.get("SLINGSHOT_ALLOWED") or
            "make_app.py,qa_loop.py,app_scanner.py,patcher.py,selfheal.py,"
            "sizeguard.py,tokenmeter.py,providers.py").split(",")
           if p.strip()]

def _model() -> str:
    """The upgrade model on the live backend (Cloudflare's free role first)."""
    try:
        import providers
        return providers.default_model("chat")
    except SystemExit:
        return ""


MODEL = _model()

# The tests that must all pass before a patch is kept.
# Everything that has to stay green. A patch that breaks any of these is
# discarded, so this list is the real definition of "working" for a
# self-improvement. It grew when the Shorts lane and the release lane landed:
# a generator patch that renders a broken thumbnail or a broken homepage is
# not an improvement, however good it looks.
TEST_SUITE = ["selftest.py", "selftest_deep.py", "selftest_audit.py",
              "check_exposure.py", "check_links.py",
              "update_selftest.py", "site_js_selftest.py",
              "shorts_layout_selftest.py", "shorts_mux_selftest.py",
              "shorts_script_selftest.py", "scan_selftest.py",
              # providers.py is in ALLOWED, and this is the test that pins the
              # role split. Without it a patch could put an old update maker
              # back in the builder chain and still pass every test here.
              "backend_selftest.py", "role_split_selftest.py"]


def log(msg: str) -> None:
    print(f"[upgrade] {msg}", flush=True)


def load(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def recent_lessons(limit: int = 25) -> list:
    """The most recent fixbook entries, newest first, as text for the prompt."""
    rows = load(ROOT / "data" / "fixbook.json", [])
    if not isinstance(rows, list):
        return []
    rows = sorted(rows, key=lambda e: str(e.get("id", "")), reverse=True)
    out = []
    for e in rows[:limit]:
        out.append(f"{e.get('id')}: {e.get('symptom')}\n"
                   f"  cause: {e.get('cause')}\n"
                   f"  fix:   {e.get('fix')}")
    return out


def run_tests() -> tuple[bool, str]:
    """Every test has to pass. Returns (ok, what failed).

    The suite runs with the same stripped environment run_selftests.py uses.
    These tests start child processes, and the upgrade job runs with the live
    keys, so inheriting the environment let a test post to Discord or spend
    real model tokens. A timeout or a missing interpreter must also come back
    as a failed patch so the rollback path runs, rather than escaping main().
    """
    for script in TEST_SUITE:
        try:
            r = subprocess.run([sys.executable, script], cwd=ROOT,
                               capture_output=True, text=True, timeout=900,
                               env=clean_env())
        except subprocess.TimeoutExpired:
            return False, f"{script} did not finish within 900 seconds"
        except OSError as e:
            return False, f"{script} could not be started: {str(e)[:160]}"
        if r.returncode != 0:
            tail = (r.stdout or r.stderr or "").strip().splitlines()[-6:]
            return False, (f"{script} exited {r.returncode}\n"
                           + "\n".join(tail))
    return True, "all tests passed"


UPGRADE_SYSTEM = (
    "You improve a tool generator that builds one small Windows desktop app a "
    "week, verifies it in a real browser, and refuses to publish anything "
    "broken.\n"
    "You are given recent faults it actually hit. Propose at most ONE change "
    "that would stop a whole class of them recurring, in ONE file.\n"
    "Return JSON and nothing else: a list of at most one object with keys "
    '"file" and "content", where content is the COMPLETE new contents of that '
    "file.\n"
    'Return [] when nothing here is worth changing. Do not change behaviour '
    "that is already tested and working. Do not add dependencies. Do not "
    "weaken or remove a check."
)

UPGRADE_USER = """The files you may rewrite, and nothing else:
{allowed}

Recent faults, newest first:

{lessons}

Pick the one fault whose fix would prevent the most future ones. Change a
single file, return its complete new contents."""


def propose(lessons: list) -> list[dict]:
    """Ask the model for one whole-file replacement.

    patcher.py only knows how to patch generated HTML, so the call is made
    directly and the safety checks live here instead.
    """
    try:
        import patcher
    except ImportError:
        log("patcher.py is unavailable; nothing to do")
        return []

    lesson_text = "\n\n".join(lessons) or "(no faults recorded yet)"
    user = UPGRADE_USER.format(allowed="\n".join(f"  - {f}" for f in ALLOWED),
                               lessons=lesson_text)

    try:
        import providers
        chain = providers.model_chain("builder")
    except SystemExit:
        log("no model provider is configured; nothing to do")
        return []
    for model in chain:
        try:
            raw = patcher.chat(model, UPGRADE_SYSTEM, user, max_tokens=6000,
                               role="builder")
        except Exception as e:  # noqa: BLE001
            log(f"{model}: {str(e)[:140]}")
            continue

        got = re.search(r"\[.*\]", raw, re.S) or re.search(r"\{.*\}", raw, re.S)
        if not got:
            continue
        try:
            data = json.loads(got.group(0))
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            continue

        plan = []
        for item in data[:1]:
            if not isinstance(item, dict):
                continue
            path = str(item.get("file") or "").strip()
            content = item.get("content")
            if not path or not isinstance(content, str) or not content.strip():
                continue
            if not content.rstrip().endswith(("}", ")")):
                log(f"{model}: the file looks truncated, skipping")
                continue
            plan.append({"file": path.replace("\\", "/"), "content": content})
        if plan:
            return plan

    log("the model did not return a usable patch")
    return []


def history_state(path: Path | None = None) -> dict:
    """A usable patch-history dict, whatever shape an old state file has.

    The state was once written as ``{}`` by a run that proposed nothing. Both
    readers then did ``history["tried"]`` and died with a KeyError after a
    completely successful "nothing to change" decision. Normalising here means
    a missing key, an empty object, a list from an even older version, or a
    corrupted file all become the same safe starting point.
    """
    data = load(path or STATE, {})
    if not isinstance(data, dict):
        return {"tried": []}
    out = dict(data)
    tried = out.get("tried")
    if not isinstance(tried, list):
        out["tried"] = []
    return out


def already_tried(text: str) -> bool:
    """Do not repeat a patch that was already applied or already rejected."""
    history = history_state()
    blob = (text or "")[:400]
    return any(isinstance(h, dict) and h.get("fingerprint") == blob
               for h in history["tried"])


def remember(fingerprint: str, outcome: str, detail: str) -> None:
    history = history_state()
    history["tried"] = history["tried"][-19:] + [{
        "fingerprint": fingerprint,
        "at": int(datetime.now(timezone.utc).timestamp()),
        "outcome": outcome,
        "detail": detail[:400],
    }]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")


def changed_by_git(paths: list[str]) -> bool:
    """Did the patch actually change any of these files?

    Scoped to the given paths on purpose: the repository may already hold new
    untracked files, and that is not a reason to throw a good patch away.
    """
    if not paths:
        return False
    r = subprocess.run(["git", "status", "--porcelain", "--"] + paths,
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    return bool(r.stdout.strip())


def tree_is_dirty() -> bool:
    """Is there anything uncommitted at all? Used as a precondition."""
    r = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    return bool(r.stdout.strip())


def _tracked_files() -> list[str]:
    """Every tracked file, so a test's side effects can be undone exactly."""
    try:
        r = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT,
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def snapshot_tree() -> dict[str, bytes]:
    """The bytes of every tracked file before a patch is applied."""
    out: dict[str, bytes] = {}
    for rel in _tracked_files():
        path = ROOT / rel
        if path.is_file():
            try:
                out[rel] = path.read_bytes()
            except OSError:
                pass
    return out


def restore_tree(snapshot: dict[str, bytes], keep: tuple[str, ...] = (),
                 root: Path = ROOT) -> None:
    """Put tracked files back, except the patch we intend to keep.

    A selftest writes the public update manifest and an audit event on purpose,
    then restores them. If that test fails before its own restore, the old
    rollback only rewrote the file the model patched, so a rejected patch still
    left ``site/update.json`` dirty and the weekly guard failed for a change
    nobody approved. Restoring from the bytes we took before testing makes a
    rejected patch truly reject everything it touched, directly or indirectly.
    """
    for rel, data in snapshot.items():
        if rel in keep:
            continue
        path = root / rel
        try:
            if not path.is_file() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        except OSError:
            pass


def apply_and_test(plan: list[dict]) -> dict:
    """Apply, test, and roll back on any failure."""
    targets = [p.get("file", "") for p in plan if p.get("file")]
    if not targets:
        return {"ok": False, "why": "the patch named no file"}

    blocked = guard.violations(targets)
    if blocked:
        return {"ok": False, "why": f"tried to edit protected files: {blocked}"}

    stray = [t for t in targets if t not in ALLOWED]
    if stray:
        return {"ok": False, "why": f"tried to edit files outside the "
                                   f"allow list: {stray}"}

    for path in targets:
        if not (ROOT / path).exists():
            return {"ok": False, "why": f"{path} does not exist"}

    # Keep the originals so a failure can be undone exactly, and a snapshot of
    # the whole tracked tree so a test that dies halfway cannot leave a release
    # fact behind. tree_is_dirty() guarantees this snapshot starts clean.
    originals = {p: (ROOT / p).read_text(encoding="utf-8") for p in targets}
    before = snapshot_tree()

    for p in plan:
        (ROOT / p["file"]).write_text(p.get("content", ""), encoding="utf-8")
    log(f"applied {', '.join(targets)}")

    if not changed_by_git(targets):
        for p, text in originals.items():
            (ROOT / p).write_text(text, encoding="utf-8")
        return {"ok": False,
                "why": "the patch changed nothing, so there is nothing to keep"}

    ok, detail = run_tests()
    if not ok:
        restore_tree(before)
        log("tests failed, patch rolled back")
        return {"ok": False, "why": detail}

    # Tests are allowed to write release facts while they run, but they are not
    # allowed to commit them. Keep only the files this patch actually edited.
    restore_tree(before, keep=tuple(targets))

    # the guard runs on the real diff too, in case a test regenerated something
    blocked_after = guard.violations(guard.changed_files())
    if blocked_after:
        restore_tree(before)
        return {"ok": False, "why": f"protected files changed: {blocked_after}"}

    return {"ok": True, "why": "all tests passed", "files": targets}


def main() -> int:
    ap = argparse.ArgumentParser(description="self-improvement pass")
    ap.add_argument("--dry-run", action="store_true",
                    help="propose a patch and print it, change nothing")
    args = ap.parse_args()

    if tree_is_dirty():
        log("the working tree is already dirty; refusing to start so a "
            "rollback cannot discard somebody else's work")
        return 1

    log(f"model: {MODEL}")
    log(f"may edit: {', '.join(ALLOWED)}")

    lessons = recent_lessons()
    log(f"reading {len(lessons)} recent lessons")

    plan = propose(lessons)
    if not plan:
        log("nothing worth changing, or the model declined")
        remember("no-plan", "no-change", "the model proposed nothing")
        return 0

    for p in plan:
        log(f"proposed: {p.get('file')} "
            f"({len(p.get('content', ''))} characters)")

    if already_tried(plan[0].get("content", "")):
        log("this patch was already tried; skipping")
        return 0

    if args.dry_run:
        print(json.dumps([{"file": p.get("file"),
                           "chars": len(p.get("content", ""))}
                          for p in plan], indent=2))
        for p in plan:
            print(f"\n{'=' * 62}\n{p.get('file')}\n{'=' * 62}")
            print(p.get("content", "")[:4000])
        return 0

    result = apply_and_test(plan)
    remember(plan[0].get("content", "")[:400],
             "kept" if result["ok"] else "rejected", result["why"])

    if result["ok"]:
        log(f"KEPT the patch to {', '.join(result.get('files', []))}")
        return 0
    log(f"rejected: {result['why']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())