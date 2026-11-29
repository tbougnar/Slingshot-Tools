# Model roles

`providers.py` is the only place that decides which model may do which job.
Callers pass a role; they do not get to choose an arbitrary model id.

Cloudflare Workers AI is the primary backend. The older OpenRouter models are
**kept as the secondary lane**: when a Cloudflare model is deprecated, blocked
on the free plan, or hits a daily/neuron limit, the next candidate receives a
short handoff containing the catalog diff, private build snippets and build-log
tail. It continues that work instead of starting the job over. No key is ever
printed or written into a tracked file.

| Role | Primary model | Secondary model(s) | Purpose |
|---|---|---|---|
| `builder` | `@cf/qwen/qwen2.5-coder-32b-instruct` | OpenRouter `qwen/qwen3-coder` | Writes and remakes apps. |
| `updater` | `@cf/openai/gpt-oss-20b`, Gemma 4 26B, Mistral Small 3.1 | Ernie, Nemotron ×2, Ling | Writes update wording and trailer lines only. |
| `debug` | Llama 3.3 70B, Qwen 3.8 27B, GPT-OSS-120B, GLM-4.7-Flash, Llama 3.2 3B | The remaining OpenRouter free models | Diagnoses and patches. Never writes a new app or an update. |
| `chat` | The same lightweight Cloudflare models | The same OpenRouter chat models | Ordinary copy and text jobs. |
| `vision` | Llama 4 Scout, Mistral Small 3.1 | OpenRouter vision models | Design-gate screenshot review. |

## Live-check result (2026-11-29)

The supplied account was probed with one tiny completion per model. These
Cloudflare ids **work**: Qwen2.5-Coder 32B, GPT-OSS-120B/20B, Gemma 4 26B,
Llama 3.3 70B Fast, Llama 4 Scout, Llama 3.2 3B, Qwen 3.8 27B, Mistral Small
3.1, GLM-4.7-Flash and Moondream 3.1 (vision only).

These were **not usable** on this free-plan account and are not wired in:

- `@cf/qwen/qwen3-30b-a3b-fp8`, DeepSeek R1 Distill 32B, QwQ 32B — deprecated
- `@cf/deepseek-ai/deepseek-v4.1-flash-1017`, GLM-5.3 — paid-plan only
- `@cf/meta/llama-3.1-8b-instruct-fp8`, `@cf/google/gemma-4-31b-it` — deprecated/not allowed

Qwen2.5-Coder 32B was chosen as the developer because it is the only live
coding-specialised model on this account and it followed the exact HTML/localStorage
instruction cleanly. GPT-OSS-120B also followed it, but Qwen is the faster and
cheaper code model. GPT-OSS-20B is the update maker: quick, coherent, and it
does not spend the whole reply on reasoning.

## Why OpenRouter is still present

It is not the primary builder any more, but deleting it would delete the
fallback. The secondary models were also taught what the previous model did
through `providers.handoff_brief()`. The paid OpenRouter builder is only
reached after Cloudflare's own chain is spent, so no paid credit is used while
Cloudflare still has capacity. Groq is never selected.

## Secrets

Set these in GitHub Actions:

```bash
gh secret set CLOUDFLARE_API_TOKEN --repo tbougnar/Slingshot-Tools
gh variable set CLOUDFLARE_ACCOUNT_ID --body <account-id> --repo tbougnar/Slingshot-Tools
```

The account id is not secret; the token is. If the token was pasted into a
chat, rotate it in the Cloudflare dashboard before relying on it. Keep
`OPENROUTER_API_KEY` as the secondary lane, not as the primary.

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
