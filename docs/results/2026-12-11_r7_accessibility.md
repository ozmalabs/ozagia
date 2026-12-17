# R7: accessibility review of the Ozagia web console (2026-12-11)

This is the automated part of the R7 accessibility review, plus the fixes it
led to. The screen reader pass is still to be done by a person; see the
checklist at the end. The work is on branch `r7-acceptance`, in the worktree
`.worktrees/r7`. Nothing is committed.

## Method

- **Automated checks.** `web/e2e/a11y.spec.ts` runs axe-core 4.11.0 through
  `@axe-core/playwright`, with the tags `wcag2a`, `wcag2aa`, `wcag21aa`,
  `wcag22aa` and `best-practice`. The spec has 179 tests in six Firefox
  projects. Each project starts its own fixture server, so the matrix shares
  no state with the mutating suites.
- **Themes.** Every state runs in dark (the default) and in light, through the
  same `ozagia.theme` setting a person would choose.
- **Modes.** Token mode uses `serve_fixture.py`, `serve_run_fixture.py` and
  `serve_research_fixture.py`. Signed-in mode uses `serve_oidc_fixture.py`,
  `serve_signed_run_fixture.py` (as an approver with one pending request from
  another contributor) and `serve_oidc_fixture.py --no-grants` (a person with
  no project access). The fake identity provider approves sign-ins.
- **Narrow screens.** Four states run again at 375 CSS px, where the rail is a
  menu sheet. Every route is checked at 320 CSS px for horizontal scrolling.
- **Keyboard.** Keys are real presses in Firefox. The Tab checker marks every
  visible control, presses Tab through the whole page, and checks that each
  control is reached, that focus shows a ring or outline, and that focus does
  not get stuck. Dialogs are checked for focus trap, Escape and focus return.
- **Forced colours and reduced motion.** Playwright's `emulateMedia` sets
  `forcedColors: 'active'` and `reducedMotion: 'reduce'`. This is a media
  query emulation, not a Windows High Contrast session.
- **Contrast.** `web/tests/tokens.test.ts` computes WCAG relative luminance
  from `web/src/lib/tokens.css` for the four attention levels, state icons,
  control edges and focus rings, in both themes.
- **Limits of the harness.** Dialogs are opened and then cancelled, so no
  journal write happens in the matrix. Run tests start runs only on the
  dedicated run fixture. The fixtures are disposable and hold no real data.

## Matrix results

Every row passed in both dark and light, with no axe violation and no page
error or CSP message, unless the row says otherwise. Rows marked narrow also
passed at 375 px. Every route also passed the 320 px overflow check.

### Token mode (`@token`, `serve_fixture.py`)

| State | Route | Dark | Light | Narrow |
|---|---|---|---|---|
| Needs you | `/` | pass | pass | pass |
| Needs you, Later menu open | `/` | pass | pass | |
| Projects | `/projects` | pass | pass | |
| Project | `/p/fixture` | pass | pass | |
| Edit project dialog | `/p/fixture` | pass | pass | |
| Archive dialog | `/p/fixture` | pass | pass | |
| Add a project dialog | `/projects` | pass | pass | |
| Goal, Overview | `/p/fixture/g/intent-e2e` | pass | pass | |
| Goal, Plan | `/p/fixture/g/intent-e2e-running/plan` | pass | pass | |
| Goal, Plan with no work | `/p/fixture/g/intent-e2e-loose/plan` | pass | pass | |
| Goal, History | `/p/fixture/g/intent-e2e/history` | pass | pass | |
| Goal, Investigate with none linked | `/p/fixture/g/intent-e2e/investigate` | pass | pass | |
| Journal record inspector | `/p/fixture/g/intent-e2e/history` | pass | pass | |
| Provenance inspector | `/p/fixture/g/intent-e2e/plan` | pass | pass | |
| Goal actions open | `/p/fixture/g/intent-e2e` | pass | pass | |
| Record evidence dialog | `/p/fixture/g/intent-e2e` | pass | pass | |
| Request approval dialog | `/p/fixture/g/intent-e2e` | pass | pass | |
| Revise goal dialog | `/p/fixture/g/intent-e2e-running` | pass | pass | |
| Add work dialog | `/p/fixture/g/intent-e2e-running/plan` | pass | pass | |
| Add work, reviewed | `/p/fixture/g/intent-e2e-running/plan` | pass | pass | |
| Start work dialog | `/p/fixture/g/intent-e2e/plan` | pass | pass | |
| Finish the attempt dialog | `/p/fixture/g/intent-e2e-running/plan` | pass | pass | |
| Link to this project dialog | `/p/fixture/g/intent-e2e-loose` | pass | pass | |
| Save as a goal (composer review) | `/p/fixture` | pass | pass | |
| Save as a goal, duplicate criteria error | `/p/fixture` | pass | pass | |
| Command palette | `/p/fixture/g/intent-e2e` | pass | pass | |
| Command palette, no matches | `/` | pass | pass | |
| Runs without an agent service (empty state) | `/runs` | pass | pass | |
| System | `/system` | pass | pass | |
| System components | `/system/components` | pass | pass | |
| Unknown page (not found) | `/no/such/page` | pass | pass | |
| Unknown project | `/p/nosuch` | pass | pass | |
| Unknown goal | `/p/fixture/g/nosuch` | pass | pass | |
| Needs you, narrow (375 px) | `/` | pass | pass | pass |
| Menu sheet open, narrow (375 px) | `/` | pass | pass | pass |
| Goal Plan, narrow (375 px) | `/p/fixture/g/intent-e2e-running/plan` | pass | pass | pass |
| Command palette, narrow (375 px) | `/` | pass | pass | pass |

### Run lens (`@run`, `serve_run_fixture.py`)

| State | Route | Dark | Light |
|---|---|---|---|
| Runs, none yet (start form) | `/runs` | pass | pass |
| Run not found (error state) | `/runs/<id>` | pass | pass |

The run page after a finished run, and the worklog tabs, are covered by the
keyboard tests below. Those tests start a run, so they run in their own project.

### Research (`@research`, `serve_research_fixture.py`)

| State | Route | Dark | Light |
|---|---|---|---|
| Research | `/research` | pass | pass |
| Research, no match (empty state) | `/research` | pass | pass |
| Investigation, library | `/r/fixture/research-x/library` | pass | pass |
| Investigation, fetch | `/r/fixture/research-x/fetch` | pass | pass |
| Investigation, screening | `/r/fixture/research-x/screening` | pass | pass |
| Investigation, evidence | `/r/fixture/research-x/evidence` | pass | pass |
| Investigation, consensus | `/r/fixture/research-x/consensus` | pass | pass |
| Investigation, citation | `/r/fixture/research-x/citation` | pass | pass |
| Standalone investigation | `/r/fixture/research-solo/library` | pass | pass |
| Unknown investigation (error state) | `/r/fixture/research-nosuch/library` | pass | pass |
| Research record inspector | `/r/fixture/research-x/evidence` | pass | pass |
| Link an investigation dialog | `/p/fixture/g/intent-r6/investigate` | pass | pass |

### Signed in (`@signed`, `serve_oidc_fixture.py`)

| State | Route | Dark | Light |
|---|---|---|---|
| Needs you, signed in (with an Act row) | `/` | pass | pass |
| Projects | `/projects` | pass | pass |
| Project with gate assurance | `/p/working` | pass | pass |
| Gate policy editor | `/p/working` | pass | pass |
| Gate policy editor, reviewed change | `/p/working` | pass | pass |
| Goal, Overview (owner) | `/p/working/g/goal-working` | pass | pass |
| Goal, Plan (owner) | `/p/working/g/goal-working/plan` | pass | pass |
| Add work (owner) | `/p/working/g/goal-working/plan` | pass | pass |
| Decision dialog | `/p/working/g/goal-deciding` | pass | pass |
| Decision, reviewed | `/p/working/g/goal-deciding` | pass | pass |
| Physical decision, no security key | `/p/working/g/goal-physical` | pass | pass |
| Automatic gate preview | `/p/policy/g/goal-auto-pending` | pass | pass |
| Plan as a viewer | `/p/viewing/g/goal-viewing/plan` | pass | pass |
| Security keys (empty state) | `/account` | pass | pass |
| Sign-in failed page (server-rendered) | `/auth/callback?state=…` | pass | pass |
| Save as a goal, signed in | `/p/working` | pass | pass |
| Account menu open | `/p/working` | pass | pass |

The sign-in failed page is served by the console without the site stylesheet
or theme script. It has no theme attribute, so the check only confirms axe
passes with the browser's own colours. It has no dark or light styling.

### Approver (`@approver`, `serve_signed_run_fixture.py --runs-preset team --role approver --seed-request`)

| State | Route | Dark | Light |
|---|---|---|---|
| Runs: start form and one request to decide | `/runs` | pass | pass |

### No project access (`@noaccess`, `serve_oidc_fixture.py --no-grants`)

| State | Route | Dark | Light |
|---|---|---|---|
| No project access yet (empty state) | `/` | pass | pass |
| Projects, no access | `/projects` | pass | pass |
| Project without access | `/p/working` | pass | pass |

### Keyboard, focus, live regions and motion

All of these passed on the final code.

| Check | Where it runs |
|---|---|
| Tab reaches every visible control with a focus ring, and focus never sticks | Needs you, Project, a Plan lens, a run, an investigation view, a decision |
| Skip link is first, shows on focus, and moves focus into the page | `/` |
| Add work, Record evidence, Revise goal, Start work, Link to this project and Edit project keep focus inside, close on Escape and return focus | Token |
| Goal actions dialogs return focus to the Goal actions summary | Token (Record evidence, Revise goal) |
| Composer review closes on Escape and returns focus to the composer | Token |
| Command palette opens with Ctrl+K and `/`, moves with arrows, closes on Escape and returns focus | Token |
| Palette field shows a focus ring | Token |
| Inspector takes focus, is named, and closes on Escape with focus returned | Token |
| Narrow menu sheet keeps focus, closes on Escape and returns focus to Menu | Token |
| A returning inbox item is announced in the polite live region without taking focus | Token |
| Run worklog tabs: Left, Right, Home and End, with wrap; the messages are a named log | Run |
| Run status is a polite live region, and focus stays on the control in use | Run |
| Research tables have scoped column headers on all six views | Research |
| Research record inspector is a named complementary region | Research |
| Each Approve, Reject and Cancel request control names its request | Approver |
| Reduced motion: preference matched, no running animation, no duration over 0.01 ms | Token |
| Forced colours: focus outline, rail current item, palette selection, text labels on every chip | Token |
| Forced colours: an Act row keeps a border | Signed |
| Landmarks: one banner, one main, named site navigation, named composer; one h1 | Token |
| Field errors are linked to their field with `aria-describedby` and `aria-invalid` | Token (Add work, duplicate criterion) |
| Every page has a title that names it, with the unread count in front | Token |

## Issues found, fixes and guarding tests

Each issue was found by the matrix or a scripted check, and fixed in
`web/src`. The rebuilt bundle is in `src/ozagia/console_web/`.

1. **Composer outside every landmark.** axe reported `region` on every page
   with the composer. Fix: the composer form is named "Composer"
   (`components/Composer.svelte`). Guards: every token-mode state, and
   `@token semantics`.
2. **Invalid listbox content in the palette.** The "no matches" row was a
   child of the listbox, and axe reported `aria-required-children` (critical).
   Fix: the empty result is a status line outside the listbox, and the
   listbox holds options only (`components/Palette.svelte`). Guard: the
   "Command palette, no matches" state in both themes.
3. **No focus ring on the palette field.** `input:focus-visible` removed the
   ring and nothing replaced it (WCAG 2.4.7). Fix: the field shows the ring
   when focus is within it (`components/Palette.svelte`). Guard:
   `@token command palette`.
4. **Focus ring lost in forced colours.** Forced colours remove `box-shadow`,
   and the site's focus ring is a box-shadow, so focus could not be seen. Fix:
   an outline on `:focus-visible` in forced-colors mode (`lib/base.css`).
   Guard: `@token forced colours: focus, selection and state…`.
5. **Palette selection and current rail item lost in forced colours.** Both
   were shown by background and an inset bar, which forced colours remove.
   Fix: outlines in forced-colors mode (`components/Palette.svelte`,
   `components/Rail.svelte`). Guards: the forced-colours test and `@token
   forced colours: the selected palette option has an outline`.
6. **Act row lost its accent in forced colours.** The accent bar and tint are
   removed. The chip text still names the state, but the row lost its visible
   edge. Fix: a border in forced-colors mode (`components/Row.svelte`).
   Guard: `@signed forced colours: an Act row keeps a border`.
7. **Run worklog tabs had no arrow keys.** The tabs had roving `tabindex`, but
   only Tab and Enter worked. This was the gap recorded in the R5 task report.
   Fix: Left and Right move between tabs with wrap, Home and End go to the
   ends, and focus follows (`routes/Run.svelte`). Guard: `@run worklog tabs`.
8. **Run messages were not a log.** The Project worklog was a plain list.
   Fix: the messages sit in a `role="log"` region named "Project worklog"
   (`routes/Run.svelte`). Guard: `@run worklog tabs`.
9. **Field errors not linked to fields.** Seven operation forms showed a
   validation message that no field pointed to. Fix: `OperationDialog` takes a
   `problemField` prop. While the message shows, the named field gets
   `aria-describedby` (the message) and `aria-invalid="true"`. The forms pass
   the field for each message: Add work, Revise goal, Work actions, Evidence
   and gates, Gate policy, Project admin, and the goal review
   (`components/OperationDialog.svelte`, `components/GoalReview.svelte`,
   `components/ops/*.svelte`). Guards: `@token errors: a field-level problem…`
   and `@token errors: a duplicate success criterion…`.
10. **Focus lost after Goal actions dialogs.** Goal actions closes its menu when
    an item is chosen, so the item that opened the dialog was hidden when the
    dialog closed. Focus fell to the body. Fix: focus returns to the Goal
    actions summary after Record evidence, Request approval, Revise goal or
    Add work from that menu (`routes/Goal.svelte`). Guards: `@token dialog
    Record evidence` and `@token dialog Revise goal`.
11. **Run request buttons had identical names.** Approve, Reject and Cancel
    request repeated across the queue with no context. Fix: each name starts
    with its visible label and then names the request, for example "Approve:
    Sam Requester's request" (`routes/Runs.svelte`). A first attempt used
    visually hidden text, which broke an existing test that searches page text
    for the request. `aria-label` avoids that. Guard: `@approver requests`.
12. **Every page had the same title.** Only the home page set one. Fix:
    other pages are titled with their name, and the unread count stays in
    front (`App.svelte`). Home keeps "ozAGIa" so the existing shell tests still
    hold. Guard: `@token every page is titled with its name`.
13. **No reduced-motion guard.** The site has no animation today, so nothing
    was moving. A guard now sets animation and transition durations to near
    zero under the preference, so a later animation cannot ignore it
    (`lib/base.css`). Guard: `@token reduced motion`.

Two more changes support the tests and do not change the site:

- The Run page has a `tabindex="-1"` element that is deliberately out of the
  Tab order, so the Tab checker ignores those elements.
- The Tab checker uses `checkVisibility`, because layout rectangles still
  exist inside a closed disclosure in Firefox.

Checked and found correct, with no change needed: the skip link, heading
order, one h1 per page, scoped table headers, icon-only button names, the
inbox's polite announcement of returning items, the menu sheet, inspector
naming, palette shortcuts, no horizontal scrolling at 320 px, and the
no-access and empty states.

## Contrast

Computed by `web/tests/tokens.test.ts` from `src/lib/tokens.css`. The unit test
enforces each row; the table lists the ratios it found.

| Level or use | Pair | Needed | Dark | Light |
|---|---|---|---|---|
| Act text | `color-act` on bg, surface, raised, act surface | 4.5:1 | min 11.10 | min 5.48 |
| Act button label | `color-act-contrast` on `color-act` | 4.5:1 | 12.48 | 5.93 |
| Aware text | `color-text` on bg, surface, raised, act surface | 4.5:1 | min 13.55 | min 16.44 |
| Aware text, muted | `color-text-muted` on bg, surface, raised, act surface | 4.5:1 | min 7.62 | min 7.09 |
| Aware icon, running | `color-running` on bg, surface, raised | 3:1 | min 9.01 | min 6.02 |
| Aware icon, healthy | `color-ok` on bg, surface, raised | 3:1 | min 9.24 | min 5.02 |
| Ambient text | `color-text-ambient` on bg, surface, raised, act surface | 4.5:1 | min 5.46 | min 5.30 |
| Recessed text | `color-text-muted` on raised (inspector) | 4.5:1 | 7.62 | 7.68 |
| Recessed icon and failed text | `color-danger` on bg, surface, raised | 3:1 and 4.5:1 | min 7.07 | min 6.13 |
| Brand text | `color-brand` on bg, surface, raised | 4.5:1 | min 9.24 | min 5.02 |
| Control edge | `color-border-strong` on bg, surface, raised | 3:1 | min 3.23 | min 3.44 |
| Focus ring | `color-focus` on bg, surface, raised | 3:1 | min 13.55 | min 16.60 |

Two exceptions:

- **Decorative dividers.** `color-border` is 1.27 to 1.5:1 in dark and 1.31 to
  1.41:1 in light. It draws row dividers, the rail edge and the outline of
  chips. WCAG 1.4.11 covers visual information needed to identify a control,
  and none is carried by these lines. The chip's text and shape carry the
  state, and the chip's icon colour meets 3:1.
- **Disabled controls.** The `opacity: 0.6` on disabled buttons is exempt under
  WCAG 1.4.3.

## Left, and why

- **Screen readers.** NVDA, Orca and VoiceOver were not run. This host has
  none of them. The checklist below is what a person should cover.
- **Chromium.** Not run. Its headless shell crashes on this host, so the
  Chromium projects stay opt-in with `OZAGIA_E2E_CHROMIUM=1`.
- **Real Windows High Contrast.** Forced colours are emulated. A real session
  may show differences the emulation does not.
- **Zoom at 200 percent and text spacing.** Only the 320 CSS px reflow check
  is automated. A person should try zoom and spacing.
- **Rail and lens navigation.** The rail, the Goal lenses and the investigation
  views are navigation links, so they use Tab, not arrow keys. The plan asks for
  arrow keys on the tabs in the Run lens, which is done. Making links behave as
  tabs would be a design change, so it is not made here. Open question: should
  the Goal lenses be a tablist?
- **Disclosure menus.** The Later menu, Goal actions and the account menu are
  native `details` elements. They do not close on Escape. This is not a WCAG
  failure, and changing it means changing the disclosure pattern.
- **Browser log line for an unknown run.** Firefox logs a 404 for the event
  stream of a run that does not exist. The page falls back to polling and shows
  "No such run". The a11y spec ignores only that one line, for that URL.
  Avoiding the line would add a request before every run page loads.
- **Run worklog as a log.** `role="log"` announces each new line politely. A
  busy run could be chatty. This needs a person's judgement with a real screen
  reader.
- **Live inbox test.** The announcement test uses the real snooze and
  show-now flow, because the inbox announces an occurrence it has not seen
  before. It does not test a new item created by a live agent run.
- **Motion.** The site has no animation, so the reduced-motion test checks the
  guard and the absence of animation. It cannot check motion design.
- **Sign-in failed page.** It has no theme (see above).
- **Design changes.** None were material. The Goal actions focus return and the
  palette field ring change behaviour and appearance only where the old
  behaviour was broken.

## Manual checklist for a screen reader pass

Run on the hosted site or the fixture with the owner, a contributor and a
viewer. Use NVDA with Firefox and Chrome on Windows, Orca with Firefox on Linux,
and VoiceOver with Safari and Firefox on macOS. For each, record the spoken
output.

1. **Landmarks.** Banner, navigation "Site", main, form "Composer", and the
   inspector as a named complementary region. Each appears once.
2. **Headings.** One h1 per page. Heading navigation reaches each section in
   order.
3. **Skip link.** Announced first, and it moves reading into the page.
4. **Needs you.** Each item says what it is (Decision needed, Failed and so
   on), its project, and its age. Each Review and Decide link names its item.
5. **Inbox updates.** While typing in the composer, a returning item is
   announced once and typing is not interrupted. The announcement reads "New:".
6. **Command palette.** Opening announces "Commands". Arrow keys announce each
   option and its position. Escape returns to the opener.
7. **Dialogs.** Each announces its title. Focus starts on the first field.
   Escape returns to the control that opened it. In Goal actions, it returns to
   the Goal actions summary.
8. **Form errors.** Focusing a field with an error reads the error text. Empty
   titles, criteria that repeat and missing reasons all read with their field.
9. **Tabs.** The Run worklog announces "Worklog" as a tab list, with each tab's
   name and selected state. Left and Right move between tabs.
10. **Run log.** The Project worklog is announced as a log. A running run speaks
    its status in polite updates, and focus stays where the person left it.
11. **Tables.** Research tables read each cell with its column header.
12. **Chips.** Each state is read as text, for example "Failed" or "Decision
    needed", with no colour needed.
13. **Requests.** Approve, Reject and Cancel request each name the request they
    act on.
14. **Forced colours.** On Windows with a high-contrast theme, focus, the
    current rail item, the palette selection and Act rows remain visible.
15. **Reduced motion.** With the setting on, nothing moves.
16. **Zoom.** At 200 percent and at 320 CSS px, no content is cut off or hidden.
17. **Sign-in.** Signing in and out works with the keyboard alone. A failed
    sign-in reads its message and its "Sign in again" link.
18. **Revision recovery.** On the [browser recovery fixture](2026-12-14_r7_browser_recovery.md),
    check that a stale review announces the refusal and the focused refresh
    action. After a lost reply, check that the uncertainty is announced and
    the original confirmation is reachable for a retry. Both paths should
    return focus to Goal actions when the dialog closes.

## Checks

Run in `.worktrees/r7` on the final code.

- `npm --prefix web run check`: 0 errors, 0 warnings.
- `npm --prefix web run test`: 13 files, 269 tests passed (165 before this work).
  The attention-level and control contrast tests account for most of the new ones.
- `npm --prefix web run build` and `npm --prefix web run verify-build`: passed.
- `npm --prefix web run e2e`: 256 passed. That is the 77 existing tests, which
  are unchanged, plus 179 in `a11y.spec.ts`.
- `.venv/bin/ruff check src tests`: all checks passed.
- `.venv/bin/python -m pytest -q tests/test_console*.py tests/test_research*.py tests/test_agent_bridge*.py`: 1176 passed, 35 skipped.

Accessibility tests by project: token 95, run 8, research 28, signed 37, approver 4,
no-access 7. Total 179.

## Files changed

- `web/e2e/a11y.spec.ts` (new): the matrix, keyboard, focus, live, motion and
  semantics tests.
- `web/e2e/playwright.config.ts`: five a11y fixture servers, one approver
  server, and six Firefox projects selected by tag.
- `web/e2e/serve_oidc_fixture.py`: `--no-grants`.
- `web/e2e/serve_signed_run_fixture.py`: `--seed-request` and the `approver`
  role.
- `web/src/App.svelte`: page titles.
- `web/src/components/Composer.svelte`, `Palette.svelte`, `Rail.svelte`,
  `Row.svelte`, `OperationDialog.svelte`, `GoalReview.svelte`.
- `web/src/components/ops/AddWork.svelte`, `ReviseGoal.svelte`,
  `WorkAction.svelte`, `EvidenceAndGates.svelte`, `GatePolicy.svelte`,
  `ProjectAdmin.svelte`.
- `web/src/lib/base.css`: forced-colors focus and the reduced-motion guard.
- `web/src/routes/Goal.svelte`, `Run.svelte`, `Runs.svelte`.
- `web/tests/tokens.test.ts`: attention-level and control contrast tests.
- `web/README.md`: one line naming the matrix.
- `src/ozagia/console_web/`: rebuilt bundle, with the old hashed assets removed.
- This report.

Two untracked files in the worktree were not written by this work:
`docs/results/2026-12-11_r7_recovery_rehearsal.md` and
`docs/results/2026-12-11_r7_user_sessions_script.md`. They date from before
this work began. They were left as they were, and they are not part of this
change.

## Open questions

1. Should the Goal lenses and the investigation views be a tablist with arrow
   keys, or stay as navigation links?
2. Is a `role="log"` on the Project worklog too chatty for a busy run? A
   person should try it with a screen reader.
3. Should disclosure menus close on Escape?
