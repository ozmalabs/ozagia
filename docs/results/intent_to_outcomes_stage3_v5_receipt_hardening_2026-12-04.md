# Stage 3 v5 receipt and bounded-input hardening

**2026-12-04 · Offline controller only. Live dispatch remains disabled.**
This update supersedes the initial v5 implementation snapshot's claim that
review was still pending, while preserving the independent-review limitation
below. No primary-journal registration or model request was made in this work.

## Changes

- Generic attempt finish no longer accepts a caller-supplied native receipt.
  V5 completion uses a separate controller method and replay rejects receipt
  fields on non-v5 attempts.
- V5 start replay requires the two exact SHA-256 request pins. Before any
  driver is created, the controller compares the locked start record's pins
  with its freshly assembled envelope and transport body.
- Success receipts bind one current-revision model-output evidence record to
  the registration, request hashes, and content-addressed artifact. Finish
  checks the artifact through a bounded, no-follow regular-file read, strict
  UTF-8 decoding, and the 1 MiB cap. Phase 2 continuation review, binding,
  claim, and dispatch paths use the same cap for v5.
- Failure receipts are phase-specific. Generic interruption cannot
  terminalize a running v5 attempt. Request mismatch and persistence failure
  follow the normal failure or uncertainty-receipt recovery path.
- A nonempty response terminated by the native `length` finish reason remains
  a failure; a regression test covers the partial-text case.

## Verification

- `.venv/bin/python -m py_compile src/ozagia/eval/resumption.py src/ozagia/core/outcomes/store.py src/ozagia/core/outcomes/state.py` — passed.
- Focused resumption, outcomes, interruption, and native harness suites — **196 passed**.
- Independent Sol review — **15 focused controller tests passed**; the current
  primary journal replayed all 177 records including the existing v4
  registration. The reviewer also fault-injected a pre-driver request
  mismatch and a failure-evidence append error; the first closed and skipped
  the v5 pair without constructing a driver, while the second left a durable
  uncertainty receipt and did not dispatch.
- Full Ruff, generated docs (47 pages), and `git diff --check` — passed.
- The current-tree repository-wide suite after this hardening passed **8,321
  tests, 40 skipped, and 6 multiprocessing fork deprecation warnings** in
  948.96 seconds on Python 3.14.8. The target-enabled remote executor suite
  separately passed **20 tests** against `matt@192.168.40.19`.

## Live-readiness limitation

V5 remains disabled in the protocol registry. Replay binds a finish receipt to
the exact request hashes in the canonical attempt-start record, and the store
validates those hashes against the frozen package when that start is appended.
Replay does not independently recompute those hashes from earlier registration
or runtime-binding artifacts. A fresh exact-hash design review should decide
whether to add those earlier pins to the canonical registration/binding
records before v5 preregistration. This offline lifecycle evidence does not
authorize a registration, model call, or Stage 3 exit.

| Artifact | SHA-256 |
| --- | --- |
| `src/ozagia/eval/resumption.py` | `6973e551bf148ff905937074c58e6b8a1aeeb4416c06853f81d2170267e79dd1` |
| `src/ozagia/core/outcomes/store.py` | `5d1a47fb517885080d7e415a8ef41dc78331f4a99be2a65e0bd0e0f2983a2996` |
| `src/ozagia/core/outcomes/state.py` | `7c5f654d508ea10c093eddb19e710d76a64069d4d93ec18f69331d66649198c6` |
| `src/ozagia/core/outcomes/study_protocol_v4.py` | `599de87b2fd2742ede6f1e2486fe522beec8d14c8d2a574b3b17d8fb34e7574e` |
| `tests/test_eval_resumption.py` | `d604fb0baefb945a61d8f6f650384cf48300655649bd7c81bf2ac0976e1e1280` |
| `tests/test_harness_native.py` | `c3f0fb32deed1b2212366b3e27ce6f39386588d1f3463af39327692998a671eb` |
| v5 package manifest | `a95f856b0dbf1db2f7abe4f6278ead635a5d48a75dbbb8c33dcc8d39f7693a07` |
