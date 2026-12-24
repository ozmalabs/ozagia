# N7 · Receipt-bound Git publication rehearsal

```python
from contextlib import ExitStack
from ozagia.native_forge_publication import rehearsal

with ExitStack() as stack:
    controller = rehearsal(stack)
    preview = controller.view()
    published = controller.open('publish')  # after operator confirmation
    verified = controller.open('reconcile')
    assert controller.back() is None
```

The root page exposes `title`, `rows`, `show_details` and `reviews` keyed by
action ID. The host presents the review and confirms the action before `open`.
The fixture creates an Orchard Pack, seeds a fresh private bare repository,
then uses `native_forge.Client` for Ada's proposal, synthetic CI, Bea's and
Cy's approvals and host integration. Until `publish`, `main` still names the
original README. Closing the stack removes all fixture data.

## Host protocol for disposable stores

1. Follow [private forge provisioning](native-changes.md). Use only synthetic
   native `file:` byte resources with matching `path` and `git_mode` metadata
   (`100644` or `100755`). Links, other bindings and `local_only` files are
   refused. Give the publishing identity `read` and `publish`.
2. Before proposing, save `expected = provision(publisher)` from
   `ozagia.native_forge_publication`. This creates `orchard-rehearsal.git`
   under the private store. The seed commit binds the verified source tree,
   package and generation. Existing destinations fail creation.
3. After explicit integration, call
   `publish(publisher, integration=receipt['point'], expected=expected)`.
   Keep both inputs for retries. The integration point differs from the vote,
   generation, proposal and Git IDs. The locked forge session replays Delta,
   verifies the integrated output and revisions, and validates the current
   decision, target, policy, check, quorum and live reviewer, checker,
   integrator and publisher permissions. The seed is reconstructed to reject
   an operator substituting a newer upstream OID. Only the latest accepted
   round with exactly one integration in this store qualifies.
4. Git stores the publication receipt in the commit message as canonical JSON.
   It includes the integration receipt, publisher, reviewers, package, tree,
   exact parent and protected ref. The API adds `commit` to the result. A fixed
   fixture identity and time allow reconstruction from the same inputs. Git
   checks object integrity before the single `update-ref --no-deref` compare
   and swap. No separate success journal needs to catch up with the ref.
5. After interruption reconnect a `Client` as the same actor and repeat step 3.
   An exact published tip returns the same receipt without advancing again.
   A different tip raises `StalePublication` with base/current/proposed IDs,
   even if its tree matches. Preserve the divergent store for inspection and
   start a fresh rehearsal and review. Missing refs, permission changes,
   changed config and invalid evidence fail closed. A failed attempt may leave
   unreachable Git objects in the disposable repository.

## Limits and checks

Protection applies to this host operation. The same trusted-owner and
cooperating-writer assumptions as the forge apply. There is no server-side
branch ACL, transport, push, checkout, production destination or release writer.
Git runs with isolated environment, hooks disabled and no allowed protocols.
Use a small POSIX fixture with Git on the system path and ordinary loose refs.
The implementation uses private forge session APIs, reads individual blobs
into memory and scans the repository. It assumes stable grants during the
final ref update. Rollback detection, malicious local writers, power loss,
multiple integrated rounds and reconciliation after subsequent changes are
outside this proof. Keep the fixture private: the commit includes review IDs.

`tests/test_native_forge_publication.py` exercises stale upstream and an actual
competing update between observation and CAS, revoked grants, damaged output,
wrong points, supersession, configuration isolation, a different receipt with
the same tree, and a spawned publisher exiting immediately after CAS. Recovery
checks the README, parent, receipt and exactly two reachable commits including
the seed.

Local run with Git 2.43.0: 35 passed in 14.54 s via
`.venv/bin/python -m pytest -q tests/test_native_forge_publication.py tests/test_native_forge.py tests/test_native_changes*.py tests/test_ozmapack.py`.
Scoped `ruff check` passed for both modules and the new test file.
