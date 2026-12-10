"""Import a pinned Ozma-style roadmap without interpreting prose as authority."""
import re
import subprocess
from hashlib import sha256
from pathlib import PurePosixPath


def parse_roadmap(text):
    section = None
    package = None
    rows = []
    for line in text.splitlines():
        if line.startswith('## '):
            section = line[3:].strip()
            package = None
        elif line.startswith('### ') and section == 'Work packages':
            package = line[4:].strip()
        elif (section == 'Delivery milestones' or package) and line.startswith('| **'):
            cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', line)[1:-1]]
            if len(cells) != 3:
                raise ValueError('Unexpected roadmap table row.')
            first = cells[0].removeprefix('**').removesuffix('**')
            match = re.fullmatch(r'([A-Z]+\d+)\s+(?:—\s+)?(.+)', first)
            if not match or not all(cells):
                raise ValueError('Each roadmap row needs a stable ID, title, and details.')
            code, title = match.groups()
            kind = 'milestone' if section == 'Delivery milestones' else 'task'
            rows.append((code, title, kind, package, cells[1], cells[2]))
    if len(rows) != len({row[0] for row in rows}) or not {'milestone', 'task'} <= {row[2] for row in rows}:
        raise ValueError('Roadmap must contain milestones and unique work packages.')
    return rows


def import_roadmap(store, project_id, text, source_ref):
    """Import proposed records; dependencies stay verbatim until explicitly reviewed."""
    text = text.rstrip('\n')
    rows = parse_roadmap(text)
    digest = sha256(text.encode()).hexdigest()
    pin = sha256(f'{project_id}\0{source_ref}\0{digest}'.encode()).hexdigest()
    intent = store.submit_intent('Track the Ozma delivery roadmap', interpretation='Deliver the Ozma project plan',
                                 context_refs=[source_ref], idempotency_key=f'roadmap:{pin}')['intent_id']
    detail = store.inspect(intent)
    if not any(link['project_id'] == project_id for link in detail['project_links']):
        store.link_project(intent, project_id, provenance='pinned-roadmap-import', idempotency_key=f'roadmap-link:{pin}')
    revision = detail['intent']['revision_hash']
    for code, title, kind, package, acceptance, notes in rows:
        details = {'roadmap_id': code, 'description': acceptance, 'source_ref': source_ref, 'sha256': digest}
        if kind == 'task':
            details.update(work_package=package, dependency_notes=notes)
        else:
            details['parallel_work'] = notes
        store.add_work(intent, f'{code} · {title}', kind=kind, project_ref=project_id, revision_hash=revision,
                       details=details, idempotency_key=f'roadmap-work:{pin}:{code}')
    return intent, rows


def pinned_excerpts(root, source_ref, paths):
    """Read explicit public contract, documentation or test sources at the pinned commit."""
    match = re.fullmatch(r'git:([0-9a-f]{40}|[0-9a-f]{64}):[^\n]+', source_ref)
    if not match or not 1 <= len(paths) <= 3:
        raise ValueError('Review evidence needs a full Git commit pin and one to three file paths.')
    selections = []
    for selection in paths:
        name, marker, span = selection.partition('#')
        start, end = 1, 45
        if marker:
            bounds = re.fullmatch(r'L([1-9]\d{0,6})(?:-L([1-9]\d{0,6}))?', span)
            if not bounds:
                raise ValueError('Use #L12 or #L12-L30 for a pinned evidence range.')
            start, end = int(bounds[1]), int(bounds[2] or bounds[1])
            if end < start or end - start >= 45:
                raise ValueError('A pinned evidence range must contain 1–45 lines.')
        path = PurePosixPath(name)
        if (not re.fullmatch(r'[A-Za-z0-9_.\-/]+', name) or path.is_absolute() or '..' in path.parts
                or not path.parts or path.parts[0] not in {'docs', 'scripts', 'tests', '.github'}
                or any(part.startswith('.') and part != '.github' for part in path.parts)
                or path.suffix not in {'.md', '.json', '.yaml', '.yml', '.py', '.rs', '.ts'}):
            raise ValueError('Choose repository-relative documentation, workflow, script or test source paths.')
        selections.append((str(path), start, end, bool(marker)))
    if len({(name, start, end) for name, start, end, _ in selections}) != len(selections):
        raise ValueError('Review evidence selections must be distinct.')
    rows = []
    for name, start, end, explicit in selections:
        selector = f'{match[1]}:{name}'
        command = ['git', '-C', str(root), 'cat-file']
        try:
            size = int(subprocess.check_output(command + ['-s', selector], stderr=subprocess.DEVNULL, timeout=2))
            if size > 1024 * 1024:
                raise ValueError(f'Pinned evidence file exceeds 1 MiB: {name}')
            raw = subprocess.check_output(command + ['blob', selector], stderr=subprocess.DEVNULL, timeout=2)
            text = raw.decode('utf-8')
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise ValueError(f'Cannot read pinned text evidence: {name}') from exc
        lines = text.splitlines()
        if explicit and end > len(lines):
            raise ValueError(f'Pinned evidence range exceeds the {len(lines)} lines in {name}.')
        excerpt = []
        length = 0
        clipped = False
        for i, line in enumerate(lines[start - 1:end], start):
            row = f'{i}: {line[:240]}'
            if length + len(row) + bool(excerpt) > 4000:
                clipped = True
                break
            length += len(row) + bool(excerpt)
            clipped |= len(line) > 240
            excerpt.append(row)
        rows.append({'path': name, 'commit': match[1], 'sha256': sha256(raw).hexdigest(),
                     'excerpt': '\n'.join(excerpt), 'line_start': start if excerpt else None,
                     'line_end': start + len(excerpt) - 1 if excerpt else None,
                     'partial': start != 1 or end < len(lines) or clipped, 'clipped': clipped})
    return rows
