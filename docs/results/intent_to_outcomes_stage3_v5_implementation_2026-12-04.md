# Stage 3 v5 offline implementation

Date: 2026-12-04. Status: **implemented; independent exact-hash review
pending. Not registered or dispatch-authorizing.** No primary-journal write or
model request was made.

## Implemented scope

The v5 package is independently versioned and hash-pinned while the existing
v4 registration, replay and artifacts remain unchanged. CASE_B now explicitly
requests plateau velocity, interval, and duration as separate fields, matching
the unchanged rubric criteria. Each call is capped at 8,192 completion tokens;
the six-call aggregate ceiling is 49,152. The versioned lifecycle has a
separate registration/claim/binding/dispatch/skip/score/key-release path.
Production v5 dispatch remains disabled.

The offline tests cover exact request bytes before network access, both arm
orders, Phase 1 review and Phase 2 binding, no-answer terminal skips, no retry,
blinded packet and score gates, delayed condition-key release, changed package
pins, tampered replay, and refusal of generic queue/start/transition paths for
v5 work. They also preserve replay of the existing v4 registration
`or-00000142-db859cce59fa` and its two no-answer packet releases.

## Verification

- `.venv/bin/python -m pytest -q tests/test_eval_resumption.py tests/test_eval_agent.py tests/test_harness_native.py` — **222 passed**.
- `.venv/bin/python -m pytest -q tests/test_outcomes.py tests/test_outcomes_attempt_queue_surfaces.py tests/test_outcomes_cli_attempt.py tests/test_outcomes_expertise.py` — **99 passed**.
- `validate-v5-package` reports protocol version 5, the exact v5 manifest, 8,192 tokens per call and 49,152 total.
- `preview-v5-request` builds the exact CASE_B Phase 1 envelope without network I/O; transport body SHA-256 is `9fd1ea15761b598692790eae68e249d023cb35186f6dd1f750c45e2eb0c5e4e1`.
- Both the v4 and v5 package manifests pass all 29 file checks; full Ruff and `git diff --check` pass.

| Artifact | SHA-256 |
| --- | --- |
| v5 package manifest | `a95f856b0dbf1db2f7abe4f6278ead635a5d48a75dbbb8c33dcc8d39f7693a07` |
| protocol registry | `a0d5d9150a7eec4633054f947689cf60ac1b5b1eab7a24bd010abe75d09b3a57` |
| controller and CLI | `6a0df5e126687c746d2a669c594321218977144550186b1cfa4146e467cad65c` |
| canonical store | `47e75e22743f2a820ea7f07899e455eefc0b987b745d82655c4000b5cabdd026` |
| replay validation | `da9a2611ce7d4c52735e31b68f6ab7301ab8cf72ed97007c1aa59da9671c02d0` |
| resumption tests | `5e2a351af23a86d3fab5a0c4cb2be5858506548485b79898fb8e8303586e9cca` |

This implementation does not establish task-fit or scoring validity for a
future run, explain the prior CASE_A empty response, authorize registration,
or authorize a model call. A fresh independent exact-hash review must pass
before preparing a new registration; live dispatch remains separately gated.
