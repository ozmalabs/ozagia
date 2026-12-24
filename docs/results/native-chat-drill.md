# Native ChatOwner recovery — Linux, 2026-12-25

Passed with Ollama 0.19.0 and `gemma3:4b`. Run from the checkout with an
editable install, Linux user and network namespaces, `ip`, `ollama`, and
enough temporary space for a copy of the model:

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python scripts/native_chat_drill.py
```

The drill uses `native_models_drill.copy_model` to copy the pinned manifest
and blobs from `/usr/share/ollama/.ollama/models` into a temporary home.
`unshare -Urn` and the existing `isolated` helper start a private CPU-only
server on `127.0.0.1:11434` with only loopback available. Each chat worker
uses the same temporary directory as its filesystem root so the production
ancestor ownership checks run with mapped owners. The server and temporary
files are removed at exit. No pull or shared daemon operation is required.

```text
{'version': '0.19.0'}
Second process denied the directory lock
Completed: input=20 output=3
Reopened: remaining=16361
Discarding generated reply: output=3
Reopened: unknown held=2176 remaining=14185; preview and send denied, 0 dispatches
```

1. While the first process held `chat_directory`, an independent contender
   received `BlockingIOError`. The owner then reviewed and sent one turn.
2. After that owner exited, a fresh process compared both persisted counts
   with the first Ollama response. Its preview included one prior turn and
   showed 16,384 − 20 − 3 = 16,361 tokens remaining.
3. The second request reached Ollama and returned a completed, nonempty
   answer. The drill raised `ConnectionResetError` at the `_chat` return
   boundary before `ChatOwner` could settle the turn. This simulates reply
   loss after generation; the transport itself succeeded.
4. A fresh process reopened the ledger and checked the owner's snapshot.
   The completed turn was intact. The second was `unknown`, with no answer
   or token counts and the full 2,048 + 128 reservation held. Both preview
   and send with the original revision raised `unknown outcome; no retry`.
   Neither called `_chat`, and history stayed unchanged. Model metadata
   checks still ran. This covers process reopen, not power loss or Qt UI.
