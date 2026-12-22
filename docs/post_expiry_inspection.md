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
