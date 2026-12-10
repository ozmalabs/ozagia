# Stage 1B Qwen4 independent-task frame replication

**Status: preregistered; no model trial has been dispatched yet.** This is a
new exploratory independent-task replication. It does not reuse any slot from
the previous Qwen4 frame attempt, whose six requests failed before generation.
The distinct fixture concerns report output path containment and symlink
escapes, rather than project-state directory selection. It is synthetic
software work, not an Ozagia outcome or a confirmatory result.

## Preregistration

The frozen registration is in [`artifacts/registration.json`](artifacts/registration.json),
SHA-256 `d976182a435e38f3711cfbfa7aed260601c815b03b8ffe723fc53a90a75ea38f`.
It fixes the task, model, hidden criterion, random order, scoring, and the
no-retry/no-rescue policy. Six fresh worktrees run once in order B,B,A,A,B,A.
Frame A receives one additional fact about symlinked dependencies and
workspace isolation; frame B does not. Both frames get identical task source,
visible tests, hidden validator, tools and check command.

All six visible checks passed on the base fixture and failed after applying
the registered break patch. The hidden validator independently fails the
base implementation because it returns a destination that traverses a
symlink outside the selected root. These checks were completed before any
model trial. The authenticated loopback model preflight listed
`qwen4-35b-a3b`; its service check is retained without credentials.

The predicted threshold is A at least 2/3 complete outcomes and B at most 1/3.
A complete outcome requires visible tests pass, the hidden symlink-boundary
check pass, natural `done` completion, and only `src/report_path.py` modified.
The frame is small and exploratory; it cannot establish a stable or causal
effect.

## Dispatch gate

Dispatch requires the user's existing Qwen authorization and the registered
local-only command with `--live` and `OZAGIA_EVAL_LIVE=1`. The native request
must include `chat_template_kwargs={"enable_thinking": false}`. There will be
no retries, replacement trials, rescue prompts, prompt edits, or mid-run
changes. Hidden outcome validation occurs only after all six sessions end.
No Stage 3 registration or primary outcomes journal write is involved.

## Open limits

- This is one synthetic independent task with three repetitions per frame.
- Sampling temperature is not exposed by `NativeDriver`; the service default
  remains unknown and is recorded in the registration.
- No operator attention, context regain, energy, or cost measurement is made.
- No real Ozagia intent, gate, decision, effect, or outcome is created.
- The first three real-outcome characterization and the held-out set remain
  open after this replication.
