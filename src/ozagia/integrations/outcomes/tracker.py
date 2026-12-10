"""Explicit, read-only GitHub and Jira item observations for the local UI."""
from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class TrackerError(ValueError):
    """The tracker could not provide an observation."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class TrackerItem:
    item_id: str
    title: str
    state: str
    revision: str


def _request(provider: str, url: str) -> Request:
    parsed = urlsplit(url)
    headers = {'Accept': 'application/json'}
    if provider == 'github':
        match = re.fullmatch(r'/([\w.-]+)/([\w.-]+)/(issues|pull)/([1-9][0-9]*)/?',
                             parsed.path, re.ASCII)
        if parsed.netloc != 'github.com' or not match:
            raise TrackerError('Use a github.com issue or pull request URL.')
        owner, repo, kind, number = match.groups()
        if owner in {'.', '..'} or repo in {'.', '..'}:
            raise TrackerError('Invalid GitHub repository.')
        collection = 'pulls' if kind == 'pull' else 'issues'
        api_url = f'https://api.github.com/repos/{owner}/{repo}/{collection}/{number}'
        if token := os.environ.get('OZAGIA_GITHUB_TOKEN'):
            headers['Authorization'] = f'Bearer {token}'
    elif provider == 'jira':
        origin = os.environ.get('OZAGIA_JIRA_ORIGIN', '').rstrip('/')
        if not origin or origin != f'https://{parsed.netloc}':
            raise TrackerError('Set OZAGIA_JIRA_ORIGIN to the HTTPS origin of this Jira site.')
        match = re.fullmatch(r'/browse/([A-Z][A-Z0-9_]*-[1-9][0-9]*)/?', parsed.path)
        if not match:
            raise TrackerError('Use a Jira issue URL ending in /browse/PROJECT-123.')
        api_url = (f'{origin}/rest/api/3/issue/{quote(match[1])}'
                   '?fields=summary,status,updated')
        email, token = os.environ.get('OZAGIA_JIRA_EMAIL'), os.environ.get('OZAGIA_JIRA_TOKEN')
        if bool(email) != bool(token):
            raise TrackerError('Set both OZAGIA_JIRA_EMAIL and OZAGIA_JIRA_TOKEN for authenticated reads.')
        if email and token:
            auth = base64.b64encode(f'{email}:{token}'.encode()).decode('ascii')
            headers['Authorization'] = f'Basic {auth}'
    else:
        raise TrackerError('This provider supports local references only.')
    return Request(api_url, headers=headers, method='GET')


def read_item(provider: str, url: str) -> TrackerItem:
    data = _get(_item_request(provider, url))
    try:
        if provider == 'jira':
            fields = data['fields']
            values = (data['id'], fields['summary'], fields['status']['name'], fields['updated'])
        else:
            values = (data['id'], data['title'], data['state'], data['updated_at'])
        if (not isinstance(values[0], (int, str)) or isinstance(values[0], bool)
                or not all(isinstance(v, str) and v for v in values[1:])):
            raise ValueError('missing fields')
        return TrackerItem(str(values[0]), *values[1:])
    except (ValueError, TypeError, KeyError):
        raise TrackerError('Tracker returned an unreadable item.') from None


def _item_request(provider: str, url: str) -> Request:
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or any(c.isspace() or ord(c) < 32 for c in url)):
        raise TrackerError('Use a plain HTTPS item URL.')
    return _request(provider, url)


def _get(request: Request) -> dict:
    limit = 1024 * 1024
    try:
        with build_opener(_NoRedirect()).open(request, timeout=10) as response:
            raw = response.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        if exc.code in {401, 403}:
            raise TrackerError('Tracker read denied. Check your read access.') from None
        raise TrackerError(f'Tracker read failed (HTTP {exc.code}).') from None
    except (OSError, URLError):
        raise TrackerError('Tracker unavailable. Try again when connected.') from None
    if len(raw) > limit:
        raise TrackerError('Tracker response exceeded the size limit.')
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise TrackerError('Tracker returned an unreadable response.')


def comment_id(provider: str, item_url: str, permalink: str) -> str:
    item, comment = urlsplit(item_url), urlsplit(permalink)
    if (comment.scheme != 'https' or comment.netloc != item.netloc
            or comment.path.rstrip('/') != item.path.rstrip('/') or len(permalink) > 512
            or any(c.isspace() or ord(c) < 32 for c in permalink)):
        raise TrackerError('Use a comment permalink on the same tracker item as the draft.')
    if provider == 'github' and item.netloc == 'github.com' and not comment.query:
        match = re.fullmatch(r'issuecomment-([0-9]+)', comment.fragment)
    elif provider == 'jira' and re.fullmatch(r'(?:comment-[0-9]+)?', comment.fragment):
        match = re.fullmatch(r'focusedCommentId=([0-9]+)', comment.query)
        if match and comment.fragment and comment.fragment != 'comment-' + match[1]:
            match = None
    else:
        match = None
    if not match:
        raise TrackerError('Use a GitHub or Jira comment permalink for this draft.')
    return match[1]


def read_comment(provider: str, item_url: str, permalink: str) -> str:
    identifier = comment_id(provider, item_url, permalink)
    item = _item_request(provider, item_url)
    endpoint = item.full_url.split('?', 1)[0]
    if provider == 'github':
        repo, _, number = endpoint.rsplit('/', 2)
        comment_endpoint = f'{repo}/issues/comments/{identifier}'
    else:
        comment_endpoint = f'{endpoint}/comment/{identifier}'
    data = _get(Request(comment_endpoint, headers=dict(item.header_items()), method='GET'))
    if str(data.get('id')) != identifier:
        raise TrackerError('Tracker returned a different comment.')
    if provider == 'github' and data.get('issue_url') != f'{repo}/issues/{number}':
        raise TrackerError('The comment belongs to a different GitHub item.')
    body = data.get('body')
    if isinstance(body, str):
        return body
    if provider == 'jira':
        try:
            if body['type'] == 'doc':
                return '\n'.join(_jira_paragraph(node) for node in body['content'])
        except (KeyError, TypeError, ValueError):
            pass
    raise TrackerError('The comment format cannot be compared as plain text.')


def _jira_paragraph(node: dict) -> str:
    if node['type'] != 'paragraph':
        raise ValueError('not a paragraph')
    parts = []
    for child in node.get('content', []):
        if child['type'] == 'hardBreak':
            parts.append('\n')
        elif child['type'] == 'text' and not child.get('marks'):
            parts.append(child['text'])
        else:
            raise ValueError('not plain text')
    return ''.join(parts)
