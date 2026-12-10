# Development and release planning

Ozagia can inspect how a repository already develops and releases, then
suggest a process suited to the requested change. These commands are
advisory: they never run a discovered workflow, create a tag, publish a
package, or edit the inspected repository.

```sh
ozagia process catalog
ozagia process discover --root .
ozagia process plan --root . --intent update
ozagia process plan --root . --intent release --json
ozagia process plan --root . --intent hotfix --release-line release/1.4
```

`discover` describes local evidence. `plan` interprets that evidence for the
requested outcome. A personal update can stop at a small local check and diff
review; an explicit release plan should identify version, source, existing
build and CI steps, publication authority and unverified prerequisites.
Configuration in the checkout is not evidence that CI ran or that a release
was published. An unresolved workflow reference or hook remains unknown.

### Research before more tuning

Use `ozagia process plan --intent research` for an evidence-backed design or
calibration question. The plan asks for a frozen protocol, measured baseline,
controlled experiments and an adoption decision. A reduced model must be
checked against the original system on the outcomes it is intended to rank.

For an ordinary update, `--research-history trials.json` lets Ozagia identify
repeated tuning from explicit evidence. The JSON has `schema_version: 1` and a
chronological `trials` array. Each record has `objective`, `intervention`,
`outcome` (`unresolved`, `resolved`, or `unknown`) and an `evidence` locator.
Three distinct unresolved interventions on the same objective since its last
resolution prompt a research plan. Repeats and unknown outcomes do not count
as distinct interventions. The history is pinned and its evidence locators are
reported without being fetched or treated as verified results.

Discovery distinguishes committed evidence from proposed working-tree
changes and reports unresolved local or external workflow references. GitHub
Actions and GitLab CI support is deliberately static; custom CI or release
scripts are identified as evidence for review, not translated into commands.
The JSON output includes source locators and digests for inspected files and
identifies the reusable cards and evidence expected at each planning stage.

For repositories with several independently released components, use
`ozagia process plan --intent release --component packages/cli`. The observed
workflow and proposed stages are separate: a workflow triggered by a tag can
build after that tag, even when Ozagia proposes an extra pre-tag check.
In the JSON report, `observed_workflows` records supported literal GitHub
Actions triggers and job dependencies; GitLab includes are inventoried, while
its rules and inherited job order remain opaque.
`stages` describes the advisory plan. Authority candidates can carry a
component, destination, and channel. Shared workflow evidence stays visible
when selecting a component, but an action with no package association stays
unresolved. A recognized config does not prove a publication ran.
For a hotfix, `--release-line refs/heads/release/1.4` can resolve a local branch
without switching to it. Local ancestry is not evidence of publication or a
support commitment. If a branch and a tag share a name, use an explicit
`refs/heads/` or `refs/tags/` prefix to select one.

Use `--manifest` to select trusted organisation and project metadata. Use
`--new` when there is no checkout yet:

```sh
ozagia process profile --manifest organisation.toml --project ledger-cli --json
ozagia process plan --new --manifest organisation.toml \
  --project ledger-cli --organisation example --project-type cli
```

For example, an `organisation.toml` for a team with library and CLI projects:

```toml
schema_version = 1

[organisations.example]
profiles = ["engineering"]

[profiles.engineering.settings]
formatter = "ruff format"
ci = "Lint and test proposed changes"

[project_types.cli]
profiles = ["cli-defaults"]

[profiles.cli-defaults.settings]
smoke = "Install the candidate and check --help"

[teams.tools]
organisation = "example"

[projects.ledger-cli]
organisation = "example"
project_type = "cli"
owner = "tools"
lifecycle = "planned"

[projects.ledger-cli.settings]
release = "none"
```

Setting values are inert recommendations, not executable commands. Declared
owners are relationships, not permissions. A profile's `settings.owner` can
suggest a declared team for a new project without assigning it. An individual
owner can be declared as `owner_principal`, referencing `[principals.<id>]`.
To record a required gate, add a `[policies.<id>]` table with `organisation`,
`gate` and `requirement`, and reference it in the governing organisation's or
unit's `policies` list.
For a typed graph with those relationships and the resolved profile, use
`ozagia federation organisation --manifest organisation.toml --project ledger-cli`.

The existing `ozagia process list`, `start`, `run`, `status`, `stop`, and
`logs` still manage local operating-system processes; they are separate from
the advisory catalogue and planner.

### Compare or supplement the local profile

```sh
ozagia process import-backstage catalog-info.json --json
ozagia process profile-diff --previous previous.toml --manifest current.toml --project ledger-cli --json
ozagia process profile --manifest current.toml --project ledger-cli --host-evidence rules.json --json
```

Backstage imports are previews of catalogue relationships, not ownership
assignments. Profile comparison takes two locally selected revisions and
shows effective changes before any adoption. Host evidence is an explicit
local observation; the command never queries the host or grants permission.

`plan --backstage catalog-info.json` attaches the same catalogue preview to a
plan. It does not adopt catalogue owners or follow location targets. JSON is
supported directly; YAML needs PyYAML installed in Ozagia's environment.

`--host-evidence` takes a JSON object with `schema_version: 1`, `project`,
`manifest_digest`, and `observations`. Use `selection.project` and
`manifest.digest` from `process profile --json`. Each observation names a
resolved `policy` and its `policy_digest` from `requirements[].source.record_digest`,
an exact host `target`, an `enforced` boolean, and timezone-aware
`observed_at` and `expires_at` timestamps. A matching, current observation
reports what the supplied file says about that target. Its digest makes the
input reproducible but does not authenticate it or prove enforcement elsewhere.

See the [original implementation plan](plans/2026-12-10_process_library_implementation.md)
and the [accuracy and interoperability plan](plans/2026-12-10_process_advisor_accuracy.md).

### Exchange plans and results with CI, release, and test platforms

Run the export in the platform's checked-out source revision (or generate it
before the run and supply it as an input artifact):

```sh
ozagia process export-handoff --root . --provider github-actions --intent release > handoff.json
```

Use `gitlab-ci` for GitLab pipelines or `generic` for other platforms. The
handoff contains the commit, selected component, advisory stages, evidence
expectations, and a content digest. A hotfix export requires the selected ref
to resolve to the checked-out commit. The workflow should compare `commit`
with the revision it actually tests (`GITHUB_SHA` or `CI_COMMIT_SHA` where
those variables identify that checkout). Existing CI still owns execution
and release decisions. Archive the handoff alongside reports using GitHub's
artifact upload step or GitLab's `artifacts:paths`. JUnit artifacts may also
be registered with GitLab's `artifacts:reports:junit` or another test viewer.

To tie an integration, release, or test result to a specific handoff, have
the platform produce a receipt like this (replace the placeholders with the
values from the handoff and the actual platform run):

```json
{
  "schema_version": 1,
  "provider": "github-actions",
  "commit": "<handoff commit>",
  "handoff_digest": "<handoff digest>",
  "kind": "test",
  "stage": "check",
  "run_id": "123456",
  "conclusion": "passed",
  "artifact_digest": "<SHA-256 of the JUnit XML bytes>"
}
```

Use `kind: "integration"`, `"release"`, or `"test"` and a stage present in
the export. For example, a release platform can return a `build`, `draft`,
or `publish` receipt with the digest of its output artifact, when the handoff
includes that stage. Conclusions are `passed`, `failed`, `pending`, or
`unknown`; the artifact digest is optional. Return all artifacts even if a
check fails so Ozagia can report that failure.

```sh
ozagia process import-results --handoff handoff.json \
  --receipt test-receipt.json --receipt release-receipt.json \
  --junit junit.xml --native-run run.json --json
```

`--native-run` accepts a saved GitHub Actions workflow-run or GitLab pipeline
API JSON object. It correlates that record by commit only; a receipt also
binds to the handoff digest. Ozagia marks JUnit reports without a matching
test receipt digest as unbound. Imported results are reported observations:
digests detect mismatches, but do not authenticate the platform, independently
verify delivery, or satisfy a runner or policy gate. The exchange uses local
files and does not require platform credentials in Ozagia.
