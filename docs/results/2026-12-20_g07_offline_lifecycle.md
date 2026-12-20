# G07 offline lifecycle · 20 December 2026

**Fixture evidence only. All real gates remain open.** Base `5a3062f0b4db263ba341a1493f869d3c863151b9` plus local changes. No member edit, new grant, CI refresh, integration, handover or live dispatch. No host round. The failed 813 → 814 changed-runner comparison remains failed.

## Scope and architecture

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
.venv/bin/python -m pytest -p no:cacheprovider -s -q tests/test_drain_review.py tests/test_g07_lifecycle.py \
  tests/test_agent_terminal.py::test_plan_parse_rejects_cyclic_or_unknown_dag_dependencies \
  tests/test_agent_terminal.py::test_multi_stage_plan_asks_for_confirmation_then_runs_full_dag \
  tests/test_agent_terminal.py::test_dag_plan_stops_and_reports_remaining_tasks_after_failure
cargo test --quiet --locked --offline --manifest-path "$manifest" --lib -- --test-threads=1
EOF
```
