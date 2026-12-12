from ozagia.eval.restored_receipt import next_action


def test_next_action_varies_only_the_receipt_and_counterbalances(monkeypatch):
    prompts = []

    def call(method, url, **kwargs):
        body = kwargs['body']
        prompts.append(body)
        shown = '[ozagia]' in body['messages'][-1]['content']
        message = ({'content': 'Verified.'} if shown else
                   {'tool_calls': [{'function': {'name': 'read'}}]})
        return {'choices': [{'message': message, 'finish_reason': 'stop' if shown else 'tool_calls'}]}

    monkeypatch.setattr('ozagia.eval.restored_receipt.http_json', call)
    source = [{'role': 'user', 'content': 'Repair it'}, {'role': 'tool', 'content': 'Restored'}]
    rows = next_action(source, {'verified': True, 'cached': True}, base_url='http://example.invalid',
                       key=None, repeats=2)
    assert source[-1]['content'] == 'Restored'
    assert [row['finished'] for row in rows] == [False, True, True, False]
    assert [row['tools'] for row in rows] == [['read'], [], [], ['read']]
    assert all(body['messages'][0] == source[0] for body in prompts)
    assert prompts[0] == prompts[3]
    assert prompts[1] == prompts[2]
