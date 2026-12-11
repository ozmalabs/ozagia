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

## Runs

When a run names its goal (`intent_id` in the submit payload) and the goal has
a confirmed map, the bridge sends the person's message, a blank line, then
`render_requirements(map).text`. The request limit still applies to the whole
text (8,000 characters); a combined text that is too long is refused with
`instruction_too_long`.

- The run's turn records `instruction_digest`.
- A request for an approver stores `instruction_digest` with the request, and the
  approver's decision digest covers it. The text an approver sees is the text
  that runs.
- The run binding gains an `instruction_digest` field when there is a map.
  Without a map the binding is the same as before, so old previews and approvals
  still match.
- A goal with a proposal only, or no map, sends the person's message unchanged.

The site's run form does not send `intent_id` yet, so only callers of the bridge
or of the submit route pass it.

## Gate decisions

`gate_policy.decision_binding` takes an optional `instruction_digest`. The
console's gate binding and the automatic gate evaluator both pass the goal's
confirmed digest, so the two stay equal. Without a map the key is absent and the
digest is unchanged.

## Command line

```
ozagia instruction show --goal ID [--json]
ozagia instruction set --goal ID --file MAP.json [--proposal] [--revision-hash H]
ozagia instruction confirm --goal ID --digest D [--revision-hash H]
ozagia instruction render [--goal ID | --file MAP.json] [--json]
ozagia instruction validate --file MAP.json [--proposal] [--json]
```

`set` without `--proposal` confirms the map at once, since the owner's terminal
is the confirmation. `--revision-hash` defaults to the goal's current revision.
Exit codes: 0 done, 1 an invalid map, 2 refused or unreadable.

## Console

The goal page's Overview shows an "Instruction map" panel. It shows the map as
`render_prose`, whether it is a proposal or confirmed, who recorded it, and its
digest. A contributor confirms a pending proposal with **Confirm this map**.
Confirmation goes to `POST /api/instruction/confirm` with `project_id`,
`intent_id`, `digest`, `expected_revision_hash` and `idempotency_key`. The route
needs the contributor role, the same-origin and CSRF checks, the remote-write
flag, and it is audited. The audit line carries the goal ID, the digest and the
outcome (`recorded` or `duplicate`).

## Not yet

- No site or model path sets a map. Only the CLI does. Compiling prose into a
  proposal (I-track model work) is a later step.
- The coordinator does not render worker briefs from maps. Its briefs are in
  files another session has changed; see the I2 report for the change needed.
- Inheritance is a library function. No caller applies the repository's rules.
- Revising a goal drops its map from runs until a new one is set.
- No check is run on a map before dispatch (scope enforcement and decision
  conflicts are I3).
