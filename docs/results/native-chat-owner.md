# Native local chat owner

## Start or reopen a conversation

```sh
OZAGIA_EVAL_LIVE=1 ozagia-chat --live --model gemma3:4b --state-dir "$HOME/.ozagia-example-chat"
```

Use an installed local model. Add `--terminal` for linear navigation. Choose
**New message**, enter a line, then inspect **Included history** and the
reservation. **Send message** opens a separate confirmation. In the terminal,
prefix text with `>` and use `r` to check progress. Reopen with the same model
and directory. Selecting a turn shows the full response and token counts.

The command creates the last directory component. Use an absolute path and a
dedicated private directory. Questions and answers persist in **plaintext** in
SQLite. The directory lock excludes another cooperating client. Local Ollama
may retain its own logs. An unknown result blocks further sends in that ledger.

## Integration contract

Hold `with chat_directory(absolute_path) as root:` around `ChatOwner(root, model)`
and the entire worker lifetime, joining workers before unlocking. Use one dedicated
directory per conversation. The caller displays the exact question, preview and
last `context_turns` history pairs, then passes the unchanged question and
revision to `send` only on explicit approval. The revision detects stale reviews;
the UI is trusted to collect consent. Read `history()` again after the worker exits.

## Bounds and accounting

- One printable, nonblank line of up to 512 UTF-8 bytes. Include the longest
  contiguous suffix of up to four complete turns fitting 1,536 content bytes
  including the new question. A large last answer can leave zero pairs.
- One nonstreaming `/api/chat` POST to `127.0.0.1:11434`, temperature zero,
  2,048 context tokens and up to 128 generated tokens. No tools, attachments,
  project state, fallback or redirects. Byte limits exclude JSON and model
  template overhead; tokenization and truncation are controlled by Ollama.
- A directory shares 16,384 token units across turns and restarts. Preview
  reports the balance before a conservative 2,176-unit reservation. Accept
  positive integer prompt and generation counts within their respective limits
  and charge their sum, including repeated context. Require a normal `stop`,
  matching model and visible assistant text (up to 4,096 bytes, printable plus
  newline) within a 64 KiB reply. A length cutoff also leaves an unknown result.

## Recovery and trust

SQLite `BEGIN IMMEDIATE` serializes review validation and reservation. A FULL
synchronous commit records the question as `unknown` before dispatch. Only
the originating worker can replace it with `completed`, answer and counts in
one transaction. A crash even just before POST, timeout, invalid reply or failed
post-check leaves the full hold and blocks all further sends. Recovery never
dispatches. There is no reset, retry or automatic reconciliation. Incomplete
initialization can require manual inspection.

Use a trusted local POSIX filesystem with advisory directory locks, SQLite
STRICT tables and durable sync. History is plaintext in owner-only storage.
Trust the operator account, root and local daemon; the directory lock requires
cooperating clients. Copying, deleting or rolling back state can bypass the
per-directory cap. Opening requires the installed model: `/api/tags` and
`/api/show` check the pinned digest, local GGUF format and completion capability
at open, review, send and before settlement. These checks depend on truthful
metadata and stable tags during inference. Ollama accepts a name and supplies
usage counts; the client cannot independently attest execution or tokenization.

`tests/test_native_chat_owner.py` uses fake metadata and chat endpoints only.
It exercises persisted context and spend, stale review, simultaneous sends,
interruption, invalid evidence, model changes, path safety and missing history.
