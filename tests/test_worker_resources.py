from ozagia.provider_metrics import RESOURCE_KEYS, WorkerResourceHistory

def test_registered_worker_resource_projection(tmp_path):
    import json
    from ozagia.core.outcomes import OutcomeStore
    from ozagia.core.project_registry import add_project
    from ozagia.studio_feed import publish
    from ozagia.provider_metrics import begin_call
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('private', intent_id='i')
    store.link_project('i', 'demo')
    store.add_work('i', 'work', work_id='w')
    store.start_attempt('i', 'w', attempt_id='a', worker_ref='private-worker')
    path = publish(tmp_path, 'demo', once=True)
    worker, = [n for n in json.loads(path.read_bytes())['graph']['nodes'] if n['kind'] == 'worker']
    history = WorkerResourceHistory()
    history(worker['id'], begin_call()({'prompt_tokens': 12}))
    publish(tmp_path, 'demo', once=True, worker_resources=history.latest)
    nodes = json.loads(path.read_bytes())['graph']['nodes']
    measured, = [n for n in nodes if 'resources' in n]
    assert measured['id'] == worker['id'] and 'private-worker' not in path.read_text()
    assert measured['resources']['input_tokens'] == 12
    assert measured['resources']['gpu_memory_bytes'] is None
    assert measured['resources']['thread_cpu_ns'] >= 0


def test_history_is_bounded_thread_safe_and_sanitized():
    history = WorkerResourceHistory(max_workers=2, history_per_worker=2)
    history('visible-worker-a', {'thread_cpu_ns': 12, 'input_tokens': True,
                                 'secret': 'do not retain'})
    result = history.latest('visible-worker-a')
    assert tuple(result) == RESOURCE_KEYS
    assert result == {'thread_cpu_ns': 12, 'process_peak_rss_bytes': None,
                      'gpu_memory_bytes': None, 'input_tokens': None,
                      'output_tokens': None}
    for i in range(5):
        history('visible-worker-a', {'thread_cpu_ns': i})
    history('visible-worker-b', {})
    history('visible-worker-c', {})
    assert history.latest('visible-worker-a') is None
    assert history.latest('visible-worker-c') == dict.fromkeys(RESOURCE_KEYS)
    assert history.latest('visible-worker-b') == dict.fromkeys(RESOURCE_KEYS)
