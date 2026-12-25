"""Generate a synthetic, non-authoritative retry example for the OzmaSpan readers."""
import argparse
import json
from pathlib import Path

from ozagia.core.ozmaspan import SCHEMA, Traversal, identity
from ozagia.native_journeys import example
from ozagia.native_ozmaspan import project


def events():
    journey = example()
    records = []
    for number, edge in enumerate(('submit', 'revise', 'submit', 'approve', 'index_ok'), 1):
        actor = journey.edges[edge]['actor']
        time = 1770000000000000000 + number * 100000000
        records.append(dict(schema=SCHEMA, source='demo', epoch='run1', id=f'e{number}', occurrence='publish1',
                            attempt='second' if number >= 3 else 'first', edge=edge, actor=actor,
                            graph=dict(owner='launch', id=journey.id, revision=journey.revision),
                            direction='forward', purpose='execution', phase='completed', basis='observed',
                            time_ns=str(time), observed_ns=str(time + 42), coverage='complete',
                            predecessors=[identity(records[-1])] if records else []))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    args.out.mkdir(mode=0o700)
    capture = events()
    snapshot, overlay = project(Traversal(capture, finalized=True), 'launch', example(), source='demo',
                                aperture='handbook', scope='fixture', generation=1, revision=1)
    for name, value in [('capture', capture), ('snapshot', snapshot), ('overlay', overlay)]:
        (args.out / f'{name}.json').write_text(json.dumps(value, indent=2) + '\n')


if __name__ == '__main__':
    main()
