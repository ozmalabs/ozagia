# State writers and effects audit

Static, read-only tracing of principal state and effect boundaries in the
current checkout. This is a partial audit of direct writers and selected
callers, not proof that every indirect writer or external integration has been
found. A broader heuristic scan lists 288 syntactic write candidates across
122 Python files in [write-candidate-scan.tsv](write-candidate-scan.tsv);
candidate method names include false positives and require source review. See
the [module ledger](module-inventory.tsv), [module audit](module-audit.md), and
[implementation DAG](implementation-dag.md).

## Principal state authorities

| Domain | Format and location | Writer / authority | Source-level coordination and open concerns |
|---|---|---|---|
| Graph index | Versioned JSON, usually `<state>/graph.json` | `DevMemory.write_snapshot` / `write_snapshot` in `core/memory.py` | Temp + replace; rebuildable. No lock/fsync was established; simultaneous builds share a temp path. |
| Memory journal | JSONL, usually `<state>/journal.jsonl` | `DevMemory.journal_append` | Append-only, separate from daemon and outcomes journals. No explicit lock/fsync or torn-tail repair contract found. |
| Daemon request journal | JSONL `<state>/daemon_journal.jsonl` | Daemon request handler | Separate request history. Append path has no explicit journal mutex/fsync; redaction is not a general record pass. |
| Goals | Versioned JSON `<state>/goals/goals.json` | `core.goals.locked_store` | Thread + process lock; temp, file fsync and replace; refuses unlocked writes. Backup/recovery drill not established. |
| Canonical evidence | JSONL `<state>/evidence/records.jsonl` | `core.evidence_store` | Thread + process lock; idempotency, compaction and partial/torn-tail states are part of the format. Recovery behavior needs runtime validation. |
| Outcomes lifecycle | Hash-chained JSONL `<state>/outcomes/journal.jsonl` | `OutcomeStore` | Serialized transitions, idempotency and replay validation. Artifacts and content-addressed instruction maps are separate files; cross-file recovery needs tracing. |
| Task runs | Per-run JSON/JSONL under `<state>/tasks/<run-id>/` | `core.tasks.TaskRunner` and `_EventLog` | Per-run manifest/artifact/output replacement plus append events. No store-wide lock/fsync; run creation and final record/event consistency need recovery evidence. |
| Settings | TOML in repo, user config or state directory | `core.settings` and settings CLI | Cooperating writer lock; temp, fsync and replace; optional preview/digest apply. CLI may write by default; destinations lack edit/txn backups. |
| Development sessions | Versioned JSON per `<state>/sessions/<id>.json` | `core.session.DevSession` | Temp, file fsync and replace; no per-session process lock found. Concurrent full-document updates may overwrite. |
| Terminal service sessions | JSON per `<state>/agent-service/<session>.json` | `harness.agent_service` / terminal catalog | Singleton and in-process locks; bounded messages and atomic replace. No fsync guarantee established. Separate from development-session receipts. |
| Daemon jobs | JSON job table plus per-job byte log under `<state>/jobs/` | Daemon `JobTable` and process manager | Daemon singleton is normal writer boundary; logs use mode 0600 and secret redaction across partial lines. Process-group ownership, cancellation and restart cleanup are part of the contract. |
| Research graph | Versioned JSON per investigation under `<state>/research/<id>.json` (schemas 1–7) | `ResearchGraph` via service/CLI/MCP | Temp + file fsync + replace and event/materialization consistency checks; no interprocess graph lock found. Concurrent read-modify-write can lose events. |
| Research indexes | SQLite `research/index.sqlite` and `semantic.sqlite` | `research.search.build_fts_index` and `research.semantic.build_semantic_index`, called by the research service | FTS uses WAL and `DELETE`/insert/metadata commit; semantic sets a 5s busy timeout and replaces both tables inside one SQLite transaction. No app-level lock or DB generation swap; backup and cross-process behavior unverified. |
| Research caches and exports | Content-addressed files/JSON metadata and caller-selected export bundles | Fetch cache, manuscript/review writers | Cache entries often temp + replace; no cache-wide lock. Export bundles write files individually without atomic generation swap, so failures can mix generations. |
| Profiles and model sources | JSON reports, tag cache, fetched model data/metadata | Profile report and model-source helpers | Individual temp + replace; paired files may be from different generations after interruption. Tag cache is rebuildable. |

Other direct stores found include project registry, resource grants, run
requests, attention logs, library hints, files/trash ledger, hook markers,
coordinator session catalogs, native transcripts, external-agent stdout/stderr,
and generated reports. Their complete writers and consumers are not all mapped
here. Do not merge stores based on similar names: goals JSON, evidence JSONL,
outcomes journal, daemon journal and memory journal have different authorities.

The candidate-scan cross-check added further state authorities: console audit
records; private agent-bridge state; action confirmation-token/audit files;
gate-policy references; WebAuthn state; Ozma bridge/mesh handoff records;
session-profile records/events; model API action ledgers; outcomes settings
artifacts; SSH worker control/generation state; and the engine token file.
`integrations/hookcore.py` also appends a JSONL record separately from its
session marker. These need individual path/schema, retention, redaction and
caller records before a Rust store boundary is selected.

## External writes and effects

- **Edit transaction:** `edit/txn.py` confines edits to the selected repository,
  rejects `.git`, validates encoding/suffix and optional base hash, backs up
  under `.ozagia/edits/backups`, rechecks the source hash and atomically
  replaces. Preserve preview, authorization, stale-base rejection and backup
  semantics in Rust.
- **Direct write outside that transaction:** Ocelot `workspace_eval.write_report`
  writes to caller-selected `--out` with `Path.write_text`; it has no repository
  confinement, preview, base hash, backup or atomic replacement. Research
  manuscript/review output bundles are also caller-directed and written file
  by file. These paths need an explicit compatibility and safety decision.
- **Create-only edit paths:** MCP `graph_surface._create_file` and
  `intent.edit._create` use create-only filesystem writes and reject an
  existing path, but bypass the shared transaction's backup and base-hash
  semantics. Preserve or explicitly reconcile these contracts with the Rust
  edit API.
- **Host installers:** Claude Code, Codex and Kiro write host configuration and
  hooks, sometimes inside the project; OpenCode writes plugin files directly.
  Atomicity and rollback vary; these are explicit install/uninstall effects,
  not ordinary edit transactions.
- **Git hooks and settings:** hook installation writes Git-managed hook paths;
  settings write project or user TOML outside the edit transaction. Preserve
  scope, force/confirmation rules and recovery behavior.
- **Files/trash:** cleanup uses preview tokens, hash/conflict checks and moves
  selected files into state trash; restore and purge have separate checks.
  Ledger appends/trimming are direct writes.
- **Research network/process effects:** bounded external fetches, optional
  Ollama reconciliation, Zotero, PDF/OCR tools, Lean and Pandoc; outputs and
  caches have separate authorities. Operation-level consent and destinations
  remain to be traced.
- **Secrets:** inspected CLI/daemon capture uses an in-memory session store;
  providers include environment, files, keyring, `pass` and `op`. This pass did
  not establish a persistent capture writer; that is not proof no other
  integration persists secret-related state.

### Additional writers confirmed by independent source review

- **Agent file tools:** `harness/tools.py` `tool_edit` and `tool_write` resolve
  paths and refuse `.git`, then write directly. They bypass preview, base-hash,
  backup and atomic-replace behavior in `edit/txn.py`; preserve their existing
  create/overwrite and encoding behavior in any compatibility layer.
- **Ocelot reports:** `integrations/ocelot/workspace_eval.py` creates parent
  directories and writes caller-selected report paths directly. Destination
  confinement and interrupted multi-file output behavior are not established.
- **Research SQLite builders:** read-only query modules do not describe the
  separate index builders. Inventory each DB schema/version, writer, commit
  boundary, rebuild interruption path and stale-index recovery; syntax scans
  miss database commits.
- **Hook retry and diagnostics:** `integrations/hookcore.py` has a retry marker
  used after daemon delivery failure and a separate JSONL failure log. The
  marker controls deferred delivery; the log is diagnostic. Replay, duplicate
  handling and crash recovery are not established.
- **Harness transcripts:** native and external agent paths persist logs,
  transcripts and summaries. Map ownership, permissions, redaction, path policy
  and partial-run cleanup; these may contain prompts and tool results.
- **Project backup/restore:** `core/project_backup.py` writes backup trees and
  restores them. Inventory manifest format, exclusions, symlink behavior,
  conflict handling and interrupted-copy recovery before treating backups as
  cutover rollback evidence.

### Research SQLite writer details traced from source

- **FTS corpus** (`research/search.py`): the service selects
  `<state>/research/index.sqlite`. `_connect` creates parent directories and
  enables WAL. `build_fts_index` probes FTS5, creates the `passages` FTS virtual
  table and `meta` table, deletes old rows, inserts the rebuilt passages and
  schema/fingerprint metadata, then calls `commit()`. The probe path returns
  `available: false` when FTS5 is unavailable. No application lock, generation
  swap, busy timeout, or backup contract was established. WAL sidecar handling
  during backup/restore remains open.
- **Semantic vectors** (`research/semantic.py`): the service selects
  `<state>/research/semantic.sqlite`. `_connect_write` creates parents and
  configures a 5s busy timeout. It builds embeddings before opening the DB,
  then drops/recreates `semantic_passages` and `semantic_meta`, inserts
  passages/vectors and schema/fingerprint/engine/model/dimension metadata
  inside one SQLite transaction. The read path opens `mode=ro` and checks the
  schema and required metadata. No app-level lock or file generation swap was
  established; backup behavior, concurrent rebuilds, crash recovery and stale
  sidecar reconciliation still require direct evidence.
- Both indexes are derived caches rebuilt from selected research roots and
  have distinct schemas, dependency surfaces and status behavior. A Rust
  migration should keep them independently addressable and must not treat
  their SQLite transaction as proof of cross-process or backup safety.

### Additional state authorities traced from source

| Store | Format and authority | Coordination and recovery evidence |
|---|---|---|
| Project backup | `ozagia.project_backup.v1` directory with `MANIFEST.json`, owner registry, per-project outcomes snapshots, optional cutover review tree; caller-selected destination. `create_project_backup` writes; `verify_project_backup` reads and checks hashes. | Creation locks the registry and existing outcomes stores, stages privately, fsyncs files/directories, and publishes with no-replace rename. Failure before publish removes the stage. **No restore/apply authority was found**, so verification is not rollback evidence. A verified restore implementation and rehearsal are migration prerequisites. |
| Created-file ledger | Schema 1 JSONL at `.ozagia/files/ledger.jsonl`, bounded to 10,000 records. `append_record` serves record, daemon scan, cleanup and restore; readers include list/explain, cleanup, restore and latest-record lookup. | No lock. Appends and trimming rewrite the same ledger directly. An unreadable ledger can be treated as empty. Cleanup/restore move files separately from appending records; compensating-move failures are possible. |
| File sessions and plans | JSON schema 1 under `.ozagia/files/sessions/`, `.ozagia/files/cleanup/`, and trash purge-plan storage; includes cleanup-plan kind and one-time tokens. | Atomic replacement helper, but no cross-process lock or generation check. Plan consumption uses an exclusive marker while the plan record is separately rewritten. Multi-file recovery is undefined. |
| Trash manifests and audit | `.ozagia/trash/<run-id>/manifest.json` (kind `trash_manifest`, schema 1) and `.ozagia/trash/audit.jsonl`; cleanup, restore, list and purge read/write these. | No shared trash lock. Moves precede manifest writes; restore and purge also update ledger/audit separately. Crashes can leave moved/deleted files and stale manifests. Audit append/trimming is direct and unlocked. |
| Action preview tokens and audit | `.ozagia/actions/pending/<token>.json` and `.ozagia/actions/audit.jsonl`, schema 1. Preview binds canonical action/args, root and expiry; apply consumes token by atomic rename before executing. | Token creation is exclusive and token consume is single-use. Audit replacement is atomic but unlocked; concurrent writes may be lost. Audit failure can be reported after the action has succeeded. |
| WebAuthn credentials | `ozagia.webauthn.v1` at `.ozagia/access/webauthn.json`. Credential add/use/remove mutate; console and access CLI read. | Mutations use process `RLock` plus `flock`, private temp, fsync and atomic replace. Reads do not lock; no previous-generation backup/recovery. OIDC challenge state is in-memory and lost at restart. |
| Console write audit | Unversioned JSONL `.ozagia/access/audit.jsonl`, appended for signed-in OIDC writes and handled request failures. | Process-local thread lock; rotates to `.jsonl.1`, then append with `O_NOFOLLOW`. No cross-process lock/fsync or rotated-file retention policy. Append failure is logged and request continues. |

The project backup format is an integrity-checked snapshot with no restore
path in the current source. Its existence must not be counted as rollback
capability during a Rust cutover. The file and trash subsystem likewise lacks
one coordinated transaction authority across movement, manifest, ledger and
audit writes; define recovery/reconciliation before assigning those stores to
a single Rust writer.

## One-writer migration rules

1. Freeze each schema, path, reader, writer and authority, including dynamic
   callers and external tools.
2. Implement Rust read-only parsing and deterministic export/import against
   copied legacy fixtures before writing live state.
3. Prove locks, idempotency, torn-tail/partial-file behavior, interrupted
   writes, unknown-field handling, backup/restore and rollback per store.
4. Route each store's writes through exactly one authority during cutover; do
   not dual-write Python and Rust journals.
5. Keep external project effects behind typed authorization and the shared
   preview/base-hash/backup transaction contract.

## D1 remains open

Two agents cross-checked the 288 candidate scan rows against source and grouped
them into 147 operation groups (core/daemon/harness/research) and 99 groups in
other packages. The classification confirmed the main store split and found
additional authorities and direct-write bypasses listed above. The scan still
misses SQLite index writers and several JSONL/event appends because it only
matches selected syntax; indirect helpers and library writes also remain.

Outstanding work includes all state/cache/log schemas and callers; outcomes
artifact/journal transaction recovery; all console/MCP/host write paths;
output/db path confinement; concurrent service crash tests; runtime adapter
and provider registries; and backup/restore evidence. The audits read source
only; they did not execute crash, concurrency, or restore drills.

The follow-up [write-candidate scan reconciliation](writer-scan-reconciliation.md)
names additional rows for gate-policy journal/reference, secret-decision audit,
mesh events, runtime records/logs, Ozma bridge lifecycle state, SSH worker
generation fences, and session-profile events. It also distinguishes the
auto-gate audit as a second writer to the existing console access-audit path,
with a different rotation/locking protocol. These are source-level ledger
additions; effective paths/callers, backup coverage, compatibility fixtures,
and recovery evidence remain open where the reconciliation marks them unknown.
