import json

import pytest

from ozagia.core.inference_profiles import SCHEMA, load_profiles
from ozagia.harness.agent_service import AgentService
from ozagia.harness.coordinator import Coordinator


def test_sdk_catalog_and_routing(tmp_path, monkeypatch):
    from ozagia.core.inference_profiles import routing, load_setup
    from ozagia.harness.agent_workflow import AgentWorkflow
    from ozagia.harness.terminal_workspace import Workspace
    root = tmp_path / 'repo'
    root.mkdir()
    path = tmp_path / 'routes.json'
    path.write_text(json.dumps(dict(schema=routing.SCHEMA, profiles=[dict(id='a', label='A', model='local/chat')])))
    assert load_profiles(path)['a']['model'] == 'local/chat'
    path.write_text(json.dumps(dict(schema=routing.ROUTES, default='local/chat', roles={},
                                    routes={'design': 'local/design', 'escalation': 'local/review'})))
    path.chmod(0o600)
    with pytest.raises(ValueError, match='outside'):
        load_setup(path, tmp_path)
    monkeypatch.setenv('OZAGIA_INFERENCE_ROUTES', str(path))
    def plan(self, request, **kwargs):
        assert self.model == 'local/design'
        raise ValueError('route observed')
    monkeypatch.setattr(Coordinator, 'plan', plan)
    flow = AgentWorkflow(Workspace(root), 'stub', ['--model', 'local/chat'], lambda *_: None, interactive_routing=True)
    with pytest.raises(ValueError, match='route observed'):
        flow.submit('Design a distributed scheduler')
    path.chmod(0o666)
    with pytest.raises(ValueError, match='operator-owned'):
        flow.submit('Design a distributed scheduler')


def test_profile_revision_tracks_model_selection_and_fences_dispatch(tmp_path):
    catalog = tmp_path / "profiles.json"

    def read(label, model):
        catalog.write_text(json.dumps({"schema": SCHEMA, "profiles": [
            {"id": "review", "label": label, "model": model}]}))
        return load_profiles(catalog)["review"]

    first = read("Review", "provider/first")
    assert read("New label", "provider/first")["revision"] == first["revision"]
    replacement = read("New label", "provider/second")
    assert replacement["revision"] != first["revision"]
    service = AgentService(tmp_path, "fixture", ["--model", "provider/second"], profile=replacement)
    current = service.handle({"protocol": 1, "op": "status"})["inference"]
    assert current == {"model_override": "provider/second", "profile_id": "review",
                       "profile_revision": replacement["revision"], "selection_epoch": service.selection_epoch}
    with pytest.raises(ValueError, match="Inference configuration changed"):
        service.handle({"protocol": 1, "op": "submit_bound", "request": "review",
                        "expected_inference": {**current, "profile_revision": first["revision"]}})
    assert service.active is None


def test_profile_switch_and_rollback_fence_old_reviews_and_refuse_busy_service(tmp_path):
    first = {"id": "first", "model": None, "revision": "1" * 64}
    second = {"id": "second", "model": "provider/second", "revision": "2" * 64}
    service = AgentService(tmp_path, "fixture", [], profiles={"first": first, "second": second}, profile=first)
    original = service.inference()
    switch = {"protocol": 1, "op": "select_inference", "profile_id": "second",
              "profile_revision": second["revision"], "expected_inference": original}
    service.active = ("busy", None)
    with pytest.raises(ValueError, match="active turn"):
        service.handle(switch)
    service.active = None
    selected = service.handle(switch)["inference"]
    assert selected["model_override"] == "provider/second"
    assert service.handle({"protocol": 1, "op": "status"})["previous_inference_profile"] == "first"
    rolled_back = service.handle({**switch, "profile_id": "first", "profile_revision": first["revision"],
                                  "expected_inference": selected})["inference"]
    assert rolled_back["profile_id"] == "first" and rolled_back != original
    with pytest.raises(ValueError, match="Inference configuration changed"):
        service.handle(switch)


def test_saved_opencode_model_persists_and_reset_does_not_revive_old_selection(tmp_path):
    path = tmp_path / 'opencode-model.json'
    service = AgentService(tmp_path, 'fixture', [], model_path=path)
    original = service.inference()
    change = {'protocol': 1, 'op': 'set_opencode_model', 'expected_inference': original,
              'role': 'reviewer', 'model': 'fixture/review'}
    chosen = service.handle(change)['inference']
    restarted = AgentService(tmp_path, 'fixture', [], model_path=path)
    restarted.load_model_selection()
    assert restarted.inference() == chosen
    assert chosen['role_models'] == {'reviewer': 'fixture/review'}
    coordinator = Coordinator('fixture', restarted.role_models, None, None, tmp_path)
    assert coordinator.model_options(coordinator.planner) == ['--agent', coordinator.planner]
    assert coordinator.model_options(coordinator.reviewer) == ['--model', 'fixture/review', '--agent', coordinator.reviewer]
    assert coordinator.model_options(coordinator.options[-1]) == coordinator.options
    with pytest.raises(ValueError, match='configuration changed'):
        restarted.handle(change)
    reset = restarted.handle({**change, 'model': None, 'expected_inference': chosen})['inference']
    assert reset['model_override'] is None and reset != original
    restarted.load_model_selection()
    assert restarted.startup_inference == reset
