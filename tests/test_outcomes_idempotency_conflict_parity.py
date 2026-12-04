from __future__ import annotations

import pytest

from ozagia import outcomes_cli
from ozagia.core.outcomes.errors import OutcomeConflictError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter


def test_reused_work_idempotency_key_conflict_matches_all_local_surfaces(
        tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    state_dir = root / ".ozagia"
    store = OutcomeStore(root, state_dir=state_dir)
    intent_id = store.submit_intent(
        "Keep idempotent work creation consistent",
        intent_id="work-idempotency-parity")["intent_id"]
    store.add_work(intent_id, "Original item", work_id="original-work",
                   idempotency_key="shared-work-create")
    cursor = store.materialize().cursor

    with pytest.raises(OutcomeConflictError) as direct:
        store.add_work(intent_id, "Different item", work_id="direct-conflict",
                       idempotency_key="shared-work-create")
    with pytest.raises(OutcomeConflictError) as manual:
        ManualOutcomesAdapter(store).add_work(
            intent_id, "Different item", work_id="manual-conflict",
            idempotency_key="shared-work-create")

    cli_exit = outcomes_cli.main([
        "work-add", "--intent", intent_id, "--title", "Different item",
        "--work-id", "cli-conflict", "--idempotency-key",
        "shared-work-create", "--root", str(root), "--state-dir",
        str(state_dir), "--json",
    ])
    cli_error = capsys.readouterr().err

    tools = {spec["name"]: handler for spec, handler in outcomes_tools(store)}
    mcp = tools["outcomes_work_add"]({
        "intent_id": intent_id, "title": "Different item",
        "work_id": "mcp-conflict", "idempotency_key": "shared-work-create",
    })

    assert direct.value.code == manual.value.code == "outcomes.conflict"
    assert cli_exit == 2
    assert "outcomes.conflict" in cli_error
    assert mcp["ok"] is False
    assert mcp["code"] == direct.value.code
    state = store.materialize()
    assert state.cursor == cursor
    assert set(state.work) == {"original-work"}
