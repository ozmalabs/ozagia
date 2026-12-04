You are making one bounded documentation change for an Ozagia-managed workflow. Read `docs/ops.md`, the outcomes quickstart/spec documentation, and the actual CLI help/source needed to verify command names. Return the complete proposed replacement text for `docs/ops.md` inside exactly one Markdown fenced block. Do not edit any files or invoke shell commands that write files.

Add a concise section titled `Returning to tracked work` that helps an operator resume one intent after an interruption. It must:
- identify `<project>/.ozagia/outcomes/` as the single canonical workflow record for intents, work, attempts, effects, gates, decisions and evidence;
- distinguish this from `.ozagia/ops` caller-curated receipts and state that ops receipts are not workflow authority;
- show only real supported read commands, preferably `ozagia outcomes show INTENT` and `ozagia outcomes return-to-work INTENT [--after CURSOR] [--limit N]` (verify exact options);
- explain that a pending decision, stale work/revision, revoked grant/scope, or uncertain effect means stop and inspect/reconcile through the recorded path before resuming; never infer approval or success from a model response;
- keep the procedure local and read-only, under 35 new lines, and preserve the existing ops API details accurately.

The final proposed document must be self-contained and keep existing material unless a small correction is needed. If any requested detail is not supported by the checked-in code, say so in the response instead of inventing behavior.
