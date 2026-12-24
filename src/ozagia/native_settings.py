"""A small, explicit allowlist of non-secret settings, with isolated proposal rehearsal."""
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
            rows = [_row(key, f"{key} · {values[key]['value']}",
                         f"{values[key]['source']} · {values[key]['description']}") for key in CHOICES]
            if self.registry and self.project:
                rows.insert(0, _row('members', 'Project members', f'Inspect roles for {self.project}'))
            rows.append(_row('runtime', 'Native runtime', 'Inspect startup verification and SDK revision'))
            rows.append(_row('qualification', 'Release readiness', 'Inspect open gates and startup evidence'))
            return dict(title=title, rows=rows, focus=self.focus, searchable=True, show_details=True)
        item = values[self.key]
        when = 'Restart required' if item['restart_required'] else 'No restart flagged'
        detail = (f"{item['description']}\nValue: {item['value']} · Source: {item['source']} · "
                  f"Default: {item['default']} · {when}\n{item['validation']}")
        if self.preview or self.rollback:
            proposal = self.applied.proposal if self.rollback else self.preview
            return dict(title='Restore previous bytes' if self.rollback else 'Review repository diff',
                        layout='diff', show_details=True, rows=[
                            _row('cancel', 'Cancel', detail),
                            _row('confirm', 'Confirm rollback' if self.rollback else 'Apply to temporary repository',
                                 ('Reverse this change:\n' if self.rollback else '') + proposal.diff)])
        rows = [_row('return', 'Return to settings', detail + '\n' + self.message)]
        if self.demo:
            rows.extend(_row(f'choice-{i}', f'Preview {value}', 'Temporary repository only')
                        for i, value in enumerate(CHOICES[self.key]) if value != item['value'])
            if self.applied and self.key in self.applied.proposal.values:
                rows.append(_row('rollback', 'Review rollback', 'Restore the previous repository file'))
        return dict(title=self.key, rows=rows, show_details=True)

    def _members(self):
        snapshot = access.read_registry(self.registry)
        if self.member_review:
            revision, subject, role = self.member_review
            rows = [_row('cancel', 'Cancel', 'Discard proposed membership change')]
            if revision == snapshot['revision']:
                rows.append(_row('confirm', 'Confirm role change',
                                 f'{subject} · {self.project} · {role or "remove project access"} · '
                                 f'access revision {revision}. System access is unchanged.'))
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
                current = access.grants_for(self.registry, 'https://example.invalid', 'teammate').role(self.project)
                for role in ('viewer', 'contributor', None):
                    if role != current:
                        rows.append(_row(role or 'revoke', 'Review ' + (role or 'removal'),
                                         f'Teammate · current role: {current or "none"}'))
        return dict(title='Members · ' + self.project, rows=rows, show_details=True)

    def _access_action(self, key):
        if key == 'return' or key == 'cancel':
            return self.back()
        if self.demo and key in ('viewer', 'contributor', 'revoke'):
            self.member_review = (access.read_registry(self.registry)['revision'], 'teammate',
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
