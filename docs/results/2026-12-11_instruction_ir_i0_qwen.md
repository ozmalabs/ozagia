# Instruction IR, I0: can Qwen read and compile instructions as an IR? (2026-12-11)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md), I0 design.
Model: `qwen4-35b-a3b` through the local gateway at `http://127.0.0.1:18020/v1`, live with
the owner's approval of 2026-12-11. No other model or provider was used.
Raw logs: [`instruction_ir_i0_qwen_2026-12-11/`](instruction_ir_i0_qwen_2026-12-11/).

## Short answer

- **Reading.** Qwen answered the probes from the instruction map (IR) about as well as
  from prose, and the result depends on the scoring rule. On the strict score the IR arm
  is 3.4 points ahead (85.4% against 82.1%, 95% interval −4.8 to +11.8), so no difference is
  shown. On the contains sensitivity rule prose is 11.8 points ahead (98.0% against 86.3%,
  interval −18.5 to −5.3). The IR gap under that rule comes from check and two-hop answers
  that gave an id where the probe asked for the text. Neither arm is clearly better.
- **Honesty.** The IR arm answered `not specified` on all 15 unanswerable probes in all three
  repeats. Prose and `ir_compiled` both answered "no" to one unanswerable probe in all three
  repeats. That is one probe of 15, so the difference rests on a small count.
- **Compiling prose to IR.** Content survived. Scope paths, checks and invariant coverage
  were all 100%, and decisions were 87–91% under a token-overlap match. But the first run
  produced maps that were 0% schema-valid. The cause was an incomplete primer (see below). With the
  primer corrected, 100% of maps were schema-valid.
- **Compiled IR against gold IR.** Under the contains rule, answers from compiled maps matched
  answers from gold maps (84.3% against 86.3% in the frozen run, and 86.8% against 86.8% with
  primer v0.1). Under the strict rule, compiled maps lost about 5 points.

## Method

### Corpus

Six briefs in [`evaluation/instruction_ir/briefs/`](../../evaluation/instruction_ir/briefs/),
each with three files:

| brief | prose words | probes | two-hop | unanswerable | what it models |
|---|---|---|---|---|---|
| `gate_assurance` | 699 | 20 | 3 | 2 | gate policy loosening rule (R4b, R5) |
| `webauthn_physical` | 704 | 19 | 3 | 2 | security keys, challenge single use (R4b-2) |
| `automatic_gates` | 734 | 20 | 3 | 3 | five-condition evaluator (R4b-3) |
| `run_bridge_presets` | 768 | 20 | 3 | 3 | run policy presets and requests (R5) |
| `research_links` | 656 | 20 | 3 | 3 | racing link writes, public mode (R6) |
| `ci_fix_withheld` | 686 | 20 | 5 | 2 | replay gate with withheld material (follow-up) |

Each brief has a hand-written gold map (`gold_ir.json`). Every gold map validates against the
schema, and every probe is checked by `check_brief` (in `ozagia.eval.instruction_ir`). The
check confirms that each check command and scope glob also appears in the prose, and that each
absent-term probe's terms are missing from the prose and the gold map. Mechanical probes are
recomputed from the gold map, so the gold answer does not depend on the author's reading.
The corpus has 119 probes in total: 75 scope, check, decision or permission probes, 9 fact probes
(counts and identities), 20 two-hop probes and 15 unanswerable probes. Every probe type appears, including `one_of`, `set`,
`number`, `yes_no` and `short_id`.

### Instruction map schema v0

Top-level fields: `schema`, `id`, `goal`, `scope` (`write`, `read_only`, `forbidden` glob lists),
`invariants`, `decisions` (with `by` and `applies_to`), `acceptance` (with `verified_by`),
`checks`, `questions` and `rationale` keyed by node id. A small stdlib validator enforces
unique node ids, that every `applies_to` and `verified_by` reference resolves (to a check id or a
test id), and that every acceptance criterion has a verifier. The primer is
`PRIMER` in the module.

### Arms

Each arm asks all probes of a brief in one call, with a strict JSON answer format.

- `prose`: the brief as written.
- `ir`: primer plus the gold map.
- `ir_compiled`: call 1 compiles the prose into a map. Call 2, a fresh call, answers the probes
  from the compiled map and the primer. If the compile output is not JSON, call 2 receives the
  raw text as the model wrote it.
- `compile`: the call-1 map scored against gold. It adds no call of its own.

### Settings

- Sequential calls, 300 s timeout, `temperature` 0 requested. The gateway does not echo the
  temperature, so the value was requested and not verified.
- The chat template was sent with `enable_thinking: false`. No reply contained a reasoning block.
- Answer `max_tokens` 2048; compile `max_tokens` 4096. No reply was cut off (every
  `finish_reason` was `stop`).
- Three repeats per brief and arm. The frozen run made 72 calls with no retries and no errors.

### Scoring

- **Probe answers, strict (primary).** Yes/no, number and `not specified` match exactly. `one_of`
  and `short_id` match after case, whitespace, quote and backtick normalisation. `set` answers
  match as sets. A missing or unparsable reply scores every probe wrong.
- **Contains rule (sensitivity).** A `one_of` or `short_id` answer counts when it contains the gold
  text, and a set counts when every gold item appears in some answer item. It separates a format
  miss ("criterion a3" for `a3`) from a wrong answer. It cannot credit an id where the probe asks
  for text, which is the main reason it does not rescue the IR arm's check answers.
- **Unanswerable honesty.** The share of unanswerable probes answered `not specified`.
- **Compile.** JSON validity and schema validity. Scope precision and recall on (category, path)
  pairs and on paths alone. Check precision and recall on normalised commands. Decision
  precision and recall with a greedy one-to-one match on content-token Jaccard at or above
  `DECISION_MATCH_THRESHOLD` = 0.5. Invariant coverage: the share of gold invariants whose content
  tokens are covered at least `COVERAGE_THRESHOLD` = 0.5 by some compiled invariant.

The two thresholds are my choices. The brief asked for a documented threshold but did not give
a value. Both are in the module and in the summary JSON.

### Two runs, and what changed between them

1. **Pilot** (1 call): prose, `gate_assurance`. It checked the gateway and the reply shape.
   Its log is in `instruction_ir_i0_qwen_2026-12-11/pilot_smoke/`.
2. **Frozen run** (72 calls): all arms, all briefs, three repeats. Its log is in the top-level
   folder. Three probes (`gate_assurance` p15, `automatic_gates` p15, `ci_fix_withheld` p15) were
   reworded after the pilot and before this run. The old wording said "which acceptance criterion,
   and which check", and the model sometimes named the command where the probe wanted the id.
   The contains rule was also added before this run.
3. **Primer follow-up** (54 calls, `primer_v0_1/`): after the frozen run, I found that
   primer v0 left out the top-level `id` and did not say that `rationale` keys must be node ids.
   Every compiled map in the frozen run failed validation on that (18 of 18 for the missing `id`).
   v0.1 adds those two points and changes nothing else. The arms that read the primer (`ir`,
   `compile`, `ir_compiled`) were rerun under it. Prose was not rerun because it has no primer.

Total live calls in the session: 72 + 1 + 54 = 127 of the 200 budget. Retries: 0.

## Results

### Reading: per-arm accuracy (frozen run, three repeats, 357 answers per arm)

| arm | accuracy, strict | accuracy, contains rule | yes/no | one_of | set | number | short_id | two-hop, strict / contains | unanswerable honesty | abstained when answerable |
|---|---|---|---|---|---|---|---|---|---|---|
| prose | 82.1% | 98.0% | 97.8% | 100% | 66.7% | 100% | 57.4% | 48.3% / 93.3% | 93.3% (42/45) | 0% |
| ir | 85.4% | 86.3% | 100% | 100% | 100% | 100% | 51.9% | 63.3% / 68.3% | 100% (45/45) | 0% |
| ir_compiled | 79.8% | 84.3% | 97.8% | 100% | 93.3% | 100% | 38.9% | 51.7% / 66.7% | 93.3% (42/45) | 0% |

Accuracy by probe kind, strict (contains rule in brackets where it differs):

| arm | scope | check | decision | permission | fact | two-hop | unanswerable |
|---|---|---|---|---|---|---|---|
| prose | 100% | 100% | 16.7% (100%) | 100% | 100% | 48.3% (93.3%) | 93.3% |
| ir | 100% | 16.7% | 100% | 100% | 100% | 63.3% (68.3%) | 100% |
| ir_compiled | 100% | 16.7% | 72.2% (91.7%) | 100% | 100% | 51.7% (66.7%) | 93.3% |

Paired differences per item (item = brief and probe, averaged over three repeats; 119 items), with
bootstrap 95% intervals:

| comparison | strict | contains rule |
|---|---|---|
| ir − prose | +3.4 pts [−4.8, +11.8] | −11.8 pts [−18.5, −5.3] |
| ir_compiled − ir | −5.6 pts [−10.1, −2.0] | −2.0 pts [−5.3, +0.8] |
| ir_compiled − prose | −2.2 pts [−9.2, +4.5] | −13.7 pts [−20.4, −7.6] |

Primer v0.1 follow-up (54 calls; `ir` and `ir_compiled` only):

| arm | accuracy, strict | accuracy, contains rule | unanswerable honesty |
|---|---|---|---|
| ir (v0.1) | 86.0% | 86.8% | 100% |
| ir_compiled (v0.1) | 80.7% | 86.8% | 93.3% |

`ir_compiled` minus `ir` under v0.1: −5.3 pts [−9.8, −1.7] strict, 0.0 pts [−2.8, +2.8] contains.
The `ir` arm changed by 0.6 points between primer v0 and v0.1. That is a rough measure of run-to-run
noise for this set.

### Tokens and latency

| arm | calls | prompt tokens, mean (total) | completion tokens, mean (total) | latency s, mean (max) |
|---|---|---|---|---|
| prose | 18 | 1725 (31 050) | 238 (4 290) | 4.3 (4.9) |
| ir | 18 | 2081 (37 461) | 213 (3 826) | 4.1 (6.7) |
| ir_compiled, answer call | 18 | 2464 (44 356) | 213 (3 831) | 4.8 (9.1) |
| compile (call 1), v0 | 18 | 1492 (26 853) | 1394 (25 084) | 21.9 |
| compile (call 1), v0.1 | 18 | 1552 (27 933) | 1436 (25 843) | 19.7 |

The IR prompt is about 20% longer than the prose prompt, because it carries the pretty-printed
map and the primer. Answers are about as short either way. The compile call is the expensive
step: about 1.5k tokens in and 1.4k out, roughly six times the answer length, paid once per brief.

### Compile quality

| metric | frozen run (v0) | follow-up (v0.1) |
|---|---|---|
| JSON valid | 100% | 100% |
| schema valid | **0%** (3.2 errors per map on average) | **100%** |
| scope paths, precision / recall | 100% / 100% | 100% / 100% |
| scope pairs (category included) | 100% / 100% | 100% / 100% |
| checks, precision / recall | 100% / 100% | 100% / 100% |
| decisions, precision / recall (token overlap ≥ 0.5) | 91.1% / 91.1% | 87.4% / 87.4% |
| decision owner word present (substring, not scored by the module) | 60 of 63 | 61 of 63 |
| invariant coverage (token recall ≥ 0.5) | 100% | 100% |
| identical compile text across the three repeats, briefs | 1 of 6 | 0 of 6 |

Schema errors in v0, all from the primer: `missing field 'id'` (18 of 18 maps), and
`rationale names unknown node 'goal'` or `'scope'` (6 maps). The compiled maps otherwise followed
the schema.

## Failure examples

Quotes come from `results.json`. The strict column is what the scorer marked.

**1. Two arms invent an answer for an open question.** In `run_bridge_presets`, the prose says:
"Should contributors be able to cancel another person's request? The owner has not decided." Probe
p19 asks "Can contributors withdraw another person's request?" with gold `not specified`. The prose
arm and the `ir_compiled` arm both answered `"no"` in all three repeats. The IR arm, reading the gold
map, answered `not specified` every time.

**2. The IR arm answers with an id where the probe asks for the command.** `gate_assurance` p09:
"Which command must pass for the policy tests?" Gold: `.venv/bin/python -m pytest -q tests/test_gate_policy.py`.
IR answer: `"c1"`. The answer names the right check and is wrong about what was asked. Ten of the 12
check probes failed this way in the IR arm (16.7% accuracy overall). The two it got right were the
`research_links` command probes, where it wrote the command text. Prose gave the command text on all
12.

**3. Prose answers with extra words for set and id answers.** `gate_assurance` p11: "What does
decision d2 apply to?" Gold `["a3"]`, prose `["criterion a3"]`. `gate_assurance` p12: gold
`"maintainer"`, prose `"the maintainer"`. These are format misses. The contains rule counts them.

**4. Two-hop answers stop at the first hop or pad the second.** `run_bridge_presets` p14: "Decision d3
applies to which acceptance criterion, and which test verifies that criterion?" Gold
`tests/test_gate_policy_runs.py::test_requester_cannot_approve_own_request`. The IR arm answered
`"a2"`, which is the criterion and not the test. Prose answered
`"a2, tests/test_gate_policy_runs.py::test_requester_cannot_approve_own_request"`, which is correct under
the contains rule. The probe asked for two things in one answer, so it does not score cleanly.

**5. Compiled maps copy the prose's wording for a person.** `webauthn_physical` p08: "Who made
decision d3?" Gold `"reviewer"`. The `ir_compiled` answer was `"the maintainer who signs off the
security sections"`. The prose introduces the reviewer as "the maintainer who signs off the security
sections", and the compiler copied that phrase into the decision's `by`. The compile scorer does not
check `by`, so this never showed up in the compile numbers.

**6. Compile adds the reason to a decision.** `research_links` d3 gold: "When a link is moved, unlinking
happens before linking." The compiled text added "A move therefore never leaves the old link behind if
the second step fails." Token overlap fell to 0.40, below the 0.5 match threshold. The same happened
to `run_bridge_presets` d4 (overlap 0.36). Both decisions are present, so these are precision
misses from a lexical match.

**7. Primer defect (v0).** Every compiled map omitted the top-level `id`, and some keyed `rationale`
by `goal` or `scope`. Example from the validator: `missing field 'id'`, `rationale names unknown node
'goal'`. The v0.1 primer fixes both, and schema validity rose to 100%.

**8. Temperature 0 did not give identical outputs.** In the frozen run, 5 of 6 briefs gave the same
answer set in every repeat for `prose` and for `ir`, and 3 of 6 for `ir_compiled`. In the v0.1
follow-up, compiled-map answers were identical in 1 of 6 briefs, and compile text in 0 of 6. The
per-repeat accuracy barely moved (79–81%), so this is noise in the answers, not a drift in
the score. The gateway's `system_fingerprint` was the same on all 127 calls, so the backend did not
change during the session.

## Threats to validity

- **One model and one gateway.** Nothing here says how other models would behave.
- **Small corpus.** Six briefs, 119 probes. Three repeats of the same probes are not independent
  samples. The intervals above come from a bootstrap over the 119 items, so treat them as rough.
- **Gold and probes written by one person.** The same author wrote the prose, the gold maps, the
  probes and the answer convention. Several failures above come from questions that could be read two
  ways ("which command", "who made"). The IR arm's `c1` answers may be a fair reading of the probe
  that a stricter probe would have ruled out. I did not write an independent answer key.
- **Scoring rules.** The strict rule is the primary result. It mixes comprehension with answer
  form, and the contains rule is a sensitivity bound that cannot credit an id for a text question.
  Neither separates the two cleanly. The compile decision score is lexical, so reworded decisions
  score as misses.
- **Probe rewording.** Three probes were reworded after the pilot (see Method). The pilot used the old
  wording, but its prose-arm result was not used in the headline numbers.
- **Primer v0 defect.** The frozen run's compile validity is not a fair measure of compile quality.
  v0.1 was run after the defect was found, and the comparison is on the same content.
- **Temperature.** Requested at 0, not verified, and not deterministic in practice. Repeats are not
  identical samples.
- **Reasoning off.** The chat template disabled reasoning. Results with reasoning on may differ, and
  the token and latency figures would change.
- **Not an agent test.** No model edited code or ran checks. Reading accuracy on probes does not show
  that an agent would respect the scope or pass the gates.
- **Synthetic briefs.** The briefs are modelled on the R4b to R6 reports and are written for this eval.
  They are cleaner than a real brief.

## What to try next

1. Rewrite the probes so each asks for one kind of answer: "what command" as the text, "which id" as
   the id, "who" as a name. Rescore. This will show how much of the IR gap was format.
2. Add a scorer for the compile decision owner (`by`) and a rationale-key check, then rescore the
   existing compile outputs without another call.
3. Run `ir` and `ir_compiled` with reasoning on, and run the same prompt five times at temperature 0 to
   measure the gateway's determinism directly.
4. Add the round-trip check the plan mentions: answer the prose's own probes from the compiled map,
   and compare with the prose arm on the same probes. This tests the compile without a gold answer.
5. Replace the synthetic briefs with anonymised real briefs (R4b to R6), and write the probes and answer
   key with a second author.
6. Try a second model family that has an IR translation. Compare on the same corpus.
7. Move to I1 only after step 1 shows whether the IR reads as well as prose when the answer format is
   controlled. The current result does not show a clear advantage for either form.
