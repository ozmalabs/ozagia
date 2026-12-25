"""A small, explicit allowlist of non-secret settings, with isolated proposal rehearsal."""
from difflib import unified_diff
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from .core import access, intent_settings as owner, settings

CHOICES = {
    'ui.theme': ('auto', 'light', 'dark'),
    'models.local_only': (True, False),
    'review.min_reviewers': (1, 2, 3),
    'review.require_clean': (True, False),
    'testing.timeout_s': (30, 60, 120),
    'resources.enabled': (True, False),
    'security.allow_network': (False, True),
    'security.block_secrets': (True, False),
}

# Workspace matches labels only. Keep the display fields separate for typed hosts.
_INDEX = {
    'ui.theme': ('Appearance', 'Color theme', 'colour scheme dark light auto system mode'),
    'models.local_only': ('Models', 'Local models only', 'offline cloud inference privacy local only'),
    'review.min_reviewers': ('Review', 'Minimum reviewers', 'approvals required reviewers count'),
    'review.require_clean': ('Review', 'Require a clean worktree', 'dirty working tree uncommitted changes'),
    'testing.timeout_s': ('Testing', 'Test timeout', 'time limit duration deadline seconds'),
    'resources.enabled': ('Resources', 'Resource checks', 'capacity CPU memory limits monitoring'),
    'security.allow_network': ('Security', 'Network access', 'internet online database updates'),
    'security.block_secrets': ('Security', 'Block secrets', 'passwords credentials tokens API keys'),
    'members': ('Access', 'Project members', 'people team users permissions roles access'),
    'runtime': ('Diagnostics', 'Native runtime', 'version SDK startup verification'),
    'qualification': ('Diagnostics', 'Release readiness', 'qualification checks gates'),
}


def display(value):
    if isinstance(value, bool):
        return 'On' if value else 'Off'
    return str(value)


def _inverse(applied):
    path = settings.repo_config_path(applied.proposal.root)
    after = path.read_bytes()
    if sha256(after).hexdigest() != applied.after_digest:
        raise ValueError('repository changed since apply')
    return ''.join(unified_diff(after.decode().splitlines(True), applied.before.decode().splitlines(True),
                                fromfile=str(path), tofile=str(path) if applied.proposal.existed else '/dev/null'))


def _row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


class Settings:
    def __init__(self, root, *, registry=None, project=None):
        self.root = root
        self.registry, self.project = registry, project
        self.member_review = None
        self.demo = False
        self.key = self.applied = self.preview = self.focus = None
        self.rollback = False
        self.message = ''
        self.runtime_report = None
        self.gate_path = []
        self.preview_search = False

    def _index(self, values):
        destinations = {'runtime': 'Inspect startup verification and SDK revision',
                        'qualification': 'Inspect open gates and startup evidence'}
        keys = list(CHOICES)
        if self.registry and self.project:
            destinations['members'] = f'Inspect roles for {self.project}'
            keys.insert(0, 'members')
        self.items = {}
        rows = []
        for key in [*keys, 'runtime', 'qualification']:
            group, label, synonyms = _INDEX[key]
            if key in values:
                item = values[key]
                value, source, description = display(item['value']), item['source'], item['description']
                prefix = f"{key} · {item['value']}"
                detail = f'{source} · {description}'
            else:
                value = source = ''
                description = detail = destinations[key]
                prefix = label
            self.items[key] = dict(key=key, group=group, label=label, description=description,
                                   value=value, source=source)
            if self.preview_search:
                prefix = f'{key} · {label} · {value} · {source} · {description} · {group} · {synonyms}'
            rows.append(_row(key, prefix, detail))
        return rows

    def _values(self):
        if not self.demo:
            return settings.values(self.root)
        # Never present the developer's user config as an example repository's policy.
        path = settings.repo_config_path(self.root)
        data = tomllib.loads(path.read_text()) if path.exists() else {}
        result = {}
        for item in settings.schema():
            key = item['key']
            if key in CHOICES:
                table = data.get(item['section'], {})
                result[key] = dict(item, value=table.get(item['name'], item['default']),
                                   source='repo' if item['name'] in table else 'default')
        return result

    def view(self):
        if self.key == 'qualification':
            from .native_qualification import gate_view
            return gate_view(self.runtime_report, self.gate_path[-1] if self.gate_path else None)
        if self.key in ('runtime', 'startup'):
            from .native_runtime_status import status_view
            page = status_view(self.runtime_report)
            if self.key == 'startup':
                page['rows'][0]['label'] = 'Return to release readiness'
            return page
        if self.key == 'members':
            return self._members()
        values = self._values()
        title = 'Settings · repository rehearsal' if self.demo else 'Settings · effective values'
        if self.key is None:
            return dict(title=title, rows=self._index(values), focus=self.focus, searchable=True, show_details=True)
        item = self.item = values[self.key]
        when = 'Restart required' if item['restart_required'] else 'No restart flagged'
        detail = (f"{item['description']}\nValue: {item['value']} · Source: {item['source']} · "
                  f"Default: {item['default']} · {when}\n{item['validation']}")
        if self.preview or self.rollback:
            if self.rollback:
                before = tomllib.loads(self.applied.before.decode())
                self.proposed = before.get(item['section'], {}).get(item['name'], item['default'])
                self.diff = _inverse(self.applied)
            else:
                self.proposed = self.preview.values[self.key]
                self.diff = self.preview.diff
            delta = f"{self.key}: {display(item['value'])} → {display(self.proposed)}"
            return dict(title='Restore previous bytes' if self.rollback else 'Review repository diff',
                        layout='diff', show_details=True, rows=[
                            _row('cancel', 'Cancel', 'Keep the current repository unchanged.'),
                            _row('confirm', 'Confirm rollback' if self.rollback else 'Apply to temporary repository',
                                 delta + '\n' + self.diff)])
        rows = [_row('return', 'Return to settings', detail + '\n' + self.message)]
        if self.demo:
            rows.extend(_row(f'choice-{i}', f'Preview {value}', 'Temporary repository only')
                        for i, value in enumerate(CHOICES[self.key]) if value != item['value'])
            if self.applied and self.key in self.applied.proposal.values:
                rows.append(_row('rollback', 'Review rollback', 'Restore the previous repository file'))
        return dict(title=self.key, rows=rows, show_details=True)

    def _members(self):
        snapshot = access.read_registry(self.registry)
        self.revision = snapshot['revision']
        self.role = next((entry['projects'].get(self.project) for entry in snapshot['principals']
                          if entry['issuer'] == 'https://example.invalid' and entry['subject'] == 'teammate'), None)
        if self.member_review:
            revision, subject, role = self.member_review
            rows = [_row('cancel', 'Cancel', 'Keep current project access unchanged.')]
            if revision == snapshot['revision']:
                self.role_effect = {None: 'Teammate loses project access.',
                                    'viewer': 'Teammate can view the project but cannot contribute.',
                                    'contributor': 'Teammate can view and contribute to the project.'}[role]
                rows.append(_row('confirm', 'Confirm role change',
                                 f'{subject} · {self.project} · {self.role or "none"} → {role or "none"} · '
                                 f'access revision {revision}. {self.role_effect} System access is unchanged.'))
            else:
                rows[0]['detail'] = 'The registry changed. Review the current roles again.'
        else:
            rows = [_row('return', 'Return to settings', f'{self.project} · Revision {snapshot["revision"]}')]
            for entry in snapshot['principals']:
                if self.project not in entry['projects']:
                    continue
                label = entry['label'] or entry['subject']
                rows.append(_row(f'member-{len(rows)}', label, entry['projects'][self.project]))
            if self.demo:
                for role in ('viewer', 'contributor', None):
                    if role != self.role:
                        rows.append(_row(role or 'revoke', 'Review ' + (role or 'removal'),
                                         f'Teammate · current role: {self.role or "none"}'))
        return dict(title='Members · ' + self.project, rows=rows, show_details=True)

    def _access_action(self, key):
        if key == 'return' or key == 'cancel':
            return self.back()
        if self.demo and key in ('viewer', 'contributor', 'revoke'):
            self.member_review = (self.revision, 'teammate',
                                  None if key == 'revoke' else key)
        elif self.demo and key == 'confirm' and self.member_review:
            revision, subject, role = self.member_review
            self.member_review = None
            if access.read_registry(self.registry)['revision'] != revision:
                raise ValueError('membership review expired')
            identity = (self.registry, 'https://example.invalid', subject)
            if role:
                access.grant(*identity, self.project, role)
            else:
                access.revoke(*identity, self.project)
            if access.grants_for(*identity).role(self.project) != role:
                raise ValueError('membership readback mismatch')
            self.message = f'Project access verified. Teammate: {role or "none"}.'
        return self.view()

    def open(self, key):
        if key not in [r['id'] for r in self.view()['rows']]:
            raise ValueError('unavailable action')
        if self.key == 'members':
            return self._access_action(key)
        if self.key == 'qualification' and key == 'runtime':
            self.key = 'startup'
            return self.view()
        if self.key == 'qualification':
            from .native_qualification import GATES
            if key in GATES:
                self.gate_path.append(key)
                return self.view()
        if self.key in ('runtime', 'startup', 'qualification'):
            return self.back() if key == 'return' else self.view()
        self.message = ''
        if self.key is None:
            self.key = self.focus = key
        elif key in ('return', 'cancel'):
            return self.back()
        elif not self.demo:
            raise ValueError('inspection only')
        elif key.startswith('choice-'):
            value = CHOICES[self.key][int(key.split('-')[1])]
            self.preview = owner.propose(self.root, {self.key: value})
        elif key == 'rollback':
            self.rollback = True
        elif key == 'confirm':
            if self.rollback:
                owner.rollback(self.applied)
                self.rollback = False
                self.applied = None
                self.message = 'Prior bytes restored.'
            else:
                proposal, self.preview = self.preview, None
                checked = owner.review(proposal, reviewed_diff=proposal.diff, base_digest=proposal.base_digest)
                self.applied = owner.apply(checked)
                if self._values()[self.key]['value'] != proposal.values[self.key]:
                    raise ValueError('readback mismatch')
                self.message = 'Saved and read back. The running application is unchanged.'
        return self.view()

    def back(self):
        if self.key == 'startup':
            self.key = 'qualification'
            return dict(self.view(), focus='runtime')
        if self.gate_path:
            previous = self.gate_path.pop()
            return dict(self.view(), focus=previous)
        if self.key is None:
            return None
        if self.member_review:
            self.member_review = None
        elif self.preview or self.rollback:
            self.preview, self.rollback = None, False
        else:
            self.key = None
        self.message = ''
        return self.view()


def demo_controller(stack):
    root = Path(stack.enter_context(TemporaryDirectory()))
    controller = Settings(root, registry=root, project='atlas')
    access.grant(root, 'https://example.invalid', 'teammate', 'atlas', 'viewer')
    controller.demo = True
    return controller


def local_controller(root, registry, project):
    return Settings(root, registry=registry, project=project)
