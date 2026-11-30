# Paid app updates

The four paid apps stay offline. They never call a network from their HTML.
The native launcher checks a public manifest when the app starts, and the app's
Settings window can check again on demand.

## What the customer sees

- A compact top bar with the local Slingshot logo, the app's brand name, its
  version and a **Settings** button.
- If a newer version is published, a dark-red **Update available** button sits
  under the top bar. Its text is white in dark mode and dark in light mode.
- The button opens the release notes. **Download & restart** downloads the
  real installer, closes the app, runs the installer silently, and relaunches
  the app. Old downloaded installers are pruned so `%TEMP%` does not grow.
- Settings groups the app's real controls into **Personalisation**, **Data**,
  **About app** and **Updates**. The groups are chosen by the free Cloudflare
  updater role at build time, with fixed rules as the fallback. **Check for
  updates** is always in the Updates group.
- A fresh install starts at **1.0.0**. A fix adds `0.0.1`, a visible feature or
  theme adds `0.1.0`, and a rebuilt interface adds `1.0.0`.

## Where the installer lives

The EXE is **not** published on the open web. It is uploaded to a private
Cloudflare Workers KV namespace. `site/update.json` contains only a short-lived
signed link:

```
app -> https://<worker>/?slug=...&token=... -> HMAC check -> Workers KV -> EXE
```

The Worker in `update_worker/worker.js` checks the token against
`LICENSE_SECRET`, confirms it names this app and has not expired, then streams
the KV object. The object key is part of the signed token, so a token cannot be
edited to fetch another app's installer. Old versions are deleted after two
releases, which keeps the free KV namespace small. A token is scoped to one
release; it is not a per-buyer licence check. A buyer-specific licence would
require the store to give the app a licence key, which itch.io and Payhip do not
currently do.

Workers KV was chosen because Google now refuses `drive.file` uploads from
service accounts with no storage quota of their own. No OAuth delegation, no
credit card and no public folder share is involved.

No captcha, bot check or Cloudflare protection is bypassed anywhere.

## Secrets the Wednesday lane needs

Add these as GitHub **secrets**, never as files in the repo:

| Name | What it is |
| --- | --- |
| `LICENSE_SECRET` | The HMAC secret already used for licence keys; the Worker uses the same value |
| `CLOUDFLARE_API_TOKEN` | Existing token, with **Workers Scripts:Edit** and **Workers KV Storage:Edit** |
| `CLOUDFLARE_ACCOUNT_ID` | The Cloudflare account that owns the Worker and the KV namespace (a repository variable is fine) |

Add this as a GitHub **variable**:

| Name | What it is |
| --- | --- |
| `SLINGSHOT_UPDATE_ENDPOINT` | The deployed Worker URL, e.g. `https://slingshot-updates.<account>.workers.dev` |

The token needs `Workers KV Storage:Edit` only on the machine that creates the
namespace or uploads a release. The deployed Worker reads the namespace through
its binding; it never needs an API token.

Deploy the Worker once with:

```powershell
python deploy_update_worker.py
```

It finds or creates the private KV namespace `slingshot-updates`, fills the id
into a temporary wrangler config, installs `LICENSE_SECRET` through stdin, and
deletes the temporary config. It then proves the deployment by asking the live
Worker for a forged token and expecting HTTP `403`.

## Wednesday

`wednesday-review.yml` now runs every Wednesday at 09:00 UTC and can also be
dispatched by hand. It:

1. asks the free Cloudflare updater role for one useful feature per app
2. asks for a patch / minor / major level and rebuilds with that version
3. uploads the installer to its existing itch.io project
4. uploads it to private Workers KV, signs the link and writes `site/update.json`
5. commits only `site/apps.json`, `data/update_state.json` and `site/update.json`

`SLINGSHOT_NO_SECONDARY=1` is set on every scheduled builder. If Cloudflare is
unavailable, the lane stops; it does not spend OpenRouter credit.

When the free daily model allocation is exhausted, the `--offline` lane
repackages the last hash-pinned verified artifact with the current shell. That
path makes no model call and still produces a real NSIS installer.

A workflow cannot open a customer's app. The update is live the day it is
built, and each installed PC applies it on its next launch when the person
clicks the dark-red button.

## Manual dispatch

```powershell
# all apps, AI-chosen features
python weekly_update.py --dry-run
python weekly_update.py

# one app, fixed plan, no model call
python weekly_update.py --slug file-renamer --offline
```

Without the KV secrets or the update endpoint the lane builds and uploads to
itch.io but refuses to announce an update, because a store page is not a direct
installer.
