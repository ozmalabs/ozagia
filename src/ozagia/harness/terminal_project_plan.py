"""Validate and record an agent's proposal as native project work."""
import json
import re
from hashlib import sha256


def is_project_plan_request(request):
    return bool(re.match(r'(?i)^(?:please\s+)?(?:review|read|inspect|build|create|make|draft|assemble|develop)\b', request)
                and re.search(r'(?i)\b(?:build|create|make|draft|assemble|develop)\s+(?:\w+\s+){0,3}project plan\b', request)
                and not re.search(r'(?i)\b(?:markdown|\.md\b|write.*(?:file|document))\b', request))


def parse_proposal(answer):
    document = answer.strip()
    fence = re.fullmatch(r'```(?:json)?\s*\n(.*?)\n```', document, re.DOTALL | re.IGNORECASE)
    start, end = (fence[1] if fence else document).find('{'), (fence[1] if fence else document).rfind('}')
    document = fence[1] if fence else document
    try:
        data = json.loads(document[start:end + 1])
        milestones = data['milestones']
        if not isinstance(milestones, list) or not 1 <= len(milestones) <= 8:
            raise ValueError
        def field(value, limit):
            if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
                raise ValueError
            return value.strip()
        goal = field(data['goal'], 160)
        normalized = []
        for row in milestones:
            tasks = row['tasks']
            if not isinstance(tasks, list) or not 1 <= len(tasks) <= 10:
                raise ValueError
            normalized.append((field(row['title'], 120), [(field(task['title'], 120), field(task['detail'], 600))
                                                        for task in tasks]))
        if sum(1 + len(tasks) for _, tasks in normalized) > 60:
            raise ValueError
        if len({title.casefold() for title, _ in normalized}) != len(normalized) or any(
                len({title.casefold() for title, _ in tasks}) != len(tasks) for _, tasks in normalized):
            raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError('The agent did not return a valid project plan. No plan records were added.') from exc
    return goal, normalized


def record_plan(store, intent_id, project_id, proposal):
    """Record proposed work only; this does not schedule or start any item."""
    _, milestones = proposal
    detail = store.inspect(intent_id)
    revision = detail['intent']['revision_hash']
    if not any(link['project_id'] == project_id for link in detail['project_links']):
        store.link_project(intent_id, project_id, provenance='terminal-project-plan')
    def add(title, kind, details, position):
        key = sha256(json.dumps([intent_id, revision, project_id, position, title], ensure_ascii=False).encode()).hexdigest()
        return store.add_work(intent_id, title, kind=kind, project_ref=project_id, revision_hash=revision,
                              details=details, idempotency_key='project-plan:' + key)['work_id']
    for idx, (title, tasks) in enumerate(milestones):
        milestone = add(title, 'milestone', {'plan_order': idx + 1}, [idx])
        for jdx, (task, description) in enumerate(tasks):
            add(task, 'task', {'milestone_id': milestone, 'plan_order': jdx + 1, 'description': description}, [idx, jdx])
    return len(milestones), sum(len(tasks) for _, tasks in milestones)
