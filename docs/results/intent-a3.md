# A3 local assignment prototype

Implemented an opt-in SQLite reservation/receipt boundary for a single local,
zero-cost, read-only question. The owner requires explicit current authority,
locality, opt-in, non-revocation, policy and catalog route evidence. Reservations
are committed before calling the injected disposable local driver. Lost driver
acknowledgements remain unresolved and recovery never replays them.

Focused tests: `python -m pytest -q tests/test_intent_a3.py`.

## Integration and release blockers

- This isolated owner is not wired to an actual host authority/consent source;
  fabricated caller-supplied `Authority` is not production authorization.
- The driver is injected and is not the existing inference SDK/host dispatch
  owner. The prototype cannot enforce live policy revocation during execution.
- Budget support is intentionally limited to declared zero-cost work; no real
  spend reservation, timeout cancellation, or cost reconciliation is present.
- Unknown reservations require owner-backed reconciliation; no such owner API
  exists here. Reservation expiry does not imply the effect did not happen.
- No headless/interactive parity or production dispatch enablement is claimed.
  Keep all switches off pending authority, evidence, recovery, and independent
  qualification integration.
