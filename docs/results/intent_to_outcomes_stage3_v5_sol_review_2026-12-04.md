# Stage 3 v5 independent Sol review · 2026-12-04

**Verdict: revisions required before preregistration.** This review covered
manifest `e07129ba68abf736272f6eb650b6c5b3e3450ef90844fcd7f21c074b7dc6ec0d`.
All 29 listed files matched and the manifest covered the package inventory.
The v4 manifest also verified at
`7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80`.
No live model call, journal mutation or registration was made.

## Findings

1. **CASE_B can pass without the requested height equation.** Its prompt asks
   for three component areas, their sum as an equation for `h`, a solved `a`,
   and a compact derivation. The rubric scored only the three areas and `a`.
   A read-only scorer reproduction accepted 4/4 and `passed=true` with no
   summed equation or working.
2. **The HTTP read is byte-bounded but not a hard total-deadline read.** The
   opener receives the remaining deadline, but a paced response can continue
   sending data within each socket inactivity timeout. The model session
   checks the absolute deadline only after the helper returns. A fake-clock
   reproduction returned successfully at simulated time 1000 with a 300
   second opener timeout.
3. **A nonempty response can be accepted without a successful completion.**
   `_text_answer` accepted assistant text with a missing finish reason and
   with `finish_reason="cancelled"`.
4. **Replay did not recompute v5 Phase 1 request pins.** Altering the CASE_A
   request-body SHA caused write-time registration validation to reject the
   record, while `validate_registration_for_replay` accepted it.
5. **Registration lacked the dispatch path's review hold.** v5 dispatch is
   disabled, but `commit_study_registration` accepted any nonempty approval
   reference and had no requirement for current exact-hash review approval.

The exact focused suite passed **131 tests**:

```sh
env -u OZAGIA_EVAL_LIVE .venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_stage3_v5_task_fit.py tests/test_eval_resumption.py \
  tests/test_harness_native.py
```

Four independent read-only reproductions were run separately from that suite.
Scoped Ruff passed. The review requested that the CASE_B completeness rule be
put in a successor package, response reads use an enforced total deadline and
require a positive completion status, replay derive Phase 1 pins from frozen
inputs, and preregistration remain blocked until exact package/controller
review is complete.

## Reviewed source snapshot

| File | SHA-256 |
|---|---|
| `src/ozagia/core/outcomes/study_protocol_v4.py` | `afc22824fef48a13cec7b50b7ab348665f4bbcc41185ab2717c5f9432216dde8` |
| `src/ozagia/core/outcomes/store.py` | `a6e3985c2bc5bde6e205d896b85b57fe490c24e99434d67f405ab843713a214e` |
| `src/ozagia/core/outcomes/state.py` | `2e7b93765d666a7c00fa4a53ca327d64b657138642ccbc05fbb3a8817da90c77` |
| `src/ozagia/core/outcomes/records.py` | `95216a18c11429e618e921897a32d3e4b3e03be100b9d73d16dee5330f4aa195` |
| `src/ozagia/eval/resumption.py` | `c39d18bf1037bd8edaba4fbef1d75838fc555bb9eeb23d6f9072655270e6533f` |
| `src/ozagia/eval/agent.py` | `e5706e6259380efed4fdbdb754e4e89228789023c7cd721589a6f72d028a9fd0` |
| `src/ozagia/harness/native.py` | `62a09b7c7d71113aedfd5e52aae0dc6ab685722a6d932800739791f4ad1da51c` |
| `tests/test_eval_resumption.py` | `56347e7443bbf0fdf63788509b18d3f461565875abf202aa32d15149b0a396bb` |
| `tests/test_harness_native.py` | `0f7d65e99f6b4d8aa40084d73f8b4381f0b5bfd7a3ef232db881bae513215b30` |
| `tests/test_stage3_v5_task_fit.py` | `c81f66a5b6d2e90b5e078ca287e27ad0e4462eafc309d4542648549f2cf079c7` |

The v5 package has since been revised offline: the CASE_B height equation is
now a required scoring criterion, and replay now recomputes Phase 1 request
hashes from the pinned package. The current manifest digest is recorded in
`study_protocol_v4.py`. This review does **not** approve that successor package
or the changed controller. A fresh exact-hash Sol review and the existing
approval gates are still required before registration or dispatch.
