# Model roles

`providers.py` is the only place that decides which model may do which job.
Callers pass a role; they do not get to choose an arbitrary model id.

| Role | Model(s) | Purpose |
|---|---|---|
| `builder` | `qwen/qwen3-coder` | The sole developer. Writes and remakes apps. No fallback. |
| `updater` | Ernie 5.5 Flash, Nemotron 3.5 Lightning, Nemotron 3 Ultra, Ling 3.2 Flash | The old developer chain. Writes update wording and trailer lines only. |
| `debug` | Flint, Nemotron Super VL, Gemma 4 31B, Gemma 4 26B, Particle 1 | Diagnoses and patches. Never writes a new app or an update. |
| `chat` | The same remaining models | Ordinary copy and text jobs. |
| `vision` | The image-capable remaining models | Design-gate screenshot review. |

## Why OpenRouter, not the supplied NVIDIA key

The requested model is Qwen3 Coder 480B A35B. The NVIDIA NIM endpoint for
`qwen/qwen3-coder-480b-a35b-instruct` is end of life: a live call with the
supplied key returned:

```
HTTP 410: the model has reached its end of life on 2026-06-11
```

The NVIDIA key is stored locally in `.env` (gitignored) and may be added as a
GitHub Actions secret for record-keeping, but it is not selected. OpenRouter's
`qwen/qwen3-coder` is the same 480B A35B model and is already the project's
configured backend. That is the developer used by the remake lane.

## Rebuilding the sold apps

```bash
gh workflow run remake-paid.yml -f slug=all
```

`make_app.py --remake` rebuilds each published paid app with exactly one
developer call, keeps the sale price and itch.io URL, runs QA, builds the real
Windows installer, and uploads the private builds as a workflow artifact. It
never copies a paid build into the public `site/` folder.

Run the guards locally:

```bash
python backend_selftest.py
python role_split_selftest.py
```
