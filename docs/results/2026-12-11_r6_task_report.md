# R6 task report: Investigate lens and Research section

Branch `r6-investigate`, worktree `.worktrees/r6`, base `bb2301a`. Nothing is
committed. No live model call, provider fetch or live agent driver ran. The
plan is [`docs/plans/2026-12-10_web_console_redesign.md`](../plans/2026-12-10_web_console_redesign.md)
(R6 checkpoint).

## Result

Every check passes on the final code. The full Python suite passed with 9,122
tests and 60 skipped. The two excluded files, `tests/test_eval_resumption.py`
and `tests/test_repo_shape.py`, were left out because they fail only in
worktrees. No SIGINT flake occurred.

One change falls outside the brief's file scope, and the brief should be
checked against it: `web/src/lib/api.ts` is shared client code. Its `parse()`
returned `null` for a successful reply it could not read. The inbox stored that
as ready data, and the page crashed when it read a count from it. The fix makes
an unreadable successful reply an `ApiError` with code `invalid_response`. This
was found by the new Playwright tests, and it is a one-function change with a
unit test (`web/tests/api.test.ts`).

## Files

New:

- `src/ozagia/core/research_index.py`: listing, bounded reads, stat-cached
  summaries and the open-contradiction rule.
- `src/ozagia/core/research_links.py`: link and unlink operations, and the
  replay of journal events into current links.
- `tests/test_research_index.py`, `tests/test_console_research.py`,
  `tests/test_console_research_oidc.py`, `tests/test_research_attention.py`.
- `web/src/lib/research.ts`, `web/src/lib/research.svelte.ts`.
- `web/src/components/ViewTabs.svelte`, `ResearchView.svelte`,
  `NodeInspector.svelte`, `InvestigationLinks.svelte`, `GoalInvestigate.svelte`.
- `web/src/routes/Investigation.svelte`.
- `web/tests/research.test.ts`, `web/tests/api.test.ts`.
- `web/e2e/research.spec.ts`, `web/e2e/serve_research_fixture.py`.
- `docs/results/2026-12-11_r6_task_report.md` (this file).

Changed:

- `src/ozagia/console.py`: five routes, `_goal_payload` investigations, the
  write roles and the POST paths, `investigation_id` in the audit line.
- `src/ozagia/core/research_ui.py`: `build_node_detail`, `ResearchNodeNotFound`.
- `src/ozagia/core/attention.py`: research conditions and the coverage list.
- `web/src/lib/routes.ts`, `web/src/lib/types.ts`, `web/src/App.svelte`,
  `web/src/routes/Goal.svelte` (lens tab, and the tabs now wrap at 320 px),
  `web/src/routes/Research.svelte` (rewritten, placeholder removed),
  `web/src/components/InboxItem.svelte`, `web/src/routes/Home.svelte` (footer
  copy said contradictions were not listed).
- `web/src/lib/api.ts`: the unreadable-reply fix described above.
- `web/e2e/playwright.config.ts`: one more fixture server and project.
- `docs/console.md`: endpoint rows. `docs/plans/...`: R6 checkpoint.
- `src/ozagia/console_web/`: rebuilt. The old asset names were removed and the
  new ones added. `verify-build` confirms a fresh build matches.

`REPO_SHAPE.md` was not regenerated, as instructed. It does not list the two
new core modules.

## Endpoints

All responses are read-only unless marked as a write. Every route refuses a
missing or insufficient role with `403 forbidden`, before it reveals whether the
project or investigation exists.

| Route | Role | Shape |
| --- | --- | --- |
| `GET /api/research/investigations[?project_id]` | viewer on each project listed | `{schema: "ozagia.console.research_investigations.v1", read_only, projects: [{project_id, project_name, role, can_link, links, investigations, truncated, limit, skipped, skipped_count}]}`. Each investigation has `investigation_id`, `question`, `mode`, `created_at`, `last_event_at`, `file_modified_ms`, `bytes`, `counts` (references, sources, claims, evidence, contradictions, open_contradictions, contradicted_claims) and `linked_goals` (`intent_id`, `title`). |
| `GET /api/research/view?project_id&investigation&view` | viewer | The `research_ui` envelope, unchanged (`schema_name: "ozagia.research_ui.view"`, `note`, `not_assessed`, `truth_assessed: false`), plus `project_id` and `project_name`. |
| `GET /api/research/node?project_id&investigation&node` | viewer | `research_ui` node envelope (`schema_name: "ozagia.research_ui.node"`): `node` (id, type, label, fields, truncated), `neighbours` (`edge_id`, `edge_type`, `direction` in/out, `node`), `neighbour_count`, `omitted`, `not_assessed`, `truth_assessed: false`. `404 research_node_not_found`. |
| `POST /api/research/link` | contributor | Body `{project_id, intent_id, investigation_id, expected_revision_hash, idempotency_key}`. Answers `201` with `{schema: "ozagia.console.research_link_result.v1", project_id, intent_id, investigation_id, linked, changed, duplicate, record_id}`. |
| `POST /api/research/unlink` | contributor | The same body and result. |
| `GET /api/goal` (extended) | viewer | Adds `investigations`: each with `investigation_id`, `question`, `mode`, `counts`, `available`, `reason`, `linked_at`, `linked_by`, `link_record_id`. |

Write errors: `400 invalid_research_link`; `403 csrf_failed`,
`cross_origin_write`, `remote_write_disabled` (the same checks as every write);
`404 goal_not_found`, `investigation_not_found`; `409 stale_revision`,
`investigation_not_linked`, `idempotency_conflict`, `investigation_unavailable`;
`503 journal_unavailable`.

`GET /api/research` (the classic console) is unchanged. In sign-in mode it
checks **system access**, not a per-project role. It had that check already,
and the new test `test_api_research_keeps_its_system_check_in_sign_in_mode`
pins it.

## Event kinds and why they are allowed

Linking writes `event.appended` records with `kind` `investigation.linked` or
`investigation.unlinked`, and data `{investigation_id, project_id}`.

They are allowed because `append_event` checks only the kind's format. It
calls `records.event_name`, whose pattern is `[a-z][a-z0-9_.-]{0,63}`. The
`EVENT_TYPES` list applies to the journal record type (`event.appended`), not
to the kind inside it. `state._apply_event_appended` validates the kind
against the same pattern and the data as canonical JSON, and ignores kinds it
does not know. The journal schema is unchanged, and
`src/ozagia/core/outcomes/**` is untouched.

Current links are never stored. They are the result of replaying the events:
a link adds the investigation, an unlink removes it, and a later link is a new
link. `tests/test_console_research.py` checks that the events replay this way.

## The contradiction rule

Implemented in `research_index.open_conditions`, in full:

- A `Contradiction` node with status `candidate` is open. A reviewer records
  `confirmed` or `dismissed` by amending the node's status. Either one closes
  the review. This follows `contradiction.contradiction_report`, which already
  treats those two statuses as resolved.
- A `Claim` with status `contradicted` is open until someone changes its
  status (for example to `superseded` or `supported_within_scope`). Its
  occurrence id uses the event that last set the status, so a claim that
  clears and becomes contradicted again is a new occurrence.
- Only recorded records count. Candidates that `find_contradictions` computes
  automatically do not, because no person recorded them.
- Scope: an investigation contributes conditions only while it is linked to a
  goal that is in the active list of its project. Each linked goal gets its
  own inbox item. Standalone investigations do not appear in Needs you.

An occurrence is `contradiction:<goal>:<investigation>:<node>:<event>`. It is
rank 4 (`RANK_RESEARCH`), never urgent, so it never raises a browser
notification. The inbox shows it under "Research contradiction", and "Review"
opens the goal's Investigate lens.

## Decisions where the brief was silent

- **Where investigations live.** Each registered project's own
  `state_path(root, "research")`, the same folder `ResearchGraph` writes to.
  A link must name an investigation in the goal's own project. An
  investigation from another repository is refused with `404`.
- **Goal visibility for links.** The same rule as `GET /api/goal`: a goal with
  links only to other projects is `404`. An unlinked goal in this journal is
  allowed.
- **Idempotency order.** A retry with the same key and the same request returns
  the recorded result first, before the revision fence. Otherwise a retried
  unlink would fail with "not linked". A different request that reuses a key is
  `409 idempotency_conflict`.
- **Linking what is already linked.** `201` with `changed: false` and no event.
  Unlinking what is not linked is `409 investigation_not_linked`.
- **Limits chosen.** 16 MiB per file and 500 per project were given. Also
  chosen: 100 neighbours per node (`NODE_EDGE_LIMIT`); 2,000 characters per
  field, 100 items per list in node detail; 200 conditions per investigation;
  50 linked investigations per goal in the payload; 50 links per goal and 200
  conditions per project in attention; 512 cached summaries; 20 skipped-file
  reports; 32 projects per listing (the existing registry cap); 200 palette
  entries. All are named constants.
- **Where the Investigate tab sits.** After History. The goal page has no Run
  tab; Run is a separate page.
- **Investigation URL.** `/r/PROJECT/INVESTIGATION/VIEW`, with the view always
  present (`library` when not given). A goal's investigation URL is
  `/p/PROJECT/g/GOAL/investigate/INVESTIGATION/VIEW`.
- **Node opening.** Any table cell whose key ends in `_id`, except `edge_id`,
  `investigation_id`, `project_id` and `intent_id`, opens the inspector. Edges
  reach contradictions and other nodes through the inspector's neighbours.
- **Unlink confirmation.** An inline confirm step, because a person may
  otherwise remove a link by a stray click. The link can be restored.
- **One request at a time.** The picker and the unlink hold a busy flag until
  the goal has been read again. A refused request also re-reads the goal, so a
  page that is behind the journal catches up.
- **Idempotency key for the picker.** One key per opened picker, and a fresh
  key per unlink click.
- **`/open` in the palette.** An entry per investigation, labelled
  `/open <question>`, so the palette's own fuzzy filter finds it.

## Tests

| Suite | Result |
| --- | --- |
| `tests/test_research_index.py` (new) | 17 passed |
| `tests/test_console_research.py` (new) | 29 passed |
| `tests/test_console_research_oidc.py` (new) | 7 passed |
| `tests/test_research_attention.py` (new) | 12 passed |
| Affected existing suites (console, attention, research UI, outcomes cache, contradictions) | 282 passed before the change; with the new files, 347 passed |
| Full Python suite (both excluded files left out) | 9,122 passed, 60 skipped |
| Vitest (`web/tests`) | 160 passed in 13 files (145 before: 12 in `research.test.ts`, 3 in `api.test.ts`) |
| Playwright, all projects | 77 passed; 7 new in `research.spec.ts` (firefox-research) |

Playwright covers: opening an investigation from Research with no ID typed;
the search; linking, then unlinking, from the goal's Investigate lens; claim →
source → evidence in the inspector, with Back; a contradiction in Needs you
that opens the lens; the axe checks on an investigation page in both themes;
and the palette opening an investigation by question.

Python tests cover: listing bounds, symlinks, legacy folder precedence and
caching; view and node endpoints with roles; link and unlink with idempotency,
the revision fence, a missing investigation, roles, CSRF, origin, read-only
consoles, audit and actor (signed-in tests); goal payload links; attention
conditions (appearance, clearing, stable ids, recurrence, snooze, visibility by
project, and no leakage across projects); and the `/api/research` system check
in sign-in mode.

## Commands and last lines

```
.venv/bin/python -m pytest -q --ignore=tests/test_eval_resumption.py --ignore=tests/test_repo_shape.py
  9122 passed, 60 skipped, 10 warnings in 926.37s (0:15:26)
.venv/bin/ruff check src tests
  All checks passed!
npm --prefix web run check
  svelte-check found 0 errors and 0 warnings
npm --prefix web run test
  Tests  160 passed (160)
npm --prefix web run build
  ✓ built in 1.66s
npm --prefix web run verify-build
  committed build matches a fresh build (5 files)
npm --prefix web run e2e
  77 passed (56.9s)
```

The Python run came after the last Python change. The web chain ran after the
last web change. Ruff and the research Python suites were rerun after that
(94 passed).

## Problems found while testing, and how they were fixed

- **Unreadable successful reply treated as data** (`web/src/lib/api.ts`). A
  response cut short during a navigation parsed as `null`, and the inbox stored
  it as ready. The next `count()` crashed. Fixed in `parse()`.
- **Double submit on unlink.** The confirm step could receive a second click
  while the first request was still on its way. The second request was refused
  with `409`, and the page showed "The link was not changed". Fixed: `busy`
  now stays set until the goal is read again.
- **Shared fixture state under `--repeat-each`.** Playwright runs repeats in
  parallel workers, and they share one fixture journal. The research spec now
  runs serially (`test.describe.configure({ mode: 'serial' })`) and the link
  test starts from an unlinked goal. Under `--workers 1`, 42 of 42 repeats pass.
- **Lens tabs overflowed at 320 px.** The fourth tab pushed the row 50 px
  wide. The tabs now wrap.
- **Home footer copy** said research contradictions were not listed. Fixed.

## Risks

- **Concurrent link writes.** The journal offers no precondition hook through
  `append_event`. Two requests that race can each append one event. Replay is
  set-based, so the state stays consistent, but the second request reports
  success. A stale unlink is ignored on replay.
- **Attention cost.** `attention.derive` now replays the links of every
  project's journal on each poll, which is one pass over the records. I did not
  measure this on a large journal.
- **Read cost.** A view request resolves the file and then parses it through
  `load_state`. Parsing a 16 MiB file takes time; the summary cache does not
  cover views.
- **Schema check.** `GET /api/research` keeps the system-only check. A signed-in
  project viewer still cannot reach it, which matches the classic console.
- **Coverage.** The browser tests run in token mode only. The sign-in path of
  the picker is covered by Python tests, not by a browser test.
- **Node neighbours.** A node with more than 100 edges shows the first 100,
  in edge-type and id order, and reports the rest as `omitted`.
- **Investigation views are not authored here.** The site reads investigations
  and links them; it cannot create or edit one.
- **Shared client code changed.** The `api.ts` change affects every request
  through `getJson`. It only changes behaviour for a successful reply that is not
  JSON, and the existing suites pass.

## Not done

- A signed-in browser test of the Research pages (Playwright runs token mode
  only).
- Creating or editing investigations from the site.
- Showing standalone investigations' contradictions in Needs you. They are
  visible on the Research list, and the choice is recorded above.
- Tracker drafts in attention (still not derived; the coverage list says so).
- The full accessibility review (R7).
- Regenerating `REPO_SHAPE.md`.
- Measuring attention and view cost on a real journal.

## Second pass: review fixes

This pass fixes the findings in [`2026-12-11_r6_review.md`](2026-12-11_r6_review.md).
Nothing is committed. No live model call, provider fetch or agent driver ran.
The main checkout was not touched. The review's probes are now regression tests.
Counts are for this pass, measured against the R6 numbers above.

### Blocking findings

| Finding | Fix | Tests |
| --- | --- | --- |
| 1. Research folders aliased across projects | `research_index.location(root, owner_root=...)` gives the owner its state directory (`OZAGIA_STATE_DIR`). Every other project uses `<root>/.ozagia/research`, as the console does for journals. The console, the goal payload, the listing, views, node detail, link checks and `attention.derive`/`inbox` all take this location. Attention takes `owner_root` from the console. | `test_research_index.py`: `test_only_the_owner_takes_the_state_directory_override`, `test_no_owner_means_no_override_for_any_project`, `test_a_relative_state_directory_is_not_taken_from_another_project`. `test_console_research.py`: `test_an_absolute_state_directory_belongs_to_the_owner_only`, `test_another_project_cannot_view_read_or_link_the_owners_investigation` (absolute override, two projects, probe 3). `test_research_attention.py`: `test_an_absolute_state_directory_does_not_put_the_owner_research_in_another_inbox`. |
| 2. Views and node detail read a different file than the one checked | One loader, `research_index.load(location, id)`, is used for every read: listing, summaries, views, node detail, link checks and attention. Each path component is opened with `O_NOFOLLOW` from its parent's descriptor, so a symlink in `.ozagia`, `research`, `var` or the file makes that folder or file unavailable. The file is opened once, `fstat`ed, read up to 16 MiB from that same descriptor, and stat'ed again after the read; a change in between is refused. The parsed state goes to `research_ui.build_research_view(state, ...)` and `build_node_detail(state, ...)`. The site routes no longer call `ResearchGraph.load`. | `test_research_index.py`: `test_a_symlinked_research_folder_falls_back_to_the_legacy_copy_only` (probe 1), `test_a_symlinked_parent_of_the_legacy_folder_is_not_read` (probe 2), `test_a_symlinked_state_directory_component_is_not_read`, `test_a_state_symlink_is_refused_even_when_a_legacy_copy_exists`, `test_symlinked_investigation_files_are_skipped`, `test_a_symlinked_research_folder_is_not_read`, `test_size_cap_refuses_large_files`. |
| 3. One malformed graph breaks the inbox, the goal and the listing | Any exception from parsing or validating a file becomes `invalid_graph` for that investigation (`_validated`). The listing lists it under `skipped`. Attention records it under the project's `research_unreadable`, and the goal payload shows `available: false, reason: invalid_graph`. A view or node request for it answers `409 invalid_graph`. | `test_research_index.py`: `test_a_malformed_graph_fails_closed_for_that_investigation_only` (`"nodes": [1]`), `test_unparseable_or_invalid_files_are_invalid_graph` (4 cases). `test_console_research.py`: `test_a_malformed_linked_graph_answers_200_on_goal_attention_and_the_listing` (`/api/goal`, `/api/attention` and the listing all answer 200), `test_a_malformed_investigation_cannot_be_newly_linked`. `test_research_attention.py`: `test_a_malformed_linked_graph_leaves_the_rest_of_the_inbox_working`. |
| 4. A dead link cannot be removed | Unlink never opens the investigation file. Link does: it must be readable and valid. | `test_console_research.py`: `test_a_link_can_be_removed_after_its_file_is_gone_or_damaged` (deleted file and damaged file). |

### Non-blocking findings

| Finding | Fix | Tests |
| --- | --- | --- |
| Absolute server paths reach viewers | Site payloads carry only project-relative provenance (`.ozagia/research/<id>.json`). The `root` key is gone, and a graph view's `snapshot.root` is null. I did not add absolute paths for system callers, because the site does not need them. The classic `/api/research` route is otherwise unchanged. | `test_provenance_carries_project_relative_paths_only`. |
| Parse cost on every request | Parsed graphs are cached by `(dev, ino, size, mtime_ns)`: at most 8 graphs and 64 MiB of file bytes, LRU. Summaries are cached by the same signature, up to 512. The cached state is shared, so `test_a_repeated_view_is_identical...` checks that every view leaves it unchanged. | `test_parsed_graphs_are_reused_until_the_file_changes`, `test_the_graph_cache_is_bounded`, `test_summaries_are_cached_by_file_signature`, `test_a_repeated_view_is_identical_because_the_cached_state_is_not_changed` (6 cases). |
| Idempotency keys shared across principals | A key belongs to the principal that first used it. The same principal and request returns the recorded result (`duplicate: true`). Any other use answers `409 idempotency_conflict`, before the revision fence. | `test_a_key_used_by_another_principal_never_reports_success` (probe 5), `test_an_idempotency_key_reused_by_another_signed_in_principal_is_refused`. |
| Refused attempts have no IDs in the audit; `duplicate` is not shown | The handler records `intent_id` and `investigation_id` from the raw request before the role check, so refusals name them. Each link or unlink audit line has `outcome`: `recorded`, `duplicate` (nothing changed) or `refused`, plus `changed`. | `test_console_research_oidc.py`: `test_a_repeated_request_is_audited_as_a_duplicate`, `test_a_refused_link_is_audited_with_its_intent_and_investigation`. |
| Link and unlink race | `OutcomeStore.append_event` has no precondition on link state, and link events do not change the revision hash, so the revision fence does not cover them. I chose the simpler option: check against a snapshot, append, read the journal again, and report the link state that is current. The reply has `linked` (that state), `changed`, and `superseded_by_concurrent`. Two racing links can each append an event; replay counts them as one link. `docs/console.md` says so. | `test_a_link_racing_an_unlink_reports_the_state_that_is_current`. |
| Read-only journal answers 500 | A journal the console cannot write answers `503 journal_read_only` (`EACCES`, `EPERM` or `EROFS`), audited as `refused`. Other OS errors answer `503 journal_unavailable`. The Link button stays visible: the console has no record of journal writability, so the error is the signal. | `test_a_read_only_journal_answers_503_and_names_the_problem` (skipped when run as root), `test_a_read_only_journal_is_audited_as_a_refusal`. |
| Contradiction IDs move when status is unchanged | The marker moves only when a status value changes. | `test_an_amendment_that_repeats_the_status_keeps_the_marker`, existing `test_unrelated_amendments_keep_the_same_marker`. |
| Contradictions dropped by the cap | The cap is per kind: up to 200 contradictions and 200 contradicted claims per investigation, and per project for the inbox. Contradictions are listed first. | `test_conditions_are_capped_per_kind_so_contradictions_survive`. |
| Front end: link and unlink | A new idempotency key for every attempt. Viewers see "You need the contributor role to link investigations" when the console accepts writes (`console_writes` on the goal payload). An unreadable reply says the change "may have been recorded". The Research list and palette reload after every change. A superseded reply names the concurrent change. | `test_a_viewer_on_a_writable_console_is_told_the_role_is_missing`; `web/tests/research.test.ts`: 5 new `link and unlink messages` tests. Fresh keys are in the code, not unit-tested. |
| Project list cut at 32 without saying so | `projects_truncated` and `projects_limit` on the listing, and a note on the Research page. | `test_the_listing_says_when_the_project_list_is_truncated`. |
| Public read-only mode | Public mode already holds viewer on every registered project, and `/api/goal` uses the same grant. Research therefore follows the same grants and is not restricted further. This is a scope decision for the owner to confirm. | `test_public_mode_sees_the_same_projects_as_its_goals`. `docs/console.md` documents it. |

### Behaviour changes to know about

- Attention sources may carry `research_unreadable`. Goal and link replies may carry `superseded_by_concurrent`, and the listing `projects_truncated`/`projects_limit`. Goal payloads carry `console_writes`.
- An unlink of an investigation that is missing or damaged now succeeds. It used to answer 404 or 409.
- `derive` and `inbox` take `owner_root`. `tests/test_attention.py` has two stubs widened to accept it (`**_`).
- `set_link` takes a `research_index.Location` in place of a project root.
- The classic `/api/research` route still calls `load_state`, which uses `ResearchGraph.load`. It is system-only in sign-in mode and serves the owner's root, so it is outside the site routes this pass covered.

### Checks

Python, run with the canonical venv in this worktree:

```
.venv/bin/python -m pytest -q --ignore=tests/test_eval_resumption.py --ignore=tests/test_repo_shape.py
  9161 passed, 1 failed, 60 skipped, 10 warnings in 991.04s (0:16:31)
  failed: tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down (the known SIGINT flake)
.venv/bin/python -m pytest -q tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down
  1 passed in 1.14s
.venv/bin/ruff check src tests
  All checks passed!
```

The two excluded files were left out, as the brief asked. They fail only in worktrees.

Web:

```
npm --prefix web run check
  svelte-check found 0 errors and 0 warnings
npm --prefix web run test
  Tests  165 passed (165)
npm --prefix web run build
  ✓ built in 1.55s
npm --prefix web run verify-build
  committed build matches a fresh build (5 files)
npm --prefix web run e2e
  77 passed (55.2s)
```

### Test counts

| Suite | R6 | This pass |
| --- | --- | --- |
| `tests/test_research_index.py` | 17 | 32 |
| `tests/test_console_research.py` | 29 | 48 |
| `tests/test_console_research_oidc.py` | 7 | 11 |
| `tests/test_research_attention.py` | 12 | 14 |
| `tests/test_research_ui.py` (unchanged) | 21 | 21 |
| `tests/test_attention.py` (stub signatures only) | 21 | 21 |
| Full Python suite (both excluded files left out) | 9,122 passed, 60 skipped | 9,161 passed, 60 skipped; the SIGINT flake passed alone |
| Vitest (`web/tests`) | 160 | 165 |
| Playwright | 77 | 77 |

### Measured on a large graph

A synthetic 9.5 MB graph (15,000 claims, 15,000 amendments) from the review's `bench.py`, run against this pass's code:

- First load: 6.7 s. Validation (`ResearchGraph._validate`) is the cost, and this pass did not change it.
- Repeated load, summary, view or node detail from the cache: under 0.1 ms.
- Library view and node detail on the cached state: 0.03 s and 0.02 s.

### Not done

- `Investigation.svelte` still loads the whole project listing to show one investigation's header. The brief did not list it, so I left it.
- The first parse of a large graph is still about 6.7 s. Making validation faster is outside this pass.
- No test forces a file swap between the checks. The descriptor and stat-after-read checks are in the code, but no test runs the race.
- No signed-in browser test of the Research pages (a gap from R6).
- `REPO_SHAPE.md` was not regenerated, as instructed.
