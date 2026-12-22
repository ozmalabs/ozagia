# Inspecting checks completed after expiry

Use `ozagia.core.renewal_review.inspect_expired_bundle` for private evidence
collected after a portfolio batch expired. Keep the automatic PAUSE in place.
Supply an independently retained record SHA-256, an expired batch from the
current renewal plan, the original snapshot and verifier pins, the expected
file inventory and a trusted result checker. Use a private, absolute path to
the `.json` observation with its `.started` and `.finished` siblings.

The inspector checks the reservation and result pair before and after
examining inputs and artifacts. It checks observed times against the expired
batch and the host clock. `post_expiry_checked` reports local integrity only.
It cannot be submitted as an `integrity_checked` proof to `renewal_diff`.
The regular review window is unchanged.

Independently review the observations, current validity, replacement graph,
queue, history and owner before any supervised publication. This inspector
does not authenticate a verifier, issue receipts, change the watcher or grant
authority. A missing writer, uncertain outcome or changed marker remains a hold.

## Inspect the private rehearsal

After privately reconstructing the candidate, call
`ozagia.core.recovery_readiness.inspect_rehearsal(prior, stage, state, load=load, project=project)`
under the host's shared lock. Supply absolute directories for the prior
portfolio, private receipt stage and private rehearsal journal. Use the two
trusted importers for `load` and the pinned queue projector for `project`.
Keep the expiry marker in place. The operation does not enroll the candidate.

The report checks receipt-only changes, replays selection and SDK follow-up
history, and lists missing runtime bindings. The future graph digest uses the
importer's field order and the final manifest path, matching publication.
`reported_controls` preserves errors and surviving mutations for review.
Do not count those as passing checks. The host must separately authenticate
the fresh evidence, verify the current owner and review the snapshot and
media inputs. Recheck all mutable inputs before any authorized publication.

For a comparison with the original verifier output, supply `inventories=` as
a list of host-selected dictionaries. Each contains `tasks` (an exact ordered
expired batch) and the `inspect_expired_bundle` arguments `record`, `folder`,
`root`, `verifier`, `pins`, `artifacts`, `repos`, `check_results` and
`record_sha256`. Never derive these pins or paths from the staged manifest.
The inspector reconstructs the old batch and snapshot, checks each staged
timestamp against the recorded finish time and repeats the inspection after
the journal checks. Missing, duplicate or changed batches fail. Without these
inputs the report omits `observations` and only checks the rehearsal. Neither
mode authenticates the operator or accepts a successor.

Keep exactly `portfolio.json`, `graph.json`, `queue.json` and `review.json`
in the private stage. The inspector reconstructs the observation-only review
from the imported graph and queue. It checks the directory identity, review
bytes and absent destination again after the final import, then assesses
freshness using the completion clock. A replacement requires a new inspection.

## Receipt compatibility for v79

The exact graph and queue for `d532a84c…e0c31a` are enrolled for offline
reconstruction. The publisher must serialize the imported graph with the
destination manifest path. Independent reconstruction matched 88 selections,
including 66 control checksums and three SDK follow-up records. The selection
digest was `54b9ca6b51247d85bd75a685170731c7ead78844d236105a0f881ccf84bae3b3`;
the follow-up digest was `dca24a128fdf7097108d6e3028d6e528c6253d6f65cc943dde7a7107d31b721a`.
Those digests describe a private rehearsal. They cannot initialize a live journal.

Seven media projections covered 151 tests. Phase 1 used the portfolio SDK
schemas because the controller pin lacks them. Media proposals, verification,
tracking observations, integration records and transfer reviews must be rebuilt
under the new snapshot. The binding grants no acceptance, ownership, publication
or execution rights. The expiry hold remains in force until coordinated recovery.

## Before restarting a paused offline watcher

Under the existing shared lock, call `ozagia.core.expiry_restart.inspect_restart`
with the absolute coordination root, independently retained `previous` and
`snapshot` digests, original `marker` tuple and watcher `pid`. Use the host's
two-importer `load`, pinned Rust `project`, and a UTC datetime `clock` callback.
The function checks the published receipt delta, original automatic expiry
hold, paused owner and absence of successor starts around reconstruction.
An interrupted successor needs reconciliation instead. Never use a private
rehearsal as the execution journal. Check the process, monitored inputs and
runtime pin separately. This function cannot stop or start a watcher.

`ozagia.core.review_portfolio.current_portfolio(root)` resolves the latest
confirmed v78 or v79 folder for fresh inventory review. It rejects an unknown
successor instead of falling back to an earlier inventory. Review output must
still bind the exact current runtime, worklist, subject and snapshot.
