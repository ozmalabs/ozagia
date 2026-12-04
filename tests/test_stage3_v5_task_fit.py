import hashlib
import json
from pathlib import Path

from ozagia.core.outcomes.study_protocol_v4 import study_protocol, validate_static_package

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = study_protocol(5)
PACKAGE = ROOT / PROTOCOL.package_relative


def test_v5_manifest_exact_pin_and_full_package():
    expected_pin = "e07129ba68abf736272f6eb650b6c5b3e3450ef90844fcd7f21c074b7dc6ec0d"
    assert PROTOCOL.manifest_sha256 == expected_pin
    assert not PROTOCOL.live_dispatch_allowed
    package, _ = validate_static_package(
        ROOT, expected_pin, protocol_version=5, full_verification=True
    )
    assert package == PACKAGE


def _case_b_material(phase):
    prompt_bytes = (PACKAGE / f"case-b-phase{phase}-prompt.txt").read_bytes()
    rubric = json.loads((PACKAGE / f"case-b-phase{phase}-rubric.json").read_text())
    assert rubric["prompt_sha256"] == hashlib.sha256(prompt_bytes).hexdigest()
    return prompt_bytes.decode().lower(), rubric


def test_case_b_phase1_knots_satisfy_rest_checks():
    prompt, rubric = _case_b_material(1)
    criteria = {criterion["criterion_id"]: criterion for criterion in rubric["criteria"]}
    assert "knots (the four time/velocity points)" in prompt
    assert "rising segment (slope and interval)" in prompt
    assert "braking segment (slope and interval)" in prompt
    for criterion_id, time, rest_requirement in (
        ("b2_rising", "0", "starts at rest"),
        ("b4_braking", "6T", "ends at rest"),
    ):
        assert f"({time},0)" in criteria["b1_knots"]["required_fields"]
        assert rest_requirement in criteria[criterion_id]["required_fields"]
        assert (
            f"zero velocity at time {time} in KNOTS satisfies {rest_requirement}"
            in criteria[criterion_id]["pass_rule"]
        )


def test_case_b_phase2_requests_every_scored_output():
    prompt, rubric = _case_b_material(2)
    assert "each of the three segments separately" in prompt
    assert "units for each area and for a" in prompt
    assert "sum the three areas to express the total height h" in prompt
    expected_outputs = {
        "b2_initial_triangle": "initial triangle",
        "b2_plateau_rectangle": "plateau rectangle",
        "b2_braking_triangle": "braking triangle",
        "b2_solved_acceleration": "solve for the common acceleration magnitude a",
    }
    scored = {criterion["criterion_id"] for criterion in rubric["criteria"]}
    assert scored == expected_outputs.keys()
    assert all(output in prompt for output in expected_outputs.values())
