# R7 browser recovery rehearsal — 2026-12-14

Firefox Playwright tests ran against the real console API and a disposable
project journal. The tests drive the review dialog with the keyboard.

| Scenario | Observed result |
|---|---|
| Another revision lands while the review is open | The stale request returns HTTP 409. The dialog explains that the draft was not recorded and focuses **Close and refresh goal**. Enter closes the dialog, fetches the current revision, and returns focus to **Goal actions**. |
| The server commits a revision but the browser loses the reply | The dialog reports that it could not confirm the write and restores focus to the confirmation button. Enter retries the unchanged request. The console returns the original record ID with `duplicate: true`, and the page shows revision 2 with focus back on **Goal actions**. |

The tests are in [`web/e2e/shell.spec.ts`](../../web/e2e/shell.spec.ts).
The reconnect case exercises a goal revision. Journaled acknowledgement
reconnect is still pending Stream A review and implementation of the event.
This rehearsal is separate from the December 11 hosted restore and failure
drills, and does not replace representative sessions or a human screen-reader
pass.

The focused Firefox cases, including the existing terminal-confirmation case,
passed against the rebuilt bundle. The full Firefox run had 261 passes and one
timeout waiting for a heading in the existing 320 px reflow test. That test
passed three consecutive isolated reruns. Svelte check reported no diagnostics,
all 305 web unit tests passed, and the bundle matched a fresh build.
