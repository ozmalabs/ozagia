# U3 · Independent read-only host presentations and trace parity

**Status: focused fixture and Rust pilot checks; no production integration or writer enablement.**

Added `src/ozagia/intent_views.py`, a data adapter over the U1 intent contract, plus `tests/fixtures/intent_u3_views.json` and `tests/test_intent_u3.py`. Four distinct outputs describe native Ozma Widget IR, Ratatui terminal sections, static accessible Leptos DOM, and typed CLI status. They all carry the same task, target, revision, phase vocabulary and outcome vocabulary. Trace normalization retains phase/target/revision/outcome/effect count and drops unrelated metadata. Unknown operation remains refused; all projections are explicitly non-writable.

Rust pilot tests under `rust/**/tests/intent_u3*` exercise the shared `ozagia-widget-ir` projection/reducer and actual Ratatui and Leptos renderers. This is real Rust host rendering, not a Python host-label mock. The shared Rust IR is an interaction snapshot, however, not the U1 project-decision application contract; no adapter from the U1 JSON to Rust task/owner operations exists. Therefore these tests establish local UI projection parity only, not end-to-end project decision trace parity.

## Coverage and gaps

- **Widget IR:** shared pure projection/reducer; submit remains host-bound and effect-free here.
- **Ratatui:** actual `TestBackend` render at 34/52/80 columns; pilot is snapshot/read-only and does not demonstrate a qualified project-decision control.
- **Leptos:** actual static SSR HTML from the shared IR; no WASM event path, browser interaction, zoom or assistive-technology evidence.
- **CLI:** Python typed status adapter exists, but no Rust CLI executable is connected to the project-decision application contract. Piped output is not confirmation.
- **Ozma:** no SDK-native renderer / reviewed profile pin found in this checkout. Adapter output explicitly reports `native_contract: false`; no claim of SDK conformance.
- **Shared data:** Python adapters accept the same U1 application intent; Rust pilots share the same Rust interaction snapshot. They are not yet one cross-language serialized fixture round-trip.
- **P1 backlog:** remains a separate canonical `project_backlog` projection; this U3 work does not invent backlog assignment/priority/blocker fields or connect it to the Rust widget pilots.

U1 admission is presentation-only. U2 explicitly lacks production browser assurance and a durable operation-status/reconciliation API. No surface here submits a decision, claims an owner receipt, or treats transport loss as absence. Svelte/browser owner integration, exact gate review binding, real authorization, single-writer retirement, unknown-outcome reconciliation and deployment remain blocked/out of scope. No lockfiles or deployment files were changed.

Focused checks passed: `.venv/bin/python -m pytest -q tests/test_intent_u3.py` (3 passed); Ruff; workspace `cargo test -p ozagia-widget-ir --test intent_u3_trace` (1 passed); Ratatui isolated `cargo test --test intent_u3_terminal` (1 passed). The initial Leptos build hit rustc/LLVM SIGILL in the existing `zerocopy-derive` dependency. One constrained recovery build then passed: `CARGO_BUILD_JOBS=1 RUSTFLAGS='-C target-cpu=x86-64 -C debuginfo=0' rustup run 1.89.0 cargo test --locked --test intent_u3_static` (1 passed). The installed Rust 1.89 toolchain used the renderer's existing lockfile; no dependency or lock changes were made.
