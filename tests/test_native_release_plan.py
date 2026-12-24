from graphlib import TopologicalSorter
import json
from itertools import permutations
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

import pytest

from scripts.native_trials import PRODUCTS, score
from ozagia.native_qualification import GATES, gate_view
from ozagia.native_settings import Settings


def test_release_dependencies():
    graph = ElementTree.parse(Path(__file__).parents[1] / 'docs/plans/native-remaining.drawio')
    nodes = {n.get('id'): set() for n in graph.findall('.//mxCell[@vertex]')
             if n.get('id') not in {'legend', 'title'}}
    for edge in graph.findall('.//mxCell[@edge]'):
        nodes[edge.get('target')].add(edge.get('source'))
    assert set(TopologicalSorter(nodes).static_order()) == set(nodes)
    assert {key: set(parents) or {'Q'} for key, (_, parents, _) in GATES.items()} == {
        key: nodes[key] for key in ('F', 'P', 'S', 'M', 'L', 'W', 'H', 'U4')}
    assert nodes == {**{key: set() for key in 'ARICGDT'}, 'Q': set('ARICGDT'),
                     'F': {'Q'}, 'P': {'Q'}, 'S': {'Q'}, 'M': {'F'}, 'L': {'F'},
                     'W': {'L'}, 'H': set('MWPS'), 'U4': {'H'}}


def test_signed_launch_does_not_authorize_release():
    view = gate_view({'version': 2, 'secret': 'private'})
    assert 'Signed version 2' in str(view) and 'private' not in str(view)
    assert 'U4 blocked' in view['title']
    assert 'Unchecked' in str(gate_view(None))


def test_gate_navigation_and_focus(tmp_path):
    settings = Settings(tmp_path)
    settings.demo = True
    settings.open('qualification')
    assert 'Return to release readiness' in str(settings.open('runtime'))
    assert settings.back()['focus'] == 'runtime'
    for key in ('U4', 'H', 'W', 'L', 'F'):
        assert 'Recorded evidence' in str(settings.open(key))
    for key in ('F', 'L', 'W', 'H', 'U4'):
        assert settings.back()['focus'] == key
    assert settings.back()['focus'] == 'qualification'
    assert not list(tmp_path.iterdir())


def trial():
    return [dict(participant=str(i), product=p, journey='triage', order=j, elapsed_ms=1000,
                 actions=10, verified=True, assisted=False, incident=False)
            for i, order in enumerate(permutations(PRODUCTS)) for j, p in enumerate(order, 1)]


def test_trial_quality_and_counterbalance():
    rows = trial()
    assert score(rows)['trial_thresholds_met']
    for bad in (rows[:-1], rows + rows[:1], rows[:15]):
        with pytest.raises(ValueError):
            score(bad)
    rows[0]['order'], rows[1]['order'] = 2, 1
    with pytest.raises(ValueError):
        score(rows)


def test_scoring_cli(tmp_path):
    observations = tmp_path / 'trial.jsonl'
    script = Path(__file__).parents[1] / 'scripts/native_trials.py'
    rows = trial()
    for expected in (0, 1, 2):
        if expected == 1:
            rows[0]['incident'] = True
        if expected == 2:
            rows.pop()
        observations.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        result = subprocess.run([sys.executable, script, observations], capture_output=True, text=True)
        assert result.returncode == expected
        if expected < 2:
            assert json.loads(result.stdout)['trial_thresholds_met'] == (expected == 0)
        else:
            assert not result.stdout


@pytest.mark.parametrize('field,value', [('elapsed_ms', 1201), ('actions', 13), ('incident', True),
                                         ('assisted', True), ('verified', False)])
def test_trial_thresholds(field, value):
    rows = trial()
    for row in rows:
        if row['product'] == 'native':
            row[field] = value
    report = score(rows)
    assert not report['trial_thresholds_met']
    if field == 'verified':
        assert report['median_paired_ratios']['elapsed_ms']['reference'] == 600
