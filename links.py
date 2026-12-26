"""One place that knows every URL the brand lives at.

Four surfaces need the same four links, and they drift apart the moment each
one carries its own copy. The website footer, the Discord welcome message, the
YouTube description and the Short's end card all read from here instead, so
adding a channel means editing one list.

The URLs come from the environment with sensible defaults, because the repo is
public and the Discord invite in particular rotates.
"""
from __future__ import annotations

import os

REPO = os.environ.get("GITHUB_REPO", "tbougnar/Slingshot-Tools")
OWNER, NAME = (REPO.split("/", 1) + [""])[:2]

# The order matters: it is the order they appear everywhere.
CHANNELS = [
    {
        "key": "website",
        "label": "Website",
        # the store page is the site; the site links back out
        "url": os.environ.get("SITE_URL", "").strip()
        or "https://tbougnar.github.io/Slingshot-Tools/",
        "icon": "globe",
        "primary": True,
    },
    {
        "key": "itch",
        "label": "itch.io",
        # A brand-level link to the account, which lists one project per app.
        # It used to point at a single project that held every installer: one
        # Purchase block sold all the tools and buyers saw each other's files.
        # Each product's own buy link comes from site/apps.json, never here.
        "url": "https://slingshot-tools.itch.io",
        "icon": "bag",
        "primary": True,
    },
    {
        "key": "youtube",
        "label": "YouTube",
        "url": os.environ.get("YOUTUBE_CHANNEL_URL", "").strip()
        or "https://www.youtube.com/@Slingshot_Tools",
        "icon": "play",
    },
    {
        "key": "discord",
        "label": "Discord",
        # the invite. Discord expires these, so the expiry is watched by
        # check_links.py rather than trusted.
        "url": os.environ.get("DISCORD_INVITE_URL", "").strip()
        or "https://discord.gg/GpYKHRp73z",
        "icon": "chat",
    },
    {
        "key": "github",
        "label": "GitHub",
        "url": f"https://github.com/{OWNER}/{NAME}",
        "icon": "code",
    },
]


def by_key(key: str) -> dict:
    for c in CHANNELS:
        if c["key"] == key:
            return c
    raise KeyError(key)


def url(key: str) -> str:
    return by_key(key)["url"]


def all_links() -> list[dict]:
    return list(CHANNELS)


# Real, white icons downloaded from Simple Icons and Lucide. The old hand-made
# path strings looked like every other generated shape; these are the actual
# brand marks. They are local files, so the page stays offline-friendly and no
# external URL is added to the footer.
ICON_FILES = {
    "globe": "icons/globe.svg",
    "bag": "icons/itch.svg",
    "play": "icons/play.svg",
    "chat": "icons/chat.svg",
    "code": "icons/code.svg",
}


def icon_src(key: str) -> str:
    """The local white SVG for a channel key, never a remote URL."""
    return ICON_FILES.get(key, "")


def footer_html() -> str:
    """The link row for the site, in the order the brand wants them read."""
    out = ['<nav class="site-links" aria-label="Slingshot Tools">']
    for c in CHANNELS:
        src = icon_src(c["icon"])
        prim = ' class="primary"' if c.get("primary") else ""
        icon = (f'<img src="{src}" alt="" width="18" height="18">'
                if src else "")
        out.append(
            f'  <a href="{c["url"]}"{prim} rel="noopener" '
            f'target="_blank" title="{c["label"]}">'
            f'{icon}<span>{c["label"]}</span></a>')
    out.append("</nav>")
    return "\n".join(out)


def css() -> str:
    """Stying for that row, kept beside the markup so they cannot disagree."""
    return """
.site-links {
  display: flex; flex-wrap: wrap; gap: 18px;
  justify-content: center; align-items: center; margin: 28px 0 0;
}
.site-links a {
  display: inline-flex; align-items: center; gap: 7px;
  padding: 4px 0; border-bottom: 1px solid transparent;
  color: inherit; text-decoration: none; color: var(--dim);
  font: 500 13px/1.4 system-ui, sans-serif; letter-spacing: .02em;
  transition: color .18s, border-color .18s;
}
.site-links a:hover { color: var(--fg); border-color: var(--fg); }
.site-links a.primary { color: var(--fg); border-color: var(--line); }
.site-links img { width: 16px; height: 16px; flex: none; display: block; color: currentColor; }
""".strip()


def discord_welcome() -> str:
    """The message posted when someone joins, carrying every link out.

    Discord is where the audience already is, so it is the one surface that
    should name the store, the videos and the code rather than assume people
    found them.
    """
    lines = [
        "Welcome to **Slingshot Tools**.",
        "",
        "Everything we make is here, and everything here links to everything "
        "else:",
        "",
    ]
    for c in CHANNELS:
        lines.append(f"{c['label']}  ->  {c['url']}")
    lines += [
        "",
        "Vote on what gets built next in #polls, and read the weekly notes in "
        "#announcements.",
    ]
    return "\n".join(lines)


def youtube_description(name: str = "", price: str = "",
                       blurb: str = "") -> str:
    """Every link, in the order a viewer wants them after watching.

    Written for a phone screen: short lines, one idea each, and marks that
    survive being skimmed rather than read. The links sit last because they are
    the action, not the pitch.
    """
    head = name or "Slingshot Tools"
    out = [
        f"⚡ {head}",
        "",
    ]
    if blurb:
        # the blurb is written for the catalogue, so it is shortened to one
        # readable line rather than pasted whole
        one = " ".join(blurb.split())
        if len(one) > 150:
            one = one[:147].rsplit(" ", 1)[0] + "..."
        out += [one, ""]
    if price:
        out += [f"💰 {price} — one off, yours forever", ""]
    out += [
        "🔒 What it does:",
        "  • Runs on your own device, nothing sent anywhere",
        "  • Works with no internet connection",
        "  • Export your data whenever you want",
        "",
        "⬇️ Get it:",
    ]
    for c in CHANNELS:
        if c["key"] == "youtube":
            continue
        mark = {"website": "🌐", "itch": "🛍️", "discord": "💬",
                "github": "💻"}.get(c["key"], "🔗")
        out.append(f"  {mark} [{c['label']}]({c['url']})")
    out += ["", "#shorts #productivity #software #privacy"]
    return "\n".join(out)


if __name__ == "__main__":
    for c in CHANNELS:
        print(f"  {c['label']:10} {c['url']}")