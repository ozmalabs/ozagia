# Stage 3 v4 objective preclaim package review

Date: 2026-12-04. Verdict: **approve the exact package design for controller implementation**.

Reviewed manifest SHA-256: `7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80`. This approval does not authorize operational registration or model dispatch and does not approve unfinished controller/recovery code.

## Package integrity and preserved cases

The exact manifest, all 29 artifact hashes and complete file coverage were independently verified. Relative to the exact archived r4 manifest `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`, only README, controller semantic invariants and the controller-outcomes schema changed, with one new `study-preclaim-failure.schema.json`. All other 25 artifacts retain their r4 digests, including task prompts, rubrics, worker/system/settings/allowlists, source/license material, treatment reference, derivations and request/runtime bytes.

## Design result

The reason set is limited to objectively evidenced stale source revision, changed registered prompt bytes and corrupted committed same-case runtime-binding artifact. Generic claim refusal, wrong order/arguments, missing authority and duplicate invocation cannot create closure outcomes.

The corrected event schema permits stale-source refusal for Phase 1 source or the eligible Phase 2 baseline/expertise arm. After accepted Phase 1, closure preserves its successful attempt/review, creates no new attempt or answer, and closes only the due arm and its exact successor. Second-arm closure requires the successful predecessor. Phase 1 refusal closes its dependent pair. Attempted technical failure and independent review rejection remain distinct.

All schemas validate as JSON Schema Draft 2020-12. Direct schema probes accept Phase 1/source and Phase 2/baseline or expertise stale-source events and reject invalid stale-source role combinations. Earlier candidates `dd958…` and `9e6ec…` were not approved because of, respectively, missing Phase 2 stale-source support and malformed JSON; those defects are corrected in this exact package.

## Focused fixture evidence and remaining controller review

The focused offline command `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_eval_resumption.py -k 'preclaim or stale_source'` passed **5 tests**, including accepted Phase 1 stale-source closure in both randomized condition orders, source refusal/pair closure, changed prompt pin and exact-case binding corruption.

These use synthetic temporary-journal fixtures. No live model, network or operational canonical-journal operations occurred. This is package approval plus limited fixture evidence, not full implementation approval. Independently review event/store proof validation, replay tamper rejection, duplicate/idempotent closure handling, second-arm refusal after predecessor success, global packet/scoring behavior and post-transport persistence/recovery failure injection at the next stable code checkpoint. Live dispatch remains gated.
