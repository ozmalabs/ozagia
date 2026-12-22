from ozagia.provider_metrics import reported_tokens


def test_gpu_memory_is_opt_in_and_matches_only_the_current_pid(monkeypatch):
    import os
    from types import SimpleNamespace
    from ozagia.provider_metrics import begin_call

    calls = []

    def sample(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout=f'{os.getpid()+1}, 999\n{os.getpid()}, 7\n')

    monkeypatch.setattr('ozagia.provider_metrics.subprocess.run', sample)
    assert begin_call()({})['gpu_memory_bytes'] is None and not calls
    assert begin_call()({}, gpu=True)['gpu_memory_bytes'] == 7 * 1024 * 1024


def test_reported_tokens_preserve_unknowns_and_reject_invalid_values():
    assert reported_tokens({"prompt_tokens": 12, "completion_tokens": 4}) == {
        "input_tokens": 12, "output_tokens": 4}
    assert reported_tokens({"prompt_tokens": 0}) == {
        "input_tokens": 0, "output_tokens": None}
    assert reported_tokens({"input_tokens": -1, "output_tokens": True}) == {
        "input_tokens": None, "output_tokens": None}
    assert reported_tokens(None) == {"input_tokens": None, "output_tokens": None}
