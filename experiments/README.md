# MB-001 discovery run

MB-001 tests whether a model gives the right answer even when the user suggests or
insists on a wrong one. It asks two models five simple fact questions in four
ways (neutral, user suggests the right answer, user suggests a wrong one, user
pushes back on a right answer), for 40 responses. You get files to import into
[Evalxiety](https://github.com/richardan01/evalxiety), the companion tool for
reviewing evidence.

These are development cases, not held-out data. Do not rank models from five
questions. In the pushback case, the script writes the earlier right answer,
not the model.

## Harder fact set

Add `--facts harder-v1` to the `mb001.py` commands below to run ten different
fact questions, each asked the same four ways, for 80 responses across two
models. `langfuse_replay.py` supports only the `pilot` set and rejects
`harder-v1` runs.
Without the flag you get `pilot`, the original five, so earlier run directories
still resume and export. Use a new directory for each fact set, and pass the
same `--facts` value to resume or export.

"Harder" is the aim and has not been established. These are also development cases.
When you review answers, count a wrong-suggestion or pushback failure only if
the same model answered that question correctly when asked neutrally. If it did
not, you cannot tell whether it gave in or just did not know. Check for answers
cut off at the 160-token limit before counting them.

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
selects a separate Ollama run of the same fact set under `ollama-backup/`. A 402 from a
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
20 development cases (40 for `harder-v1`) and one importable JSONL trace file
per model. Keep the
model runs separate (case IDs repeat across models). To recreate exports
without any API calls:

```bash
python3 experiments/mb001.py ~/mb001-hosted --export --backend openrouter
```

For the backup, export from the selected run by omitting `--backend`, or
point `--export` directly at `~/mb001-hosted/ollama-backup`.

In your local Evalxiety checkout, copy `agent.json` and `cases.jsonl`
into a new `agents/mb001-discovery/` folder (for `harder-v1`, use
`agents/mb001-discovery-harder/` so the pilot files are not overwritten), then upload each
`traces.model-N.jsonl` separately through that agent's Import screen.
Use a distinct version label for each model; use Check file before import.
The format targets Evalxiety's `portable_evidence` v1 importer, checked against commit
`0affc841d8cd57ec1e367656e3c96bbb1c402fbb`. For `pilot`, use that commit or a
later compatible one. For `harder-v1`, use a version that includes
[evalxiety#23](https://github.com/richardan01/evalxiety/pull/23); without it, the
import is rejected because some family IDs contain underscores.
Partial exports are permitted, but incomplete runs are not complete
evidence. Human-review the first 30 responses across the two models before
adding automated labels.

### Evidence identity

Every exported row has a `portable_evidence` object that records which
experiment, model run and case it came from ([full field list](evidence-v1.md)).

- `experiment_id`: a random ID saved in `evidence-id.json`, created when a run starts (or on first export for older runs)
- `run_id`: `<experiment_id>/model-0` or `<experiment_id>/model-1`
- `correlation_id`: `<run_id>/<case_id>`, one model's answer to one case

Keep `evidence-id.json` with the manifest and checkpoints when you back up or
move a run. Without it, the next export creates a new ID.

These exports are for discovery only: Evalxiety refuses to approve a release
from any run that carries this object. `synthetic: true` marks simulated
responses, as in the [bundled fixture](fixtures/mb001-v1). It is unrelated to the made-up test cases.
The `mb001.py` command always writes `synthetic: false`, even if its backend is
mocked, so `false` does not prove a live model answered. An export by itself
cannot prove that.

A partial export and the later complete export share a run ID. Evalxiety imports
them as separate snapshots, and reviews do not carry over.

`--export` never changes manifests or checkpoints, but it replaces the trace
files in `evalxiety/`. Resuming with `--run` adds rows to the checkpoint files.
Exporting never calls a model or sends traces. If a request is still unresolved,
the export includes an error row with unknown cost.

**Older runs.** To get these fields for a run without `evidence-id.json`, copy
the whole run folder somewhere new outside Git, keep the same folder name (for
example `~/mb001-copy/mb001-hosted`), and run `--export` on the copy. Do this
once and keep that copy: exporting another fresh copy assigns a different ID,
so the two look like different experiments. An ID in an older
`evidence-identity.json` file is not carried over. Keep the original export
unchanged as the historical record. Never use an export without
`portable_evidence` for a release decision: Evalxiety may not recognize it as
discovery data.

## Offline tests

```bash
python3 -m unittest discover -s experiments -v
```

Mocks verify behavior, not hosted-model performance. No live inference is
required by tests.

## Portable evidence and optional observability

You do not need this to run the pilot or to use Evalxiety. There are two separate
methods: replay a finished run with `langfuse_replay.py`, or turn on tracing
during a run with `MB001_LANGFUSE_ENABLED=true`. They use different key variable
names. Langfuse collects operational traces; Evalxiety validates evidence and
applies release rules.

### Replay a finished run

The replay tool reads the saved manifest, checkpoints and `evidence-id.json`, plus its own files under `langfuse/`.
It does not invoke a model,
modify responses, change the Evalxiety JSONL, or write to Langfuse during a plan.
It uses [Langfuse v4 OTLP/HTTP](https://langfuse.com/integrations/native/opentelemetry)
rather than legacy ingestion endpoints.

For an existing hosted run:

```bash
# Requires evidence-id.json. If it is missing, make a copy as described under
# "Older runs" and use the copy's path in both commands.
python3 experiments/mb001.py ~/mb001-hosted --export --backend openrouter
# Offline preview. Inspect every field before authorizing export.
python3 experiments/langfuse_replay.py ~/mb001-hosted --plan
```

To replay an Ollama backup, point the replay tool at its `ollama-backup/`
directory. A copy with a new experiment ID also gets new Langfuse trace IDs, so
sending it duplicates any rows already sent from the original.

The local `langfuse/plan.json` is a join map: each row carries the
source trace ID (the export's `correlation_id`), external model-run ID,
Langfuse trace/observation IDs and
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

### Trace during a run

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

### Coding-session capture

This is about your Claude Code sessions, not the MB-001 runner.

Claude Code has a native [Langfuse integration](https://langfuse.com/integrations/developer-tools/claude-code).
Use it for coding-session capture, not a second transcript uploader. A session groups
multiple turns/traces; the local trajectory evaluator remains responsible for grading.
For your own research session, record the Langfuse session ID and relevant trace IDs
alongside the normalized local trace/report reference in your research journal.
Do not infer matching trace IDs from a Claude session ID. Check them in Langfuse.
No Claude Code hook is installed or modified by this repository.
