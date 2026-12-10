# Ozma project-owner baseline review worksheet

Status: **pending owner review**. This worksheet helps each project owner
confirm the boundary and representative current work before Ozagia becomes the
day-to-day tracker. It does not approve a migration, define an empty backlog,
or authorize creating/linking intents. Keep legacy states and histories in
their source export; create Ozagia journal history only after review.

## Snapshot at preparation

The owner-local registry is revision 6 with six active registrations. A
read-only `/api/projects` projection on 2026-12-05 found Ozagia current at
cursor 267 with one linked and 44 standalone intents. The other five journals
are absent. Repeated reads do not create those stores. Candidate counts below
come from the digest-pinned, review-only 57-row Dev Manager extract; these
counts are coverage hints, not decisions or an authoritative full export. The
candidate extract SHA-256 is
`f570e93894876f8be891ebecbb02bc385060408a50249e5dfaa632d82dc86efa`.

| Project | Journal snapshot | Pending candidates in extract | Boundary / owner decision |
| --- | --- | ---: | --- |
| Ozagia (`ozagia`) | Current, cursor 267; one linked, 44 standalone | 27 | Pending |
| Ozma (`ozma`) | Absent; history unknown | 6 | Pending |
| Ozma AI (`ozma-ai`) | Absent; history unknown | 0 | Pending; source baseline: [Ozma AI and Widgets inventory](ozma_ai_widgets_source_baseline_2026-12-05.md) |
| OzmaConnect (`ozmaconnect`) | Absent; history unknown | 8 | Pending |
| Ozma Widgets (`ozma-widgets`) | Absent; history unknown | 0 | Pending; source baseline: [Ozma AI and Widgets inventory](ozma_ai_widgets_source_baseline_2026-12-05.md) |
| Ozma Website (`ozma-website`) | Absent; history unknown | 5 | Pending |

The 11 remaining candidate rows belong to the legacy Dev Manager
implementation project; whether that project is in scope for the replacement
is still undecided. Candidate-set choice (46 product rows, all 57 review-only,
or wait for owners) is also pending. See the
[cutover worksheet](../plans/2026-12-04_dev_manager_cutover_runbook.md).

## Owner review record

Complete one copy of this section per project. Record links to source issues,
work items, decisions and evidence; do not copy old status into the journal.

```text
Project ID:
Project owner / reviewer:
Review date:

Confirmed purpose and repository boundary:
In-scope / out-of-scope repositories or components:
Current active work (source reference and requested outcome):
Known blocked work (source reference and blocker):
Recent decisions (source reference and decision):
Evidence used to assess current state:
Work to continue in Ozagia (create / reuse / omit; intent ID if linked):
Legacy rows reviewed and decision references:
Uncertainties or missing source data:
Owner acceptance / follow-up:
```

For each project, review representative examples of active work, blocked work,
decisions and evidence where they exist. If an example does not exist, record
that the owner checked the source and found none for the reviewed scope. An
absent Ozagia journal or a zero candidate count is not sufficient evidence.

## Before linking work

1. Confirm the registered repository and outcomes state path identify the
   intended project.
2. Review each source item and choose `continue`, `split`, `already covered`,
   `obsolete` or `out of scope`; attach a source reference and reviewer.
3. For continuing work, define the requested outcome and success criteria.
   Reuse an intent only after reviewing its current revision and active links.
4. Create or link canonical intents through the project console, then record
   the intent and project-link IDs here. Never recreate Dev Manager status as
   journal history.

No project baseline is accepted until the owner record is filled and the
resulting linked intents, evidence and decisions have been reviewed in the
Projects view. The Authentik and RBAC direction is now designed, but team-wide
acceptance is not needed for the local single-operator pilot. The optional
Authentik and RBAC design remains unimplemented; remote or multi-user use
still requires the OIDC client, audited project access registry and
server-side role enforcement.
