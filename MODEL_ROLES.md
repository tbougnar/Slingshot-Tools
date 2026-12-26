# Model roles

`providers.py` is the only place that decides which model may do which job.
Callers pass a role; they do not get to choose an arbitrary model id.

**Current order:** **Free Claude Code** (`fcc`, the local AI gateway on this PC,
`127.0.0.1:8082` only) is the primary text backend. Its server (`fcc-server`)
holds the free provider keys in `~/.fcc/.env` (Gemini, Groq, Mistral,
OpenRouter) and its Admin UI picks the model and the fallback list. The same
server powers `fcc-pi`. The dashboard, app maker and role calls reach it
through `fcc_cli.py` (`providers.assistant_*`, `providers.fcc_chat`). No API
key is needed in the dashboard or in `slingshot_tools/.env`.

If Free Claude Code is not installed, the next lane is Cloudflare Workers AI
(free allocation) as the handoff; then the older OpenRouter models as the last
handoff lane. Cloudflare Workers AI also
owns the vision roles because the FCC text route has no vision model. No key is
ever printed or written into a tracked file.

| Role | Primary (Free Claude Code) | Secondary (Cloudflare) | Last lane (OpenRouter) | Purpose |
|---|---|---|---|---|
| `builder` | FCC default model | `@cf/qwen/qwen2.5-coder-32b-instruct` | `qwen/qwen3-coder` | Writes and remakes apps. |
| `updater` | FCC default model | GPT-OSS-20B, Gemma 4 26B, Mistral Small 3.1 | Ernie, Nemotron ×2, Ling | Writes update wording and trailer lines only. |
| `debug` | FCC default model | Llama 3.3 70B, Qwen 3.8 27B, GPT-OSS-120B, GLM-4.7-Flash, Llama 3.2 3B | Remaining OpenRouter free models | Diagnoses and patches. Never writes a new app or an update. |
| `chat` | FCC default model | The same Cloudflare text models | The same OpenRouter chat models | Ordinary copy and text jobs. |
| `vision` | — (text only) | Llama 4 Scout, Mistral Small 3.1 | OpenRouter vision models | Design-gate screenshot review. |

`providers.assistant_model()` reports the model that the FCC server is using
right now (from `GET http://127.0.0.1:8082/`). `FCC_MODEL` can pin a different
FCC id for the `chat` role. `SLINGSHOT_NO_FCC=1` turns the FCC lane off (used
by the selftests).

## Start and configure Free Claude Code

- Start the server: `fcc-server` (or open the Owners Monitor; it starts the
  server hidden when it is not running).
- Start the terminal client: `~/Downloads/free_claude_code-6.20.1/.venv/bin/fcc-pi`.
- Admin UI: <http://127.0.0.1:8082/admin> (providers, keys, model, fallbacks).
- The server accepts local connections only and listens on `127.0.0.1:8082`.
- OpenAI-compatible route: `POST http://127.0.0.1:8082/v1/chat/completions`.
  Proxy auth is off by default.

## Why Cloudflare is still present

Cloudflare Workers AI is the fallback for text and the only vision lane. It
also powers the video narration: `shorts_voice.py` and `update_trailer_voice.py`
use Workers AI TTS (`@cf/deepgram/aura-1` by default, 10,000 free neurons per
day on the Workers Free plan) before ElevenLabs and Edge TTS. Cloudflare's
third-party text-to-video models (Seedance, Pixverse, etc.) need AI Gateway
credits loaded, so the free pipeline renders frames locally with Pillow/ffmpeg
and uses Cloudflare for script text and voice.

For AI video clips:
- **Bing Video Creator Standard**: 10 free Fast videos per day, then unlimited
  Standard videos at no cost (slower queue). It makes 8-second vertical clips
  with audio and needs a personal Microsoft account. It has no official API,
  so use it manually; its terms describe it as entertainment use and attach
  C2PA content credentials.
- **Google Flow**: best free quality, 50 free credits per day (about five
  Veo 3.1 Lite clips or 16 seconds of Omni Flash), not unlimited.
- **Wan 2.2 local** (Apache 2.0): truly unlimited and commercial-use allowed,
  but needs a strong NVIDIA GPU. This PC has Intel HD Graphics 620 and 12 GB
  RAM, so local generation is not practical here.
- **Pollinations / Cloudflare video**: not free and unlimited; they need a
  positive balance or paid credits.

## Secrets

Only the fallback lanes use GitHub Actions secrets:

```bash
gh secret set CLOUDFLARE_API_TOKEN --repo tbougnar/Slingshot-Tools
gh variable set CLOUDFLARE_ACCOUNT_ID --body <account-id> --repo tbougnar/Slingshot-Tools
```

Keep `OPENROUTER_API_KEY` as the last fallback, not as the primary. Groq is
never selected as a pipeline lane by `providers.py`. The FCC keys stay in
`~/.fcc/.env`, managed by the FCC Admin UI; never copy them into a tracked
file.

## Rebuilding the sold apps

```bash
gh workflow run remake-paid.yml -f slug=all
```

`make_app.py --remake` rebuilds each published paid app with the primary
developer, keeps the sale price and itch.io URL, runs QA, builds the real
Windows installer, and uploads the private builds as a workflow artifact. It
never copies a paid build into the public `site/` folder.

Run the guards locally:

```bash
python backend_selftest.py
python role_split_selftest.py
```
