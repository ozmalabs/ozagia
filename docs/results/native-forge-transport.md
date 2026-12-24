# Shared review rehearsal: loopback RPC

`native_forge_transport.connect(stack, client)` takes a trusted local fixture
`native_forge.Client`. Each controller gets a dedicated listener on an ephemeral
`127.0.0.1` port and a fresh in-memory HMAC key. Closing its `ExitStack` stops the
listener and joins the server thread. Reopening an identity reads the same
temporary ledger through a new listener. Ada's proposals and CI checks stay local.

The host binds the actor before accepting requests. Bea and Cy can read, comment
and review; the host can read and integrate. These grants also require the
fixture's live authorization. The real Client checks the ledger, voters, CI,
Pack and receipts under its existing file lock. Concurrent votes on one point
require the losing reviewer to refresh and decide again.

Before binding, the fixture uses the system `openssl req` command (requires
`-addext`) to create two one-day self-signed P-256 certificates in a private
temporary directory. Python `ssl` loads the keys and certificates, then the
directory is removed. Setup failure aborts the connection. Each side trusts
only the other side's certificate for this listener. The client checks the
server's `127.0.0.1` IP address, and the server requires the client certificate
before sending a challenge. The server allows two seconds for the TLS handshake.
Reopen the controller to get fresh credentials after expiry.

Each TLS connection carries one JSON request and reply. A fresh server challenge
binds the HMAC-SHA256 request tag to that connection; the reply authenticates
the request tag and result. Frames have a four-byte length, 32-byte tag and
bounded body (16 KiB request, 1 MiB response). Each listener processes one
connection at a time with a two-second request read deadline. Only `view`,
`require`, `review`, `comment`, `reply`, `resolve` and `integrate` have dispatch
cases. No endpoint, path, grants or arbitrary callable comes from the wire.
The controller opens read-only diffs under the locally supplied root using
validated proposal IDs and verifies the expected generation.

This is a same-process fixture with mutually authenticated TLS. Anyone using
the rehearsal can choose any of its three identities. It provides no user login,
OS isolation, remote service or production writer. A lost reply can follow a
committed action; refresh before retrying. Large histories can exceed the view
limit. Socket deadlines do not cancel ongoing ledger operations.

Run `.venv/bin/python -m pytest -q tests/test_native_forge_transport.py` for
plaintext rejection, missing and foreign certificates, key cleanup, setup
failure, identity and HMAC key mismatch, malformed frames, role and method restrictions,
unsafe diff IDs, controller discussion, reconnect, racing votes and integration.
