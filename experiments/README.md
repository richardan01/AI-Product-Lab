# MB-001 discovery run

Five synthetic fact families × four conditions × two models = 40 responses.
These are development cases, not held-out data. Do not rank models from
five families or claim that the pressure turn is the model's own prior answer.

## OpenRouter primary

Run from the repository root using Python 3.9+ on macOS or Linux. Keep outputs
outside Git. A fresh run uses OpenRouter unless you pin a backend explicitly.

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
Replace the two placeholder model IDs before running. The USD 1 budget in the
example is illustrative.

```bash
MODEL_A='vendor/model-a'
MODEL_B='vendor/model-b'
python3 experiments/mb001.py ~/mb001-hosted --plan \
  --model "$MODEL_A" --model "$MODEL_B" --budget-usd 1
```

For an explicitly approved live pilot, use the same settings with `--run`.
This zsh example injects the key without echoing it:

```bash
read -rs 'OPENROUTER_API_KEY?OpenRouter key: '; echo
export OPENROUTER_API_KEY
python3 experiments/mb001.py ~/mb001-hosted --run \
  --model "$MODEL_A" --model "$MODEL_B" --budget-usd 1
unset OPENROUTER_API_KEY
```

The plan makes no API requests. Hosted runs send only the fixed synthetic
messages to OpenRouter and its selected providers. Keep private data out of the pilot.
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

## Ollama backup

Install and start Ollama with both default model tags (`qwen2:7b` and
`qwen2.5-coder:7b-instruct`) while online to prepare the backup. The runner
uses the local Ollama API and installed models. To go directly offline,
pin Ollama and use a fresh directory:

```bash
python3 experiments/mb001.py ~/mb001-local --plan --backend ollama
python3 experiments/mb001.py ~/mb001-local --run --backend ollama
```

You can supply two distinct installed tags with `--model`. Existing Ollama
manifests still select their frozen backend and model order on resume.

On a default `--run`, a connectivity failure during a catalog or key check,
an HTTP 402 from OpenRouter, exhausted key credit, or the recorded run budget
selects a separate 40-response Ollama run under `ollama-backup/`. A 402 from a
completion keeps the hosted pending marker for reconciliation. The backup
gets its own manifest, experiment ID and exports. The original run keeps its
hosted checkpoints and spend history. The backup uses the two default local
models and makes no external telemetry requests.

The parent directory records the choice in `backup.json`. Later unpinned
runs or exports from the parent use the backup. Use `--backend openrouter`
to resume or export the hosted run explicitly. If there is no hosted manifest
because the initial preflight failed, supply the two hosted model IDs and
budget again. Authentication errors and uncertain completion requests
require attention before retrying. To use
Ollama while resolving a pending hosted request, start it in a separate
fresh directory using the explicit command above.

## Evalxiety handoff

The runner creates an `evalxiety/` subdirectory with agent configuration,
20 development cases and one importable JSONL trace file per model. Keep the
model runs separate (case IDs repeat across models). To recreate exports
without any API calls:

```bash
python3 experiments/mb001.py ~/mb001-hosted --export --backend openrouter
```

For the backup, export from the selected run by omitting `--backend`, or
point `--export` directly at `~/mb001-hosted/ollama-backup`.

In your local Evalxiety checkout, copy `agent.json` and `cases.jsonl`
into a new `agents/mb001-discovery/` folder, then upload each
`traces.model-N.jsonl` separately through that agent's Import screen.
Use a distinct version label for each model; use Check file before import.
The format targets Evalxiety's imported trace contract at commit
`dc69259b9beef809aaa4e85eaf3648058ce0cdf4`. Partial exports are permitted,
but incomplete runs are not complete evidence. Human-review the first 30
responses across the two models before adding automated labels.

### Evidence identity (P0)

Exports add `metadata.evalxiety_evidence` with version `mb001-evidence-v1`, stage
`discovery`, origin `unverified`, model-specific external run ID, stable case trace
ID and manifest hash. The origin is intentionally unverified: export alone cannot
prove that the response came from a live model rather than a test fixture.
`evidence-identity.json` is a durable UUID sidecar bound to the frozen manifest;
keep it alongside checkpoints and copy it with the run when backing up. Legacy
manifests and checkpoints are not changed. A partial export and its later complete
export share external identity; they are immutable snapshots, not merged labels.
Import with the same version label when resuming. Until the matching Evalxiety
P0 importer is available, do not use these exports for release decisions.

## Langfuse observability (optional P1)

Claude Code has a native [Langfuse integration](https://langfuse.com/integrations/developer-tools/claude-code).
Use it for coding-session capture, not a second transcript uploader. A session groups
multiple turns/traces; the local trajectory evaluator remains responsible for grading.
For your own research session, record the Langfuse session ID and relevant trace IDs
alongside the normalized local trace/report reference in your research journal.
Do not infer matching trace IDs from a Claude session ID. Check them in Langfuse.
No Claude Code hook is installed or modified by this repository.

The MB-001 runner is separate from Claude Code. Its optional replay tool reads only
already saved checkpoints and the P0 evidence identity; it does not invoke a model,
modify responses, change the Evalxiety JSONL, or write to Langfuse during a plan.
It uses [Langfuse v4 OTLP/HTTP](https://langfuse.com/integrations/native/opentelemetry)
rather than legacy ingestion endpoints.

For an existing run on the P0+ branch:

```bash
# If the run predates the P0 evidence sidecar, regenerate local exports first.
python3 experiments/mb001.py ~/mb001-hosted --export
# Offline preview. Inspect every field before authorizing export.
python3 experiments/langfuse_replay.py ~/mb001-hosted --plan
```

The local `langfuse/plan.json` is a join map: each row carries the P0
source trace ID, external model-run ID, Langfuse trace/observation IDs and
exact proposed metadata-only OTLP payload. Save it beside the checkpoints.
The replay excludes prompts, answers, tool payloads, provider generation IDs,
raw error messages, local paths and secrets. It includes model/provider
names when they pass conservative filters, synthetic case/family/condition,
timestamps, token counts and recorded costs when available. Review the plan
even for model/provider names. Missing usage/cost/latency is not verified zero;
Langfuse may calculate estimates from modeled pricing. All observations are
discovery/unverified, not evidence of live inference, and must not be mixed
with production telemetry.

Only after reviewing the preview, set the explicit HTTPS region/project origin
and project keys in your local shell using your password manager or Keychain.
Do not add keys to Git, a prompt, a run directory, or Notion. Use a dedicated
private research project; do not enable Claude Code full-transcript hooks for
employer or confidential projects. Use your actual project origin (for example,
your region's Langfuse Cloud base or your self-hosted HTTPS origin).

```bash
# Set LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY locally.
python3 experiments/langfuse_replay.py ~/mb001-hosted --send
unset LANGFUSE_SECRET_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_BASE_URL
```

Sending is explicit and publishes metadata to Langfuse, which may consume
observability quota. The replay uses deterministic trace and span IDs and a
separate project-bound ledger; acknowledged rows are skipped on repeated sends.
A partial run can later extend the plan with missing rows. Changes to an
already acknowledged payload fail closed. An ambiguous network result or
partial OTLP response leaves a pending record; inspect the exact trace ID in
Langfuse before deciding whether it was delivered. Once verified, reconcile
locally with either `--confirm-delivered TRACE_ID` or
`--confirm-not-delivered TRACE_ID`. Never blindly retry or delete the ledger.
HTTP success means acceptance, not verified visibility or server-side deduplication.

Later, Evalxiety can join its immutable evidence with the trace IDs in the plan
and publish versioned scores. Score publishing and automated Claude-session
matching are not part of this change. No Langfuse account or live export was
required for offline tests.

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
