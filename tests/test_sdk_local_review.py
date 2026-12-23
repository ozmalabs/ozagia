import json
import pytest
from ozagia.integrations.ozma import sdk_local_review as local


@pytest.mark.parametrize(
    "case",
    [
        "ok",
        "redirect",
        "length",
        "function_call",
        "tool_calls",
        "refusal",
        "oversize",
        "echo",
        "missing",
    ],
)
def test_fixed_gateway(monkeypatch, case):
    calls = []

    class Gateway:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("127.0.0.1", 18024, 120)

        def request(self, method, path, body, headers):
            calls.append(path)
            assert method == "POST" and path == "/v1/chat/completions"
            assert headers["Authorization"] == "Bearer sample-key" and b"sample-key" not in body
            assert json.loads(body)["max_tokens"] == 2048

        def getresponse(self):
            return self

        status = 302 if case == "redirect" else 200

        def read(self, size):
            assert size == 65537
            if case == "oversize":
                return b"x" * size
            msg = dict(role="assistant", content="sample-key" if case == "echo" else "report")
            if case in ("function_call", "tool_calls", "refusal"):
                msg[case] = "unexpected"
            return json.dumps(
                dict(
                    choices=[
                        dict(message=msg, finish_reason="length" if case == "length" else "stop")
                    ]
                )
            ).encode()

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(local.http.client, "HTTPConnection", Gateway)
    packet = dict.fromkeys(
        "commit tree results fault_only prior_test addition fixture guarantees reference_model".split(),
        "data",
    )
    callback = local.reviewer(None if case == "missing" else "sample-key")
    assert "sample-key" not in repr(callback)
    if case == "ok":
        assert callback(packet) == "report"
    else:
        with pytest.raises((PermissionError, local.IncompleteReview)):
            callback(packet)
    assert calls == ([] if case == "missing" else ["/v1/chat/completions", "closed"])
