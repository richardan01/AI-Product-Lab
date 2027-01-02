# Portable evidence v1

AI-Product-Lab produces one JSONL file per model. Evalxiety consumes the
existing `case_id`, `output` (or `error`), `model_id`, `timestamp`, `latency_ms`
and `cost_usd` fields. The additive top-level `portable_evidence` object is
required on every row of a v1 file. A file with no envelopes is legacy JSONL.
One file represents one model run. Rows can be absent after an interruption.

| Envelope field | Meaning |
| --- | --- |
| `schema_version`, `producer` | `1` and `AI-Product-Lab` |
| `experiment_id`, `run_id`, `correlation_id` | Persisted v4 UUID, `<experiment_id>/model-<0 or 1>`, and `<run_id>/<case_id>` |
| `family_id`, `variant` | `<family_id>-<variant>` must equal `case_id` |
| `planned_cases`, `protocol` | Dataset row count and frozen MB-001 protocol (`mb001-fresh-v1` or `mb001-openrouter-v1`) |
| `purpose`, `synthetic` | `discovery` and a boolean indicating simulated responses. Neither discovery nor synthetic responses qualify a release. |
| `dataset`, `rubric` | `{version, sha256}` identities. Dataset version is `mb001-cases-v1`. `rubric: null` means no rubric was applied. |
| `backend`, `requested_model`, `resolved_model` | Gateway and sent/served model IDs |
| `requested_provider`, `resolved_provider`, `model_digest` | Requested provider (`null` for OpenRouter routing), serving provider, and local model digest if available |
| `parameters` | Frozen temperature, `num_predict` or `max_tokens`, and seed when sent |
| `generation_id`, `status` | Provider response ID if available and `ok` or `error` |
| `started_at`, `completed_at`, `latency_ms` | UTC ISO-8601 timestamps and nonnegative elapsed milliseconds |
| `usage`, `cost_usd` | Prompt, completion, and total token counts and USD cost |
| `telemetry_status` | `disabled`, `submitted`, `failed`, or `null` if no status was recorded |

Every envelope key and all three usage keys are present. `null` means unknown
or not recorded unless stated otherwise. A missing key is malformed. Token
counts are nonnegative safe integers and money is finite and nonnegative.
Zero is a measured value. A successful hosted row must have resolved model,
provider, generation ID, completion timestamp, usage, latency and cost.
A failed or unresolved attempt has a fixed top-level `error` code and may
have null measurements. An audited prior checkpoint can lack a start time.
Top-level provenance fields, when present, must agree with the envelope.

Compute the dataset digest from `cases.jsonl`. Sort cases by ASCII `case_id`
and encode each as `[case_id, split, [[role, content], ...]]`. Serialize the
resulting array as compact UTF-8 JSON with literal non-ASCII characters and no
terminal newline, and take its lowercase SHA-256 hex digest. Preserve message
order. Notes and consumer-added review criteria are outside this digest.
Evalxiety has a separate frozen-case hash that includes expected answers.
A rubric hash identifies the producer's rubric bytes when one is applied.
These hashes give consistency checks. Authenticity requires a trusted source.

Reject inconsistent run metadata, mismatched dataset contents, duplicate cases
or generation IDs within a run, unsupported versions and mixed legacy/v1
files. Surface absent cases and errored responses as incomplete. Surface
explicit unknowns as such. Keep source identifiers alongside local IDs so a
partial export and its completed snapshot can be correlated without treating
them as separate model runs.

The `fixtures/mb001-v1` directory contains mock responses for the full
20-case dataset and two model slots. It demonstrates the format and import
path and contains no measured model performance or human judgments.
