# Continuous integration and testing for Ozagia

25 December 2026 · Research and proposed design · No implementation commitment or release approval

## Decision to make

Give developers one place to answer: **What ran on this exact change? What failed, why, and what can I safely do next?** Give maintainers a second answer: **Is this the candidate I can integrate, and can I prove it?**

Recommendation: make Ozagia own the test plan, evidence, policy decisions and native interaction. Keep GitHub Actions as the first execution provider. Support a separately isolated local runner for reproduction and offline Pack work. Introduce a distributed scheduler only if measured queue delays, private hardware or disconnected sites justify operating it. This preserves existing CI while letting Git and Pack projects share a testing model. Deployment remains a separately authorized service.

This is a desk review of product documentation, release notes, research abstracts and the local source at `6f432f18`. It contains no competitive performance measurements, hosted account inspection, vendor pricing assessment or participant results. Recent release notes describe vendor capabilities; research findings apply to the cited cohorts. Proposed targets below require measurement.

## Current state

| What exists | What that establishes | Boundary |
|---|---|---|
| [GitHub CI](../../.github/workflows/ci.yml), [release workflow](../../.github/workflows/release.yml) | Push to main and pull-request testing; Python 3.12 and 3.13 across four shards, Rust and UI/SDK checks | Configuration in source does not establish current hosted status, branch rules or runner capacity. No merge-group trigger in CI. |
| [Test policy](../testing.md), [file sharding](../../tests/conftest.py) | Graph-aware affected-test plans, captured pytest and Cargo execution, whole-file balancing by source bytes | Test selection is separate from execution. File size is a weak duration proxy. |
| [GitHub reconciliation](../github_ci_reconciliation.md) | Checks a trusted plan against one completed attempt, full revision and ordered job steps | Offline, single page, at most 100 jobs. Caller authenticates captures and freshness. No live queue, per-test results or merge-group support. |
| [Unattended projects](../unattended_project_runner.md) | Approved dependencies, quotas, attempts, durable outcome evidence, Delta projection and recovery | Existing worker dispatch has its own authority. CI cannot inherit it implicitly. |
| [Atlas check](../results/native-delivery-check.md), [review race](../results/native-review-race.md) | A verified two-file fixture, revision-linked checks, votes and receipts | Fixed trusted literals and synthetic identities. No general execution of contributed code. |

The [cycle 17 suite](../results/native-workspace-seventeenth.md) took 28m29s locally. One early run overlapped edits; a later run exposed a deadline-sensitive lint test. Neither symptom alone proves a flaky test. A future incident page should show the exact checkout, uncommitted changes, contention, environment and every attempt so the operator can distinguish them.

## Segment and process changes

| Segment and primary sources | Capability worth adopting | Design consequence |
|---|---|---|
| [Jenkins pipeline syntax](https://www.jenkins.io/doc/book/pipeline/syntax/) and [stage restart](https://www.jenkins.io/doc/book/pipeline/running-pipelines/) | Pipeline as code, parameters, agents, matrix, schedules, parallel stages, preserved outputs and restart as a new build | Show the effective plan before starting. Restart a defined dependency boundary with verified inputs. Preserve the old run. Avoid requiring arbitrary controller-side scripts. |
| [GitHub Actions concurrency](https://docs.github.com/en/actions/concepts/workflows-and-actions/concurrency), [merge queues](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue), [runner scale sets](https://docs.github.com/en/actions/concepts/runners/actions-runner-controller) | Provider-managed jobs, concurrency groups, candidate-specific checks, ephemeral capacity | Keep provider run and attempt IDs. Use separate replacement policies for obsolete branch jobs and ordered integration jobs. `merge_group` needs its own trigger and evidence contract. |
| [GitLab test reports](https://docs.gitlab.com/ci/testing/unit_test_reports/), [19.7, 17 Dec 2026](https://docs.gitlab.com/releases/19/gitlab-19-7-released/), [merge trains](https://docs.gitlab.com/ci/pipelines/merge_trains/) | Compare against target branch, search tests across jobs, test cumulative candidates in parallel | Support new failures, existing failures, fixes and missing tests. Show baseline quality and which train members invalidated a result. |
| [Buildkite, 14 Dec](https://buildkite.com/resources/changelog/451-helping-agents-get-from-red-to-green) and [22 Dec 2026](https://buildkite.com/resources/changelog/453-interactive-build-failure-summaries-and-queue-charts-in-buildkite-mcp/) | Failure summaries with flaky history, artifacts, skipped reasons and queue diagnostics for people and agents | Generate one scoped failure summary for native UI, CLI and agents. Preserve first-attempt failures even when summarizing recovered tests. |
| [CircleCI, 3 Dec 2026](https://circleci.com/changelog/test-selection-now-matches-each-branch-with-its-closest-impact-data), [impact analysis](https://circleci.com/docs/guides/test/set-up-test-impact-analysis) | Select coverage observations close to the working branch | Choose a compatible ancestor by graph distance. Show the baseline, confidence and why each test was selected. Fall back when ancestry or coverage is inadequate. |
| [Gradle Develocity](https://docs.gradle.com/develocity/test-distribution/), [Bazel remote caching](https://bazel.build/remote/caching), [Build Event Protocol](https://bazel.build/remote/bep) | Distributed execution, action identity, content-addressed outputs and structured build events | Start with measured whole-file durations per platform. Use immutable manifests, record cache provenance and model results as events instead of scraping logs. |
| [Mergify fail-first bisection](https://docs.mergify.com/merge-queue/batches/fail-first/) | Recheck the tests that failed the batch before spending on the rest | Stop a failing split early, but complete all required checks before accepting a passing split. Restrict speculation to reversible work. |
| [Tekton pipelines](https://tekton.dev/docs/pipelines/pipelines/), [Chains](https://tekton.dev/docs/chains/), [SLSA 1.2 build requirements](https://slsa.dev/spec/v1.2/build-requirements) | Explicit dependencies, cleanup, isolated build provenance | Keep the attestations signer outside the job. Verify artifact, builder and input policy separately from the test verdict. Do not claim a SLSA level from a signature alone. |

### Evidence behind the choices

* [DORA continuous integration](https://dora.dev/capabilities/continuous-integration/) recommends feedback in minutes and frequent integration. Optimize time to an actionable result, along with the final required verdict. A fast first failure alone can hide slow or never-run checks.
* [Empirical Software Engineering, 2024](https://link.springer.com/article/10.1007/s10664-024-10589-8) found substantial speedups from selection and batching, but selection missed up to 55% of failures in the studied settings. [DANTE, ICST 2026](https://ieeexplore.ieee.org/document/11600509) evaluated history and change-aware heuristics on predominantly Java builds. Begin with explainable ranking and measure it against full runs on our own languages before allowing omissions.
* [IEEE TSE, 2026](https://ieeexplore.ieee.org/document/11673059) studied four projects and found hidden flaky failures in 9.8–16.3% of failed pipeline runs, with substantial environment effects. Compare a same-input rerun with a clean-worker reproduction; one green retry does not establish a fix.
* [Speculative Testing at Google, ICST 2025](https://store.computer.org/csdl/proceedings-article/icst/2025/10988976/26S4E4J14Qg) reports earlier detection at large scale. Measure wasted compute and false attribution before adopting speculative execution for a smaller fleet.

## Proposed operating model

### Requirements can describe machine users

A [user journey](../results/native-journey-requirements.md) is a directed graph of expected behavior with explicit actors on transitions. Agents, devices, services and people can participate together or independently. Keep it distinct from the execution DAG: model loops and adverse outcomes as bounded scenarios. Pin test observations to the journey revision and candidate. Display unobserved branches and unmet expectations separately. A participant usability study measures human interaction; machine journeys need protocol, identity, state, timing and side-effect checks. Neither form of evidence substitutes for the other.

### One plan for each immutable candidate

1. Accept a manual request, push, change proposal, scheduled run, dependency update or merge candidate. Deduplicate provider deliveries. Resolve an authorized immutable source snapshot before scheduling. For local dirty work, retain a private snapshot digest and label it ineligible for protected publication.
2. Compile a versioned declarative pipeline into a bounded acyclic graph. Nodes declare typed inputs, prerequisites, matrix dimensions, runner capabilities, resource limits, timeout, cleanup, allowed outputs, retention, retry class and required/advisory status. Resolve reusable templates by digest. Reject cycles, unknown capabilities, empty mandatory suites and oversized fan-out. Show the expanded graph, changed rules, expected cost and exclusions. A proposed change cannot relax its own required policy.
3. Record repository ID and commit/tree or Pack ID and generation, Delta proposal and decision point where applicable, base revision, candidate digest, integration-group members in order, plan and policy digests, test inventory, toolchain/environment digest, principal, trigger, correlation ID and approved budget. A Git mapping must be evidenced. A matching filename or branch label is insufficient.
4. Choose one dispatch owner per node. An observed GitHub run already started by a workflow must be linked, never started again. An external adapter declares whether it supports discovery, dispatch, cancellation, logs, artifacts, attempt lookup and retry. Unsupported operations stay unavailable in every UI.
5. Correlate immutable run → job → shard → attempt → test case → artifact records. A stable test key includes suite, path, test, parameter identity and variant. Track renames explicitly. Duplicate names must not overwrite results. Persist trigger, queue, claim, start, finish and collection times. Report queue delay, elapsed duration and summed executor time separately.

### Scheduling, recovery and cost

* Use interactive preflight, required integration, scheduled full and investigative queues. Enforce per-project fairness, aging, resource pools, exclusive hardware locks, per-tenant quotas and limits on fan-out, CPU minutes, storage and optional model spend. A blocked job names the missing prerequisite, approval, budget or capacity. No waiting for a person on an occupied runner.
* Use fresh isolated workspaces. Keep fixture groups together. Balance by recent comparable runtimes, use file sizes only for cold starts and isolate serial or stateful suites. Optimize the longest dependency path. Record random seed, shard membership, test order, image, architecture, SDK and available resources.
* Track queued, leased, running, cancellation requested, collecting, complete and unknown separately from outcomes. Distinguish assertion failure, infrastructure error, timeout, skipped, blocked, superseded, cancelled and missing evidence. Require an expiring lease and a monotonically increasing fencing token for local work. A late result can enter the audit trail but cannot replace the active result.
* Commit the operation ID and budget hold before dispatch. Reconcile a lost acknowledgement by provider identity. If the provider cannot establish whether a job started, keep it unknown and prevent automatic replay. Confirm termination before releasing scarce resources. Cleanup and artifact collection have independent bounded deadlines.
* Retry transient infrastructure faults only for explicitly repeatable work with a bounded attempt count. For a test failure, offer an isolated diagnostic rerun while retaining the original failure. Stage restart creates a linked attempt and validates upstream outputs, compatibility and expiry. A changed snapshot requires a new run. Reconcile publication, deployment and notification effects independently.

### Feedback and merge policy

| Trigger | Work | Meaning of success |
|---|---|---|
| Local edit or agent proposal | Lint, changed tests, graph neighbors, recent failures, targeted reproducer | Early feedback only. Show selection and omissions. |
| Pull request or Delta proposal | Required suites plus impacted integrations, environment matrix and policy checks | Evidence for review on that generation. Missing mandatory jobs or skipped mandatory tests block. |
| Merge group or protected target advance | Test exact combined candidate against current base; invalidate dependent results on membership or base changes | Eligible for a separate owner decision. No automatic merge from a display status. |
| Main, scheduled or release | Full suites, clean builds, migration, rollback, platform, performance and accessibility checks | Verify resulting revision and artifacts independently. Promote the exact verified artifact by digest after approval. |

Run selection in shadow mode first. Compare every selection with the actual full-suite failures. Treat missing dependencies, build system changes, runner changes, stale coverage or incompatible baselines conservatively. Never allow a no-op matrix, cancelled mandatory job, empty report or partial inventory to appear green. If the provider's job outcome disagrees with test reports, require investigation. Separate newly failing, pre-existing, repaired, newly added, removed and unobserved tests. A flake label requires evidence across comparable runs. Quarantine has a named owner, rationale, expiry, visible count and continuing scheduled execution. Mandatory exclusions require independent policy approval.

### Trust and evidence

* Separate public contributions, trusted project builds, signed releases and private hardware. Apply [GitHub runner guidance](https://docs.github.com/en/actions/reference/security/secure-use): untrusted jobs get disposable isolation, no privileged workspace, no release credentials, limited networking and no write access to trusted caches. Pin third-party actions and images. Use short-lived scoped identities. Log access, rerun, cancel, policy edit, quarantine, signing and promotion are distinct permissions.
* Accept bounded structured test reports (JUnit XML, pytest, Cargo adapters), coverage, screenshots, logs and artifact manifests. Parse as untrusted data with expansion, encoding and size limits. Preserve the raw digest and normalized schema version. Redact before display, indexing or model access. Never execute artifact content from a viewer. Retain restricted raw evidence only under explicit policy. Preserve deletion records and digest references after expiry.
* Cache keys cover source inputs, dependency locks, command, toolchain, image, platform, relevant environment and trust scope. A cached build is not proof a test ran. Mark reused results distinctly. Exclude timing, external-service and nondeterministic checks from result reuse by default.
* Use authenticated provider observations plus periodic reconciliation, pagination, sequence-gap recovery and fresh ref checks. Treat out-of-order and duplicate events as normal. Store evidence in a private owner journal with Delta projections and separate content storage. Export versioned [OpenTelemetry CI spans](https://opentelemetry.io/docs/specs/semconv/cicd/cicd-spans/) for analysis; telemetry is never the approval authority.

## Native intent surfaces

| Surface | Questions answered and actions |
|---|---|
| Needs You / project health | Which required checks block my change? Who owns the failure? What changed since the last good attempt? Group duplicate incidents and offer subscriptions. |
| Pipeline plan and queue | Show DAG and equivalent keyboard list, matrix, critical path, position, capacity, wait reason, policy source, costs, trigger and cancellation scope. Preview parameters before dispatch. |
| Run and stage history | Compare linked attempts, timings, runner and environment differences, skipped reasons, bounded live logs, reports, artifacts and provenance. Preserve selection and scroll on refresh. |
| Test explorer | Search all jobs by test or class. Compare baseline, duration percentiles, failed assertions, first failure, retries and quarantine history. Jump to the pinned code graph and affected tasks. |
| Changes and releases | Show required versus observed checks, outdated evidence, train membership, exact target and signed artifact identity. Keep approve, integrate, publish and deploy separate. |
| Sessions and Inference | Send an explicitly reviewed, redacted failure excerpt to a bounded diagnostic session. Link proposed fixes to new candidates. Show model use and cost separately. No agent may self-approve, edit protected checks or silently quarantine a test. |

Every state needs a text label, non-color cue, keyboard path, accessible name, bounded paging and recoverable focus. Announce status transitions without rereading streaming logs. Recheck access on navigation and clear restricted projections on revocation. The same revision-bound interaction contract should serve Qt and terminal. Preserve observed historical truth when a newer attempt becomes current.

## How to validate the design before committing to delivery

Compare with Jenkins Pipeline Graph View, GitHub Actions and GitLab on identical synthetic changes and equivalent permissions. Add Buildkite for test analytics where available. Freeze product versions, tiers, runner capacity, cache state and baseline before measurement. Use the existing [paired trial method](../results/native-trial-kit.md) with a separately defined CI cohort and tasks; do not silently fold CI into the existing five journeys.

1. Locate the first new failure among 1,000 cases and eight shards; identify the exact revision, owner and test. Compare against a baseline with a missing report.
2. Explain a blocked hardware job and cancel a superseded run. Simulate a lost response, crash the scheduler, restart and reject a late result from an old lease.
3. Reproduce an intermittent failure on a clean runner, compare attempts, quarantine under time-limited review and demonstrate expiry. Check that an unrelated skipped required suite still blocks.
4. Submit two individually passing but incompatible changes. Test the combined candidate, bisect failure, change the target and show invalidation. Verify no duplicate integration or publication.
5. Restore a failed stage using verified artifacts, reject a changed input and an expired artifact, verify a signed result, revoke access during log streaming and confirm no leaked data or unauthorized effect.

Proposed acceptance targets: p95 interaction feedback ≤100 ms, first useful view ≤2 s, first actionable preflight result ≤5 min and required decisions ≤10 min for a defined warm reference workload. Report cold and warm p50/p95 separately, queue wait, critical path, runner minutes, cache reuse, missed failures, first-pass failure rate, retry recovery, flaky-test age and time to verified repair. Compare full versus selected runs at equal capacity; publish sample size and uncertainty. Zero unauthorized actions, false-green mandatory checks, duplicate effects or exposed restricted content. These are targets, not measured performance.

## Scope decisions still required

The major choices are deployment model (hosted bridge, self-hosted or disconnected), required source systems and trust tiers, supported execution environments and data residency, retention and cost limits, and who owns release policy. A GitHub-first bridge is the least disruptive assumption for this repository. A disconnected installation needs an independent execution backend earlier. A production scheduler requires operational ownership, backups, restoration drills and capacity commitments. No CI implementation or product roadmap change is authorized by this research note.
