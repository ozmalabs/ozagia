# Stage 7 telemetry sharing policy proposal

Date: 2026-12-04. Status: **working proposal for organization review; not an
approved policy and not authority to enable uploads or publication.** The
organization contact is Matthew Parslow (`matt@ozmalabs.com`); additional
publisher, key and policy details are pending.

## Recommendation

Keep telemetry collection and review local and offline by default. Enable no
network upload or cross-organization aggregate release until an organization
owner approves the purpose, retention schedule, participation terms, release
mechanism, privacy budget, and accountable publisher/coordinator. Pseudonymous
IDs, signatures, cohort minimums, and sparse-cell suppression are useful
controls, but do not by themselves prevent linkage or repeated-query
differencing. NIST's de-identification guidance treats governance and release
models as part of the de-identification system; NIST's 2025 differential
privacy guidance evaluates formal privacy guarantees and their parameters.
Repeated releases also compose, so releases need one shared accountable
ledger. [NIST SP 800-188](https://csrc.nist.gov/pubs/sp/800/188/final),
[NIST SP 800-226](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-226.pdf),
[Dwork, *Differential Privacy in New Settings*](https://www.microsoft.com/en-us/research/publication/differential-privacy-in-new-settings/).

## Proposed defaults for review

1. **Purpose and minimization.** Share only opt-in, coarse measurements needed
   to compare workflow effort and outcome classes. Never publish prompts,
   source diffs, transcript text, repository/project names, email addresses,
   account names, network identifiers, raw timestamps, work IDs, or stable
   participant IDs. Keep raw evidence in the participant's canonical
   `<state>/outcomes/` journal; do not create a second workflow database.
2. **Participation and withdrawal.** Enrollment is explicit per organization
   and names the exact fields, purpose, release cadence and retention. Opt-out
   immediately stops future collection/upload and clears queued, unpublished
   payloads. Tell participants that already released aggregates cannot be
   withdrawn unless the approved release mechanism supports deletion.
3. **Default release state.** Upload and aggregate download are disabled.
   Until the organization approves a formal release method, support only local
   summaries and signed offline comparisons. Small-cohort suppression is an
   additional guard, not a claim of anonymity or a substitute for a formal
   privacy guarantee.
4. **Release safety.** A single organization-controlled coordinator must
   authenticate membership, enforce one release per organization/period,
   reject overlapping membership across scopes, and maintain an append-only
   query/release ledger. Use a documented differentially private mechanism for
   cross-organization statistics, with bounded per-organization contribution,
   explicit parameters and a cumulative privacy accountant. Do not choose an
   epsilon or minimum cohort size in code before the organization reviews the
   data and utility tradeoff.
5. **Retention proposal.** Retain unpublished queue items for at most 30 days,
   then delete them; a fresh opt-in would be needed to queue them again. Retain
   raw local measurement records under the participant's existing local
   journal policy. Retain released aggregate inputs only as long as required
   for the approved privacy accountant and audit, with a proposed 12-month
   maximum before deletion or irreversible aggregation. Preserve minimal
   release receipts and policy/key versions in the canonical outcomes
   journal; they contain no participant-level payloads.
6. **Trust and operations.** The organization names a data steward, publisher,
   coordinator operator and incident contact. Pin a public signing key and
   document rotation, revocation, compromise response, publication review and
   audit access before fetching or publishing. A valid signature establishes
   origin and integrity, not participant consent or privacy.
7. **Use limits.** Do not use pooled data for model routing, worker ranking,
   performance management or individual evaluation. A future estimator may
   consume only a separately approved, reviewed aggregate after local-versus-
   pooled validation and documented uncertainty.

The 30-day queue and 12-month aggregate-input periods are conservative
starting proposals, not study-derived optima or legal advice. The owner should
approve or replace them after identifying the data steward, contributors,
jurisdictions, incident obligations and intended publication cadence.

## Stage 7 acceptance evidence still needed

- Named organization policy owner and approved participation, retention,
  withdrawal and use restrictions.
- Organization-controlled key lifecycle and authenticated shared coordinator
  that enforces cross-journal membership overlap and a global release ledger.
- Specified and independently reviewed privacy mechanism, contribution bounds,
  parameters and cumulative budget; tests against overlapping-query and
  membership differencing attempts.
- End-to-end opt-in, opt-out/queue purge, publication, fetch, aggregate review,
  local comparison and estimator-use evidence. Until then, keep remote paths
  disabled and do not count this proposal as Stage 7 exit evidence.

## Evidence basis and limits

NIST SP 800-188 recommends selecting a data-sharing model and treating
governance as part of de-identification; SP 800-226 provides guidance for
evaluating differential privacy guarantees. Dwork et al. describe how formal
privacy guarantees extend to new settings. These sources support the controls
above, but do not determine Ozagia's lawful basis, appropriate retention
period, epsilon, cohort size or organization-specific risk. Those decisions
remain with the designated organization owner.

## Current fixture limits for retention review

The disabled cohort API hides a signed publication immediately on signed
expiry or withdrawal. Its hourly cleanup deletes at most 100 expired rows
per invocation. A backlog can delay physical deletion past the database
expiry. Withdrawal clears the published payload and keeps its cooldown
tombstone until the database expiry. It stops future Worker fetches. A
previously downloaded file can still pass offline verification until its
signed expiry if the recipient's trust and approval checks remain valid.
Any approved retention or withdrawal commitments need to account for these
limits. [Signed aggregate contract](../contracts/telemetry_signed_aggregate_v1.md)
