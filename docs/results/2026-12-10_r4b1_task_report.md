# R4b-1 task report: gate assurance on the web console

Branch `r4b1-gate-assurance`, worktree `.worktrees/r4b1`. Nothing committed.
No live model calls, no live agent drivers, and the outcomes package
(`src/ozagia/core/outcomes/**`) is unchanged.

## What was built

- **Policy store** (`src/ozagia/core/gate_policy.py`, new). Per-project policy
  v1 (`decision`, `evidence`, `gates`), the five levels, `required_level`, a
  hash-chained journal (`access/gate_policy.jsonl`), the reference copy
  (`access/gate_policy.json`), fail-closed reads with a stat-keyed cache,
  `change` and `repair`.
- **Re-authentication grants** (`src/ozagia/core/oidc.py`). A pending sign-in can
  carry a binding digest and the session that asked. On success the new
  session holds a single-use grant for that digest, valid 300 seconds. The
  sign-in must return the same `(iss, sub)` or nothing is granted.
- **Console** (`src/ozagia/console.py`). Policy enforcement for decisions and
  evidence on a signed-in console, previews, policy GET and change, and the
  re-auth start. The blanket `terminal_confirmation_unavailable` refusal is gone
  and each handler enforces the level instead. A local token console keeps the
  terminal phrase for every decision and evidence record.
- **CLI** (`src/ozagia/access_cli.py`). `ozagia access policy show|set|repair`.
- **Site** (`web/src`). Decision and evidence dialogs preview the level and
  binding before confirming. A re-auth-level request is parked in sessionStorage,
  the person signs in again, and the goal page reopens the dialog. A gate policy
  section on the project page lets owners change the policy.
- **Tests**: `tests/test_gate_policy.py` (new), `tests/test_console_oidc.py`
  (extended), `web/tests/assurance.test.ts` (new), `web/e2e/signin.spec.ts`
  (two tests added).
- **Docs**: `docs/console.md` (gate assurance section, endpoints, CLI, tests).
  `src/ozagia/core/capabilities.py`: `cap:outcomes.access_registry` now names
  the policy command, its implementation and its test file. No new capability
  entry was needed.
- **Build**: `src/ozagia/console_web/` rebuilt.

Files changed (tracked): `docs/console.md`, `src/ozagia/access_cli.py`,
`src/ozagia/console.py`, `src/ozagia/core/capabilities.py`,
`src/ozagia/core/oidc.py`, `tests/test_console_oidc.py`,
`web/e2e/serve_oidc_fixture.py`, `web/e2e/signin.spec.ts`,
`web/src/components/OperationDialog.svelte`,
`web/src/components/ops/EvidenceAndGates.svelte`, `web/src/lib/types.ts`,
`web/src/routes/Goal.svelte`, `web/src/routes/Project.svelte`, and the rebuilt
`src/ozagia/console_web/` (`index.html` and two assets replaced).

New files: `src/ozagia/core/gate_policy.py`, `tests/test_gate_policy.py`,
`web/src/components/ops/GatePolicy.svelte`, `web/src/lib/assurance.ts`,
`web/tests/assurance.test.ts`.

## Acceptance against the design

| Design point | Where | Evidence |
| --- | --- | --- |
| Levels ordered weakest to strictest; overrides no looser than the decision | `gate_policy.py` `LEVELS`, `normalize_policy` | `test_invalid_policies_are_refused`, `test_a_gate_override_may_equal_but_not_loosen_the_decision_level` |
| Journal append-only, hash-chained, mode 0600/0700, O_NOFOLLOW, fsync | `_append`, `_read`, `_write_reference` | `test_changes_are_chained_versioned_and_mirrored_in_the_reference`, `test_files_are_private`, `test_a_symlinked_journal_is_refused` |
| Reference copy must match journal; mismatch or broken chain fails closed | `_verify_reference`, `_verify_journal` | tamper tests in `test_gate_policy.py` (edited line, removed line, partial line, edited reference, missing reference, missing journal) |
| `repair` rebuilds from a valid chain, refuses a broken one | `repair` | `test_repair_*` |
| `required_level` is the strictest old or new value touched, gate overrides compared by effective level | `required_level` | parametrised `test_required_level_is_the_strictest_value_the_change_touches` |
| `change` refuses weaker assurance | `change` raises `AssuranceTooWeak` | `test_a_change_needs_assurance_at_least_the_required_level` |
| Confirm accepted; stale digest or policy version gives 409 `stale_assurance` | `_record_project_decision`, `_record_project_evidence` | `test_confirm_records_...`, `test_a_stale_binding_...`, `test_a_policy_change_between_view_and_submit_...`, `test_evidence_with_a_changed_claim_is_stale` |
| Re-auth: `max_age=0` sign-in, same principal, single use, 5 minutes | `oidc.begin(reauth=)`, `complete`, `_fresh_grant`; `_start_reauth` | `test_reauthenticate_needs_a_fresh_sign_in_and_a_single_use_grant`, `test_a_reauthentication_grant_expires`, `test_a_grant_is_bound_to_its_decision`, `test_the_re_authentication_must_be_the_same_principal` |
| Retry with the same key needs no second grant | status equal to decision; idempotency key already journaled | `test_retrying_the_same_request_is_idempotent`, `test_evidence_at_reauthenticate_uses_a_grant_and_retries_without_one` |
| Terminal, automatic and physical refused with the named codes | `_level_allowed`, `_LEVEL_REFUSALS` | `test_levels_a_signed_in_console_cannot_record_are_refused` (three cases), evidence refusal test |
| Policy integrity error gives 503 `gate_policy_unavailable` | `_gate_policy_for` | `test_a_broken_policy_journal_pauses_decisions_with_503` |
| Level never taken from the client | request field sets are exact | `test_the_assurance_view_needs_the_approver_role_and_levels_come_from_policy_only` |
| Audit carries level, assurance policy version, binding digest | `_audit(extra=)`, `_note_assurance` | `test_confirm_records_the_decision_as_the_principal_and_audits_the_assurance`, `test_policy_changes_follow_the_strictest_level_they_touch` |
| Changing policy needs owner; a level it needs is shown first | `_gate_policy_preview`, `_gate_policy_change` | `test_policy_is_visible_to_viewers_and_editable_only_by_owners`, `test_raising_the_decision_level_needs_a_fresh_sign_in`, `test_a_policy_change_to_a_stored_level_is_refused_on_the_site` |
| Token console unchanged for decisions and evidence (terminal phrase) | token branches in both handlers | existing `tests/test_console.py` and `tests/test_console_project_workflow.py` pass unchanged; `test_a_local_token_console_keeps_its_terminal_and_refuses_site_policy_changes` |
| Site: confirm, re-auth parked and resumed, refusal shown and disabled | `EvidenceAndGates.svelte`, `GatePolicy.svelte`, `Goal.svelte`, `assurance.ts` | `signin.spec.ts`: confirm decision end to end; policy visible to owner and viewer |

## Endpoints

All GET endpoints need the same sign-in as other reads. All POST endpoints
need the session CSRF header and the public origin, and they are refused when
writes are off.

| Endpoint | Role | Reply |
| --- | --- | --- |
| `GET /api/gate/assurance?project_id&intent_id&gate_id&decision` | approver | 200 `ozagia.console.gate_assurance.v1`: `level`, `available`, `reason`, `reauth_ready`, `assurance_policy_version`, `binding`, `binding_digest`, `gate_status` |
| `POST /api/evidence/assurance` (the record body; the key is ignored) | contributor | 200 `ozagia.console.evidence_assurance.v1`, same shape. Not audited |
| `GET /api/gate/policy?project_id` | viewer | 200 `ozagia.console.gate_policy.v1`: `policy_version`, `policy`, `at`, `levels`, `editable` |
| `POST /api/gate/policy/preview` `{project_id, policy, expected_policy_version}` | owner | 200 `ozagia.console.gate_policy_preview.v1`: `required_level`, `available`, `reason`, `reauth_ready`, `binding_digest`. Not audited |
| `POST /api/gate/policy` `{project_id, policy, expected_policy_version, binding_digest?}` | owner | 201 `ozagia.console.gate_policy_result.v1`: `policy_version`, `policy`, `required_level` |
| `POST /api/assurance/reauth` `{binding_digest, return}` | any signed-in principal | 201 `ozagia.console.reauth_start.v1`: `login_url`, `grant_ttl_s`. Sets the sign-in binding cookie |
| `POST /api/decision/record` (signed-in: adds `assurance_policy_version`, `binding_digest`) | approver | 201 with `assurance_level`, `assurance_policy_version`, `binding_digest` |
| `POST /api/evidence/record` (signed-in: same two fields) | contributor | 201 with the same three fields |

Error codes on signed-in writes: `stale_assurance` (409), `stale_policy_version`
(409), `reauthentication_required` (403), `terminal_confirmation_unavailable`
(403), `assurance_unavailable` (403), `gate_policy_unavailable` (503),
`invalid_gate_policy` and `invalid_gate_policy_request` (400),
`invalid_reauth_request` (400), `signin_busy` (503), `policy_change_requires_cli`
(403, local console only).

## CLI

```text
ozagia access policy show [--project ID] [--json]
ozagia access policy set --project ID [--decision LEVEL] [--evidence LEVEL] \
    [--gate GATE=LEVEL ...] [--clear-gate GATE ...]
ozagia access policy repair
```

`set` prints the current and proposed policy and the required level, needs a
TTY on stdin and stderr, asks for `CHANGE POLICY <project>`, and records
`assurance: terminal` with `changed_by: local-tty-uid:<uid>`. It passes the
policy version it displayed as the expected version. Refusals exit 2. `repair`
exits 0 for both `repaired` and `unchanged`.

## Decisions where the brief was silent

1. **Two policy versions in the binding.** `gate_policy_version` is the gate's
   own `policy_version` string (for example `consultation-resolution.v1`).
   `assurance_policy_version` is the project's assurance policy version
   (`proj.vN`). Both are in the digest.
2. **Evidence preview is a POST.** The claim includes free text and up to 32
   references, which do not fit in a query string. It answers 200 and is not
   audited. Decisions use a GET because their inputs are short.
3. **Policy preview endpoint added.** The brief's `POST /api/gate/policy` needs
   the digest before the owner submits. `POST /api/gate/policy/preview` gives
   the level and the digest first.
4. **Approve and reject need the same level.** The level comes from the gate's
   project policy and does not depend on the decision value.
5. **Duplicate detection.** A decision is a retry when the gate is already
   decided with the same value. Evidence is a retry when its idempotency key is
   already in the journal. Retries skip the grant check, and a grant is spent
   only after a new (non-duplicate) record succeeds.
6. **Re-auth start.** Any signed-in principal may start it, not only those with
   a role. Holding a grant does not allow a write by itself: the decision still
   needs approver, and the grant is for one binding. The old session ends when
   the re-auth sign-in succeeds, and the grant lives on the new session in
   memory. A restart loses it, which fails safe.
7. **Token console on the new endpoints.** `GET /api/gate/assurance` and the
   evidence preview report level `terminal` and `available: true`, because the
   local decision goes through the terminal. A site policy change from a token
   console is refused with `policy_change_requires_cli`.
8. **Policy visibility.** Viewers get `policy_version`, the policy and `at`.
   `changed_by` (which contains the owner's subject) is left out of the viewer
   payload.
9. **Policy change rules.** An unchanged policy is refused. A change that
   alters no effective level needs `confirm`. A change consumes the re-auth
   grant it used. Setting decisions to `automatic` from the site is allowed at
   `confirm` assurance, because the strictest value touched is `confirm`. With
   decisions at `automatic`, every gate decision is refused until the decision
   level is raised again. Evidence is not affected.
10. **Status codes.** Previews answer 200. Other writes keep 201.
11. **Site wording.** The re-auth button reads "Sign in again to record
    decision", not "to approve", because a rejection goes through the same
    path. Its resumed label is "Signed in again — record decision".
12. **Parked request.** It sits in this tab's sessionStorage for up to 10
    minutes, one slot at a time. The console enforces the 5-minute grant.
13. **Policy section placement.** The project page shows the gate policy only
    when the project has an outcomes journal.
14. **Changes to the signed-in fixture.** `e2e-user` is now owner on `working`
    (was contributor). The fixture builds a real pending required gate with an
    applied edit, a validation and `create_gate`, because a non-required gate
    is not shown as pending. Only `working` is affected.

## Tests

| Command | Last lines |
| --- | --- |
| `.venv/bin/python -m pytest -q` (full suite, before the last two small edits) | `18 failed, 8774 passed, 60 skipped, 6 warnings in 954.73s` |
| `.venv/bin/python -m pytest -q tests/test_console_oidc.py tests/test_gate_policy.py tests/test_console.py tests/test_console_project_workflow.py tests/test_capabilities.py tests/test_outcomes_e2e.py` (after the last edits) | `176 passed in 8.00s` |
| `.venv/bin/ruff check src tests` | `All checks passed!` |
| `npm --prefix web run check` | `svelte-check found 0 errors and 0 warnings` |
| `npm --prefix web run test` | `Tests 100 passed (100)` (was 95) |
| `npm --prefix web run build` | `✓ built in 1.14s` |
| `npm --prefix web run verify-build` | `committed build matches a fresh build (5 files)` |
| `npm --prefix web run e2e` | `53 passed (41.1s)` (Firefox only; was 51) |

Counts: `tests/test_gate_policy.py` is new with 48 tests.
`tests/test_console_oidc.py` went from 42 collected to 66. `signin.spec.ts`
went from 6 to 8 tests.

The 18 full-suite failures:

- **15 in `tests/test_eval_resumption.py`.** They need
  `docs/results/intent_to_outcomes_stage3_v5_qwen4_exact_review_request_2026-12-05.md`,
  which is untracked and exists in the canonical checkout but not in this
  worktree. The same 15 fail on a clean `git archive HEAD` snapshot.
- **2 in `tests/test_repo_shape.py`.** They also fail on the clean HEAD
  snapshot. I did not find the root cause. Both assert on `REPO_SHAPE.md`.
- **1 in `tests/test_harness_opencode.py`** (sigint teardown). It passes 3 of 3
  runs alone and the whole file passes (82 passed). It is timing-sensitive
  under full-suite load. I did not change anything it touches.

I did not run the e2e Chromium project, which is opt-in.

## Not done, risky, or open

- **`REPO_SHAPE.md` is not updated.** `ozagia overview --out REPO_SHAPE.md`
  ran in the worktree. The output names the repository `r4b1` after the
  directory and drops the repo-map section, because this worktree has no tag
  cache. I restored the committed file. Regenerate it in the canonical checkout
  after these changes land.
- **Re-authentication has no browser test.** The e2e fake provider approves
  sign-in at once, so the flow is tested only with the pytest fake provider
  (`tests/test_console_oidc.py`).
- **Physical is refused, not built.** WebAuthn belongs to R4b-2. Stored
  `physical` levels make gates unrecordable, as designed.
- **Integrity failure stops every project.** A bad journal or reference copy
  refuses decisions, evidence and site policy changes for all projects until
  `ozagia access policy repair` runs. Repair refuses a broken chain, so a
  tampered journal needs a person to look at it.
- **Journal size bound.** The policy journal is capped at 8 MiB, which is
  about 15,000 changes at current line sizes. Further changes are refused.
- **Policy file location.** The journal and reference copy sit in `access/`,
  which the hosted deployment already mounts writable for the registry.
- **`_start_reauth` is open to any signed-in principal.** I left it that way
  (see decision 6). Restricting it to principals with a role is a one-line
  change if you want it.
- **One malformed request in the fixture log.** The OIDC fixture's HTTP server
  logged one `Bad request syntax` for a raw TCP connection in one of two runs.
  No test failed because of it. I did not trace the source.
- **Plan not updated.** `docs/plans/2026-12-10_web_console_redesign.md` still
  describes R4b as unbuilt. I did not change the plan.
- **Stream A contract.** The outcomes journal schema is unchanged. Each
  decision's assurance fields live in the access audit log only, as the design
  says, and a decision's actor is still `oidc:<sub>@<iss>`.

## Supervisor follow-up after review

The review (`2026-12-10_r4b1_review.md`) found two blocking problems, both fixed:

- `repair` rebuilt the reference copy from a journal that had lost its final
  lines, which rolled the policy back. It now refuses when the reference copy
  names a change the journal does not hold, and it reports each project's
  version before and after.
- A resumed re-auth decision sent the parked body, so a rationale edited after
  sign-in was not the one recorded. The site now always sends the current form
  with the preview's digest, for decisions, evidence and policy changes.

Also fixed from the review and the supervisor's own pass:

- A re-auth grant is taken in one locked step before the write, so concurrent
  requests cannot share it.
- Starting a re-auth needs a role on some project.
- A re-auth sign-in must report a later `auth_time` than the session that
  asked, so a provider that skips the prompt cannot produce a grant.
- Audit lines carry `duplicate` and `reauth_grant_used`.
- Parked requests belong to the principal and are cleared on sign-out.
- Parked evidence reopens its dialog after sign-in.
- Policy-store file errors answer 503 `gate_policy_unavailable`.
- `--clear-gate` on a gate with no override is an error.
- `docs/console.md` is corrected (the digest is optional at Confirm, re-auth
  needs a role). It now covers overrides keyed by gate ID, Automatic stored
  at Confirm, and the project-name check that `set` does not make.

Left open: a torn final journal line still needs a hand edit, and switching to
Automatic must be gated more strictly when R4b-3 adds the evaluator.
