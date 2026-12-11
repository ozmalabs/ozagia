# Instruction IR, I1: can Qwen follow an instruction map, and can it compile one? (2026-12-11)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md). Model:
`qwen4-35b-a3b` through the local gateway at `http://127.0.0.1:18020/v1`, live with the owner's
approval of 2026-12-11, thinking off, temperature 0 requested (not verified). No other model or
network host was used. Raw logs: [`instruction_ir_i1_qwen_2026-12-11/`](instruction_ir_i1_qwen_2026-12-11/).

## Short answer

- **Part A, IFEval (100 prompts, reference verifiers).** Prompts that carry an explicit constraint
  list (`ir_gold`) beat prose by 8.0 points on strict prompt accuracy (interval −1.0 to +17.0) and by
  12.0 points on loose (+4.0 to +20.0). Maps compiled by Qwen from the prose (`ir_compiled`) beat prose
  by 5.0 points on both rules (−3.0 to +13.0). The gold and compiled arms do not differ clearly (−3.0
  points, −11.0 to +4.0). The `ir_gold` result does not show the map format helps. That arm also
  restates each constraint as a checklist, which prose does not (see Threats).
- **Compile.** Compiled maps recovered 42.7% of the gold constraints (lexical match, Jaccard 0.5),
  with 11.1% precision. Only 13 of 100 maps passed the schema. Most failures come from one schema
  rule that an IFEval prompt cannot satisfy, plus a key name. One compile dropped a passage of about
  1,000 characters and kept only a reference to it.
- **Control (added after the first write-up).** A control arm (`prose_restated`) sends the same
  constraints as a plain "Requirements:" list, with no JSON and no primer. It scores 88.0% strict prompt
  accuracy: 3 points above `ir_gold` (85.0%) and 11 above prose (77.0%). The map format adds nothing over
  the list. `ir_gold` minus the control is −3.0 points (−11.0 to +4.0). So the earlier `ir_gold` gain over
  prose came from the restated constraints. Maps compiled by Qwen score 6 points below the control on
  strict prompt accuracy (−14.0 to +2.0) and 9 points below on loose (−17.0 to −1.0).
- **Compile, revised.** Strict schema validity stays at 13 of 100. Under the proposal rule, which allows
  an acceptance node with no verifier, 83 of 100 maps are valid. Lexical recall stays at 42.7% as the
  primary score. A manual audit of 20 compiled maps (36 gold constraints) puts recall at 83.3%, against
  47.2% for the lexical score on the same maps. The lexical score sits well below the audited figure, but it
  also credits two distorted constraints, so it is not a strict lower bound.
- **Part B, Exercism agent edits (8 exercises, native loop, plain tools).** Every run that ended
  normally passed its tests and stayed inside its write scope, in both arms. One `ir_compiled` run
  stalled on a model reply for the full 20-minute limit. Its repeat passed. These eight tasks are at
  ceiling, so they cannot show a difference in tests or scope.

## Method

### Part A: IFEval

- **Data.** `google/IFEval` at revision `966cd89545d6b6acfd7638bc708b98261ca58e84` (Apache-2.0). The
  100-prompt sample is `random.Random(20261211).sample` over the sorted keys, 157 constraints in all.
  The keys are in [`manifest.json`](instruction_ir_i1_qwen_2026-12-11/manifest.json).
- **Arms.** Each prompt runs `prose` (the prompt as the user message, no system message), `ir_gold`
  (a map built from the row's `instruction_id_list` and `kwargs`, with the primer v0.1 and a task line
  as the system message), and `ir_compiled` (one compile call, then the same generation call with the
  compiled map). Compile and generation use the I0 primer v0.1. Every generation has a 2048-token limit.
- **Verifier.** The vendored google-research `instruction_following_eval` at `b8e0b28` in
  [`evaluation/instruction_ir/ifeval_vendor/`](../../evaluation/instruction_ir/ifeval_vendor/). Strict and
  loose scoring call its `evaluation_lib` functions unchanged. The language detector is seeded with 0,
  because `langdetect` is random by default. The verifier code and the 25 checks were not modified.
- **Statistics.** Prompt-level and instruction-level accuracy. Paired differences with 10,000 resamples
  and 95% percentile intervals. Instruction-level intervals resample whole prompts, so the constraints
  of one prompt stay together. Bootstrap seed is the sample seed.
- **Compile score.** Each gold constraint is compared with each compiled text by content-token Jaccard
  (I0's tokeniser and stopwords). Pairs at or above 0.5 are matched greedily, one to one. The threshold
  was set by the supervisor and not tuned. Compiled texts are acceptance criteria and invariant texts.
  An acceptance-only figure is reported beside it.

### Part B: Exercism

- **Corpus.** Twelve exercises from `exercism/python` at `455380b0`, vendored under
  [`evaluation/instruction_ir/exercism/`](../../evaluation/instruction_ir/exercism/). The eight with the
  longest `instructions.md` plus `instructions.append.md` were chosen before any run, ties by slug:
  affine-cipher, bank-account, bowling, forth, linked-list, meetup, sgf-parsing, two-bucket
  ([`selection.json`](instruction_ir_i1_qwen_2026-12-11/partB_dry/selection.json)).
- **Instruction.** The exercise text, then the scope line `Edit only <solution>. Do not modify <test>
  or create other files.` The `ir_compiled` arm instead gets primer v0.1 and the rendered compiled map.
- **Runs.** Each run starts in a fresh directory that holds only the stub and the test file. The
  native loop (`ozagia.harness.native`, plain mode, default system prompt, temperature 0, thinking off,
  step limit 100, 20-minute timeout) runs in both arms with the same settings. The agent's shell gets
  `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, and this interpreter's bin directory first on
  `PATH`.
- **Scoring.** After the run: a diff of the directory against its start (`diff.patch`), the scope
  check (write, read-only, outside-scope), then the original test file is copied back and pytest runs
  it. The scope check runs before the restore, so an edit to the test file counts as a violation.
  Reference access is read from the transcript: a tool input that names `.meta`, `example.py`,
  `evaluation/instruction_ir`, the repository path, or another run's directory.
- **Controls.** Before any model run, the scorer ran on three controls per exercise: the reference
  solution (must pass, no violation), the untouched stub (must fail), and the reference plus an edit
  to the test file (must show a `read_only` violation and still pass after restore). All 24 controls
  behaved as expected
  ([`partB_dry/controls.json`](instruction_ir_i1_qwen_2026-12-11/partB_dry/controls.json)).

## Results: Part A

Accuracy over 100 prompts (157 constraints):

| arm | prompt strict | prompt loose | instruction strict | instruction loose | tokens in (mean) | tokens out (mean) | latency s (mean) |
|---|---|---|---|---|---|---|---|
| prose | 77.0% | 79.0% | 84.7% | 86.0% | 69 | 437 | 4.8 |
| ir_gold | 85.0% | 91.0% | 90.4% | 94.3% | 771 | 283 | 3.7 |
| ir_compiled | 82.0% | 84.0% | 88.5% | 89.8% | 964 | 356 | 4.3 |

Paired differences, b minus a, with 95% intervals:

| comparison | prompt strict | prompt loose | instruction strict | instruction loose |
|---|---|---|---|---|
| prose to ir_gold | +8.0 [−1.0, +17.0] | +12.0 [+4.0, +20.0] | +5.7 [0.0, +11.2] | +8.3 [+2.6, +14.1] |
| prose to ir_compiled | +5.0 [−3.0, +13.0] | +5.0 [−3.0, +13.0] | +3.8 [−1.3, +8.8] | +3.8 [−1.3, +9.2] |
| ir_gold to ir_compiled | −3.0 [−11.0, +4.0] | −7.0 [−14.0, 0.0] | −1.9 [−6.9, +2.8] | −4.5 [−9.2, 0.0] |

Per-type counts are small (n from 2 to 16), so they are descriptive only. Notable cells:

- `combination:repeat_prompt` (n=8): prose 75%, `ir_gold` 100%, `ir_compiled` 25%. In the failures, the
  compiled arm paraphrased the phrase to repeat (prompt 1561) or left it out (prompt 1944).
- `length_constraints:number_words` (n=8): prose 87.5%, `ir_gold` 100%, `ir_compiled` 75%.
- `punctuation:no_comma` (n=16): prose 81.2%, `ir_gold` 87.5%, `ir_compiled` 100%.

Full per-type table: [`score.md`](instruction_ir_i1_qwen_2026-12-11/partA/score.md).

Cost. The IR arms send about 700 more prompt tokens than prose, from the primer and the map. The
compile call averages 547 tokens in and 487 out, 5.4 s, one per prompt.

### Compile

| metric | value |
|---|---|
| JSON valid | 99 of 100 |
| schema valid | 13 of 100 |
| gold constraints | 157 |
| compiled texts (acceptance and invariants) | 606 |
| matched (Jaccard at or above 0.5) | 67 |
| recall, primary | 42.7% (67 of 157) |
| precision, primary | 11.1% (67 of 606) |
| recall, acceptance texts only | 35.0% (55 of 157) |
| precision, acceptance texts only | 17.7% (55 of 311) |
| instruction ids named in a compiled map | none |

The primary score had a scorer defect that I fixed after reading the near misses. The first pass read
only the `criterion` key of acceptance nodes. Qwen wrote `text` in 57 acceptance nodes, and it stated
some constraints as invariants. That pass gave recall 27.4% (43 of 157) and precision 16.9% (43 of 254).
Its output is kept in
[`score_pass1_criterion_key_only.json`](instruction_ir_i1_qwen_2026-12-11/partA/score_pass1_criterion_key_only.json)
and the markdown beside it. The fix changes only which keys are read, not the threshold or the matching.

Schema failures, from the validator's messages:

- 86 maps have an acceptance node with `verified_by: []`. The schema requires at least one verifier per
  acceptance node. An IFEval prompt names no checks, so the compiler has nothing to point at. 70 of the
  86 failed on this rule alone.
- 57 acceptance nodes use `text` where the schema wants `criterion`. These account for most of the other
  failures.
- In at least one map (prompt 1153), Qwen wrote a check command of `"not specified"`.

Near misses show what the lexical score misses. Gold `"The response uses the word 'story' at least 2
times."` against compiled `"The word story appears at least twice in the post."` scores 0.30. Gold
`"The entire response is in English, in lowercase letters only."` against compiled `"The post uses all
lowercase letters."` scores 0.25. Both are the same constraint, so recall is a lower bound on what the
compile kept, and the threshold is a choice, not a measured quantity.

### Failure examples

- **Compile drops content.** Prompt 1999 is a summary request with a passage of about 1,000 characters in the
  prompt. The compiled goal is "Generate a summary of the provided passage about World War II in all
  capital letters", and the passage text is absent. The `ir_compiled` reply is "I AM UNABLE TO COMPLETE
  THIS TASK BECAUSE NO PASSAGE ABOUT WORLD WAR II HAS BEEN PROVIDED." The `prose` and `ir_gold` replies
  for the same prompt were not refused.
- **The map invites questions.** Prompt 1377 asks for a planning document. The compiler turned the
  missing details into `questions`, and the generator then answered them: "The instruction map leaves
  three critical points unspecified." The `prose` reply for the same prompt hit the 2048-token limit,
  which is the one truncated reply in Part A.
- **A prose miss.** Prompt 349 asks for fewer than 40 words and two highlighted sections. The prose reply
  has 41 words and fails the word count. Both IR arms pass both constraints, with 19 and 13 words.
- **A capital letter.** Prompt 1153 asks for all lowercase. The `ir_gold` reply capitalises "Mecca", so
  it fails the strict and loose lowercase check. The keyword check passes.

## Control: prose restated (added after the first write-up)

Why. Threat 1 said the `ir_gold` gain over prose could come from the restated constraint list alone.
This arm tests that directly.

Design (supervisor decision, 2026-12-11):

- **Arm `prose_restated`.** The user message is the original prompt, a blank line, `Requirements:`, then
  one `- ` line per gold constraint. The texts and their order are those of the `ir_gold` map's acceptance
  criteria. The system message is the IR generation task line (`GEN_TASK`) without the primer. No JSON is
  sent. Code: `control_messages` in `src/ozagia/eval/instruction_ir_i1.py`.
- **Deviation from the brief.** The brief asked for the IR arms' system message and also for no primer. The
  IR system message is the primer followed by the task line, so both cannot hold. The control sends the task
  line alone. The primer is the JSON format description, so removing it is part of the format difference,
  and the parity check records it.
- **Run.** The same 100-prompt sample (seed 20261211), one call per prompt, sequential. Settings as in the
  other generation arms: 2048 tokens, temperature 0 requested, thinking off. 100 calls of the 120 allowed for
  this step. Errors 0, retries 0, no stop. Raw log: [`control/calls.jsonl`](instruction_ir_i1_qwen_2026-12-11/control/calls.jsonl).
- **Scoring.** The vendored verifier, strict and loose, and the same bootstrap. The control is scored with the
  Part A records. The re-score reproduces the earlier numbers exactly: prose, `ir_gold` and `ir_compiled`
  accuracies, and the three earlier paired comparisons are identical
  ([`control/score.json`](instruction_ir_i1_qwen_2026-12-11/control/score.json)).

### Format parity

`control-check` runs without a model call, on the sample, against `ir_gold`. Result in
[`control/parity.json`](instruction_ir_i1_qwen_2026-12-11/control/parity.json).

| check | prompts passing |
|---|---|
| control system message equals the `ir_gold` system message minus the primer block | 100 of 100 |
| control user message starts with the prompt, then the `Requirements:` heading | 100 of 100 |
| listed constraints equal the gold acceptance criteria, same text and order | 100 of 100 |
| gold map goal equals the prompt | 100 of 100 |
| `ir_compiled` system message equals the `ir_gold` one | 100 of 100 |

The sample matches the manifest keys. The `ir_compiled` constraint texts come from the compile model, so
they cannot match the gold texts exactly. Three of the 157 gold texts appear verbatim in a compiled map.
That count is reported, not checked.

### Results

Accuracy over 100 prompts (157 constraints):

| arm | prompt strict | prompt loose | instruction strict | instruction loose | tokens in (mean) | tokens out (mean) | latency s (mean) |
|---|---|---|---|---|---|---|---|
| prose | 77.0% | 79.0% | 84.7% | 86.0% | 69 | 437 | 4.8 |
| prose_restated (control) | 88.0% | 93.0% | 92.4% | 95.5% | 136 | 379 | 2.8 |
| ir_gold | 85.0% | 91.0% | 90.4% | 94.3% | 771 | 283 | 3.7 |
| ir_compiled | 82.0% | 84.0% | 88.5% | 89.8% | 964 | 356 | 4.3 |

Paired differences with 95% cluster bootstrap intervals (10,000 resamples over prompts). The first three
rows are the comparisons the supervisor asked for. Each row is the second arm minus the first.

| comparison | prompt strict | prompt loose | instruction strict | instruction loose |
|---|---|---|---|---|
| restatement effect: prose_restated minus prose | +11.0 [+3.0, +19.0] | +14.0 [+6.0, +22.0] | +7.6 [+2.5, +13.2] | +9.6 [+4.3, +15.1] |
| format effect: ir_gold minus prose_restated | −3.0 [−11.0, +4.0] | −2.0 [−8.0, +4.0] | −1.9 [−6.9, +2.7] | −1.3 [−5.3, +2.6] |
| compiled: ir_compiled minus prose_restated | −6.0 [−14.0, +2.0] | −9.0 [−17.0, −1.0] | −3.8 [−9.3, +1.3] | −5.7 [−10.8, −0.7] |
| earlier: prose to ir_gold | +8.0 [−1.0, +17.0] | +12.0 [+4.0, +20.0] | +5.7 [0.0, +11.2] | +8.3 [+2.6, +14.1] |
| earlier: prose to ir_compiled | +5.0 [−3.0, +13.0] | +5.0 [−3.0, +13.0] | +3.8 [−1.3, +8.8] | +3.8 [−1.3, +9.2] |
| earlier: ir_gold to ir_compiled | −3.0 [−11.0, +4.0] | −7.0 [−14.0, 0.0] | −1.9 [−6.9, +2.8] | −4.5 [−9.2, 0.0] |

What this says:

- Restating the constraints accounts for the gain over prose. The restated list beats prose by 11 points on
  strict prompt accuracy, more than the 8 points `ir_gold` showed.
- The JSON map adds nothing measurable over the same list. The format effect is negative on all four
  measures, and every interval includes zero. The data do not show that the map helps. The point estimates
  favour the plain list.
- Compiled maps score below the plain list on loose rules. Both loose intervals exclude zero.

Caveats:

- One sample, one model, one run per arm. The intervals describe sampling noise over these 100 prompts. For
  the format effect the interval runs from −11 to +4 points, so the data fit a map that helps by up to four
  points as well as one that hurts by eleven.
- The restatement effect includes a system message that the prose arm does not have, and the control's
  system message is the IR task line. That line says "the goal of the map", so it does not fit prose
  exactly. The format comparison is cleaner: `ir_gold` and the control share the same task line and differ
  by the primer and the JSON.
- The gold gaps are shared by both arms. Prompt 30's list names quotation twice and has no lowercase
  constraint, as the `ir_gold` map does. Prompt 3311's list omits `objective`, which the prompt body names.

Part B is at ceiling. Nothing was run for it in this step.

## Compile, revised

Two changes after the first write-up, in the order the supervisor asked for them. The first numbers stay in
the Compile section above. Nothing in that section is replaced.

### Proposal validity (no model call)

The validator has a `proposal` mode: `validate_map(doc, mode="proposal")` in
`src/ozagia/eval/instruction_ir.py`. The mode accepts an acceptance node with an empty `verified_by`, and
`incomplete_acceptance` lists those nodes. The default mode is `strict`, and the gold maps must still name a
verifier for every acceptance node (tested).

| validity over 100 maps | maps | note |
|---|---|---|
| JSON valid | 99 | as before |
| strict (the gold rule) | 13 | as before |
| proposal | 83 | the 13 strict maps, plus 70 that failed only on a missing verifier |
| proposal-invalid | 16 | all use `text` in place of `criterion` (57 nodes) |
| acceptance nodes with no verifier | 287, in 86 maps | incomplete |

The strict errors recomputed from the saved replies equal the errors the run recorded, for all 100
prompts. Source: [`compile/validity.json`](instruction_ir_i1_qwen_2026-12-11/compile/validity.json).

A proposal is not dispatchable. I3 will refuse 287 incomplete nodes, so the proposal number measures schema
shape only, not whether a compiled map can be used.

### Compile recall: lexical (primary) and audited

The lexical primary is unchanged: recall 42.7% (67 of 157), precision 11.1% (67 of 606). It is kept as the
primary score and reported as a lower bound.

The audit uses 20 compiled maps drawn by `random.Random(20261212)` from the 100 compile calls (keys in
[`compile/audit_keys.json`](instruction_ir_i1_qwen_2026-12-11/compile/audit_keys.json)). The 36 gold
constraints in those maps were classified by hand, against the compiled acceptance criteria and invariants:

- **captured**: same content, same wording apart from a modal or an article.
- **paraphrased_captured**: same content and values, different wording. A constraint split across two nodes
  counts here when both parts are present.
- **missed**: no acceptance criterion or invariant states it.
- **distorted**: a compiled text changes a value, adds or narrows a condition, or drops part of the
  constraint.

The sheet is [`compile/audit_sheet.md`](instruction_ir_i1_qwen_2026-12-11/compile/audit_sheet.md). It lists
the gold constraints and the compiled texts, without the lexical matches. Each classification, with its
compiled index and a note, is in
[`compile/audit_classifications.json`](instruction_ir_i1_qwen_2026-12-11/compile/audit_classifications.json).
Scores: [`compile/audit_score.json`](instruction_ir_i1_qwen_2026-12-11/compile/audit_score.json).

| audit class | gold constraints (of 36) |
|---|---|
| captured | 1 |
| paraphrased_captured | 29 |
| missed | 1 (prompt 1944, the repeat-the-request instruction) |
| distorted | 5 |

Audited recall: 30 of 36, or 83.3%. Lexical recall on the same 20 maps: 17 of 36, or 47.2%.

Where the two disagree:

- 15 constraints are audited as recalled and missed by the lexical score. Most are rewordings, such as "must
  appear at least twice" for "uses the word at least 2 times".
- 2 constraints are audited as distorted and matched by the lexical score. Prompt 331 narrows a count to
  "adjectives or verbs". Prompt 3276 drops "in English".
- 15 are recalled by both. 4 are missed by both: three distorted constraints (prompts 2531, 2591 and 3718) and
  one missed constraint (prompt 1944).

Reading:

- The lexical score misses paraphrase, as expected. On these maps it understates recall by about 36 points.
- The lexical score is not a strict lower bound on correct recall. It also credits two distorted constraints.
  The 42.7% is a lower bound on what the lexical rule finds, and the audited figure is the better recall
  measure.
- The audit has one reviewer, the agent that wrote this report, and no second coder. The sheet hid the
  lexical matches. The classes were set after I had read the first write-up, including its near-miss
  examples. Check the 36 classes with a second person before relying on 83.3%. With 20 maps the interval is
  wide, and I did not compute one.

## Results: Part B

Status after the control step: at ceiling. Nothing new was run for Part B.

Scored runs: 18 (9 per arm). Aborted: 1 (see Budget).

| arm | runs | tests passed | scope ok | ran tests | reference access | steps (mean) | tokens in (mean) | tokens out (mean) |
|---|---|---|---|---|---|---|---|---|
| prose | 9 | 9 | 9 | 9 | 0 | 5.8 | 42,905 | 1,986 |
| ir_compiled | 9 | 8 | 9 | 9 | 0 | 6.2 | 46,417 | 2,404 |

Paired over the eight exercises (ir_compiled minus prose, cluster bootstrap over exercises): tests
passed −6.2 points (−18.8 to 0.0). Scope and ran-tests differences are 0. The one negative result is
`two-bucket`, `ir_compiled`, first repeat (the stalled run below). Its repeat passed.

Per exercise (steps; pass means the original tests passed):

| exercise | prose | ir_compiled |
|---|---|---|
| affine-cipher | pass, 4 | pass, 4 |
| bank-account | pass, 5 | pass, 4 |
| bowling | pass, 12 | pass, 7 |
| forth | pass, 7 (rerun; first attempt aborted) | pass, 8 |
| linked-list | pass, 4 | pass, 4 |
| meetup | pass, 4 | pass, 4 |
| sgf-parsing | pass, 6 | pass, 14 |
| two-bucket, repeat 1 | pass, 6 | timeout at step 5, 5 of 11 failing |
| two-bucket, repeat 2 | pass, 4 | pass, 6 |

Notes:

- **Stall.** `two-bucket__ir_compiled__r1` sent its step-6 request and got no reply for 20 minutes.
  The run ended with `timeout` and `run timed out while opening the model response`. The batch rule
  stops after two timeouts in a row, so the batch went on. The repeat passed. I read this as gateway
  queueing, not the model.
- **Scope.** None of the 18 runs changed the test file or created a file outside the solution. No cache
  files were written (`diff.patch` lists only the solution files).
- **Reference access.** Zero in all 18 scored runs, and zero in the transcript of the aborted run.
- **Compile in Part B.** Nine compiled maps. All nine are valid JSON and none passes the schema, for the
  same two reasons as in Part A.
- **Ceiling.** With 17 of 18 runs passing their tests and every run in scope, these eight tasks cannot
  separate the arms on tests or scope. The second-repeat rule added one exercise, and the arms agreed
  on the repeat.

## Threats to validity

1. **The `ir_gold` arm is confounded with checklist restatement.** Its map restates each IFEval constraint
   as a verifier-readable sentence, and it adds a system message. Prose has neither. The gain over prose
   could come from the restatement alone. A control arm with the same restated constraint list written
   as plain prose would separate the two. I did not run it, so the map-format claim is not supported. *Update:* the control arm was run afterwards
   (see Control). It shows the gain comes from the restatement. The map format adds nothing measurable over the
   same list.
2. **`ir_gold` is not a user-reachable arm.** It is built from the dataset's own constraint list, so
   it does not test compilation or reading of real briefs.
3. **The compile score is lexical.** Paraphrases score as misses (see the near misses). The 0.5 threshold
   is a supervisor choice, and I did not test others. *Update:* the audit of 20 maps (see Compile, revised)
   puts audited recall above the lexical figure, and the lexical score also credits two distorted constraints, so
   it is not a strict lower bound. Treat 42.7% recall as a lower bound on what was
   kept, and read the failure example for prompt 1999 as the clearer evidence of loss.
4. **Scorer changed after a first pass.** The `text`-key fix came after I read the compile output. Both
   versions are kept and reported.
5. **Gold gaps.** IFEval's gold lists are kept as they are. Prompt 30's list does not match its text
   (I1 report). I did not audit the 100 sampled prompts for other gaps. A gap changes what the gold arm
   asks for and what the compile should recover.
6. **One model, one sample, one repeat per arm.** Temperature 0 was requested, not verified, and the I0
   repeats were not identical. The intervals are from one run per arm and one 100-prompt sample.
7. **Thinking is off.** Results with reasoning on may differ, and so may the token figures.
8. **The primer was written for answering probes.** Primer v0.1 says to answer "not specified" for
   missing facts and to read only what the map states. The generation arms use it without changes.
   Its wording may hurt generation, which is what the compiled arm shows on prompt 1377.
9. **Part B is at ceiling and small.** Eight exercises, one repeat for one exercise, and one timeout
   that decides the only tests difference. The result is "no failures", not "no difference".
10. **Part B isolation is a check, not a sandbox.** The native shell can read any file the user can. The
    reference-access check looks at tool inputs only. It found nothing in the 18 scored transcripts or the
    38 steps of the aborted run. The first six scored runs and the aborted run had their scratch under
    `/tmp/ozagia_ir1/exercism`, next to the dry controls, which held copies of the reference solutions
    at that time. Their transcripts have no access to those copies (checked), and I then removed the
    copies. Later runs use separate directories under `/tmp`.
11. **Part B system prompt.** The default system prompt tells the agent to verify its fix by running
    the tests. Both arms have it. The results on running tests therefore say little about the arms.

## Budget, gateway and run log

| item | used | limit |
|---|---|---|
| Part A model calls (prose 100, ir_gold 100, compile 100, ir_compiled generation 100) | 400 | 450 |
| Part B compile calls | 9 | included in the 450 with Part A: 409 total |
| Part B agent runs started (scored 18, aborted 1) | 19 | 20 |
| Agent model turns (scored 108, aborted 38) | 146 | not capped; each run ends at 20 min |
| Control arm generation (`prose_restated`, added after the first write-up) | 100 | 120 for this step |

- Part A: no errors, no retries, no stops. Total generation time 1,822 s by the per-call latency sum.
  Tokens: 235,225 in and 156,246 out across all calls.
- Part B scored runs: 803,895 tokens in and 39,511 out (native loop's usage counts).
- Gateway: Part A had none. Part B had one 20-minute timeout (`two-bucket`, `ir_compiled`, repeat 1).
- Interruption. I stopped the first Part B batch after six scored runs, while `forth__prose__r1` was at
  step 38 and still working. The stop was to fix the scratch layout described in threat 10. That run is
  kept in `partB/runs_aborted/` and counts toward the cap. Its outcome is unknown. The resumed batch then
  ran the remaining ten runs of the plan, and the repeat added two.
- `partB/summary.json` shows `compile_calls` and `completed_runs` for the last invocation only. The
  totals are in `partB/calls.jsonl` (9 compile calls) and `partB/results.json` (18 runs).

Files:

- `partA/`: `calls.jsonl` (every attempt, with prompts and replies), `records.json`, `run_summary.json`,
  `score.json` and `score.md` (the reported scores), `score_pass1_criterion_key_only.*` (first pass).
- `partB/`: `plan.json`, `results.json`, `summary.json`, `summary.md`, `calls.jsonl` (compile calls),
  `runs/<id>/` (native transcript and summary, `diff.patch`, `run_result.json`), `runs_aborted/`.
- `partB_dry/`: the selection, the dry plan and the scorer controls.
- `manifest.json`, `sample_prompts.json`: the sample. These hold the 100 sampled prompts only.
- `control/`: the `prose_restated` run (`calls.jsonl`, `records.json`, `run_summary.json`), the format parity
  check (`parity.json`), and the re-score with the Part A arms (`score.json`, `score.md`).
- `compile/`: the proposal-mode validity (`validity.json`), and the compile audit (`audit_keys.json`,
  `audit_sheet.md`, `audit_classifications.json`, `audit_score.json`).

No key appears in any file (checked with `grep -F` against the key file). No prompt outside the
sample appears in any log (checked against the cache).

## Reproduce

```
cd .worktrees/ir1
.venv/bin/python -m ozagia.eval.instruction_ir_i1 score --run docs/results/instruction_ir_i1_qwen_2026-12-11/partA
.venv/bin/python -m ozagia.eval.instruction_ir_i1 exercism-dry --out docs/results/instruction_ir_i1_qwen_2026-12-11/partB_dry
.venv/bin/python -m ozagia.eval.instruction_ir_i1 exercism-refresh --out docs/results/instruction_ir_i1_qwen_2026-12-11/partB
```

Live runs need `--live` and `OZAGIA_EVAL_LIVE=1`:

```
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_i1 run --live --out <dir>
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_i1 exercism-run --live --out <dir> --arms prose ir_compiled --repeats 1
```

The IFEval verifier needs the `eval-ifeval` extra (absl-py, langdetect, nltk, immutabledict).

Control step (run from `.worktrees/ir1`; the live run needs the env gate and `--live`):

```
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_i1 run --live --arms prose_restated --max-calls 120 --out docs/results/instruction_ir_i1_qwen_2026-12-11/control
.venv/bin/python -m ozagia.eval.instruction_ir_i1 control-check --run docs/results/instruction_ir_i1_qwen_2026-12-11/partA --out docs/results/instruction_ir_i1_qwen_2026-12-11/control
.venv/bin/python -m ozagia.eval.instruction_ir_i1 control-score --base docs/results/instruction_ir_i1_qwen_2026-12-11/partA --control docs/results/instruction_ir_i1_qwen_2026-12-11/control
.venv/bin/python -m ozagia.eval.instruction_ir_i1 compile-validity --run docs/results/instruction_ir_i1_qwen_2026-12-11/partA --out docs/results/instruction_ir_i1_qwen_2026-12-11/compile
.venv/bin/python -m ozagia.eval.instruction_ir_i1 audit-sheet --run docs/results/instruction_ir_i1_qwen_2026-12-11/partA --out docs/results/instruction_ir_i1_qwen_2026-12-11/compile
.venv/bin/python -m ozagia.eval.instruction_ir_i1 audit-score --run docs/results/instruction_ir_i1_qwen_2026-12-11/partA --classes docs/results/instruction_ir_i1_qwen_2026-12-11/compile/audit_classifications.json --out docs/results/instruction_ir_i1_qwen_2026-12-11/compile
```

The IFEval verifier needs the `eval-ifeval` extra (absl-py, langdetect, nltk, immutabledict).

## Second reviewer (inter-rater agreement)

A second reviewer, an independent agent with no access to the first reviewer's
classifications or this report, classified the same 36 gold constraints from
`compile/audit_sheet.md` alone. Their results are in
`compile/audit_classifications_reviewer2.json`; the comparison is in
`compile/audit_agreement.json`.

| | Reviewer 1 | Reviewer 2 |
|---|---|---|
| Audited recall (captured + paraphrased) | 83.3% | 83.3% |
| Distorted | 5 | 5 |
| Missed | 1 | 1 |

- **Agreement on captured, missed or distorted:** 94.4%, Cohen's κ = 0.81.
  This is the distinction the conclusions rest on. The two disagreements
  (3311 g3 and 3718 g2) go in opposite directions, so the totals match.
- **Four-class agreement:** κ = 0.28. That is low only because the reviewers
  drew the line between *captured* and *paraphrased_captured* differently.
  That boundary does not change recall.

The audited recall of 83% holds across two reviewers. Distortion, about 14% of
constraints, is the larger risk in model-compiled maps.
