"""Validate the migration plan and print dependency waves or the next ready nodes."""

import argparse
import graphlib
import re
from pathlib import Path

PLAN = Path(__file__).resolve().parents[1] / 'docs/plans/2026-12-22_ozma_intent_ui.md'


def dependencies(text):
    section = text.split('## Execution DAG\n', 1)[1].split('\n## ', 1)[0]
    graph = {}
    for row in section.splitlines():
        if not row.startswith('|') or row.startswith(('| Node ', '|---')):
            continue
        node, parents, description = (part.strip() for part in row.strip('|').split('|'))
        if not re.fullmatch('[A-Z][0-9]+', node) or node in graph or not description:
            raise ValueError(f'Invalid or duplicate node: {row}')
        graph[node] = () if parents == '—' else tuple(parents.split(', '))
    unknown = {parent for parents in graph.values() for parent in parents} - graph.keys()
    if unknown or not graph:
        raise ValueError(f'Empty graph or unknown predecessors: {unknown}')
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--done', nargs='*', help='Reviewed nodes, including their prerequisites')
    args = parser.parse_args()
    graph = dependencies(PLAN.read_text(encoding='utf-8'))
    order = graphlib.TopologicalSorter(graph)
    order.prepare()
    if args.done is not None:
        done = set(args.done)
        if done - graph.keys() or any(set(graph[node]) - done for node in done):
            parser.error('Completed nodes must exist and include all prerequisites')
        print('Ready:', *(n for n, deps in graph.items() if n not in done and set(deps) <= done))
        return
    while order.is_active():
        wave = order.get_ready()
        print(*wave)
        order.done(*wave)


if __name__ == '__main__':
    main()
