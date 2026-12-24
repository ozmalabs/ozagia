# Shared review: competing revisions (cycle 18 M)

Run from the Ozagia checkout with an editable install, POSIX file locks and
OpenSSL supporting `req -addext`:

```sh
.venv/bin/python -m pytest -q tests/test_native_review_race.py
```

The test process owns a temporary Harvest workspace. Seven spawned Python
processes connect to seven identity-bound listeners in that owner on
`127.0.0.1`: two Ada clients, Bea, Cy, fixture CI and two integrators. Each
listener has its own mTLS pair and RPC key. A private pipe carries bootstrap
data and test commands. The server key file is removed before the client
starts; the remaining TLS files are removed after it loads its identity.
The clients receive no ledger path. A two-party barrier releases each pair of
requests together. The assertions allow either process to win.

The [usual review transport](native-forge-transport.md) handles reviewers and
integrators. The additional rehearsal listeners accept only Ada's replacement
instruction for a rejected point or CI's fixed fixture pass. Ada and CI cannot
exchange roles. The desktop UI still runs these two actions locally.

## What the test checks

1. Cy asks which apples to collect. Bea approves the initial checked draft;
   Cy requests changes. Two Ada processes submit different instructions for
   that rejection. One succeeds; the other and a repeat submission receive
   `expected latest author revision`. The replacement names the rejection,
   retains the base and starts without votes or a check. The original thread
   retains its quote, revision, author and messages and is marked outdated.
2. A late reply, check and approval on the rejection fail. The new point
   cannot be approved before CI checks it. Once CI records the new generation,
   presenting the old check still fails. Two simultaneous approvals against
   the same decision yield one vote and one stale decision. The winner cannot
   vote again. The other reviewer refreshes and supplies the second vote.
3. Integration fails with one vote. After acceptance, two concurrent calls
   and a retry return the same receipt. The ledger contains exactly two
   checks, one discussion, one integration and one target advance. There are
   two candidate Packs and one integrated Pack alongside the source. The
   integrated generation verifies and its README matches the winning text.

## Limits

This exercises one local owner with separate listener threads and independent
client processes under the same OS account. It does not establish filesystem
isolation, production identity enrollment, distributed locking or crash
recovery. Barrier release does not guarantee a particular lock schedule.
The fixture check verifies the Pack and records synthetic evidence; it runs no
external CI. Comments do not block acceptance or move to the replacement.
No repository publication or external service is involved.

## Explicit retry identifiers

An optional 32-character lowercase hexadecimal `request_id` on a new thread or
check is stored with the evidence under the existing owner lock. Repeating the
same request as the same actor on the current decision returns the original
result. Reusing that identifier with different arguments, or replaying a
superseded check, fails. The race test repeats both requests over mTLS and
checks ledger event counts. Clients must retain and supply the identifier.
Legacy calls without one, replies and resolutions have no such guarantee.
