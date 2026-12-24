# Native local read · one persistent evaluation

## Choose a model and enter a question

```sh
OZAGIA_EVAL_LIVE=1 ozagia-local-read --live --qt --ask
```

Open a model, select **Ask this model**, enter one printable line of at most
512 UTF-8 bytes and submit the draft. Review the text, model digest and token
reservation. Edit or cancel before confirming. The background request can be
inspected again from the same model. Length-limited replies are marked partial.
Output is displayed as plain text, limited to 2,048 characters. There is no
tool interface, file attachment, automatic project context or fallback route.

This mode uses one disposable ledger per launch; `--state-dir` is refused.
The owner reserves 1,024 token units and requests at most 128 generated tokens.
Invalid usage or a changed deployment leaves the reservation held and disables
another request. The cap is accounting based on provider reports, not a hard
provider-side limit. The UI does not persist the entered text or response.
Only send text appropriate for the trusted local Ollama service; its own logging
or retention policies apply. The client checks the tag, digest, GGUF format,
completion capability and remote metadata. A trusted daemon and local model
configuration are required; these checks cannot attest what the daemon runs.

## Fixed evaluation with optional persistence

From the Ozagia checkout on Linux, with a trusted Ollama at `127.0.0.1:11434` and `gemma3:4b` already installed:

For Qt, use the installed `ozagia-local-read` command or run the module from the development environment:

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.native_local_read --live --qt \
  --state-dir "$HOME/.ozagia-local-read-15"
```

Select **gemma3:4b → Local evaluation → Run one local question**. Review the prompt, digest and reservation before confirming. Generation runs on a single background thread. Back leaves the job running and closing waits for it before releasing the ledger lock. Reopen the same model's evaluation to check progress or inspect the receipt. The regular `ozagia-workspace --ollama` command continues to expose inventory only. The live evaluation command has its own explicit launch and confirmation; there is no general prompt editor or production project route.

For the terminal:

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python scripts/native_local_read.py --live --state-dir "$HOME/.ozagia-local-read-14"
```

Select **1** to review the fixed Atlas question and model digest. Select **2** to confirm or **1** to cancel. Quit with **q**. Repeat the exact command to inspect the result. A matching answer exits 0; mismatch, no assignment or uncertain outcome exits 1. Startup refusal exits 2. Omit `--state-dir` for the original disposable evaluation, which deletes its ledger on exit.

Use an absolute path to a dedicated, empty 0700 directory on local storage. The command can create the last directory. Ancestors must belong to the caller or root, with no symlinks or group/other write access except on sticky directories such as `/tmp`. An exclusive, nonblocking directory lock covers the entire terminal session. The scope fingerprint and SQLite database are owner-only (0600). Unexpected files, unsafe links, incomplete file sets and changed scope or model digest block reuse. Keep the entire directory, including any SQLite rollback journal, together. The account, storage and local service are trusted. Removing or rolling back state, or choosing another directory, can allow another evaluation.

The owner reserves 256 token units before generation. Once reserved, the directory never offers another generation. Validated input and output counts, assignment identity, scope fingerprint and match flag are committed before settlement. On restart, matching durable usage can settle an interrupted assignment. Without evidence the full hold remains, including after expiry. Restart still checks the installed model via `/api/tags`; it never resends a reserved question to `/api/generate`. No raw answer is saved. The eight-token generation limit and reported usage checks do not enforce a provider billing cap. Tag checks cannot attest which weights actually ran.

Fake endpoint regression checks (including process exit during generation and before settlement):

```sh
.venv/bin/python -m pytest -q tests/test_native_local_read*.py
```
