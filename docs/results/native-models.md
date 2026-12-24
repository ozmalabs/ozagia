# Native Ollama lifecycle console

Use a trusted local Ollama service at `127.0.0.1:11434`. Both `OZAGIA_EVAL_LIVE=1`
and `--live` are required before inventory access. The existing `--ollama`
browser remains read-only.

The installed command is `ozagia-local-models`. `ozagia-models` continues to
serve the registry CLI.

```sh
OZAGIA_EVAL_LIVE=1 python -m ozagia.native_models --live
OZAGIA_EVAL_LIVE=1 python -m ozagia.native_models --live --qt
```

Choose a model, check its name and full digest, then review **Load for 5 minutes**
or **Unload**. Cancel returns to the model without changing residency. In the
terminal, use `r` to check a running job. Closing waits for the worker. A load
can consume shared RAM or VRAM; unloading can affect other Ollama clients.

The console compares `/api/tags` and `/api/ps`, excludes ambiguous digest
aliases and cloud tags, and checks `/api/show` for local GGUF completion support.
It repeats these checks after confirmation. A changed digest, residency or
locality blocks dispatch. One launch allows at most one prompt-free
`POST /api/generate`, with `stream: false` and `keep_alive: "5m"` or `0`.
There is no pull, repeated generation request or alternate endpoint. After a valid
acknowledgement the worker checks inventory up to five times, with one second
of total delay, stopping immediately on a changed identity.

**Verified** requires a matching acknowledgement and a fresh inventory with
the same installed digest and requested `/api/ps` residency. **Unknown** means
the request may have taken effect, including after a timeout or if unloading
is still pending. Inspect residency before starting another session. Ollama
accepts a tag by name, so these checks cannot prevent a concurrent retag or
guarantee future residency. The keep-alive is a request to the service.

The console exits with 0 for verified changes, 1 for cancellation, blocked or
unknown outcomes, and 2 for startup or console errors. Tests in
`tests/test_native_models.py` substitute both HTTP clients with fake endpoints;
the separate Linux drill uses a real daemon.

## Isolated lifecycle test

```sh
OZAGIA_NATIVE_DIR=/absolute/path/to/native-host OZAGIA_EVAL_LIVE=1 .venv/bin/python scripts/native_models_drill.py
```

Requires `unshare -Urn`, `ip`, `xvfb-run`, Ollama and the pinned `gemma3:4b`
manifest and blobs in `/usr/share/ollama/.ollama/models`. Allow 3.4 GB for the
temporary copy plus memory for the runner. The script runs a new Ollama service
with only loopback networking. On Ollama 0.19.0 the first run verified loading
but reported unknown on immediate unload readback. After allowing delayed
inventory changes, a fresh Qt run verified both actions. The shared daemon was
outside the namespace.
