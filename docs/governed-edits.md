# Governed edits

`ozagia-edit`, `dev_edit`, `DevMemory.edit` and the shared edit dispatcher
require a preview before writing. Use the same checkout and original request:

```bash
ozagia-edit --root . --script edit.json > preview.json
jq -s '.[0] + (.[1] | {base_sha256,review})' edit.json preview.json > pinned.json
ozagia-edit --root . --script pinned.json --apply
```

Review the candidate before applying. A changed base, resource binding,
operation or rendered candidate requires a new preview. Keep the original
`graph_head` for code token edits. The returned graph head describes the result.
Preview does not submit a proposal. Applying a pinned change records an
OzmaDelta proposal against the desired state, a local automatic policy
decision, a prepared attempt, an observation and a byte comparison. `verified`
means the readback matched. It cannot establish domain correctness. Run the
appropriate tests, compilation or independent review separately. The pin is
reproducible by anyone with file access. Host permissions still control access.

## Recovery and history

```bash
ozagia-edit --root . --file notes.md --action history
ozagia-edit --root . --file notes.md --reconcile EXECUTION_POINT
ozagia-edit --root . --file notes.md --receipt RECEIPT_POINT --phase before
ozagia-edit --root . --file notes.md --receipt RECEIPT_POINT --phase observed
ozagia-edit --root . --counts-through RECEIPT_POINT
```

Stop active writers before reconciling. A pending execution blocks further
governed writes to that resource. Reconciliation records current bytes without
replaying the operation. A match alone cannot establish which writer produced
the bytes. Check both graph and projection for a graph-owned pair. Rebuilding
the ordinary search index has no effect on edit history. Historical graphs
are captured for supported representations at edit boundaries. Their scope
depends on the provider (e.g. Markdown section metadata, direct Word runs).
The SDK `delta_edits.graph_view` exposes pinned JSON through OzmaFS.

Report external moves and deletions explicitly before reusing a location:

```bash
ozagia-edit --root . --file notes.md --identity RESOURCE_ID --moved-to archive.md
ozagia-edit --root . --file archive.md --identity RESOURCE_ID --retire
ozagia-edit --root . --file archive.md --identity RESOURCE_ID --action history
```

These commands update bindings after the external operation. Identical bytes
do not imply shared identity. Unreported reuse of a path retains its binding.
Older path-only receipts lack identity. Keep state private: it contains
operation inputs, graph snapshots, review data and backups.

## Change sets

`ozagia-edit --root . --change-set plan.json` expects `items` mapping names to
`{"requires": ["other-name"], "script": {...}}`. Use one script per file.
Review the returned plan, save it, then supply that file to `--change-set`
with `--apply`. Each step rechecks its pins. A failed step blocks descendants;
completed steps remain applied. The SDK Workflow records progress by plan hash.
Interrupted workflow nodes require explicit operator reconciliation using
`Workflow.reconcile` after verifying effects. There is no cross-file rollback.

The POSIX lock covers cooperating dispatcher writes using the same state
directory. External writers, low-level adapters, other editing tools and
custom plugins do not share those guarantees. Providers execute in process.

## Tracked text review

`ozagia.edit.collaboration.Review(root, file, authorize=...)` creates a
separate tracked text workspace per source revision. The trusted host must
authenticate users before `join` and grant `read`, `suggest` or `decide`.
Use one coordinator instance. The SDK document supports comments, replies,
tracked edits and review decisions. Call `project()` to publish its outbox to
the local ledger. `export(token)` creates a new Word projection. It does not
replace the source or preserve arbitrary formatting. For supported Word imports,
existing revisions and comments remain in `imported` for inspection; they are
not silently re-admitted as new suggestions.
`suggest_word(token, data)` proposes supported Word revisions against matching
base text as whole-paragraph changes attributed to the importing participant.

## Qualification

Run `python scripts/qualify_governed_edits.py NEW_DIRECTORY` to create an
isolated Git checkout, run two dependent edits under the native project runner,
and verify their readback and work-item links. The script retains the evidence
in that directory. In-process runner callbacks inherit project context; separate
processes need their own authenticated handoff.
