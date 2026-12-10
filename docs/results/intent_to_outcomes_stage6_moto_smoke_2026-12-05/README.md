# Preliminary Moto EC2 smoke (superseded)

This earlier smoke produced a successful emulator lifecycle journal before
the adapter checked the returned private-interface subnet and security-group
configuration. It is retained for chronology, but the authoritative run is the
stricter [v3 smoke](../intent_to_outcomes_stage6_moto_smoke_v3_2026-12-05/README.md),
which also checks the no-public-IP policy and includes the final pre-create
reconciliation fix. The [v2 incident](../intent_to_outcomes_stage6_moto_smoke_v2_2026-12-05/README.md)
records the duplicate-create failure found while strengthening recovery.
