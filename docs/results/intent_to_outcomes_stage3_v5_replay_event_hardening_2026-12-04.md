# Stage 3 v5 runtime binding replay · 2026-12-04

V5 runtime binding commits use `study.runtime_binding_committed` with payload schema `ozagia.outcomes.study_runtime_binding_committed.v1`. The event projects into the existing evidence collection. Its payload contains the canonical runtime binding object, whose UTF-8 SHA-256 must match the evidence digest and the `study/sha256/<digest>` reference. Replay derives both arms’ envelope and body hashes from that object and checks the evidence summary against them. A v5 Phase 2 start must reference this event and match its arm’s derived hashes.

V4 continues to use `evidence.recorded` with its original payload and idempotency fingerprint. Generic runtime-binding evidence from the earlier v5 development format cannot authorize a v5 Phase 2 start. The journal envelope and its previous-record hash are unchanged. The event, embedded binding and attempt request pins are covered by the journal hash chain. The chain provides consistency relative to trusted journal history. An actor who can replace the canonical artifact identity and recompute the entire chain can construct another internally consistent history.

The regression rebuilds the affected record IDs, hashes and previous-record links after changing the binding’s copied request hash and the matching attempt-start hash. It also tests a change to the embedded canonical data with the original artifact digest, and downgrade to generic evidence. Replay succeeds after local artifact removal for a valid history. Dispatch still uses the artifact-backed checks before an actual claim. The tests use temporary journals and intercepted model transport.

The resumption and outcome journal suites passed 161 tests in 393.37 seconds with the three forgery variants collected separately. The final consolidated regression ran all three variants in one test and passed in 25.33 seconds. Scoped Ruff and `git diff --check` passed.

## Verified source hashes

| File | SHA-256 |
|---|---|
| `src/ozagia/core/outcomes/records.py` | `95216a18c11429e618e921897a32d3e4b3e03be100b9d73d16dee5330f4aa195` |
| `src/ozagia/core/outcomes/state.py` | `2e7b93765d666a7c00fa4a53ca327d64b657138642ccbc05fbb3a8817da90c77` |
| `src/ozagia/core/outcomes/store.py` | `a6e3985c2bc5bde6e205d896b85b57fe490c24e99434d67f405ab843713a214e` |
| `src/ozagia/eval/resumption.py` | `c39d18bf1037bd8edaba4fbef1d75838fc555bb9eeb23d6f9072655270e6533f` |
| `tests/test_eval_resumption.py` | `56347e7443bbf0fdf63788509b18d3f461565875abf202aa32d15149b0a396bb` |
