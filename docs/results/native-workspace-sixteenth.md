# Native workspace · sixteenth integration run

[Release dependencies](../plans/native-remaining.md) · [Previous run](native-workspace-fifteenth.md) · [Qt setup](native-workspace.md)

## Local questions

![Prepared question in Qt](../ui/preview/native-question.png)

Run `OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.native_local_read --live --qt --ask`.
Choose an installed model, select **Ask this model**, submit text and review before sending.
The [evaluation](native-local-read.md) accepts one printable line up to 512 UTF-8 bytes,
requests at most 128 generated tokens and accounts against a disposable 1,024-unit
reservation. The actual Qt trace asked `gemma3:4b` for 12 plus 15. The answer was
27; reported usage was 25 input and 4 output tokens. Only the entered text goes
into the prompt. The trusted Ollama service controls model execution and logging.

## Integration by release gate

* **S** — [Worker feed server](native-feed-server.md): a Linux process projects a registered project's journal over a private Unix socket. An end-to-end test followed a real temporary owner attempt from running to idle in Qt, then archived the project and verified the workspace cleared the page. Updates are sampled and may coalesce.
* **W** — [Process worker](native-session-process.md): start `ozagia-workspace --demo --process-worker --section sessions`, checkpoint **Total ledger**, review **Restart sandbox worker**, restore and grant fresh consent. The replacement finishes the remaining entries and reaches 155. This tests two fixed workflows at saved boundaries.
* **M** — [Publication recovery](native-delivery-remote.md): after an interrupted push a replacement process authenticates the pending record and fetches the protected main tip without another push. The disposable host and its key must survive.
* **P** — [Managed launcher](native-managed.md): `ozagia-managed-workspace` validates machine policy and uses the signed startup path. Validation used temporary trust inputs and a stub probe. No machine policy was installed and OS enforcement remains external.

## Verification

The final 84-test follow-up passed with live Pyright and Qt enabled, covering the additional process restart UI, question guards and owner-to-Qt feed checks.

The combined native and project-owner selection passed 725 tests in 256.35 seconds, including Orca, OIDC browser clients, Pyright, Rust, Qt, rollback and the upgrade drill. A separate overlapping 98-test selection included the publication recovery and feed server tests. The installed wheel rendered all eight demo sections and exposed the new CLI entry points. The combined run preceded the final process restart UI and extra question guards. The full repository suite was not run.

Firefox 146.0.1 and Chromium headless shell 159.0.8154.6 each completed 209 interactions and 68 automated accessibility and reflow checks, including the reviewed child process restart. Both refused stale activation and recorded one decision and zero attempts. Chromium used an explicitly selected installed build because the older default crashed during rendering. Reproduce with:

```sh
node scripts/native_browser_trace.cjs
OZAGIA_TEST_CHROMIUM="$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell" node scripts/native_browser_trace.cjs --chromium
```

This is an offline DOM test realization. Independent user trials, production rollout and multi-host authorization remain open.
