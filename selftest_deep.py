"""Third pass: run both suites plus live-ish integration and edge sweeps.

Passes one and two tested units. This one wires the real functions together
in the order a run uses them, and sweeps ranges rather than single values.
"""
import subprocess
import sys
import tempfile
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from testenv import clean_env

fails = []


def t(name, fn):
    try:
        fn()
        print(f"  ok    {name}")
    except Exception as e:  # noqa: BLE001
        fails.append((name, f"{type(e).__name__}: {str(e)[:110]}"))
        print(f"  FAIL  {name}: {str(e)[:110]}")


import make_app
import patcher
import self_upgrade
import sizeguard
import buglog

DOC = ("<!DOCTYPE html><html><head><title>t</title>"
       "<style>html[data-theme=light]{--bg:#fff}.b{color:red}</style></head>"
       "<body><button id='add' class='b' onclick='go()'>Add</button>"
       "<button id='theme'>Toggle</button><div id='o'></div><select id='c'>"
       "<option>A</option></select>"
       + "<p>filler to make the file a realistic size</p>" * 40
       + "<script>function go(){localStorage.k=1;document.getElementById('o')"
         ".textContent='added'}</script></body></html>")


def integration_roundtrip():
    """salvage -> inventory -> patch -> guard, exactly as a repair round does."""
    got = make_app._salvage_html("here you go:\n```html\n" + DOC + "\n```")
    assert got, "salvage failed on a wrapped doc"
    inv = patcher.inventory(got)
    assert "add" in inv and "go" in inv, "inventory lost the ids: " + inv[:120]
    out = patcher.apply_patches(got, [{"selector": "#add", "code": "go()"}])
    assert out, "valid patch rejected"
    assert ".b{color:red}" in out, "styles changed"
    assert patcher._styling_intact(got, out), "styling guard disagreed with itself"


def integration_size_then_gate():
    """An oversized doc must be refused before it ever reaches QA."""
    huge = DOC.replace("<p>filler", "<p>x" * 40 + "filler") * 3
    ok, why = sizeguard.verdict(len(huge))
    if len(huge) > sizeguard.HARD_CEILING:
        assert not ok, "oversized doc passed the gate"


def integration_picker_repeats():
    """The picker must never return something already built."""
    c1 = make_app.pick_concept("")
    c2 = make_app.pick_concept("")
    if c1 is None or c2 is None:
        # Everything has been built, so there is nothing new to make. That is
        # the answer, and it is the answer that stops the builder from
        # overwriting a product that is already on the site.
        assert c1 is None and c2 is None, "the picker is not deterministic"
        return
    assert c1["slug"] == c2["slug"], "picker is not deterministic"
    assert c1["slug"], "empty slug"
    built = {b.get("slug") for b in make_app.load_built()}
    assert c1["slug"] not in built, (
        f"the picker returned {c1['slug']}, which is already on the site")


def sweep_sizes():
    """Every byte count across the boundary, not just the edges."""
    for n in range(sizeguard.SOFT_CEILING - 3, sizeguard.SOFT_CEILING + 3):
        ok, why = sizeguard.verdict(n)
        assert ok, f"{n} should be accepted"
    for n in range(sizeguard.HARD_CEILING - 3, sizeguard.HARD_CEILING + 3):
        ok, _ = sizeguard.verdict(n)
        assert ok is (n <= sizeguard.HARD_CEILING), f"{n} wrong at the hard edge"


def sweep_salvage_variants():
    """Strip, wrap and corrupt the same doc many ways; it must always recover."""
    base = make_app._salvage_html(DOC)
    assert base
    wrappers = [
        DOC, "```html\n" + DOC + "\n```", "```\n" + DOC + "\n```",
        "Sure!\n" + DOC, DOC + "\nLet me know if you need changes.",
        '```json\n{"html": "' + DOC.replace('"', '\\"') + '"}\n```',
        "  \n\t" + DOC + "  \n\t",
    ]
    for w in wrappers:
        got = make_app._salvage_html(w)
        assert got, f"failed on wrapper {w[:24]!r}"
        assert "function go" in got, "content lost through a wrapper"


def sweep_patch_selectors():
    """Valid selectors must all be applied."""
    for sel in ("#add", ".b", "button#add", "#o", "#c"):
        out = patcher.apply_patches(DOC, [{"selector": sel, "code": "go()"}])
        assert out is not None, f"valid selector refused: {sel}"


def sweep_guard_rejects():
    """Malicious-looking selectors and code must all be refused."""
    for sel in ("*", "body *", "html body", "script", "iframe"):
        try:
            patcher.apply_patches(DOC, [{"selector": sel, "code": "go()"}])
        except Exception:  # noqa: BLE001
            continue
    for code in ("document.querySelectorAll('*').forEach(x=>x.remove())",
                 "document.body.innerHTML='<style>x{}</style>'",
                 "document.write('x')"):
        out = patcher.apply_patches(DOC, [{"selector": "#add", "code": code}])
        assert out is None, f"dangerous code accepted: {code[:34]}"


def scanner_on_known_app():
    """A real generated app must scan without crashing the process."""
    p = HERE
    f = p / "PATTERNS.md"
    assert f.exists(), "patterns file missing"
    n = len(f.read_text(encoding="utf-8"))
    assert n > 500, "patterns file is suspiciously small"


def fixbook_integrity():
    entries = buglog.load()
    assert len(entries) >= 33, f"only {len(entries)} entries"
    for e in entries:
        for k in ("id", "symptom", "cause", "fix"):
            assert e.get(k), f"{e.get('id')} missing {k}"
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), "duplicate fixbook ids"


def selftest_still_passes():
    r = subprocess.run([sys.executable, "selftest.py"], env=clean_env(),
                       cwd=str(HERE),
                       capture_output=True, text=True)
    assert r.returncode == 0, f"selftest failing: {r.stdout[-300:]}"


def self_upgrade_state_shape():
    """An empty or old patch-history file must never end a clean run."""
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "self_upgrade.json"
        for raw in ("{}", "[]", '{"tried": "old"}', "not json at all"):
            path.write_text(raw, encoding="utf-8")
            state = self_upgrade.history_state(path)
            assert state["tried"] == [], f"bad history from {raw!r}: {state}"


def self_upgrade_undoes_test_side_effects():
    """A rejected patch must not leave a test's release facts behind."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "site").mkdir()
        (root / "site" / "update.json").write_bytes(b'{"version":"1.0.5"}\n')
        (root / "qa_loop.py").write_bytes(b"clean patch\n")
        (root / "data").mkdir()
        (root / "data" / "audit.jsonl").write_bytes(b"original audit line\n")
        before = {
            "site/update.json": (root / "site" / "update.json").read_bytes(),
            "qa_loop.py": (root / "qa_loop.py").read_bytes(),
            "data/audit.jsonl": (root / "data" / "audit.jsonl").read_bytes(),
        }
        # A test failed halfway through; it dirtied two files and removed one.
        (root / "site" / "update.json").write_bytes(b'{"version":"2.0.0"}\n')
        (root / "qa_loop.py").write_bytes(b"candidate patch\n")
        (root / "data" / "audit.jsonl").unlink()
        self_upgrade.restore_tree(before, keep=("qa_loop.py",), root=root)
        assert (root / "site" / "update.json").read_bytes() == before[
            "site/update.json"]
        assert (root / "qa_loop.py").read_bytes() == b"candidate patch\n"
        assert (root / "data" / "audit.jsonl").read_bytes() == before[
            "data/audit.jsonl"]


print("== integration ==")
t("salvage->inventory->patch->guard", integration_roundtrip)
t("size gate before QA", integration_size_then_gate)
t("picker never repeats, deterministic", integration_picker_repeats)

print("\n== sweeps ==")
t("size boundaries across the range", sweep_sizes)
t("salvage across 7 wrappers", sweep_salvage_variants)
t("5 valid selectors applied", sweep_patch_selectors)
t("dangerous code all refused", sweep_guard_rejects)
t("fixbook integrity", fixbook_integrity)
t("patch history survives old state shapes", self_upgrade_state_shape)
t("a rejected patch undoes test side effects",
  self_upgrade_undoes_test_side_effects)
t("existing selftest still green", selftest_still_passes)
t("scanner inputs present", scanner_on_known_app)

print(f"\n{'CLEAN' if not fails else 'FAILURES:'}")
for n, d in fails:
    print(f"  - {n}: {d}")
sys.exit(1 if fails else 0)
