# N7 · Pinned Pack reads and durable local Delta review

## Private multi-client review

Provision **once** in a fresh directory under an authorized isolated state
area. The host supplies an authenticated actor and a live `(actor, action)`
grants lookup shared by all processes. Only literal `True` grants access.
Every client needs `read`, which grants the entire store, including file
contents, descriptions, discussions, checks and receipts. Additional grants
are `propose`, `comment`, `review`, `check` and `integrate`. Keep Python
objects, filesystem access, identity selection and the callback host-only.
There is no login service or per-field redaction here.

```python
from ozagia.native_forge import initialize, Client
from ozagia.native_changes import forge_controller

initialize(directory, authorized_path, expected=head, reviewers=['bea', 'cy'])
def connect(actor):  # example host-side bindings for separate sessions
    return Client(directory, actor, authorize=grants)

p = connect('ada').propose({'file:README.md': b'Apple\n'}, base=head,
                           title='Fruit', issue='task:7', session='session:3')
connect('bea').comment(p, 'file:README.md', 0, 5, 'Which variety?')
check = connect('ci').check(p, passed=True, evidence='suite:42')
vote = connect('bea').review(p, approve=True, check=check['point'])
accepted = connect('cy').review(vote, approve=True, check=check['point'])
receipt = connect('host').integrate(accepted)
assert connect('host').view()['base'] == receipt['generation']
controller = forge_controller(stack, connect('bea'))
```

The controller starts in the inbox. Open the proposal ID, then `compare`,
`comment:file:README.md` or `thread:1:file:README.md`. An optional `input`
has string `label` and `value`; send operator text with `submit(value)` and
render its returned view. A new controller comment anchors the whole changed
text (complete previews only); the API supports narrower character ranges.
`resolve` and `reopen` control replies. `approve`, `request` and `integrate`
are separate actions. Refresh after stale operations and inspect the new
state before deciding again. Authoring and check submission use the API.

Each operation acquires the same POSIX advisory file lock, reloads the
canonical Delta feed and verifies point identities and evidence parentage.
Concurrent comments accumulate. Competing ballots against one point have
one winner; the other reviewer must reread. `approve=False` rejects a round.
The author may replace the latest open or rejected round by passing its exact
point as `replaces` and supplying all edits against the integrated base.
Old threads become outdated. Superseded status is a host projection; old
ballots remain in Delta history. A new round starts without checks or votes.
Replacing check evidence after a vote invalidates that round for approval,
even if a later result passes. Resubmit for fresh review. Check evidence is
an independent authorized actor's assertion. No recipes execute.

Provisioning snapshots a verified Pack. The source of truth thereafter is
the private copy, then each receipted Pack. External changes to the import
path are outside this store. Candidates replace existing native byte bindings.
Acceptance advances the protected Delta target only. Integration rechecks
the private base, candidate, exact changed revisions, accepted target, policy,
quorum and current grants. It creates `integrated-<decision>.ozma` with a
no-overwrite hard link from a verified snapshot. The ledger receipt binds
the output, base, generation, decision, target, check and policy. Only a
verified receipt advances the local Pack base. Replay checks the output
again. If interrupted after linking, retry the same decision: the existing
file must verify before recording the receipt. A lost response returns the
same receipt while the round remains current. Later receipts and earlier
ones are available through `view()['receipts']` by proposal ID.

The store requires a trusted owner, local hard links and cooperating writers.
One target and one active proposal chain are supported. Full replay and
verification favor small stores. The protocol handles process restart;
power-loss durability, malicious filesystem writers, automatic orphan cleanup,
cross-host consensus and rollback detection are unproved. A crash before
proposal recording may leave an unreferenced candidate. Divergence blocks
integration; start a new isolated review on a verified fresh base. No target
checkout, Git, remote, production, build or release writes are performed.

## Disposable fixture

`ozagia.native_changes.demo_view()` returns a title and three string-valued
`id`, `label`, `detail` rows. Each call creates a temporary Orchard Pack and
Delta ledger, captures README edits, records a synthetic passing check and one
real Delta ballot, then removes the directory. Generation IDs vary per run.

## Interactive controllers

`native_changes.demo_controller(stack)` and
`native_changes.local_controller(stack, path, at=None, base=None, offset=0)`
use a caller-owned `contextlib.ExitStack`. Keep it alive while interacting.
Render `view()`, pass the selected row ID to `open(row_id)`, and render the
returned projection. `back()` restores the prior page and focus, returning
`None` at the root. Each page registers its own actions. Local mode opens
only the supplied Pack read-only. It starts in the tree or, with `base`, a
comparison to the selected pin. Pages hold 30 bindings, generations or
history entries. Open a tree entry for content, JSON where available,
metadata and history. A deleted diff entry opens the before revision.

Demo walkthrough (row IDs):

1. `inbox` → `change-1` → `compare`; return and open `thread`. Use `reply:cy`,
   `reply`, `resolve`, `reopen`. Preset replies remain available alongside
   typed `submit(value)` replies. Return to the review.
2. `check` → `approve:bea` → `request` records Cy's rejection. `resubmit`
   creates a separate candidate and proposal. Use `comment` for a fresh thread.
3. `fail` blocks approval. `check` → `approve:cy` → `approve:bea` accepts
   the replacement. Return twice and choose `reopen` on the home page.
   Inspect both rounds, their checks, votes and the outdated original thread.

The demo stores synthetic check results and discussion snapshots as ledger
events parented by the current ballot point and preceding fixture event.
`lab.reopen()` rebuilds projections from the ledger feed and verifies the
source and each candidate. Controller reopen also closes cached Pack handles.
All of this data expires when the stack closes. The fixture has one scripted
README thread per round; the lower-level lab supports multiple anchors.

## Read API

```python
from ozagia.native_changes import Browser
from ozagia.integrations.ozma.pack import Package

with Package.open(authorized_path) as pack:
    repo = Browser.pin(pack)  # or Browser.pin(pack, generation_hash)
    points = repo.generations()
    page = repo.tree(offset=0, limit=30)
    readme = repo.view('file:README.md')
    history = repo.history('file:README.md', rep='native')
    if len(points) > 1:
        changes = list(repo.compare(points[1]))
```

Keep the handle open and reuse the pin between pages. `tree` lists logical
paths and representations in binding order. History shows author only from
recorded evidence. The browser uses the bundled Pack catalog (`_seq`,
`generations`) and `pack._diff`; these are internal version dependencies.
Pages contain at most 100 entries; deep offsets may scan preceding entries.
`before` and `after` include metadata separately from the payload hash and
8 KiB UTF-8 preview. Complete texts get unified diff lines; JSON may also get a
formatted preview. Links stay unresolved, missing shared blocks are identified,
and encoded or binary data remains opaque. No renderer executes content.
Treat all returned metadata and text as untrusted data. This API assumes a
trusted host with full Pack read access; it does no viewer authorization or
field redaction. Never expose a raw handle to a restricted viewer.

For application artifacts use `history('release.json')`, pin a release
generation, then call `release('x86_64-linux')`. This explicitly runs the
bundled `verified_binaries` manifest and ELF header checks and reports source
and recipe hashes from `build:source`. It can scan all binaries. Manifest
consistency does not establish publisher identity or executable safety.

## Isolated review API and trace

```python
from ozagia.native_changes_lab import disposable

with disposable() as lab:
    p = lab.propose({'file:README.md': b'Apple\n'}, title='Fruit',
                    issue='task:7', session='session:3')
    lab.comment('bea', p, 'file:README.md', 0, 5, 'Looks good')
    lab.check(p, passed=True)
    vote = lab.review('bea', p, approve=True)
    decision = lab.review('cy', vote, approve=True)
    assert lab.inbox('ada')[-1]['status'] == 'accepted'
```

`Package.snapshot` seeds a separate candidate from a verified fixture head.
`workspace(expected=...)` replaces selected existing bytes. `Changes.propose`
stores package ID, base and candidate generations, changed bindings and
revision hashes, author and link labels in the ledger. Delta target point,
proposal ID and successive ballot points are distinct. `approve=False` closes
the proposal as rejected. Resubmit all desired edits with `replaces=` set to
the rejected point. The proposal chain retains previous decisions. Each new
proposal starts with zero approvals and requires fresh synthetic CI. The check
is scoped to the proposal ID; this lab allows only ballots on that ID. Inline
`discussion` ranges use Python character offsets and the candidate revision.
`resolve` supports reopening; `threads` marks prior rounds outdated.

The two-reviewer test records comments on two files, approval, rejection,
resubmission, stale check and ballot refusal, a revoked voter blocking quorum,
then two valid votes. Only the Delta target advances. A viewer outside the
fixture roles is denied inbox and thread access. Separate tests advance either
Pack before the final vote and verify refusal, unchanged Pack bytes and no new
ballot. A synthetic ELF header fixture checks manifest mismatch detection.

## Local checks

`.venv/bin/python -m pytest -q tests/test_native_changes*.py tests/test_native_forge.py tests/test_ozmapack.py`
passed 22 tests. Scoped `ruff check` passed for the changes and forge modules
and their tests.

`tests/test_native_forge.py` exercises spawned processes, stale ballots,
check invalidation, revoked grants, typed threads, divergence, interruption
between link and receipt, retries, conflicting output and tampered history.
The tests assert unchanged import bytes. Task/session IDs remain labels;
drafts, pending comments and remote publication are outside this proof.
