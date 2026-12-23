# Test management and affected-test policy

`ozagia.core.testing` is a deterministic test-selection layer. It answers
*which test files should run for this change?* and records why. It never runs
them, never calls a model and never reaches the network. A plan is evidence
for a caller or a person, not a test result.

The existing captured-pytest selector in `ozagia.intent.affected` remains the
executor for interactive shell commands; a captured `cargo test` uses
`ozagia.intent.affected_cargo`. This module adds the policy surface,
the graph-aware planner and the integration points for bounded tasks and code
review.

## Check a local change

In a trusted Python checkout, run `ozagia check --changed`. The command
selects tests for tracked and untracked changes since HEAD and runs pytest.
One user can run it without identity setup, a graph build or another agent.
If no fallback is configured, affected mode uses best-effort selection with
a warning when coverage is uncertain. Explicit fallback settings still apply.
Use `--json` for the plan, test results and unsupported files. Missing tests,
refused plans and STOP/PAUSE prevent a broad implicit run. A mixed selection
runs the Python files and returns 2 if those pass but other files remain.
`ozagia check` without selectors still runs the ordinary pytest suite.

Use `ozagia check --integrated --json` in a clean, trusted checkout to
select tests for the change from HEAD's first parent to HEAD. For a merge
this covers the changes introduced on the destination branch. The report
includes both commit IDs under `integration`. A dirty checkout, missing
parent, or change to HEAD or workspace files during the check prevents a
passing result. Use the checkout's test environment and dependencies.
For Ozagia's own `src/ozagia` layout, the test process uses the checkout's
`src` as `PYTHONPATH`. A preflight import must resolve to the local package,
even when the command itself runs from another editable installation.

These are self-checks. A local verifier exit can advance an authorized
project task under its existing policy. It cannot establish separate reviewer
identity or satisfy an explicit independent approval requirement.

## Tests as a first-class worker capability

A worker asking for a failing test's output is asking for evidence about the
project. A command such as `python -m unittest discover -s tests | tail -40`
expresses a suite and an output preference; the shell is just one way to
obtain the result. Ozagia should let a worker discover, select, run, and
understand project tests directly, inside the existing permission and budget
boundaries.

- **Discover:** identify the project's runner, test locations, selectors, and
  prerequisites from project configuration and evidence. Report uncertainty
  when the project has no clear test contract.
- **Select:** reuse the affected-test planner. Explain what a narrow check
  covers and what remains untested. Honor explicit suite requests; never
  silently substitute a subset.
- **Run:** execute a project check against the current workspace and return
  the effective selection, exit status, elapsed time, and useful output to
  the requesting worker. The worker decides what to repair and when to rerun.
- **Understand:** distinguish assertion failures, collection or startup
  errors, timeouts, and missing prerequisites. Preserve failure locations and
  link to full evidence when compact output omits details. Associate results
  with the workspace state that was tested.

Developer checks support the edit–test–repair loop. Independent acceptance
can reuse execution infrastructure while keeping its own criteria and
evidence. A selected test plan, a passing targeted run, and a passing
acceptance gate are separate claims.

The [Workboard benchmark](plans/2026-12-11_reference_build.md) exercises the
first slice: a worker can ask for CLI smoke results or developer test output
during the build. Project-wide discovery, graph-aware selection, and durable
test evidence remain integration work for that worker-facing capability.

Before editing, `dev_plan_tests` accepts proposed repository paths, rather
than requiring a Git diff. It reports graph freshness, linked test IDs and
selection reasons, fallback, and coverage gaps without executing anything.
Regular coordinator editing workers can use it without enabling pytest.
Graph links and project-declared mappings explain what to check; they are
separate from measured line or branch coverage and from passing test results.

### Tenet contract evidence

For a project exporting Tenet-compatible OpenAPI, opt into the adapter in
`.ozagia.toml`:

```toml
[adapters]
modules = ["ozagia.integrations.tenet:register"]
```

Put the exported JSON at `contracts/openapi.json` and optionally declare
individual rule-to-test relationships in `contracts/gamma-tests.json`:

```json
{
  "links": [
    {
      "operation": "checkout",
      "rule": "requires_prior",
      "value": "addToCart",
      "test": "tests/test_ordering.py::test_checkout_without_cart_raises",
      "outcome": "rejected"
    }
  ]
}
```

`value` is the exact declared rule value (one entry for a list-valued rule).
`test` is an indexed test's repository-relative file and qualified name.
`outcome` is `allowed` or `rejected` and describes the expected behavior in
that test. Use `dev_gamma_contracts` with the OpenAPI operation ID to see
rules, linked tests, mapped outcomes, and unresolved mappings in the graph.
These are project declarations; they do not report that the test ran or that
it asserted every property of the rule.

### Patterns from other harnesses

| Reference | What it provides | What Ozagia can reuse |
| --- | --- | --- |
| [Codex cloud environments](https://developers.openai.com/codex/environments/cloud-environments) and [AGENTS.md](https://developers.openai.com/codex/guides/agents-md) | Project instructions tell the agent which checks to run; a prepared environment gives those commands the runtime and dependencies. | Resolve the runner, working directory, and environment together. Report missing prerequisites as setup problems. |
| [Aider testing](https://aider.chat/docs/usage/lint-test.html#testing) | A configured command or `/test` runs the suite and feeds failures and output into the repair loop. Automatic runs after edits are opt-in. | Return actionable feedback to the editing session and let the worker decide when to rerun. |
| [Claude Code hooks](https://code.claude.com/docs/en/hooks) | Hooks return feedback after edits or when the model tries to stop; projects can put checks at either point. | Treat on-demand checks and a completion gate as separate controls. Use the existing outcome policy for completion. |
| [VS Code Testing API](https://code.visualstudio.com/api/extension-guides/testing) and [agent testing guide](https://code.visualstudio.com/docs/agents/guides/test-code-with-ai) | Test adapters expose discovered test items, run profiles, and per-test results. The agent guide emphasizes matching project setup and diagnosing the source of a failure. | Use stable selectors and typed results; keep framework-specific execution and interpretation in a runner adapter. |

The first production slice, `dev_run_tests`, uses `ozagia.core.testing.plan`
for affected selection and `ozagia.core.task_exec.LocalExecutor` for bounded
pytest execution. Set `OZAGIA_WORKER_TEST_PYTHON` to the absolute path of a
trusted project interpreter to enable it for regular coordinator editing
workers, or start the MCP server with `--test-python PATH --allow-tool
dev_run_tests`. This authorizes running trusted repository code locally; the
executor uses a minimal environment but is not the Workboard sandbox.

The tool accepts `affected`, `all` (all discovered files within policy), or
`files` (explicit discovered test files). It returns what ran, the exit or
timeout, bounded pytest output, and a receipt under the Ozagia state directory
with workspace pins before and after execution. A full selection over the run
cap is blocked rather than silently shortened.

Evaluate against an arm that can run the same tests in the same environment
and budget. The restricted Workboard baseline tests the availability of
feedback; a test-capable command baseline is needed to test whether
structured feedback and selection add value. Measure time to first useful
result, failed checks followed by edits and successful reruns, repeat checks
on unchanged state, test time, and independent acceptance.
The [test-capable Workboard matrix](../evaluation/reference_build/workboard-v1/matrix.test-capable.json)
compares a fixed command interface with named checks. Both interfaces use
the same sandbox, scripts, outputs, and limits. This isolates the interface
change; graph-based selection is a separate comparison for an existing repo.

## Modes

From least to most inclusive:

| Mode | What is selected |
| --- | --- |
| `none` | No tests. A deliberate decision for docs-only, config-only or review-only work. |
| `smoke` | Test files the graph links to the changed files. |
| `affected` | Graph-linked tests, changed test files, tests that failed in the last known run, flaky tests and tests of the changed files' packages. |
| `package` | All tests in the changed files' packages/modules, still capped. |
| `all` | Every discovered test file, still capped and with omissions reported. |

Adapter-specific relationships such as a test mentioning a scenario, seed,
pack, or table are descriptive evidence only. They do not establish complete
behavioral coverage and do not suppress the configured fallback. A narrower
data-driven plan requires an explicit completeness declaration in validated
project configuration; Ozagia core does not infer that contract from mentions.
Graph-derived test paths are accepted only when repository-relative and free
of traversal components. JSON data files are source changes unless their
recognized filename identifies them as configuration.

An optional `[test_coverage]` section in the repository's `.ozagia.toml` can
declare complete mappings when the project has reviewed its data loading and
test coverage. User and environment config cannot assert project coverage.
Every mapping must
name changed-path globs, existing discovered test files, `complete = true`,
and a non-empty evidence note:

```toml
[[test_coverage.rules]]
paths = ["scenarios/**", "seeds/**"]
tests = ["tests/test_scenario_loading.py", "tests/test_seed_loading.py"]
complete = true
evidence = "These tests cover all runtime consumers of scenario and seed data."
```

The planner validates this contract on each plan. Invalid declarations are
reported and ignored. Rules apply only to matching changed paths; in a mixed
change, every other source file still needs usable graph or package evidence,
or the configured fallback runs. The declaration selects named test files; it
does not claim those tests passed. When these rules are configured,
`dev_run_tests` includes `declared_test_evidence` in its response and receipt.
For each rule it records missing test files and whether all mapped files were
included in a passing run on an unchanged workspace. A failure of the overall
run does not identify which mapped rule failed. The evidence applies to the
receipt's workspace fingerprint; compare it with the current workspace after
edits before reusing it. Even a passing run does not independently establish
that the declaration covers the behavior, or that every case in a file ran.

For coordinator implementation sessions with worker test execution enabled,
completion also checks that every test file declared for the final changed
paths has passing evidence on the final workspace fingerprint. Separate runs
can supply evidence for different files. A later unsuccessful run invalidates
evidence for the files selected in that run. Missing or stale evidence leaves
the result at **Needs review** with the missing file names if they cannot be
resolved. When a clean worker report lacks current evidence and there is
allowance left, the coordinator gives the same session one follow-up, capped
at eight model steps and subject to the original budget and permissions.
The worker can run the missing tests and repair failures using its existing
tools. The coordinator reads the resulting receipts even if the follow-up
ends without a final report. It does not execute the declared tests itself.
Older receipts without a repository identity cannot satisfy this check.

These declarations affect `ozagia.core.testing.plan` only. Captured pytest
commands continue to use `[tests] select` or `testing.captured`; a project
coverage declaration never narrows a command typed as `pytest`.

A changed test file, a test file that failed in the last known run and a test
file containing a flaky test are **mandatory**: they are selected whole-file
and are never silently dropped by `max_tests`. If the mandatory set itself
exceeds the cap, the plan keeps the mandatory tests and reports
`cap_exceeded` with the optional tests that were omitted.

`none` is explicit: no test is selected even if a failed or flaky test is
known. The plan records that decision and `not_assessed` says the changed
files were not exercised.

## Policy precedence

Highest first:

1. a bounded task specification's own `test_policy`;
2. the repository `[testing.tasks]` entry for the task class;
3. a matching repository `[testing.paths]` glob for the task's paths;
4. the repository or user `[testing]` settings;
5. the built-in default.

The default for a bounded task is `affected`. An interactive captured pytest
uses `testing.captured`, which defaults to `all`: a typed `pytest` is not
silently reduced to a subset. An explicit `[tests] select` in `.ozagia.toml`
still wins over `testing.captured` (see below).

When several path globs match, the most inclusive mode wins for the task
(`none < smoke < affected < package < all`); within one path, the first
matching entry in TOML order wins.

```toml
[testing]
mode = "affected"
fallback = "all"          # all | refuse | affected_with_warning
max_tests = 50
timeout_s = 300
captured = "all"          # interactive default; [tests] select wins if set

[testing.tasks]
code_review = "none"
diff_review = "affected"
test_triage = "affected"
repo_scan = "smoke"

[testing.paths]
"docs/**" = "none"
"src/**" = "affected"
```

The scalar settings are registered in `ozagia.core.settings` and therefore
follow the normal user < repository < environment < override precedence. The
two override tables are open-ended; they are validated by the same parser and
are reported by `settings.testing_overrides(root)` (and as individual
`testing.tasks.<class>` / `testing.paths.<glob>` entries in `values()`).

## Captured pytest

`ozagia.intent.affected` remains the executor for an interactive captured
`pytest`. It reads, highest precedence first:

1. `[tests] select` in `.ozagia.toml` (`all` or `affected`) when the key is
   present. This setting keeps its original meaning and is never reinterpreted.
2. `testing.captured` from the settings registry (user, repository,
   environment or override), default `all`.
3. `all`.

`OZAGIA_TESTS_ALL=1` on the command or in the caller's environment always
runs the command as typed, before any of the above.

`testing.captured` accepts `none` (or its alias `off`), `smoke`, `affected`,
`package` and `all`. The executor only implements `all` and `affected`;
`testing.captured_select(mode)` maps the rest without overstating what ran:

| `testing.captured` | Captured selector | Effect |
| --- | --- | --- |
| `all` | `all` | Run the command as typed. |
| `affected` | `affected` | Run the linked tests and report the rest as not run. |
| `smoke` | `affected` | Use the affected subset (over-inclusion). |
| `package` | `all` | The affected selector is narrower than `package`; run everything rather than under-run. |
| `none`, `off` | `all` | Selection off: run the command as typed. |

`[tests] cache = true` still controls the test-result cache independently of
the selector. A malformed `.ozagia.toml` or an invalid `testing.captured`
falls back to `all`; a captured command is never silently made partial by a
broken config.

## Captured cargo test

A typed `cargo test` uses the same settings and precedence through
`ozagia.intent.affected_cargo`. Selection and the cache are at Cargo-target
granularity:

- a changed library or binary file selects every default test target of that
  package (library unit tests, binary unit tests, integration tests and
  doctests), plus the tests of workspace packages that depend on it,
  transitively;
- a changed integration test, benchmark/example target or helper module
  selects only the targets whose module tree contains it;
- a changed `Cargo.toml`, `Cargo.lock`, toolchain file, `.cargo/config`,
  `build.rs`, proc-macro crate, non-Rust file, a Rust file outside every
  target, or a changed bench/example target runs the command as typed;
- a target is cached only when its key matches and every test in it passed or
  was ignored; a failure removes the key, so it runs again;
- a target with `test = false` is not selected, counted or cached (its unit
  tests are not run by a plain `cargo test`; the package's doctests still
  are);
- a target with `harness = false` makes the command run as typed, with
  `ran all tests: a target uses a custom test harness`: ozagia cannot parse a
  custom harness's output as libtest, so it neither narrows nor caches it;
- `OZAGIA_TESTS_ALL=1` always runs the command as typed.

A narrowed run names its targets explicitly (`cargo test -p a --test
integration --lib --doc`), so only linked targets execute. The command's
package selection (`-p`), features, profile, toolchain and environment are
part of the suite key. A typed test filter, `--lib`/`--test` selection,
`--no-run`, `--all-targets`, a `--manifest-path` to another manifest, or a
working directory other than the project root runs as typed. Captured runs
drop `-q`/`--quiet` so Cargo's target headers and libtest lines can be
parsed; the visible output remains the bounded tail.

Cargo's stable human output is parsed, not nightly JSON. The head line and
target-level counters mirror pytest:

```
[ozagia] cargo test passed (affected subset: 6 of 8 tests run, 2 not run): exit 0, 0.2 s, 5 passed, 0 failed, 1 ignored
[ozagia] ran 6 affected tests of 8; not run: 2 tests in 2 targets (-p b --lib, -p b --test other); run all: OZAGIA_TESTS_ALL=1 cargo test
```

Slow targets (> 5 s) are reported; per-test timing and flaky detection need
Cargo's unstable JSON format and are not attempted.

A captured `cargo test` that fails feeds the session's working set and the
root test record like pytest: its `[ozagia] failed test:<rel>::<qualname>`
lines become failing entries, affected/cached subsets are filtered (they clear
no unrelated failure), and an early stopped run is marked as such. A cargo run
clears only cargo failures, and a pytest run only pytest failures, so a mixed
repository cannot clear the other runner's failures. Doctest failures are not
given an invented test key, so a run that names fewer failures than its summary
counts stays incomplete.

## Failure classes

`ozagia.core.failures.classify(returncode, timed_out, stdout, stderr, *,
command, first_party, interpreter, root)` gives a pytest (or other command)
result one class, with the lines that decided it as `evidence`, a one-line
`detail` (at most 300 characters) and `items`, the class of each failing
item (`[{"node", "class", "module"?}]`, at most 50). It runs nothing and
reads at most the first 16,000 and last 48,000 characters of each stream.

The output is parsed into structure first, and only the places where
pytest states a cause are read: collection-error blocks and the conftest
`ImportError` block, each failed or errored test's block (its exception
`E` line: the first exception line of the last exception in the block;
deeper-indented `E` lines after it, such as assertion diffs, are
continuations), the reason after ` - ` in the short summary's
`FAILED`/`ERROR` lines, pytest's own startup and usage errors at column 0,
and the daemon's `[ozagia] failed test:`/`error test:`/`collection error`
lines when they follow its head and run to the end of the text.
`Captured stdout/stderr/log` sections, warnings and anything else the code
under test prints are skipped, so they cannot decide the class.

Each failing item gets a class from its own cause: `environment` (an
import error of a module that is not first-party, a missing shared
library, a `FileNotFoundError` for a bare program name raised through
`subprocess`), `collection` (in a collection block: a first-party import
error, a syntax error, any other cause; anywhere: `fixture 'x' not
found`), `assertion` (`assert`, `AssertionError`, `Failed:`) or `error`.
The run's class, first match wins:

| Class | Matches |
| --- | --- |
| `harness` | Only when the exit code is None, 126 or 127, or nothing shows pytest started, and never for exit 0: `FileNotFoundError`/`PermissionError` or `command not found` naming the command's program or the interpreter, `can't open file`, exit 126/127 with no pytest output, a missing working directory. |
| `timeout` | The run timed out, whatever it printed. |
| `passed` | Exit 0. |
| `environment` | Startup: `No module named pytest` from the interpreter, `unrecognized arguments` in pytest's usage error (a plugin that is not installed), a missing executable for exit 127. Items: every failing item has an environment cause. |
| `collection` | A failing item is `collection`; or, with no items, `found no collectors` / `not found` for a node id, no tests collected (exit 5). |
| `assertion` | A failing item is `assertion` (and none is `collection`). |
| `error` | The other failing items, a usage error, `INTERNALERROR`, any other non-zero exit. |
| `passed` | Exit code unknown, and a pytest summary with passes only. |
| `unknown` | No exit code and nothing the rules read. |

So `ModuleNotFoundError: No module named 'numpy'` in a collection block
with `found no collectors` for the node ids in that file is
`environment`: the import error is the cause, the missing collectors
follow from it. A run where one test fails an assertion and another hits
a missing module is `assertion`, with `1 more with an environment cause
(yaml)` in the detail and both in `items`.

First-party names: the caller passes them (`first_party`); the daemon and
the eval harness pass `first_party_names(root, import_roots)`, the
top-level modules and packages (directories holding Python code, found up
to three levels deep so a namespace package such as `acme/proj/__init__.py`
counts) in the root and in each configured import root (`src` by default
when it exists).
Without `first_party`, they come from `root`; without a root, from the
relative paths of the output's traceback frames (`tests/test_x.py:6:`
gives `tests`, `src/pkg/a.py` gives `pkg`). A module that is not
first-party is third-party; a stdlib module the interpreter lacks counts
as third-party too.

For `environment`, the result names the `module`, the `interpreter` and,
with a root, from `ozagia.core.environments.module_environment(root,
module)` (W20), the interpreters that have the module (`available_in`, the
one that ran excluded) and the manifests that declare it (`declared_in`,
`[]` when none does; the detail says `declared in no manifest`). W20
memoizes the answer per root and module and keeps its trust rule, so the
daemon reads untrusted project venvs statically and probes once per module,
not per captured run. Without W20, or when it raises, that detail is left
out; a W20 with only `who_has` gives `available_in` alone.

A captured pytest that did not pass gets a line right after its head, and
when the run is not `environment` as a whole, a `failure item` line for
each failing test or collection error whose own cause is an environment
one (at most 20):

```
[ozagia] pytest interrupted: exit 2, 0.23 s, 0 passed, 0 failed, 0 error, 0 skipped, 1 collection errors
[ozagia] failure class environment, module numpy: missing module numpy (third-party) under /usr/bin/python3; available in /repo/.venv/bin/python
```

```
[ozagia] pytest failed: exit 1, 0.1 s, 0 passed, 2 failed, 0 error, 0 skipped
[ozagia] failure class assertion: 1 failed with assertion output; 1 more with an environment cause (yaml)
[ozagia] failure item environment test:tests/test_a.py::test_yaml, module yaml
```

The test record (`<state dir>/working_set/tests.json`) keeps, for captured
runs only, `failure_class`, `failure_module` and `failure_items` (read
from those lines after the daemon's own head, the last one in the text, or
`passed` for a head with status passed), and no other output text.
Compound runs (`pytest ... && cat notes.txt`) get no class: their other
commands could print a head. Records written before have none of the
fields and load as before. Goal criteria `test_passes`/`test_fails` decide
per test: `unknown` when the test's own item is `environment`, or the
whole run is `environment` or `harness` (or `collection` of a module that
is not first-party); a test that failed an assertion in the same run
still decides, and a pass still decides (see `docs/goals.md`).

## Planning

```python
from ozagia.core import testing

plan = testing.plan(
    root,
    base="HEAD",            # or an explicit base commit
    head=None,              # None compares against the working tree
    changed=None,           # or an explicit repository-relative list
    task_class="code_review",
    graph_path=None,        # default <root>/.ozagia/graph.json
    max_tests=None,         # overrides the policy cap
)
```

Changed files come from an explicit list or from
`git diff --name-status base..head`. When the comparison is against the
working tree (or a `head` that is the checkout `HEAD`), untracked files are
included. Deleted files stay in the list so tests that imported them are
selected.

Graph evidence is read from an existing snapshot, read-only. It uses:

- `File -has_test-> Test` and `tests_module` / `mentions_file` edges;
- `intent.common.covering_tests` for each changed `File` node;
- `Test` nodes and their files for discovery and node ids;
- the changed test files themselves.

A snapshot is trusted only when `DevMemory.staleness()` reports `fresh`, the
recorded root matches, and the recorded HEAD matches the planned head when one
is known. `missing`, `stale`, `unknown` and `error` snapshots are reported in
`graph.freshness` and never used to claim affected coverage.

`tests/results.json` under the state directory supplies last-known results.
Tests that failed in any suite's latest run and tests containing a flaky node
are selected whole-file. A test file that no longer exists is recorded as
omitted rather than selected.

### Fallback

A changed file with no linked test uses `fallback`:

- `all` (default): select every discovered test file, record
  `fallback_reason` and say that affected coverage was not assessed.
- `refuse`: select nothing, set `refused` and record the reason. The CLI still
  exits `0` with the refusal report; a strict task with a `test` step fails
  preflight.
- `affected_with_warning`: select a best-effort subset (changed, failed,
  flaky, graph-linked, package and directly importing Python tests), warn and explicitly say the result
  is not affected-only coverage.

The fallback scans up to 2,048 discovered Python tests in path order, with
a 256 KiB per-file limit and a 16 MiB read budget. It parses absolute imports
for changed modules at the repository root or below `src/` without executing
project code. Relative, dynamic and indirect imports can be missed. These
hints remain subject to the optional test cap.

For `ozagia check --changed` and `--integrated`, `reported_files` lists
selected Python files with at least one test result, including skips.
`unreported_files` lists selections without a result, such as a helper named
`test_coverage.py`. The command warns about these files. Selection alone
does not establish execution, and unsupported file types remain separate.

For a multi-commit branch ending in a documentation refresh, use
`ozagia check --integrated --integration-base FULL_COMMIT --json` with the
reviewed base commit. The base must be a full lowercase 40-character Git
commit ID and a strict ancestor of the clean checkout's HEAD. The report
records the supplied base and checked head. Omitting the option keeps the
first-parent comparison. A branch comparison does not establish a merge.

A missing, stale or unreadable graph uses the same fallback. A graph that is
fresh but does not contain a changed file also counts as unlinked. Changing a
`conftest.py` is treated as unlinked because it can affect tests throughout
its tree.

Docs-only, config-only and empty changes select `none` for `smoke`,
`affected` and `package`. An explicit `all` still selects everything because
that is the command as typed.

### Output

The plan is a JSON-safe dictionary:

```json
{
  "schema": "ozagia.testing.plan.v1",
  "mode": "affected",
  "requested_mode": "affected",
  "mode_reason": null,
  "changed_files": ["src/app.py"],
  "changed_kinds": {"src/app.py": "source"},
  "selected_files": ["tests/test_app.py"],
  "selected_tests": [
    {"file": "tests/test_app.py",
     "node_ids": ["test:tests/test_app.py::test_f"],
     "sources": ["graph"]}
  ],
  "counts": {"changed_files": 1, "selected_files": 1,
             "selected_node_ids": 1, "omitted_files": 0,
             "max_tests": 50, "cap_exceeded": false},
  "omitted": [],
  "fallback": "all",
  "fallback_used": false,
  "fallback_reason": null,
  "refused": false,
  "graph": {"path": "...", "freshness": "fresh", "usable": true,
            "reason": "..."},
  "test_results": {"available": true, "failing": [], "flaky": []},
  "policy": {"mode": "affected", "fallback": "all", "max_tests": 50,
             "timeout_s": 300, "captured": "all", "sources": {}},
  "max_tests": 50,
  "timeout_s": 300,
  "executed": false,
  "truth_assessed": false,
  "claim": "test selection only; no test was executed",
  "not_assessed": ["no test was executed; this plan selects tests only", "..."]
}
```

`mode` is the effective mode: it becomes `all` when the `all` fallback is
used, and `none` for a docs-only or empty plan. `requested_mode` preserves the
policy's mode. `omitted` is bounded; `counts.omitted_files` is the full count
and `omitted_truncated` says when the list was cut.

`truth_assessed` is always `false`. A subset run is never described as a full
pass, and an empty plan is not an empty green result.

## CLI

```text
python -m ozagia.testing_cli policy [--task CLASS] [--path PATH] [--captured] [--root R] [--json]
python -m ozagia.testing_cli plan [--base B] [--head H] [--task CLASS] [--changed PATH] [--max-tests N] [--graph PATH] [--root R] [--json]
```

Examples:

```bash
# The resolved policy and where each value came from.
python -m ozagia.testing_cli policy --root . --json

# Tests linked to a commit range.
python -m ozagia.testing_cli plan --root . --base main --head HEAD

# A refusal is a plan, not a crash.
python -m ozagia.testing_cli plan --root . --changed src/unlinked.py --json | \
  jq '{mode, refused, fallback_reason}'
```

Exit status is `0` for a produced policy or plan, including a `refuse`
fallback, and `2` for a usage, configuration, IO or git error.

## Tasks

A bounded task may declare:

```toml
test_policy = "affected"
# or
[test_policy]
mode = "affected"
fallback = "refuse"
max_tests = 20
timeout_s = 120
```

`TaskRunner.preflight()` computes the plan, records it in the preflight report
and the manifest, and includes it in the `preflight` event. A `test` step
receives the plan in `step["args"]["test_plan"]` and in
`context["test_plan"]`. Under `none` (or a refusal/unavailable plan) the step
is skipped, not executed: the run records `step_skipped` and a skipped step in
the manifest. The runner itself still never runs a test.

## Code review

`review_diff()` adds `test_plan` to the packet, plus `tests_executed: false`.
It does not run tests. When the plan selects test files, the packet's
`not_assessed` names the planned tests as not run. A repository may set
`[testing.tasks] code_review = "none"` to record that review does not need a
test selection.

## Test-impact analogies

`ozagia.core.ocelot_code` can attach an optional `ocelot.impact` section to a
review packet when `ocelot_impact=True` is requested. It builds a change shape
from the reviewed files and the plan above, then groups similar shapes into
candidate test sets. The section reuses the plan; it never re-plans or runs a
test.

The same shape can be built directly:

```python
from ozagia.core import ocelot_code as OC

shape = OC.change_shape(
    root,
    diff="main..HEAD",       # or changed=["src/app.py"]
    with_test_plan=True,     # attaches core.testing.plan
)
result = OC.test_impact_clusters([shape])
```

`with_test_plan=True` stores a compact plan in `shape["test_plan"]` and its
selected files in `shape["planned_tests"]`. `test_impact_clusters` reports
`candidate_tests` and `planned_tests` per cluster, plus
`test_set_complete: false`, `tests_executed: false` and
`truth_assessed: false`. It records `not_assessed` saying that a similar test
set is not complete and a passing subset would not prove correctness.

Similarity is exact structural digest, structural overlap, or an optional
Ocelot analogy when a checkout resolves. Groups never cross shape families
(source, test, docs, config, mixed), so a test-only change is not claimed to
have the same impact as a source change. When Ocelot is missing, exact
digest/overlap clusters are still returned; `state` and `error` report why.

```bash
python -m ozagia.ocelot_code_cli impact --root . \
  --diff main..HEAD --test-plan --json
```

## Limits

- The plan selects files, not individual pytest outcomes for graph-linked
  tests. `node_ids` are graph keys for the tests in a selected file; the file
  is the unit a caller runs.
- Test discovery uses graph `Test` nodes and conventional names
  (`test_*.py`, `*_test.py`, `.test.`/`.spec.` suffixes). Tests outside those
  conventions are not invented.
- Package selection follows changed directories, `src/<pkg>` mirrored to
  `tests/<pkg>`, and graph coverage of files in the changed package. It is a
  heuristic, not language-specific import resolution.
- Graph relationships are only as good as the snapshot. A graph without Test
  nodes or import edges falls back rather than guessing.
- Test-impact analogies are candidates from structural similarity, not a
  completeness proof. They reuse a plan and never execute it; a different
  change with the same tests is not evidence those tests are sufficient.
- No model, network, graph build or test execution happens here.
- `timeout_s` is recorded for the caller that executes the plan; planning
  itself is bounded by file/graph limits and never sleeps.

## Tests

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_testing.py \
  tests/test_tasks.py tests/test_code_review.py tests/test_settings.py \
  tests/test_affected_tests.py tests/test_failures.py
.venv/bin/ruff check src tests
```

## Running the repository suite

The default release gate runs the whole suite. Locally:

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e '.[dev]'
PYTHONPATH=src .venv/bin/python -m pytest -q
```

CI and the release workflow shard the same suite by whole test files with
`OZAGIA_TEST_SHARD=i/n` (1-based, for example `1/4`). Files are assigned
largest-first to the least-loaded shard, so a module's fixtures stay together
and the shards are roughly even by file size. Running one shard:

```bash
OZAGIA_TEST_SHARD=2/4 PYTHONPATH=src .venv/bin/python -m pytest -q
```

Leave the variable unset for the full suite. An invalid value is a pytest
usage error. The shard is a plain pytest collection filter; it is not a
selection policy and does not change what each test asserts.

### Resource assumptions

- The suite is offline: no model calls, provider requests or fixed ports. The
  few local servers bind an ephemeral loopback port (`port=0`) or a Unix socket
  under the test's temporary directory.
- Job and admission tests use explicit small limits and zero floors/reserves
  (`[resources.limits]`, `[resources.admission]`), so they do not depend on the
  host's free disk or memory. Production admission defaults are unchanged and
  are covered directly by `tests/test_resources.py`.
- Temp files live under pytest's temporary base (usually `/tmp`), which must
  allow Unix sockets and executable files. No test writes into a developer's
  ozagia state directory.
- Run the suite from the declared development environment. A few child
  processes use an isolated interpreter (`python -I`) or a temporary `HOME`, so
  they need ozagia (and pytest) installed in that interpreter; a bare system
  Python with only `PYTHONPATH` is not sufficient. The editable `.venv`
  install above is the supported setup.
- Parsers and language servers are optional extras: tests that need
  tree-sitter or pyright report or skip when they are missing. Live language
  server tests additionally require `OZAGIA_LIVE_LSP=1`.
- Some tests use `git`, `rg` and `jq`; CI installs ripgrep and jq. Tests that
  compare against historical commits skip when the commit is not in the clone;
  CI checks out with full history.

## Development checks proposed after the December 12 review

At `05f8522`, a fresh Python 3.13 development environment collected 9,805 tests.
The older local environment failed collection in eleven modules because
cryptography was missing. Preflight the installed extras and report the
interpreter and missing dependency once. Register the runs_default marker used by
the bridge and console fixtures before requiring strict markers.

The current CI matrix runs the same lint and shell syntax steps across eight
Python and shard combinations. Move version-independent checks to one required job
with a pinned toolchain. Keep both Python test lanes. Compare the current
file-size assignment in tests/conftest.py with whole-file scheduling by recent
median duration per interpreter. Use size for unseen files, deterministic ties and
a pinned timing input. Verify disjoint shard membership and equality to unsharded
collection before adoption.

Record slowest shard, wall time, cache misses, skips and first failures. Keep
flaky retries visible. Run generated reference checks and repository shape checks
from staged inputs before push. For web or bundled UI changes, add a required job
covering the build, type check, tests, browser flows and committed bundle
verification from web/README.md. Keep a full release run even if the developer
loop uses affected tests.
