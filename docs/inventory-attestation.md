# Reviewing an inventory without granting writes

Use `python -IB -m ozagia.inventory_review_cli STATE GRAPH --subject-only` from the
clean deployed checkout. The export reconstructs both reports, checks the runtime
and compares the pinned source of each writer. Recreate it after any change to
the portfolio, gate packet, evidence or runtime. `run` must match even when the
inventory content digest is unchanged.

An independent host supplies a trusted policy outside the event directory. Its
JSON keys are `scope`, positive integer `epoch`, `writer`, `designation`, `review`,
`valid_from`, `expires_at` and `revoked` (a list of revoked ledger points). Each
role contains `principal` and `key` (lowercase hex Ed25519 public key). The host
must authenticate policy provenance and currency, establish distinct identities
and key custody, and supply a trustworthy system clock. Times are Unix seconds.
Never derive this policy from a submission. Use separate identities for the
writer, designating authority and independent reviewer.

The `--events` input is a JSON object with `designation` and `review` OzmaDelta
envelopes signed by the respective policy principals. The first ledger kind is
`org.ozagia.inventory-designation/1` with no parents. The second is
`org.ozagia.inventory-review/1` with only the first point as parent. Both use the
policy scope. Each `ref` contains exactly the exported fields plus `writer`,
`epoch`, `issued_at`, `expires_at` and `decision`. The decisions are respectively
`designate` and `accept_inventory`. Do not include private keys or grants.

Supply `--policy POLICY --events EVENTS --sdk SDK_REPO` instead of `--subject-only`
to compare a pair. This needs Linux bubblewrap, the pinned SDK object and system
Python with cryptography. A successful match is a read-only observation. It never
changes B0, acquires a lease, approves G2, publishes or dispatches. A local policy
file alone cannot establish an independent trust root or detect policy rollback.

## Local authority provider

`ozagia.integrations.ozma.local_authority.LocalAuthority` is a host library.
Install the `outcomes-signing` extra. A trusted host owns the provider object,
callbacks and private directory (0700, outside worker-accessible storage).
Do not expose its Python object, callbacks, signing keys or SQLite files to
workers. All contenders for the same resource must use the same directory,
authority namespace and canonical project/resource names. Protect both
databases against deletion and rollback. A local filesystem snapshot alone
cannot guarantee monotonically increasing fences after storage loss.

1. Each custodian can call `identity()` separately to generate its own Ed25519
   key in memory. Retain it in the custodian's key store; distribute only the
   public hex string. Provision the issuer and trust root independently. The
   issuer, writer, designator and reviewer are distinct principals. The host
   authenticates the writer and other callers before entering this API.
2. Configure `portfolio_callbacks(root, runtime)` for `export` and `stopped`.
   The host supplies `principal()` and a trusted `checkpoint()` returning the
   current `(epoch, delegation_point)` or `None` on revocation. Keep this pin
   outside the submitted data and the local databases. Use a trusted clock.
3. The issuer signs an OzmaDelta `org.ozagia.local-delegation/2` envelope under
   the configured scope, no parents. Its reference contains the exact `policy`
   above, `enrollment` (digest of the four validated role records), `binding`
   from `inventory_attestation.subject(export())`, `project`,
   `resource`, `why`, `operations` (subset of `inspect`, `verify`, `propose`)
   and `ttl` in seconds (1–300). `install(event)` validates it and persists
   the signed delegation, returning its point. Changing any binding requires
   a new epoch. The host cannot infer this event from a chat or work order.
   Supply `enrollment()` to `LocalAuthority` from the independently authenticated
   current role registry, returning the `roles` mapping from the custody check.
   A UID, principal or key change invalidates the grant at use, including active
   leases. Version 1 grants omit the role binding and require fresh issuance;
   do not rewrite or automatically upgrade them.
4. On a host wake, `deliver(consumer, notify)` passes a stable token and a
   notification. Return the token only after durably recording the work.
   A lost acknowledgement replays the token. Deduplicate it at the receiver.
   Notifications have no authority. Schedule expiry checks separately.
5. Each role invokes `decide(role, point=..., evidence=..., signer=..., assess=...)`
   through its authenticated host adapter. `evidence` is a distinct SHA-256
   identifier. The trusted assessor checks the underlying evidence, independence
   and scope and returns the specific decision above, `reject` or `uncertain`.
   It receives the grant, evidence ID and prior designation if present. Keep
   callbacks short and non-reentrant. An objection permanently withholds this
   delegation. Either custodian can `withdraw(point, evidence)` even on pause.
6. As the authenticated reviewer or writer, call `on_wake(sdk_repo)` at
   startup and on outbox change. It consumes a
   pending `inspection_required` through the independently pinned verifier.
   Verification runs outside the writer transaction so withdrawal can proceed.
   Concurrent wakes can repeat verification; only one commits the result and
   publishes the match. Interrupted verification remains pending. A return of
   `None` conveys no authority. For explicit reinspection use `inspect(point, sdk_repo)`.
   The writer can then `acquire(point, operation)`
   and run a short host-selected local callback via `fenced(lease, point,
   operation, callback)`; `release(lease)` in a finally block. Reacquire after
   expiry. A crashed holder blocks takeover until its lease expires. A lease
   is checked at callback entry; external resources need their own fencing.

No operation accepts a task, grants G2 or B3, starts a worker, transfers the
portfolio or authorizes writes to a member. The running watcher does not
automatically install a provider. `scripts/sync_authority_sdk.py SDK --check`
checks the bundled MIT sources at the inventory verifier's SDK revision.
Set `OZAGIA_AUTHORITY_TEST_SDK` to an absolute SDK Git repository containing
that revision to run the isolated signature round-trip in `test_local_authority.py`.

### Graph roles and audited vault custody

For shared-host enrollment use `ozagia.integrations.ozma.role_vault` with
the signing extra. No separate Unix accounts are required. In a trusted
installation, use a new private directory outside the checkout, mode 0700:

```
python -IB -m ozagia.integrations.ozma.role_vault DIRECTORY SCOPE --witness AUDIT_DIRECTORY initialize
python -IB -m ozagia.integrations.ozma.role_vault DIRECTORY SCOPE --witness AUDIT_DIRECTORY enroll ROLE PRINCIPAL
python -IB -m ozagia.integrations.ozma.role_vault DIRECTORY SCOPE graph
python -IB -m ozagia.integrations.ozma.role_vault DIRECTORY SCOPE audit
python -IB -m ozagia.integrations.ozma.role_vault DIRECTORY SCOPE --witness AUDIT_DIRECTORY verify-audit
```

Each custodian enrolls its own `operator`, `designation`, `review` or `writer`
role using a separate high-entropy passphrase (minimum 20 bytes) entered at
the terminal. No key export or password argument is provided. The principal
label alone does not authenticate a person. Independently verify the public
graph and pin its digest and operator public key outside the vault. The graph
links each principal to a scoped role, one permitted record kind and a public
verification key. Changing these relationships requires fresh review.

Preview the exact graph-bound delegation in a trusted operator terminal:

```
python -IB -m ozagia.integrations.ozma.operator_delegation ROOT CONFIG --vault DIRECTORY --witness AUDIT_DIRECTORY --graph-pin GRAPH_DIGEST --principal OPERATOR --operator-key PUBLIC_HEX
```

Use the configuration described below without `principals` or `records`.
The operator name is an assertion checked against the pinned graph. Possession
of the role unlock is required to sign. Review all fields separately, then
use the same command with `--sign-reviewed-digest DIGEST` only for that exact
decision. Enter the passphrase at the hidden prompt, never in command arguments.
The command honors the portfolio and vault STOP/PAUSE markers. It never
installs the output or advances a checkpoint. Do not mix Unix custody arguments
with graph mode. For programmatic callers:

Use `prepare(..., accounts=None, role_graph=vault.public_graph())` with the
configuration below minus `principals` and `records`. Use `issue_vault` for
operator signing; `sign_inventory` accepts `vault`, `graph_pin`, and `unlock`
with no account map or key directory. Supply `vault.public_graph` as the
provider enrollment callback. The host authenticates the principal, checks
STOP/PAUSE, supplies a fresh intentional unlock and an independently reviewed
digest per use. Never compute approval from the incoming request alone.

Private keys are stored as password-encrypted PKCS8. Each enrollment or signing
attempt commits a request before asking for a secret, then records completion
or denial with actor, role, target digest, time and request ID. Investigate
unpaired requests before retry. Public graph and audit reads need no unlock.
Use a second private directory outside the vault for the audit witness.
The host must supply `witness` for every private operation. Before unlock the
vault checks both histories and requires a durable acknowledgment of the new
request. Before returning a result, it requires acknowledgment of the terminal
entry. A missing witness, divergent history or unresolved request holds later
access. `completed` records a successful local key operation; delivery can
still be withheld if the host pauses or changes identity during acknowledgment.
After the witness responds, activation delivery rechecks the SDK lease and
signature delivery rechecks the graph, role principal and exact current
activation. An expired activation still counts for separation of duties.
The audit alone cannot prove a caller received or used a signature. Subsequent
`reconcile()` verifies matching complete histories without signing.

For independent retention pass `witness_channel.RemoteWitness` as the vault
witness. The trusted `connect()` callback returns a fresh, timeout-bounded
TLS 1.3 client stream with host name verification and a dedicated client
certificate. `server_pin()` returns the independently pinned SHA-256 of the
server's DER certificate. The separate witness host calls `witness_channel.answer`
on a mutually authenticated stream with its own `Witness` and `client_pin()`
for the authorized vault certificate. Use one vault and client per witness
scope. Keep both TLS contexts immutable and reject resumed connections.
No service is started by these helpers. Provision and verify retained history
before switching; a nonempty vault cannot initialize a blank peer by reading it.

Only the scope, row count, prefix and final digests, fresh nonce and at most
one audit row cross the channel. The witness checks the previous digest and
row sequence in a write transaction before acknowledging. An exact repeat
does not append twice. Missing acknowledgment prevents delivery. A retained
pending request still requires investigation. These checks cannot establish
independent administration if both stores remain under the same control.

After independent investigation, `reconcile(append=True)` can copy one missing
trailing row, never reconstruct a decision or resolve an interrupted request.
If the witness already recorded the result but the caller lost the response,
inspect the audit and downstream journal before taking any new action.
Separate directories detect unilateral drift; a shared administrator can
change both copies. Provide an independently operated witness for stronger
retention. Never initialize a replacement witness over an existing vault.
This local log covers API operations. Someone with filesystem access can copy
ciphertext or alter a local log. Retain independent audit copies and protect
the unlock path; this backend cannot guarantee logging of direct file access.
No enrollment, operational grant or automatic activation occurs on import.

### Assuming a role and separating checks

Role principals identify signing positions. An agent is a separate identity.
The graph records `checks` edges between the reviewer and writer, reviewer and
designator, and designator and writer. The operator remains outside agent
assumption. The vault enforces conflicts in either direction for the lifetime
of a scope, including after release, restart, and changes of session. Re-pin
the graph after reviewing these edges; earlier graphs cannot be used unchanged.

Bind `Vault.agent()` to an authenticated SDK context with `agent`, `controller`,
`session`, sorted nonempty `lineage` roots and `expiresAt` in Unix milliseconds.
Include the stable agent ID across all
sessions and credentials. Never use an agent-supplied name, role, PID, session
or model as identity. Map aliases to one ID. `eligible(agent, role, epoch)`
must return an independently authorized expiry in milliseconds. `control()`
supplies `epoch`, `graph` pin, `control` revision, `maxTtl` and `expiresAt`.
No agent callback
means no agent assumptions are possible. Keep the human operator context
separate (`agent()` returns `None`). Use one shared vault and witness per
scope. A separate vault cannot detect assignments made elsewhere.

Call `assume(role, graph_pin=current_pin, ttl_ms=duration, request_id=id)`
and retain the returned SDK receipt in the authenticated session. Supply it
through `activation(role)`. To renew before expiry, call
`renew(receipt, graph_pin=current_pin, ttl_ms=duration, request_id=renewal_id)`.
Keep the returned revision. A lost response can be recovered with the same
request ID and exact inputs while that revision is current. Old revisions
cannot authorize operations. Finish and release resource leases before renewal;
reacquire them under the new revision. Call `release(receipt, request_id=release_id)` at
handoff. One active agent holds each role. The witnessed history retains
previous assignments. Preserve `role-leases.sqlite` with the vault; never
reinitialize it to bypass missing history. The SDK retains controller, agent
and lineage exclusions after expiry. Earlier unbounded vaults require an
independent migration review before use. `assumed_principal(role, pin)` resolves the effective
principal for the authenticated holder. Pass `holder=vault.holder` to the
graph-backed provider. Decisions and independent inspection recheck the same
assignment across verification. Writer leases bind to the exact assignment
receipt. Releasing and reclaiming the role invalidates the previous lease;
release the resource lease before handing over the role. An independently
authorized different agent must assume each checking role. The vault cannot
establish agent independence if the host lets an agent mint new identities.

`ozagia.integrations.ozma.role_session.RoleSession` supplies `agent`, `control`
and `eligible` callbacks for the vault. The host passes an `authenticated()`
callback returning an opaque non-bearer session reference and a `registry()`
callback returning the current authority graph. `checkpoint()` must return
the independently authenticated digest of that graph. Never take the pin
from the session or derive it from the submitted registry. Each registry
change requires a higher policy epoch and invalidates earlier role leases.
Create a fresh `RoleSession` after authentication or checkpoint changes. Its
callbacks refuse to combine identity and policy from different snapshots.

The registry has `scope`, `epoch`, `graph` (vault graph pin), `maxTtl`,
`expiresAt`, `sessions` and `agents`. Session references map to `agent` and
`expiresAt`. Agent IDs map to `controller`, `parents`, `roles`, `generation`
and `expiresAt`. Roots have generation zero; descendants must have strictly
higher generations than every parent. All times are Unix milliseconds except
`maxTtl`, a duration in milliseconds. A child inherits the identity exclusions
and expiry limits of every ancestor. The registry must retain provenance
through handoff; deleting a parent holds the descendant. The host remains
responsible for authenticating agents and enrolling truthful relationships.

Ordinary vault reconciliation also replays SDK role transitions. It compares
the identity exclusions, current generations, activations, request results
and minimum observed policy epoch and time against the retained records.
Distinct completed vault operations must agree with SDK transition counts
per actor, role and action. A unilateral restore or a partial commit across
the two databases can block the affected vault. Preserve both databases and
the witness for independent investigation. Never recreate missing history
from the current agent list. The witness records request targets, not every
SDK receipt field; this check cannot authenticate coordinated replacements
of the local databases. Keep both under exclusive trusted host control.

Before B0 enrollment, the trusted host can call `role_session.inspect_team`
with a mapping of `designation`, `writer` and `review` to three authenticated
`RoleSession` channels, plus `scope`, public `graph()`, independently trusted
`graph_pin()` and `stopped()` callbacks. It checks common registry and graph
pins, role eligibility, distinct sessions and disjoint agents, controllers
and ancestry twice. It returns a team digest and the earliest expiry without
unlocking keys. Keep the operator separate. This diagnostic cannot validate
the host's identity assertions or historical participation, reserve roles,
or substitute for the SDK lease checks at acquisition and use.

For certificate-based agent identity use `role_channel.server_context` with
a dedicated operator-controlled client CA and a host certificate. Each agent
keeps its own TLS private key, separate from role signing keys. Clients must
verify the host certificate and name. The coordinator accepts a full TLS 1.3
handshake and retains the server socket and immutable context for just that
channel. Pass the socket and original context to `role_channel.peer_identity`.
Its return value supplies `authenticated` to `RoleSession` or `LeasedSession`.
Process only requests from that same channel; discard the adapter on EOF,
disconnect or checkpoint change. No listener starts on import.

The host passes `scope`, `registry_pin()`, `stopped()`, and independent
`directory()` and `checkpoint()` callbacks. The directory has exactly
`schema` (`org.ozagia.role-peers/1`), `scope`, `registry` (session registry
digest), and `peers` (lowercase SHA-256 of DER SubjectPublicKeyInfo to unique
session reference). The checkpoint is its independently authenticated digest.
Revoke by withdrawing the checkpoint, closing channels and rotating the
registry epoch. Check controller and parent provenance separately; possession
of different TLS keys alone does not prove independent control.

For a one-shot writer notification, `role_channel.sdk_wake` owns the accepted
stream until close. Pass trusted `LeasedSession` constructor settings in `host`
and the current writer receipt digest in `expected`. The host sends a fresh
`org.ozagia.sdk-wake/1` challenge and accepts exactly `{"wake": challenge}`
using the custody protocol's length-prefixed JSON frames. The client cannot
choose a role, operation, delegation or receipt. The host recovers the lease
and drains the local notification. Results stay on the host. A disconnect
before the reply prevents recovery. After the reply, durable host state
determines completion; a closed connection does not roll back work.

`ozagia.integrations.ozma.leased_session.LeasedSession` composes the pinned
registry, graph role vault, witness and installed local authority. Construct
one host-side instance per authenticated session and role. Keep the object,
review lookup, assessor, unlock and execution callbacks inside the trusted
host. Callers must never select identity, supply executable callbacks or
provide their own receipt. `acquire` returns a digest for subsequent calls;
it is not a bearer capability. After restart call `recover` with the last
acknowledged receipt digest and the same authenticated context. A lost
acquisition reply can be reconciled with the exact same request ID. An expired or superseded
receipt must not authorize work. `decide` requires an independent assessor
and a detached exchange. `sign_reviewed` checks the installed delegation,
current role and custodian's exact reviewed request before and after signing.
Only the reviewer can `inspect_pending`. `local_review` scopes a writer's
short host-selected inspection, verification or proposal to a resource lease
and releases it on return. Never dispatch a member edit through this API.
Supply a stable `request_id` and the `subject` SHA-256 of the exact inputs,
including the operation implementation and its arguments. The host callback
returns only the SHA-256 of its retained result. A fenced intent commits
before invocation. A second fenced transaction records the outcome. Retrying
the same request under the same role revision returns the original digest
without invoking the callback. A missing outcome requires independent
reconciliation; never replace the request ID to force a retry. Expiry or
revocation before result publication can leave such an unresolved intent.

For the bounded B0 check, the host calls `inspect_sdk_inventory(handle, point)`
on the writer session after independent inspection. The installed delegation
must allow `inspect` on `sdk` / `inventory`. The method derives a stable
request from the delegation point and binds the inventory subject and source
hashes of the session and inventory readers. Run from an immutable, trusted
installation. It reopens the writer comparison and checks its result digest
even on replay. A new role revision cannot replay the prior request. This
check covers the B0 writer inventory only; it grants no SDK edit or acceptance.

For an explicit change of role holder, retain the exact previous receipt,
release it, then acquire the same role under a different authenticated
session. `role_transfer.inspect_transfer(vault, previous, current,
graph_pin=current_pin, ttl_ms=requested_duration)` checks the successor's
active receipt, consecutive SDK generations, intervening release, request
fingerprints and matching witnessed release and assumption. Run it before
the successor renews. The registry and graph must remain unchanged and the
two holders must have disjoint provenance. Returning to the previous agent
requires a new release and a new claim. Expiry alone earns no release credit.
This is a point-in-time role check, not a resource fence, task transfer,
independent identity certification or B6 acceptance.

With `LeasedSession`, keep only the predecessor digest and the successor's
acquisition duration. After `recover` call `inspect_transfer(handle,
previous=predecessor_digest, ttl_ms=duration)` on the successor session.
The host resolves the prior receipt from the SDK journal and rechecks the
current handle before returning. This does not reissue a completed inspection.

Call `writer.on_sdk_wake(handle)` on startup or after `inspection_matched`.
The host finds the current delegation in its own outbox. Other projects,
resources, withdrawn grants and completed inspections produce no work.
The writer saves the result and `sdk_inventory_completed` notification in
one fenced transaction. Before returning `None` on a repeated wake, the
host checks the current grant, reconstructs the reported result from its
binding and the recorded subject, and compares the notification and stored
outcome. An orphaned or conflicting notification stops the operation for
reconciliation, including on direct inspection. These checks assume trusted
local storage; they cannot authenticate coordinated rewrites of both records.
A matching saved
result without a notification can supply the missing event only if the input
hashes and role revision still match. Publication failure leaves an unresolved
intent for independent reconciliation. This API does not start a service.

### Alternative: operator root and separate Unix custodians

Prepare an operator-controlled, authenticated JSON map from `operator`,
`designation`, `review` and `writer` to four distinct nonzero numeric UIDs.
The operator role is the trust anchor; none of the accounts needs Unix root.
Use accounts without shared login credentials, writable parent directories,
shared key storage or permission to impersonate each other. Keep operator
materials outside agent access. Each custodian independently runs:

```
python -IB -m ozagia.integrations.ozma.authority_custody /absolute/accounts.json ROLE /absolute/private-dir --accounts-sha256 OPERATOR_PIN --create
```

Obtain `OPERATOR_PIN` (SHA-256 of the exact map bytes) directly from the
operator over an authenticated channel independent of the supplied file.
The existing directory must be owned by that account with mode 0700. The
command creates a raw 0600 key once. Omit `--create` to recover the public
export. Never forward the key file. If creation is interrupted, investigate
the original file before rotation. The operator authenticates each public
export separately and pins the operator public key outside the event store.
`authority_custody.enrollment(accounts, principals, records, operator_key=pin)`
checks the four exports for consistency only. A UID in JSON cannot authenticate
a peer. The host must authenticate requests and enforce the configured UID
mapping. This preflight creates no accounts, signs no grant and starts no service.
On Linux, use `peer_principal(connection, accounts, principals)` with a direct
accepted Unix stream and host-pinned maps for the provider's principal callback.
It reads kernel peer credentials at connection time. Never proxy, pool or pass
these connections between principals. Use the same trusted UID namespace.

### Detached inventory decisions

For isolated roles, pass `detached=exchange` instead of `signer` to `decide`.
The trusted transport sends the role, delegation point, evidence digest and
exact proposed OzmaDelta record to the authenticated custodian. The custodian
checks its own current delegation, inventory binding, parent, evidence and
decision, then supplies the independently reviewed request digest to
`authority_custody.sign_inventory`. Never derive that pin from untrusted
input alone. Only the signed envelope returns. No private key crosses the
process boundary. `authority_custody.exchange` checks the direct Linux peer UID
before sending on a dedicated connected socket. Both directions use a four-byte
big-endian length followed by at most 65536 bytes of UTF-8 JSON. The host
supplies a fresh connection per request. The custodian must authenticate the
requesting host. This API does not start a listener or authenticate a proxy.

Bound transport time to the grant TTL. No database write lock is held during
exchange. A conflicting record, change of principal, expired response or
withdrawal prevents publication. A lost reply after commit reopens the
existing decision. Interrupted communication before commit leaves no local
decision; reconcile with the custodian before resubmission. The signature
covers the existing inventory record only. The delegation and evidence IDs
are request context and must be checked separately by both parties.

`authority_custody.answer` handles a single connected stream in the custodian
process. Pin the coordinator's Unix UID independently of requests, separate
from all four custodians. It must have no read access to their key directories.
`reviewed()` takes no request arguments. It returns a locally authenticated
`delegation` record, the independently checked designation `parent` point
(`None` for designation), and `reviewed_digest` of the exact request, or
`None` on a hold. The handler checks this evidence before signing and again
before releasing the response. It enforces the original record's expiry and
TTL even if the socket deadline is later. The host supplies trusted Unix
seconds, authenticated configuration and the connection; no daemon is installed.

### Operator delegation preview and issuance

Use a trusted, reviewed installation and interpreter under the operator's
account. Never run code writable by workers in that account. Use an absolute
coordination root with read access to the deployed portfolio evidence. If
the operator cannot independently read the inventory, hold issuance.

```
python -IB -m ozagia.integrations.ozma.operator_delegation ROOT CONFIG ACCOUNTS --accounts-sha256 PIN --operator-key PUBLIC_HEX
```

`CONFIG` contains `principals` (role to principal), `records` (the four
independently authenticated public exports), `scope`, `epoch`, `valid_from`,
`expires_at`, `revoked`, `project`, `resource`, `operations`, `ttl`, `why`
and `binding` (the exact current `--subject-only` export). The default command
prints the full proposal and its review digest. It never opens a signing key.
Check the account mapping, role custody, scope, restrictions, times, revocations
and current inventory independently. Never pipe the preview digest into signing.
For an explicitly reviewed proposal only, supply both `--sign-reviewed-digest`
and `--key-directory` to emit the signed delegation on stdout. Protect the
output. Keep the trusted current epoch and point outside the submission, advance
them through the operator's checkpoint procedure, and never reuse an epoch
for another decision. Signing does not publish a checkpoint, install policy,
accept the inventory, grant dispatch or create any service.
