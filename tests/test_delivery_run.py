from ozagia.integrations.ozma import delivery_run, sdk_events


def test_bounded_listener_environment(monkeypatch):
    for name in ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_CONFIG_DIR', 'OZAGIA_EVAL_LIVE', 'OZAGIA_STATE_DIR',
                 'SSH_AUTH_SOCK', 'GIT_DIR', 'GIT_WORK_TREE', 'PYTHONPATH', 'GIT_ASKPASS'):
        monkeypatch.setenv(name, 'placeholder')
    env = delivery_run.environment()
    assert 'placeholder' not in env.values()
    assert env['GIT_TERMINAL_PROMPT'] == '0' and env['CARGO_NET_OFFLINE'] == 'true'
    assert env['CARGO_BUILD_JOBS'] == '1'
    reader = delivery_run.environment(reader=True)
    assert reader['GH_CONFIG_DIR'] == 'placeholder'
    assert not {'SSH_AUTH_SOCK', 'GIT_DIR', 'OZAGIA_STATE_DIR', 'GIT_ASKPASS', 'PYTHONPATH'} & reader.keys()


def test_listener_pins_delivery_modules():
    paths = {p.name for p in sdk_events._listener_sources()}
    assert {'catalog_follow.py', 'delivery_intake.py', 'interaction_delivery.py', 'private_merge.py',
            'catalog_records.py', 'delivery_maintenance.py', 'sdk_history_check.py', 'sdk_premerge.py'} <= paths
