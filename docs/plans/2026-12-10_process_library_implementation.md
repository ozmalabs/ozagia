# Bounded implementation: development and release planning

Implements the advisory core from the [process library design](2026-12-10_adaptive_development_release_process_library.md) and [organisation graph design](2026-12-10_organisation_project_graph_and_inheritance.md). No phase executes a target command, modifies a target repository, or builds, tags, publishes or deploys a release. Future execution, remote include retrieval and hosted UI are separate work.

| Phase | Deliverable | Exit check |
| --- | --- | --- |
| 1. Inventory | Bounded local discovery of Git and project files, with source locators, supported CI/release tool detection and explicit unknowns | Reports an empty repo, existing Python release, GitLab/GitHub reuse, JS tooling and opaque inputs without executing them |
| 2. Organisation | Read-only typed organisation/project/type/team/repository/profile projection and inherited settings | Deterministic defaults, no-org support, conflict/missing-reference handling, no inferred ownership or technical dependency effects |
| 3. Library/planner | Built-in versioned process cards, minimal update/release/hotfix plans and organisation recommendations | Solo updates have no forced release; recognised processes retain authority; hotfixes identify the source line and forward-port decision |
| 4. Integration | Shared CLI and documented TOML input; combine the three components without a new state store | CLI and fixtures cover personal, existing process, organisation onboarding and hotfix cases; targeted tests and lint pass |

Phases 1–3 use separate agent-owned modules. The integrating agent owns CLI routing, end-to-end validation, and shared documentation. All phases stay local and read-only toward inspected projects.

## Integration boundaries

- `ozagia process catalog`, `discover`, `plan`, and `profile` are advisory. The
  name `process list` already belongs to runtime management and stays there.
- `ozagia federation organisation` presents the typed organisational graph
  from the same explicit manifest. This phase does not alter the persisted
  technical supergraph or implicitly load organisation manifests.
- Use [Development and release planning](../processes.md) for the operator
  entry points. Any later execution bridge needs a separately reviewed plan.

## Delivery record

- The discovery, organisation and planner phases were implemented in
  `core/process_discovery.py`, `core/process_organisation.py`, and
  `core/process_planner.py`. The original process cards are packaged in
  `process_specs/builtin.toml`. The integration reuses the CLI and shared
  filesystem bounds without adding runtime state.
- The integration checks cover an empty repository, inert workflow source,
  a committed Release Please configuration, a maintained-line hotfix, and a
  CLI onboarding profile shared with the federation view. A read-only pass
  on Ozagia identified the existing draft release separately from publication.
- The generated process reference was refreshed. Existing unrelated generated
  CLI-reference drift and a duplicate terminal-brand wheel include in the
  working checkout are outside these phases. A temporary packaging smoke
  copy without that duplicate include verified the process TOML is in the wheel.

## Verify the packaged adviser

The December 12 local wheel build at `05f8522` included
`ozagia/process_specs/builtin.toml` and the console entry page. Make this
reproducible by installing the wheel outside the source checkout, comparing its
process catalog to the source catalog and running the empty-project and
maintained-line fixtures.

Instrument file reads across discover, profile and plan. Reuse a bounded immutable
inventory for one request and invalidate it on changed inputs. Compare outputs
with a clean invocation and verify the inspected project remains byte-identical.
