import json

from ozagia.harness.project_runner import mesh_requests, worker_telemetry
from ozagia.harness.split_project_runner import worker_telemetry as split_worker_telemetry


def test_mesh_requests_accepts_ordered_bounded_lowercase_ids():
    values = [f"{index:032x}" for index in range(32)]
    assert mesh_requests(values) == values
    assert mesh_requests([]) == []


def test_mesh_requests_rejects_malformed_or_oversized_lists():
    valid = "a" * 32
    for value in (
        None,
        "[]",
        [valid] * 2,
        [valid.upper()],
        ["g" * 32],
        [valid[:-1]],
        [valid] * 33,
        [valid, 1],
    ):
        assert mesh_requests(value) is None


def test_worker_telemetry_carries_mesh_requests_in_order(tmp_path):
    worker_id = "worker-one"
    values = ["1" * 32, "2" * 32]
    (tmp_path / f"{worker_id}.json").write_text(json.dumps({"mesh_requests": values}))
    actual = worker_telemetry(tmp_path, worker_id, "done")
    assert actual["worker_id"] == worker_id
    assert actual["status"] == "done"
    assert actual["mesh_requests"] == values


def test_split_telemetry_filters_invalid_mesh_requests():
    valid = split_worker_telemetry({"worker_id": "w", "mesh_requests": ["a" * 32, "b" * 32]})
    assert valid["mesh_requests"] == ["a" * 32, "b" * 32]
    invalid = split_worker_telemetry({"worker_id": "w", "mesh_requests": ["A" * 32]})
    assert "mesh_requests" not in invalid
    assert invalid['mesh_requests_invalid'] is True
    oversized = split_worker_telemetry({'mesh_requests': [f'{i:032x}' for i in range(33)]})
    assert oversized == {'mesh_requests_invalid': True}
