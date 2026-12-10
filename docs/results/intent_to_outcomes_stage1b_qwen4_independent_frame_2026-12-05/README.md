# Stage 1B Qwen4 independent frame replication

This registered exploratory independent-task frame replication is **inconclusive**.
The preregistered A/B task frame and order were executed once, but all six
native sessions failed before generation. The local Qwen4 server rejected the
request because its chat template had `enable_thinking=true` while the service
was configured with `reasoning_effort=off`. Every run reports zero model steps,
zero tokens and zero tool calls. The 0/6 checks are consequences of the broken
fixture remaining unchanged; they are not model failures or a measured frame
effect.

The registration explicitly disallows retries and replacements. This run is
preserved as failed infrastructure evidence and will not be rerun under the
same registration. Any new study run requires a new registration, fresh hashes,
and the corrected request configuration before dispatch.

## Evidence

- `artifacts/registration.json` and its SHA256 file preserve the preregistration.
- `artifacts/PRE_DISPATCH_SHA256SUMS.txt` records the frozen input hashes.
- `artifacts/run.json` and `artifacts/run.md` preserve the run summary.
- `artifacts/logs/` contains the raw per-session requests, errors, outputs,
  fixture checks and native summaries copied from the original `/tmp` run.
- `artifacts/hidden-validation.json` records the hidden check; it validates the
  broken-worktree state and is not a model outcome.
- `artifacts/compatibility-smoke.json` records a separate one-token provider
  compatibility smoke; it is not a study trial.

## Recovery

The native driver now supports `OZAGIA_NATIVE_CHAT_TEMPLATE_KWARGS`, a JSON
object passed as `chat_template_kwargs` on each completion request. The value
is forwarded by the eval driver and is removed from the tool shell's
environment. For this local Qwen4 service, the intended setting is
`{"enable_thinking": false}`. Validate this with a separate minimal
compatibility smoke first. Do not dispatch a new registered frame until that
smoke succeeds and the new registration binds the updated driver and request
configuration by hash.
