# Intent-to-outcomes provisional starting baseline

Date: 2026-12-01. Decision: **Stage 1B passes provisionally for local
implementation progression.** The outcome establishes a usable starting point
for Ozagia to replace Dev Manager. It does not claim a measured productivity
gain or complete empirical comparison. Revisit after three real
Ozagia-managed outcomes, or earlier when the operator identifies a material
problem.

## Decision

Proceed with Stages 2–7 on the local/offline path using the outcomes journal as
the single canonical workflow store. The Stage 1B capability gate is met by
the approved, verified, recoverable native outcome and its restart, replay,
stale-base, revision, revocation, uncertain-effect reconciliation and
view/journal evidence. A later local HyperQwen graph-mode smoke demonstrates
that the conversational harness can complete a synthetic coding task; it did
not create an Ozagia-managed outcome trail.

Carry real-workflow conversational performance, replication of the small
paired-frame pilot on independent tasks, an independent held-out set, operator
attention, context restoration and production-memory comparison as
characterization work. These gaps do not block local implementation. They do
block claims that Ozagia saves time or attention. In this session the operator
explicitly authorized local HyperQwen testing, a loopback notification smoke,
and SSH worker testing on `192.168.40.19`; this scoped approval does not
authorize cloud/provider use, hosted messaging, production notification/event
integration or general external writes. Those effects retain their existing
opt-in and human-approval gates.

## Measured evidence and limits

| Evidence | Observed result | What it supports | Confidence / limit |
| --- | --- | --- | --- |
| Stage 0 selected workflow, task 262 | 77.68 seconds from task creation to branch; 88.23 seconds to draft PR; 7.233 seconds in the agent run | A measured historical timing reference for one small, one-file task | High for those recorded timestamps; not operator active time, representative throughput, or a direct Ozagia comparison. Several gaps are unattributed. |
| Stage 0 attention | Four recorded attention points; no interruption recorded for task 262 | A useful list of review/validation decision points | Human clicks cannot be distinguished from scheduler events; one task does not establish an interruption rate. |
| Stage 0 recovery example, task 257 | A second attempt began 13m46s after an unreconciled first attempt | Recovery and reconciliation deserve explicit state and return-to-work context | One case; not a typical context-regain duration. |
| Local session-history study | Re-reading, compaction, repeated polling and recovery from lost context are frequent in the local corpus | Prioritize resumable work, concise return summaries, explicit current blocker and next action | Descriptive local telemetry; not a causal or population estimate. See [`2026-11-16_usage_findings.md`](../plans/2026-11-16_usage_findings.md). |
| Stage 1B native pilot | One approved local diff; one decision-request/decision pair; outcome satisfied; active review time unknown | Native local effect, gate, validation, durable receipt and operator decision can form a complete outcome trail | High for this isolated pilot only; no model-backed Ozagia outcome or attention-time measurement. |
| Local HyperQwen harness smoke (2026-12-02) | Local `qwen3.8-27b` completed a synthetic coding task in 6.536 seconds, with 5 turns, 6 tool calls, 0 fallbacks, and two passing tests | The supported graph-mode harness can complete a small coding task with the configured local model | Synthetic project, no canonical outcomes intent/gate/decision/effect receipts; not a real Ozagia outcome or paired-frame evidence. |
| HyperQwen paired-frame smoke (2026-12-02) | Pre-registered A/B: legacy-caller evidence A met the hidden `timeout=0` contract in 3/3 runs; B met it in 0/3; visible checks passed 6/6; one A-style related holdout passed 1/1 | Outcomes differed in the predicted direction under this specific evidence/no-evidence frame comparison; visible tests alone did not distinguish the outcomes | One synthetic task, 3 runs/frame, unknown endpoint sampling default, and one holdout sharing the same falsy-value pattern. Not causal or stable-effect evidence; no outcomes journal or operator measurements. See the [pilot report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md). |
| Stub process-tree samples | Three successful and three timed-out deterministic stub runs, with RSS/PSS/process/thread peaks | Harness orchestration floor and sampler behavior | Not a production-model footprint or Dev Manager comparator. |
| Integrated workflow memory baseline | No comparable historical value exists | Nothing quantitative yet | Unknown. Ambient Dev Manager, Ozagia daemon and OpenCode process observations have different topologies. |

Historical task details and caveats are in the [Stage 0 baseline](intent_to_outcomes_stage0_baseline_2026-11-27.md); native receipts and stub measurements are in the [Stage 1B pilot report](intent_to_outcomes_stage1b_native_pilot_2026-11-30.md).

## Research used to choose the starting point

- Parnin and Rugaber analyzed 10,000 recorded sessions from 86 programmers
  and surveyed 414 programmers. They report that 10% of sessions resumed
  programming within one minute after interruption. This motivates measuring
  `resume → first useful action` and showing task state, evidence and the next
  action on return. It is not an Ozagia target or a personal baseline.
  [Paper, DOI 10.1007/s11219-010-9104-9](https://doi.org/10.1007/s11219-010-9104-9).
- Becker et al.'s 2025 RCT measured 16 experienced open-source developers
  across 246 tasks. The study estimated 19% longer task completion with the
  tested AI tools, despite participants estimating 20% shorter completion
  time after the study. Its tools, sample and task setting differ from
  Ozagia, but it cautions against treating perceived speedup as measured gain.
  [Paper](https://arxiv.org/abs/2507.09089).
- Cui et al.'s three enterprise RCTs with 4,867 developers estimated a
  26.08% increase in completed tasks from coding-assistant access (standard
  error 10.3%), with variation across experiments and developer experience.
  This is a different intervention and organizational setting; it does not
  supply an Ozagia effect size.
  [Management Science paper](https://doi.org/10.1287/mnsc.2025.00535).
- Demirer, Musolff and Yang's 2026 NBER working paper analyzes more than
  500,000 GitHub developers with AI-use telemetry using matched event studies.
  For autonomous agents, it reports cumulative changes of +240% in commits,
  +80% in projects and +30% in releases; the authors also report no increase
  in total usage across four software marketplaces. The design is observational
  and the paper is a working paper; use it to motivate measuring verified
  outcomes, review/integration effort and delivery handoffs, not as an effect
  estimate for Ozagia. [NBER Working Paper 35275](https://www.nber.org/papers/w35275).
- Mockus et al.'s 2026 ESEM paper links AI-suggestion provenance to more than
  400,000 diffs by 10,000+ Meta developers. AI code was used unevenly across
  code contexts; raw review time and outage associations were confounded by
  factors including code centrality. After adjustment, highly central AI-coded
  changes appropriately took longer to review, and the study did not find an
  increase in SEVs at Meta. This is a context-specific observational analysis,
  not evidence that Ozagia review will be faster or safer. It supports recording
  change risk/context and review effort alongside verified outcomes.
  [ESEM 2026 paper](https://doi.org/10.4230/LIPIcs.ESEM.2026.93).
- Borg et al.'s 2026 preregistered, two-phase experiment involved 151
  participants (95% professional developers); a randomized second-developer
  phase (N=75) found no clear downstream completion-time or quality difference
  when evolving AI-assisted code. Its task and assistant setting differ from
  Ozagia agents, but it supports tracking correction and later-evolution cost
  instead of assuming generated work is easy to maintain.
  [Empirical Software Engineering paper](https://doi.org/10.1007/s10664-026-10889-1).
- Brandebusemeyer et al.'s 2026 four-day field study followed 21 developers
  at two SAP sites. Perceived cognitive load varied with both GenAI use and
  task context; wearable physiology added limited information. This motivates
  an optional, context-linked self-rating, kept distinct from timed attention
  and outcome quality. It is descriptive capture, not a validated scale or an
  Ozagia effect estimate.
  [Preprint](https://arxiv.org/abs/2609.37645).
- Taken together with Parnin and Rugaber's resumption result and the mixed
  productivity trials, these studies point to the same evaluation choice:
  measure verified outcomes and downstream correction, operator effort,
  perceived load and recovery alongside wall time. Do not substitute token
  count, raw activity or perceived productivity for those outcomes.

## Tuneable starting checks

Use these as the first operational baseline, not as claims that the system has
already met them:

1. **Outcome quality:** one accepted outcome has a current validation receipt,
   an inspectable evidence trail and a recorded human decision where policy
   requires one.
2. **Effect safety:** replay produces no duplicate write; stale revision/base
   and revoked grant refuse safely; uncertain effects have an explicit
   reconciliation path.
3. **Return to work:** after each observed interruption/resume, capture the
   current blocker and next action. Record a `resume` measurement, then a
   `first_useful_action` measurement with the same run/revision and the resume
   measurement ID as `related_id`; the summary derives elapsed wall time from
   their timestamps. Keep active attention separate: record a directly timed
   `operator_attention` measurement for attention intervals and compare its
   summary separately from resume-to-action time. An optional 1–7
   perceived-load self-rating is linked to work/attempt and task context; it
   remains descriptive, separate from attention and outcome quality. These are
   capture paths, not evidence until real outcomes are recorded.

   ```sh
   ozagia outcomes measurement record --intent INTENT --revision-hash REV \
     --kind resume --measurement-id resume-1 --run-id run-1 \
     --observed-at RESUME_EPOCH_MS
   ozagia outcomes measurement record --intent INTENT --revision-hash REV \
     --kind first_useful_action --measurement-id useful-1 --run-id run-1 \
     --related-id resume-1 --observed-at ACTION_EPOCH_MS
   ozagia outcomes measurement summary --intent INTENT
   ```

   Replace the uppercase placeholders with IDs and the observed timestamps in
   epoch milliseconds. If the operator takes attention intervals, record those
   separately with `--kind operator_attention --duration-ms DURATION_MS`.
4. **Memory:** capture at least three real Ozagia CLI process-tree runs with
   `--sample-process-tree`; report median and range for idle RSS, peak RSS/PSS,
   process count and threads. Label these Ozagia measurements. Do not invent a
   Dev Manager comparison where no comparable baseline exists.
5. **No speedup presumption:** compare end-to-end time to verified outcome and
   correction/rescue effort on the first three real outcomes. A result can be
   slower and still be useful if quality, recovery or operator control improves;
   it must be reported as such.

The first three outcomes are a calibration checkpoint, not a statistically
powered experiment. Preserve raw observations and confidence labels so the
operator can revise this baseline during ordinary use.

The first reviewable expertise starting point is the inactive
[resume-from-canonical-state candidate](intent_to_outcomes_initial_expertise_candidate_v1.md).
It encodes the return-to-work summary and current-gate/project-scope checks
already exercised in local fixtures. Review and tune it for the actual intent
before activation; its effect is unmeasured.
