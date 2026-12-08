import io
import json
from urllib.error import HTTPError

import pytest

from ozagia.integrations.outcomes import tracker


@pytest.mark.parametrize(('provider', 'url', 'api', 'payload'), [
    ('github', 'https://github.com/example/app/pull/42',
     'https://api.github.com/repos/example/app/pulls/42',
     {'id': 42, 'title': 'Release fix', 'state': 'open', 'updated_at': 'rev2'}),
    ('jira', 'https://example.atlassian.net/browse/REL-42',
     'https://example.atlassian.net/rest/api/3/issue/REL-42?fields=summary,status,updated',
     {'id': '42', 'fields': {'summary': 'Release fix', 'status': {'name': 'open'}, 'updated': 'rev2'}}),
])
def test_tracker_get(provider, url, api, payload, monkeypatch):
    monkeypatch.setenv('OZAGIA_JIRA_ORIGIN', 'https://example.atlassian.net')
    monkeypatch.setenv('OZAGIA_JIRA_EMAIL', 'reader@example.com')
    monkeypatch.setenv('OZAGIA_JIRA_TOKEN', 'test')

    class Stub:
        def open(self, request, timeout):
            assert request.full_url == api
            assert request.get_method() == 'GET'
            assert timeout == 10
            return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(tracker, 'build_opener', lambda *_: Stub())
    assert tracker.read_item(provider, url) == tracker.TrackerItem('42', 'Release fix', 'open', 'rev2')


@pytest.mark.parametrize('status', [401, 403])
@pytest.mark.parametrize('operation', ['item', 'comment'])
def test_read_denied(monkeypatch, status, operation):
    item = 'https://github.com/example/app/issues/42'

    class Stub:
        def open(self, request, timeout):
            assert request.get_method() == 'GET'
            raise HTTPError(request.full_url, status, 'Denied', {}, io.BytesIO())

    monkeypatch.setattr(tracker, 'build_opener', lambda *_: Stub())
    with pytest.raises(tracker.TrackerError, match='read denied'):
        if operation == 'item':
            tracker.read_item('github', item)
        else:
            tracker.read_comment('github', item, item + '#issuecomment-13')


@pytest.mark.parametrize(('provider', 'item', 'permalink', 'message'), [
    ('github', 'https://github.com/example/app/issues/42',
     'http://github.com/example/app/issues/42#issuecomment-13', 'same tracker item'),
    ('github', 'https://github.com/example/app/issues/42',
     'https://github.com/example/app/issues/43#issuecomment-13', 'same tracker item'),
    ('jira', 'https://example.atlassian.net/browse/REL-42',
     'https://other.atlassian.net/browse/REL-42?focusedCommentId=13', 'same tracker item'),
    ('jira', 'https://example.atlassian.net/browse/REL-42',
     'https://example.atlassian.net/browse/REL-42?focusedCommentId=13#comment-14', 'comment permalink'),
])
def test_invalid_comment_permalink_does_not_start_read(monkeypatch, provider, item, permalink, message):
    def unexpected_opener(*_):
        pytest.fail('Invalid permalink should be rejected before opening a connection')

    monkeypatch.setattr(tracker, 'build_opener', unexpected_opener)
    monkeypatch.setenv('OZAGIA_JIRA_ORIGIN', 'https://example.atlassian.net')
    with pytest.raises(tracker.TrackerError, match=message):
        tracker.read_comment(provider, item, permalink)


def test_github_comment_belongs_to_the_linked_item(monkeypatch):
    item = 'https://github.com/example/app/pull/42'
    data = {'id': 13, 'body': 'Update', 'issue_url': 'https://api.github.com/repos/example/app/issues/42'}

    def get(request):
        assert request.full_url == 'https://api.github.com/repos/example/app/issues/comments/13'
        assert request.get_method() == 'GET'
        return data

    monkeypatch.setattr(tracker, '_get', get)
    assert tracker.read_comment('github', item, item + '#issuecomment-13') == 'Update'
    data['issue_url'] = 'https://api.github.com/repos/example/app/issues/43'
    with pytest.raises(tracker.TrackerError, match='different GitHub item'):
        tracker.read_comment('github', item, item + '#issuecomment-13')


def test_jira_rich_text_comment_is_compared_only_when_plain(monkeypatch):
    item = 'https://example.atlassian.net/browse/REL-42'
    monkeypatch.setenv('OZAGIA_JIRA_ORIGIN', 'https://example.atlassian.net')
    text = {'type': 'text', 'text': 'Update'}

    def get(request):
        assert request.full_url == 'https://example.atlassian.net/rest/api/3/issue/REL-42/comment/13'
        return {'id': '13', 'body': {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [text]}]}}

    monkeypatch.setattr(tracker, '_get', get)
    url = item + '?focusedCommentId=13'
    assert tracker.read_comment('jira', item, url) == 'Update'
    text['marks'] = [{'type': 'strong'}]
    with pytest.raises(tracker.TrackerError, match='cannot be compared'):
        tracker.read_comment('jira', item, url)
