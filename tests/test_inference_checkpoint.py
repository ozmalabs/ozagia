import pytest

from ozagia.integrations.ozma.inference_checkpoint import SCHEMA, checkpoint
from ozagia.integrations.ozma._delta.inference_routing import _digest


def test_checkpoint_binds_full_ordered_history_and_is_detached():
    records = [
        {"generation": 2, "point": "p2", "action": "promote"},
        {"generation": 5, "point": "p5", "action": "rollback"},
    ]
    result = checkpoint("mesh-a", 5, "rev-5", records)
    assert result == {
        "schema": SCHEMA,
        "mesh": "mesh-a",
        "generation": 5,
        "revision": "rev-5",
        "count": 2,
        "digest": _digest(records),
    }
    records[0]["action"] = "changed"
    assert result["digest"] == _digest(
        [
            {"generation": 2, "point": "p2", "action": "promote"},
            {"generation": 5, "point": "p5", "action": "rollback"},
        ]
    )


def test_checkpoint_accepts_verified_append():
    original = [{"generation": 2, "point": "p2"}]
    previous = checkpoint("mesh-a", 2, "rev-2", original)
    records = original + [{"generation": 4, "point": "p4"}]
    assert checkpoint("mesh-a", 4, "rev-4", records, previous=previous)["count"] == 2


@pytest.mark.parametrize(
    "records,generation,revision",
    [
        ([{"generation": 2, "point": "p2"}], 1, "rev"),
        ([{"generation": 3, "point": "p3"}, {"generation": 2, "point": "p2"}], 3, "rev"),
        ([{"generation": 1, "point": "p"}, {"generation": 2, "point": "p"}], 2, "rev"),
    ],
)
def test_rejects_invalid_history(records, generation, revision):
    with pytest.raises(ValueError):
        checkpoint("mesh-a", generation, revision, records)


def test_previous_rejects_rollback_truncation_tamper_and_same_generation_change():
    history = [{"generation": 2, "point": "p2"}]
    previous = checkpoint("mesh-a", 2, "rev-2", history)
    for args in [
        ("mesh-a", 1, "rev-1", history),
        ("mesh-a", 3, "rev-3", []),
        ("mesh-a", 3, "rev-3", [{"generation": 2, "point": "altered"}]),
        ("mesh-a", 2, "changed", history),
        ("mesh-a", 2, "rev-2", history + [{"generation": 2, "point": "p3"}]),
    ]:
        with pytest.raises(ValueError):
            checkpoint(*args, previous=previous)


def test_rejects_malformed_independent_previous_checkpoint():
    with pytest.raises(ValueError):
        checkpoint("mesh-a", 3, "rev-3", [], previous={"schema": SCHEMA})
