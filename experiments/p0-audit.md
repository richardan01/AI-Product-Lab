# MB-001 P0 audit

Reviewed AI-Product-Lab `main` at `a3abd6f80e9d4943d8c8177295b164ed9e6922c0`
and draft #29 at `c7f2b1244f0e346c60b6afdc731663d76b7cb040`.
Its four commits (`9e17736`, `04c8e8b`, `0410eac`, `c7f2b12`) add the protocol,
local runner, scripted-turn clarification and hosted backend. GitHub Actions
reported success for Quality gates on the draft head. The ten runner tests
also passed locally with a temp directory outside Git.

- Keep the fixed five-family matrix, OpenRouter catalog and key checks,
  pending marker, atomic checkpoint replacement, immutable manifests, and
  existing local model digest checks. A client spending guard cannot stop a
  provider from finishing one request above the remaining budget.
- Extend the existing per-model JSONL files. They previously lacked a shared
  run identity, dataset version/hash and explicit unknown values for consumers.
  Prior Ollama responses still export from their original manifest and files.
- Persist safe request-attempt diagnostics and add optional, independent trace
  delivery after checkpointing. Keep the discovery outputs separate from the
  assurance decision and human review in Evalxiety.

The counterpart importer was audited at Evalxiety
`dc69259b9beef809aaa4e85eaf3648058ce0cdf4`. Its existing import path already
handles partial per-model files, frozen cases and local review. Use that path
for the additive envelope. No hosted models or Langfuse endpoints are needed
for the synthetic handoff.
