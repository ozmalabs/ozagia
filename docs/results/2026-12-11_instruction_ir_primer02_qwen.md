# Instruction IR, primer v0.2: does a goal that names the artifact help compiles? (2026-12-11)

Model: `qwen4-35b-a3b` through the local gateway at `http://127.0.0.1:18020/v1`, live with the owner's
approval of 2026-12-11, thinking off, temperature 0 requested (not verified). No other model or host was
used. Raw logs: [`instruction_ir_primer02_qwen_2026-12-11/`](instruction_ir_primer02_qwen_2026-12-11/).
Earlier reports this compares with: [I1 (IFEval)](2026-12-11_instruction_ir_i1_qwen.md) and
[I1b (InFoBench)](2026-12-11_instruction_ir_i1b_qwen.md).

## Short answer

- **Primer v0.2 changes what the goal says, and the mechanical check cannot see it.** The new instruction
  moved the goal from an imperative ("Write a planning doc ...") to a noun phrase ("A planning doc ...") in
  98 of 99 IFEval goals and 95 of 100 InFoBench goals. In v0.1, 0 IFEval goals and 0 InFoBench goals opened
  with an article. Both primers already name the output in nearly every goal, so `artifact_named` is at or near
  ceiling for both (v0.1 93.4% IFEval, 100% InFoBench; v0.2 92.1% and 98.9%). It cannot show the effect the
  primer was written for.
- **Compile quality did not improve on the lexical scores.** Recall fell 2.5 points on IFEval (interval −6.2 to
  +0.7) and 2.4 points on InFoBench (−5.3 to +0.7). InFoBench precision fell 2.8 points (−4.9 to −0.5). The
  IFEval strict schema rate fell from 13 to 7 maps out of 100. Proposal validity rose 4 points on IFEval and 5
  on InFoBench, and both intervals include zero.
- **The reviewer disagreements from I1b were not about the goal.** On the eight InFoBench disagreements, the v0.1
  goal already contains the output noun in all eight (for example "Design an activity waiver form ..."). The
  I1b audit sheet does not show the goal, so the reviewers could not see it. Read with that in mind, the
  "output type never stated" finding is about the compiled criteria, which v0.2 does not change.
- **Two sheets are built, blind, with the same items as the earlier audits.** Nothing is classified here. The
  audit results are a placeholder below.
- **Budget.** 200 compile calls of 220 allowed. No generation calls and no agent runs. No errors, no retries,
  no stops.

## Method

### Primer v0.2

`PRIMER_V02` is `PRIMER_V01` with one changed line, the goal line. The instruction added:

> - goal: the outcome the work must reach. The goal must name the kind of artifact or output to be produced,
>   in the goal text itself, for example "a liability waiver", "a JSON object" or "a Python module".

The rest of the primer is byte-identical to v0.1. A test checks that the two differ by that line only. v0.0 and
v0.1 are unchanged, and a test pins their SHA-256 hashes. `ir.PRIMERS` now holds `v0`, `v0.1` and `v0.2`. The
compile task text is the same as in I1 and I1b. Only the system message changes.

### Corpora and sample

- **IFEval.** The 100 prompts of the I1 sample (seed 20261211). The keys match `manifest.json`.
- **InFoBench.** The 100 rows of the I1b Hard_set sample (seed 20261213). The brief is the instruction, plus its
  input when there is one, as in I1b.

Each corpus gets one compile call per item, sequentially. Nothing else is called. Both corpora use the same
call function as the earlier compiles, with only the primer text changed. A test checks that building the call
with v0.1 gives exactly the I1 compile messages.

### Compile score (lexical, unchanged)

Recall and precision use the earlier rule: content-token Jaccard at or above 0.5, matched greedily and one to
one, a lower bound. For IFEval the compiled texts are the acceptance criteria and invariants, as in I1. For
InFoBench the gold units are the decomposed questions, as in I1b. Re-scoring the saved v0.1 compiles with the
new code reproduces the reported numbers exactly: IFEval 67 of 157 recalled and 67 of 606 texts matched, 13
strict-valid and 83 proposal-valid maps; InFoBench 232 of 638 recalled and 232 of 880 texts matched, 15
strict-valid and 69 proposal-valid maps. The tests check these numbers.

### Validity and invented checks

- **Strict** is the gold-map rule. **Proposal** lets an acceptance node have no verifier, as in I1.
- **Invented checks** (IFEval only). A check command is invented when it is not one of the 25 IFEval ids written as
  `ifeval:<id>`. InFoBench has no verifier vocabulary, so its check commands are counted and not scored.

### `artifact_named`

The brief named `artifact_named(map)`. The check needs the prose to get the list of output nouns, so the function
is `artifact_named(map, prose)`.

1. `artifact_nouns(prose)` finds the output nouns. It looks at each produce verb (write, draft, create, compose,
   produce, generate, prepare, design, build, develop, make, give, provide, craft, author, pen, outline). After the
   verb it reads the phrase word by word, skipping determiners, quantity words and leading numbers. The phrase
   ends at punctuation, at a phrase-ending word ("about", "for", "that"), or at a participle. The last word read
   is the head noun, stemmed for plurals. Heads such as "sure" and "it" are dropped.
2. `artifact_named` is `None` when the prose yields no noun, which means the check does not apply. Otherwise it is
   true when a stemmed word of the compiled goal is one of those nouns. A map with no string goal counts as not
   named.

This is a word-level approximation. It does not check that the goal states a noun phrase. It also reads some
words as nouns that are not output kinds. Examples seen in the sampled prose: "advice" (from "give ... advice"),
"each", "easier", "one". Those words affect v0.1 and v0.2 the same way, so the paired comparison is not biased by
them, but the absolute rates are not precise. I revised the noun rules once, after I read the nouns they
extracted from the 200 sampled prose briefs and before any v0.2 compile. The revision removed adjectives, adverbs
and participles that were read as the output. I did not look at any v0.2 result when I made it.

### Statistics

Paired differences, v0.2 minus v0.1, over the same items. Recall and precision are ratios of sums, and each
prompt or row is one cluster. Validity and the artifact check are proportions over the same items. Intervals are
percentile intervals from a cluster bootstrap with 10,000 resamples at 95%, seed 20261211. The artifact check
uses only the items where the prose names an output (76 IFEval, 93 InFoBench).

### Audit sheets

The sheets are built from the v0.2 maps with the same functions as the earlier sheets. They use the same items:

- IFEval: the 20 prompts of `instruction_ir_i1_qwen_2026-12-11/compile/audit_keys.json`. The builder checks that
  the seeded draw over the v0.2 records gives the same keys.
- InFoBench: the 25 rows of `instruction_ir_i1b_qwen_2026-12-11/infobench/audit/audit_ids.json`. The builder
  checks the same thing.

The sheets show no labels, no scores and no lexical matches. The IFEval sheet shows the compiled goal, as the I1
sheet did. The InFoBench sheet does not show the goal, as the I1b sheet did (see Limits).

## Results: v0.1 against v0.2

### IFEval (100 prompts, 157 gold constraints)

| metric | v0.1 | v0.2 | paired difference (v0.2 minus v0.1), 95% interval |
|---|---|---|---|
| recall (lexical, primary) | 42.7% (67 of 157) | 40.1% (63 of 157) | −2.5 points (−6.2 to +0.7) |
| precision (lexical) | 11.1% (67 of 606) | 10.1% (63 of 624) | −1.0 point (−2.0 to +0.0) |
| JSON valid | 99 | 99 | 0 |
| strict valid | 13 | 7 | −6.0 points (−12.0 to +0.0) |
| proposal valid | 83 | 87 | +4.0 points (−4.0 to +12.0) |
| maps with an invented check | 8 | 5 | −3.0 points (−9.0 to +3.0) |
| check commands, all | 18 | 13 | |
| `artifact_named` (76 applicable prompts) | 93.4% (71) | 92.1% (70) | −1.3 points (−5.3 to +2.6) |
| goals opening with a/an/the | 0 of 99 | 98 of 99 | |
| goals opening with a produce verb | 70 of 99 | 0 of 99 | |

The v0.2 check commands are all the placeholder `not specified`. The v0.1 commands include 6 placeholders and 12
other strings.

Strict-schema errors that matter here: a missing verifier on an acceptance node. The count rose from 287 (v0.1) to
310 (v0.2). A `text` key in place of `criterion` fell from 57 to 37 nodes.

### InFoBench (100 rows, 638 decomposed questions)

| metric | v0.1 | v0.2 | paired difference (v0.2 minus v0.1), 95% interval |
|---|---|---|---|
| recall (lexical, primary) | 36.4% (232 of 638) | 34.0% (217 of 638) | −2.4 points (−5.3 to +0.7) |
| precision (lexical) | 26.4% (232 of 880) | 23.6% (217 of 919) | −2.8 points (−4.9 to −0.5) |
| JSON valid | 100 | 100 | 0 |
| strict valid | 15 | 12 | −3.0 points (−9.0 to +3.0) |
| proposal valid | 69 | 74 | +5.0 points (−5.0 to +15.0) |
| check commands, all (not scored) | 2 | 13 | |
| `artifact_named` (93 applicable rows) | 100% (93) | 98.9% (92) | −1.1 points (−3.2 to +0.0) |
| goals opening with a/an/the | 0 of 100 | 95 of 100 | |
| goals opening with a produce verb | 88 of 100 | 2 of 100 | |

The 13 v0.2 check commands are 6 placeholders and 7 other commands, which are scripts or review steps (for
example `validate_grid.py --size 10 --labels P,F`). They are counted, not scored as invented.

### The eight reviewer disagreements from I1b

`artifact_named` on the v0.1 maps is true for all eight items the two I1b reviewers disagreed on (items 101, 111,
112, 128, 187, 41, 78 and 8). The v0.2 maps are true for the same eight. Those disagreements concern the criteria
(for example "Does the generated text serve as an activity waiver form?" against the compiled criteria), and
the v0.1 goal named the form in each case.

### Cost

| corpus | primer | prompt tokens (mean) | completion tokens (mean) | latency s (mean) |
|---|---|---|---|---|
| IFEval | v0.1 | 547 | 487 | 5.4 |
| IFEval | v0.2 | 585 | 470 | 4.8 |
| InFoBench | v0.1 | 585 | 674 | 28.7 |
| InFoBench | v0.2 | 623 | 683 | 7.5 |

The InFoBench latency difference is not explained. The I1b run recorded about 33 s per call, and this run's
maximum was 21.9 s. I did not measure the cause.

## Audits

Placeholder. Nothing here is classified. The two sheets are ready for independent reviewers:

- [`ifeval/audit_sheet.md`](instruction_ir_primer02_qwen_2026-12-11/ifeval/audit_sheet.md): 20 prompts and their
  gold constraints.
- [`infobench/audit_sheet.md`](instruction_ir_primer02_qwen_2026-12-11/infobench/audit_sheet.md): 25 rows, which
  carry 161 gold requirements in the earlier audit.

Each reviewer classifies every gold constraint as captured, paraphrased_captured, missed or distorted, using the
same rules as I1 and I1b. Compare the results item by item with the earlier classifications for the same items
(`instruction_ir_i1_qwen_2026-12-11/compile/audit_classifications.json` and
`instruction_ir_i1b_qwen_2026-12-11/infobench/audit/audit_classes*.json`). The InFoBench sheet does not show the
goal, so a classification there cannot credit the artifact the goal names. See Limits.

## Limits

1. **The mechanical check does not measure the change.** Both primers already name the output in nearly every goal.
   `artifact_named` counts a word match, so it cannot tell "a waiver form" from "the form the user wants".
2. **The change altered the goal form, and the scores do not show whether that matters.** v0.2 goals are noun
   phrases, not requests. Generation arms that read these maps were not run, so whether a noun-phrase goal
   changes how a model answers is not measured.
3. **The InFoBench audit sheet cannot see the goal.** The I1b format shows the criteria only. The audit that
   would test v0.2 most directly needs the goal on the sheet. I kept the earlier format, as the brief asked. The
   owner should decide whether a second sheet with the goal is worth a separate audit.
4. **Compile only.** No generation arm, no Part B agent run, no IFEval verifier scores. The primer may affect those
   differently.
5. **The noun rules are my approximation.** They read some non-nouns as output kinds and miss some noun phrases. The
   rules were revised once, before any v0.2 compile, after reading the extracted nouns of the prose. The rules
   were not tuned on any result.
6. **One model, one sample, one run per item, temperature requested and not verified.** The intervals reflect
   sampling noise over these 100 items. They do not cover a repeat run, and the I1 and I1b repeats were not
   identical.
7. **The lexical score is a lower bound on what the lexical rule finds, not on correct recall.** I1 measured that
   the lexical score can credit a distorted text and can miss a paraphrase. The same holds here.
8. **Invented checks are scored for IFEval only.** InFoBench has no verifier vocabulary.
9. **The `artifact_named` signature differs from the brief** (`map, prose`, not `map`). It needs the prose for the
   noun list.

## Budget and run log

| item | used | cap |
|---|---|---|
| IFEval compile calls (v0.2) | 100 | 100 |
| InFoBench compile calls (v0.2) | 100 | 100 |
| total compile calls | 200 | 220 |
| generation calls | 0 | none planned |
| agent runs | 0 | none planned |
| errors, retries, stops | 0, 0, none | |

Runs were sequential, one process at a time. Each was started with `--live` and `OZAGIA_EVAL_LIVE=1`, and the gateway
and model were fixed in code (`live_model` refuses any other). The key was read in process from
`/home/matt/.config/opencode/hyperqwen-api-key`. A grep for the key's value across the results directory found
nothing.

Files:

- `ifeval/compile/`: `calls.jsonl` (every attempt, with prompts and replies), `records.json`, `run_summary.json`.
- `infobench/compile/`: the same three files.
- `ifeval/score.json`, `infobench/score.json`: per-item figures for both primers, aggregates and paired intervals.
- `score.json`: both corpora together.
- `ifeval/audit_sheet.md`, `infobench/audit_sheet.md`: the blind sheets.

Code: `src/ozagia/eval/instruction_ir.py` (`PRIMER_V02`, registration), `src/ozagia/eval/instruction_ir_primer02.py`
(artifact check, compile runs, scoring, sheets), tests `tests/test_instruction_ir_primer02.py`.

## Reproduce

```
cd .worktrees/p02
.venv/bin/python -m ozagia.eval.instruction_ir_primer02 score --root docs/results/instruction_ir_primer02_qwen_2026-12-11
.venv/bin/python -m ozagia.eval.instruction_ir_primer02 sheets --root docs/results/instruction_ir_primer02_qwen_2026-12-11
```

Live compiles (not repeated; they make model calls):

```
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_primer02 compile --corpus ifeval --live --out docs/results/instruction_ir_primer02_qwen_2026-12-11/ifeval/compile
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.eval.instruction_ir_primer02 compile --corpus infobench --live --out docs/results/instruction_ir_primer02_qwen_2026-12-11/infobench/compile
```


## Decision (supervisor, 2026-12-12)

Primer v0.1 stays the default, and v0.2 is kept only as a recorded variant.
Across both corpora v0.2 does no better on any metric, and on InFoBench its
precision is measurably lower (−2.8 points [−4.9, −0.5]).

The problem v0.2 was written for turned out to be a flaw in the audit method,
not in the compiles. In all eight I1b reviewer disagreements, the v0.1 goal
already names the output, but the InFoBench audit sheet hid the goal from the
reviewers. Future audit sheets show the compiled goal, and the I1b recall
should be read against that: the "missed output type" items were captured in
the goal.

The v0.2 audit sheets are kept, but they will not be classified.
