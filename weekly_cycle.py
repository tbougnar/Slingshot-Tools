"""Run the weekly cycle: vote Monday, review Wednesday, release Friday.

Three jobs, each one self-contained. Nothing waits for a human and nothing
runs on anybody's PC: the schedules in .github/workflows fire on their own.

    Monday    discord_polls.py        open this week's ballot
    Wednesday reputation + review     read the signals, write the coaching
    Friday    build_paid_only.py      build, verify, publish

Each job asks budget.py before it starts, so a month cannot quietly overspend,
and each checks weekly_guard.py before it commits, so the Wednesday review can
never rewrite the site, a price, or delete a product.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import budget
import weekly_guard as guard

# roughly what each stage costs, used to decide whether it may start
COSTS = {
    "monday": 0.15,
    "wednesday": 0.35,
    "friday": 1.20,
    # closing a ballot and counting the replies is the same work as opening
    # one, so it costs the same
    "close-ballot": 0.15,
    "emergency": 0.75,
}


def run(args: list[str], label: str, soft: bool = False) -> int:
    """Run one script and report what it did.

    ``soft`` is for the telemetry steps. A missing key or an unreachable
    service makes them print "unavailable" and carry on, which is the correct
    outcome: a Wednesday spent fixing telemetry instead of shipping is a
    Wednesday wasted.
    """
    print(f"\n{'=' * 62}\n[cycle] {label}: {' '.join(args)}\n{'=' * 62}",
          flush=True)
    try:
        r = subprocess.run([sys.executable, *args], cwd=ROOT, text=True)
        if soft and r.returncode != 0:
            print(f"[cycle] {label} did not finish, continuing without it")
            return 0
        return r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[cycle] {label} could not run: {e}")
        return 0 if soft else 1


def monday() -> int:
    """Open the ballot for the week."""
    with budget.Timer("monday-vote"):
        return run(["discord_polls.py"], "monday")


def close_ballot() -> int:
    """Close this week's ballot and open the next one.

    The build on Friday is steered by the vote, and the vote only steers
    anything once the ballot has been closed and counted. It was only closed
    once it had aged past three weeks, so no build was ever steered by a
    vote.
    """
    with budget.Timer("monday-vote"):
        return run(["discord_polls.py", "--force"], "friday/close-ballot")


def wednesday() -> int:
    """Read the outside world, review, scan/fix, and publish same-day updates."""
    with budget.Timer("wednesday-review"):
        # reputation first: it is what the review reasons about
        run(["reputation.py"], "wednesday/reputation")
        # the wider signal sweep, which adds the three sources reputation
        # does not cover: the live site, Discord, and YouTube. It runs after
        # reputation because it reads those same values for the catalogue.
        # continue-on-error: telemetry that fails must not cost us the review,
        # and every source in it already degrades to "unavailable".
        run(["signals.py"], "wednesday/signals", soft=True)
        rc = run(["weekly_review.py"], "wednesday/review")
        # learning day: scan whole system for bugs/fixes/security issues and
        # publish same-day update metadata for all known Slingshot apps.
        run(["learning_day_scan.py"], "wednesday/scan-and-publish", soft=True)
        # the goal is decided from the signals, after they are collected and
        # before the review reads them, so the review reasons about the right
        # phase rather than assuming one
        run(["goals.py"], "wednesday/goal", soft=True)

        # the review/scan must not have touched anything it may not touch,
        # except allowed release/update metadata.
        print(f"\n{'=' * 62}\n[cycle] wednesday/guard\n{'=' * 62}",
              flush=True)
        if guard.guard(allow=guard.RELEASE_WRITES):
            print("[cycle] refusing to continue: protected files were changed")
            return 1
        return rc


def friday() -> int:
    """Build the tool the ballot asked for, and publish it."""
    print("\n[cycle] what the community chose:", flush=True)
    run(["vote_steer.py"], "friday/steer")

    with budget.Timer("friday-build"):
        rc = run(["build_paid_only.py"], "friday/build")
        if rc != 0:
            print("[cycle] the build did not publish; the week closes with "
                  "nothing shipped")
            return rc
        return 0


def emergency() -> int:
    """Repair something already broken. Uses the reserve budget."""
    with budget.Timer("emergency", emergency=True):
        return run([sys.argv[2], *sys.argv[3:]], "emergency")


def status() -> int:
    s = budget.spent()
    print(json.dumps({
        "week": time.strftime("%Y-W%V", time.gmtime()),
        "budget": {
            "month": s["month"],
            "normal_used_h": s["normal"],
            "normal_limit_h": budget.MONTHLY_HOURS,
            "emergency_used_h": s["emergency"],
            "emergency_limit_h": budget.EMERGENCY_HOURS,
            "remaining_h": budget.remaining(),
        },
        "schedule": {
            "monday": "discord_polls.py, opens the ballot",
            "wednesday": "reputation.py + weekly_review.py, writes coaching",
            "friday": "build_paid_only.py, builds and publishes",
        },
        "guard": {
            "protected": sorted(guard.all_protected()),
        },
    }, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="the weekly cycle")
    ap.add_argument("stage", choices=["monday", "wednesday", "friday",
                                      "close-ballot", "emergency", "status"])
    ap.add_argument("script", nargs="?", default="",
                    help="for the emergency stage: the script to repair with")
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    if args.stage == "status":
        return status()

    if args.stage == "emergency":
        if not args.script:
            print("[cycle] emergency needs a script to run")
            return 1
        return emergency()

    rc = budget.check(args.stage, COSTS[args.stage])
    if rc != 0:
        print(f"[cycle] {args.stage} skipped: no budget left this month")
        return rc

    return {"monday": monday, "wednesday": wednesday,
            "friday": friday, "close-ballot": close_ballot}[args.stage]()


if __name__ == "__main__":
    raise SystemExit(main())