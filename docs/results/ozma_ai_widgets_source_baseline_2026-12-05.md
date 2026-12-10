# Ozma AI and Ozma Widgets source baseline

Date: 2026-12-05. Read-only repository inspection to prepare project-owner
baseline review for two registered Ozma repositories. This records source
facts visible in the checked-out files; it does not define project scope,
accept work, establish ownership, or create an Ozagia intent.

## Current Ozagia project state

The owner-local registry has active `ozma-ai` and `ozma-widgets` entries. Both
project journals are absent, so Ozagia has no canonical baseline, linked work,
or decision history for either project. The pinned Dev Manager candidate
extract has no rows for either repository. These omissions leave existing work
unknown; they do not mean either project has an empty backlog.

## Source observations

| Project | Checkout observed | Repository facts | Review boundary |
| --- | --- | --- | --- |
| Ozma AI | `main` at `33a39c8`; four tracked paths modified and one untracked path at inspection time | The README describes a Rust CLI/TUI/MCP binary, a Python FastAPI reference backend, a web UI, and VS Code extension. Repository manifests include Rust and Python packages. The backend README/manifest is not proof that these components are current product commitments. | This checkout contains concurrent local edits; the inventory does not attribute them to Ozagia's management work. A project owner must confirm the product boundary, current shipped components, and representative active/blocked/decided/evidenced work. |
| Ozma Widgets | `main` at `38acbf3`; clean worktree at inspection time | The README describes a community source repository for Widget IR packs and themes. It says publication artifacts are planned, validation does not render or publish, and the `retro-gauges` seed is not a complete installable release. The top-level docs include a pack format and contribution guide. | Treat these as repository-documented status, not a verified product roadmap. A project owner must confirm the intended project boundary, publication scope, current pack status, and representative work. |

## Next review steps

1. Have the Ozma AI and Widgets owners confirm the source-observed boundaries
   and correct any stale README claims.
2. For each project, record representative current work, blockers, decisions,
   and evidence references in a review artifact before creating journal-backed
   baselines.
3. Only create/link intents after review. Do not import or infer legacy status
   from the absent candidate rows or from source structure.

These observations complement the six-project
[journal baseline inventory](ozma_project_baseline_inventory_2026-12-05.md)
and the [Dev Manager cutover worksheet](../plans/2026-12-04_dev_manager_cutover_runbook.md).
