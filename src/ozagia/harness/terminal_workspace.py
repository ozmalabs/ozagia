"""Local goal and project controls for Ozagia's conversational terminal."""
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from ozagia.core.log_inspect import LogInspectError, atomic_write
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import list_projects
from ozagia.harness import launch_status
from ozagia.integrations.outcomes.tracker import TrackerError, comment_id, read_comment, read_item

HELP = """/scope          Review workspace, project links, and evidence
/status         Show recorded goal progress, decisions, and outcome
/save           Review and save your first request as a standalone goal
/projects       Find project IDs you can link here
/link PROJECT   Review and link your saved goal
/reference PROJECT  Attach a Jira, GitHub, or other tracker item by reference
/refresh ITEM   Read a GitHub or Jira item (use its mapping ID from /scope)
/draft ITEM     Preview and keep a local update for that tracker item
/drafts         Find local updates for the open goal
/review-draft ID Review text, evidence, and changes before manual handoff
/record-post ID Record the comment URL after you post a draft manually
/verify-post ID Compare a reported tracker comment with the saved draft
/work           List active saved goals
/implement TASK Start one bounded local editing worker without model planning
/open GOAL      Reopen a saved goal and its attached conversation
/new            Start a new conversation
/quit           Leave
/exit           Leave (alias)"""

EXIT_COMMANDS = frozenset({'/quit', '/exit'})


def display(value: object) -> str:
    return ''.join(c for c in str(value) if c.isprintable() or c in '\n\t')


def draft_posts(draft_id: str, evidence: list[dict]) -> list[tuple[dict, dict | None]]:
    reports = []
    checks = {}
    # Evidence is in journal order. A check ends with its receipt ID and comment URL.
    for record in evidence:
        refs = record['refs']
        if f'draft:{draft_id}' not in refs:
            continue
        if record['source'] == 'manual-tracker-post':
            reports.append(record)
        elif record['source'] == 'tracker-comment-check' and len(refs) >= 3:
            checks[refs[-2], refs[-1]] = record
    return [(report, checks.get((report['record_id'], report['refs'][-1])))
            for report in reports]


def show_draft_posts(draft_id: str, evidence: list[dict], output) -> None:
    posts = draft_posts(draft_id, evidence)
    if not posts:
        output('Post status: no reported comments.')
    for report, check in posts:
        status = 'not yet checked' if check is None else 'latest check: ' + display(check['coverage'])
        output('Operator-reported post:', display(report['refs'][-1]), '·', status)


class Workspace:
    def __init__(self, root: Path, *, actor: str | None = None) -> None:
        """``actor`` names who the journal writes of this workspace are attributed to.

        The terminal keeps its default. The agent service passes the requester of a run,
        and every journal write the workflow makes through ``store`` uses that name.
        """
        self.output = print
        self.root = root.resolve()
        self.store = OutcomeStore(root, actor=actor or 'local-terminal-operator')
        self.reset()

    def prompt(self, label: str = "") -> str:
        return input(label)

    def reset(self) -> None:
        self.session: str | None = None
        self.request: str | None = None
        self.intent: str | None = None
        self.pending_plan: dict | None = None

    def projects(self) -> list[dict]:
        return [row for row in list_projects(self.root)
                if Path(row['root']).resolve() == self.root
                and OutcomeStore(row['root'], state_dir=row['state_dir']).journal.resolve()
                == self.store.journal.resolve()]

    def review_scope(self) -> None:
        self.output('Workspace:', display(self.root))
        self.output('Agent permissions: OpenCode workspace policy.')
        self.output('Journal:', display(self.store.journal))
        graph = launch_status.read(os.environ.get(launch_status.ENV_LAUNCH_STATUS))
        if graph:
            self.output('Repository graph:', display(graph.get('phase', 'unknown')))
            if graph.get('error'):
                self.output('  ', display(graph['error']))
        if not self.intent:
            self.output('Goal: unsaved conversation. No project link.')
            return
        detail = self.store.inspect(self.intent)
        self.output('Goal:', display(self.intent), '·', display(detail['intent']['state']))
        self.output('Projects:', ', '.join(display(link['project_id'])
                                    for link in detail['project_links']) or 'Standalone')
        self.output('Recorded evidence:', len(detail['evidence']))
        for record in detail['evidence']:
            self.output('  ', display(record['record_id']))
        for mapping in detail['backend_mappings']:
            self.output('Tracker:', display(mapping['backend_id']), display(mapping['backend_ref']),
                  '·', display(mapping['sync_status']), '·', display(mapping['mapping_id']))
            capabilities = mapping['capabilities']
            if capabilities.get('url'):
                self.output('  ', display(capabilities['url']))
            if capabilities.get('title'):
                self.output('  ', display(capabilities['title']), '·', display(capabilities['state']))
        if detail['journal']['torn_bytes']:
            self.output('The journal has an incomplete final record. This view may omit recent work.')

    def goal_status(self) -> None:
        if not self.intent:
            self.output('No saved goal. Use /save to start tracking this request or /open to resume a goal.')
            return
        detail = self.store.inspect(self.intent)
        intent = detail['intent']
        revision = intent['revision_hash']
        self.output('Goal:', display(intent['requested_outcome']))
        self.output('State:', display(intent['state']), '· Revision:', intent['revision'],
                    '· Journal cursor:', detail['cursor'])
        work = [row for row in detail['work'] if row['revision_hash'] == revision]
        if not work:
            self.output('Work: no items recorded for this revision.')
        for row in work:
            self.output('Work:', display(row['title']), '·', display(row['state']))
        current_work = {row['work_id'] for row in work}
        reviews = {}
        for event in detail['events']:
            payload = event['payload']
            if payload.get('kind') == 'roadmap.item_review':
                review = payload['data']
                if review.get('work_id') in current_work:
                    reviews[review['work_id']] = review
        for review in list(reviews.values())[-5:]:
            self.output('Roadmap review:', display(review['roadmap_id']), '·', display(review['status']),
                        '· Agent observation, not delivery evidence')
            for source in review.get('pinned_sources', []):
                suffix = ' · excerpt' if source.get('partial') else ''
                label = source['path']
                if source.get('line_start') is not None:
                    label += f'#L{source["line_start"]}-L{source["line_end"]}'
                if source.get('clipped'):
                    suffix += ' · clipped'
                self.output('  Source:', display(label), '·', display(source['commit'][:12]) + suffix)
        decided = {row['gate_id'] for row in detail['decisions'] if row.get('revision_hash') == revision}
        for gate in detail['gates']:
            if gate.get('revision_hash') == revision and gate['gate_id'] not in decided:
                self.output('Decision pending:', display(gate['gate_id']))
        evidence = [row for row in detail['evidence'] if row.get('revision_hash') == revision]
        self.output('Evidence records for this revision:', len(evidence))
        for row in evidence:
            self.output('Evidence:', display(row['record_id']), '·', display(row['source']))
        outcome = detail['outcome']
        self.output('Outcome:', display(outcome['record_id']) if outcome else 'Not recorded for this revision.')
        if detail['journal']['torn_bytes']:
            self.output('Journal incomplete: some recent records may be missing.')

    def save(self) -> None:
        if self.intent:
            self.output('Already saved:', display(self.intent))
        elif not self.request:
            self.output('Send a request first, then use /save.')
        else:
            self.output('Goal:', display(self.request))
            self.output('Destination:', display(self.store.journal))
            if self.prompt('Save as a standalone goal? [y/N] ').strip().lower() == 'y':
                result = self.store.submit_intent(self.request, conversation_ref=self.session)
                self.intent = result['intent_id']
                self.output('Saved:', display(self.intent), '· Use /link PROJECT to organize it.')
            else:
                self.output('Kept in this conversation.')

    def link(self, project: str) -> None:
        if not self.intent:
            self.output('Use /save before linking a goal.')
            return
        target = next((row for row in self.projects() if row['project_id'] == project), None)
        if target is None:
            self.output('Choose a project in this workspace and journal from /projects.')
            return
        detail = self.store.inspect(self.intent)
        if any(link['project_id'] == project for link in detail['project_links']):
            self.output('This goal is already linked to', display(target['name']))
            return
        self.output('Goal:', display(detail['intent']['requested_outcome']))
        self.output('Project:', display(target['name']), '·', display(project))
        self.output('Destination:', display(self.store.journal))
        if self.prompt('Add this local project link? [y/N] ').strip().lower() != 'y':
            self.output('No link added.')
            return
        if target not in self.projects():
            self.output('The project changed during review. Review the link again.')
            return
        self.store.link_project(self.intent, project, provenance='local-terminal',
                                idempotency_key=f'terminal.link:{self.intent}:{project}')
        self.output('Linked:', display(self.intent), '→', display(project))

    def add_reference(self, project: str) -> None:
        if not self.intent:
            self.output('Use /save and /link before attaching a tracker reference.')
            return
        detail = self.store.inspect(self.intent)
        editable_projects = {row['project_id'] for row in self.projects()}
        if project not in editable_projects or not any(
                link['project_id'] == project for link in detail['project_links']):
            self.output('Use /reference PROJECT for a local project already linked to this goal.')
            return
        provider = self.prompt('Tracker (e.g. github or jira): ').strip().lower()
        ref = self.prompt('Stable item ID (include repository or Jira site if needed): ').strip()
        url = self.prompt('Item URL (HTTPS): ').strip()
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment or any(c.isspace() for c in url)):
            self.output('Enter an HTTPS item URL without credentials, a query, or a fragment.')
            return
        revision = self.prompt('Observed revision (optional): ').strip()
        self.output('Save reference:', display(provider), display(ref), display(url))
        self.output('Project:', display(project), '· Destination:', display(self.store.journal))
        self.output('Local reference only. Ozagia has not checked the tracker and cannot publish through this link.')
        if self.prompt('Save this reference? [y/N] ').strip().lower() != 'y':
            self.output('No reference added.')
            return
        self.store.bind_project_backend(
            self.intent, project, provider, ref, revision or 'unobserved',
            capabilities={'url': url, 'source': 'manual', 'read': False, 'write': False},
            idempotency_key='terminal.reference:' + sha256(
                '\0'.join((self.intent, project, provider, ref, url, revision)).encode()
            ).hexdigest())
        self.output('Reference saved locally.')

    def tracker_mapping(self, mapping_id: str) -> dict | None:
        if self.intent:
            detail = self.store.inspect(self.intent)
            for mapping in detail['backend_mappings']:
                if mapping['mapping_id'] == mapping_id and mapping['capabilities'].get('url'):
                    return mapping
        self.output('Open a saved goal and choose a tracker mapping ID from /scope.')
        return None

    def refresh_reference(self, mapping_id: str) -> None:
        mapping = self.tracker_mapping(mapping_id)
        if mapping is None:
            return
        capabilities = mapping['capabilities']
        provider = mapping['backend_id']
        if capabilities.get('source') != 'manual' or provider not in {'jira', 'github'}:
            self.output('This mapping is not managed by the terminal tracker reader.')
            return
        self.output('Read from:', display(capabilities['url']))
        if self.prompt('Fetch tracker status and record the observation? [y/N] ').strip().lower() != 'y':
            return
        revision = mapping['backend_revision']
        status = 'current'
        try:
            item = read_item(provider, capabilities['url'])
            if capabilities.get('provider_item_id', item.item_id) != item.item_id:
                raise TrackerError('The URL now identifies a different tracker item.')
        except TrackerError as exc:
            self.output(display(exc))
            if mapping['sync_status'] != 'current':
                return
            status = 'stale'
        else:
            revision = item.revision
            capabilities = {**capabilities, 'read': True, 'provider_item_id': item.item_id,
                            'title': item.title, 'state': item.state}
        self.store.update_project_backend(
            self.intent, mapping_id, mapping['backend_ref'], revision,
            expected_mapping_revision=mapping['mapping_revision'],
            capabilities=capabilities, sync_status=status)
        if status == 'current':
            self.output(display(item.title), '·', display(item.state), '· observed', display(revision))
        else:
            self.output('Last observation retained and marked stale.')

    def draft_update(self, mapping_id: str) -> None:
        mapping = self.tracker_mapping(mapping_id)
        if mapping is None:
            return
        url = mapping['capabilities']['url']
        evidence = self.store.inspect(self.intent)['evidence']
        if evidence:
            self.output('Recorded evidence IDs:', ', '.join(display(row['record_id']) for row in evidence))
        refs = self.prompt('Evidence record IDs to cite (space-separated, optional): ').split()
        available = {row['record_id'] for row in evidence}
        if not set(refs) <= available:
            self.output('Choose evidence recorded for this goal.')
            return
        self.output('Destination:', display(url), '·', display(mapping['sync_status']))
        self.output('Enter the update. Finish with a line containing only a period.')
        lines = []
        size = 0
        while (line := self.prompt()) != '.':
            size += len(line) + 1
            lines.append(line)
            if size > 10_001:
                self.output('Draft exceeds 10,000 characters; no file was saved.')
                return
        body = '\n'.join(lines)
        if not body.strip():
            self.output('No update entered.')
            return
        path = self.store.directory / 'tracker-drafts' / f'{uuid4().hex}.json'
        self.output('Review update for:', display(url))
        self.output(display(body))
        if refs:
            self.output('Evidence cited:', ', '.join(display(ref) for ref in refs))
        self.output('Local draft only. No tracker write access is used.')
        if self.prompt('Keep this draft? [y/N] ').strip().lower() != 'y':
            self.output('Draft discarded.')
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            atomic_write(path, json.dumps({
                'intent_id': self.intent, 'mapping_id': mapping_id, 'url': url, 'text': body,
                'mapping_revision': mapping['mapping_revision'],
                'backend_revision': mapping['backend_revision'], 'status': 'draft',
                'evidence_refs': refs,
                'observed_title': mapping['capabilities'].get('title'),
                'observed_state': mapping['capabilities'].get('state'),
                'provider': mapping['backend_id'],
            }, indent=2) + '\n')
        except LogInspectError as exc:
            raise ValueError(str(exc)) from exc
        self.output('Draft kept. Use /review-draft', path.stem)

    def load_draft(self, path: Path) -> dict | None:
        try:
            with path.open(encoding='utf-8') as stream:
                draft = json.loads(stream.read(128 * 1024))
        except (OSError, ValueError):
            return None
        if not isinstance(draft, dict) or draft.get('intent_id') != self.intent:
            return None
        return draft

    def list_drafts(self) -> None:
        if not self.intent:
            self.output('Open a saved goal to find its drafts.')
            return
        detail = self.store.inspect(self.intent)
        mappings = {item['mapping_id']: item for item in detail['backend_mappings']}
        found = False
        for path in sorted((self.store.directory / 'tracker-drafts').glob('*.json')):
            draft = self.load_draft(path)
            if draft is None:
                continue
            found = True
            mapping = mappings.get(str(draft.get('mapping_id')))
            changed = (not mapping or mapping['backend_revision'] != draft.get('backend_revision')
                       or mapping['capabilities'].get('url') != draft.get('url'))
            status = 'Destination or revision changed' if changed else display(mapping['sync_status'])
            self.output(display(draft.get('url')), '·', status)
            show_draft_posts(path.stem, detail['evidence'], self.output)
            self.output('  /review-draft', display(path.stem))
        if not found:
            self.output('No local drafts for this goal.')

    def review_draft(self, draft_id: str) -> None:
        if not self.intent or not re.fullmatch(r'[0-9a-f]{32}', draft_id):
            self.output('Open a goal and choose a draft ID from /drafts.')
            return
        draft = self.load_draft(self.store.directory / 'tracker-drafts' / f'{draft_id}.json')
        if draft is None:
            self.output('Draft unavailable for this goal.')
            return
        detail = self.store.inspect(self.intent)
        mapping = next((row for row in detail['backend_mappings']
                        if row['mapping_id'] == draft['mapping_id']), None)
        self.output('Draft destination:', display(draft['url']))
        if mapping:
            capabilities = mapping['capabilities']
            for label, before, after in (
                ('URL', draft['url'], capabilities.get('url')),
                ('Revision', draft['backend_revision'], mapping['backend_revision']),
                ('Title', draft.get('observed_title'), capabilities.get('title')),
                ('State', draft.get('observed_state'), capabilities.get('state')),
            ):
                if before != after:
                    self.output(f'{label} changed: {display(before or "unknown")} → {display(after or "unknown")}')
            self.output('Last observation:', display(mapping['sync_status']), '· Refresh with /refresh',
                  display(mapping['mapping_id']))
        else:
            self.output('The tracker mapping is no longer available.')
        if draft.get('evidence_refs'):
            self.output('Recorded evidence:', ', '.join(display(ref) for ref in draft['evidence_refs']))
        self.output('Update text:\n' + display(draft['text']))
        self.output('Local draft. To post manually, verify the destination in the tracker and copy the update text.')
        show_draft_posts(draft_id, detail['evidence'], self.output)

    def draft_provider(self, draft: dict) -> str:
        if provider := draft.get('provider'):
            return provider
        # Older drafts did not store a provider.
        mapping = self.tracker_mapping(draft['mapping_id'])
        if mapping:
            return mapping['backend_id']
        return 'github' if urlsplit(draft['url']).netloc == 'github.com' else 'jira'

    def record_post(self, draft_id: str) -> None:
        if not self.intent or not re.fullmatch(r'[0-9a-f]{32}', draft_id):
            self.output('Open a goal and choose a draft ID from /drafts.')
            return
        draft = self.load_draft(self.store.directory / 'tracker-drafts' / f'{draft_id}.json')
        if draft is None:
            self.output('Draft unavailable for this goal.')
            return
        url = self.prompt('Permalink of the comment you already posted: ').strip()
        try:
            comment_id(self.draft_provider(draft), draft['url'], url)
        except TrackerError as exc:
            self.output(display(exc))
            return
        for record in self.store.inspect(self.intent)['evidence']:
            if (record['source'] == 'manual-tracker-post' and f'draft:{draft_id}' in record['refs']
                    and record['refs'][-1] == url):
                self.output('Already recorded:', display(record['record_id']))
                return
        self.output('Draft destination:', display(draft['url']))
        self.output('Reported comment:', display(url))
        if self.prompt('Record that you manually posted this draft? [y/N] ').strip().lower() != 'y':
            self.output('No receipt recorded.')
            return
        digest = sha256(draft['text'].encode()).hexdigest()
        result = self.store.record_evidence(
            self.intent, source='manual-tracker-post', method='operator-confirmed',
            coverage='operator report; remote content not verified',
            artifact_digest=f'sha256:{digest}',
            refs=[f'draft:{draft_id}', f'mapping:{draft["mapping_id"]}', url],
            idempotency_key='terminal.post:' + sha256(f'{draft_id}\0{url}'.encode()).hexdigest())
        self.output('Operator-reported receipt:', display(result['record_id']))

    def verify_post(self, draft_id: str) -> None:
        if not self.intent or not re.fullmatch(r'[0-9a-f]{32}', draft_id):
            self.output('Open a goal and choose a draft ID from /drafts.')
            return
        draft = self.load_draft(self.store.directory / 'tracker-drafts' / f'{draft_id}.json')
        if draft is None:
            self.output('Draft unavailable for this goal.')
            return
        records = [report for report, _ in draft_posts(draft_id, self.store.inspect(self.intent)['evidence'])]
        if not records:
            self.output('Use /record-post first to record the comment permalink.')
            return
        for index, row in enumerate(records, start=1):
            self.output(f'{index}.', display(row['refs'][-1]))
        choice = self.prompt('Read which comment? Enter its number or press Enter to cancel: ').strip()
        if not choice.isascii() or not choice.isdecimal() or len(choice) > 10:
            return
        selected = int(choice) - 1
        if not 0 <= selected < len(records):
            self.output('Choose a comment from the list.')
            return
        receipt = records[selected]
        url = receipt['refs'][-1]
        try:
            comment = read_comment(self.draft_provider(draft), draft['url'], url)
        except TrackerError as exc:
            self.output('Comment still unverified:', display(exc))
            return
        comment = comment.replace('\r\n', '\n')
        expected = draft['text'].replace('\r\n', '\n')
        draft_digest = 'sha256:' + sha256(draft['text'].encode()).hexdigest()
        if receipt['artifact_digest'] != draft_digest:
            self.output('The saved draft text no longer matches the reported receipt.')
            return
        matches = comment == expected
        coverage = 'matched saved draft' if matches else 'differs from saved draft'
        digest = 'sha256:' + sha256(comment.encode()).hexdigest()
        posts = draft_posts(draft_id, self.store.inspect(self.intent)['evidence'])
        previous = next((check for report, check in posts if report['record_id'] == receipt['record_id']), None)
        if previous is None or (previous['artifact_digest'], previous['coverage']) != (digest, coverage):
            # A previously seen body is a new observation after an intervening change.
            previous_id = previous['record_id'] if previous else ''
            self.store.record_evidence(
                self.intent, source='tracker-comment-check', method='read-only-tracker-api',
                coverage=coverage, artifact_digest=digest,
                refs=[*receipt['refs'][:-1], receipt['record_id'], url],
                idempotency_key='terminal.check:' + sha256(
                    f'{receipt["record_id"]}\0{previous_id}\0{digest}\0{coverage}'.encode()).hexdigest())
        self.output('Tracker comment', coverage + '.')

    @staticmethod
    def progress_subject(request: str) -> str | None:
        """Recognize explicit progress lookups without guessing at other requests."""
        prefix = 'check the progress '
        if not request.casefold().startswith(prefix):
            return None
        remainder = request[len(prefix):]
        for connector in ('of ', 'on '):
            if remainder.casefold().startswith(connector):
                return remainder[len(connector):].strip(' .?') or None
        return None

    def progress_rows(self, subject: str) -> list[str]:
        ignore = {'a', 'an', 'the', 'work', 'task', 'project'}
        terms = set(re.findall(r'\w+', subject.casefold())) - ignore
        if not terms:
            return []
        work = self.store.list_active()
        matches = [row for row in work['intents'] if terms <= set(re.findall(
            r'\w+', (row['intent_id'] + ' ' + row['requested_outcome']).casefold()))]
        if not matches:
            return []
        return ['Recorded progress from saved goals (not a live inspection):', *(
            f"{display(row['state'])} · {display(row['requested_outcome'])} · {display(row['intent_id'])}"
            for row in matches[:5])]

    def command(self, command: str, argument: str) -> None:
        if command == '/new':
            self.reset()
            self.output('Started a new conversation in the same workspace.')
        elif command == '/scope':
            self.review_scope()
        elif command == '/status':
            self.goal_status()
        elif command == '/save':
            self.save()
        elif command == '/projects':
            projects = self.projects()
            for row in projects:
                self.output(display(row['project_id']), '·', display(row['name']))
            if not projects:
                self.output('No registered projects share this workspace and journal. You can still work here.')
        elif command == '/link':
            self.link(argument)
        elif command == '/reference':
            self.add_reference(argument)
        elif command == '/refresh':
            self.refresh_reference(argument)
        elif command == '/draft':
            self.draft_update(argument)
        elif command == '/drafts':
            self.list_drafts()
        elif command == '/review-draft':
            self.review_draft(argument)
        elif command == '/record-post':
            self.record_post(argument)
        elif command == '/verify-post':
            self.verify_post(argument)
        elif command == '/work':
            work = self.store.list_active()
            for row in work['intents']:
                self.output(display(row['intent_id']), '·', display(row['state']), '·',
                      display(row['requested_outcome']))
            if not work['intents']:
                self.output('No active saved goals in this workspace.')
            if work['truncated']:
                self.output('Showing only the most recent active goals.')
        elif command == '/open':
            goal = self.store.inspect(argument)['intent']
            self.intent = goal['intent_id']
            self.request = goal['requested_outcome']
            self.session = goal['conversation_ref']
            self.output('Opened:', display(self.request))
            if not self.session:
                self.output('No agent conversation is attached; the next message starts one.')
        elif command == '/help':
            self.output(HELP)
        else:
            self.output('Unknown command. Use /help to see the available commands.')
