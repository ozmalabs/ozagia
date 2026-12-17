# Ocelot: interpret model shell and prose

Ozagia supplies observations from the working model to Ocelot. Ocelot proposes
an intent or keeps an assumption open. This pilot is an offline replay; it
does not execute logged commands or change the working harness.

1. Extract model-issued shell events from Claude Code, Kiro, OpenCode, and
   Codex. Preserve source/session/call identity, order, original command,
   working directory and result where available. Keep the corpus local. Count
   unsupported formats separately; never evaluate Codex JavaScript to recover
   a command. Report source coverage before interpreting any result.
2. Build a versioned core seed from POSIX and Bash reference facts and upstream
   utility docs. Distinguish shell semantics from hypotheses about the model's
   purpose. Test Ocelot with curated, sanitized examples of script composition
   and prose, including cases that need a missing fact. Use distinct trajectories
   for teaching and replay. Only reviewed feedback can supply labels to this
   pilot's learning rule.
3. Run the same held-out cases with a frozen seed, a seed plus earlier reviewed
   evidence, and the same Qwen4 35B fallback without the graph. Run at most one local
   consultation per stage. Count consultations, input/output tokens, latency,
   and unsupported commitments. Report correct interpretations and correct
   held-open assumptions by stage; report needless abstentions separately.
   Reveal follow-up evidence only after the initial decision has been scored.
4. Report corpus coverage and the paired change in work needed to get a
   supported interpretation. The curated replay is an instrument check:
   before making a generalization claim, repeat with independently labeled,
   naturally occurring traces held out by project, time, and harness.

The [results](../results/2026-12-12_ocelot_shell_interpretation.md) record the
corpus extraction, curated instrument check, and second three-arm replay on
held-out local histories. The local replay uses human-readable labels reviewed
before Qwen4 runs; a second independent annotator and a broader sample are
still needed for a generalization claim.

## Revision after the process-effect pilot

The native effect probe saved six Qwen4 calls on 14 curated cases, but the
fixture supplied the requested function. Qwen4 also substituted a present Lua
function for a missing one. The richer Bash syntax graph did not save extra
consultations on the local-history sample. Prioritize binding questions to
graph evidence over adding more language features.

1. **Next experiment: routing without target metadata.** Give both arms the
   same source and prose question. Resolve narrow, explicit return-value
   requests and missing observations before calling Qwen4. Bind a graph value
   to its named function; hold open an observed exit status when no execution
   receipt exists. Require demonstrably complete definitions before asserting
   that a requested target is absent. Leave unresolved candidate selection to
   Qwen4. Compare correct effects, held-open assumptions, unsupported
   commitments, logical consultations and tokens on fresh fixtures.
2. **Then test contextual binding on real traces.** Sample question/source or
   claim/receipt pairs from local sessions, including scope mismatches and
   paraphrases. Label a case before consulting the model; hold back preceding
   context or subsequent receipts as a distinct evidence stage. Use a second
   reviewer and disjoint projects, sessions, and harnesses where practical.
3. **Then test learning.** Teach only reviewed routing corrections on the
   development split and measure saved Qwen4 work on a held-out split at equal
   or better correctness. Keep runtime routing in shadow mode until this
   evidence exists.

The [receipt replay](../results/2026-12-12_ocelot_shell_interpretation.md#real-trace-receipt-replay-and-format-learning)
now covers a real-trace slice of steps 2 and 3: evidence reveal and learned
format reuse on later projects. It uses harness-provided receipt linkage and
one reviewer. The next broader slice is to choose the matching receipt from
competing calls, include nonzero exit codes in the held-out set, and obtain
independent labels before drawing a generalization conclusion.

## Fulfillment is the end-to-end measure

An interpretation matters when it gives the working model the evidence it
needs or produces the authorized effect. Compare the same model and task
under normal tool calls and Ozagia fulfillment. Score verified task success,
follow-up calls, and total working-model tokens. Start with search followed
by read; keep the original search result and supply bounded source evidence
when the match identifies one file. Then test broader, naturally occurring
tasks and action receipts. The [first paired run](../results/2026-12-12_ocelot_shell_interpretation.md#search-fulfillment-with-the-working-model)
measures a read-only delivery path, without claiming Ocelot intent selection.

Follow with a paired sample of actual repository source, including a file
outside the whole-file limit. Compare bounded function excerpts on the same
questions. Keep exact answer-format failures separate from failures to find
or use evidence. Broader evaluation should cover unprompted searches and
questions that require cross-file context, then a separately authorized
action path with a verifiable receipt.

The [unprompted comparison and edit receipt](../results/2026-12-12_ocelot_shell_interpretation.md#unprompted-repository-questions-and-a-verified-edit)
complete that controlled slice. Read fulfillment helped the working model
obtain cross-file evidence; edit fulfillment did not prevent a reread.
Next prioritize a receipt or source response the model demonstrably uses for
its next action, and measure it across multiple edits and natural tasks before
changing default behavior.

For edit tasks, attach complete bounded source with instructions for using it
as the authorized edit's `oldString`, and compare paired transactional edits
on disposable repository snapshots. Score the final file and behavior; an
applied receipt by itself is insufficient. Where the prompt and byte oracle
disagree on a plausible interpretation, report the mismatch and repeat with
the invariant stated explicitly.

The [paired edit run](../results/2026-12-12_ocelot_shell_interpretation.md#paired-edits-of-repository-code)
saved reads but increased total model tokens after clarifying the invariant.
Before broadening delivery, test deduplicating source within a session while
retaining reliable access to the exact bytes needed for the edit.

## Scale up before optimizing the smoke tests

Use the existing Workboard v1 reference-build benchmark: a complete SQLite
service with CLI and HTTP entry points, migration, concurrent access and an
external verifier. Start both arms from the spec-only fixture. Compare ordinary
tool responses to source fulfillment while holding the working model,
available tools, prompt, and budgets fixed. Use an isolated verifier and
measure per-check outcomes, developer tests, follow-up calls and model tokens.
Count actual fulfillment deliveries: a build that never receives one cannot
establish its effect. Keep the small tasks as regression probes. If a
from-scratch build has little search exposure, pair it with a larger repair
or feature task on a populated repository instead of tuning the build prompt.

The populated Workboard repair intentionally spans migration, workflow and
HTTP behavior. Its baseline is 2/5 external check groups, versus 5/5 for the
untouched reference. Report the initial fault injection and any improvements
without treating a single build/repair pair as a reliable effect estimate.

The spec-only build did not use search in either arm. Keep it as a coverage
check, and use populated repair to measure source delivery. The original
repair's two deliveries repeated a test file. Compare deduplication alone
(`--dedupe`) and deduplication with bounded match context (`--focused`), and
record whether returned evidence actually overlaps a subsequent edit.

The unprompted focused repair also had zero treatment exposure. For the next
control, give both repair arms the same three diagnostic search results up
front and add only the bounded surrounding source to the treatment. That
control measures delivery given known searches, not the end-to-end ability
to choose the searches from a model's actions.

The exposure-controlled repair reached acceptance earlier with fulfillment,
but both models continued to the step limit. The next bigger-task comparison
should give the working model bounded, authoritative verification receipts
at meaningful edit boundaries. Report cost to first verified state separately
from total run cost, and measure work after verification rather than assuming
that a successful transaction or a successful check will end the trajectory.

The receipt comparison holds the focused source response and initial
diagnostic searches constant in both arms. After an applied edit batch,
the receipt arm runs the external verifier once per distinct source state and
returns its status and per-check outcomes with a source digest. The harness
does not force termination. Both arms use the same 24-turn limit and
transactional edit tools. The no-receipt arm's first verified state is
measured retrospectively using the same sandboxed verifier.

The first pair finished with 5/5 in both arms. The receipt arm reached the
passing state later but stopped after two more calls; the no-receipt arm made
14 more calls and timed out. Repeat with counterbalanced order and additional
multi-invariant repairs before treating the single-pair savings as typical.

The next profile changes three independent contracts: boolean priority
rejection, priority/ID sorting, and HTTP status for missing resources. The
initial verifier scores 2/5, with a different failure mix from the first
profile. Two repetitions reverse receipt/control order. Report all four arms
including failed or timed-out runs; post-pass tokens are undefined when an arm
never reaches a verified state.

Both counterbalanced pairs passed and used fewer post-pass tokens with
receipts. One receipt run nonetheless regressed and restored an earlier
verified state. Next distinguish reusing a known receipt after a state
transition from rerunning the verifier or silently dropping the receipt.

The controlled Workboard restoration probe now demonstrates that distinction:
pass, regress, and restore take two verifier runs and yield three receipts.
The next working-model test can replay the restored-state point with the
cached receipt visible or withheld and compare the model's ensuing action.

That replay is complete: Qwen finished in both receipt-visible repetitions
and requested four reads in both receipt-withheld repetitions. Both repeats
use the same restoration point. Before generalizing, extend the larger-task
sample beyond Workboard and test continuous trajectories with evidence
delivery, state-bound receipts, and actual workspace effects measured together.

Release Plan v1 is the first cross-project comparison: a populated Python
CLI with regressions in transitive target selection, batch sorting, and
unreadable-manifest errors. The sandboxed verifier distinguishes the clean
reference (6/6) from the repair fixture (3/6). Use two counterbalanced pairs
with fixed diagnostic evidence and compare first-pass and post-pass costs.

Both receipt arms passed Release Plan at turn 7, but only one stopped on
the next response; the other searched and read for 17 more turns without
editing. One control never passed, and the other passed at turn 7 but hit
the turn limit. The [first post-pass replay](../results/2026-12-12_ocelot_shell_interpretation.md#first-decision-after-a-passing-receipt)
kept that looping history fixed. Qwen requested a read with the receipt and
a glob without it in all four pairs; neither arm stopped. Keep acceptance
and voluntary stopping as separate outcomes, and sample distinct histories
before drawing a stopping-policy conclusion.

## Distinguish progress from voluntary stopping

Replay the first decision after a passing receipt with identical history and the
receipt visible or withheld. Counterbalance order and vary only the evidence under
test. Keep all logged commands inert. Include an ambiguous intent for which
deferring interpretation is correct.

Score first verified state, next action, subsequent regressions, redundant reads
and turns to voluntary stop. Include stale verifier, changed environment and
restored-tree cases before reusing a receipt. Report distinct tasks separately
from repeated decisions sampled at the same point. A correct stop on one history
cannot qualify an automatic stopping rule.

The [Release Plan decision replay](../results/2026-12-12_ocelot_shell_interpretation.md#next-decision-in-the-looping-release-plan-run)
changed the next tool from `glob` to `read` without inducing a stop. Adding
an unspecified second planner yielded a search in both arms, without an
explicit clarification or a completion claim. The next continuous comparison
should count repeated exploration after success and distinguish explicit
deferral from continued investigation when the user's target is unclear.
Receipt reuse now checks verifier bytes and supports caller-supplied environment
identity; these checks do not establish that the model should stop.

The continuous ambiguity comparison uses the same Release Plan fixture and
adds the unspecified second planner to both arms. Score acceptance of the
first repair independently from whether the model asks for the missing target,
states that the second repair is pending, or claims it has completed the work.
Count exact repeated read and search requests within each unchanged edit state,
and verify subsequent applied edit batches to detect regressions after a pass.

All four continuous runs reached the turn cap without explicitly clarifying
the target. The exposed arm reached acceptance earlier but kept issuing
repeated searches; the other receipt-enabled arm never edited or received
a receipt. Next test whether bounded evidence about repeated searches and
an unresolved target helps the model ask for the missing target, without
conflating that intervention with verification of the first repair.

The [search-summary replay](../results/2026-12-12_ocelot_shell_interpretation.md#search-summary-at-the-first-repeated-request)
kept the receipt in both arms. Adding observed repeat counts and the missing
target detail reduced the next batch from two searches to one, but the model
still repeated a glob and did not ask for clarification. Compare an explicit
option to ask for the missing target with this evidence-only note. Include a
control where a different search can still resolve the target, to detect
premature questions.

The [explicit-option replay](../results/2026-12-12_ocelot_shell_interpretation.md#explicit-clarification-option-and-a-resolvable-control)
did not elicit a question on the unresolved history. Both arms read the
suggested source in the synthetic inventory control. The next test should
separate evidence that a specific lookup is still available from evidence
that the lookup was actually tried and could not resolve the reference.
Measure the resulting decision on distinct tasks before widening the policy.

The completed-lookup probe tested a release planner and an invoice exporter.
Qwen read the mapped target whenever the lookup identified it. It continued
searching when no mapping was recorded, even when the synthetic catalog
explicitly covered the whole workspace and ruled out a second local copy.
Next evaluate an Ozagia-side held-open decision on reviewed lookup evidence:
require reliable coverage and scope before returning a focused clarification,
and keep searching eligible when the lookup is merely inconclusive.

The offline gate matched all 16 fixture decisions. It asks only when a
reviewed complete lookup with no match is bound to the current request,
workspace, revision, and lookup call. This tests the routing decision given
reviewed evidence. Next evaluate whether Ocelot can bind that evidence to
the right request from competing lookup receipts, using independently
reviewed examples rather than supplied linkage.

The first Ocelot binding replay selects a unique receipt by normalized
target, workspace, revision and inventory without a supplied call ID.
It correctly handled five authored fixtures and saved one model call.
The next evidence gap is real receipt selection: sample independently
reviewed traces with competing calls and keep normalization of the target
and coverage provenance separate from exact graph matching.

The first natural competing-receipt slice uses chronological shell receipt
windows and asks for the middle call's nonzero exit code. This exercises
learned format reuse with distractors, but target selection still comes from
an explicit position in the question. The next slice still needs natural
references without positional labels and independent review of their binding.

The next offline slice removed the position hint: Ocelot matched opaque
aliases derived from recorded call descriptions against shuffled receipts.
It found the correct code in eight Kiro sessions, including exit code 2.
No naturally ambiguous windows qualified; a synthetic conflict verifies
the open decision. Next sample actual subsequent references and record
independent labels for paraphrases and ambiguous bindings before using
exact description matching as a runtime policy.

The first review-packet extraction screened 81 mixed-code windows across
11 Kiro sessions and found one unlabeled candidate before the next tool
call or turn boundary. Broaden collection to later visible follow-ups with
the intervening results retained before seeking independent labels. Keep
candidate extraction, human binding labels, and model scoring separate.

The 100-record scan now yields nine unlabeled candidates across six
sessions, all with intervening tool results. Independent reviewers should
label whether each follow-up refers to a single result, multiple results,
or an unresolved target, and can mark unrelated prose out of scope. Only
then compare receipt binding and model work on the agreed labels.

A first-pass review now isolates five explicit test-count claims. Exact
count binding agrees with those labels (5/5 versus 2/5 for recency), but
the same agent supplied the labels and developed the rule. Before running
a model comparison, get independent labels and hold out a fresh set with
duplicate counts, paraphrases, and receipts that contradict the claim.

The blank second-review form is ready and does not expose the original
labels. Authored tests cover duplicate and conflicting counts; they expose
that alternate wording remains outside the exact matcher. The natural
comparison is pending a second reviewer and a fresh held-out set.

The parser now covers common test-count variants, including numerator
phrases. Authored checks preserve the open decision for multiple matching
receipts, and the first-pass natural replay remains 5/5. Broader semantic
matching still requires independently reviewed natural examples.

The fresh count-focused screen excluded the original 11 sessions and
produced 11 unlabeled follow-ups from five other sessions. The blind form
and private context packet are ready. Independent review is the remaining
prerequisite for a scored comparison; screening yield is not a binding score.

The offline replay now accepts exact agreements from two completed review
forms. It scores only supported single-count claims with a unique or
unresolved binding, and reports disputed and unscored claims separately.
No completed independent forms are available yet.

The unlabeled coverage scan found four count mentions with competing
same-count receipts and no examples using the authored suite-label grammar.
Use the independent reviews to identify which natural cues distinguish
those receipts before extending the matcher to infer suite scope.

The fresh packet now uses a distinct ID per follow-up, retaining the
original window ID separately. Several follow-ups can share one window;
review forms reject older packets with duplicate candidate IDs rather than
silently collapsing those rows. The regenerated packet has the same 11
follow-ups and count coverage.

Two blind subagent reviews are complete. Exact quote alignment yielded
one scorable count claim. A separate post-hoc alignment by follow-up ID
and count yielded 15 agreed unique bindings. Exact count matching scored
10/15 versus 6/15 for recency. The five misses were needless opens: four
duplicate counts and one count absent from the parser's receipt matches.
Use these misses to identify contextual cues on a development split before
testing an expanded rule on fresh traces.

The live count-only Qwen fallback recovered none of the five open cases
and introduced two wrong bindings. Preserve those opens when the model
would see only the same counts; evaluate fallback again when it can use
additional scope, such as the named suite, worktree, or accompanying result
fields. Keep richer-context results separate from the count-only baseline.

The richer replay resolved four duplicate-count claims using accompanying
result fields, but left the Playwright progress claim open. The improvement
comes from two underlying result distinctions repeated across follow-ups.
Test this projection on fresh independently labeled traces before proposing
default fallback. Keep progress events distinct from final totals.

The conservative offline context rule recovered one of the five opens
without inference. It requires explicit companion fields tied to one
count and rules out competing receipts only when their summaries establish
a conflict. Three duplicate claims need scope beyond that rule; a numbered
progress event alone does not establish a cumulative passing total.

Explicit parenthesized and distributed (`each with`) companion fields now
resolve three development opens offline. Freeze these constructions and
evaluate independent traces before broadening them to implicit cross-clause
or cross-turn references.

The frozen-rule holdout screen excluded 16 development sessions. The
original two-count-receipt criterion found no follow-ups; relaxing only
the window threshold yielded three, but all four detected counts had just
one matching receipt. Keep that packet for review of basic binding. To
test contextual disambiguation, collect a new source slice with competing
counts rather than tuning on the development sessions again.

Extending the window to 500 records and accepting captured results without
numeric exit frames did not surface another follow-up or a duplicate-count
case. The next collection needs a new source slice, not a longer scan of
these same sessions.

The Claude Code cross-harness screen found 23 fresh follow-ups, including
eight count mentions with competing receipts. The archived slice predates
the teaching cutoff, so this is a source holdout rather than a temporal
holdout. Review the packet blind before scoring the frozen matcher.

The separate targeted first pass identified seven plausible unique
bindings and two multi-receipt claims among the collisions. The frozen
offline matcher left all seven unique claims open. Preserve the blind
packet for a second review; verify the contextual cues and keep multiple
claims with the same count distinct before reporting a holdout score.

The blind subagent review confirmed six unique bindings and two multiple
bindings on the collision subset; one claim disagreed. The frozen
matcher recovered none of the six unique targets. Treat that as a
cross-harness limitation of the frozen rule. Develop richer evidence
projections on a separate split before reassessing this result.

The frozen richer-context fallback did not recover any of the six Claude
collisions and used six consultations. The next development projection
should expose receipt provenance, an explicitly named suite, or elapsed
time when present; compare it on separate development examples rather
than tuning against these reviewed collisions.

A separate authored probe now projects explicit suite labels and elapsed
time attached to a passed count. It requires complete pytest summaries
before using timing from receipts and preserves open decisions for unknown
or duplicate scope. This did not change or rerun the frozen Claude result.
Provenance (fresh execution versus excerpt) still requires trusted call
metadata; a quoted summary alone cannot establish it.

The authored provenance probe now requires a unique call-ID linkage and
an explicit provenance requirement to distinguish identical summaries.
The next evidence gap is projecting reliable call kinds and requested
provenance from another labeled trace slice without treating arbitrary
shell-output text as evidence of execution.

The narrow provenance projector found no qualifying cues on the earlier
Kiro packets. Before widening the command patterns, retain the tool calls
that produced anchor results and measure missing linkage separately from
unsupported command shapes and missing claim-side provenance.

The regenerated Kiro packets recovered seven previously missing anchor
call links. All 23 count-matching result occurrences now have a unique
preceding call; all remain unsupported by the narrow classifier, and
claim-side provenance is still absent. Evaluate coverage of compound
commands and natural claim wording separately before adding binding rules.

The Bash syntax screen found a literal pytest invocation in only one of
23 matching result occurrences. Treat other runners, nested scripts, and
result ownership within commands as separate unresolved cases; syntax
presence alone is insufficient for receipt provenance.

The simple file-output screen also found zero qualifying calls among the
23 occurrences despite ubiquitous `tail` nodes. A better next evidence
source is producer metadata for test summaries, where available, rather
than treating display/filter commands as proof of a saved report read.

Sandboxed developer suites now emit runner, suite, exit and timeout
metadata linked to the native tool call. Use new instrumented runs to
evaluate receipt binding with direct producer evidence while keeping
developer-suite status distinct from external acceptance.

The native exit binder now uses producer metadata to bind one completed
suite result even if a saved report has the same text. It leaves duplicate
call IDs, multiple completed matches and timeouts open. Next collect
instrumented working-model decisions and check whether explicit requests
refer to this result, another run, or external acceptance.
