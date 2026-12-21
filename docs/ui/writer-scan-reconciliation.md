# Write-candidate scan reconciliation

**D1 source inventory · 2026-12-16.** This document reconciles the 288
syntactic rows in [write-candidate-scan.tsv](write-candidate-scan.tsv) with the
[state-writer audit](state-writer-audit.md) and
[authority/recovery audit](authority-recovery-audit.md). It reviews residual
candidate families whose path, authority, or recovery contract was only
grouped in those audits. Source lines refer to this checkout and may move.
No tests, runtime checks, crash drills, or restore drills were run.

### Development follow-up, 2026-12-21

The original scan below describes the December 16 baseline. In the supervised
development branch, `console._audit` and `auto_gates._audit` now use
`core/access_audit.py`. Both hold `access/audit.lock` across the size check,
single-generation rotation, append and file sync. Creation and rotation also
sync the containing directory. Keep the lock file in place between writes.
The console still logs an audit I/O error; the gate writer propagates it.

`tests/test_access_audit.py` exercises separate processes sharing the log,
exclusion during rotation, indirect lock refusal, and a process exit after
rename. In that last case the prior generation survives and the next writer
creates a fresh log. The interrupted entry was never appended. This does
not provide torn-line repair, power-loss recovery, coordination with older
writers, or a production writer designation.

## Reconciliation result

The scan is a syntax candidate list, not 288 independent stores. Several
families are already mapped by the two audits (project registry, access audit,
WebAuthn, files/trash, action tokens, goals, sessions, outcomes, task runs,
research graph/indexes, model sources, host installers and graph/search caches).
The residuals below either add a distinct authority/path or clarify a candidate
that must not be counted as one. A row may be a second writer to an already
known path; that is still relevant because writer coordination can differ.

### Distinct authorities or writers that need their own ledger rows

| Candidate family / scan rows | Classification and source evidence | Path and schema/authority evidence | Coordination and recovery gaps |
|---|---|---|---|
| Gate policy (`core/gate_policy.py:588,592`) | **Canonical security policy authority plus derived reference.** The journal is authoritative; the JSON reference is checked against it and can be rebuilt only when journal integrity permits. | `<state>/access/gate_policy.jsonl` and `<state>/access/gate_policy.json`; records carry `CHANGE_SCHEMA`, sequence, predecessor/hash, project and policy version (`:355-360, 625-641`). | A policy lock spans read/check/append/reference update (`:363-385, 612-641`); append and reference replacement fsync file and directory (`:558-589`). Cross-file crash after journal append but before reference update is repaired from journal; repair refuses if the reference proves the journal lost a newer line (`:647-677`). Backup/restore and Python/Rust compatibility fixtures remain unproven. This policy journal is not the outcomes journal or access audit. |
| Auto-gate audit (`core/auto_gates.py:191`) | **Second writer to console/access audit**, not a new path. Its implementation has stronger append coordination than the console writer described in the state audit. | Same `<state>/access/audit.jsonl`; `_audit` explicitly documents shared console/CLI log and JSONL records (`:184-197`). | Rotation occurs before obtaining the append flock (`:188-194`); compare with `console.py:1079-1090`, where rotation is protected by a process-local thread lock and append follows. No common cross-process rotation lock, fsync, or retention beyond `.jsonl.1` is established. Reconcile both writers under one Rust owner; do not split this into two authorities. |
| Secret decision audit (`core/security.py:3522-3547`) | **Canonical security decision history** for secret-override decisions; distinct from console access audit and gate policy. | `<state>/security/audit.jsonl`; each line has `AUDIT_SCHEMA`, timestamp, kind/mode/decision, rule, path/line and fingerprint (`:3522-3540`). Values themselves are excluded by this record shape. | Parent is created and a plain append is performed (`:3541-3545`); no lock, `O_NOFOLLOW`, fsync, rotation, retention, or repair is shown. A failed write raises `SecurityError`, but torn-tail recovery and backup coverage are unestablished. |
| Mesh event audit (`core/mesh.py:2959-2978`) | **Canonical operational/audit history** for mesh events, separate from Ozma bridge lifecycle JSON records. | `<mesh base>/<AUDIT_DIR>/events.jsonl`; JSONL record contains schema, timestamp, event, filtered fields, and is redacted (`:2959-2967`). The base is passed to this private writer; effective root/path selection needs to be tied to its callers. | Opens with no-follow, mode 0600; writes and fsyncs one line (`:2968-2978`). No append lock, rotation, retention, torn-line behavior, or backup/recovery path is established. |
| Runtime records and bounded logs (`core/runtime.py:172-202,226-256`) | **Durable runtime service state**, not a disposable cache: callers read records and logs through the store API (`:204-265`). | `<runtime directory>/state.json`, exact top-level keys `version` and `records`, plus `<runtime directory>/logs/<id>.log`; record validation is version-bound (`:150-170,172-180,226-232`). | In-process lock only is visible around `put` and `append_log` (`:220-224,232-233`); replacement is temp + file fsync + replace, but no directory fsync/process lock/backup is shown (`:181-194,238-249`). Log content is bounded by rewrite. Need identify all constructors/callers and restart semantics before classifying retention or rollback. |
| Ozma bridge lifecycle records (`core/ozma_bridge.py:819-895,1031-1047,2432-2445,3366-3400`) | **Canonical protocol/delivery state**, not merely logs. Outbox/inbox/claims, dedupe cursor/index, handoffs and wake requests drive deduplication, delivery, and lifecycle behavior. | Under `<state>/mesh/ozma/{outbox,inbox,claims,dedupe,handoffs,wake}/<flight>/`; record filenames hash message identity; all decoded records check the module `SCHEMA` (`:819-862`). Dedupe `index.json` and handoff/wake JSON records have separate shape/semantics (`:1034-1047,2453-2470,3391-3400`). | Per-flight advisory lock is defined (`:869-895`) and wake record creation takes it (`:3366-3370`); not every mutation shown here is proven to hold it. Atomicity/permissions depend on `O._write_json` (`:865-866`), whose guarantees must be reconciled with `core/ozma_mesh.py`. Retention evicts terminal handoffs and claimed wake requests (`:2415-2428,3375-3390`), which can affect recovery/replay. No backup/restore or cross-version replay evidence. |
| SSH worker control and generation fences (`integrations/outcomes/ssh_worker.py:134-165,310-340,616-643`) | **Canonical external-worker coordination state**, not a cache. It controls cancellation and fences remote generations before output commit. | Per-token control JSON and lock (`:134-165`); generation JSON requires exact `ozagia.remote_worker.generation.v1` schema and fixed fields (`:616-621`). Exact path constructors and caller-selected state root must be included in the full ledger. | Atomic temp/fsync/replace and directory fsync are implemented (`:134-149,624-643`); cancellation holds the control lock across commit check and uses a control status transition (`:319-340`). Need map lock identity, lifecycle cleanup, stale worker/restart recovery and any external SSH-side counterpart. |
| Session profile state/events (`session_profile_cli.py:343-355,403-428,735-747`) | **Persistent observed host-profile and daemon-event records**, distinct from harness session receipts and daemon request journal. Operational telemetry may be regenerable only if the source events remain available; source does not establish that. | Per-profile JSON and event JSON paths are assembled in this CLI; profile envelopes include a bounded host profile and are serialized as JSON (`:403-416,720-735`). Exact root/path constructors and schema versions need ledger extraction. | Profile/event replacements are atomic but lack fsync and an evident per-profile process lock (`:403-428,727-747`). Pruning keeps only `MAX_ROWS`; determine whether events can be replayed and whether dropped profiles affect behavior. |
| Console server audit and automatic gate audit | **One shared canonical access audit**, already partly documented, with a multi-writer coordination discrepancy. | `<state>/access/audit.jsonl` plus rotated `.jsonl.1`; console records signed-in writes and handled failures (state audit); auto-gate writes the same path (`auto_gates.py:184-197`). | Console thread lock versus auto-gate file flock are not a shared rotation protocol; audit append errors can be non-fatal for console requests (state audit). Retention, multi-process rotation, and fsync remain open. Keep both call sites under one path/schema entry. |
| Model API edit / explicit outcomes outputs (`model_api/edit.py:784`, `outcomes_cli.py:2632-2662`) | **External/project-target writes**, not state authorities. They may change user files or export canonical data and therefore belong in effect/authorization mapping. | Exact target selection and artifact schema are caller-derived; atomic replace/create-link mechanics are visible only at scan rows. Trace caller path, overwrite policy, format, and whether output is imported as canonical state. | No claim of state-dir confinement, preview/base-hash, backup, or unified transaction follows from an atomic replace. Reconcile with edit transaction and settings/artifact authorities; capture rollback/preimage requirements. |

### Real persistent writes with incomplete destination/schema evidence

These scan rows are real writes, but current evidence does not yet establish a
stable application state path or whether the data is canonical, disposable, or
caller-owned. They remain inventory gaps rather than guessed authorities.

| Candidate family / scan rows | What is established | Missing path/schema/coordination/recovery evidence |
|---|---|---|
| Research fallback counters/cache (`research/fallback.py:305-322,340-361`) | `counters.json` under `state_path(root, *CACHE_PARTS)` is explicitly advisory; races may lose increments and errors are swallowed. Individual cache writes use rename. | Expand `CACHE_PARTS`; establish whether only counters or any other files share it and confirm consumers tolerate deletion. No fsync or durable recovery contract. Treat as rebuildable/advisory only after consumer check. |
| Research fetched objects (`research/fetch.py:710-773`) | Downloaded bytes are stored by SHA-256 under caller-supplied `cache_dir/objects/<prefix>/<digest><extension>` and a `cached_fetch` locator is placed in the research graph. | The content may be derivable from a remote URL but the remote source can change/disappear; graph locator references the local object. Establish cache root policy, pruning, integrity recheck, backup semantics, and recovery when graph and object diverge. It is not equivalent to a throwaway index cache. |
| Research graph and exports (`research/graph.py:342-357,367-408`; `research/manuscript.py:270-295`; `research/paper_review.py` scan rows) | Canonical per-investigation JSON lives at `<state>/research/<id>.json`; schema version, event list, nodes and edges are initialized in `create` (`graph.py:391-407`). Export bundles may use a caller-selected directory and are written file-by-file (`manuscript.py:276-295`; state audit). | Graph file locks/concurrent lost updates and event/snapshot consistency remain open (also in both audits). For exports, record all filenames/formats, authorization, destination confinement, partial-generation cleanup and rollback. Distinguish canonical graph from derived presentation files. |
| Research UI/service output and OCR/PDF intermediates (`research/service.py:1302`, `research/ocr.py:173,276`, `research/pdf.py:303`) | Scan confirms writes; source fragments are insufficient to tell whether these are canonical user artifacts, deterministic intermediates, or temporary work products. | Trace destination constructors, schema/format, lifetime, confidentiality, output atomicity, and consumers. Do not classify solely by module name as cache or export. |
| Agent transcripts and logs (`harness/native.py:696-697,959-962,988-995`; `harness/session.py:258,309-322`; `harness/opencode.py:1172-1182`; `daemon/jobs.py:1038,1377`) | Run transcripts, summaries, stdout/stderr and daemon job logs are written to run/log directories; they can contain prompts, tool results and process output. Native run setup uses managed temp when possible, but can fall back to an unmanaged temp directory (`native.py:687-697`). | Map each effective root, permissions, redaction coverage, retention/expiry, ownership across restart, and whether logs are required for run recovery/audit. No single transcript schema/authority; process append and truncation semantics vary. |
| Host/config integrations (`harness/opencode.py:209,314`; `integrations/{claude_code,codex,kiro,opencode}/install.py`; `selfinstall.py`) | Writes modify caller/host configuration or hooks; they are external effects, consistent with the state audit’s installer category. | For each target: exact path selection, backup/undo contract, merge/conflict rules, scope consent, permissions, and partial-install recovery. A test copy at `opencode.py:225` is a fixture/effect candidate and must not be confused with installed state. |
| Generic output/report writers (`integrations/ocelot/workspace_eval.py:437-459`; `migration/report.py:211`; `research_ui_cli.py:54`; `view_cli.py:61`; `eval/*`) | Many write caller-selected reports or evaluation artifacts. Ocelot’s `write_report` uses a caller path and `Path.write_text` (`:437-454`). | Trace actual CLI/API callers, root default, output schema, whether result is authoritative, replace/append behavior, and partial-write handling. Evaluation fixtures/workdirs are not product state, but may be externally visible outputs. |

## False positives and rebuildable data

Do not count the following as independent persistent authorities based on the
candidate row alone:

- `check.py:496` and `task_exec.py:1424` `shutil.rmtree` are test/worktree
  cleanup operations; `eval/agent.py` and `eval/instruction_ir_*` rows mostly
  create/remove isolated workdirs, fixtures, or generated evaluation data.
  They are effects worth confinement review, but not Ozagia state stores.
- `core/search.py:220-241` explicitly calls its side file a cache and says
  failure costs only a rebuild. `core/repo_map.py:226-247` writes a cache
  document remembered in the in-process cache; its caller/read path and
  invalidation make it rebuildable. These are derived caches, not authorities.
- `model_api/cache.py:220-268` writes versioned, source-signature-keyed map
  entries and reports unavailable on write errors; cache contents can be
  recomputed. Preserve scope/permission policy, but do not migrate as canonical
  user state.
- `core/profile/report.py:347-354`, `core/log_inspect.py:1509-1523`,
  `migration/report.py:211`, and similar `*_report` paths are generated
  artifacts unless a caller imports them as input. Preserve their output
  behavior and destination policy, but they are not by themselves stores.
- `deep_review/orchestrator.py` writes reports/evidence trees and removes
  previous report artifacts (`:967-1002`). These are operation outputs with
  caller-selected roots. The evidence tree may be relied on by a review
  workflow, so establish its consumer and retention contract before treating
  it as disposable; a replace-based helper does not make the multi-file tree
  atomic.
- `resources.py:639` writes child resource limits to a process control
  interface; it is an external kernel/process effect, not a file-backed store.
  `core/cgroup.py:621` similarly writes a control file. `reference_sync.py` and
  `lsp.py` scan rows for `os.environ.copy` are environment snapshots, not
  filesystem writes.
- `git_safety.py:113` copies regular files as part of a safety operation;
  `module_build.py`, `upstream.py`, and Ocelot installer rows include generated
  trees/download archives. These are real filesystem effects; classify by
  caller and target as build output, fetched input, or installation, not
  automatically as persistent authority.
- `eval/deep_review_corpus.py` acquisition/cache rows and `eval/hf_benchmarks.py`
  checkout/cache rows have benchmark-specific lifecycle; the scan does not
  prove they participate in Ozagia runtime state. Map external source and
  cleanup semantics before migration if evaluation tooling remains in scope.

## Ledger changes required before D1 can close

Add distinct entries for gate policy journal/reference, secret-decision audit,
mesh event audit, runtime state/logs, Ozma bridge protocol stores, remote
worker control/generation fences, and session-profile state/events. Merge
auto-gate audit into the existing console/access audit entry as a second
writer and reconcile the locking/rotation discrepancy. Add separate effect
records (not authority rows) for caller-directed research/Ocelot/report outputs,
host installers, process logs/transcripts and kernel control writes.

For each entry, the remaining inventory evidence must name concrete path
constructors and all callers, exact version/schema or file format, readers and
whether deletion is safe, coordination across processes, permissions and
symlink policy, append/replace durability, retention, partial-write recovery,
backup coverage, and migration rollback owner. Where source does not establish
one of these, keep it explicitly unknown. This reconciliation does not close
D1 or authorize Rust writes/cutover; it is a source-mapping delta only.
