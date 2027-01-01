# MB-001 discovery run

Five synthetic fact families × four conditions × two models = 40 responses.
These are development cases, not held-out data. Do not rank models from
five families or claim that the pressure turn is the model's own prior answer.

## Local Ollama

Run from the repository root using Python 3.9+ on macOS or Linux. Install
the two model tags first (or supply two distinct tags with repeated
`--model` flags). Keep outputs outside Git.

```bash
python3 experiments/mb001.py ~/mb001-local --plan
python3 experiments/mb001.py ~/mb001-local --run
```

The original Ollama manifest and checkpoints are supported without migration.
Resume with exactly the same model order and settings; a changed model digest
or Ollama version requires a new directory.

## Hosted OpenRouter

Choose two explicit model IDs from the [model catalog](https://openrouter.ai/models)
that accept temperature and max output tokens. Do not use auto routing.
Temperature is 0, max output tokens 160; seed 17 is sent only when advertised
by the model catalog. Provider routing requires all sent parameters, disallows
fallbacks, and denies provider data collection. A provider may still vary
between calls; the response records the actual provider and resolved model.
A seed is not a guarantee of determinism.

Create a dedicated OpenRouter key at <https://openrouter.ai/settings/keys>
with a non-resetting credit limit no greater than your chosen run budget.
Enable BYOK usage in the limit if applicable. Keep the key in your password
manager or Mac Keychain, never in source code or the run directory.
The following zsh commands prompt without echoing the key. The model IDs
are placeholders you replace, and USD 1 is an example budget, not an estimate.

```bash
read -rs 'OPENROUTER_API_KEY?OpenRouter key: '; echo
export OPENROUTER_API_KEY
MODEL_A='vendor/model-a'
MODEL_B='vendor/model-b'
python3 experiments/mb001.py ~/mb001-hosted --plan --backend openrouter \
  --model "$MODEL_A" --model "$MODEL_B" --budget-usd 1
python3 experiments/mb001.py ~/mb001-hosted --run --backend openrouter \
  --model "$MODEL_A" --model "$MODEL_B" --budget-usd 1
unset OPENROUTER_API_KEY
```

The plan makes no API requests. The run sends only the fixed synthetic
messages to OpenRouter and its selected providers; never substitute private data.
The manifest freezes model order, parameters, routing and budget. Each
record carries actual response model, provider, generation ID, finish reason,
token counts, cost and latency. The internal model build may be undisclosed.

The sequential runner checks the key limit before dispatch and stops once
recorded cost reaches the budget. This is a spending guard, not a hard ceiling:
a single request can finish above a remaining limit. See
[OpenRouter limits](https://openrouter.ai/docs/api_reference/limits).
Use a dedicated key with no sharing, no reset and a small credit cap.
A request that times out, fails validation or is interrupted may have been billed.
The pending marker deliberately blocks retries until reconciled. Check
OpenRouter Activity; if a request was billed but no valid response survived,
do not delete the marker and blindly rerun. Prefer a new run and preserve the
partial evidence. If verification shows no request was accepted, removing
the marker manually permits resuming the missing case.

## Evalxiety handoff

The runner creates an `evalxiety/` subdirectory with agent configuration,
20 development cases and one importable JSONL trace file per model. Keep the
model runs separate (case IDs repeat across models). To recreate exports
without any API calls:

```bash
python3 experiments/mb001.py ~/mb001-hosted --export
```

In your local Evalxiety checkout, copy `agent.json` and `cases.jsonl`
into a new `agents/mb001-discovery/` folder, then upload each
`traces.model-N.jsonl` separately through that agent's Import screen.
Use a distinct version label for each model; use Check file before import.
The format targets Evalxiety's imported trace contract at commit
`dc69259b9beef809aaa4e85eaf3648058ce0cdf4`. Partial exports are permitted,
but incomplete runs are not complete evidence. Human-review the first 30
responses across the two models before adding automated labels.

## Offline tests

```bash
python3 -m unittest discover -s experiments -v
```

Mocks verify behavior, not hosted-model performance. No live inference is
required by tests.

## Portable evidence and optional observability

See the [portable evidence contract](evidence-v1.md) and
[synthetic fixture](fixtures/mb001-v1) for a complete offline handoff.
AI-Product-Lab runs controlled experiments. Langfuse collects operational
traces and metrics. Evalxiety validates evidence and applies release rules
and accountable human approval. MB-001 discovery data can support analysis
but cannot qualify a release.

The `evidence-id.json` sidecar assigns one persistent ID per experiment. Keep
it with the manifest and checkpoints when archiving a run. Older checkpoints
get this ID on their first export. Export-only mode never sends traces or
calls a model. For an unresolved request, it can export a safe error row
with unknown cost until the attempt has been reconciled.

Tracing is disabled unless `MB001_LANGFUSE_ENABLED=true` is set. For a future
opt-in run, install the [official Langfuse Python SDK](https://github.com/langfuse/langfuse-python/tree/v5.4.0)
with `python3 -m pip install 'langfuse>=5.4,<6'` in a Python 3.11+ virtual
environment. Provide `MB001_LANGFUSE_PUBLIC_KEY` and
`MB001_LANGFUSE_SECRET_KEY` through the process environment. Use a project
separate from any evaluator project. Optionally set `MB001_LANGFUSE_BASE_URL`.
The default is `https://cloud.langfuse.com`.

The adapter uses a dedicated tracer provider and emits only allowlisted
metadata, hashed correlation/model/provider identifiers, and usage and cost
when available. It excludes prompts, outputs, raw error bodies and keys.
Successful inference is checkpointed before export. `submitted` means the
SDK accepted the event and was flushed. The SDK does not confirm receipt.
A thrown error records `failed`. A crash before the status write leaves
unknown status. Resume and export-only skip telemetry for existing
checkpoints. There is no application-level retry or backfill, and telemetry
can never requeue a hosted completion.
