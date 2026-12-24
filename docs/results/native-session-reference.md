# N8 · Local agent session comparison · 2026-12-24

Ozagia agent service (protocol 1) and Codex CLI 0.178.0 both resumed the
older of two sessions by ID. The next model request contained that session’s
original question and reply marker. Neither product mixed the two tickets in
the requests observed here.

## Reproduce

From the Ozagia checkout on Linux, with its editable install in `.venv` and
the Codex CLI executable on `PATH`, run:

```sh
.venv/bin/python scripts/native_session_reference.py
```

The script creates separate disposable homes, projects, state and temporary
directories. It passes an allowlist of environment variables to each child,
sets proxies to a closed loopback port except for localhost at `127.0.0.1`,
and serves canned responses on an ephemeral IPv4 loopback port. No login,
API key, live inference or tool execution is required. This is application
configuration, not OS-level network isolation.

## Observations

| Action | Ozagia | Codex |
| --- | --- | --- |
| Open A for `amber-417`, then B for `blue-923` | Different session IDs; B request contained only B’s marker | Different thread IDs; same marker check passed |
| Reopen A by ID with `followup-651` | Same ID; planner received A’s first prompt, `scope-713` and follow-up | Same ID; Responses input contained the same three markers |
| Retry A’s first turn ID before continuing | `duplicate: true`; list after continuation showed A: 2, B: 1 | No corresponding retry or list check attempted |

The run passed with three POSTs per product. The fixture returns fixed reply
markers by request order regardless of input. The script checks the actual
inbound prompts for all six known markers and verifies each saved plan or
completed assistant message. It does not score generated answers.

Ozagia used a fresh `AgentService` instance per turn in one process, calling
`handle` directly. The real workflow and plan parser ran; the script replaced
`Coordinator.structured_turn` with a `/plan` HTTP adapter. Each plan required
external access so the workflow stopped before dispatching workers. Codex ran
as three separate `exec --json` processes, the third using `resume ID`, with
a custom Responses provider at `/v1/responses` and a read-only sandbox.

This covers short-session persistence and selected context across a switch.
It leaves Ozagia socket and process recovery, long-history retention,
concurrent clients, UI discoverability, human comparison and independent N8
sign-off open.
