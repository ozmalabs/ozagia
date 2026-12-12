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
the turn limit. Replay the decision immediately after the passing receipt
in the looping trajectory to isolate the effect of showing it in that
history. Keep acceptance and voluntary stopping as separate outcomes.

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
