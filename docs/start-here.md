# Start here

## 1. Choose the question

AI Product Lab is an experiment and evidence workspace. Its shipped workflow evaluates
Claude Code and Codex session traces using Claude Code as the grading runner. It is not
yet a general model-comparison runner.

| Your question | Where to start | Current boundary |
|---|---|---|
| Did this agent achieve its goal and use tools appropriately? | [Agent-harness suite](../evals/agent-harness/README.md) | Seven criteria; one session is one observation |
| Did a prompt, model, or tool change improve my agent's answers? | [Evalxiety](https://github.com/richardan01/evalxiety) | Import answers or connect an HTTP agent; review paired results |
| How can evaluation evidence go wrong? | [RegEval case study](../evals/regeval/README.md) | Historical; private held-out results are not publicly reproducible |

These projects have overlapping evaluation methods. There is no automatic integration
between them claimed here. Keep the experiment question and product decision in this lab;
link to the evaluation evidence produced by the appropriate workflow.

## 2. Start without model spending

Read the [synthetic tutorial report](../evals/agent-harness/evidence/2026-07-11_sample-coding-retry.md),
then run the [public RegEval scorer demo](../evals/regeval/README.md#run-the-public-scorer-demo).
That demo uses Python and saved synthetic predictions; it does not call a model.
It checks the scoring machinery, not model quality.

When ready to use model inference, follow the [sample grading walkthrough](learn.md#30-minutes-run-the-safe-sample).
Claude Code grading uses your configured inference access; do not assume it is free.
Read the [privacy model](privacy.md) before selecting any personal or work session.

## 3. Run one bounded experiment

Start with a public toy task and compare a baseline with one change, such as clearer tool
instructions. This is a proposed exercise, not a completed result.

1. Write the user goal, hypothesis, failure criteria, and fixed run budget before running.
2. Keep task inputs fixed and record model, prompt, tools, harness version, and run date.
3. Collect baseline and candidate traces. Repeat runs if making a consistency claim.
4. Follow the [grading protocol](../evals/agent-harness/protocol.md), including fresh grader contexts.
5. Inspect failures yourself and distinguish tool or harness defects from model defects.
6. Record fixes, regressions, uncertainty, and the next product decision.

Use this decision record:

- **Problem:** Which user task or failure matters?
- **Decision:** What single change are you testing?
- **Tradeoff:** What could worsen, including cost or latency?
- **Outcome:** What did the recorded runs show? Use pending until measured.
- **Learning:** Keep, discard, or gather more evidence; explain why.

Keep raw traces and private reports in the existing gitignored locations. Publish only
separately reviewed, sanitized evidence. Employer material belongs outside the public lab.

## 4. Read deeper only when needed

- [Learning path](learn.md): scorecard, sample run, real-run caveats, and evaluation loop.
- [Architecture](architecture.md): how the workflow fits together.
- [Documentation index](README.md): maintained guides and historical design context.

The previous personal OS remains preserved in the `ai-product-lab-os-v1` tag. Historical
RegEval records stay intact; a fresh learning path does not reset the evidence history.
