# Stage 2 manual evidence revision parity

The manual adapter's `record_evidence` method defaulted
`require_current_revision` to false, even though the CLI and MCP surfaces
always require current-revision evidence. The manual method also allowed a
caller to explicitly disable that guard. This could attach evidence to an old
intent revision through the adapter, leaving all state writes in the canonical
journal but weakening the cross-surface contract.

The adapter now defaults the guard to true and rejects an explicit false
value. Its call into `OutcomeStore.record_evidence` always enables the
current-revision check. A focused regression verifies stale revision evidence
and a requested guard downgrade both refuse without appending a record.
Existing manual evidence/idempotency coverage remains passing.

Verification on 2026-12-02:

- `.venv/bin/python -m pytest -q tests/test_outcomes_manual_adapter.py tests/test_outcomes_mixed_domain.py`: **10 passed**.
- Scoped Ruff for `manual.py` and `test_outcomes_manual_adapter.py`: clean.
- `git diff --check`: clean.

This closes one local evidence-write parity gap only. Manual respondent labels
remain unauthenticated; broader CLI/MCP/manual mutation/error parity, the
conversational harness lifecycle, and organization identity/policy remain open.
The change preserves the single canonical outcomes journal and existing gate
approval rules; it does not add an approval path.

**Later provenance disposition (2026-12-02).** The current-revision guard
described above was not sufficient: caller-supplied refs and actor labels were
still unauthenticated. `ManualOutcomesAdapter.record_evidence` now refuses
caller claims entirely. Local operator claims must use the TTY-confirmed CLI;
the raw store writer is reserved for trusted internal integrations. Focused
manual/CLI tests now verify no journal append and refusal to finish an attempt
with a forged evidence reference.
