# Ozagia site front end

Svelte 5 and Vite. The build is written to `src/ozagia/console_web/` and
committed, so the Python package and the hosted container need no Node at
runtime. The plan is
[`docs/plans/2026-12-10_web_console_redesign.md`](../docs/plans/2026-12-10_web_console_redesign.md).

## Run it

```
npm --prefix web ci
npm --prefix web run build
.venv/bin/python -m ozagia.console --ui next --open
```

`--ui next` serves this site at `/` and at every app path. Without it the
console serves the classic UI at `/`. `/classic` always serves the classic
console.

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
