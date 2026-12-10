# Stage 6 Moto duplicate-create recovery incident

This failed Moto Server 5.2.6 run exposed an adapter recovery gap. A create
reached Moto, but validation failed before its provider receipt was journaled.
Retrying provision did not first inspect by ownership tags; Moto returned two
instances for the same `ClientToken`. The adapter detected the duplicate and
failed closed. It left the capacity reservation active and wrote no release
receipt.

Both exact tagged emulator instances were terminated directly, and Moto
confirmed both as `terminated`. The adapter reservation intentionally remains
held in the retained journal because no single resource could be adopted and
no adapter release receipt exists. This is incident and cleanup evidence, not
a successful lifecycle receipt. The adapter was changed to query owned
resources before every create attempt; the subsequent [v3 smoke](../intent_to_outcomes_stage6_moto_smoke_v3_2026-12-05/README.md)
passed its lost-response reconciliation path.

See [incident details](incident.json) and the [replay-valid journal](state/journal.jsonl).
