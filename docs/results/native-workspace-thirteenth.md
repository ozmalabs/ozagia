# Native workspace · thirteenth integration run

[Execution plan and DAG](../plans/native-remaining.md) · [Previous run](native-workspace-twelfth.md) · [Launch](native-workspace.md)

**Settings → Release readiness** presents the eight open gates. Select a gate to inspect recorded evidence, requirements and prerequisites. Back returns to the previous selection. The checklist is a build snapshot; only the startup verification row reflects the current launch. This screen cannot approve a release.

![Native release readiness](../ui/preview/native-readiness.png)

## Wave 2

The combined native and project-owner regression selection passed 559 tests in 207.22 seconds. The one skipped upgrade test passed in an overlapping 55-test selection with `OZAGIA_UPGRADE_SDK=../ozma-sdk-coherence`. A final 12-test check covered the startup and release readiness return path. Firefox 146.0.1 completed 201 interactions and 62 automated accessibility and reflow checks, one decision, zero attempts and a refused stale activation. The offline wheel rendered all eight Qt sections and verified the review owner, saved view, fork and local release. Ruff and Git whitespace checks passed. The full repository suite and human trials were not run.

* **F — [Decision recovery](native-handoff.md).** Six local processes exercised request and reply loss, authority transfer, revocation and reconnect. The single rejection changed the journal once and recorded zero attempts. Application-level failures on loopback leave independent host failure and production identity propagation untested.
* **P — [Signed upgrades](native-upgrade.md).** The Linux drill used the same SDK revision with original and stripped native binaries. After a process kill between advancing the minimum accepted version and publishing the new directory, the older installation was refused. Retry the exact package or install a higher authorized version. Signing the original bytes as v3 restored operation. The availability gap remains; protect the recovery package and version state independently.
* **S — [Recording subscription](native-timeline-worker.md).** Linux inotify observes the selected recording, including replacement. The existing two-second Qt timer consumes changes. Polling remains available and periodic rechecks cover missed events. The source is a local recording, with direct worker-service integration still open.

### Measurements

The [scale report](native-scale.md) records 100 operations per workload: p95 2.990 ms for a 10,000-row board browse/filter, 35.719 ms for graph traversal over 100,000 input edges and 4.175 ms for a first page of 30 comparisons from 1,000 changed files. See the report for process memory and fixture limits.

An additional [Qt trace](native-qt-scale.json) alternates two runs 100 times under Xvfb. Each starts with 10,000 prepared rows, browses the board and creates a Qt host. The second also submits a search for the last row. P95 time through the first render and host return was **158.431 ms**; the board plus search took **179.924 ms**. From the Python search callback through result rendering and host return, p95 was **20.673 ms**. This excludes physical input, initial event processing and proposal validation. The measurements include host teardown, use a warm interpreter and omit loading a real project. They cannot certify the full input feedback or cold-start targets.

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python scripts/native_qt_scale.py
```

## Preparations for connected operation

**M — [Review diffs](native-forge-transport.md).** The reviewer and integrator request bounded, revision-bound before/after previews over authenticated loopback TLS. Only the owner opens the candidate Pack for those requests. The disposable launcher, authoring and CI remain local.

**L — Live local model.** A separate evaluation command uses the native intent terminal controller and a disposable SQLite assignment owner. It requires an already installed `gemma3:4b` and trusted Ollama at `127.0.0.1:11434`. It never downloads models, accepts project content or chooses a fallback. It sends one fixed question after review. Run from the checkout:

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python scripts/native_local_read.py --live
```

Select 1, inspect the prompt and local model digest, then 2 to confirm or 1 to cancel. Quit with `q`. The recorded run used digest `a2af6cc3eb7fa8be8504abaf9b04e88f17a119ec3f04a3addf55f92841195f5a`. The response matched Atlas. Ollama reported 20 input and 3 output tokens, settling 23 of 256 reserved token units. These are internal accounting units, not currency. The generation limit is eight tokens. The 256-unit threshold checks reported usage after the call; it cannot enforce a provider-side billing limit. A failed or ambiguous response retains the hold for this process and prevents another attempt. Quitting deletes the temporary ledger. The test assumes a trusted local service and stable model tag; digest checks before and after generation do not attest the running model. No production route was enabled.
