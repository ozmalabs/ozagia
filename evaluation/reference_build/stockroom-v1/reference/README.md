# Stockroom

Run `python -m stockroom warehouse.db apply batch.json` to apply a JSON batch
as described in `SPEC.md`. Use `python -m stockroom warehouse.db status` for
stock and active holds, or `python -m stockroom warehouse.db history` for the
committed event log. Run tests with `python -m unittest discover -s tests`.
