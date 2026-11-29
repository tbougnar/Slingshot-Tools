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
Google Drive folder owned by a service account. `site/update.json` contains
only a short-lived signed link:

```
app -> https://<worker>/?slug=...&token=... -> HMAC check -> Drive -> EXE
```

The Worker in `update_worker/worker.js` checks the token against
`LICENSE_SECRET`, confirms it names this app and has not expired, then streams
the file from Drive. Old versions are deleted after two releases, which keeps
the free 15 GB quota from filling up. A token is scoped to one release; it is
not a per-buyer licence check. A buyer-specific licence would require the store
to give the app a licence key, which itch.io and Payhip do not currently do.

No captcha, bot check or Cloudflare protection is bypassed anywhere.

## Secrets the Wednesday lane needs

Add these as GitHub **secrets**, never as files in the repo:

| Name | What it is |
| --- | --- |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | The full service account JSON for a Google Cloud project with Drive enabled |
| `LICENSE_SECRET` | The existing HMAC secret already used for licence keys; the Worker uses the same value |
| `CLOUDFLARE_API_TOKEN` | Existing token, with Workers Script permissions if the Worker should be deployed by Actions |

Add these as GitHub **variables**:

| Name | What it is |
| --- | --- |
| `GOOGLE_DRIVE_FOLDER_ID` | The private folder shared with the service account's `client_email` |
| `SLINGSHOT_UPDATE_ENDPOINT` | The deployed Worker URL, e.g. `https://slingshot-updates.<account>.workers.dev` |

Share the folder with the service account email as **Editor**. Do not make it
public and do not turn on “anyone with the link”.

Deploy the Worker once with:

```powershell
python deploy_update_worker.py
```

It installs `LICENSE_SECRET` and `GOOGLE_SERVICE_ACCOUNT_JSON` into the Worker
through stdin, so they never appear in a command line or a log.

## Wednesday

`wednesday-review.yml` now runs every Wednesday at 09:00 UTC and can also be
dispatched by hand. It:

1. asks the free Cloudflare updater role for one useful feature per app
2. asks for a patch / minor / major level and rebuilds with that version
3. uploads the installer to its existing itch.io project
4. uploads it to private Drive, signs the link and writes `site/update.json`
5. commits only `site/apps.json`, `data/update_state.json` and `site/update.json`

`SLINGSHOT_NO_SECONDARY=1` is set on every scheduled builder. If Cloudflare is
unavailable, the lane stops; it does not spend OpenRouter credit.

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

Without the Drive secrets the lane builds and uploads to itch.io but refuses
to announce an update, because a store page is not a direct installer.
