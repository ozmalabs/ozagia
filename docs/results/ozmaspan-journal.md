# OzmaSpan local SQLite journal

Experimental storage for observations. A trusted host provisions a fresh file in a private
state directory and authenticates the calling principal and the emitting source. For example,
using the synthetic retry fixture from the repository root:

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozagia.core.ozmaspan_journal import Journal
from scripts.ozmaspan_example import events

with TemporaryDirectory() as directory:
    path = Path(directory) / 'observations.db'
    journal = Journal.create(path, {'fixture': 'alice'}, capacity=100)
    first, second = events()[:2]
    rev = journal.append('fixture', 'alice', second)
    journal.append('fixture', 'alice', first)
    reopened = Journal(path)
    assert reopened.replay('fixture', 'alice', 'publish1', through=rev).missing
    assert not reopened.replay('fixture', 'alice', 'publish1').missing
    assert reopened.erase('fixture', 'alice', 'publish1') == 2
    reopened.revoke('fixture', 'alice')
```

## Access and replay

* Each scope has one explicit owner. Supply the authenticated owner on every operation.
  Graph owner, event actor and source fields confer no access. The host must authorize the
  graphs and sources in each scope separately. Anyone who can impersonate an owner or read
  the SQLite file directly is outside this trust boundary. Data is stored in plaintext.
* `BEGIN IMMEDIATE` serializes grant checks, reads, writes and revocations across connections.
  Revocation deletes the grant, rows and tombstones together. Existing handles recheck access.
  Previously returned objects, external caches, exports and backups remain the host's concern.
  An old backup can restore an obsolete grant. Never reuse a retired scope or replace the file
  underneath active callers.
* `append` validates and canonicalizes base, hardware and resource records. `append_many`
  accepts 1–4096 records in one transaction and returns their arrival revisions in input
  order. Any conflict, overflow or causal cycle rolls back the batch. Within a scope, the same
  source/epoch/id and canonical payload return the original arrival revision. A changed
  payload, including a changed occurrence, raises `ValueError`. No implicit eviction occurs.
  A late predecessor can fill a gap; a cycle rejects the entire insert. Missing predecessors
  stay unresolved across occurrences. Revisions count accepted observations within one scope,
  independently of event time, graph revision and aperture generation.
* `replay` rebuilds a `Traversal` through an inclusive revision or the latest arrival. It
  always leaves completeness unconfirmed. Empty histories, malformed rows and invalid
  revisions raise errors. Replay neither executes effects nor authenticates graph pins.
  `records()` retains complete sample envelopes in causal display order. Lock timeouts
  and storage failures propagate to the caller.

## Retention and costs

The host schedules `erase` for whole retained occurrences. There is no automatic TTL.
Erasure removes payloads and source keys from every replay revision and retains the occurrence
ID as a tombstone against late arrivals until revocation. Erasing an unknown occurrence is a
no-op. Deduplication ends with payload retention: a producer must never reassign an erased
source identity to a different occurrence. SQLite secure deletion is enabled; physical
sanitization of storage, journals, snapshots or backups is unverified.

The fixed limits are 32 scopes, 1–4096 retained rows per scope, 65,536 ASCII characters per
canonical payload and 4096 lifetime occurrences per scope including tombstones. Provision a
fresh scope before exhaustion. These logical limits exclude SQLite overhead and temporary
disk usage. Each batch checks capacity and rebuilds each affected traversal once. New
databases index scope, occurrence and revision. Old databases work without the index.
Repeated single inserts for a long occurrence can take quadratic time. This requires SQLite 3.37+ for STRICT
tables. There is no migration, tamper detection, replication or power-loss qualification.

## Local evidence

```sh
.venv/bin/python -m pytest -q -rs tests/test_ozmaspan_journal.py tests/test_ozmaspan.py
.venv/bin/ruff check src/ozagia/core/ozmaspan_journal.py tests/test_ozmaspan_journal.py
```

33 passed, one existing Qt test skipped; Ruff passed. Eight barrier-synchronized writers
using independent connections received revision 1 for one observation. A child process
committed the first observation, then called `os._exit(73)` after reading its uncommitted
second insert. The parent reopened the file, recovered just the first observation and
retried the second at revision 2. This exercises abrupt process termination before commit;
it does not simulate interrupted filesystem writes or hardware failure.

## Bounded load test

Run `python scripts/ozmaspan_soak.py`. The first concurrent run hit SQLite lock contention.
After indexing occurrence history and skipping redundant full-batch checks on identical
retries, four spawned producers filled one scope with 4,096 synthetic hardware observations
and repeated every write. The harness permits up to three retries only on SQLITE_BUSY;
the measured run used zero. Insertion and retransmission took 2.73 s including process
startup (1,500 unique rows/s, 29.70 ms p95 for initial 32-row batches). The file was
3,706,880 bytes. After reopening, all 2,048 reversed counter pairs matched their source
and gave 1 Mbit/s each. Overflow was refused. These are local burst figures; retention
rotation, multi-host failover and continuous service under load remain unqualified.
