# Stage 3 v4 controller CLI independent review r1

Date: 2026-12-04. Review verdict: **revise**. This note records the second
read-only Sol review snapshot. It is immutable history and does not apply to
later source or package revisions.

## Reviewed snapshot

The reviewer ran the focused offline suite against the reviewed snapshot; 35
tests passed. No model call, live registration or operational journal write was
made. Snapshot hashes:

- `records.py`: `ea65dd3ed670fb9c92548c962f8ca798207cd03f3b247188e54732ccec871078`
- `state.py`: `30cb77b14e0ac49837ce477edccb825788d7550c1a9dd85e58b6f7e9c183d0ce`
- `store.py`: `4564ddf502b7e1920ace4e1f24b4d299aa45983148bee867e958200a33e35fad`
- `study_protocol_v4.py`: `b4ad2a142fce17768f29536b348f3be0b92e9907b52a3eb550d397bab74a3b8b`
- `resumption.py`: `8e7bb77efe82501e78155301d47e2477cdfc6d7d039ce7b0cf6e2b6f762f5f06`
- `test_eval_resumption.py`: `74d66d5e011ecacdb99746f0fa6386b3110564df7f83141b411abc29777b9184`

## Findings

1. A repeated Phase 1 or Phase 2 CLI invocation accepted the idempotent
   `start_attempt` duplicate and could run another model request. Fixed by
   rejecting duplicates before driver construction or preflight, with both
   dispatch paths regression-tested.
2. A rejected Phase 1 review recorded its verdict but left both Phase 2 works
   queued. Fixed by closing the exact pair atomically through the validated
   study skip API; a regression test checks both arms are skipped with no
   attempts.
3. Score validators accepted JSON booleans as numeric rubric points. Fixed by
   requiring exact integer values and adding a boolean-point negative test.
4. Preclaim registered protocol refusals lacked a distinct no-attempt closure,
   and post-transport persistence exceptions could leave attempts running.
   These findings remain in progress. The controller is being amended to
   represent a typed preclaim failure without inventing an attempt or review,
   and to recover post-transport persistence errors with terminal failure or
   explicit uncertain-attempt metadata.

The review found no blocker in the inspected global packet embargo, answer /
label / output / revision bindings, ZIP layout, score event linkage or delayed
condition-key export. It did not approve dispatch. Fresh independent review of
the completed amended package and controller remains required.
