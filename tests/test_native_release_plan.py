from graphlib import TopologicalSorter
import json
from itertools import permutations
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

import pytest

from scripts.native_trials import PRODUCTS, score


def test_release_dependencies():
    graph = ElementTree.parse(Path(__file__).parents[1] / 'docs/plans/native-remaining.drawio')
    nodes = {n.get('id'): set() for n in graph.findall('.//mxCell[@vertex]')
             if n.get('id') not in {'legend', 'title'}}
    for edge in graph.findall('.//mxCell[@edge]'):
        nodes[edge.get('target')].add(edge.get('source'))
    assert set(TopologicalSorter(nodes).static_order()) == set(nodes)
    assert nodes == {**{key: set() for key in 'ARICGDT'}, 'Q': set('ARICGDT'),
                     'F': {'Q'}, 'P': {'Q'}, 'S': {'Q'}, 'M': {'F'}, 'L': {'F'},
                     'W': {'L'}, 'H': set('MWPS'), 'U4': {'H'}}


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
