"""Revision-bound workspace navigation, before any toolkit inventory exists."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import subprocess

APP = 'org.ozagia.workspace'


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class Frame:
    """One versioned presentation. Only this process holds the owner/row mapping."""

    def __init__(self, instance, generation, section, view, identities):
        self.instance, self.generation = instance, generation
        self.section = section or 'home'
        self.revision = _digest([instance, generation, self.section, view])
        self.handles = [r['id'] for r in view['rows']]
        self.searchable = 'search' in view
        self.editable = 'input' in view
        self.application = dict(schema='org.ozma.application/1', app_id=APP, revision=self.revision,
                                state={'selection': dict(owner='local', value={'enum': self.handles}),
                                       'back': dict(owner='local', value={'const': True})},
                                tasks={'inspect': dict(contract='org.ozma.widget-import', revision='1',
                                                       operation='inspect', permissions=[], confirmation=False)})
        if self.searchable:
            self.application['state']['filter'] = dict(owner='local', value=dict(type='string', maxLength=1024))
        if self.editable:
            self.application['state']['draft'] = dict(owner='local', value=dict(type='string', maxLength=1024))
        content = []
        controls = []
        members = ['heading']
        groups = {}
        for key in ['heading', *self.handles]:
            role = 'heading' if key == 'heading' else 'item'
            entity_id = 'heading' if key == 'heading' else identities[key]
            content.append(dict(id=key, entity=dict(type=self.section, scope=instance, id=entity_id), role=role,
                                value_knowledge='known', visibility=['visible'],
                                attention=dict(audience='principal', urgency='supporting')))
        for index, row in enumerate(view['rows'], start=1):
            key = row['id']
            members.append(key)
            if row.get('links'):
                content[index]['relationships'] = list(row['links'])
            controls.append(dict(id='select.' + key, target=key, activation='discrete', cadence='one-shot',
                                 feedback=dict(source='local', kind='preview')))
            if row.get('group'):
                groups.setdefault(row['group'], []).append(key)
        for slot in ('draft', 'filter'):
            if slot in self.application['state']:
                members.append(slot)
                content.append(dict(id=slot, entity=dict(type='local', scope=instance, id=slot), role=slot,
                                    value_knowledge='unknown', visibility=['visible'],
                                    attention=dict(audience='principal', urgency='primary')))
                controls.append(dict(id='edit.' + slot, target=slot, activation='absolute', cadence='one-shot',
                                     arguments=[dict(name='value', type='string')],
                                     feedback=dict(source='local', kind='preview')))
        self.subjects = list(members)
        self.intent = dict(schema='org.ozma.interface-intent/1', profile_revision='draft-1',
                           document_id=APP + '.' + self.section, revision=self.revision,
                           application=dict(id=APP, revision=self.revision),
                           predicate_vocabulary='org.ozma.interface-predicate/1', content=content,
                           controls=controls, tasks=[dict(id='inspect', application_task='inspect',
                                                        phase='view', mode='read', role='primary')],
                           groups=[dict(id='workspace', members=members, relations=['same-surface'])], rules=[])
        for i, keys in enumerate(groups.values()):
            if len(keys) > 1:
                self.intent['groups'].append(dict(id=f'group-{i}', members=keys, relations=['same-surface']))

    def interaction(self, slot, value):
        return dict(schema='org.ozma.interaction/1', app_id=APP, revision=self.revision,
                    kind='local', slot=slot, value=value)

    def check(self, event):
        if not isinstance(event, dict) or event != self.interaction(event.get('slot'), event.get('value')):
            raise ValueError('expired or malformed interaction')
        slot, value = event['slot'], event['value']
        if slot == 'selection' and value in self.handles:
            return slot, value
        if slot == 'back' and value is True:
            return slot, value
        if (slot in ('filter', 'draft') and slot in self.application['state'] and isinstance(value, str)
                and len(value) <= 1024 and not any(ch in value for ch in '\0\r\n')
                and value.encode('utf-8', errors='ignore').decode('utf-8') == value):
            return slot, value
        raise ValueError('expired selection or unavailable local transition')

    def admit(self, directory, view):
        """Resolve the authored subjects as a unit. There are no production writer candidates."""
        if self.revision != _digest([self.instance, self.generation, self.section, view]):
            raise ValueError('presentation no longer matches its intent')
        snapshot = dict(schema='org.ozma.interface-host-snapshot/1', instance=self.instance,
                        snapshot_id=f'workspace-{self.generation}', generation=self.generation,
                        state_revision=self.revision, policy_revision='local-inspect-1',
                        captured_at=datetime.now(timezone.utc).isoformat(), audience='principal', mode='read',
                        resources={}, preference_revision='default',
                        capabilities=dict(input=['keyboard', 'pointer'], feedback=[], accessibility=[]),
                        topology=[dict(id='qt', kind='display', trust='local', availability='available')])
        result = subprocess.run([directory / 'ozagia-resolve'],
                                input=json.dumps(dict(intent=self.intent, snapshot=snapshot)).encode(),
                                stdout=subprocess.PIPE, timeout=5)
        if result.returncode or json.loads(result.stdout) != dict(
                surface='qt', subjects=self.subjects, verdict='admitted'):
            raise RuntimeError('SDK refused the workspace intent')
        return view
