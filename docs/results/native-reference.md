# N0/N8 · Offline inference routing comparison · 2026-12-24

The [native workspace comparison protocol](../plans/2026-12-24_native_intent_workspace.md#comparison-and-testing-protocol)
asks which deployment actually receives a request. **Both selected the same
destination or refused in four cases. On an unexpected HTTP 503, LiteLLM
retried via the backup; Ozagia retained the reservation for reconciliation.**
This is a scripted SDK comparison. It supplies one reference for N0 and N8;
release qualification and the user study remain open.

## Observed requests

Each cell lists POSTs in order and the result. P = local primary, B = local
backup, R = simulated remote. All three paths used the same ephemeral loopback
server. The server checked the model and messages, returned 503 for each
failed deployment, and echoed the successful deployment in the completion.

| Fixture | LiteLLM Router | Ozagia inference mesh |
|---|---|---|
| Healthy | P → P returned | P → P returned |
| P down | P, B → B returned | B → B returned |
| P and B down, remote permitted | P, B, R → R returned | R → R returned |
| P and B down, local only | P, B → service unavailable | zero POSTs → no eligible offer |
| P advertised healthy, returns 503 | P, B → B returned | P → unknown outcome, pending |

Two runs in separate venvs produced identical traces. Per run: **5/5 expected
traces per product**, 10 LiteLLM POSTs and 4 Ozagia POSTs. Of four cases
allowing a successful completion, LiteLLM completed 4/4 and Ozagia 3/4.
Neither sent a local-only request to R. The pending case is an unresolved
request, counted as incomplete. The fixture never settles it manually.

**Configuration matters.** LiteLLM had three single-deployment groups, zero
same-group retries, and one ordered fallback list for P. For local only the
operator omitted R from that list. This checks one configured path, without
testing global enforcement or direct requests for R. Ozagia had three offers
of one model, latency-only ranking, a shared pool and account, and host
`local_only=True` in the restricted case despite caller `local_only=False`.
For known failures the fixture marked Ozagia offers disabled **before**
selection; LiteLLM learned of outages via POST. The different information
explains the request counts. Only the last row compares an unannounced
failure. Ozagia's injected dispatch adapter lets the HTTP error propagate
to the mesh, which treats dispatch exceptions as uncertain effects.

**Ozagia-only checks.** Five previews produced zero POSTs and zero usage rows,
including the denied preview. Each admitted request reserved the entire
three-unit synthetic account budget (two input tokens and one output token).
Three settled at three units; one remained reserved. A second principal was
denied in all four cases with no extra POST or ledger row. Both principals
had permissive fixture authorization, admission and offer access. This tests
sequential shared accounting; concurrent races and LiteLLM budget behavior
were outside the comparison.

## Replay from the Ozagia root

Use a disposable directory and CPython 3.14.8. Initial wheel acquisition needs
PyPI or a populated cache; add `--offline` to `uv pip install` for cached
replay (verified in the second venv). No project installation is needed.

```sh
set -eu
d=$(mktemp -d /tmp/opencode/native-reference.XXXXXXXX)
trap 'rm -rf "$d"' EXIT
uv venv --python 3.14.8 "$d/venv"
uv pip install --python "$d/venv/bin/python" --index-url https://pypi.org/simple \
  --only-binary :all: -r scripts/native_reference_requirements.txt
env -i TMPDIR="$d" "$d/venv/bin/python" -IB scripts/native_reference.py
```

Expected 503s can produce LiteLLM error logs on stderr. Check stdout and exit
status. The script uses an empty environment, temporary home, fresh SQLite
database and Router per case, bundled cost map, an inert SDK placeholder,
and a Python audit hook restricting DNS and socket connections to the stub.
No blocked attempts were recorded. No live inference, accounts, service tier
or region applied. No randomized inputs; the synthetic fixture lives in the
script. No cache warming or timing measurements were performed.

- Linux x86-64, Ryzen 9 5900X, CPython 3.14.8, LiteLLM 1.82.6, OpenAI SDK 3.76.1, HTTPX 0.29.0.
- Checkout HEAD `addab0ec95635c08068ab6a13d0a12e8bb677101`; imported working-tree `_delta/inference_mesh.py` SHA-256 `c3bfce0140a47c189d654695ca6c893776cf52829b774e487e8a383533c03355`.
- [Script](../../scripts/native_reference.py) SHA-256 `26fd86bf19011bf62dc9cafc87925a4a1d9518726b0c23b0faeaeec55a305f6b`; [version pins](../../scripts/native_reference_requirements.txt) SHA-256 `98d235c93b1158fb9d4695a04c41963595b24255cc8450e98914d3dab348dad5`.

No human configuration effort, console/CLI usability, cooldown recovery,
production transport, other reference products or large workspace fixtures
were measured. These results establish no UI parity or performance ranking.
