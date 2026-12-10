import pytest


def test_legacy_inference_contract_reexports_sdk() -> None:
    pytest.importorskip("ozma_sdk")
    from ozma_sdk import inference_contract as sdk

    from ozagia.integrations.ozma import inference_contract as legacy

    for name in (
        "GRAPH_VIEW_SCHEMA",
        "MAX_REQUEST_BYTES",
        "MAX_RESULT_BYTES",
        "REQUEST_SCHEMA",
        "RESULT_SCHEMA",
        "ContractError",
        "replay_disposition",
        "request_digest",
        "validate_request",
        "validate_result",
        "view_digest",
    ):
        assert getattr(legacy, name) is getattr(sdk, name)
