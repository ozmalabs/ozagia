# HTTP interface inventory

Static route audit of the current checkout. Console and engine HTTP are
separate services with different authentication and protocol contracts.
The inventory summarizes source behavior; it is not exhaustive runtime
verification. See the [implementation DAG](implementation-dag.md) and
[module audit](module-audit.md).

## Console

`src/ozagia/console.py` handles `GET` and `HEAD` through the read dispatcher,
`POST` through the mutation dispatcher, and rejects other methods with `405`
and `Allow: GET, HEAD`. API authentication is evaluated before route dispatch;
unauthenticated API requests return `401`, and authenticated unknown API paths
return JSON `404` without falling through to the UI (`console.py:3653–3690,
3981–4001`). Successful API reads generally return `200`; errors use a JSON
`ok:false` envelope (`console.py:4574–4587`).

| Method | Path or path family | Access and behavior |
|---|---|---|
| GET, HEAD | `/`, eligible UI deep links | Packaged page, CSP; OIDC may redirect to login; token query can establish a cookie. UI matcher excludes `/api`, `/assets`, and dot segments (`console.py:3993–4029,4292–4314`). |
| GET, HEAD | `/classic` | `302` to `/system`. |
| GET, HEAD | `/<single-file>`, `/assets/<single-file>` | Static allowlisted files; hashed assets are immutable cached; missing, unsupported, traversal or escaping symlink is `404` (`console.py:4292–4337`). |
| GET, HEAD | `/api/session`, `/api/projects`, `/api/goal`, `/api/attention` | Viewer/session data; project selection uses viewer authorization; attention has no query parameters (`console.py:4015–4105`). |
| GET, HEAD | `/api/runs`, `/api/runs/session`, `/api/runs/requests` | Signed-in caller required (`console.py:4106–4121`). |
| GET, HEAD | `/api/runs/events?id=…` | SSE; signed-in and run-view authorization before headers; missing id `400`, stream cap `429`, otherwise `200 text/event-stream`; stream access is rechecked while open (`console.py:4517–4571`). |
| GET, HEAD | `/api/system/settings`, `/api/system/inference`, inference preview endpoints | System access; previews also require writable OIDC assurance; validation errors `400`, unavailable assurance `403` (`console.py:4033–4086`). |
| GET, HEAD | `/api/gate/*`, `/api/webauthn/*`, `/api/site/summary` | Assurance, policy, credential, binding and site payloads; helper-level access and parameter checks (`console.py:4122–4148`). |
| GET, HEAD | `/api/runner-activity` | OIDC system role or authenticated token/runner proxy; unknown project `404`, journal read failure `503` (`console.py:4149–4176`). |
| GET, HEAD | `/api/intent/revision-detail`, `/api/project/intent-events`, `/api/project/return-to-work` | Viewer role scoped to `project_id` (`console.py:4178–4191`). |
| GET, HEAD | `/api/project-registry` | System access and registry-management enabled; otherwise `403` (`console.py:4193–4202`). |
| GET, HEAD | `/api/research/investigations`, `/api/research/view`, `/api/research/investigation`, `/api/research/node` | Research payloads with helper-level access and validation (`console.py:4204–4222`). |
| GET, HEAD | `/api/status`, `/api/apertures`, `/api/view`, `/api/worktree`, `/api/resources`, `/api/testing/plan`, `/api/research`, `/api/files`, `/api/actions` | Registered `_ROUTES`; system access (`console.py:3603–3613,4224–4231`). |
| GET | `/auth/login`, `/auth/callback` | OIDC only. Login redirects and sets short-lived binding cookie; callback validates state, code and browser binding; failures include `400`, `403`, and `503` (`console.py:4446–4477`). |
| POST | `/api/intent/*`, `/api/project-link`, `/api/work/*`, `/api/research/link`, `/api/research/unlink`, `/api/instruction/confirm`, `/api/evidence/*`, `/api/approval/request` | Contributor role scoped to project; same-origin, signed-in caller and OIDC CSRF checks apply (`console.py:3705–3787,1007–1020`). |
| POST | `/api/decision/record` | Approver role. |
| POST | `/api/gate/policy*` | Owner role. |
| POST | `/api/project-registry`, `/api/system/inference/*` | System access. |
| POST | `/api/attention/*` | Signed-in caller; personal attention state. |
| POST | `/api/runs/*` | Signed-in plus run-specific handler authorization. |
| POST | `/api/assurance/*`, `/api/webauthn/*` | Signed-in plus assurance/WebAuthn checks. |
| POST | `/auth/logout` | OIDC caller; origin and CSRF checks, then session cookie expiry. |

Mutations reject query fields other than `token`, enforce same-origin and
configured write policy, require OIDC CSRF, and accept bounded JSON bodies;
chunked request bodies are rejected. Most successful writes return `201`,
preview/unaudited paths may return `200` (`console.py:3705–3840`). The role
map and individual dispatch logic are at `console.py:1007–1020` and
`console.py:3890–3958`.

## Engine HTTP

Engine HTTP is a separate read-only JSON service with bearer auth except for
health. It has no console static routes or CORS handling. Native SDK mode
excludes `/v1/graph` (`engine_http.py:34,70–84`).

| Method/path | Contract |
|---|---|
| `GET /healthz` | `200` liveness JSON, no token. Other methods return `405` with `Allow: GET`. |
| `POST /v1/graph` | Legacy mode only; bearer token; invalid/missing token `401`; valid operation `200`; saturation `503` with retry hint. |
| `POST /v1/ozma/context` | Bearer token; valid context `200`; invalid input `400`; provider repository mismatch `500`; saturation `503`. |
| Other paths | `404`; known endpoint with wrong method `405`. Native mode returns `404` for `/v1/graph`. |
| Other methods, including HEAD | `405`; JSON errors and connection close. |

The engine caps bodies at 64 KiB, validates framing and JSON, and native mode
rejects ambiguous headers and duplicate JSON members. Responses set no-store,
nosniff and read-only headers (`engine_http.py:645–698,758–787`).

## Evidence gaps

- Current tests cover representative console and engine behavior, but not every
  registered route × method × role × response status combination.
- Console SSE framing, heartbeat, bounded stream acquisition, cleanup and
  revocation are implemented but not established by the inspected test set.
- Real reverse-proxy deployment, OIDC expiry during active streams, engine TLS
  and token rotation are not verified here.
- Static path matching and the engine legacy/native method matrix need
  exhaustive boundary checks. This audit did not run tests or live services.

## Route-level contract slice for runtime reconciliation

The first bounded route slice should be `GET /api/status`, because it traverses
the shared API authentication gate and the fallback `_ROUTES` system gate. Its
adjacent cases are:

| Request | Expected result from source/tests | Evidence status |
|---|---|---|
| Token-authenticated `GET /api/status` | `200` with status payload | Existing coverage identified in `tests/test_console.py`; source-inferred here, not rerun in this audit. |
| Token-authenticated `HEAD /api/status` | `200`, empty body, representation `Content-Length` | Existing coverage identified in `tests/test_console.py`; source-inferred here, not rerun. |
| Missing token | `401` before route handler | Shared API authentication branch; existing test reference identified, not rerun. |
| OIDC identity without system role | `403` | Default-deny role test exists; status-path cross-product remains to confirm. |
| `POST` or `OPTIONS /api/status` | `405`; read handler must not run | Shared method dispatch/allowlist; route-focused combinations are not all established. |

This is a proposed evidence slice, not a completed runtime matrix. It can
anchor expansion across the remaining eight `_ROUTES` entries and explicit
dispatcher branches. No route tests were run for this inventory.

The [console route literal inventory](console-route-literals.tsv) extracts 69
literal paths from the GET/HEAD handler, POST allowlist/write handler, and
`_ROUTES` registry, with source line references, dispatch methods, and the
explicit write-role map joined where available. It also records literal text
matches in console tests: 62 paths have a test-file match and seven do not.
Those matches are not proof the test asserts that route's full contract. Nine
fallback routes are marked system-scoped. Prefix/regex routes, path
parameters, helper-level authorization, response codes and runtime behavior
still need reconciliation; this file is a source index, not an exhaustive
route × method × identity matrix.

The seven literal paths without direct `test_console*.py` text matches are the
system settings and inference endpoints (`/api/system/settings`, inference
status, OpenCode status/preview/select, and profile preview/select). This does
not exclude helper-level or indirect coverage, but their HTTP route contracts
need explicit test/source reconciliation.

Therefore this matrix advances D1 but does not close its route/runtime gate.
