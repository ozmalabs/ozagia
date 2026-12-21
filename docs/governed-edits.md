# Governed edits

See [Ocelot reasoning](ocelot-reasoning.md) for dependency witnesses and evidence reassessment.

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

Writable non-deferred reingestion of missing paths scans for moves. The scan
matches a unique unchanged device, inode and digest. It reports ambiguity for
hard links and uncertain replacements. Inode reuse is possible; review results.
Use `--scan-locations` to run it explicitly, adding `--retire-missing` only
when missing resources are known deletions. Report other moves and deletions
explicitly before reusing a location:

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

The POSIX lock covers cooperating dispatcher and shared transaction writes
using the same state directory. Low-level conditional writes have separate
receipts and are refused when a signed policy applies. External writers and
arbitrary shell commands do not share these guarantees. New harness files use
create-if-absent publication. Existing filesystem replacements still have a
check-to-replace race with non-cooperating writers. Set `require_atomic_cas`
to true to refuse them. Use conditional record updates for storage-level CAS.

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
in that directory. In-process callbacks inherit project context. The project
coordinator issues an expiring random bearer ticket for worker subprocesses,
scoped to the checkout and allowed paths and revoked on return. This connects
Ozagia edits to project attempts. It does not constrain arbitrary programs
running as the host user. Protect the operator account and its environment.

## Identities, projections and analysis

`--file draft.md --bind` assigns an identity. `--file report.docx --bind
--identity ID` attaches a distinct representation to an existing resource.
Attaching is an operator assertion; content is not synchronized. History lists
active representations. `--action paragraphs` exposes a common text graph for
Markdown lines and supported Word paragraphs. Unique exact text can retain
an inferred identity across moves and representations using captured snapshots.
Duplicates are ambiguous. New node IDs become durable at capture. Tables,
formatting, comments and review markup are outside this text projection.

`--analyze` returns receipt traces and summaries. Filter with `--through POINT`,
`--identity ID`, `--since-ns N` or `--until-ns N`. Bounds are inclusive on
preparation time. MCP `dev_file` supports `action: analysis` per bound path.
Use `ozagia.edit.resources.view(root, paths)` for pinned live OzmaFS reads.

## Approval policy

`ozagia-edit --root . --policy-path` prints the host configuration path.
Provision it outside the workspace, owned by the operator with mode 0600:

```json
{"organization":"example","reviewers":{"alice":"BASE64_RAW_ED25519_PUBLIC_KEY"},"quorum":1,"operations":["replace_section_body"],"paths":["draft.md"],"require_atomic_cas":false}
```

Paths and operation lists are optional exact allowlists. After reviewing the
preview, sign the pinned script with `--script pinned.json --sign-as alice
--key /private/alice.pem`. Save stdout as the next script. The private key
must be an unencrypted Ed25519 PEM outside the checkout, restricted to its
owner. Repeat for additional reviewers, then apply. Signatures cover the
ASCII string `ozagia-review-v1:` followed by the review digest. They establish
key possession; the organization manages key custody and reviewer independence.
Keep reviewer keys inaccessible to workers. The host policy governs Ozagia,
not other processes, and assumes trusted local configuration and installed code.

## Tracked review and package fidelity

`--file draft.md --track request.json` takes `{"action":"state"}` initially.
Include the returned `base_sha256` in every subsequent request. `suggest` needs
`revision`, `start`, `end`, `before`, `after`; `comment` takes the same range
and `body`. `export` returns base64 Word bytes; `import` consumes `base64`.
`decide` takes `revision`, `id`, `decision` (`accepted` or `rejected`) and is
restricted to the local operator CLI without an organizational policy. MCP
`dev_edit` accepts `ops: []` and the same `track` object except decisions.
These operations affect the review workspace. To put tracked changes into an
existing Word package, preview and apply `suggest_run` with `paragraph`, `run`,
`before`, `after`, `author`. The author is a display label. Protected targets
remain unsupported. The change preserves unrelated package parts and run styles.

## Non-file resources and isolation

`--resources request.json` accepts `{"action":"observe","identity":"fs:draft.md"}`
or `record:NAME`. Use `read` for data. Record mutation requests require `--apply`:
`create` takes `state`, `update` also takes `version` and unique `attempt`.
`batch` takes `attempt` and `changes` (a list of `{id,expected_version,state}`);
`compensate` takes a fresh attempt and `changes` mapping ID to `{before,after}`
observations. Atomicity covers one SQLite store. The CLI assumes a trusted
local operator and declines mutation under organizational policy or worker
tickets; use the SDK authorization and admission callbacks in hosted services.

Installed entry points remain trusted in-process code. For standalone Linux
plugins place `labels.py` and `isolated.json` in `~/.config/ozagia/providers`.
The manifest maps `.labels` to the SHA-256 of the Python source. Restart after
installation. The source defines `make()` using stdlib only. Each invocation
runs via `/usr/bin/bwrap` with isolated networking, read-only system runtime,
private temporary storage and process limits. Unavailable isolation fails
closed. This bounds plugin access; do not install untrusted packages into the
host interpreter. Files under mounted runtime trees are visible to the plugin.
