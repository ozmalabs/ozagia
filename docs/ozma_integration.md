# Ozma SDK repository context

Ozagia implements the Ozma SDK's read-only `repository-context/draft-1`
operation, `taskContext`, over authenticated loopback HTTPS/JSON v1. The SDK owns the
[service declaration and Python bindings](https://github.com/ozmalabs/ozma-sdk/tree/main/python);
Ozagia owns indexing, freshness checks, ranking, and snippet assembly. The SDK
client does not need Ozagia installed in its environment.

Install `./python` from a pinned SDK checkout containing the authenticated
binding ([`f5a6d27`](https://github.com/ozmalabs/ozma-sdk/commit/f5a6d2714d3ea06dbc78903e7f00ae27cdcd7d2b)
or a compatible newer revision). Review the exact file bytes you intend to share,
then start the provider with a provisioned TLS certificate and private key:

```bash
ozagia engine token --root /path/to/repo
ozagia engine serve --root /path/to/repo --port 8765 \
  --tls-cert /trusted/provider.pem --tls-key /trusted/provider.key \
  --context-approve 'src/retry.py=<sha256-of-reviewed-file-bytes>'
```

Use the same checkout root when building the index and serving it. The
operator supplies the client with the numeric loopback origin, the SHA-256
fingerprint of the DER leaf certificate, the canonical checkout path, and
the repository bearer token through trusted configuration. The SDK verifies
the leaf pin before sending either the token or task.

```python
import os
from pathlib import Path
from ozma_sdk.repository_context import RepositoryContextClient

client = RepositoryContextClient(
    "https://127.0.0.1:8765",
    token=os.environ["OZAGIA_ENGINE_TOKEN"],
    certificate_sha256=os.environ["OZMA_CONTEXT_CERT_SHA256"],
    repository_id=str(Path("/path/to/repo").resolve()),
)
context = client.task_context("find the retry loop", budget_tokens=1500)
if context["ok"]:
    for item in context["items"]:
        print(item["snippet"]["path"])
```

No graph session is created. A current observation can include dirty or
untracked files: a path, line marker, and Git HEAD do not pin a Git blob.
Treat returned text as untrusted data.

The SDK listener discloses no files by default. Repeat `--context-approve`
for indexed source paths whose exact bytes an operator has reviewed for
disclosure. The provider verifies the digest at delivery, checks Git ignore
rules (even for tracked files), refuses symlinks, private path classes and
common credential patterns, and does not export cached outlines, adapter
attributes or failure summaries. Pattern checks are defense in depth, not a
substitute for review. Edits require a new approval; `allow_stale` does not
bypass this policy. The HTTPS listener is separate from the legacy graph
endpoint and is not a remote mesh binding. Do not reuse the SDK bearer grant
on a legacy listener; keep legacy listeners off or use a separate token and
access policy. A legacy endpoint does not enforce the SDK allowlist.

## Existing in-process Python API

Ozagia provides a read-only Python boundary for an Ozma context assembler or
another local client. Install ozagia in the caller's environment and build the
snapshot separately with `ozagia index --root /path/to/repo`. The provider
never indexes the repository, imports its code, or starts a model.

```python
from pathlib import Path
from ozagia.core.memory import DevMemory
from ozagia.integrations.ozma.context import task_context

root = Path('/path/to/repo')
memory = DevMemory(dump=root / '.ozagia/graph.json',
                   journal=root / '.ozagia/journal.jsonl', root=root)
result = task_context(memory, 'find the retry loop', budget_tokens=1500)
if result['ok']:
    items = result['items']  # snippets and source paths
else:
    items = []  # caller can fall back to its existing retrieval path
```

The existing version 1 result also backs the SDK's local HTTP binding. It
rejects stale or unverifiable snapshots by default; `allow_stale` permits them
and preserves the freshness label.
Freshness is a point-in-time Git-based check and does not lock the worktree. It
includes untracked and Git-ignored source, test, selected documentation, and
known adapter-owned paths. The provider does not execute project adapters.
Because new adapter watch matches cannot be verified from a snapshot alone,
configured adapters can make freshness unverifiable even after indexing.
`allow_stale` cannot override missing or mismatched snapshot repository identity
or a detected concurrent change. Older snapshots may need rebuilding. The
snippet text budget is a four-characters-per-token approximation; JSON and
metadata are outside it.

The provider reads source files within the selected checkout. Symlinks and
non-regular files are not opened for snippets, even with `allow_stale` enabled.
Source reads require platform support for no-follow directory handles. An
external config override is not used by this context provider.
Callers must account for their full prompt, arrange their own timeout, and
choose whether to include output. Relationships are graph evidence, not proof
of semantic correctness. Compare retrieval quality and end-to-end outcomes
before enabling it by default.

## Legacy local HTTP transport (not the SDK binding)

For a local caller that cannot import ozagia, `ozagia engine serve` exposes the
same read-only provider plus the stateful graph engine over loopback HTTP/JSON:

```bash
ozagia engine token --root /path/to/repo     # mode 0600; prints path+fingerprint
ozagia engine serve --root /path/to/repo --port 8765
```

```bash
curl -sS http://127.0.0.1:8765/v1/ozma/context \
  -H "Authorization: Bearer $OZAGIA_ENGINE_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"task": "find the retry loop", "budget_tokens": 1500,
       "max_items": 8, "allow_stale": false}'
```

The response is the provider's versioned result (`version: 1`) with `ok`,
`freshness`, `snapshot`, budget metadata and snippets; a stale snapshot is
refused unless `allow_stale` is true. The same process also serves
`POST /v1/graph` with the engine wire protocol, and `GET /healthz` is liveness
only. A bearer token from `OZAGIA_ENGINE_TOKEN` or `<state>/engine/token` is
required; there is no unauthenticated `/v1` path, CORS or directory serving.
The server binds `127.0.0.1` by default and caps bodies at 64 KiB and
concurrent calls at four. `--allow-remote` is an explicit opt-in, not a remote
mode: HTTP is unencrypted and the caller owns TLS and the network/auth
perimeter. A Python caller that can import ozagia should use
`ozagia.engine_client.GraphEngineClient`, which owns the session and injects
the op-scoped `known` deltas automatically; see [the client
example](graph_engine.md#python-client-ozma-context-assembler).

For the provider specifically, `GraphEngineClient.task_context(task,
budget_tokens=1500, max_items=8, allow_stale=False)` posts to
`/v1/ozma/context` and returns the same versioned result as the Python
provider. It is session-independent: it does not call `hello`, does not send or
create a `session`, and does not read or write remembered `known` hashes, so an
assembler can use one client for graph operations and provider context (or use
a fresh client with no graph session at all). The method validates
`task`/`budget_tokens`/`max_items`/`allow_stale` before sending and maps
`invalid_context_request` to `EngineContextError`; see [the client
reference](graph_engine.md#ozma-task-context).
`examples/ozma_context_client.py` is a runnable offline example: it starts a
loopback server for an indexed checkout, calls `task_context`, and prints only
metadata (never the token or snippets).

These legacy HTTP clients do not implement the SDK's authenticated binding
or its separate disclosure policy. See [the graph engine](graph_engine.md#http-transport-optional)
for existing transport details and bounds.

## Selected API specifications

An adapter may call `ozagia.core.openapi.index_openapi_document` with a graph
builder, file node, repository-relative path and JSON or YAML text. YAML
requires `uv pip install --python .venv/bin/python 'ozagia[openapi-yaml]'`
(or `python -m pip install 'ozagia[openapi-yaml]'`); aliases and unsupported tags
are rejected, and source size and structure are bounded. It adds API
operation and schema nodes with JSON Pointer locations, and edges for direct
schema references inside operations. It reports unresolved, external and
unsupported references found within operations. It does not automatically
scan files, resolve path-level or transitive references, verify
full OpenAPI compliance, or infer implementations, consumers or tests. The
adapter owns file selection; reingest can refresh tracked adapter inputs.
See `tests/test_openapi_graph.py` for the input contract and
`tests/test_openapi_adapter_integration.py` for a build and reingest example.

Run `ozagia doctor --root /path/to/repo --json` to inspect the local snapshot,
configuration and parser availability. It reports whether language-server
binaries are present; it does not start them or establish server readiness.
The command does not build a graph or load project adapters.

The SDK conformance suite runs the independent Python client against a real
Ozagia process. This does not certify a production Ozma assembler deployment
or enable graph-only inference dispatch.

See [API mappings](api-mappings.md) for explicit, provenance-bearing links
from producer, consumer, and test locations to indexed OpenAPI operations.
