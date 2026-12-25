# Ozagia site front end

Svelte 5 and Vite. The build is written to `src/ozagia/console_web/` and
committed, so the Python package and the hosted container need no Node at
runtime. The plan is
[`docs/plans/2026-12-10_web_console_redesign.md`](../docs/plans/2026-12-10_web_console_redesign.md).

## Run it

```
npm --prefix web ci
npm --prefix web run build
.venv/bin/python -m ozagia.console --open
```

The console serves this site at `/` and at every app path. The old
`/classic` URL redirects to `/system`, and `--ui next` is still accepted for
existing deployments.

For live reload, start a console on port 8765 (`--port 8765 --token dev`), open
`http://127.0.0.1:8765/?token=dev` once to set the cookie, then run
`npm --prefix web run dev`. Vite proxies `/api` and `/classic` to that console.

## Checks

```
npm --prefix web run check         # svelte-check and TypeScript, warnings fail
npm --prefix web test              # Vitest: components, theme, contrast tokens
npm --prefix web run e2e           # Playwright + axe in Firefox, both themes; e2e/a11y.spec.ts is the accessibility matrix
npm --prefix web run verify-build  # committed build matches a fresh build
```

`e2e` starts `e2e/serve_fixture.py` against a disposable repository and
journal. Set `OZAGIA_E2E_CHROMIUM=1` to add Chromium where its headless shell
runs; it crashes in the GPU process on some hosts.

After changing anything under `web/src` or `web/public`, run the build and
commit `src/ozagia/console_web/` with the source change.

## Rules

- **Attention levels decide visual weight.** Components take an attention
  level (`act`, `aware`, `ambient`) or a tone and never set colours.
  Colours live in `src/lib/tokens.css`. `tests/tokens.test.ts` checks WCAG AA
  contrast for every pair in both themes.
- **Dark is the default theme.** `public/theme-init.js` applies the saved
  choice before first paint.
- **Strict CSP.** The site runs with `script-src 'self'; style-src 'self'`.
  No inline scripts, no `style=` attributes and no external assets. The e2e
  tests fail on any CSP violation.
- **State is never colour alone.** Chips carry a text label plus a shape.
- **Keyboard first.** Every feature is reachable from the command palette
  (Ctrl/⌘ K). Use TUI command names where the TUI has the command.
- **Node is a development dependency only.** It is pinned in `.nvmrc` and
  `engines`. `e2e/` is CommonJS so Playwright loads on Node 20.5.

## Checking unattended work

Open **Runs → Project runner activity** and choose a journal. While open and
visible, it reads again five seconds after each response. **Last read** is the
browser's read time. Check the separate status and attempt timestamps before
assuming work is still running. A failed refresh marks the previous report
stale; loss of access clears it.

The approval records task IDs and approval time. The admission window comes
from the latest matching runner reservation for an approved task. A milestone
alone cannot establish that scope. If missing, check the approved
policy on the runner host. Progress counts the work shown, which can
include a milestone. **Blockers** keeps failed, cancelled, waiting and stale
work visible even when a different attempt succeeded more recently. These
states take priority when the report reaches its work limit.
**Work details** lists the individual items. **Inspect
goal** opens the project when available. The browser cannot pause or redirect
the unattended runner. See the [local operator instructions](../docs/unattended_project_runner.md)
for pause and reviewed retries.

## Worker activity and reusable graph programs

Open **Projects → Worker activity graph** (`/projects/activity`). Start **Monitor**
to read `/api/projects` about five seconds after each response while visible.
Network clusters records by project. Dependencies follows prerequisite links.
Workers shows one tile per worker reference per project; running takes precedence
over queued, and idle means no visible active attempt. These are journal records,
not heartbeat or process telemetry. Inspect counts and coverage before drawing
conclusions. Hover, select, search, pan, zoom, or inspect the keyboard-accessible list.

After two successful reads, drag **Observation** or press **Play observations**.
Playback advances by one sample per second regardless of the interval between
reads. **Latest** returns to the newest observation. Monitor keeps sampling
while you inspect history, so an expired selection returns to the latest read.
The buffer retains up to 24 observations in memory. Leaving the page, hiding
the tab, a failed or partial read, or a change of session or visible project
set clears it. The project filter only narrows the current authorized view.
Owner-only details stay outside the replay buffer.

**Observed changes** lists up to 40 changed records. Compare states and
sequence advances between successive reads. Appearance means a record was
newly observed; it need not have been newly created. Select **Focus connections**
to inspect one to four hops in both directions, up to 250 nodes. Worker and
running-attempt totals describe the project scope; node and link counts reflect
the displayed neighborhood. **Clear focus** restores the wider network.

### Fleet overview and offline replay

The **Dependencies** view now orders each column by adjacent prerequisites
and dependents to reduce crossed links. Choose **Layers** under **Edit
experience** for the prior ordering. The embedded monitor imports presets;
multi-view workspace files belong to standalone Studio.

Studio presets can include ordered mark rules. Under **Edit experience**,
import a preset with `materials` to style matching records by exact kind and
state. The first match overrides the palette. The legend lists the rules in
order. Use Studio to author rules; Ozagia preserves them when editing and
re-exporting a preset. Reset restores the default for this mode. The host's
project scope and record filters apply before styling.

Open **Edit experience** to change the current mode's layout, mark style,
grouping and state colors. Changes stay local to this page. Choose **spatial**
to project records onto a sphere, drag to rotate, Shift-drag to pan, or use
the arrow buttons. **Reset camera** restores the orientation. Position and
depth are layout choices; they do not encode geography or measured distance.

**Export JSON** saves presentation settings and a name separately from the
recording. **Import JSON** previews a validated preset in the current mode;
the mode keeps its own record types and the host keeps its project scope.
Preset names are user-entered, so avoid private information. **Reset** restores
the current mode's default. Both Studio file hosts also accept preset files.

Select **Semantic zoom** under **Group records** to switch automatically
between projects, project/type groups and individual records. The initial
thresholds are 40 and 160 records at 1×, with a 10% margin when changing
levels. Zoom changes presentation only; no new data is requested. Manual
grouping remains available. The camera can move the selected node outside
the viewport; use **Fit** to recenter it.

Use **Group records** to collapse the current view by project, project and
type, or project and state. Select a group to see the state breakdown, internal
link count and directed connection counts. Choose a member to inspect its
individual connections. While viewing individual records, a moving point on a
link marks the first observation of that relationship between two samples.
This does not measure network traffic. Reduced motion suppresses animation.

To save a recording, collect at least two complete samples, select a single
project and choose **Save project recording**. Confirm only if you may retain
the data. The JSON contains the selected project's full sampled graph across
the retained window, including identifiers and labels. Search, grouping and
focus do not restrict the export. Owner detail fields are omitted. Access
changes cannot retract a downloaded file.

Render a saved observation in a built Studio checkout (`graph/` directory):

```sh
node replay.mjs /path/to/recording.json examples/orbit.json 0 > first.svg
```

The frame index starts at zero. Replay reads local data without calling Ozagia.

**Save delta capture** exports the same project scope as JSONL: one initial
snapshot and then a patch per subsequent observation. The observations are
still sampled; missing intermediate mutations cannot be recovered. In the
[Studio checkout](https://github.com/ozmalabs/ozmastudio/tree/main/graph), run
`npm --prefix graph ci --ignore-scripts` and `npm --prefix graph run studio`,
then open either export in the loopback workspace. The workspace accepts local
files up to 10 MiB. Enable **Sound** to hear changes during playback.

**System → Code relationships** offers the same layouts on indexed code.
See [graph programs](src/lib/graph-programs/README.md) for standalone builds,
data contracts and other rendering targets.
