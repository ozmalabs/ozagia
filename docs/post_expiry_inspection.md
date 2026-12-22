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
