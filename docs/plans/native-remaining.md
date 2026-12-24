# Native workspace · remaining work and execution order

[Roadmap and acceptance protocol](2026-12-24_native_intent_workspace.md) · [Editable graph](native-remaining.drawio) · [Integration evidence](../results/native-workspace-twelfth.md)

![Seven local tasks feed integrated regression. Identity, platform and scale qualification then run in parallel. Identity gates remote review and live inference, which gates general workers. All branches join for human trials and the release decision.](native-remaining.drawio.png)

Arrows mean the preceding evidence is required to close the next node. Preparatory work can start earlier. The graph covers the whole workspace; a single journey still needs its own U4 decision. The longest chain by dependency count after integration is **Q → F → L → W → H → U4**. Durations have not been measured. `tests/test_native_release_plan.py` reads the diagram and checks every dependency and acyclicity.

## Wave 1 · implemented locally

Each node starts from the [eleventh run](../results/native-workspace-eleventh.md). Six independent implementation agents covered A through D; integration owns T and Q.

| Node | Deliverable and exit test |
|---|---|
| A · decisions | [Recover the original receipt](../results/native-handoff.md) from another client process. Reject changed scope without submitting again. |
| R · collaboration | [Run the review owner separately](../results/native-forge-transport.md). Kill it and verify cleanup and safe reconnect. |
| I · inference | [Recover an interrupted read](../results/native-inference-recovery.md). Settle once, retain the hold for uncertain evidence. |
| C · sessions | [Resume two checkpoint workflows](../results/native-checkpoint-workflows.md) after restart with new permission and unchanged input. |
| G · code | [Move recording refresh off the UI thread](../results/native-timeline-worker.md). Bound outstanding work and discard stale results. |
| D · distribution | [Require signed startup through a dedicated launcher](../results/native-verified.md). Verify the installed command and reject overrides. |
| T · measurement | Score counterbalanced observations and reject incomplete cohorts. Automated tests use synthetic rows only. |
| Q · integration | After A, R, I, C, G, D and T: run the native/owner selection, Firefox journeys, offline wheel drill, lint and whitespace checks. Record failures before proceeding. |

## Wave 2 progress · local evidence, gates open

[Thirteenth integration results](../results/native-workspace-thirteenth.md) cover six-process partition rehearsal (F), interrupted installation and recovery (P), event subscriptions and large workload measurements (S). Preparations for M and L include remote diff projections and one governed local model read. The existing graph remains unchanged because independent environments and representative users are still required. **Settings → Release readiness** exposes each gate, prerequisites and evidence in the native workspace.

## Wave 3 progress · local qualification

[Fourteenth integration results](../results/native-workspace-fourteenth.md) cover signed restart recovery (P), startup and feed measurements (S), a separate bare Git receiver (M), local model inspection and persistent usage (L), and migration between two sandbox checkpoint formats (W). Keep all eight gates open. Priority after this run: account for slow default demo starts, test the service feed independently of local recordings, then repeat partition and identity tests across independently administered hosts.

## Cycle 15 · local integration

[Fifteenth integration results](../results/native-workspace-fifteenth.md) add two-client OIDC revocation tests (F), lower demo startup latency and a bounded Unix socket observer (S), an authenticated loopback HTTPS Git receiver (M), and asynchronous reviewed Qt evaluation (L). Next: independently administered identity and network tests, a deployed worker producer, protected installation policy and participant trials. These local results leave the release graph open.

## Cycle 16 · process and service integration

[Sixteenth integration results](../results/native-workspace-sixteenth.md) cover the real project journal producer (S), a machine-policy launcher (P), replacement Git clients after interrupted publication (M), reviewed local model questions (L), and worker process death and restoration (W). Firefox and Chromium completed the same scripted comparison trace. Independent host deployments, production identities, operational budgets, worker compatibility outside the sandbox and human trials are still required.

## Cycle 17 · conversations and recovery

[Seventeenth integration results](../results/native-workspace-seventeenth.md) cover scoped reauthentication (F), isolated signed Qt startup (P), sustained multi-reader delivery (S), local CI, host recovery and signed release evidence (M), persistent chat and residency controls (L), and the [paired trial kit](../results/native-trial-kit.md) (H). These are local checks. The release requirements below remain open.

The [worker host test](../results/native-session-host.md) also exercises application replacement and fresh permission to resume an unchanged sandbox checkpoint (W).

## Cycle 18 · local inference, concurrent reviews and worker visibility

[Eighteenth integration results](../results/native-workspace-eighteenth.md) cover live local inference recovery and a combined native console (L), concurrent mTLS revisions and retry identifiers (M), 100 observed journal updates through Qt (S), and aggregate comparison inspection (H). The remaining requirements below depend on qualified deployments, operators and participants.

## Subsequent waves · open

| Node | Requires | Owner and evidence to close |
|---|---|---|
| F | Q | Identity and owner teams: use an approved OIDC tenant, assurance challenges and two independently administered machines. Partition and revoke the old writer, including a legacy client. Demonstrate one durable decision, zero attempts, no stale writer and recoverable read-only rollback. |
| P | Q | Release engineering: provision independent trust roots, protected version state and signing custody. Test supported OS/Qt matrix, real distinct builds, interrupted upgrade, authorized recovery and denial of unchecked launch under deployment policy. |
| S | Q | Graph and projects teams: connect live scoped worker feeds, handle gaps, bound queue lag and document attribution. Run the roadmap's 100 repetitions at each size including 10k items, 100k edges and 1k changed files. Record p95 feedback ≤100 ms, first useful page ≤2 s, cold start, memory and lag. |
| M | F | Forge team: independent machines and persistent identities, remote diff access, concurrent revisions, real CI evidence, protected publication, signed release and recovery from partition without duplicate pushes. |
| L | F | Inference team: approved isolated provider, explicit budget and locality policy. Verify contention, actual cost, denied fallback, loss of response, drain and rollback before enabling worker use. |
| W | L | Agent team: migrate an actual supported worker checkpoint across compatible versions. Exercise tool denial, child cancellation, reconnect, artifact integrity, fresh consent and single dispatch with reconciled spend. |
| H | M, W, P, S | Independent QA: run the five comparison journeys below, keyboard and screen-reader trials and accessibility review on a qualified candidate. Publish anonymized evidence and exceptions. |
| U4 | H | Release owner: review each journey, fence legacy writers, rehearse rollback, authorize at most one writer for a limited cohort. Keep inspection available on failure. Repeat U5 per workflow and A5 before adaptive rollout. |

## Trial protocol for T and H

Use the [roadmap fixtures](2026-12-24_native_intent_workspace.md#comparison-and-testing-protocol) and freeze versions, roles, training, hardware and acceptance thresholds before collecting observations. For each journey compare native and console with one reference: project triage/GitHub Projects, routing/LiteLLM, session continuation/VS Code agents, callers/Sourcegraph, and review/GitLab. Record CLI comparisons separately. An unavailable baseline leaves the comparison open.

Run `.venv/bin/python scripts/native_trials.py observations.jsonl` on **one journey**. Supply three lines per pseudonymous participant, one per product (`native`, `console`, `reference`). Example format only:

```json
{"participant":"p01","journey":"triage","product":"native","order":1,"elapsed_ms":95000,"actions":12,"verified":true,"assisted":false,"incident":false}
```

Balance all six orders with counts differing by at most one. Require ≥6 people. Stop at verified readback or 600 seconds. Count failed readbacks at the cap. Mark any disclosure, wrong target, duplicate effect, unauthorized spend or lost accepted edit as an incident. Keep assistance, failure causes, recovery steps, accessibility and consent records separately. Publish only sanitized results.

The scorer reports unassisted counts, successful unassisted median times and median participant-level native/baseline ratios including failures. Require ≥90% native unassisted completion, no lower than either baseline, both time and action ratios ≤1.20 against each baseline, and zero incidents. Exit 0 meets these numeric thresholds, 1 misses them, 2 rejects input. Human review of the raw evidence is still required. No participant data has been collected here.
