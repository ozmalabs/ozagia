"""Journal-backed project navigation and saved coordinator sessions."""
import fcntl
import json
from pathlib import Path
from uuid import uuid4

from ozagia.core.log_inspect import LogInspectError, atomic_write
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.project_workspace import ProjectRegistration, project_workspace
from ozagia.core.project_registry import list_projects


def read_record(path: Path):
    try:
        with path.open(encoding='utf-8') as stream:
            data = json.loads(stream.read(2 * 1024 * 1024))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save_record(path: Path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(path, json.dumps(data, ensure_ascii=False) + '\n')
    except (OSError, LogInspectError) as exc:
        raise ValueError(str(exc)) from exc


class Catalog:
    def __init__(self, workspace):
        self.workspace = workspace
        self.directory = workspace.store.directory / 'coordinator-sessions'

    def sessions(self):
        rows = [data for path in self.directory.glob('*.json')
                if (data := read_record(path)) and data.get('id') == path.stem]
        return sorted(rows, key=lambda row: (row.get('updated', 0), row['id']), reverse=True)

    def lock_session(self, session_id):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = (self.directory / f'{session_id}.lock').open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return None
        return lock

    def session_active(self, session_id):
        lock = self.lock_session(session_id)
        if lock is None:
            return True
        lock.close()
        return False

    def projects(self):
        owner = self.workspace.root
        return [ProjectRegistration(row['project_id'], row['name'], Path(row['root']),
                                    Path(row['state_dir']) if row['state_dir'] else
                                    None if Path(row['root']) == owner else Path(row['root']) / '.ozagia/outcomes')
                for row in list_projects(owner)]

    def goals(self, project):
        entry = project_workspace([project])['projects'][0]
        if entry.get('error'):
            raise ValueError(entry['error'])
        return entry['linked_intents']

    def store(self, project):
        return OutcomeStore(project.root, state_dir=project.state_dir, actor='local-terminal-operator')

    def start_manual(self, project, work):
        store = self.store(project)
        detail = store.inspect(work['intent_id'])
        if not any(link['project_id'] == project.project_id for link in detail['project_links']):
            raise ValueError('This goal is no longer linked to the project.')
        return store.start_attempt(work['intent_id'], work['work_id'],
                                   revision_hash=work['revision_hash'], idempotency_key=uuid4().hex)

    def priority(self, project, work, value=None):
        # A personal navigation preference is not a scheduler claim or a grant.
        path = self.directory / 'priorities' / project.project_id / work['work_id']
        if value is not None:
            save_record(path, {'priority': value, 'revision': work['revision_hash']})
        record = read_record(path) or {}
        priority = record.get('priority')
        return priority if (record.get('revision') == work['revision_hash']
                            and priority in ('Normal', 'High', 'Low')) else 'Normal'
