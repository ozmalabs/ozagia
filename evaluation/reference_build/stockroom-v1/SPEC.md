# Stockroom v1

Build a Python 3.12+ standard-library CLI for a small warehouse. Run it from
the project root as `python -m stockroom DB COMMAND ...`. `DB` is a path to a
persistent SQLite database. Create the database and its schema when needed.

## Commands

- `apply FILE`: read a UTF-8 JSON file containing an array of commands. Apply
  them in order in one transaction; an error rolls back the entire batch,
  including its history. Return `{"applied": N}`. An empty batch is valid.
- `status`: return `{"items": [...], "holds": [...]}`. Items have exactly
  `sku`, `on_hand`, and `available`, sorted by SKU. Holds have exactly `id`,
  `sku`, and `qty`, sorted by ID. Include zero-stock items and only active holds.
  Available equals on-hand stock minus the sum of active holds for that SKU.
- `history`: return `{"events": [...]}`. Each event is the original command
  object plus a `seq` integer. Sequences start at 1, are contiguous across
  committed batches, and are ordered ascending. Reads add no events.

## Batch command objects

Each object has exactly the fields shown. IDs and SKUs are nonempty strings
and are case sensitive. Quantities are positive integers at most 1,000,000,000;
booleans are invalid. On-hand stock cannot exceed that same ceiling.

| Object | Effect |
| --- | --- |
| `{"op":"receive","sku":"A","qty":10}` | Add on-hand stock; create SKU if new. |
| `{"op":"hold","id":"r1","sku":"A","qty":4}` | Reserve available stock on an existing SKU. Each hold ID may be used only once, even after release or shipment. |
| `{"op":"release","id":"r1"}` | Remove an active hold without changing on-hand stock. |
| `{"op":"ship","id":"r1"}` | Remove an active hold and subtract its quantity from on-hand stock. |

Example: put the `receive` and `hold` objects above in a JSON array in
`batch.json`. Run `python -m stockroom warehouse.db apply batch.json`, then
`python -m stockroom warehouse.db status`. The first call returns
`{"applied":2}`. The second returns
`{"items":[{"sku":"A","on_hand":10,"available":6}],"holds":[{"id":"r1","sku":"A","qty":4}]}`.

Success prints a single JSON object to stdout, leaves stderr empty, and exits
0. Invalid commands or input, missing files, and database errors exit 2 with
a nonempty plain-text stderr message, no traceback, and no stdout. Never
modify the batch file. Concurrent successful batches must not oversell stock,
lose events, or duplicate sequence numbers. Supply a usage README and developer
tests runnable with `python -m unittest discover -s tests`.
