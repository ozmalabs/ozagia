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
