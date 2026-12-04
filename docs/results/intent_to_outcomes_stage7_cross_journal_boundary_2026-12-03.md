# Stage 7 cross-journal release boundary

Date: 2026-12-03. Status: **local release guard verified; cross-journal
coordination requires an organization-controlled service.**

## Current local guarantee

The membership roster, attestations and release events are persisted in the
canonical `<state>/outcomes/` journal. The release API and journal replay
reject a repeated organization/period release and reject overlapping member
principal or signing-key identities across cohort scopes in that journal.
The guard also catches a roster rotation that reuses a signing key under a new
principal alias. The focused membership tests exercise API and replay behavior,
scope changes, disjoint groups, and rotation/alias cases.

## Cross-journal limit

Independent journals cannot determine whether another journal has already
released overlapping members. A local second database would split canonical
workflow state and still would not coordinate other hosts. A caller-supplied
registry is not authoritative without organization-controlled authentication.
The current system therefore does not claim cross-journal differencing
protection or permit this local guard to stand in for it.

Closing the gap requires an organization-designated release coordinator or
publisher with a shared authoritative registry, a provisioned trust key with
rotation and revocation procedures, and documented disclosure, retention and
opt-out policy. Once supplied, implement and test a coordinator adapter that
rejects overlapping releases across journals before publication. Keep every
Ozagia workflow transition and operator decision in the existing canonical
outcomes journal.

No external publisher, organization key, network transport, or second local
store was created or used in this audit.
