"""The price band and the demand signal, checked with no model and no network.

Every tool now costs between $1 and $5. A tool nobody has heard of must not be
priced like one with sales and Discord votes, and a bad model answer must not
be able to put a product outside the band. run_selftests.py removes provider
keys before this runs, so the deterministic fallback is what gets exercised.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import popularity as pop

fails = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


print("THE BAND IS FIXED\n")
check("the floor is one dollar", pop.FLOOR == 1.00, str(pop.FLOOR))
check("the ceiling is five dollars", pop.CEILING == 5.00, str(pop.CEILING))
check("every step lies inside the band",
      all(pop.FLOOR <= p <= pop.CEILING and round(p, 2) == p
          for p in pop.STEPS), str(pop.STEPS))
check("a price below the floor is clamped", pop.clamp(0.01) == 1.00)
check("a price above the ceiling is clamped", pop.clamp(99.0) == 5.00)

print("\nDISCORD VOTES ARE MATCHED BY WORDS, NOT AN EXACT SLUG\n")
votes = {"poll": {"options": [
    {"label": "batch file renamer", "votes": 9},
    {"label": "offline password manager", "votes": 2},
    {"label": "something else", "votes": 4},
]}}
mine, total = pop.votes_for("file-renamer", "files", "Batch file renamer", votes)
check("a human label matches the slug", mine == 9, str(mine))
check("all votes are counted for context", total == 15, str(total))
check("an unrelated tool does not take those votes",
      pop.votes_for("pomodoro-timer", "focus", "Focus timer", votes)[0] == 0)

print("\nA QUIET TOOL IS CHEAPER THAN A POPULAR ONE\n")
quiet = pop.signals("unknown-tool", "misc", "Unknown tool", {}, votes)
steady = pop.signals("password-manager", "security", "Offline password manager",
                     {"password-manager": {"sales": 1, "views": 20}}, votes)
popular = pop.signals("file-renamer", "files", "Batch file renamer",
                      {"file-renamer": {"sales": 8, "views": 400}}, votes)
check("no signal means quiet", quiet["band"] == "quiet", str(quiet))
check("a few votes and views mean steady", steady["band"] == "steady", str(steady))
check("sales and views mean popular", popular["band"] == "popular", str(popular))
check("votes are carried into the decision", steady["votes"] == 2,
      str(steady["votes"]))

q_price = pop.fallback_price(quiet)[0]
s_price = pop.fallback_price(steady)[0]
p_price = pop.fallback_price(popular)[0]
check("quiet <= steady <= popular", q_price < s_price < p_price,
      f"{q_price} / {s_price} / {p_price}")
check("all fallback prices are in the band",
      all(pop.FLOOR <= p <= pop.CEILING for p in (q_price, s_price, p_price)))

print("\nTHE FULL DECISION CARRIES ITS REASON\n")
class _Off:
    @staticmethod
    def configured():
        return False


sys.modules["providers"] = _Off()
got = pop.choose_price("unknown-tool", "misc", "Unknown tool",
                       prices={}, votes_doc=votes)
check("it returns an allowed price", got["price"] in pop.STEPS, str(got["price"]))
check("it says where the price came from", got["source"] == "rule",
      str(got["source"]))
check("it records the signals", got["signals"]["band"] == "quiet", str(got))
check("it explains the price", bool(got["reason"]), str(got["reason"]))
sys.modules.pop("providers", None)

print("\nA MODEL FAILURE IS LOGGED, NOT SWALLOWED\n")
class _Broken:
    @staticmethod
    def configured():
        return True

    @staticmethod
    def best_model(role):
        return "broken/model"

    @staticmethod
    def chat(*a, **kw):
        raise RuntimeError("model offline")


old_errors = pop.ERRORS
with tempfile.TemporaryDirectory() as td:
    pop.ERRORS = Path(td) / "errors"
    sys.modules["providers"] = _Broken()
    try:
        broken = pop.choose_price("unknown-tool", "misc", "Unknown tool",
                                  prices={}, votes_doc=votes)
        logs = list(pop.ERRORS.glob("pricing-*.log"))
        check("a dead model still yields a safe price",
              broken["source"] == "rule" and broken["price"] in pop.STEPS,
              str(broken["price"]))
        check("the failure is written under errors/",
              bool(logs) and "model offline" in logs[0].read_text(
                  encoding="utf-8"), str(logs))
    finally:
        sys.modules.pop("providers", None)
        pop.ERRORS = old_errors

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
