# Web migration · Svelte/Vite → Leptos + Axum + Tailwind

[Design standard](README.md) · [Screen contracts](web.md) · [Full Rust inventory](migration-inventory.md) · [Reference workspace](https://github.com/g1ibby/leptos-axum)

**[Ozma integration](ozma-integration.md)** binds this whole-product Rust migration to the pinned SDK web-service, application-interaction, UI and optional WebMCP contracts. Keep SDK conformance evidence separate from Ozma/OzmaOS host qualification.

**Target:** migrate all of Ozagia to Rust. Leptos + Axum + Tailwind is the web stack; TUI, CLI, HTTP/API, auth, graph, agent orchestration and persistence are also Rust targets. Python remains a temporary compatibility implementation until each capability passes parity, security, test, package and rollback gates. It is not the permanent authoritative backend. See the [migration inventory](migration-inventory.md) and [audit procedure](inventory-audit.md); the current map is incomplete.

This revises the framework choice in the [December console plan](../plans/2026-12-10_web_console_redesign.md#owner-decisions-2026-12-10). Keep the approved attention ranking, dark default, light option, authenticated writes, research scope, roles and assurance rules. New product capabilities such as queued steering require independent API support.

## Starting point and differences

Use [g1ibby/leptos-axum at e0c6945](https://github.com/g1ibby/leptos-axum/tree/e0c694506b0c866f14fa916003461bce2247cfda) as a scaffold, not a moving runtime dependency. Record provenance and retain the upstream license with copied material. The [workspace manifest](https://github.com/g1ibby/leptos-axum/blob/e0c694506b0c866f14fa916003461bce2247cfda/Cargo.toml) uses Rust 2024, Leptos and Axum 0.8, nightly features, `cargo-leptos`, a pinned `wasm-bindgen`, Tailwind and `target/site`. Pin a tested dated toolchain, Wasm target, matching bindgen CLI, CSS tools, `cargo-leptos` and `Cargo.lock` in the new workspace only. Use project-local toolchains, not a machine-wide nightly override.

The README advertises islands, but the [client entry](https://github.com/g1ibby/leptos-axum/blob/e0c694506b0c866f14fa916003461bce2247cfda/frontend/src/lib.rs) calls `hydrate_body(App)`. Start with full hydration of a small shell. Measure a selective-hydration build on W1 and W3 before adopting islands: compare compressed transfer, time to usable input, focus retention and complexity of shared state. Keep the simpler build if islands do not improve measured results. Do not ship template logging, sample routes, auto-reload or example styles.

### Proposed workspace

| Path | Responsibility |
| --- | --- |
| `web-rs/app/` | Shared Leptos components, route definitions, serialisable view models, typed API responses and presentation state. Feature-gate browser and server dependencies. |
| `web-rs/frontend/` | Wasm entry, hydration, browser fetch and event streams, keyboard/focus, draft isolation, WebAuthn and downloads. No secret config. |
| `web-rs/server/` | Private Axum server, Leptos SSR, request limits, readiness, asset manifest and shutdown. No direct journal, target repository, agent socket or identity database access. |
| `web-rs/style/` | Tailwind input and semantic CSS custom properties mapped from [reference.css](reference.css). Scan Rust views; use exhaustive variant-to-class maps so production CSS contains every state. |
| `web/e2e/` during migration | Reuse existing Playwright, axe and Python fixtures against both renderers. Move the shared suite before retiring `web/`. Node stays a development/test tool. |

Build `Shell`, `AttentionRow`, `StateLabel`, `ScopedComposer`, `EvidenceList`, `Inspector` and `DecisionReview` first. Implement the same semantic tokens for both themes. Rust enums map transport state to labels; the API decides capabilities. Share literal JSON fixtures with Python tests rather than duplicating permission, ranking or journal logic in Rust.

Integrate the [adaptive workspace contract](modes.md) into Rust components and Rust-owned domain/application services. Compatibility bridges call versioned Rust contracts; new canonical domain logic is not Python-only. Use a shared Rust operation/projection contract for UI, model and terminal; expose setup relationships alongside indexed code navigation.

## Request and deployment contract

1. **Rust owns the public service.** Axum eventually serves UI, API, auth callbacks, streams, downloads and assets. Reimplement route classification and access checks in Rust with parity fixtures. During coexistence use an explicit Rust gateway or versioned compatibility bridge. Preserve peer-bound grants, origin checks and OIDC assurance. No new feature is Python-only.
2. **Rust-owned domain and persistence.** Inventory journals, config, graph, sessions, workers, edit transactions and runner lifecycle. Define versioned Rust domain types/storage contracts first. Never dual-write without an explicit single-writer migration and reconciliation plan. Python reads compatible state or calls the Rust authority; it cannot shadow-write.
3. **Web routing/security.** Rust serves allowlisted pages and exact assets. During transition any local bridge is owner-only Unix socket or reviewed loopback capability; validate methods/headers, body limits and timeout. Never forward cookies, credentials or identity. Rust controls public status, CSP, cache and cookies; unknown URLs cannot return app HTML.
4. **Single release unit.** Resolve OS/architecture, installer, signature/integrity and compatibility migration story. Package Rust executable and exact assets atomically. Final runtime needs no Python, Node, Rust toolchain or compiler. Keep explicit transition support for slices that have not passed parity; report unavailable capabilities truthfully.
5. **No bypass.** Model and UI invoke the same Rust capability/preview/commit contract. Python compatibility never bypasses Rust permission checks or adds a second mutation authority. Keep rollback at whole capability/release boundaries.

## Delivery waves

| Wave | Deliverable | Exit gate |
| --- | --- | --- |
| **0 · Inventory** | Inventory all Python entrypoints/modules, API routes, data formats/writers, services, optional extras, adapters, CLI/TUI, MCP/LSP, packaging and docs; mark Rust target or compatibility-only. | Every Python capability mapped to owner, Rust target, contract, existing test and rollback. No mass rewrite. |
| **1 · Rust core and pilot** | Pin toolchain/workspace and architecture boundaries. Build isolated Rust-only TUI, graph and web pilots. | Native + WASM tests; graph security, mode behavior, CSP, package feasibility and measurements pass or blocker documented. Python unchanged. |
| **2 · Runtime and service** | Rust config/CLI, HTTP route, auth/session and domain/persistence facade. Versioned Python compatibility protocol. | Route/role/data parity and one-writer model verified; no cross-boundary permission bypass. |
| **3 · Agent execution** | Rust coordinator/workers, runner, policies, journal operations, edit transaction and recovery. | Stub-backed interrupted work, assurance, duplicate delivery, partial apply, receipts and rollback parity. |
| **4 · Product surfaces** | Rust TUI and web by dependency: runs, goals/decisions, research, graph, system/settings and extensions. | All rebuilt features Rust; Python adapter only where not yet retired; contract/accessibility/recovery evidence per slice. |
| **5 · Data and packaging** | Versioned state migration/import/export, platform distributions, deployment and developer docs. | Clean installs, backups, integrity and restore verified; compatibility window and prior-release recovery proven. |
| **6 · Cutover** | Make Rust default while retaining opt-in Python compatibility per capability. | Two RCs pass parity, security, packaging, perf and rollback. No missing capability hidden by a fallback. |
| **7 · Retirement** | Remove Python runtime path per subsystem only after the compatibility window. | No Python runtime dependency, data parity and prior signed Rust release rollback proven. |

### Selection and rollback

Proposed operator-only whole-product mode: legacy Python compatibility, Rust pilot, Rust default. Select only implemented capability slices; never silently change route or authority. Keep prior paired renderer/assets and prior Rust release available. During coexistence avoid dual writers. Warn before leaving a dirty draft. Namespace storage by principal and version; migrate validated preferences, never pending actions.

On failed readiness, route new page loads to the known-good bundle during coexistence and report degraded status to the operator. On a runtime incident, switch back for subsequent navigations, keep APIs and agents alive, preserve in-tab drafts where possible and explicitly reconcile pending operations. Test rollback with an active run and a decision awaiting confirmation. After retirement, roll back the complete paired release. No UI-only wave may require an irreversible journal migration.

## Verification and release evidence

- Keep Python compatibility checks until each capability retires. Add locked native and `wasm32-unknown-unknown` Rust builds, formatting, Clippy, unit/property/contract tests, PTY, browser and release-artifact tests. Never assume native-only build exercises hydration.
- Run the same scripted Playwright journeys against both deployments. Compare outcomes, authorisation, network writes, accessible names and navigation rather than identical DOM. Use the [design acceptance matrix](README.md#acceptance-and-rollout) and [web checks](web.md#acceptance) for the redesigned appearance. Include slow Wasm, disabled JavaScript, interrupted asset loads, stale browser tabs, two principals and a stopped renderer.
- For W1/W3 measure 20 cold and 20 warm runs per build on the same fixture, device and throttling profile. Report compressed JS + Wasm + CSS, p75 first useful content and usable editor, input latency during streaming, process RSS and startup cost. Proposed gate: p75 useful content and usable editor within 10% of baseline, p75 input latency ≤200ms, no hydration mismatch or lost keystroke. Record explicit byte and memory budgets from wave 0 before expanding the pilot. Count real data, not a skeleton, as useful content.
- Publish per-wave evidence with build IDs, fixture versions, screenshots, performance deltas, known exceptions and rollback result. Any credential exposure, changed runner grant, duplicate execution, lost decision, broken deep link or unsupported required deployment blocks cutover.

## Ozma integration gate

Apply [O1–O4](ozma-integration.md) to the Rust migration. Axum serves the
versioned Ozagia web-service binding. Leptos/WASM, Ratatui, CLI and eligible
Ozma widgets are presentations of the same Rust task/interaction model; hints
and labels never grant authority. WebMCP is optional browser-local exposure,
not a generic MCP endpoint. Run HTTP and application parity independently;
SDK contract conformance does not qualify Ozma/OzmaOS host runtime behavior.
