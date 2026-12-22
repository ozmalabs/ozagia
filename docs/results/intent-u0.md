# U0 project decision owner baseline

## Scope and method

Traced `web/src/components/ops/EvidenceAndGates.svelte` through `POST /api/decision/record` to `src/ozagia/console.py::_record_project_decision`, then through `core.outcomes.gates.decide_gate` to the canonical `OutcomeStore` journal. Added an HTTP-level test using the actual console route, a temporary project root and synthetic gate/intent data. No production route, generated asset, SDK dependency, or external project state was changed.

The console validates the request shape, project/intent/gate IDs, revision, decision, non-empty detail and idempotency key. It requires the gate to belong to the intent, the exact current revision, and an active project link. Only a pending current gate can newly be decided. Signed callers additionally get current assurance-policy evaluation, exact binding digest/version validation, reauthentication and, for physical assurance, WebAuthn verification. The local-token path requires the existing terminal confirmation phrase. The endpoint records a decision; it does not execute downstream work.

## Disposable owner trace

`tests/test_console_project_workflow.py::test_project_link_and_gate_decision_keep_canonical_boundaries` exercises the real console/server boundary using a disposable project root: active linking, refusal without an interactive terminal phrase, then terminal-confirmed decision and one canonical decision record. The new U0 test asserts the sanitized trace fixture contract. Existing OIDC tests cover signed approver/assurance and stale binding behavior. No secrets, real users, private paths, or production identifiers are captured.

The unauthorized and stale rows summarize existing OIDC tests and owner checks; they are not represented as newly executed traces by this U0 test. Lost reply was analyzed from the owner/idempotency contract rather than induced at the HTTP boundary.

## Recovery gaps / next gates

- The route exposes no demonstrated dedicated operation-status query or durable client-visible `unknown` state. A caller must not infer success or failure from a dismissed dialog/transport error.
- Exact retry is supported by the owner’s recorded-decision behavior and idempotency, but changed arguments or a changed key after an ambiguous response need explicit reconciliation semantics.
- U1 should make target/task/revision binding and unknown outcome explicit; stale or insufficient host evidence must refuse deterministically.
- U2 should use isolated equivalent state and test disconnect before/after commit, reconnect, duplicate events, remount, revocation and changed review inputs. Verify exactly one record and zero unintended effects; keep unresolved operations read-only.
- The browser’s generic confirmation is not the local owner’s terminal phrase or signed OIDC assurance. Preserve the distinction and do not enable a new writer on this baseline alone.

## Test

Run: `python -m pytest -q tests/test_intent_u0.py tests/test_console_project_workflow.py`.
