from contextlib import ExitStack

import pytest

from ozagia.core import settings
from ozagia.native_settings import CHOICES
from ozagia.native_settings_presentation import presentation
from ozagia.native_web import Preview


@pytest.fixture
def web():
    with ExitStack() as stack:
        workspace = Preview(stack)
        assert presentation(workspace) is None
        workspace.browse('settings')
        yield workspace


def select(web, key):
    page = presentation(web)
    entries = page.get('items', page.get('actions'))
    target, = [entry['target'] for entry in entries if web.actions[entry['target']] == ('open', key)]
    web.open(target)
    return presentation(web)


def test_index_and_workspace_search(web):
    page = presentation(web)
    assert page['kind'] == 'preferences'
    items = {item['key']: item for item in page['items']}
    assert set(items) == {*CHOICES, 'members', 'runtime', 'qualification'}
    assert items['security.block_secrets']['value'] == 'On'
    assert items['ui.theme']['source'] == 'default'
    for query, expected in [('CREDENTIALS', 'security.block_secrets'), ('offline', 'models.local_only'),
                            ('time limit', 'testing.timeout_s'), ('permissions', 'members'),
                            ('Appearance', 'ui.theme'), ('startup evidence', 'qualification'),
                            *((item['description'], key) for key, item in items.items())]:
        web.search(query)
        match, = presentation(web)['items']
        assert match['key'] == expected
        assert web.actions[match['target']] == ('open', expected)
    with pytest.raises(ValueError):
        web.open(items['members']['target'])
    web.search('not-a-setting')
    clear, = presentation(web)['items']
    web.open(clear['target'])
    assert len(presentation(web)['items']) == len(items)
    assert select(web, 'runtime') is None
    web.back()
    assert select(web, 'qualification') is None


def test_apply_cancel_and_restore_missing_file(web):
    path = settings.repo_config_path(web.controllers['settings'].root)
    web.search('dark')
    assert select(web, 'ui.theme')['kind'] == 'preference'
    review = select(web, 'choice-2')
    assert review['kind'] == 'settingReview'
    assert 'auto → dark' in review['summary']
    assert '+theme = "dark"' in review['diff']
    assert not web.frame.searchable
    select(web, 'cancel')
    assert not path.exists()
    select(web, 'choice-2')
    assert 'Saved and read back' in select(web, 'confirm')['message']
    rollback = select(web, 'rollback')
    assert 'dark → auto' in rollback['summary']
    assert '-theme = "dark"' in rollback['diff']
    assert '+++ /dev/null' in rollback['diff']
    select(web, 'cancel')
    assert path.exists()
    select(web, 'rollback')
    assert 'Prior bytes restored' in select(web, 'confirm')['message']
    assert not path.exists()
    assert len(select(web, 'return')['items']) == 1


def test_inverse_restores_prior_override(web):
    select(web, 'ui.theme')
    select(web, 'choice-1')
    select(web, 'confirm')
    select(web, 'choice-2')
    select(web, 'confirm')
    rollback = select(web, 'rollback')
    assert 'dark → light' in rollback['summary']
    assert '-theme = "dark"\n+theme = "light"' in rollback['diff']
    detail = select(web, 'confirm')
    assert {'label': 'Current value', 'value': 'light'} in detail['facts']


def test_role_delta_and_cancel(web):
    members = select(web, 'members')
    assert members['kind'] == 'preference'
    review = select(web, 'contributor')
    assert 'viewer → contributor' in review['summary']
    assert 'System access is unchanged' in review['consequence']
    assert select(web, 'cancel')['facts'] == members['facts']
    select(web, 'contributor')
    assert 'contributor' in select(web, 'confirm')['message']
    removal = select(web, 'revoke')
    assert 'contributor → none' in removal['summary']
    assert 'loses project access' in removal['consequence']
    assert 'contributor' in select(web, 'cancel')['summary']
