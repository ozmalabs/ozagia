# U2 isolated intent bridge results

**Status: focused local checks passed; test-only, not a production integration.**

`tests/test_intent_u2.py` uses `IntentBridge` to validate the U1 project-decision intent/admission and capture a typed confirm event with generation, operation identity, target and revision. Its callback reaches the real canonical `OutcomeStore` gate decision implementation on a disposable temporary project. The normal console owner’s local-token path requires a terminal confirmation; this browser-event harness uses an explicit event as its test consent and calls the same canonical `decide_gate` writer directly. It does not claim that browser confirmation is authorized by the current console route.

Verified: stale generation/revision and post-revocation events cause zero journal writes; duplicate confirmation cannot create a second record; a lost-before-owner reply leaves no decision and permits retry only after journal inspection; a lost-after-commit/remount observes exactly one decision in canonical state. Tests use synthetic IDs and a temporary journal. No production route, assets, SDK dependency, deployment or real project state changed.

Boundary: the current console route’s unsigned local-token path requires an interactive TTY; U2 does not bypass that path or establish browser assurance. The test harness’s journal inspection is not a shipped operation-status API. A general owner bridge needs a defined durable operation identity/status contract before it can represent unknown/reconcile safely across processes. The Svelte source is not changed; existing `InterfaceIntentAdapter` semantics were used as the event shape reference, not browser-e2e verified against the Python owner.

## U3 integration

U3 must retain the Python owner as sole writer, define and verify a host-independent application operation contract, and map an owner-issued opaque binding/receipt to it. Reconcile pending operation IDs from owner state before retry across remount/reconnect; do not infer absent from transport failure. Demonstrate fresh principal/project/gate/revision/authority checks at dispatch, exact review binding and assurance suitable for browser interaction, revocation during in-flight requests, and parity across Svelte/native/Ratatui/Leptos/CLI. Keep route enablement separately gated and default-off. Do not treat this focused disposable test as production authorization evidence.

Focused verification: `./.venv/bin/python -m pytest -q tests/test_intent_u2.py` — **5 passed**.
