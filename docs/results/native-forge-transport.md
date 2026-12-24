# Shared review rehearsal: loopback RPC

The rehearsal UI calls `native_forge_process.connect_fixture(stack, root, actor)`
for Bea, Cy and the integrator. Each controller starts a fresh Python child with
`-I -m ozagia.native_forge_process` (requires an installed or editable package).
The child creates its own `native_forge.Client`, binds an ephemeral `127.0.0.1`
port and generates a fresh HMAC key. A private socket pair carries the trusted
fixture root, actor and temporary TLS directory to the child and returns the
port and key after the listener is ready. Startup has a five-second readiness
deadline. No key is passed on the command line. Ada's proposals and CI checks
stay local. Reopening an identity reads the same temporary ledger.

Closing the controller's `ExitStack` closes the control socket. The child
finishes any active request, sees EOF and exits, including on parent loss.
Normal cleanup waits up to ten seconds before killing and reaping a stuck
child. A lost owner causes a connection error; the UI discards the controller
and returns to identity selection without replaying the action or switching to
local writes. A lost reply can follow a committed action; check history before
retrying. Forced termination can interrupt an operation.

The host binds the actor before accepting requests. Bea and Cy can read, comment
and review; the host can read and integrate. Only the disposable process path
uses these fixed grants alone. `native_forge_transport.connect(stack, client)`
keeps its in-process server thread and additionally requires the supplied
Client's live authorization on every check, including after revocation.
The real Client checks the ledger, voters, CI,
Pack and receipts under its existing file lock. Concurrent votes on one point
require the losing reviewer to refresh and decide again.

Before binding, the fixture uses the system `openssl req` command (requires
`-addext`) to create two one-day self-signed P-256 certificates in a private
temporary directory. Python `ssl` loads the keys and certificates. The parent
removes the directory once the child has loaded the server identity and
reported readiness, or on startup failure. Each side trusts
only the other side's certificate for this listener. The client checks the
server's `127.0.0.1` IP address, and the server requires the client certificate
before sending a challenge. The server allows two seconds for the TLS handshake.
Reopen the controller to get fresh credentials after expiry.

Each TLS connection carries one JSON request and reply. A fresh server challenge
binds the HMAC-SHA256 request tag to that connection; the reply authenticates
the request tag and result. Frames have a four-byte length, 32-byte tag and
bounded body (16 KiB request, 1 MiB response). Each listener processes one
connection at a time with a two-second request read deadline. Only `view`,
`diff`, `require`, `review`, `comment`, `reply`, `resolve` and `integrate` have dispatch
cases. No endpoint, path, grants or arbitrary callable comes from the wire.

`Client.diff(expected, offset=0)` is the same read operation locally and over
RPC. The owner looks up the proposal by its current Delta point under the
ledger lock. A vote changes that point; stale requests fail. Earlier rounds
remain readable at their own recorded points. The owner verifies the candidate
Pack identity, generation and exact base-to-head revision list before projecting
from the same open handle. The caller supplies only the point and an integer
offset into the changed bindings. Each page carries up to four changes, with
8 KiB previews per side and up to 32,768 characters of diff detail per change.
The response frame limit still applies. Binary and partial previews cannot be
used as new comment anchors.

The reviewer and integrator RPC clients retain no ledger root. Their controller
checks the returned bindings and revision IDs against the displayed proposal.
Opening a change shows its before and after previews; there is no tree, history
or arbitrary resource lookup. The trusted launcher still provisions the local
fixture and passes its root to the owner over the private control socket.

This is a same-user fixture with mutually authenticated TLS. Anyone using
the rehearsal can choose any of its three identities. It provides no user login,
OS isolation, remote service or production writer. Large histories can exceed the view
limit. Socket deadlines do not cancel ongoing ledger operations.

Run `.venv/bin/python -m pytest -q tests/test_native_forge_transport.py tests/test_native_review_rounds.py` for
plaintext rejection, missing and foreign certificates, key cleanup, setup
failure, identity and HMAC key mismatch, malformed frames, role and method restrictions,
unsafe IDs, stale and revoked diff reads, pagination, candidate substitution,
review through integration with parent Pack and ledger access disabled,
controller discussion, owner death, cooperative exit, dropped
vote replies, reconnect, racing votes and integration across distinct processes.
