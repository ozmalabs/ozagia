from collections import Counter
from itertools import permutations
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.native_trial_kit import OUTCOMES, REFERENCES, Results, generate, template, validate
from scripts.native_trials import PRODUCTS, score


@pytest.mark.parametrize('size', [6, 7, 11, 12, 25])
def test_reproducible_blank_orders(tmp_path, size):
    first, second = tmp_path / 'first', tmp_path / 'second'
    for directory in (first, second):
        generate(directory, 17, size)
    assert set(REFERENCES) == {'triage', 'routing', 'continuation', 'callers', 'review'}
    assert any(list(template(name, 17, size)) != list(template(name, 18, size)) for name in REFERENCES)
    for journey in REFERENCES:
        path = first / f'{journey}.jsonl'
        assert path.read_bytes() == (second / path.name).read_bytes()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert len(rows) == size * 3
        assert all(all(r[key] is None for key in OUTCOMES) for r in rows)
        orders = Counter(tuple(r['product'] for r in rows[i:i+3]) for i in range(0, len(rows), 3))
        assert set(orders) == set(permutations(PRODUCTS))
        assert max(orders.values()) - min(orders.values()) <= 1
    with pytest.raises(ValueError):
        validate(first)
    with pytest.raises(FileExistsError):
        generate(first, 19, size)
    with pytest.raises(ValueError):
        generate(tmp_path / 'small', 17, 5)


def write_rows(path, rows):
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))


def synthetic_rows(journey):
    return [dict(row, elapsed_ms=100, actions=1, verified=True, assisted=False, incident=False)
            for row in template(journey, 17, 7)]


def test_aggregate_navigation(tmp_path):
    directory = tmp_path / 'kit'
    generate(directory, 17, 7)
    for name in REFERENCES:
        rows = synthetic_rows(name)
        for row in rows:
            if row['product'] == 'native':
                row['verified'] = False
        write_rows(directory / f'{name}.jsonl', rows)
    data = Results(validate(directory))
    assert 'Needs review' in str(data.view())
    page = str(data.open('triage'))
    assert 'No successful unassisted runs' in page and '0/7 unassisted' in page
    assert 'Native / GitHub Projects' in page and 'triage-001' not in page
    assert data.back()['focus'] == 'triage'
    script = Path(__file__).parents[1] / 'scripts/native_trial_kit.py'
    result = subprocess.run([sys.executable, script, 'inspect', directory, '--terminal'],
                            input='1\nq\n', text=True, capture_output=True)
    assert result.returncode == 1 and 'Paired time ratios' in result.stdout
    assert 'triage-001' not in result.stdout


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_results_qt():
    from ozagia.native_navigation import Workspace
    from ozagia.native_workspace import run_native
    data = Results({name: score(synthetic_rows(name)) for name in REFERENCES})
    ws = Workspace({}, 'Independent QA', factories={'settings': lambda: data})
    ws.browse('settings')
    run_native(ws, keys=iter(['space', 'render']))
    assert 'Native / GitHub Projects' in str(ws.current)


def test_cli_scores_independently(tmp_path):
    directory = tmp_path / 'kit'
    script = Path(__file__).parents[1] / 'scripts/native_trial_kit.py'

    def run(command, *args):
        return subprocess.run([sys.executable, script, command, directory, *args],
                              capture_output=True, text=True)

    assert run('generate', '--seed', '17', '--participants', '7').returncode == 0
    reports = {}
    for name in REFERENCES:
        rows = synthetic_rows(name)
        rows[0]['incident'] = name == 'review'
        write_rows(directory / f'{name}.jsonl', rows[::-1])
        reports[name] = score(rows)
    result = run('validate')
    assert result.returncode == 1
    assert json.loads(result.stdout) == reports
    assert run('validate', '--journey', 'triage').returncode == 0
    path = directory / 'review.jsonl'
    path.write_text(path.read_text().replace('{', '{"incident":false,', 1))
    result = run('validate')
    assert result.returncode == 2 and not result.stdout


@pytest.mark.parametrize('change', ['drop', 'swap', 'extra', 'id', 'duplicate', 'value', 'journey'])
def test_reject_deviations(tmp_path, change):
    directory = tmp_path / 'kit'
    generate(directory, 17, 7)
    rows = synthetic_rows('triage')
    if change == 'drop':
        del rows[-3:]
    elif change == 'swap':
        for row in rows[:6]:
            row['participant'] = 'triage-002' if row['participant'] == 'triage-001' else 'triage-001'
    elif change == 'extra':
        rows[0]['notes'] = 'private'
    elif change == 'id':
        rows[0]['participant'] = 'unknown'
    elif change == 'duplicate':
        rows.append(rows[0])
    elif change == 'value':
        rows[0]['verified'] = 1
    elif change == 'journey':
        rows[0]['journey'] = 'review'
    write_rows(directory / 'triage.jsonl', rows)
    with pytest.raises((KeyError, ValueError)):
        validate(directory, 'triage')
