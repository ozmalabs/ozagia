# G07 offline lifecycle · 20 December 2026

**Fixture evidence only. All real gates remain open.** Base `5a3062f0b4db263ba341a1493f869d3c863151b9` plus local changes. No member edit, new grant, CI refresh, integration, handover or live dispatch. No host round. The failed 813 → 814 changed-runner comparison remains failed.

## Follow-up: read-only dependent execution

### Steering recovery on a separate journal

`connected-controls-v1` copies the producer's first three records and edited
product into `steer-<producer ID>`. Fresh clients pause recovery, steer it to
verification only, resume, then revoke. The verifier can record a result at
revision zero. The Rust fixture refuses direct commit; the Python client
refuses consumption. No dependent becomes ready. The host compares finish
and verdict against the original producer, allowing only the later sequence
times and corresponding receipts. Tests also change the control reference,
scope and attempt, rebuilding the hash chain to check semantic rejection.

The v75 SDK refresh changed seven CI observations. The queue differs from
v74 only by snapshot digest. The scheduler checks the exact v75 graph and
queue bytes and uses v75 candidate evidence for selection. It still passes
only the separately pinned historical v74 inputs to the Rust fixture. A
different snapshot needs review. No control request is sent to a real task.

### Disposable rollback after consumption

After the producer and consumer jobs, `connected-rollback-v1` takes a private
copy of the journal, product and single transaction backup. The copy's journal
must be owner-only. The driver validates the backed-up bytes against the start
event and the product against the verified finish before restoring via
`edit.txn`. It exits with code 74 before acknowledging the restore. Fresh
clients must refuse `consume` and `resume` because the working bytes have
changed. The historical verdict stays in the journal. The host checks the
original and reverse backup, unchanged journal and restored product at drain
and restart. This tests a disposable file restore, not owner release or a
production rollback. The original producer directory remains intact.

The expanded run passed ten connected tests, seven scheduling/backup tests,
twelve drain tests and three native DAG tests. The first scratch copy inherited group-write
permissions and the Rust reader refused it. The final copy is created with
mode 0600; the journal reader and its policy are unchanged.

### Earlier consumer results

The original six-test result below describes commit `0c525922`. The follow-up
adds three connected tests. It checks G09's full `G06, G07` prerequisite list
and G06's verified status and SDK pin **at historical import**. After the
fixture G07 commit, `consume` starts `tests/g09_consume.py` in a separate
isolated interpreter. This read-only worker joins canonical product bytes,
revision, graph and snapshot pins, rubric, verdict digest and commit receipt.
It reports missing owner evidence as unobservable and real G09 as blocked.
The worker is a repeatable projection with no durable completion claim. It
does not run on `resume` or historical `replay`. No new G09 grant is issued.

24 Python tests passed (9 connected, 12 drain and 3 native DAG). The consumer
refused an uncertain or rejected producer, changed bytes, a wrong revision and
a substituted commit. Two reads returned the same projection and left the
journal unchanged. The new runner changed the historical heads, as expected.
`g09-review-nfmsxf4b/pytest-of-matt/pytest-0/test_restart0/` recorded:

| Item | SHA-256 |
|---|---|
| Runner | `df0b58056745a87aca4b56f2a4f682c5d8c30c1caaceecc58a232a27fa063773` |
| Cursor 3 | `797b0ba8e693af2e85dbd09c948d584ebd21decc7104362a0d4b851ad975d4d2` |
| Cursor 6 | `caa46ba5a84f91bf2d1a8281eaf4e7706eb943f38816501ba1cd1492c5e3a170` |
| Journal | `fddd343d6c3493eee9ea0e07b58f3105a2139d43cc6d21abfb1b5df8d0999d53` |

## Original scope and architecture at 0c525922

The test requires exact `portfolio-v74` graph and queue bytes. Snapshot `3eb5cd8c7d2353f6616b7cf831496b4b0b2ade84f44c01198a3c7efed22ddfb1`, graph SHA-256 `aeeb3c8b6f388fa63a784dee3480c050469a04803c33cc6012dab3ad9a8ab2e7`, queue `fb6a5769dc88d44f8dbf9900965842d5bfe2f37328ceb06a70db888e6415e5de`. The sorted compact JSON map of all eight observed revisions hashes to `3fa2fa12130935ff208ce1bf184efc9a17191ec1ea5fc9849780a913413aabd9`. SDK and SDK coherence share `05ebf951180f7b2a18e675c0b0fb3ca76ee49441`. These are historical observations; freshness was not reassessed.

1. `tests/g07_lifecycle.py` reads the graph and checks `ozma-sdk:meta:G07` needs G03 (verified done at import), CI unknown and G09 blocked on G07. Studio, Ozagia, OzmaOS and controller attestations remain absent per the review; no owner stores are queried. `rust/noncore/project-task-journal/examples/g07_fixture.rs` qualifies the actual queue row and calls `admission_adapter::prepare_claim` with empty operator/G2 references. `InvalidApprovalReference` is mandatory. No real claim is appended.
2. The example changes only the portfolio namespace to `offline-fixture` and uses explicitly inert test strings for preflight. The adapter checks reference shape only. It binds the same project, plan, local id, graph, vector and unknown readiness to a single qualified fixture claim. A second address on the shared SDK root contends on the same relative path (`Claimed`); stale cursor input at admission (task revision) and changed source revisions are refused. This is a sequential overlap probe; existing journal tests also exercise process races.
3. `g07-fixture.jsonl` is the sole lifecycle store. `FileJournal` locks and syncs events. Its replay is compared with `audit_reader::read_bytes` on the same cursor, task, address, vector, route evidence and receipts. The terminal envelope is checked against the verdict receipt. `route_evidence::replay` reduces the attempt. Python stores no duplicate outcome, start marker, graph cache or completion index. The lock file and edit backup carry no scheduling state.
4. The driver persists a two-node `coordinator.Plan` and uses the same `ready_wave` as `AgentWorkflow`. The bounded producer seeds `{}` in a new private directory, checks the base hash, and uses `edit/txn.py` once to replace `consumer.json` with a missing-evidence description. The producer terminates via `os._exit(73)` immediately after replacement. Cursor 3 contains claim, decision and start. An uncertain start never permits a second edit.
5. A fresh client loads no portfolio or prior process state. Historical `replay` uses only the journal and pinned code. `resume` additionally observes the actual product, records the lost acknowledgement and calls `tests/g07_verify.py` in a separate isolated Python interpreter. It compares stdin against an independently specified canonical byte contract including exact revision, scope, operation, direction, four null owners and unknown CI. It imports no producer code. The route vocabulary uses `accepted` for a passing **fixture rubric** only. The verifier is in the same administrative trust domain. A passing verdict, correct digest and rubric, and matching durable commit at revision 1 expose only fixture G09. No G09 worker runs. Real G09 remains blocked. Rejection remains at revision 0.
6. The directory lock serializes cooperating clients; a logical clock fences fixture claims. Runner identity hashes the driver, verifier, coordinator, transaction module and built Rust example. A changed runner refuses recovery. These controls assume trusted local storage and code. They provide neither a production host lease nor atomicity across journal and filesystem. An unresolved or missing effect needs attention. No general crash recovery before start, rollback execution, arbitrary goal planning or production writer migration is claimed.

`core/drain_review.py` now raises on missing proposal reconciliation when proposals exist, missing classification for findings, or an unverified packet. This is a review audit failure; the scheduling path is unchanged. Host presentation of attention alongside safe work and restart comparisons remain host responsibilities.

## Recorded checks

Relative to `.worker-recovery/coordination-20261218/`, the successful disposable directory was `offline-g07-20261220/pytest-of-matt/pytest-1/test_restart0/` (pytest scratch, subject to retention). The rejected, revoked, runner change, missing effect and corrupt journal cases use separate roots. The test moved the backup aside before recovery. The successful root retains a 0600 journal, product and one backup.

| Observation | SHA-256 or value |
|---|---|
| Runner | `eda2b85ce14f6f70f3ed73c1129d74af8911ac4b6c2c9de147dfc29d82fb3f55` |
| Cursor 3 head, uncertain | `7247d9fdf81f8167b02afecb237365aef4455ab198e4c68024478adc39568fb9` |
| Product | `7bea854a27c326a79bb081818f02edbbf3682c9cf19d5424b0b88f14398d6a1c` |
| Verifier source | `fdedf7efbb580fc2db7426affe2755d1c12924caa5d3202d2a790fa80cb8a1c6` |
| Verdict and commit receipt | `6ac743344eb72e363ad7f5ad4f7604d99ed6f6345d190e460d7406cc8e489cf2` |
| Cursor 6 head, revision 1 | `456a4fdfa1c7a7c0c222d239c80228662102db1d5cdaa130dc7f564cc56a5bc5` |
| Complete journal bytes | `952168462ea8935e038639a0073637603c0b4235b5cb6be5b7fd1ec059633883` |
| Repeated resume | Identical report and journal bytes; product inode and mtime unchanged; no new backup; ready `[]` → `[G09]` |

## Exit criteria (independent review still required)

| Gate | Evidence here | Measurable remaining acceptance |
|---|---|---|
| B0 | One bounded fixture writer, inventory unchanged | Identify one accountable writer per record type across every member; zero ambiguous writers and independently signed inventory review. |
| B1 | Exact v74 task, queue and eight pins; unknown CI preserved | Resolve or explicitly disposition all 73 prerequisite expressions and one unresolved link with plan owners; zero unresolved ordering conflicts on the admitted path. Keep `impacts` advisory. |
| B2 | One disposable six-record chain, two agreeing readers | Approved migration with one production writer, zero dual writes, matching cursors, revisions and receipts before/after recovery and rollback rehearsal. Existing OutcomeStore ownership unchanged. |
| B3 | Real refusal, fixture overlap, stale input and revocation controls | Trusted issuer, D1/D5/D6 and G2 evidence, current host lease and per-effect fences; zero effects under stale, revoked, absent or competing authority. |
| B4 | One transactional fixture edit and independent byte check, both pass and reject exercised | Separately authorized clean-start native goal through one scoped member change, independent owner verdict and tested rollback; no repeated effect after interruption. |
| B5 | Second client rebuilds one in-flight attempt, exactly one fixture dependent becomes ready | On authorized lanes demonstrate one newly eligible dependent only after independent owner acceptance, zero on rejection, and equal restart history. G07 requires four current scoped owner attestations. |
| B6 | Zero transfers; live handover false | B0–B5 accepted; named owners and explicit pilot approval, one release/claim and rollback per authorized lane, then observed operation without external harness. |

## Reproduction from the isolated checkout (Linux)

21 focused Python tests passed (12 audit, 6 connected lifecycle, 3 native DAG with stubbed turns/batches); 58 Rust journal library tests passed. No full workspace or live suite. The connected tests skip without `G07_BRIDGE`. Use a fresh private scratch directory for reruns. The transient private bind mount below addresses shared-writable ancestors without changing host permissions. `/tmp` inside the namespace is the same coordination directory. No journal validation bypass.

```sh
export CARGO_BUILD_JOBS=1 CARGO_NET_OFFLINE=true PYTHONDONTWRITEBYTECODE=1
export TMPDIR=$(mktemp -d "$(realpath ..)/offline-g07.XXXXXXXX")
export CARGO_TARGET_DIR=$(realpath ../../bootstrap-evidence-target)
export G07_BRIDGE=$CARGO_TARGET_DIR/debug/examples/g07_fixture
export G07_PORTFOLIO=$(realpath ../portfolio-v74)
flock -n /applications/data/projects/ozmadev/.worker-recovery/heavy.lock unshare -Ur -m --propagation private sh -es <<'EOF'
mount --bind "$TMPDIR" /tmp
export TMPDIR=/tmp
manifest=rust/noncore/project-task-journal/Cargo.toml
cargo build --locked --offline --manifest-path "$manifest" --example g07_fixture
.venv/bin/python -m pytest -p no:cacheprovider -s -q tests/test_drain_review.py tests/test_connected_fixture.py tests/test_g07_lifecycle.py \
  tests/test_agent_terminal.py::test_plan_parse_rejects_cyclic_or_unknown_dag_dependencies \
  tests/test_agent_terminal.py::test_multi_stage_plan_asks_for_confirmation_then_runs_full_dag \
  tests/test_agent_terminal.py::test_dag_plan_stops_and_reports_remaining_tasks_after_failure
cargo test --quiet --locked --offline --manifest-path "$manifest" --lib -- --test-threads=1
EOF
```
