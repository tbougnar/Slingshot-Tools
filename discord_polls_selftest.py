"""A ballot is posted once, in #polls, and Friday does not open another.

The Monday job used to call the ballot script twice, had three crons, and ran
from a fresh checkout where data/polls.json is deliberately absent. Every run
therefore posted another vote message. These checks use only in-memory stubs,
so no test can reach the real Discord server.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import discord_polls as dpoll  # noqa: E402
import discord_post as dpost  # noqa: E402

fails: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, detail)
    if not ok:
        fails.append(label)


def marker_message(pid: str = "2026-11-28") -> dict:
    return {"id": "123", "content": dpoll.ballot_marker(pid), "embeds": []}


# 1. A ballot already visible in #polls stops a fresh runner posting again.
posts: list[tuple[str, dict]] = []
created: list[str] = []
store: dict = {}


def fake_polls() -> dict:
    return store


def fake_create(pid: str, question: str, options, **kw):
    created.append(pid)
    store[pid] = {"id": pid, "question": question,
                  "options": [{"label": o} for o in options]}


def fake_post(channel: str, payload: dict, webhook: str = "") -> bool:
    posts.append((channel, payload))
    return True


with patch.object(dpoll.dd, "open_poll", lambda: None), \
     patch.object(dpoll.dd, "polls", fake_polls), \
     patch.object(dpoll.dd, "_save_polls", lambda d: None), \
     patch.object(dpoll.dd, "create_poll", fake_create), \
     patch.object(dpoll.dp, "messages", lambda c, n=100: [marker_message()]), \
     patch.object(dpoll.dp, "post", fake_post), \
     patch.object(dpoll, "candidates", lambda limit=5: [("one-a", "a"),
                                                         ("two-b", "b")]):
    got = dpoll.open_ballot()

check("a ballot already in #polls is reused", got is None)
check("no second ballot is created", not created, str(created))
check("no second vote message is posted", not posts, str(posts))

# 2. With an empty channel exactly one ballot goes to #polls.
posts.clear()
created.clear()
store.clear()
with patch.object(dpoll.dd, "open_poll", lambda: None), \
     patch.object(dpoll.dd, "polls", fake_polls), \
     patch.object(dpoll.dd, "_save_polls", lambda d: None), \
     patch.object(dpoll.dd, "create_poll", fake_create), \
     patch.object(dpoll.dp, "messages", lambda c, n=100: []), \
     patch.object(dpoll.dp, "post", fake_post), \
     patch.object(dpoll.dp, "find_message", lambda c, needle="": "999"), \
     patch.object(dpoll, "candidates", lambda limit=5: [("one-a", "a"),
                                                         ("two-b", "b")]):
    got = dpoll.open_ballot()

check("an empty channel gets a ballot", bool(got), str(got))
check("the ballot is posted exactly once", len(posts) == 1, str(len(posts)))
check("the ballot goes to #polls", bool(posts) and posts[0][0] == "polls",
      posts[0][0] if posts else "no post")
check("the ballot carries its hidden marker",
      bool(posts) and dpoll.ballot_marker(created[0]) in
      json.dumps(posts[0][1]) if created and posts else False)

# 3. --force closes the ballot without opening another one.
opened: list[bool] = []
closed: list[bool] = []
with patch.object(sys, "argv", ["discord_polls.py", "--force"]), \
     patch.object(dpoll, "close_ballot", lambda force=False, pid="": closed.append(force) or {"winner": "one"}), \
     patch.object(dpoll, "open_ballot", lambda force=False: opened.append(force)):
    dpoll.main()

check("Friday closes the ballot", closed == [True], str(closed))
check("Friday does not open another ballot", not opened, str(opened))

# 4. The shared router refuses channels the bot does not own.
with patch.object(dpost, "post_webhook", lambda url, payload: True), \
     patch.object(dpost, "post_channel", lambda name, payload: True):
    refused = dpost.post("owner-room", {"embeds": []})

check("the private owner room is never posted to", refused is False)
check("the router has an explicit channel allowlist",
      "polls" in dpost.POST_CHANNELS
      and "owner-room" not in dpost.POST_CHANNELS)

print()
print(f"{len(fails)} failure(s): " + (", ".join(fails) if fails else "none"))
raise SystemExit(1 if fails else 0)
