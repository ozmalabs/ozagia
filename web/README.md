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

**System → Code relationships** offers the same layouts on indexed code.
See [graph programs](src/lib/graph-programs/README.md) for standalone builds,
data contracts and other rendering targets.
