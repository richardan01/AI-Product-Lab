# Privacy model

Agent sessions may contain source code, local paths, names, customer information, credentials,
or text copied from private systems. Treat every raw trace as sensitive by default.

## What stays local

- Normalized traces are written under `evals/*/_traces/`, which is gitignored.
- Generated private reports are written under `evals/*/results/`, which is gitignored.
- No hosted tracing or observability service is required.

## What leaves the machine

When Claude Code grades a trace, the selected trace content and criterion are processed by
the user's configured inference provider. “Local files” does not mean “no inference egress.”

The evaluator must show this disclosure and obtain explicit confirmation before grading any
non-sample trace.

Optional MB-001 telemetry is an explicit, metadata-only replay of saved synthetic checkpoints;
review its local plan before sending. It contains no raw prompts or outputs. The [experiment guide](../experiments/README.md#langfuse-observability-optional-p1)
describes its separate privacy boundary. The native Claude Code Langfuse plugin is a different
capture path that can transmit full session and tool content. Enable it only for authorized,
public-safe research projects; do not enable it globally for confidential work. Neither path
is necessary to run the local evaluator.

## Before publishing evidence

1. Replace absolute paths, usernames, organization names, and credentials.
2. Remove tool parameters or results containing private content.
3. Retain only the evidence needed to understand the verdict.
4. Re-read the complete artifact manually.
5. Label whether the run is synthetic, controlled real, or production-derived.

Never move a raw trace directly from `_traces/` into the public evidence directory.
