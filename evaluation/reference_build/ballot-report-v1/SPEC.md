# Ballot Report v1

Build a Python 3.12+ standard-library CLI. Both positional arguments are file
paths: run `python -m ballotreport options.json ballots.csv`. Read the contents
of the files; neither argument is inline data. The first file contains a UTF-8
JSON array of at least two distinct nonempty strings, in tie-break order. The
second file is UTF-8 CSV, with header `voter,rank,option` in that order.
Every data row has exactly three fields. Voter IDs are nonempty strings, ranks
are positive decimal integers written with ASCII digits, and options must come
from `OPTIONS`. Do not trim or change the case of IDs or options. Rows may arrive
in any order. Each voter's ranks must be unique and contiguous from 1, and a
voter cannot rank the same option twice. Partial rankings are valid.

Run instant-runoff counting. In each round count each ballot for its highest
remaining option, or mark it exhausted if none remain. The majority threshold
is strictly more than half the nonexhausted ballots. If no ballots are active,
finish with no winner. If an option has a majority, finish with that winner.
Otherwise eliminate the option with the lowest count; among tied options,
eliminate the one that appears latest in `OPTIONS`. Continue until a round
finishes. Include remaining options with zero votes in each count.

On success print one JSON object with exactly `winner` (an option or null) and
`rounds` (an array in execution order). Every round contains exactly `counts`
(mapping remaining options to votes), `exhausted` (number of exhausted ballots),
and `eliminated` (the option eliminated that round, or null in the final round).
A header-only CSV is valid and produces a single round with no winner.

For example, if `options.json` contains `["A", "B"]` and `ballots.csv` contains
the header followed by `alice,1,B`, the command above prints
`{"winner":"B","rounds":[{"counts":{"A":0,"B":1},"exhausted":0,"eliminated":null}]}`.

Exit 0 with empty stderr on success. On invalid or unreadable input exit 2,
write a nonempty plain-text diagnostic to stderr without a traceback, and leave
stdout empty. Leave both inputs unchanged. Include README.md usage instructions
and developer tests runnable with `python -m unittest discover -s tests`.
