# Stage 3 v4 controller foundation review

Date: 2026-12-04. Verdict: **approve this inspected foundation for CLI dispatch implementation**. No blocking finding remains against the [stable checkpoint audit](intent_to_outcomes_stage3_v4_stable_checkpoint_audit_2026-12-04.md). This is not approval for live model dispatch, study registration or protocol freeze.

The review applies to the file hashes below and package manifest `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`. It covers canonical registration, claims, expertise pins/replay and skip provenance; complete CLI dispatch and scorer orchestration remain implementation work.

## Prior blockers closed

- **Registration impersonation:** `study.registration_committed` is now a dedicated replay-validated event. Replay validates the full registration, canonical artifact digest/ref, compact pins, all six current unattempted works and unique study ID, then populates `state.study_registrations`. Claim, runtime commit and skip require the exact dedicated registry record. Generic evidence with the same source label cannot populate that registry. Claim also checks artifact/event equality, exact evidence pins and all six work/revision/metadata bindings. The negative generic-evidence claim test addresses the prior accepted-invalid-input reproduction.
- **Successor skip binding:** the failed predecessor's durable `study_claim` must name the same registration and runtime-binding references as the skip. Store validation loads and hashes the exact runtime artifact; replay validates its evidence digest/ref and registered case work pins. Missing/substituted bindings and corrupt artifacts are rejected. Technical evidence must identify the exact failed attempt/revision/class and use a supported technical source at the store boundary.

## Previous contract checks

| Area | Inspected result |
| --- | --- |
| Registration and manifest | Strict package/settings/prompt/seed/order/cap validation occurs under the canonical boundary, with a dedicated typed commit and duplicate-study fence. |
| Runtime binding | Commit and claim recompute exact continuation equality, review/report provenance, card, messages, settings and canonical envelope hashes. Claims reload output/review/report artifacts. |
| Source freshness | All registered work/intent revisions, including the source, are checked under the claim lock. |
| Endpoint and Phase 1 rubric | Binding endpoint equals the registered exact loopback endpoint. Core execution validation hashes Phase 1 rubrics against the reviewed manifest. |
| Expertise | Exact ID/version 3/content/scope/definition/activation pins and fresh v4 task-fit prompt bindings are checked. Store verifies the task-fit report artifact; replay uses the actual resolved pins and current task-fit journal facts. |
| Review lifecycle | The later independent review is bound to the already successful source/output rather than required retroactively in the source attempt's finish refs. |
| Phase 1 closure | Rejection validates report/review/output artifacts and criterion semantics. Technical failure checks exact source attempt and failure evidence. The same-case arm pair is validated before one skip record changes either state. |
| Idempotency | Study claim enters the start fingerprint/payload. Dedicated registration is unique per study; additional attempts and generic v4 queue/retry paths remain fenced. CLI dispatch must refuse duplicate start results. |
| Scoring embargo and v3 | Execution loaders avoid Phase 2 rubrics/derivations. V3 remains the sole registered/default protocol; direct v4 run-source/run-arm still fails before I/O. |

## End to end fixture and evidence

[`test_v4_expertise_attempt_survives_complete_journal_replay`](../../tests/test_eval_resumption.py:914) uses separate owner/source/arm intents, commits all six works, starts/finishes Phase 1, records the independent review, commits the runtime binding, defines/reviews/activates the exact procedure, starts the expertise arm, then materializes a fresh store and checks its durable claim and pins. This closes the previously missing valid expertise-start/replay fixture.

[`test_v4_failed_successor_skip_binds_predecessor_runtime_artifact`](../../tests/test_eval_resumption.py:951) exercises baseline-first technical failure, rejects missing/substituted/corrupt binding cases, restores the fixture artifact and performs the valid successor skip. Its final `inspect()` materializes/replays the skipped state. Thus the valid successor skip is covered; the fixture's artifact restoration is offline negative-test setup, not a permitted operational protocol repair.

This audit independently parsed all six inspected Python files and guarded execution-package validation against opening Phase 2 scoring rubrics/derivations. Both checks passed. It inspected the new tests but did not rerun tests that write journals; focused-suite/Ruff success remains the implementation agent's reported verification. No journal reads/writes, network calls, models or implementation edits occurred.

## Coverage to add with CLI implementation

Complete two-case progression, baseline-success → expertise-success, actual CLI/live-gate/preflight/transport failure orchestration, global terminal/scoring release, and sanitized zero/one/two-answer packet behavior still need implementation-level tests. Add an explicit assertion that a skipped successor has no attempt. These are identified coverage/implementation tasks, not observed failures of the present canonical foundation. Review the finished CLI/scoring slice separately before considering any live dispatch authorization.

## Exact inspected hashes

- `src/ozagia/core/outcomes/store.py`: `7a13f0f7d85860ad739522d2b9490663eb2ce11d67ee254cfdd6e85fc32e0b43`
- `src/ozagia/core/outcomes/state.py`: `b32d4ec96d458e45fd1d092c2aaebc7c7087ece965601e9e3f99d6cba078f935`
- `src/ozagia/core/outcomes/records.py`: `42ef10d03f18939cb43ed42101940c3544d4633ff52ceff65235fc99c93a1f06`
- `src/ozagia/core/outcomes/study_protocol_v4.py`: `5c002ca056fb59bce3ec643231700d894dccadf1bf5f38d3b7b021fecd04f1e4`
- `src/ozagia/eval/resumption.py`: `f19949d598a33dba8b86826dc6289915ae5a231a848b8ae9c26ec8ff9465d212`
- `tests/test_eval_resumption.py`: `e483e49c4d03100868a45f04ca0969fce3067198624970c2baf082fcf3c695c7`
