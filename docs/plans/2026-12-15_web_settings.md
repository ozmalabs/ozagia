# Web settings

Settings has three destinations, with scope visible before a person changes anything:

| Section | What belongs here | Where changes take effect |
|---|---|---|
| Personal | Appearance, notification permission, default run and follow-up time limit, security keys | This browser for preferences; the signed-in account for keys |
| System | Workspace, public origin, sign-in mode, write mode, and project registration source | Console service configuration; workspace health and maintenance remain under System |
| Inference | Agent service state and launch model selection | Shared service, subject to operator access |

In [Personal](../../web/src/routes/Settings.svelte), **Default time limit (seconds)**
is saved in this browser. You can override it before sending. Changing it does
not extend an approved run. Check [operator settings](../../web/src/components/OperatorSettings.svelte)
for the deployment and inference controls visible to your account. Project membership and gate/run policy keep their
existing authority and storage. A service running an older protocol-compatible
release is shown as not reporting its model; no model is inferred from a default.

## Shared inference profiles

The launch model selection is now bound where the service supports
`inference_binding`. Team requests show what was bound, and approval refuses
requests queued under another selection. The socket validates the binding
before executing a turn and records it with the turn. A backend default is
bound as a choice to defer to the backend; Ozagia does not report the resolved
model. The host can supply a versioned catalog:

```json
{"schema":"ozagia.inference_profiles.v1","profiles":[
  {"id":"default","label":"Backend default","model":null},
  {"id":"review","label":"Code review","model":"provider/model"}
]}
```

Start the agent service with `serve --inference-profiles PATH --inference-profile ID`.
The catalog contains model identifiers only; provider credentials still come
from the backend. The service loads it at startup. The selected profile ID
and model revision then participate in the existing run binding. Renaming a
display label does not invalidate approval. The web page lists the profiles
and the active revision. A signed-in system operator can review a switch or
rollback, sign in again, and apply it while the service is idle. Prior run
approvals cannot become valid again after rollback. Changes last until service
restart, when the host-configured launch profile applies again.

## Open settings decisions

- Decide whether to add per-profile limits or delegate model selection to a
  project. Provider credentials remain with the backend.
- Design role administration separately from browser preferences. Deploy-time
  network, TLS, and OIDC settings remain in host configuration.
