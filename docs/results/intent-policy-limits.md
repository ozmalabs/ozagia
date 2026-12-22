# Intent policy limits

Added typed interpretation for mandatory numeric `budget_cap` ceilings (the
minimum cap wins) and `allowed_destinations` sets (intersection only). Effective
values retain provenance from every contributing mandatory rule. Routing applies
the destination intersection to pinned and candidate deployments and blocks
unknown mandatory locality values. Unsupported route-key schemas remain
non-authorizing; this shadow resolver never reserves or dispatches resources.

For a capped preview, each deployment needs a non-negative `max_cost` upper
bound in the same units as `budget_cap`. Unknown bounds block selection even
for explicit pins. This per-request comparison does not account for outstanding
reservations or establish an aggregate spend limit.

Run `python -m ozagia.intent_preview tests/fixtures/intent_a0.json` to inspect
the six offline decisions. Each row's `model_calls` is a prediction. The
report's `actual_model_calls` stays zero.

Focused checks: `tests/test_intent_policy_limits.py`, `tests/test_intent_a2.py`,
`tests/test_intent_preview_pack.py`.
