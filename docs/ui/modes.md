# Adaptive workspace · understand and change what is happening

[Try T1](index.html#terminal) · [Compact T3](index.html#small) · [Terminal layout](terminal.md) · [Web migration](migration.md)

**The dashboard is the product. Conversation is how you operate it.** Keep the current project, live status, relevant relationships and conversation visible together. Make the same explanation and change available through a selected record and through a plain-language request.

## One switch, three scopes and Auto

Keep four choices. Setup, project coordination and task execution have different objects and effects. Auto is the default routing policy, not a fourth toolset. Research, testing and deployment are project contexts rather than extra modes. Avoid asking someone to select a mode before asking a question.

| Shift+Tab order | In plain language | Dashboard first | Example request → result |
| --- | --- | --- | --- |
| **Ozagia management** | How is Ozagia configured? | Effective settings, source and overrides, agent availability, connected projects | “Why does Relay use this model?” → trace the effective binding and show who can change it. |
| **Project management** | What should happen next? | Goal, progress, dependencies, priorities, decisions | “Move the replay check ahead of documentation” → preview a priority change; show the remaining blocker. |
| **Agentic** | Do or inspect the work | Current assignment, worker, tools, changes and verification | “Check retries using local tests only” → show exact target, scope, progress and observed results. |
| **Auto** | Choose for me | Current work plus visible resolution and reason | “Which task is waiting for approval?” → `Auto → Project management · task dependency`. |

Use the full labels in the picker with these plain-language descriptions. At minimum width use `Setup`, `Project`, `Agentic`, `Auto→Setup` etc., with the full label in help. **Ozagia management** is canonical; Setup is a compact alias, not a separate mode. Keep **Mode** distinct from **Model**. Switching model changes the provider of reasoning, never the selected project, granted actions or active mode.

### Try the read-only Rust CLI

From the repository root, use Cargo with the workspace dependencies already cached
and the default target directory. The first command builds the local pilot.
Each run of `ozagia-cli` starts in Auto and exits after printing one snapshot.
It reads no project or session, contacts no service and saves no selection.

```sh
cargo build --frozen --manifest-path rust/Cargo.toml -p ozagia-cli-binding --bin ozagia-cli
rust/target/debug/ozagia-cli
rust/target/debug/ozagia-cli --mode project
```

The first run marks `auto (Auto)` as `[selected]`. The second marks
`project (Project management)` as `[selected]` and prints
`Mode: Project management`. Both show `Explanation: unavailable` and
`Mode confirmation: unavailable`. The empty draft, requests, reviews and
outcomes describe this fresh snapshot. They tell you nothing about live work.

For a single line, add `--compact` before or after `--mode`:

```console
$ rust/target/debug/ozagia-cli --mode project --compact
mode project (unresolved)
$ rust/target/debug/ozagia-cli --compact
mode auto (unresolved)
```

`unresolved` is expected: the standalone command has no target or scope to
resolve. Use `--help` for usage. Mode keys are lowercase: `setup`, `project`,
`agentic`, `auto`. An invalid key such as `AUTO` writes an error to stderr
and exits 2. Exit 0 means the command succeeded; it authorizes no work.

**When a host supplies a resolution**, the shared formatter can also show
`mode auto → project (task)`: Auto selected project management for one task.
`mode setup → project (task, confirmation required)` flags a conflict with
an explicit choice. Inspect the full target, action and rationale before
confirming a switch. Ambiguous scope stays unresolved. Compact output omits
identities and free text and shows only nonzero counts for pending requests,
reviews and outcomes. These host examples require a populated snapshot;
the standalone flags cannot produce them.

### Behaviour

1. **First launch:** Auto. Restore the last explicit choice per principal and session. Don't propagate an override to another session. Show mode and target in `/mode`. `/mode auto`, `/mode setup`, `/mode project`, `/mode agentic` select directly. In Auto, Shift+Tab goes to Ozagia management regardless of resolution; further presses follow the table. No network or model round trip.
2. **Keyboard:** handle curses `KEY_BTAB` and terminal back-tab (`CSI Z`) as one event, excluding pasted bytes. Pause continuation before processing. Never steal reverse traversal from a picker, modal, form, approval or question. On terminals without back-tab use `/mode` or Ctrl+P → Mode. In the browser use a labelled mode menu beside the scoped composer; retain native Shift+Tab traversal. The gallery emulates a terminal only while its dashboard has focus.
3. **Stable work:** update the panel and preview of next-turn context, not the draft, caret, scroll anchor, active run, model, permissions or selected project. Never submit on switch. Persist each scope’s selection and inspector independently. `Running: Relay / 42 · Next: Setup` makes parallel contexts explicit. An outstanding review is tied to its original scope and revision; changing scope leaves it pending, never transferable. On return revalidate it.
4. **Explicit mode wins.** If a request clearly belongs elsewhere, say “This changes the host default for 6 projects. Switch to Ozagia management?” Offer Switch with draft / Stay. No silent switch or dispatch. A project-level configuration override belongs to Setup **with project scope**, not host scope. A project task priority belongs to Project. Running that task belongs to Agentic.
5. **Auto is deterministic and explainable.** Resolve by precedence: (1) explicit target/scope in request; (2) explicitly selected object/route; (3) focused object; (4) active project/session; (5) generic overview. Multi-target requests become separately previewed steps, never one broad inferred write. Missing, contradictory or unauthorised targets are ambiguous. Return `{scope, target, action, rationale, ambiguity}` visibly before consequential dispatch. Layout focus and dispatch scope can differ only visibly: “Auto · Showing Relay run · This request targets host setup.” Offer Switch with draft / Stay. Resolved mode is not consent; require the normal effect preview. Never infer consent from confidence.
6. **Stability:** don't rearrange while typing, scrolling, reviewing or on every worker event. Apply layout changes at mode switch, selection, project change or turn boundary. Preserve a pinned panel until explicitly reset. A background failure updates a visible status line, not focus. Users can inspect “What changed?” from any mode.

## Project-sensitive dashboard

Resolve from explicit user layout → declared project/adapter capabilities → available records → generic fallback. Treat inferred project type as a display suggestion, never a grant. Mixed projects use the focused object; offer a layout picker and Reset to automatic. Avoid framework-specific logic in core and never import target code. Labels below describe display profiles, not new required configuration keys.

| Profile | Persistent signal | Project panel | Agentic panel |
| --- | --- | --- | --- |
| Software / Relay | Local checks vs unverified edits | Release criteria and dependent tasks | File ledger, test results, worker and attempt |
| Research / Atlas | Screening progress and conflicting claims | Source decisions, unresolved questions | Retrieval, citations and evidence provenance |
| Operations / Beacon | Health and last contact | Incident owner and recovery checklist | Selected service, current operation and receipt |
| Unknown / mixed | Last confirmed activity | Next open item and parent goal | Assigned work, latest observation and result |

Setup always shows the relevant configuration path and its blast radius. Keep the project signal as a cross-check. At 52 columns fold to one panel plus summary; at 34 keep one status and one target line. At wide sizes use the spare width for relationships rather than another command surface. The gallery’s three projects have different focused records; type alone does not select the mode.

## A setup graph that any model can use

The existing [Graph page](../../web/src/routes/Graph.svelte) explores indexed files and symbols. The proposed **setup graph** is a separate, permission-filtered view over configuration, effective runtime state, project records and available actions. Join to the code graph by explicit project/file references when available. A missing code index must not prevent “How is Ozagia configured?” Implement the projection and its authoritative permission checks in Rust as part of the full migration; Python may supply a temporary compatibility snapshot only under a versioned read contract.

**One source of truth:** the Rust domain/service builds the versioned projection from authoritative Rust state and explicit compatibility adapters. Python data is transitional input, never a second writable config store. Represent `configured`, `effective`, `reported`, `unavailable` and `pending restart` distinctly. Every node/edge carries source, revision/digest, observed time, scope and supported operations. Unknown is explicit, not an omitted field. Authorise principal/scope before cache lookup and serialization. Cache keys include principal, scope and capability revision. Omit inaccessible nodes/edges before counting, truncating or emitting IDs; metadata and errors must not reveal them.

Illustrative model context, not an existing API:

```json
{
  "schema": "ozagia.setup/1",
  "snapshot": "s17",
  "mode": "setup",
  "focus": "project:relay",
  "nodes": [
    {"id":"project:relay","label":"Relay","state":"configured","scope":"project:relay","source":"registry","revision":"7","observed_at":"2026-12-16T14:09Z","operations":["inspect"]},
    {"id":"agent:local","label":"Local agent","state":"effective","scope":"host","source":"agent-service","revision":"a12","observed_at":"2026-12-16T14:09Z","operations":["inspect"]},
    {"id":"profile:review","label":"Review","state":"effective","scope":"host","source":"host-catalog","revision":"c4","observed_at":"2026-12-16T14:09Z","operations":["inspect","prepare_catalog"]}
  ],
  "edges": [
    {"from":"project:relay","type":"uses","to":"agent:local","scope":"project:relay","source":"registry","revision":"7","observed_at":"2026-12-16T14:09Z"},
    {"from":"agent:local","type":"inherits","to":"profile:review","scope":"host","source":"agent-service","revision":"a12","observed_at":"2026-12-16T14:09Z"}
  ],
  "operations": {"inspect":"Read an authorised node","prepare_catalog":"Prepare a host catalog; does not install it"},
  "truncated": false
}
```

### Provider-independent interaction

- **Observe:** send a bounded neighbourhood around the selected object, relevant overrides, current blockers and allowed operation descriptions. Use deterministic IDs, typed directional edges and compact text or JSON. Reserve space for the conversation and answer. If truncated, say so and offer labelled expansion by ID and relation. Never infer absence from a partial graph. Separate untrusted project text from instructions. A mode change must not leak earlier privileged context to another principal, provider or unauthorised scope.
- **Explain:** native tool-capable models can request `inspect` and `expand`. A text-only model receives the same facts as labelled lines (`Relay → uses → Local agent → inherits → Review`); the coordinator handles expansion and validates cited IDs. UI shows “Based on” with selectable records, including a no-model Inspect path. Do not claim an effective model if the backend decides dynamically.
- **Propose:** normalise native calls or constrained text responses into a typed intent with operation, target, expected revision and arguments. Example: `{"operation":"set_priority","target":"task:replay","expected_revision":"7","args":{"priority":"high"}}` in Project mode when offered. No arbitrary graph writes, shell snippets or configuration rewrites. Invalid, ambiguous or unsupported output stays explanatory; provide a structured picker for models that cannot reliably produce intents.
- **Preview and apply:** UI and model use the same server preview API. Compare target, before/after, affected objects, blockers, effective time and revision. Recheck capabilities at commit. Bind idempotency to principal + operation + target + expected revision with a documented lifetime. A model cannot approve its own proposal. Stale state invalidates preview.
- **Reconcile:** lifecycle is prepared → independent approval if needed → committed → reconciled, or explicit partial/failure/reconciliation-required states. Read the authoritative store, not proposal or cache. Distinguish accepted from effective. Partial/mismatched state blocks retry and routes to its owning subsystem. Receipt includes operation ID, actor, old/result revision, actual state and observed time. Reversal is a new reviewed operation.

### Worked scenarios

```text
Auto → Ozagia management · Relay / Model routing
You     Why is Review selected? Use Fast for Relay instead.
Ozagia  Relay inherits Review from the local agent.
        No per-project override is available on this host.
        I can prepare a catalog, but it will not switch the agent.
        [Inspect path] [Prepare catalog] [Keep current]

Auto → Project management · Relay / Replay one failure
You     Make the replay check high priority.
Preview Priority: Normal → High     Task revision 7
        Still blocked by staging permission. No execution.
        [Change priority] [Cancel]
Receipt Priority updated · revision 8 · still blocked

Agentic · Relay / Run 42
You     Run the replay now.
Ozagia  Staging permission is still pending.
        [Inspect decision] [View local checks]
```

## Responsiveness and delivery gates

OMP is the qualitative reference; these are proposed Ozagia budgets, not measurements of OMP. With a stub service and a warmed 80 × 24 local PTY, record input-to-visible-frame timestamps for at least 100 samples per action. Target p95 ≤50 ms for typing, prefix filtering and mode labels; ≤100 ms for cached panel changes; ≤200 ms from received worker event to visible summary. Measure model/network delay separately. Never block input on graph construction, model calls, disk reads or layout discovery. Paint cached data with freshness, coalesce progress by worker, discard obsolete responses by session/scope generation and retain all decisions and terminal outcomes. Keep the editor usable during a simulated two-second graph delay.

1. **Mode contract:** settle canonical labels, routing precedence, conflicting focus and stable-work rules before key handling.
2. **Read-only graph:** validate schema, provenance, auth-before-cache, redaction and model/text parity with fixtures. Serve one projection to model and UI.
3. **One operation:** choose a journal-backed operation after confirming its authoritative preview/commit API. Test parity, partial apply and read-back before any configuration write.
4. **Usability gate:** start blind tasks in each mode. Pass requires identifying target/effect before approval, zero wrong-scope commits, ambiguity always asking, and draft/review scope preserved. Test browser traversal and terminal back-tab. Record outcomes and simplify before adding modes.
