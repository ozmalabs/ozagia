# Workboard

Run from this directory with Python 3.12 or newer. Each command reads one
JSON value and prints a JSON result. The database is created on first use.

```sh
printf '%s\n' '{"id":"ops","name":"Operations"}' | python -m workboard --db board.sqlite project-add
printf '%s\n' '{"id":"build","project":"ops","title":"Build","priority":1}' | python -m workboard --db board.sqlite item-add
printf '%s\n' '{"project":"ops","ready":true}' | python -m workboard --db board.sqlite list
python -m workboard --db board.sqlite serve --port 8080
```

The HTTP service binds loopback and accepts JSON POSTs at `/v1/OPERATION`.
For backup, run `export` with `{}` on stdin; use `import` with the snapshot
to replace a board atomically. Run `python -m unittest discover -s tests`
for developer checks.
