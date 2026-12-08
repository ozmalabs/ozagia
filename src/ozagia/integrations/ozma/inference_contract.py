"""Compatibility imports for the optional Ozma SDK graph-only contract."""

try:
    from ozma_sdk.inference_contract import (
        GRAPH_VIEW_SCHEMA,
        MAX_REQUEST_BYTES,
        MAX_RESULT_BYTES,
        REQUEST_SCHEMA,
        RESULT_SCHEMA,
        ContractError,
        replay_disposition,
        request_digest,
        validate_request,
        validate_result,
        view_digest,
    )
except ModuleNotFoundError as exc:
    if exc.name not in {"ozma_sdk", "ozma_sdk.inference_contract"}:
        raise
    raise ImportError(
        "Graph-only Ozma inference requires the optional Ozma SDK. "
        "From an ozmalabs/ozma-sdk checkout, run `python -m pip install ./python`."
    ) from exc

__all__ = [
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
]
