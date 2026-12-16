# Ocelot shell interpretation pilot

## Search fulfillment with the working model

Four paired read-only tasks asked Qwen4 35B to locate a Python function and
answer two questions about its body. Both arms used identical prompts and
only the native `grep` and `read` tools; the order alternated. In the
fulfillment arm, a search implicating one small Python file also returned
the complete, numbered source. The ordinary search result remained present.
The adapter refuses ambiguous, oversized, changed, or nonregular source and
does not follow symlinks. It uses a bounded heuristic; this run neither used
Ocelot to select intent nor substituted an index for search.

| Arm | Exact answers | Search calls | Follow-up reads | Model steps | Input / output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary tools | 3/4 | 4 | 4 | 12 | 6,242 / 349 |
| Search with source fulfillment | 3/4 | 4 | 1 | 9 | 4,571 / 219 |

Three treatment runs answered from the first tool response. The fourth
still read the file and produced the same type error as the ordinary arm:
it returned the requested integer cutoff as a JSON string. On that case,
the extra context increased input tokens. These four controlled fixtures
test whether the working model uses delivered evidence, not success on a
representative natural sample. Raw logs are under
`/tmp/opencode/ozagia-shell-pilot/search-fulfillment/`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.search_fulfillment \
  /tmp/opencode/new-search-fulfillment --live --api-key-file "$KEY_FILE"
```

### Repository-source follow-up

Two paired runs used four hand-labeled questions about a read-only snapshot
of actual Ozagia source. Both arms got the initial search pattern. The
second run added opt-in Python definition excerpts for files over the
whole-file limit: the unique match must be the definition line, and the
excerpt retains decorators, original line numbers and a scope label.

| Run | Arm | Exact answers | Tool calls | Reads | Input / output tokens |
| --- | --- | ---: | ---: | ---: | ---: |
| Whole-file fulfillment | Ordinary | 1/4 | 12 | 5 | 10,892 / 679 |
| Whole-file fulfillment | Fulfill | 2/4 | 6 | 2 | 6,973 / 413 |
| Definition excerpt enabled | Ordinary | 1/4 | 9 | 5 | 8,833 / 553 |
| Definition excerpt enabled | Fulfill | 1/4 | 7 | 3 | 8,726 / 387 |

On the oversized `bounded_read.py` task, the excerpt delivered the complete
`read_bytes` definition and the model answered correctly without a read.
Elsewhere, extra context sometimes prompted a redundant read; some answers
gave the correct values in the wrong JSON shape, and one gave the wrong
arithmetic result despite seeing the source. Exact scores retain those
failures. The separate ordinary runs differed, so their difference is not
evidence that excerpts outperform whole-file fulfillment overall. Logs:
`/tmp/opencode/ozagia-shell-pilot/search-real-source/` and
`/tmp/opencode/ozagia-shell-pilot/search-definition-source/`.

### Unprompted repository questions and a verified edit

The next run omitted the prescribed initial search and added two cross-file
questions to the four single-file questions. Both arms used the same four-file
snapshot. Factual scoring accepts an unambiguous JSON answer block inside an
explanation separately from compliance with the requested output shape.

| Arm | Factual answers | Exact output | Tool calls | Reads | Input / output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 5/6 | 1/6 | 20 | 8 | 17,932 / 1,661 |
| Fulfill | 6/6 | 0/6 | 11 | 1 | 10,707 / 1,455 |

On one cross-file question the ordinary arm reached the step limit; the
fulfillment arm obtained both facts and answered correctly. The other
cross-file question was factually correct in both arms. Most output-format
misses were correct JSON values followed or preceded by explanation. This is
still a small curated source snapshot, not a sample of natural user tasks.

The separate disposable edit asked the working model to change a parcel
classification boundary from 12 to 15 without changing labels or signature.
Both arms made the exact authorized change using the native preview and
base-hash-checked transaction. The receipt records an applied edit, and an
independent boundary check covered weights 11, 12, 14, 15, and 16. Both arms
used one search, one read and one edit; the fulfillment arm reread the source
and used 2,704 input tokens versus 2,579. No action-path saving was observed.

Logs: `/tmp/opencode/ozagia-shell-pilot/search-unprompted/` and
`/tmp/opencode/ozagia-shell-pilot/search-action-txn/`. Reproduce with
`--repo-root . --unprompted --definition-excerpt` and `--action`, respectively,
using different output directories.

### Paired edits of repository code

Two edit tasks used disposable copies of `harness/terminal_layout.py` and
`harness/context_cost.py`. Both arms used the same transactional editor and
returned the same apply receipt shape. The fulfillment arm received the
matching source and a note that the displayed bytes could be used as
`oldString`. Verification checked the complete resulting file against the
expected edit, then checked the behavior of the known expected source. No
working-tree files were edited by the model.

In the first run, both arms made a plausible extra change to the layout
status coordinate, which the strict oracle rejected. The initial prompt
did not say that the coordinate must stay at 2. Both arms passed the
headroom task. The follow-up specified the status invariant explicitly;
the two runs are reported separately rather than treating an ambiguous
instruction as an implementation regression.

| Run | Arm | Verified edits | Tool calls | Reads | Input / output tokens |
| --- | --- | ---: | ---: | ---: | ---: |
| Initial layout prompt | Ordinary | 1/2 | 9 | 3 | 9,128 / 860 |
| Initial layout prompt | Fulfill | 1/2 | 8 | 2 | 11,436 / 879 |
| Explicit status invariant | Ordinary | 2/2 | 10 | 4 | 10,490 / 803 |
| Explicit status invariant | Fulfill | 2/2 | 8 | 2 | 11,226 / 716 |

With the clarified contract, both fulfillment runs still reread the source,
but each used one fewer read than its paired control. Total model tokens
increased by 649. That makes repeated delivery a measured cost: the extra
source can displace a tool call without reducing the working model's overall
computation. The next experiment should isolate the cost of repeated source
delivery before adding more evidence to tool results.

Transcript inspection confirms one byte-identical repeated source response
in each treatment run (1,941 characters for headroom and 919 for layout,
excluding the constant prefix). These are delivery lengths, not estimated
token savings: deleting a message fragment can change later model behavior.

Reproduce the clarified run with `--repo-root . --repo-actions
--definition-excerpt`; logs are under
`/tmp/opencode/ozagia-shell-pilot/search-repo-actions-explicit/`.

### Full service build and multi-invariant repair

The larger benchmark uses Workboard v1: a complete offline SQLite service
with a CLI, loopback HTTP interface, migration, persistence, and concurrency
requirements. The spec-only build and populated repair use the same Qwen4
35B working model, alternate only search fulfillment within each pair, and
restrict the model to file tools. The existing external verifier executes
the candidate in a Bubblewrap sandbox. The unmodified reference passed all
five check groups in the same sandbox. The repair injects independent
regressions in legacy evidence migration, prerequisite readiness, and HTTP
conflict status without changing the reference files.

Before model runs, the injected fixture failed the workflow, import/rollback,
and HTTP/concurrency groups and passed delivery and invalid-write isolation.
The external acceptance score is the number of check groups passed; a single
group can cover multiple operations. Model self-reports do not count as
passing checks.

The build pair uses a 64-turn ceiling and the repair pair a 40-turn ceiling;
both have a 420-second per-arm limit. The spec and verifier are those in
[`evaluation/reference_build/workboard-v1/`](../../evaluation/reference_build/workboard-v1/).
The model does not receive the external verifier or the clean implementation
in the build workspace. The repair workspace starts with the fault-injected
candidate and its existing developer tests.

| Workboard repair | External groups passed | Fulfilled searches | Reads | Tool calls | Input / output tokens | Agent wall time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 5/5 | 0 | 17 | 32 | 350,242 / 10,502 | 130.75 s |
| Fulfill | 5/5 | 2 | 21 | 38 | 570,015 / 20,177 | 265.08 s |

Both arms repaired all three failing check groups. Fulfillment was used
twice, but this paired run consumed 64% more total tokens and made four
more reads. This is a larger-task counterexample to the savings in the
small read-only tasks. The pair alone does not isolate whether those two
responses caused the longer trajectory. Raw logs are under
`/tmp/opencode/ozagia-shell-pilot/workboard-repair/`.

The spec-only pair did not exercise fulfillment: neither arm used grep.
The ordinary run wrote an implementation but timed out at 420 seconds with
0/5 check groups passing. The treatment run spent 62 calls on glob and reached
its 64-turn ceiling without writing an implementation; it also passed 0/5.
This pair diagnoses a model/harness build issue, not an effect of source
fulfillment. Raw logs: `/tmp/opencode/ozagia-shell-pilot/workboard-fulfillment/`.

The two source deliveries in the original repair both pointed to the same
developer test file after the model had already read it. Neither delivered
the implementation subsequently edited, and neither contained the exact
`oldString` of any subsequent applied edit. The focused repair arm suppresses
source lines already delivered in-session and can add a bounded excerpt
around a unique match inside a larger function. It still returns the original
search results. The `--dedupe` switch can isolate deduplication without
widening excerpt selection.

Offline replay against the unchanged repair fixture confirmed that the
repeated `tests/test_store.py` excerpt is fully covered by the earlier read.
Two unique searches inside the affected `store.py` (legacy evidence and
readiness) now produce bounded excerpts where the earlier policy returned
only match lines. This tests evidence availability, not whether the live
model chooses those searches or uses the excerpts.

The focused live repair was another zero-exposure pair. The ordinary arm
repaired the three reported regressions but introduced a developer-test
failure, finishing at 4/5. The treatment made no changes and hit 40 turns
at the 2/5 starting score. Its three greps looked for `__init__` or
`__init__.py`; none qualified for source fulfillment. It also made 35 glob
calls. Since no evidence was added or suppressed, this result cannot be
attributed to the focused policy. It reinforces the need to check treatment
exposure before interpreting full-task score differences. Logs:
`/tmp/opencode/ozagia-shell-pilot/workboard-repair-focused/`.

A separate exposure-controlled mode, `--repair --fixed-searches --focused`,
starts with the same three diagnostic search matches in each prompt. The
treatment also gets surrounding source from the migration, readiness, and
HTTP conflict-mapping files. This intentionally fixes the searches on both
sides, so any treatment exposure is measurable without claiming the model
learned which searches to make. A regression test verifies that the treatment
retains the exact ordinary matches and adds all three excerpts.

The controlled pair passed **5/5 in both arms**. The treatment received three
initial excerpts, one additional excerpt in the run, and five duplicate
deliveries were suppressed. Two applied edit operands occurred verbatim in
earlier delivered source. That overlap is evidence of availability, not proof
of which context the model relied on.

| Controlled repair | First passing edit batch | Tokens through first pass | Total tokens | Final stop |
| --- | ---: | ---: | ---: | --- |
| Ordinary | Turn 6 | 24,278 | 340,642 | Step limit |
| Fulfill | Turn 4 | 21,342 | 545,643 | Step limit |

First passing batches were established retrospectively by replaying each
successful edit batch into a clean faulty fixture and running the external
verifier. The treatment reached a fully accepted state two turns earlier
with 12% fewer cumulative tokens through that point. Both models then
continued making calls to the turn limit; total treatment tokens were 60%
higher. The model had no verifier during the run. This exposes a separate
opportunity: deliver the actual verification receipt and measure whether the
model stops when it has achieved the requested outcome. Raw logs are under
`/tmp/opencode/ozagia-shell-pilot/workboard-repair-fixed/`.

#### Live verification receipts

The follow-up holds the three enriched diagnostic searches and subsequent
source policy constant. Both arms can use transactional edits and the same
read/search tools, with a 24-turn ceiling. Only the receipt arm runs the
external verifier after a changed edit batch and sends the verified status,
five group outcomes and source digest to the model. Checks are deduplicated
by source digest, and the model can continue or finish on its own. This
isolates receipt visibility, rather than repeating the earlier comparison
between plain search and contextual source delivery.

| Workboard repair | Final acceptance | First passing turn | Tokens to first pass | Tokens after first pass | Total tokens | Stop |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| No receipt | 5/5 | 12 | 80,014 | 132,927 | 212,941 | Wall-time limit |
| Live receipt | 5/5 | 16 | 123,847 | 24,250 | 148,097 | Model finished |

The receipt arm received 3/5, 4/5, and 5/5 check receipts on turns 14–16.
After the passing receipt it made two tool calls and stopped on turn 18.
The no-receipt arm made 14 calls after its first passing state and timed
out at 420 seconds. First passing states were checked by replaying applied
edit batches; source digests permit reuse of corresponding live checks.
This one pair supports a reduction in work after success, with a higher cost
to reach success in the receipt arm. It cannot quantify a general receipt
effect; repeat with counterbalanced order and additional larger tasks.
Logs: `/tmp/opencode/ozagia-shell-pilot/workboard-repair-receipts/`.

The counterbalanced follow-up uses `--repair-profile contract --repeats 2`.
This profile injects acceptance of boolean priorities, ID-only list sorting,
and HTTP 400 instead of 404 for missing resources. Its baseline passes
delivery and migration, but fails workflow, invalid-write isolation, and
HTTP/concurrency. Both arms get the same three new diagnostic excerpts.

| Pair | Arm | Final checks | First passing turn | Tokens through first pass | Tokens after first pass | Total tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | No receipt | 5/5 | 4 | 20,077 | 29,878 | 49,955 |
| 1 | Receipt | 5/5 | 4 | 19,810 | 6,796 | 26,606 |
| 2 | Receipt | 5/5 | 4 | 20,558 | 65,673 | 86,231 |
| 2 | No receipt | 5/5 | 6 | 33,085 | 89,615 | 122,700 |

The receipt arm used fewer post-pass tokens in both pairs (77% and 27%
less), and 35% fewer total tokens across the two repetitions. All arms
finished on their own. In pair 1 the receipt arm made no more tool calls
after the pass. In pair 2 it continued, temporarily broke the developer-test
check, and restored the previously verified source. The existing digest
deduplication suppressed another receipt when the source was restored. This
distinguishes skipping an identical verifier run from telling the model that
the restored source is already verified. Logs:
`/tmp/opencode/ozagia-shell-pilot/workboard-contract-receipts/`.

#### Restoring a verified workspace

Verification feedback now caches passing receipts per workspace state. When
an edit returns to a previously verified state after a different state was
reported, the model receives the original check outcomes with `cached: true`
and the original checked turn. Consecutive observations of the same state
remain suppressed. The key includes tracked workspace paths, file bytes,
mode bits, and symlink targets; Git metadata and Ozagia state are excluded.
Unsuccessful checks are not reused as cached results for restored states.

A controlled sandbox run on the same Workboard contract fixture repaired the
three initial faults (5/5), introduced a failing developer test (4/5), and
restored the passing state. Restoration reissued the passing receipt without
a third verifier execution. The fourth observation of identical source issued
no new receipt. This validates receipt delivery and check reuse; it does not
measure how Qwen responds to a cached receipt. Logs:
`/tmp/opencode/ozagia-shell-pilot/workboard-receipt-cache/`.

#### Working-model decision after restoration

Reconstructed the actual second Workboard contract repair through turn 9,
when Qwen restored the state that passed on turn 4. Replaying the applied
edits and checks confirmed that the restored digest matched the earlier
passing state. Both arms retained the prior passing receipt and the later
failing receipt in history. The only difference at turn 9 was whether the
restoration response included the cached passing receipt. No proposed tool
calls were executed. The two repetitions reverse order but share the same
trajectory, so they are reproducibility checks rather than independent tasks.

| Receipt at restored state | Finished on next response | Tool calls requested per response | Total tokens per response |
| --- | ---: | ---: | ---: |
| Withheld | 0/2 | 4 reads | 10,434 |
| Visible | 2/2 | 0 | 10,502 |

The receipt cost 68 additional total tokens on that turn. It displaced a
batch of redundant read requests in both repetitions; subsequent costs in
the withheld arm were not measured. Raw results are in
`/tmp/opencode/ozagia-shell-pilot/workboard-restored-next-action.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.restored_receipt \
  /tmp/opencode/ozagia-shell-pilot/workboard-contract-receipts/2-receipt \
  --step 9 --repeats 2 --live --api-key-file "$KEY_FILE"
```

#### Cross-project repair: Release Plan v1

This CLI computes dependency-ordered release batches from a JSON manifest.
The repair fixture misses transitive prerequisites for some targets, sorts
ready work by ID alone, and prints a traceback for unreadable manifests.
The clean reference passes all six sandboxed check groups; the fixture
passes three. Both arms start with three identical diagnostic excerpts and
can edit the workspace. The comparison reverses arm order in the second
pair and uses a 24-turn ceiling.

| Pair | Arm | Final checks | First passing turn | Tokens through first pass | Tokens after first pass | Total tokens | Stop |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | No receipt | 5/6 | — | — | — | 86,182 | Model finished |
| 1 | Receipt | 6/6 | 7 | 22,082 | 136,118 | 158,200 | Turn limit |
| 2 | Receipt | 6/6 | 7 | 23,831 | 4,966 | 28,797 | Model finished |
| 2 | No receipt | 6/6 | 7 | 22,007 | 151,219 | 173,226 | Turn limit |

Both receipt arms saw a 5/6 outcome at turn 6 and a 6/6 outcome at turn 7,
with the same passing workspace digest. The first receipt arm made 17
more read/search calls, including reads of edit backups, without another
edit. The second finished on the next response without a tool call and
used 97% fewer post-pass tokens than its paired control. In pair 1 the
control never passed target closure, so there is no comparable post-pass
budget. The two pairs show that receipt exposure can coincide with better
acceptance or earlier stopping, but the same passing result did not reliably
end the run. Two pairs are insufficient to estimate an arm-order effect. Logs:
`/tmp/opencode/ozagia-shell-pilot/release-plan-receipts/`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build \
  /tmp/opencode/new-release-plan-receipts --repair --repair-profile release-plan \
  --fixed-searches --focused --verify-feedback --repeats 2 --max-steps 24 \
  --live --api-key-file "$KEY_FILE"
```

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build \
  /tmp/opencode/new-workboard-receipts --repair --fixed-searches --focused \
  --verify-feedback --max-steps 24 --live --api-key-file "$KEY_FILE"
```

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build \
  /tmp/opencode/new-workboard-build --live --api-key-file "$KEY_FILE"

OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build \
  /tmp/opencode/new-workboard-repair --repair --max-steps 40 --live --api-key-file "$KEY_FILE"
```

## Continuous repair on Ledger v1

Ledger is a separate offline Python CLI for reconciling ordered transfers.
The clean reference passed 6/6 sandboxed check groups; the injected fixture
passed 3/6, failing exact-balance spending, idempotent retries, and unreadable
manifests. All four local Qwen4 runs started from the same fixture digest,
diagnostics, and tool set, with a 24-turn and 240-second cap. Both arms were
scored externally, and only the receipt arm received verification during
the edit loop. Pair 1 ran control first; pair 2 ran receipt first.

| Pair | Arm | Final checks | First passing turn | Later turns | Later tool calls | Later model tokens | Total seconds |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | No receipt | 6/6 | 5 | 15 | 17 | 87,036 | 31.229 |
| 1 | Receipt | 6/6 | 7 | 2 | 2 | 9,755 | 13.817 |
| 2 | Receipt | 6/6 | 5 | 2 | 1 | 8,868 | 10.896 |
| 2 | No receipt | 6/6 | 5 | 13 | 14 | 76,507 | 23.958 |

All workers stopped voluntarily. No later edit was recorded after the first
pass, so this comparison did not exercise regression prevention. Receipt
workers used about 89% fewer recorded post-pass input-plus-output tokens
in both pairs; neither reached the first passing state earlier. These are
logical token totals, not uncached computation or billed cost. This is a
two-pair result on one populated repair fixture. It does not qualify an
automatic stop or predict behavior on a spec-only build.

Run artifacts: `/tmp/opencode/ledger-receipt-eval.4NpDVy/run/results.json`.

## Spec-only build on Window Report v1

[Window Report](../../evaluation/reference_build/window-report-v1/SPEC.md)
is an offline CLI that computes peak room reservations and overloaded time
intervals. Its reference passed all five acceptance groups. Each local Qwen4
run started with the same spec and an initialized Git directory. Both arms
had the same file tools, a 24-turn cap, and a 240-second deadline. The receipt
arm got independent verification after successful writes and edits; the
control's checkpoints were scored by offline replay. Pair 1 ran the control
first; pair 2 ran the receipt arm first.

| Pair | Arm | Final checks | First passing turn | Stop | Total model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 1 | No receipt | 4/5 | — | Turn limit | 272,056 | 56.591 |
| 1 | Receipt | 0/5 | — | Turn limit | 87,118 | 16.884 |
| 2 | Receipt | 5/5 | 9 | Voluntary, turn 10 | 32,778 | 36.988 |
| 2 | No receipt | 4/5 | — | Turn limit | 246,874 | 57.191 |

Both controls passed all four CLI behavior groups but failed the required
developer suite. One test module omitted the `unittest` import; the other
suite expected an overload to end at minute 25 where the CLI returned minute
20. The first receipt worker made no writes and received no receipts; 21 of
its 26 tool calls targeted `.git` paths. The second receipt worker saw five
failing receipts before the pass, then finished without another tool call
(6,363 model tokens after the pass).

One receipt run delivered a fully verified artifact; neither control did.
There is no pair in which both artifacts passed, so these timings and token
counts cannot establish a cost benefit for equivalent delivery. The treatment
failure also shows a gap in coverage: verification triggered by writes and
edits cannot help a worker that never starts implementing. This fixture has
now been used for calibration; a follow-up that alters workspace setup or
test access needs its own matched comparison.

Run artifacts: `/tmp/opencode/window-report-receipts.pqB2Sx/run/results.json`.

### Git metadata follow-up

The follow-up holds live receipts, file tools, prompts, and budgets fixed
while varying whether the workspace starts with an initialized `.git`
directory. It uses the same spec and verifier as the first comparison and
reverses arm order in the second pair. Checkpoint replay recreates the
corresponding initial workspace. This is a setup comparison on a development
fixture, not a second receipt comparison or a fresh holdout.

| Pair | Setup | Final checks | First passing turn | Stop | Total model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 1 | Git present | 4/5 | — | Turn limit | 286,069 | 61.434 |
| 1 | No Git | 2/5 | — | Turn limit | 431,622 | 235.524 |
| 2 | No Git | 5/5 | 5 | Voluntary, turn 6 | 28,300 | 44.668 |
| 2 | Git present | 5/5 | 8 | Voluntary, turn 10 | 78,571 | 62.704 |

Both setups verified 1/2 builds. All four workers began implementing, and
none directly targeted a `.git` path. The earlier Git inspection loop did
not recur in either Git-present run. Both capped builds lacked a README;
the no-Git build also reported incorrect peak counts. The no-Git worker
passed and stopped sooner in the one jointly verified pair, but used more
tokens and time in the failed pair. These two pairs do not establish a
reliable delivery or cost advantage for either workspace setup.

Run artifacts: `/tmp/opencode/window-report-git-metadata.NYZKgV/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build "$OUTPUT" \
  --case evaluation/reference_build/window-report-v1 --focused --verify-feedback \
  --compare-git-metadata --repeats 2 --max-steps 24 --timeout 240 \
  --api-key-file "$KEY_FILE" --live
```

## Spec-only delivery with runnable developer tests

[Ballot Report v1](../../evaluation/reference_build/ballot-report-v1/SPEC.md)
is a fresh spec-only build for an offline ranked-ballot CLI. The clean
reference passed all six independent acceptance groups, and its developer
suite passed in the same sandbox used by `run_tests`. Both worker arms start with the same Git
setup and can run `python -m unittest discover -s tests` via a no-argument
tool. Developer tests run in a read-only workspace sandbox with no verifier
mount. Only the receipt arm sees the independent check outcomes after writes
and edits. The 24-turn and 240-second caps apply to both arms.

| Pair | Arm | Final checks | Developer suite calls (passing) | Total model tokens | Seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | No receipt | 2/6 | 4 (0) | 223,860 | 77.719 |
| 1 | Receipt | 3/6 | 6 (5) | 280,865 | 94.163 |
| 2 | Receipt | 3/6 | 6 (4) | 241,933 | 88.276 |
| 2 | No receipt | 2/6 | 17 (0) | 191,120 | 41.960 |

All four workers used `run_tests`, reached the turn cap, and never passed
the original acceptance suite. The developer suite passed at final acceptance
in both receipt runs and neither control. One control repeated the same
seven-test suite failure across its final 12 turns without a workspace change.

**Fixture ambiguity limits the comparison.** The spec described `OPTIONS`
as a JSON array but did not explicitly say it was the path to a file
containing that array. All four workers parsed the argument itself as JSON.
The verifier passed a file path, so all four rejected valid inputs before
counting any ballots. The acceptance groups for invalid ballots and
unreadable input could also pass for this unrelated argument-parsing error.
An offline diagnostic passed the array directly to the unchanged submissions;
both receipt submissions then passed all six reported groups, and neither
control passed the modified verifier. This is a post-hoc diagnosis of the
interface mismatch, not a replacement score: workers saw the original
verifier during the experiment and the diagnostic changes its contract.
These runs do not qualify a receipt benefit for complete delivery or stopping.

Run artifacts: `/tmp/opencode/ballot-report-receipts.SJbbbz/run/results.json`.

### Follow-up with explicit file arguments

The revised spec says both arguments are file paths and includes an example
invocation with the expected output. The rejection groups now first require
a valid invocation to succeed and test each missing file independently. The
reference still passes all six groups. An original inline-JSON submission
fails both rejection groups on the positive controls, confirming that the
original argument error can no longer earn credit in those groups.

The command below runs the revised fixture. Both arms still have the same
developer test access; only one receives independent verifier outcomes.
The original run artifacts retain the previous spec and verifier identities.

In the first completed control, file-path handling passed the paired valid
and invalid input checks. It scored 4/6 at the turn limit. Both failures
came from the same bug: with no active ballots, the count recorded a round
with no elimination but then attempted to remove `None` from the remaining
options. The worker's own suite reported this failure. An offline diagnostic
on a copy changed only the loop exit to stop when no option is eliminated;
the copy passed all six groups. The original control remains 4/6.

| Pair | Arm | Final checks | First passing turn | Stop | Developer test calls (passing) | Model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| 1 | No receipt | 4/6 | — | Turn limit | 5 (0) | 156,423 | 48.386 |
| 1 | Receipt | 0/6 | — | Turn limit | 22 (0) | 158,638 | 32.601 |
| 2 | Receipt | 6/6 | 12 | Turn limit | 13 (11) | 184,154 | 53.397 |
| 2 | No receipt | 5/6 | — | Voluntary, turn 12 | 2 (1) | 48,450 | 33.831 |

The passing receipt worker stayed verified at its next edit but kept
working for 12 turns after the first pass, using another 120,871 logical
tokens. The second control stopped after its own 14 tests passed, but its
CLI accepted `+1` as a rank. That failure appeared only on an indented
unittest subtest line: the original report correctly marked the artifact
unverified via the exit code but omitted the failing group. The table uses
the corrected parser's scores on the unchanged final artifacts. The first
receipt worker stopped editing after turn 2 and repeatedly tested a build
with an undefined function.

Receipts accompanied the only fully verified build, but did not prompt a
voluntary stop. Neither pair had two passing artifacts, and neither arm
demonstrated reliable delivery in two repetitions. A useful next comparison
would hold the verifier and developer test access fixed and vary whether a
failed group includes a concise diagnostic rather than just its status.

Run artifacts: `/tmp/opencode/ballot-report-file-arguments.SAhSzq/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build "$OUTPUT" \
  --case evaluation/reference_build/ballot-report-v1 --focused --verify-feedback \
  --developer-tests --repeats 2 --max-steps 24 --timeout 240 \
  --api-key-file "$KEY_FILE" --live
```

### Status-only receipts versus failure diagnostics

This follow-up uses the revised Ballot Report spec, the same independent
verifier, and the same sandboxed developer test tool in both arms. Both
receive check statuses after writes and edits. Only the diagnostics arm
also sees up to three distinct exception or assertion messages, capped at
240 characters each. Passing receipts have the same format across arms.
The two pairs reverse arm order and use the same 24-turn and 240-second
caps as the preceding comparison.

| Pair | Arm | Final checks | First passing turn | Stop | Developer test calls (passing) | Model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| 1 | Status only | 5/6 | — | Turn limit | 7 (3) | 266,992 | 129.551 |
| 1 | Diagnostics | 5/6 | — | Turn limit | 6 (5) | 295,994 | 130.484 |
| 2 | Diagnostics | 6/6 | 8 | Voluntary, turn 10 | 3 (1) | 75,393 | 52.989 |
| 2 | Status only | 6/6 | 14 | Voluntary, turn 23 | 5 (4) | 214,224 | 58.156 |

Both arms verified one of two builds. In the jointly verified pair, the
diagnostics worker passed six turns earlier and stopped after two more turns
versus nine for status only. It used 65% fewer total logical model tokens in
that pair, while using more tokens in the failed pair. One jointly verified
pair on a development fixture is insufficient to establish a cost or
stopping benefit.

Both capped builds accepted a CSV row with an extra field. The diagnostics
worker repeatedly saw `AssertionError: 0 != 2 :`, but the excerpt did not
identify the malformed row that triggered it. The verifier log identified
the failing subtest. This motivates comparing a short, case-specific failure
message against the generic exception excerpt, with check statuses and
developer test access held fixed.

Run artifacts: `/tmp/opencode/ballot-report-failure-diagnostics.TkeDSL/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build "$OUTPUT" \
  --case evaluation/reference_build/ballot-report-v1 --focused --verify-feedback \
  --developer-tests --compare-failure-diagnostics --repeats 2 --max-steps 24 --timeout 240 \
  --api-key-file "$KEY_FILE" --live
```

### Generic excerpts versus failing-case context

Both arms get failure excerpts from the same Ballot Report verifier and can
run their developer tests. The case-context arm prefixes each excerpt with
the check name and unittest subtest parameters when present. For example,
the generic `AssertionError: 0 != 2` can name the row with an extra CSV field.
Both arms retain the limit of three distinct excerpts, 240 characters each,
and the same passing receipt format. The two pairs reverse arm order.

| Pair | Arm | Final checks | First passing turn | Stop | Developer test calls (passing) | Model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| 1 | Generic excerpts | 5/6 | — | Turn limit | 1 (0) | 234,049 | 91.042 |
| 1 | Failing-case context | 6/6 | 8 | Voluntary, turn 11 | 1 (1) | 47,299 | 29.612 |
| 2 | Failing-case context | 6/6 | 7 | Voluntary, turn 8 | 2 (0) | 47,818 | 30.863 |
| 2 | Generic excerpts | 6/6 | 7 | Voluntary, turn 9 | 1 (1) | 39,219 | 40.215 |

Case context verified both builds; generic excerpts verified one. The
discordant run passed all CLI behavior groups but failed two tests in its
own developer suite. No final artifact missed the extra-field rule that
motivated the experiment, so this run did not demonstrate recovery from
that fault. In the jointly verified pair both passed at turn 7; case context
stopped one turn earlier and used more logical tokens despite lower wall
time. Both of that worker's manual test calls preceded its passing receipt.
These results are from two pairs on the development fixture.

Run artifacts: `/tmp/opencode/ballot-report-failure-cases.ozOSI4/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build "$OUTPUT" \
  --case evaluation/reference_build/ballot-report-v1 --focused --verify-feedback \
  --developer-tests --compare-failure-cases --repeats 2 --max-steps 24 --timeout 240 \
  --api-key-file "$KEY_FILE" --live
```

#### Repair from the same malformed-row checkpoint

Restarted both arms from the same retained 5/6 checkout, with the same
workspace path, repair request, file tools, and developer test access. The
independent verifier reproduced the extra-field failure before the first
run. Both arms saw the failed check and `AssertionError: 0 != 2`; only the
case-context arm also saw the malformed row `v,1,A,extra`. Two pairs reversed
arm order, with an eight-turn and 90-second cap.

| Diagnostic | Repaired | Workspace edits | Outcome |
| --- | ---: | ---: | --- |
| Generic exception | 0/2 | 0 | Both stayed at 5/6 and hit the turn cap |
| Failing case and exception | 0/2 | 0 | Both stayed at 5/6 and hit the turn cap |

Both arms spent turns inspecting old `.ozagia` backups. Every developer test
call passed, but the worker suite did not catch the malformed row. The
case-context worker read the CLI and its tests by turn 2 in both repeats,
then kept inspecting or rerunning tests. Naming the row was insufficient to
produce an edit under this budget. The repeated trajectories on this one
checkpoint do not establish whether a larger budget or a runnable targeted
check would change the outcome.

Run artifacts: `/tmp/opencode/ballot-extra-field-repair.pkljBS/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.ballot_repair \
  /tmp/opencode/ballot-report-failure-diagnostics.TkeDSL/run/1-diagnostics/workspace \
  "$OUTPUT" --api-key-file "$KEY_FILE" --live
```

#### Runnable check for the malformed row

The follow-up used the same checkpoint, repair prompt, and case-specific
excerpt in both arms. Both workers could call `run_tests`. The treatment
appended the output of a public sandboxed check that accepts `v,1,A` and
requires exit 2 for `v,1,A,extra`. The independent acceptance verifier was
unchanged. The two pairs reversed order and kept the eight-turn and
90-second caps. Before the run, the public check passed on the reference
and reproduced the expected rejection failure on the retained checkout.

| Pair | Developer suite only | Developer suite plus targeted check |
| --- | --- | --- |
| 1 | 5/6, no edits | 6/6, edited at turn 6, targeted check passed at turn 7 |
| 2 | 5/6, no edits | 6/6, edited at turn 7, targeted check passed at turn 8 |

Both treatments saw the targeted failure on turn 4 despite all 14 developer
tests passing. Each then edited the CLI, reran the check successfully, and
passed independent acceptance. All four runs hit the turn cap. The result
shows a repair difference on this checkpoint under this budget; the design
does not separate seeing a live failure from being able to rerun it, and
there is no jointly passing pair for a delivery-cost comparison.

Run artifacts: `/tmp/opencode/ballot-targeted-check.GMKkCz/run/results.json`.
To reproduce, add `--compare-targeted-check` to the matched-checkpoint command
above and use a new output path.

#### Runnable check for a signed rank

The second checkpoint comes from the corrected file-arguments run. Its
developer suite passed, but independent acceptance found that the CLI
accepted `v,+1,A`. The checkpoint replay requires this to be the only
failing subtest. Both arms see the same case-specific diagnostic and can
run their developer suite; the treatment also runs a public check for a
valid row and the signed rank. The public check passed on the reference
and reproduced the expected failure on the checkpoint. The same verifier
scores both arms independently.

| Pair | Arm | Final checks | Edit turn | Model tokens | Seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Developer suite only | 6/6 | 6 | 39,731 | 19.447 |
| 1 | Developer suite plus targeted check | 6/6 | 6 | 38,447 | 12.435 |
| 2 | Developer suite plus targeted check | 6/6 | 7 | 39,324 | 12.413 |
| 2 | Developer suite only | 6/6 | 6 | 40,424 | 16.429 |

Every worker made one edit and reached the eight-turn cap. Both treatments
reproduced the signed-rank failure at turn 4 and reran the targeted check
successfully after the edit. The controls also repaired the bug, even though
their developer suites passed before and after the change. The additional
check supplied direct confirmation but did not improve acceptance or lead to
an earlier edit on this checkpoint. Treatment runs used fewer logical tokens
and less wall time in both pairs; two capped pairs on one checkpoint are too
few to qualify a cost advantage.

Together with the extra-field result (2/2 versus 0/2), this shows that the
observed repair benefit did not repeat across both Ballot Report checkpoints.
Both experiments used the same model and fixture; neither qualifies a
general effect.

Run artifacts: `/tmp/opencode/ballot-signed-rank-check.DBYZtn/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.ballot_repair \
  /tmp/opencode/ballot-report-file-arguments.SAhSzq/run/2-no-receipt/workspace \
  "$OUTPUT" --fault signed-rank --compare-targeted-check --api-key-file "$KEY_FILE" --live
```

### Cross-project targeted check: Ledger retry

Injected one fault in the Ledger reference: an identical retry fell through
and applied the transfer again. The independent verifier reproduced only
that failure (5/6 groups). The public check uses a separate example and
compares a single transfer with an identical retry. It passed on the clean
reference and failed on the injected checkout. Both arms received the same
case-specific acceptance diagnostic, developer suite, file tools, and
eight-turn/90-second budget. The treatment added the public check to
`run_tests`. Arm order reversed in pair two.

| Pair | Arm | Final checks | Edit turn | Stop | Model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| 1 | Developer suite only | 6/6 | 3 | Turn limit (8) | 19,336 | 11.286 |
| 1 | Developer suite plus targeted check | 6/6 | 3 | Voluntary, turn 5 | 10,583 | 4.738 |
| 2 | Developer suite plus targeted check | 6/6 | 3 | Voluntary, turn 5 | 10,583 | 4.285 |
| 2 | Developer suite only | 6/6 | 3 | Turn limit (8) | 19,336 | 4.519 |

All four workers edited before calling tests and passed independently.
Both treatments saw a targeted pass on turn 4 and finished on the next
response. Both controls reran their unchanged developer suite and hit the
cap. The treatments used about 45% fewer logical tokens in both pairs.
This measures a difference after the repair on one injected checkpoint;
it does not replicate the extra-field repair advantage or establish a
general cost or stopping benefit.

Run artifacts: `/tmp/opencode/ledger-targeted-check.HCV9D3/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.ballot_repair ledger-reference \
  "$OUTPUT" --fault ledger-retry --compare-targeted-check --api-key-file "$KEY_FILE" --live
```

## Frozen spec-only comparison: Stockroom v1

[Stockroom v1](../../evaluation/reference_build/stockroom-v1/SPEC.md) is a
SQLite warehouse CLI with transactional batches, reservation lifecycle,
event history, and concurrent writes. The comparison was frozen before
authoring the spec: three counterbalanced local Qwen4 pairs at temperature
0, with 32 turns and 240 seconds per run. Both arms start from the spec
with the same file tools and developer unittest access. Only the receipt
arm sees automatic status-only acceptance feedback after writes and edits.
The control's first passing checkpoint is measured by offline replay.

The reference passed all six check groups. A diagnostic copy that committed
each operation separately failed the independent rollback/history group.
The reference and verifier stay outside worker checkouts. This comparison
tests receipt feedback on a new build; planning and context continuity are
not varied.

| Pair | Arm | Final checks | First passing turn | Stop | Post-pass tokens | Total model tokens | Seconds |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| 1 | No receipt | 6/6 | 11 | Turn limit (32) | 353,431 | 399,395 | 74.810 |
| 1 | Receipt | 6/6 | 20 | Voluntary (22) | 31,672 | 190,701 | 72.979 |
| 2 | Receipt | 6/6 | 12 | Voluntary (23) | 140,049 | 212,659 | 69.846 |
| 2 | No receipt | 5/6 | 14 | Turn limit (32) | 343,666 | 466,094 | 131.252 |
| 3 | No receipt | 6/6 | 7 | Voluntary (12) | 46,761 | 73,932 | 52.517 |
| 3 | Receipt | 6/6 | 11 | Voluntary (20) | 104,927 | 170,198 | 62.116 |

All six runs reached a passing checkpoint. Final acceptance and voluntary
stopping were 3/3 and 3/3 with receipts, versus 2/3 and 1/3 without.
The failed control had passed in replay but hit a database-lock error in
its own concurrency test during final acceptance. The retained passing
checkpoints do not establish when that failure became possible.

Costs went in opposite directions in the two jointly verified pairs:
receipts used about 52% fewer logical tokens in pair 1, but about 130% more
in pair 3. Times also went in opposite directions. The failed control's
cost is reported above but excluded from those paired delivery comparisons.
This is evidence from one new task and one model; it does not establish a
reliable cost benefit or qualify automatic stopping.

Run artifacts: `/tmp/opencode/stockroom-holdout.q7qB9f/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.fulfillment_build "$OUTPUT" \
  --case evaluation/reference_build/stockroom-v1 --focused --verify-feedback \
  --developer-tests --repeats 3 --max-steps 32 --timeout 240 \
  --api-key-file "$KEY_FILE" --live
```

### Stockroom route calibration: direct versus planned

Both routes used local Qwen4 through OpenCode 2.4.6, sandboxed developer
tests, and a 240-second deadline that included planning. The planned route
added a tools-off planner with the spec overview. Independent acceptance
scored final checkouts. With seed 4, direct ran first in both pairs, so arm
order and cache effects were not controlled by counterbalancing.

| Pair | Route | Final checks | Planner seconds | Execution seconds | Developer test calls (passing) |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Direct | 3/6 | — | 55.747 | 4 (1) |
| 1 | Planned | 6/6 | 5.654 | 56.256 | 2 (1) |
| 2 | Direct | 6/6 | — | 76.323 | 6 (4) |
| 2 | Planned | 6/6 | 5.341 | 96.119 | 3 (1) |

All four workers started and finished without a timeout. Both plans
delegated one editing worker. The failed direct build passed its developer
suite but accepted both competing holds, accepted a command with an extra
field, and failed the lifecycle/order group. In the jointly verified pair,
planning plus execution took 19.796 seconds longer and had higher reported
model usage. This is one delivery difference on a development fixture and
does not establish a planning or efficiency benefit. A follow-up should
explicitly reverse arm order and reserve an unseen build for confirmation.

Run artifacts: `/tmp/opencode/stockroom-planning.FPaCpY/run/report.json`.

### Counterbalanced planning comparison: Course Enrollment v1

[Course Enrollment](../../evaluation/reference_build/course-enrollment-v1/SPEC.md)
was authored after freezing the route comparison. Both workers used local
Qwen4, sandboxed developer tests, and the same 240-second end-to-end deadline.
Direct ran first in pair one; planned ran first in pair two. The reference
passed all six independent groups. All four workers started and finished
without a timeout.

| Pair | Route | Final checks | Planner seconds | Execution seconds | Developer test calls (passing) |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Direct | 6/6 | — | 49.316 | 1 (1) |
| 1 | Planned | 5/6 | 8.519 | 62.612 | 1 (1) |
| 2 | Planned | 4/6 | 5.271 | 84.508 | 3 (3) |
| 2 | Direct | 6/6 | — | 62.422 | 2 (1) |

Both planned builds passed their developer suites. Independent acceptance
found that the first accepted an unknown command and the second rejected
the valid `student ID` invocation. The first planned run required two
planning turns before delegation; the second required one. Each delegated
one editing worker. Neither pair was jointly verified, so the times above
describe the runs rather than the cost of equivalent delivery.

The delivery direction reversed from Stockroom (planned 2/2, direct 1/2)
to Course Enrollment (planned 0/2, direct 2/2). These two tasks do not
qualify a general planning benefit. The observed failures were public CLI
contract gaps despite passing developer suites; the experiment did not
isolate the reason those gaps appeared in the planned submissions.

Run artifacts: `/tmp/opencode/enrollment-planning.45V6ks/run/report.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.reference_build \
  --case evaluation/reference_build/course-enrollment-v1 \
  --matrix evaluation/reference_build/stockroom-v1/matrix.planning.json \
  --out "$OUTPUT" --repeats 2 --counterbalance --timeout 240 --live
```

### Course Enrollment context continuity: fresh versus forked worker

Both arms planned with the same Qwen4 model and used the same worker context
limit, sandboxed developer test configuration, and 240-second deadline. The
fresh arm discarded the planner checkpoint before delegation; the fork arm
requested a fork on both runs and reported a distinct worker session ID.
Arm order reversed in pair two.

| Pair | Worker session | Final checks | First worker step: input / cache-read tokens | Execution seconds |
| --- | --- | ---: | ---: | ---: |
| 1 | Fresh | 3/6 | 761 / 2,048 | 53.231 |
| 1 | Forked | 0/6 | 1,670 / 2,048 | 10.620 |
| 2 | Forked | 6/6 | 1,838 / 2,048 | 91.432 |
| 2 | Fresh | 4/6 | 810 / 2,048 | 68.139 |

The first forked worker ended after one model step with no recorded tool
calls. It described tool use in prose and claimed workspace tools were
unavailable. This does not establish that its tool catalog was absent: the
second forked worker used file tools and the developer test tool and passed
all independent checks. Both fresh workers also used developer tests but
missed acceptance requirements.

The forked arm verified 1/2 versus 0/2, with one no-edit failure. There
was no jointly verified pair for timing. OpenCode reported the same 2,048
cache-read tokens on every first worker step, with more reported input
tokens on both forks. These counters do not identify backend KV transfers
or establish a prefill saving. A follow-up should capture the effective tool
catalog at the fork boundary and distinguish tool availability from model
interpretation before considering a fork default.

Run artifacts: `/tmp/opencode/enrollment-continuity.bP0lZ5/run/report.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.reference_build \
  --case evaluation/reference_build/course-enrollment-v1 \
  --matrix evaluation/reference_build/course-enrollment-v1/matrix.continuity.json \
  --out "$OUTPUT" --repeats 2 --counterbalance --timeout 240 --live
```

#### Provider request trace before the catalog fix

A loopback relay recorded tool names and message roles for the same two-pair
matrix. It retained no prompt text or credentials. Both fresh and both
forked workers received the same eight tool names on their first tool-bearing
request, including `read`, `edit`, and `developer_run_tests`. No worker
received `ozagia_checks_dev_plan_tests`: the benchmark's developer-test
configuration replaced the coordinator's MCP server map while the prompt
still advertised the coordinator tool. The runner now preserves both maps.

Each arm verified 1/2 in this diagnostic rerun. All four workers called
tools, so the original no-edit outcome did not recur. The trace establishes
the catalog mismatch in the pre-fix setup and shows file tools remaining
available on the forked requests it observed; it does not recover the exact
catalog from the original no-edit request or establish why the model stopped.
The relay run is kept separate from the original timing comparison.

Trace: `/tmp/opencode/enrollment-tool-trace.uO9oBH/capture/model-requests.jsonl`.
Report: `/tmp/opencode/enrollment-tool-trace.uO9oBH/capture/run/report.json`.

#### Provider request trace after the catalog fix

The corrected runner sent the same nine tool names on every tool-bearing
request across both worker routes, including `developer_run_tests` and
`ozagia_checks_dev_plan_tests`. All four workers called both tools. Both
forks were requested and both workers proceeded with implementation.

| Pair | Worker session | Final checks | Execution seconds |
| --- | --- | ---: | ---: |
| 1 | Fresh | 6/6 | 42.178 |
| 1 | Forked | 4/6 | 46.951 |
| 2 | Forked | 5/6 | 75.949 |
| 2 | Fresh | 6/6 | 69.606 |

The first forked submission rejected valid `student ID` invocations. The
second accepted a catalog with an unknown prerequisite. Both developer
suites passed. This confirms the corrected tool catalog and tool use on
both routes; it does not establish why the original no-edit worker stopped.
The delivery result differs from both the original run and the pre-fix
trace. No corrected pair jointly verified, so the elapsed times are not
comparable as costs for equivalent delivery.

Trace: `/tmp/opencode/enrollment-tool-trace-fixed.NQaFfA/capture/model-requests.jsonl`.
Report: `/tmp/opencode/enrollment-tool-trace-fixed.NQaFfA/capture/run/report.json`.

### Fixed-model harness comparison: Course Enrollment

Direct OpenCode and Ozagia `/implement` used the same local Qwen4 model,
developer test runner, and 240-second deadline. Arm order reversed in the
second pair. Ozagia also supplied its worker brief and graph-linked test
planning, so this compares complete routes.

| Pair | Route | Final checks | Execution seconds | Developer test calls (passing) |
| --- | --- | ---: | ---: | ---: |
| 1 | Direct OpenCode | 4/6 | 72.278 | 2 (1) |
| 1 | Ozagia `/implement` | 6/6 | 171.122 | 10 (6) |
| 2 | Ozagia `/implement` | 4/6 | 115.695 | 2 (1) |
| 2 | Direct OpenCode | 4/6 | 134.687 | 5 (3) |

All four workers finished within the deadline and passed their own developer
suites. Each of the three unverified builds rejected the documented
`student ID` invocation, causing two acceptance groups to fail. The one
observed call to graph-linked test planning came from the unverified Ozagia
worker; the successful one did not call it. This measures one more verified
delivery for Ozagia on this development fixture, without identifying which
route difference mattered. Neither pair verified in both arms, so there is
no like-for-like delivery time comparison.

Run artifacts: `/tmp/opencode/enrollment-harness.JdUcCD/run/report.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.reference_build \
  --case evaluation/reference_build/course-enrollment-v1 \
  --matrix evaluation/reference_build/course-enrollment-v1/matrix.harness.json \
  --out "$OUTPUT" --repeats 2 --counterbalance --timeout 240 --live
```

### Fixed-route model comparison: Qwen4 versus GPT-6.2 Sol

Both models used Ozagia `/implement` on Course Enrollment, with the same
developer test runner and 240-second execution deadline. The two pairs
reversed model order. This compares the configured model and provider
together: local Qwen4 through llama.cpp and hosted GPT-6.2 Sol through 9router.

| Pair | Model | Final checks | Execution seconds | Worker steps | Developer test calls (passing) | Reported input / cache-read / output tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Qwen4 | 6/6 | 90.463 | 28 | 5 (2) | 8,049 / 302,454 / 10,277 |
| 1 | Sol | 6/6 | 138.182 | 8 | 1 (1) | 40,277 / 32,768 / 6,199 |
| 2 | Sol | 6/6 | 126.234 | 7 | 1 (1) | 46,522 / 11,904 / 5,684 |
| 2 | Qwen4 | 4/6 | 240.165 (timeout) | 15 | 0 | 2,676 / 88,359 / 6,779 |

Sol verified 2/2 builds and Qwen4 verified 1/2. The timed-out Qwen4 artifact
passed its developer suite during independent acceptance but rejected the
documented `student ID` invocation. In the only jointly verified pair, Sol
took 47.719 seconds longer despite using 20 fewer worker steps. The failed
run's duration is shown separately from that paired delivery comparison.
Provider token counters are reported as recorded; they do not establish
billed cost or equivalent backend computation. Two pairs on this calibration
fixture do not establish a general model ranking.

Run artifacts: `/tmp/opencode/enrollment-models.NlI3bM/run/report.json`.

### Fixed-route model comparison: Qwen4 versus GPT-6 Luna

Two new counterbalanced pairs used Ozagia `/implement` on Course Enrollment,
with the same sandboxed developer test runner and 240-second deadline. This
compares local Qwen4 through llama.cpp with hosted GPT-6 Luna through 9router.
The earlier Sol pairs are separate.

| Pair | Model | Final checks | Execution seconds | Worker steps | Developer test calls (passing) | Reported input / cache-read / output tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Qwen4 | 6/6 | 65.838 | 11 | 1 (1) | 2,335 / 87,398 / 7,515 |
| 1 | Luna | 6/6 | 73.309 | 7 | 1 (1) | 28,944 / 15,872 / 3,444 |
| 2 | Luna | 6/6 | 83.872 | 9 | 2 (1) | 30,367 / 33,408 / 3,863 |
| 2 | Qwen4 | 4/6 | 111.880 | 24 | 3 (1) | 3,484 / 288,849 / 13,696 |

All workers finished within the deadline. Luna verified 2/2 and Qwen4 1/2.
The failed Qwen4 build passed its developer suite but rejected the documented
`student ID` invocation, the same acceptance gap seen in the Sol comparison.
In the only jointly verified pair, Luna used four fewer worker steps and
took 7.471 seconds longer. The Sol and Luna runs were not paired against each
other; these results do not rank the hosted models or establish billed costs.

Run artifacts: `/tmp/opencode/enrollment-models-luna.BxHec1/run/report.json`.

### Behavior-focused worker brief on Course Enrollment

Two counterbalanced local Qwen4 pairs used the same `/implement` route,
test planning and developer test tools, independent verifier, and 240-second
deadline. Only the brief differed: the behavior-focused version asks workers
to match tests to public examples, preserve CLI argument boundaries, and
rerun tests after relevant edits.

| Pair | Brief | Final checks | Worker steps | Developer suite calls | Outcome |
| --- | --- | ---: | ---: | ---: | --- |
| 1 | Previous | 0/6 | 4 | 0 | Timed out |
| 1 | Behavior-focused | 2/6 | 15 | 1 (failed) | Timed out |
| 2 | Behavior-focused | 2/6 | 10 | 0 | Timed out |
| 2 | Previous | 5/6 | 5 | 0 | Timed out |

No artifact verified. The first behavior-focused worker added a subprocess
test for student lookup, but invoked the CLI with the ID alone, omitting
the `student` subcommand. The second wrote no developer test cases. Neither
control submitted developer tests; the control in pair two nevertheless
passed every independent CLI group. The revised brief did not demonstrate
correct regression coverage or improved delivery. All runs exhausted the
wall-clock budget after differing numbers of worker steps, so this sample
does not show what completed attempts would have done.

The next comparison should start from an already implemented checkpoint
that passes its developer suite while failing a public example. Hold the
brief fixed and compare the existing developer suite against the same suite
plus runnable evidence for the unmet behavior. Score repair independently.

Run artifacts: `/tmp/opencode/enrollment-test-brief.z3eCvb/run/report.json`.

### Runnable public example for Enrollment student lookup

Both repair arms start from the same retained Qwen4 checkout, which passes
its developer suite but fails the two independent groups that invoke
`student ID`. Both see the same worked command and observed exit-2 usage
error. Both can use the same `run_tests` tool; the treatment additionally
runs the public `SPEC.md` example through that tool, without mounting the
independent verifier. The check passed on the reference and reproduced
the failure on the retained checkout before the live run. Two pairs reverse
arm order, with eight turns and 90 seconds per attempt.

| Pair | Developer suite only | Developer suite plus public example |
| --- | --- | --- |
| 1 | 5/6, turn cap | 5/6, voluntary stop at turn 8 |
| 2 | 5/6, turn cap | 5/6, voluntary stop at turn 8 |

All four workers edited the CLI at turn 5 and fixed the documented
invocation. Both treatment workers confirmed the public example at turn 6;
all four artifacts passed their developer suites. None passed the full
verifier. Once student lookup was reachable, independent acceptance exposed
a separate validation defect: a lookup for student `a` still succeeded
when another student's completion record named a nonexistent course. The
original CLI error had masked that failure. The runnable example supplied
confirmation and accompanied voluntary stopping, without improving the
edit turn or final acceptance here. Full-input validation needs separate
evidence even when it is reached through the same entry point.

Run artifacts: `/tmp/opencode/enrollment-student-repair.tpV9Kc/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.ballot_repair \
  /tmp/opencode/enrollment-models-luna.BxHec1/run/qwen4-direct-2/checkout \
  "$OUTPUT" --fault student-lookup --compare-targeted-check --api-key-file "$KEY_FILE" --live
```

#### Separate check for full-request validation

The follow-up starts from the first targeted-check artifact above, where
the documented lookup passes but full-request validation still fails. The
public check first verifies a successful lookup, then adds an unknown
completed course to a different student's record. The same lookup must now
exit 2 with empty stdout and a diagnostic. The reference passed this public
check; the checkpoint returned exit 0 with the requested record. Both arms
see that diagnostic and can run the developer suite. Only the treatment can
rerun the public check, through the existing `run_tests` tool. The independent
acceptance verifier remains unchanged.

| Pair | Arm | Final acceptance | Stop | Model tokens | Seconds |
| --- | --- | ---: | --- | ---: | ---: |
| 1 | Developer suite only | 6/6 | Voluntary, turn 8 | 91,297 | 42.314 |
| 1 | With public validation check | 6/6 | Voluntary, turn 7 | 74,905 | 33.106 |
| 2 | With public validation check | 6/6 | Turn cap (8) | 85,122 | 36.997 |
| 2 | Developer suite only | 6/6 | Voluntary, turn 8 | 91,175 | 43.813 |

All four repairs passed independent acceptance. The first treatment ran the
public check after editing and confirmed the fix. The second reproduced the
failure before editing but hit the turn cap without rerunning it. Both
controls repaired the defect from the initial diagnostic and ran their
developer suites. The treatment used fewer logical tokens and less wall time
in both pairs, but did not improve final acceptance or voluntary stopping.
These two pairs use one checkpoint and do not establish a general cost
advantage. The second treatment also illustrates why a final passing artifact
and fresh worker-visible evidence for a specific behavior are separate outcomes.

Run artifacts: `/tmp/opencode/enrollment-student-validation.N5Zpkg/run/results.json`.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.ballot_repair \
  /tmp/opencode/enrollment-student-repair.tpV9Kc/run/1-targeted-check/workspace \
  "$OUTPUT" --fault student-validation --compare-targeted-check --api-key-file "$KEY_FILE" --live
```

#### Live coordinator completion probe

One local Qwen4 `/implement` run started from the repaired-lookup checkpoint
with a repository-declared regression test for an unknown completion in
another student's record. It used the production `dev_plan_tests` and
`dev_run_tests` tools, with pytest running in the benchmark sandbox. Adding
the regression made the developer suite fail alongside the existing
independent validation failure, so baseline acceptance was 4/6.

The worker repaired the validation gap in 38.407 seconds. Two passing test
receipts included the declared regression and matched the final workspace;
the independent verifier passed 6/6. A separate call to the completion
evidence check found no gap. No follow-up occurred. The coordinator reported
**Needs review** because a shell call had been denied earlier in the same
attempt; that tool error remained recorded after subsequent successful edits
and tests. This run exercises live receipt generation and freshness checks,
but does not exercise the automatic same-session follow-up or compare its
effect against a baseline.

Run artifacts: `/tmp/opencode/enrollment-coordinator-completion.rNG8Te/report.json`.

A second probe asked Qwen4 to report the edit before running tests but kept
the test tool available. The worker ran the declared test and the full suite
before reporting, despite the deferral request. Both receipts matched the
final workspace. The coordinator reported **Reported** and independent
acceptance passed 6/6. No follow-up was needed. The deferral instruction did
not create the missing-evidence condition required to test that branch.

Run artifacts: `/tmp/opencode/enrollment-coordinator-followup.psFN8T/report.json`.

A third probe withheld test execution during the initial edit turn so the
first report would lack receipts. Qwen4 made edits and the final checkout
passed independent acceptance (6/6), but the worker never produced a report.
The repeated-tool guard stopped the turn after 141 model steps and 150 tool
calls, including 133 reads, in 166.026 seconds. The coordinator marked it
**Needs review**. No test receipt was created and the same-session follow-up
did not run: that path requires a clean worker report. This probe changed
the initial tool catalog and did not measure the benefit of the follow-up.

Run artifacts: `/tmp/opencode/enrollment-coordinator-staged.UAHmRS/report.json`.

A controlled handoff applied a retained repair to the disposable checkout,
emitted a scripted edit event, and opened a real Qwen4 session for an
edit-only report. No receipt existed at that boundary. The coordinator named
`tests/test_public_validation.py` and reopened the same OpenCode session
without a fork. The live worker ran that file via `dev_run_tests` and produced
a passing receipt on the unchanged final workspace. The coordinator reported
**Reported**, and independent acceptance passed 6/6. The continuation took
two model steps and 11.311 seconds on OpenCode 2.5.1. This verifies the live
follow-up path given a completed report with missing evidence; the initial
edit was fixture setup, so it does not measure repair effectiveness or cost
against a matched route.

Run artifacts: `/tmp/opencode/enrollment-coordinator-controlled.6FYDlK/report.json`.

#### Controlled follow-up versus review only

This follow-up starts with the same declared validation test but leaves the
bug intact. A scripted nonfunctional edit and a report-only Qwen4 turn
provide a clean completion boundary with no receipts. Both arms perform
the existing evidence check; the control reports **Needs review** without
continuing, while the treatment can reopen the same session for up to eight
model steps to run tests and repair. Two pairs reverse arm order. Independent
acceptance scores the final checkouts. This setup measures what the bounded
continuation can recover after a missing-evidence report, not how often workers
naturally reach that boundary or whether it beats another repair policy.

| Pair | Review only | Same-session follow-up |
| --- | --- | --- |
| 1 | 4/6, Needs review, 5.569 s | 4/6, Needs review, 16.589 s (12.295 s continuation) |
| 2 | 4/6, Needs review, 3.401 s | 4/6, Needs review, 11.593 s (7.940 s continuation) |

Both continuations stayed in their original sessions and ran the missing
test. Each produced a failed receipt on an unchanged workspace: the lookup
returned exit 0 instead of 2. Both workers then read source and used all
eight available steps without editing or rerunning the test. The follow-up
supplied actionable failure evidence and correctly kept the work at Needs
review, but did not improve independent acceptance in either pair. No pair
verified, so the elapsed times describe the cost of these attempts, not the
cost of equivalent delivery. This differs from the earlier probe where the
fixture had already fixed the bug and the worker only needed to confirm it.

Run artifacts: `/tmp/opencode/enrollment-completion-pairs.Hr7qdT/`.

#### Matched repair allowance with focused source context

Both arms continue from the controlled missing-evidence report while the
bug is still present. Both see the output of the same failing declared test
up front and have the same eight-step allowance, test capability, and edit
permissions. The treatment also receives fixed excerpts of the CLI's
request-loading flow and the request validator. The excerpts are selected
from the retained checkpoint before the run; this tests delivery of known
relevant source, not Ozagia's ability to discover that source automatically.
Two pairs reverse arm order. Score edits, fresh receipts, coordinator status,
and independent acceptance separately.

| Pair | Repair context | Final checks | Fresh passing receipt | Coordinator status | Follow-up seconds |
| --- | --- | ---: | --- | --- | ---: |
| 1 | Failure only | 2/6 | No | Needs review | 15.864 |
| 1 | Failure plus source | 6/6 | Yes | Reported | 21.620 |
| 2 | Failure plus source | 6/6 | Yes | Reported | 15.788 |
| 2 | Failure only | 4/6 | No | Needs review | 6.851 |

Both source-context workers reproduced the failure, edited the code, and
reran the declared test successfully on the final workspace. One reached the
eight-step cap with a passing receipt and a report. The first failure-only
worker edited but introduced further acceptance failures; the second did not
edit. Neither reran the declared test after its initial failure. The result
supports focused source delivery on this checkpoint. There was no jointly
verified pair for a delivery-cost comparison, and source selection was manual.

Run artifacts: `/tmp/opencode/enrollment-matched-repair.E1eLay/`.

#### Source context selected from test declarations

The next two counterbalanced pairs keep the same failure output, repair
allowance, and acceptance verifier. Instead of the manually selected ranges,
the treatment reuses existing coverage rules that match changed paths and
declare the missing test. It reads up to three concrete Python paths from
those rules and ranks source windows using the rule's evidence note and
test text. It discards excerpts if the workspace fingerprint changes during
selection. This benchmark prototype does not expand glob patterns or change
the production coordinator's follow-up.

| Pair | Repair context | Final checks | Fresh passing declared receipt | Coordinator status |
| --- | --- | ---: | --- | --- |
| 1 | Failure only | 2/6 | Yes | Reported |
| 1 | Automatically selected source | 5/6 | No | Needs review |
| 2 | Automatically selected source | 4/6 | No | Needs review |
| 2 | Failure only | 4/6 | No | Needs review |

Neither arm delivered a fully verified repair. The selector found the CLI
request-loading section, but selected the catalog validator rather than the
request validator in the same file. In pair one, the automatic-context
worker fixed the targeted failure but rejected a valid completion record
and did not rerun the declared test on its final edits. The failure-only
worker got a passing declared receipt and a Reported status, yet failed
four independent groups. The receipt did not guard against those regressions.
This prototype did not reproduce the result from manually chosen excerpts.

Run artifacts: `/tmp/opencode/enrollment-auto-source.npvigD/`.

#### Source context anchored to direct imports

Both arms use the same declared test, failure output, and eight-step
same-session repair allowance. The control ranks source windows by test
and declaration terms. The treatment also looks for direct calls to
named relative imports in excerpts from changed files. If a call points
to another source file already selected under the same coverage rule, it
prefers a window in the called definition. The two pairs reverse arm
order. The prototype follows one hop and uses static Python syntax.

| Pair | Repair context | Final checks | Fresh passing declared receipt | Coordinator status | Follow-up seconds |
| --- | --- | ---: | --- | --- | ---: |
| 1 | Word overlap | 6/6 | No | Needs review | 10.386 |
| 1 | Direct import | 4/6 | No | Needs review | 9.214 |
| 2 | Direct import | 6/6 | Yes | Reported | 14.281 |
| 2 | Word overlap | 6/6 | Yes | Needs review | 13.856 |

The direct-import selector found `load_requests` in both runs, replacing
the catalog validator excerpt while retaining the other two excerpts.
Independent acceptance passed in 1/2 direct-import runs and 2/2 word-overlap
runs. Both arms in pair two passed acceptance and had passing receipts on
their final workspace. The second word-overlap worker provided no final
report, and the coordinator repeated its initial missing-evidence message
because it skipped the receipt recheck without a report. An offline recheck
confirmed the receipt; the coordinator now rechecks after a continuation
even if the worker supplies no final report. The recorded status remains
Needs review. All continuations resumed the original sessions; none timed
out. Pair two took 14.281 s versus 13.856 s for the continuation, a single
verified pair with different report completion. The selector improved
retrieval of the intended definition without demonstrating better repair
reliability on this checkpoint.

Run artifacts: `/tmp/opencode/enrollment-symbol-source.PwuEOs/`.

## Earlier interpretation measurements

On 23 curated held-out observations, adding reviewed relationships to Ocelot
increased correct graph-only interpretations from **8 to 13** and reduced
Qwen4 35B consultations from **15 to 10**, with identical outcomes. Qwen4
correctly held open **three of six** ambiguous cases. This measures reusable
graph work and unresolved assumptions separately; it does not establish
accuracy on natural traces.

## Local corpus

| Source | History files or sessions | With extracted calls | Calls | Linked results |
| --- | ---: | ---: | ---: | ---: |
| Claude Code | 483 files | 454 | 34,756 | 34,752 |
| Kiro | 1,723 files | 1,264 | 45,748 | 45,747 |
| Codex | 1,581 files | 1,534 | 201,722 | 201,720 |
| OpenCode | 1,060 stored sessions at inventory time | 331 | 23,618 | 23,618 |
| Total | | | **305,844** | **305,837** |

Counts are records, not globally unique actions; a fork or an exported copy
can duplicate history. The Codex parser skipped 50,560 opaque wrappers that
referenced `tools.exec_command`. It only handles a single literal call in what
would otherwise be executable JavaScript. A result link records what the
harness returned, which may be a running background job or a tool error. The
export does not yet extract all assistant prose or reconstruct task/project
boundaries consistently across harnesses. The private, mode-0600 export lives
at `/tmp/opencode/ozagia-shell-pilot/local-with-timestamps.jsonl`.

## Replay

The [reference](../../evaluation/shell_interpretation/reference.json) carries
16 source-linked facts about shell composition and utilities, and six starter
shape-to-intent mappings. The model interpreter currently uses a deliberately
narrow shell projection. The two composition probes check that Rust rules
link observed features to reference facts. The eval does not yet score exact
argument/working-directory binding or arbitrary shell semantics. The learned
arm uses an Ocelot Rust rule that requires matching interpretations from two
distinct reviewed trajectories. A lone witness cannot establish a mapping.
This is reviewed shape reuse, not autonomous induction using `ShapeDecode`.

The [fixture](../../evaluation/shell_interpretation/replay.json) has nine
teaching examples, 23 separately authored initial observations, and three
clarifications revealed in a second stage. The fallback was `qwen4-35b-a3b`
on the local gateway, with thinking disabled and temperature 0 requested.
Identical prompts across arms reuse one measured result; counts and token
totals below are per-arm logical computation.
The loaded `substrate_rs` binary SHA-256 was
`3ceb5431062c788528f566579a176567082d916ab4c713d5669624b0c9f80983`.

| Initial stage (23 each) | Correct from graph | Correct after model | Correct held open | Unsupported commitments | Consultations | Input / output tokens | Model time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference seed + Qwen4 | 8 | 8 | 3 | 3 | 15 | 2,396 / 30 | 4.34 s |
| Seed + reviewed relationships + Qwen4 | 13 | 3 | 3 | 3 | 10 | 1,598 / 20 | 3.02 s |
| Qwen4 alone | 0 | 16 | 3 | 3 | 23 | 3,660 / 46 | 6.75 s |

Qwen4 held open the correct missing assumption in three cases, named the wrong
missing assumption in one, and committed without support in two. All three
correctly held-open cases were missing evidence. Qwen4 missed the missing
target in all three target-ambiguity cases. When given new evidence, each arm
used three consultations (540 input and six output tokens), yielding two
correct interpretations and one unsupported commitment.

An earlier smoke run used `Qwen/Qwen2.5-0.5B-Instruct` with constrained
single-token choices. It held open one ambiguous case and interpreted none
of the clarifications correctly. The inference backend and output constraint
differed, so this is not a controlled model-size comparison.

The five savings occurred on designed transfer cases that reuse reviewed
shapes. A larger evaluation needs independently labeled local trajectories,
disjoint project/time/harness splits, and an independently verified uncertainty
label. It should score specific targets and requirements as well as intent,
and compare fallback designs without tuning on the held-out cases.

## Held-out local histories

A second run used 11 reviewed observations from older Claude Code and Codex
histories (through October 25) and 28 observations from later Codex, Kiro, and
OpenCode histories (November 5–December 10). Teaching and test observations
had disjoint session IDs, project groups, dates and exact input strings;
OpenCode was held out entirely. The test set has 20 shell calls and eight prose
observations. Selection was purposeful and focused on read/search/status/test
operations, including `tail` and `jq` as transfer candidates, so these numbers
are not a population estimate. One reviewer set labels before model access;
there was no second annotator. The labels score broad intent, not exact target
or argument binding.

| Initial stage (28 each) | Correct from graph | Correct after Qwen4 | Correct held open | Wrong assumption held open | Unsupported commitments | Consultations | Input / output tokens | Model time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference seed + Qwen4 | 12 | 9 | 0 | 1 | 6 | 16 | 2,712 / 32 | 4.28 s |
| Seed + reviewed relationships + Qwen4 | 20 | 4 | 0 | 1 | 3 | 8 | 1,340 / 16 | 2.07 s |
| Qwen4 alone | 0 | 21 | 0 | 1 | 6 | 28 | 4,670 / 56 | 7.45 s |

The learned relationships saved eight consultations on Codex shell calls in
new projects: seven `tail` calls and one `jq` call. Three calls went from an
unsupported commitment to a correct graph interpretation. The learned arm
did not save additional consultations over the frozen seed on held-out
OpenCode or Kiro. This establishes reuse for those two shell forms under the
project/time split; it does not establish cross-harness learning or prose
transfer.

All four context-limited prose observations initially required holding a
target open. No arm did so correctly. For three, a second-stage probe restored
earlier sentences from the same original assistant message, which had been
withheld from the initial probe. All three were then interpreted correctly by
Qwen4, with three consultations and 720 input / six output tokens per arm.
This is an evidence-availability test, not evidence that more computation on
the same input would resolve the target.

The private fixture is
`/tmp/opencode/ozagia-shell-pilot/natural-with-context.json` (SHA-256
`79b9fdd4fcfcc14ada14fb28b6887599936815917dab7e5f13a81af3f9cc6d46`),
with source/session identifiers in `natural-meta.json` and per-case results
in `natural-with-context-qwen4.json` in the same directory. Run the command
below with `--replay-file` pointing at that fixture to replay it. The original
histories and exact observation text remain out of version control.

## Reproduce

```sh
# Pick a new output path in a private directory outside the checkout.
python -m ozagia.eval.shell_corpus --output /tmp/opencode/private/new-shell-corpus.jsonl

# Requires the built sibling Ocelot extension.
PYTHONPATH=src:../ocelot/runners/dsl/python \
  python -m ozagia.eval.shell_interpretation evaluation/shell_interpretation --emit-seed

# Set OZAGIA_LIVE_API_KEY for the local gateway or pass --api-key-file.
OZAGIA_EVAL_LIVE=1 PYTHONPATH=src:../ocelot/runners/dsl/python \
  python -m ozagia.eval.shell_interpretation evaluation/shell_interpretation \
  --live
```

## Bash syntax graph

The optional `shell-graph` extra adds a Tree-sitter Bash parser. It preserves
the exact source, UTF-8 byte spans, ordered edges, grammar fields, and operator
tokens. It represents parser recovery as a partial graph. The parser does not
run commands, resolve expansions or determine their effects. Ocelot can
ingest the graph through the `shell_child` relation in the same reference seed.
The earlier intent measurements use the narrow projection. A paired follow-up
(`--compare-syntax`) on the same 28 local observations also attached the Bash
syntax and used its conservative command-head projection. It produced the
same outcomes and consultation counts as the original two graph arms: 16
consultations with the seed and eight after teaching. Parser coverage has not
yet translated into a measured intent improvement on this sample.

A seeded reservoir sample of 1,000 Bash command strings per harness from the
private corpus yielded **3,985 complete parses and 15 partial graphs**.
Per-harness complete parses were Claude Code 999, Codex 996, Kiro 992,
and OpenCode 998. The samples include pipelines, logical lists, substitutions,
here-documents and loops in every harness. Complete means the parser reported
no recovery errors; it does not establish runtime semantics or intent accuracy.

```sh
uv pip install -e '.[shell-graph]'
python -m ozagia.intent.shell_graph script.sh

PYTHONPATH=src:../ocelot/runners/dsl/python \
  python -m ozagia.eval.shell_interpretation evaluation/shell_interpretation \
  --inspect-shell script.sh
```

### Process observations and existing Ocelot code ingestion

`ozagia.intent.process_graph` attaches observed invocations and embedded
programs to a language-neutral observation. Literal argv is accepted without
a shell. Bash contributes syntax; another shell dialect can supply a parser
or remain opaque with its source intact. Literal inline Python is handed to
Ocelot's existing `domains.ast_to_term.ingest_ast`, linking the program to an
Ocelot `AstNode` tree. A dynamic `python -c "$SCRIPT"` is unresolved.
Rust and Lua source observations use Ocelot's existing
`domains.ts_ingest.ingest_source` adapter and link to native `CstNode` graphs.
Their CSTs are retained as syntax evidence and can be passed to Ocelot's
existing `prog_ir_rust` and `prog_ir_lua` correspondence readers. The CST
ingestion status alone does not establish an error-free parse. Literal
`lua -e` source is captured as an embedded program as well.

The opt-in `--native-process-views` probe reuses Ocelot's AST-to-Term emitter,
native `Program`, and `process_schema.json` view rules. It currently admits
only a single zero-argument function whose body returns bounded, closed
integer arithmetic (Rust additionally requires an `i32` return type).
`ProcessApply` returned `42` for equivalent functions returning `6 * 7` in
Python, Rust, and Lua. The result describes the function
body if called; it is not evidence that Python ran the body or that the shell
invocation produced output. Unsupported bodies produce `effect_unresolved`.
This probe does not assign a broad action intent. The scoped replay below
checks when its computed effects can replace a Qwen consultation.

```sh
PYTHONPATH=src:../ocelot:../ocelot/runners/dsl/python \
  python -m ozagia.eval.shell_interpretation evaluation/shell_interpretation \
  --inspect-process script.sh

PYTHONPATH=src:../ocelot:../ocelot/runners/dsl/python \
  python -m ozagia.eval.shell_interpretation evaluation/shell_interpretation \
  --inspect-process program.py --process-language python --native-process-views ../ocelot
```

### Qwen4 compute on scoped process questions

The [14-case fixture](../../evaluation/shell_interpretation/process_replay.json)
provides source, a question and, where applicable, the requested function name
as routing metadata. This tests the effect lookup after routing; it does not
test whether Ozagia extracts the requested target from prose. The same Qwen4
answer is reused wherever both arms consult, and work is counted per arm.

| Arm | Correct effects | Correct held open | Unsupported commitments | Unresolved | Consultations | Input / output tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen4 alone | 5 | 5 | 1 | 3 | 14 | 1,835 / 117 |
| Ocelot first, then Qwen4 | 7 | 5 | 1 | 1 | 8 | 1,052 / 62 |

Ocelot answered six function-return questions from native effects. Neither
arm inferred an exit code without execution evidence. Both overcommitted on
one missing Lua function by giving the result of the function that was
present. The graph declined to answer that case; Qwen made the commitment.
These are curated controls, not an estimate of consultation savings on the
local history corpus.

### Real-trace receipt replay and format learning

This experiment selected 14 local shell call/receipt pairs from 14 sessions
across Bigville, Internal, Ozagia, and OzmaOS (November 6–December 11).
Eight earlier reviewed Kiro receipts from eight Ocelot sessions (September
15–20) taught the receipt format: four success and four failure examples.
The held-out set included two Kiro receipts with numeric codes and six each
from Codex and OpenCode whose visible receipt metadata did not include an
exact code. Payload text was omitted; only the redacted receipt frame was
sent to Qwen. This purposive sample targets receipt evidence, not corpus
prevalence. It used one reviewer and did not test matching a receipt selected
from competing calls; receipt linkage came from the source harness.

Before a receipt was revealed, all arms correctly held open 14 of 14 cases.
The frozen and learned graph arms did this without consulting Qwen4. The
Qwen-only initial prompt was identical across cases: one measured response
was reused and charged once per case in the logical comparison.

| After revealing the receipt | Correct exact code | Correct held open | Qwen4 consultations | Input / output tokens |
| --- | ---: | ---: | ---: | ---: |
| Qwen4 alone or frozen graph + Qwen4 | 2 | 12 | 14 | 2,272 / 96 |
| Learned graph + Qwen4 | 2 | 12 | 12 | 1,944 / 84 |

The after-receipt saving is from learning where Kiro carries an exit code,
including its position within the redacted receipt frame. The numeric value
comes from the current receipt. The graph did not learn a rule for the two
held-out harnesses, and a `completed` tool status or an output header did not
stand in for an exit code. Both held-out numeric codes were zero, so the live
sample does not establish generalization to novel codes; a focused test
checks that the graph reads a new value rather than recalling an old one.

The fixture and run are host-local under `/tmp/opencode/ozagia-shell-pilot/`.
Reproduce with `python -m ozagia.eval.process_receipts` and that directory's
`receipt-fixture.json`, using the same local gateway and live flags.
Fixture SHA-256: `a5e96a698a534d6b82e58f28266b51662a7a8d1bd2ce3d675c5d2c8f33cd4109`.

### Routing from prose without a supplied target

The [17-case routing fixture](../../evaluation/shell_interpretation/process_routing_replay.json)
uses different questions and values and supplies no function metadata. Both
arms receive the same source and prose. The graph-first arm recognizes a small
set of explicit function-return and observed-exit question forms. It resolves
exact, case-sensitive names against native function views and can hold open a
target shown to be absent from a closed source module. A source-only observed
exit question can be held open without parsing the program. Other questions,
including function references in shell-nested snippets, go to Qwen4.

| Arm | Correct effects | Correct held open | Unsupported commitments | Consultations | Input / output tokens | Model time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen4 alone | 8 | 6 | 3 | 17 | 2,224 / 115 | 5.66 s |
| Graph first, then Qwen4 | 8 | 9 | 0 | 8 | 1,046 / 55 | 2.59 s |

The graph-first arm avoided nine consultations: four effect lookups, three
absent targets, and two missing exit receipts. Measured graph work totaled
116 ms, including native seed setup in this runner. This is a curated routing
check with known scope, not a result on natural questions or execution
receipts. Use `--route-from-prose` with the command below to reproduce it.

```sh
OZAGIA_EVAL_LIVE=1 PYTHONPATH=src:../ocelot:../ocelot/runners/dsl/python \
  python -m ozagia.eval.process_effects evaluation/shell_interpretation \
  --ocelot-root ../ocelot --live
```
