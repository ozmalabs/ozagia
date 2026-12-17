# Terminal · adaptive dashboard with conversation

[Reference](README.md) / [T1](index.html#terminal) / [T2](index.html#commands) / [T3](index.html#small)

**[Mode, graph and responsiveness contract](modes.md).** The dashboard is the primary workspace. Conversation is its persistent control surface. Changing mode changes the information around that conversation and the context supplied to the next request.

## Difference from OMP

Observed in tmux, blank launch and typing `/res` without sending a request. Condensed transcriptions; whitespace and artwork omitted.

```text
Ozagia today · 80 columns                 OMP 19.7.0 · 80 columns
ozAGIa · Ozma / opencode                  logo + version
Goal: None set                            one history tip
┌─ STATUS ───────────────────────┐        ╭─ model > directory > usage ─╮
│ COORDINATOR · Idle             │        ╰─ /res                      ─╯
│ [+] PLAN Ctrl+O · No plan yet  │        › resume   Resume a different session
├─ WORKLOG · [Project] Agents … ─┤          restart  Restart omp …
│ What would you like to do?     │
…
─ Message Ozagia
›
Enter Send   / Commands   ^O Plan   ^T Tabs   ^W Details
```

OMP concentrates identity and usage on the editor edge. The suggestion list stays next to the typed prefix. Keep Ozagia’s dashboard, but make typing, filtering, mode changes and progress feedback immediate. Reserve stable space for useful context, not placeholders for absent information. Keep the editor anchored while the dashboard changes.

## Frame contract

- One continuous transcript. Group consecutive messages by speaker, separate turns with one blank line. Emphasise user request, conclusion and exceptions. Render paths literally. Successful tool calls collapse to a verb, target and count; failures retain cause and recovery. Expand in Activity. Live worker progress replaces one or two lines above the editor, never a transcript heartbeat.
- Persistent mode panel, project signal and conversation separated by labelled rules; frame only the editor. Its upper edge always identifies mode (including Auto resolution) and target, then model and usage if space and data permit. Never infer cost or remaining budget. Below it show complete local actions or the completion list with its own hints. Never show Send in a picker.
- 80 × 24 baseline: seven dashboard rows, one progress row when active, four editor/hint rows, twelve conversation rows including its heading. Grow editor to six lines or one quarter of height, whichever is smaller, then scroll internally. Up to five suggestions replace transcript space; reserve at least three transcript rows or switch to a full picker. At ≥112 columns move project signals and worker detail to a side pane if ≥72 cells remain. Keep mode, urgency and input visible.
- 52 × 16 compact: omit usage/model, reduce hints by whole action. 34 × 13 minimum (existing `terminal_layout.py`): two editor lines maximum, one activity line, one primary hint and help. Below minimum show resize dimensions and exit hint, keep state and handle resize. Never clip action verbs. Middle-elide long paths with full value in detail. Width means terminal cells, not bytes or code points.

### Cold start and transient states

```text
  Ozagia   Relay
  Ask about this repository or describe a change.

  ╭─ Auto / Relay / New session ───────────────────╮
    › ▏
  ╰────────────────────────────────────────────────╯
  Enter Send   / Commands   ^P Menu
```

Outside a repository say “No project here · /projects to choose one”. Do not show fake goals. If the backend is unavailable, identify it before input; offer available local inspection. A draft is not delivery.

```text
  ! Next: Run local tests · reviewed rev 7 · 8s
  Enter Continue now   Esc Pause   Type to redirect

  ! Connection lost · last update 14:08
  Draft retained   ^P Commands

  ! Test failed · expected 3 attempts, saw 4
  1 edit reported · verification incomplete
  ^W Inspect worker   ^P Commands
```

Countdown only for an already authorised continuation. Pause **before** applying typing, paste, navigation, inspection, scope changes or disconnect. Validate revision and permission at execution. Empty Enter means Continue only while that visible prompt owns focus. Never restart a paused countdown on return. Questions use a labelled reply editor, preserving the original draft beneath the mode. For consent show exact effect and explicit choices; no empty Enter default.

### Secondary screens (illustrative excerpts)

```text
  Sessions / Relay                       Filter: retry
  › Open     Retry policy       Needs decision   14:08
    Saved    Retry docs         Finished         12:32
    Remote   Retry suite        Disconnected     11:04
  ↑↓ Select    Enter Inspect    n New    Esc Back

  Projects / Relay / Goals / Retry failed deliveries
    Done      Inspect existing policy
  › Blocked   Replay one failure                 High
    Waiting   Verify delivery count

  Blocked by  Staging permission
  Blocking    Verify delivery count
  Enter Inspect   p Priority   Esc Back

  Workers / Run 42
  › Test runner  Running   3 calls   0 reported edits
    Reviewer     Waiting   Needs test results
  ↑↓ Select   Enter Inspect   Esc Back

  Test runner / Attempt 2                  Interrupted
  Last step     Run local checks
  Reported edit src/retry.py:18
  Verification  No result received
  PgUp Earlier   Esc Workers
```

Quick switcher shows recent sessions, attention and project; full catalog groups by available source and includes search. A known, accessible quick match can resume directly. Unknown ID → “Session not found · Choose another”; never create implicitly. Disconnected remote is not resumable until confirmed. Keep coordinator and independent worker IDs separate; a handoff updates the original task. Worker inspection never redirects the main editor. Priority and manual start are separate operations; show journal conflicts at the selected item.

## Input precedence and migration

Proposed bindings, not a current help page. Dispatch global exit/resize, then the topmost picker, question, continuation or focused editor in that order. Stop any countdown first. Never let a key fall through to a second action.

| Context | Keys and result |
| --- | --- |
| Root workspace | Shift+Tab cycles mode locally. `/mode` opens the picker; Ctrl+P → Mode is always available. A dialog, picker or form owns reverse focus while open. |
| Editor | Enter sends when idle; queue only if explicitly labelled and supported. Ctrl+J newline where distinguishable, otherwise offer multiline editor via menu. Left/Right move one grapheme; Home/End within line; Ctrl+A/E start/end. Ctrl+R searches prompt history. |
| Discovery | `/` on empty input or Ctrl+P opens commands; preserve draft. Match exact names, prefixes, aliases, then descriptions. `/resume` aliases Sessions. Tab completes only in suggestions. Esc restores draft. Question mark in prose is text. |
| Inspection | Ctrl+O plan, Ctrl+W workers, Ctrl+T cycle Project / Agents / Activity as temporary views. Retain muscle memory; don't permanently mount the tabs. PgUp/PgDn scroll, End follows latest when scrolled, otherwise editor End. Indicate unread count. |
| Picker | Arrows select, Enter inspect/choose, Esc return one level. Tab/Shift+Tab between visible controls. Letters act only as labelled list shortcuts outside filter input. Keep selected ID stable across refresh. |
| Running | Esc closes foreground layer first; at root only when labelled Stop, request stop of the named turn. Show pending and acknowledged separately. Ctrl+D detaches only for a service-backed session; explicitly say work continues. Ctrl+C exits with terminal cleanup; describe local interruption vs detached service before exit when busy. |

## Compatibility and verification

Retain curses, `terminal_screen.py` and `terminal_layout.py`. Derive hints from the active key map and available width. Compute visible rows before painting. Measure grapheme clusters in display cells, remove terminal escape sequences before measuring untrusted output and keep logical Unicode order. Preserve pasted text as data even when it contains slash commands or newlines; offer review for multiline paste. No mandatory patched fonts, mouse, clipboard or RGB. Terminal defaults for background/foreground; accent cyan, warning yellow, failure red plus text. Mono uses `>` selection and bold/reverse. Replace frame with ASCII rules when needed. `NO_COLOR` suppresses colour; `TERM=dumb`/non-TTY use a plain transcript or actionable CLI guidance. Screen reader and bidi behaviour depend on emulator; offer linear text, never reverse strings.

Check with `tests/test_agent_terminal.py` and a fake service: snapshots at 120/80/52/34 columns, resize below minimum and back while editing, slash selection during updates, stale resume, countdown paste, detach vs stop, EOF and signal cleanup. Include `á`, `東京`, `👩🏽‍💻`, `ملف retry.py`, long paths, dark/light 16-colour, tmux, reduced motion and no colour. Assert cursor and selection by cell, no split clusters, no spurious requests, no cursor/echo/paste-mode leakage. These are target checks, not claims about current support.
