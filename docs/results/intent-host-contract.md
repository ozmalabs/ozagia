# Rust/Python intent host contract

Export an active, linked project gate from the local registry. Keep snapshots
private: access changes do not retract previously exported files. `--html`
instead produces a self-contained browser document with no network requests.

```sh
python -m ozagia.decision_view --project PROJECT --intent INTENT --gate GATE > decision.json
target/intent-host/debug/ozagia-intent-host --interactive decision.json
```

These snapshots withhold interactive confirmation. The export includes gate
identity and status, not private action details or approval rights.

The U3 fixture `tests/fixtures/intent_u3_views.json` is the shared input
contract. `rust/noncore/intent-host` is a read-only Rust/Ratatui adapter: it
validates the fields needed for presentation, draws a terminal view using
Ratatui's `TestBackend`, and returns the normalized projection plus rendered
buffer as JSON. `tests/test_intent_host_contract.py` compares its task, exact
target, revision, phase/outcome lists, admission and read-only status with the
Python Ratatui projection and checks that the rendered terminal includes the
same target, revision and phases.

For an actual terminal session, pass `--interactive` before the fixture path:

```sh
target/intent-host/debug/ozagia-intent-host --interactive tests/fixtures/intent_u3_views.json
```

Interactive mode reads the same U3 JSON input and admission projection, shows a
read-only decision inspection, and exits on `q` or Escape. Up/Down (also
`k`/`j`) and Home/End move the highlighted inspection row. Ratatui draws from
the current terminal frame dimensions, and compact terminals use a short
header and wrapped content. The regular fixture-only command remains
non-interactive and prints the existing single-line JSON contract to stdout.

Run the focused parity test with:

```sh
cargo build --locked --manifest-path rust/noncore/intent-host/Cargo.toml --target-dir target/intent-host
OZAGIA_INTENT_HOST=target/intent-host/debug/ozagia-intent-host .venv/bin/python -m pytest -q tests/test_intent_host_contract.py
```

The dedicated CI job supplies the binary. Python-only runs skip these four
cases when the binary is not configured. They cover the current decision,
an unresolved operation with a misleading target label, missing guards and
missing context. Admission comes from typed input rather than rendered text.

The Rust crate is standalone from the Rust 1.70 workspace and pins compatible
Ratatui/serde_json versions. Build/test settings used here: Rust toolchain
1.89-compatible, one Cargo job, test debug info disabled, x86-64 target CPU,
and an isolated target directory under `../.worker-recovery/qwen-build/opencode`.

## Limitations

TestBackend tests cover normal and compact terminal frames; event-handler tests
cover navigation clamps and quit. This does not exercise a real terminal
emulator, terminal resize signal delivery, or native Ozma integration. The
adapter is intentionally presentation-only and has no decision/write path.
U1's broader validation and refusal-reason semantics are not fully
reimplemented in Rust; admission here is limited to the presentation
capabilities and stable target/revision present in this U3 fixture. Terminal
state is restored on normal quit and after the input/draw loop returns an
error; abrupt process termination cannot run cleanup.
