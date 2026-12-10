"""Turn agent reports into short, plain-text Worklog entries."""
import re
from pathlib import Path

from ozagia.harness.terminal_workspace import display


def report_lines(answer, *, limit=3):
    rows = []
    in_code = False
    for raw in answer.splitlines():
        line = raw.strip()
        if line.startswith(('```', '~~~')):
            in_code = not in_code
            continue
        if in_code or not line or line.startswith(('#', '|')) or re.fullmatch(r'[-*_ ]{3,}', line):
            continue
        line = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', line)
        line = line.replace('**', '').replace('__', '').replace('`', '')
        if len(line) > 180:
            line = line[:179].rstrip() + '…'
        rows.append(line)
        if len(rows) >= limit:
            break
    return rows


def project_plan_artifact(root, answer):
    """Inspect a reported local plan, without rendering it or following it outside the workspace."""
    root = Path(root).resolve()
    for match in dict.fromkeys(re.findall(r'\bdocs/plans/[a-zA-Z0-9_./-]+\.md\b', answer)):
        path = root / match
        try:
            if not path.resolve().is_relative_to(root / 'docs' / 'plans') or not path.is_file():
                continue
            with path.open(encoding='utf-8', errors='replace') as source:
                headings = re.findall(r'^##\s+(.+)$', source.read(65536), re.MULTILINE)
        except OSError:
            continue
        headings = [display(re.sub(r'^\d+[.)]\s+', '', title))[:100] for title in headings[:6]]
        return match, headings
    return None


def implementation_lines(root, answer):
    artifact = project_plan_artifact(root, answer)
    if not artifact:
        return report_lines(answer)
    path, headings = artifact
    rows = ['Plan document: ' + path]
    if headings:
        rows.append('Covers: ' + '; '.join(headings))
    return rows + ['Plan document only. Milestones and tasks were not imported into project records.',
                   'Use /projects-view for records or /link PROJECT to link this goal.']
