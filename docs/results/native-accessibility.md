# N8 · External Linux accessibility check · 24 December 2026

Run from the checkout with the demo dependencies in `.venv` and the [native host](native-workspace.md) already built:

```sh
OZAGIA_ATSPI=1 .venv/bin/python -m pytest -qs tests/test_native_accessibility.py
OZAGIA_ATSPI=speech .venv/bin/python -m pytest -qs tests/test_native_accessibility.py
```

The second invocation adds Orca and a private Speech Dispatcher with eSpeak NG and ALSA `null`. Evidence is Orca's generated speech and dispatcher calls. No one listened to audio. Human usability, braille, Wayland and other platforms remain open.

`scripts/native_accessibility.py` uses `/usr/bin/python3` with GI Atspi and dbus, Xvfb, xauth, xprop, xwininfo, libXtst and dbus-run-session. It sets a temporary home, runtime directory and in-memory settings, publishes the private accessibility bus on the virtual X root and starts `.venv/bin/python -m ozagia.native_workspace --demo`. The X property mattered: without it this Qt bridge logged `Not connected to D-Bus server` and the registry was empty. An external process sends XTest key events and checks the demo PID's AT-SPI focus events, focused states, names, descriptions and text. The initial dialog appeared twice under the same object path; count unique paths. The rejection affects only the disposable demo journal.

Environment: Qt 5.15.13, AT-SPI 2.52.0, Orca 46.1, Speech Dispatcher 0.12.0-rc2, Xvfb 21.1.12. Host SHA-256 `89eb3dd63331fb965e6c2995b3816779854118f0a26332ab061371fdd7ecf9de`.

## Follow-up after host fixes

The rebuilt `host.so` (`2a0f977080aabe8517943c457016293d6b8f0a8f436cac33f519f82a45cf0e9f`) passed the stricter Orca and AT-SPI test in 25.72 seconds. Board buttons include the column and up to 512 characters of the displayed summary. The focused review card exposed its blocker and high priority. The metadata field now announces `Pinned tree ID`. Removing the outer scroll area's tab stop restored direct navigation from Search to Close and back. The test checks focused descriptions and the generated speech log separately; it does not measure the timing or clarity of each announcement. The observations below describe the initial build.

## Observed journeys

Both invocations passed (22.11 s for AT-SPI alone, 25.41 s with Orca). Both reproduced the extra focus stop and the tree ID naming issue.

- **Decisions:** Shift+Tab from `Needs you` reached `Search`; Tab returned. Space opened the queue. Enter on `release · check-tests` opened inspection. `Review rejection` focused `Cancel` first. Orca generated “Confirm rejection push button.” after Tab. Space led to `Return to queue`; the reopened queue retained `index · review-source` and dropped `release · check-tests`.
- **Board:** `Projects` opened on `Publish approved instructions`. Tab reached `Review installation instructions`; Enter focused `Human change history`. Escape restored the selected card, then `Projects`.
- **Review:** `Changes` → `Delta review inbox` → `change-1` → `Review changes`. Tab from the README row exposed `Diff` with the filename in its description. AT-SPI Text included `@@ -1 +1,2 @@` and `+Harvest notes`. Orca generated “Diff read-only text.” and “Changed: payload.” Escape restored each parent selection.
- **Operate:** Enter on `Task · question` under `Inference` changed the task to `Task · change` and focused `local_inference_candidate`. `Settings` → `Project members` focused `Return to settings`; two Escapes restored `Project members`, then `Settings`. No membership or external service changes were requested.

## Findings for the host owner

1. **Board context is detached from the focused card.** Orca generated “Review installation instructions push button.” then “queued.” The AT-SPI description was only `queued`. The blocker `Awaiting accessibility review` and high priority appeared in the initial dialog announcement, interleaved with unrelated view controls. Include the column and concise blocker/priority in each card description or associate the summary label with its button. Preserve the full details for inspection. Check that tabbing directly to the card communicates its blocker.
2. **Misleading review field name.** Tab past the real diff and `Browse pinned tree`. The next text control had name `Diff`, description `Browse pinned tree`, and only a 64-character tree ID. Orca again announced “Diff read-only text.” Give the metadata control a specific name such as `Pinned tree ID`; reserve `Diff` for patch content. Qt also reported an unnamed `filler` as focused alongside each focused text editor. The test records extra roles separately; Orca spoke the editor once.
3. **Extra keyboard stop.** Shift+Tab from home `Search` focused `Demo · Ozagia` (role `filler`), then Shift+Tab reached `Close`. Check the outer QScrollArea focus policy; remove it from sequential navigation if scrolling still works from children. Verify direct wrapping in both directions.

The checks require a focused, named button or text field and matching focus event at the scripted actions. The diagnostic probes allow the known metadata and wrap issues so the full journey can run. Passing these tests leaves the findings and independent human sign-off open.
