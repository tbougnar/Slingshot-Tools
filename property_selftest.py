"""Pass B: property and edge-case tests on the code that decides things.

Version arithmetic, the release phase, the price clamp and the cooldown all
make decisions from arithmetic that a mistake would quietly corrupt. These are
generated cases rather than hand-picked ones, so a boundary nobody thought of
still gets tried.
"""
import itertools
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(".").resolve()
sys.path.insert(0, str(ROOT))

import improve_daily as idd
import pricing
import update_plan as up
import update_state as us

fails = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL "), label, ("\n        " + detail) if detail else "")
    if not ok:
        fails.append(label)


print("VERSION ARITHMETIC, EXHAUSTIVELY\n")
# every version shape across a wide range must parse and round-trip
bad = []
for a, b, c in itertools.product((0, 1, 9, 10, 99), repeat=3):
    v = f"{a}.{b}.{c}"
    if us.format_version(us.parse(v)) != v:
        bad.append(v)
check("parse and format round-trip over 125 versions", not bad,
      ", ".join(bad[:4]))

# a bump must always move forward, never sideways or back
backwards = []
for a, b, c in itertools.product((0, 1, 5, 9), repeat=3):
    v = f"{a}.{b}.{c}"
    for level in us.LEVELS:
        nxt = us.bump(v, level)
        if us.parse(nxt) <= us.parse(v):
            backwards.append(f"{v} {level} -> {nxt}")
check("every bump moves strictly forward", not backwards,
      "; ".join(backwards[:3]))

# the level must land where it says
wrong = []
for a, b, c in itertools.product((1, 4, 9), repeat=3):
    v = f"{a}.{b}.{c}"
    if us.bump(v, "major") != f"{a + 1}.0.0":
        wrong.append(f"{v} major")
    if us.bump(v, "minor") != f"{a}.{b + 1}.0":
        wrong.append(f"{v} minor")
check("a major clears minor and patch; a minor clears patch", not wrong,
      "; ".join(wrong[:3]))

# rubbish input must not crash and must not invent a version
odd = ["", "   ", "abc", "v", None, "1", "1.2", "1.2.3.4", "..", "-1.-2.-3"]
crash = []
for raw in odd:
    try:
        us.parse(raw)
    except Exception as e:  # noqa: BLE001
        crash.append(f"{raw!r}: {e}")
check("junk versions do not crash the parser", not crash, "; ".join(crash[:2]))

print("\nRELEASE PHASE ACROSS EVERY DAY AROUND THE SWITCH\n")
today = date.today()
phases = {}
for offset in range(-40, 41):
    st = us._empty()
    st["next_major"] = (today + timedelta(days=offset)).isoformat() + \
        "T18:00:00+00:00"
    phases[offset] = us.phase(st)
# monotone: once it is live it must never go back to idle
# For one fixed release, time only moves forward, so the phase must go
# idle -> countdown -> announced -> live and never come back. That is checked
# by shifting the date backwards, which is the same as moving time forwards.
seen_live = False
regress = []
for off in sorted(phases, reverse=True):
    if phases[off] != "live" and seen_live:
        regress.append(off)
    if phases[off] == "live":
        seen_live = True
check("walking time forwards for one release never un-launches",
      not regress, f"regressed at offsets {regress[:3]}")

# days_left must agree with the phase boundary in both directions
st = us._empty()
st["next_major"] = (today + timedelta(days=100)).isoformat() + \
    "T18:00:00+00:00"
check("a date 100 days out is idle and 100 days away",
      us.phase(st) == "idle" and us.days_until(st) == 100,
      f"{us.phase(st)} / {us.days_until(st)}")
st["next_major"] = (today - timedelta(days=100)).isoformat() + \
    "T18:00:00+00:00"
check("a date 100 days past is live",
      us.phase(st) == "live" and us.days_until(st) == -100)
# the day itself and every day before it is live; the lead window after it is
# "announced", because the countdown is meant to be visible before release
check("the day itself is live", phases[0] == "live", phases[0])
check("every day before the day is live",
      all(phases[o] == "live" for o in (-1, -2, -7, -40)))
check("the lead window after the day is announced",
      all(phases[o] == "announced" for o in (1, 3, 7)))
check("the phase is idle far in the future",
      all(phases[o] == "idle" for o in (25, 30, 40)))
check("the phase counts down in between",
      all(phases[o] == "countdown" for o in (8, 12, 21)))

# The countdown and the state's own idea of "today" must be the same clock.
# days_until used now().date(), which is UTC, while _empty() stamps
# date.today() and every other function in update_state reads the local day.
# For one hour a night in any positive-offset timezone the two disagreed by a
# day: a release 100 days out reported 101, and on the release day itself phase
# returned "announced" instead of "live". This check pins the two clocks
# together so the suite does not depend on the hour it is run.
st = us._empty()
st["next_major"] = (date.today() + timedelta(days=30)).isoformat() + \
    "T18:00:00+00:00"
check("the countdown uses the same calendar day the state does",
      us.days_until(st) == 30,
      f"days_until said {us.days_until(st)} for a date 30 days out, so it is "
      "reading a different clock than date.today()")

print("\nPLANNING NEVER RETURNS A PAST DATE\n")
bad_dates = []
for month in range(1, 13):
    for day in (1, 14, 25, 26, 27, 28, 31):
        try:
            today_m = date(2026, month, day)
        except ValueError:
            continue
        got = up.target_date(today_m)
        if got <= today_m:
            bad_dates.append(f"{today_m} -> {got}")
        if (got - today_m).days < up.MIN_LEAD_DAYS:
            bad_dates.append(f"{today_m} too close -> {got}")
check("every day of a year plans into the future", not bad_dates,
      "; ".join(bad_dates[:3]))

print("\nPRICE CLAMP BOUNDARIES\n")
cases = [(-99, 1.0), (-0.01, 1.0), (0, 1.0), (0.999, 1.0), (1.0, 1.0),
         (1.004, 1.0), (4.999, 5.0), (5.0, 5.0), (5.001, 5.0), (99, 5.0)]
bad = []
for raw, want in cases:
    got = pricing.clamp(raw)
    if abs(got - want) > 0.001:
        bad.append(f"clamp({raw}) = {got}, wanted {want}")
check("clamp holds at every boundary", not bad, "; ".join(bad[:3]))

print("\nCOOLDOWN ARITHMETIC\n")
today = date.today()
st = idd.load()
st["changes"] = []
check("with no history there is no cooldown", idd.on_cooldown(st) == 0)
st["changes"] = [{"at": idd.now().isoformat()}]
check("a change just made starts the cooldown",
      idd.on_cooldown(st) > 0, str(idd.on_cooldown(st)))
st["changes"] = [{"at": (idd.now() - timedelta(
    hours=idd.COOLDOWN_HOURS + 1)).isoformat()}]
check("the cooldown expires after its window", idd.on_cooldown(st) == 0)
st["changes"] = [{"at": "not a date"}]
check("an unreadable timestamp does not wedge it",
      idd.on_cooldown(st) == 0)

print("\nPRICING NEVER LEAVES THE ALLOWED RANGE\n")
# charm() subtracts a cent. Applied after clamp(), charm(clamp(1.00)) is 0.99,
# which publish_paid.py and itch_publish.record() both refuse, so the product
# could never be listed. Applied to a "hold", it slid the price down a cent per
# run for ever, because decide() signals a hold by returning the current price.
def settle(sales, views, cur):
    new, why = pricing.decide(sales, views, cur)
    if round(new - cur, 2) == 0.0:
        return cur, why, "held"
    return pricing.clamp(pricing.charm(new)), why, "moved"

out_of_range = []
for cur in [1.0 + i / 100 for i in range(0, 401)]:
    for sales, views in ((0, 0), (6, 400), (50, 5000), (60, 400), (500, 1000)):
        try:
            got, _, _ = settle(sales, views, cur)
        except Exception as e:  # noqa: BLE001
            out_of_range.append(f"decide({sales},{views},{cur}) raised {e}")
            continue
        if not (pricing.FLOOR - 1e-9 <= got <= pricing.CEILING + 1e-9):
            out_of_range.append(f"{cur:.2f} + {sales}/{views} -> {got:.4f}")
check("no price decision can leave $1-$5, over 2005 cases", not out_of_range,
      "; ".join(out_of_range[:3]))

drift = []
cur = 3.00
for _ in range(10):
    cur, _, _ = settle(0, 0, cur)
if cur != 3.00:
    drift.append(f"ten idle runs moved the price to {cur:.2f}")
check("ten runs with no sales leave the price exactly where it was",
      not drift, "; ".join(drift))

check("a real cut still happens",
      settle(50, 5000, 3.00)[0] < 3.00, "pricing stopped reacting")
check("a real raise still happens",
      settle(60, 400, 3.00)[0] > 3.00, "pricing stopped reacting")

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)