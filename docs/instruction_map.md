# Instruction maps

An instruction map is the structured form of a goal's brief: the goal, the
paths the work may touch, invariants, decisions with their owners, acceptance
criteria with the checks that verify them, commands that must pass, and open
questions. It is the second step of the instruction-IR plan
([`docs/plans/2026-12-11_instruction_ir.md`](plans/2026-12-11_instruction_ir.md)).
Measurements are in [`docs/results/`](results/).

Code: `src/ozagia/core/instruction_map.py` (schema, digest, rendering,
inheritance), `src/ozagia/core/instruction_store.py` (journal and content
store), `src/ozagia/instruction_cli.py` (the `ozagia instruction` command).

## Schema

Schema `ozagia.instruction_map.v0`. The schema and validator are the same ones
the eval harness uses (`ozagia.eval.instruction_ir` imports them from core).

- `goal`, `scope` (lists `write`, `read_only`, `forbidden`; repo-relative globs),
  `invariants`, `decisions` (`by`, `applies_to`), `acceptance` (`verified_by`),
  `checks` (`command`), `questions`, `rationale` (prose keyed by node id).
- An invariant may carry `derived_from`, the ID of the base rule it inherits.
- A decision may carry `conflicts_with`: the ids it resolves. It names decision
  ids, the ids of inherited base rules, or scope entries, depending on the
  finding it resolves (see [Checks before dispatch](#checks-before-dispatch)).
- Two validation modes. `strict` requires every acceptance criterion to name a
  check or test. `proposal` allows a criterion with no check, and
  `incomplete_acceptance` lists those. A proposal with such a gap cannot be
  confirmed.
- Text may not contain control characters or bidirectional overrides, and the
  canonical JSON may not exceed `MAX_MAP_BYTES` (16,384 bytes, equal to the
  console's mutation body limit).

## Digest

`digest(map)` is the SHA-256 of the canonical JSON: sorted keys, no spaces,
UTF-8 characters kept. Key order and whitespace do not change it. Any field
change does.

## Rendering

- `render_requirements(map)` returns `{"text", "omitted"}`. The text is the
  goal, then a numbered `Requirements:` list in map order: scope, invariants,
  decisions with their owner, acceptance criteria with their checks, the
  commands to run, and open questions. Rationale is intent only, so it is left
  out, and `omitted` lists the node IDs whose rationale was left out. The text
  is deterministic. This is the form measured best for models (see the I1
  results).
- `render_prose(map)` is a readable plain-text view for people, with rationale
  under each node.
- `inherit(map, base_rules)` adds each base rule as an invariant with
  `derived_from`. A map cannot drop an inherited invariant. Changing an
  inherited invariant's text needs a decision whose `applies_to` names it,
  otherwise `inherit` raises. No caller passes the repository's AGENTS.md rules
  yet.
- `brief_for_worker(map, worker_scope)` renders the requirements for one
  coordinator worker, with write paths that must be a subset of the map's.
  Nothing calls it yet (see the I2 report).

## Storage

A map belongs to a goal revision. Two events in the goal's outcomes journal
carry the state. Both are generic `event.appended` records, so the outcomes
schema is unchanged.

| kind | data | record actor |
|---|---|---|
| `instruction.map_set` | `revision_hash`, `digest`, `mode` (`proposal` or `confirmed`) | who set it |
| `instruction.map_confirmed` | `revision_hash`, `digest` | who confirmed it |

- **Fence.** Both writes pass `expected_revision_hash` to `append_event`, so a
  goal revised since the caller looked is refused (`stale_revision`).
- **Idempotency.** Each write takes an idempotency key. Setting a map that is
  already current, or confirming the confirmed map, records nothing new.
- **Confirmation** names the pending proposal's digest. Any other digest is
  refused (`instruction_not_pending`), and so is a map with an acceptance
  criterion that has no check (`incomplete_instruction_map`).
- **Which map is in effect.** The confirmed map of the current revision. A newer
  proposal is shown beside it and changes nothing for runs until it is
  confirmed.
- **Revisions.** A map applies to the revision it was set against. When the goal
  is revised, the map stops applying until a map is set or confirmed for the new
  revision. Runs for the revised goal then have no instruction map. This is a
  known risk, see the I2 report.

The map body is not in the journal. It is in the content store,
`<journal directory>/instruction_maps/<digest>.json`. The directory is created
with mode 0700 and each file is written atomically with mode 0600, through a
temporary file, fsync and rename. A read refuses a file that is not a regular
file, is over the size limit, or does not hash to its name. A symlink is
refused.

## Carry-forward

A revision with no map of its own takes the newest confirmed map of an earlier
revision of the same goal, as a proposal (`instruction.map_set`, mode
`proposal`, with `derived_from` naming the earlier revision and digest). It is
not in effect until confirmed. `record_carry_forward` journals it when the site
revises a goal. For a revision made elsewhere the state is computed, and
`confirm` journals it just before the confirmation, so one request takes the map
from the earlier revision to confirmed. Reading the state writes nothing.

`Status.carry` holds the offer: its digest, the source revision, whether it is
recorded, and `changes`, which says what the goal revision changed in the
outcome, criteria, project and interpretation.

## Runs

When a run names its goal (`intent_id` in the submit payload) and the goal has
a confirmed map, the bridge sends the person's message, a blank line, then
`render_requirements(map).text`. The request limit still applies to the whole
text (8,000 characters). A combined text that is too long is refused with
`instruction_too_long`, and the refusal's `details` give the rendered length,
the combined length and the limit. A request may then carry
`omit_instruction: true`, which sends the message alone. The preview reports the
state (`confirmed`, `carried`, `omitted` or `none`) and the digest.

A goal whose current revision has a carried map and no confirmed map sends the
message followed by a sentence that says no confirmed map applies and names the
previous map's digest. Its binding has no map digest.

The site's Runs page, reached from a goal's Overview, sends `intent_id`. The
Run lens's follow-up box does not: a run's goal can belong to another project,
and a run for such a goal would be refused, so the follow-up needs the run view
to say whether the goal is visible in this project first.

- The run's turn records `instruction_digest`.
- A request for an approver stores `instruction_digest` with the request, and the
  approver's decision digest covers it. The text an approver sees is the text
  that runs.
- The run binding gains an `instruction_digest` field when there is a map.
  Without a map the binding is the same as before, so old previews and approvals
  still match.
- A goal with a proposal only, or no map, sends the person's message unchanged.
  A goal with a carried map sends the note described above.
- A run for a goal whose confirmed map has a blocking finding is refused with
  `instruction_blocked`, and nothing is sent.

## Gate decisions

`gate_policy.decision_binding` takes an optional `instruction_digest`. The
console's gate binding and the automatic gate evaluator both pass the goal's
confirmed digest, so the two stay equal. Without a map the key is absent and the
digest is unchanged. A gate preview reports its instruction state, so an
approver sees when a decision binds to no map because only a carried map exists.

## Command line

```
ozagia instruction show --goal ID [--json]
ozagia instruction set --goal ID --file MAP.json [--proposal] [--revision-hash H]
ozagia instruction confirm --goal ID --digest D [--revision-hash H]
ozagia instruction render [--goal ID | --file MAP.json] [--json]
ozagia instruction validate --file MAP.json [--proposal] [--json]
ozagia instruction check (--file MAP.json | --goal ID) [--json]
```

`set` without `--proposal` confirms the map at once, since the owner's terminal
is the confirmation. `--revision-hash` defaults to the goal's current revision.
`check` with `--goal` checks the map waiting for confirmation, or the confirmed
map, or the carried map when neither is recorded. Exit codes: 0 done (warnings
allowed), 1 an invalid map or a blocking finding, 2 refused or unreadable.

## Console

The goal page's Overview shows an "Instruction map" panel, described in
[`console.md`](console.md#goal-instruction-map). The panel's data is
`status_for_state` plus `dispatch_check` on the shown map.

## Checks before dispatch

`instruction_map.dispatch_check(map, *, scope_root=None, inherited=None)`
returns findings `{code, severity, nodes, message}`. `severity` is `block` or
`warn`. `nodes` are node ids, or scope entries for a scope finding.

| Code | Severity | Fires when | Escape |
|---|---|---|---|
| `unverified_acceptance` | block | an acceptance criterion has no `verified_by` | none; add a check or test path (`validate` refuses it at confirmation anyway) |
| `unknown_check` | block | a `verified_by` entry is neither a check id nor a `tests/` path | none; name a declared check |
| `scope_conflict` | block | a write entry equals or glob-overlaps a forbidden entry; a forbidden entry matches every write entry; a write entry lies outside `scope_root` (checked only when given) | a decision whose `conflicts_with` names every node in the finding |
| `decision_conflict` | block | two decisions share an `applies_to` target and their texts have opposite polarity (see the lexicon); or, with `inherited`, an inherited invariant changes its base text with no decision that `applies_to` it | for two decisions: a decision whose `conflicts_with` names both; for an override: a decision whose `applies_to` names the invariant |
| `dropped_inheritance` | block | with `inherited`, a base rule has no invariant with that `derived_from` | a decision whose `conflicts_with` names the base rule id |
| `decision_conflict` | warn | without `inherited`, an inherited invariant has no decision that `applies_to` it | a decision that `applies_to` it, or pass `inherited` |
| `empty_goal` | warn | the goal text is blank, or there are no acceptance criteria | |
| `no_checks` | warn | there is no `checks` entry | |

Findings a decision resolves are not reported. The escape is the
`conflicts_with` edge from the SDK draft (`conflicts_with` records the
resolution of overlapping decisions). A resolving decision is not itself one of
the decisions it names.

Lexicon for decision polarity. A text has the **forbid** polarity when it has a
forbid phrase: `must not`, `must never`, `may not`, `not allowed`, `not
permitted`, `can't`, `cannot`, `do not`, `don't`, `never`, `forbidden`,
`forbid`, `forbids`, `prohibit`, `prohibits`, `disallow`, `disallows`, `refuse`,
`refuses`, `reject`, `rejects`. It has the **allow** polarity when, after the
forbid phrases are removed, it has an allow word: `allow`, `allows`, `allowed`,
`permit`, `permits`, `permitted`, `must`, `may`, `required`, `requires`. Text
with both polarities, or neither, has no polarity and is never a conflict. The
rule is whole-word and case-insensitive, and it is conservative on purpose: a
false block costs a person an override.

Globs are compared as strings with `fnmatch`, where `*` also matches `/`. Two
globs overlap when either one matches the other as a literal string. The
comparison can over-report for unusual globs, which is why each block has an
escape.

Confirmation (`confirm` and a confirmed `set`) refuses a map with a blocking
finding, before anything is journaled, and names the findings. A run with a
goal refuses a confirmed map with one (`instruction_blocked`). The coordinator's
`brief_for_worker` checks the map and the narrowed worker scope, and refuses a
blocking finding. The coordinator calls it for every worker of a goal with a confirmed
map (`2af9dc8`), and refuses the worker on a blocking finding or a write path
wider than the map's scope.

## Not yet

- No site or model path sets a map. Only the CLI does. Compiling prose into a
  proposal (I-track model work) is a later step.
- Inheritance is a library function. No caller applies the repository's rules.
- The coordinator records a worker's map digest on its worker record, not in
  the journal. Roadmap-review and project-plan workers get no map.
- Only the site's Runs page sends `intent_id`. The Run lens's follow-up box does
  not, until the run view reports whether the goal is visible in this project.
- Inherited rules are not applied to a live map by default: `dispatch_check`
  gets `inherited` only when a caller passes it.
