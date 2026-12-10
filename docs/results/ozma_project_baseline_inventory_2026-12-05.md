# Ozma project baseline inventory

Date: 2026-12-05. This is a read-only source inventory for the website and
project-management stream. It is not a project-owner approval, a work mapping,
or a Dev Manager import.

## Snapshot

The owner-local registry is at revision 6 with six active registrations. A
fresh `project_workspace()` projection replayed the Ozagia journal at cursor
267. Its SHA-256 is
`8f5dc819117b466707130cd3a072777e4e389ba0c7ac3e6eaf833f5bf72dae4d`.
The five other registered project stores are absent at cursor 0. Reading the
projection does not create those stores.

| Project ID | Display name | Journal state | Cursor | Linked intents | Standalone intents | Current linked work |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `ozagia` | Ozagia | current | 267 | 1 | 44 | 1 queued review item |
| `ozma` | Ozma | absent | 0 | 0 | 0 | unknown; no journal |
| `ozma-ai` | Ozma AI | absent | 0 | 0 | 0 | unknown; no journal |
| `ozmaconnect` | OzmaConnect | absent | 0 | 0 | 0 | unknown; no journal |
| `ozma-widgets` | Ozma Widgets | absent | 0 | 0 | 0 | unknown; no journal |
| `ozma-website` | Ozma Website | absent | 0 | 0 | 0 | unknown; no journal |

The linked Ozagia intent is
`ozagia-web-project-management-20261204`, “Deliver the Ozagia website and
project-management experience as the day-to-day work and decision surface for
Ozma projects, replacing Dev Manager.” Its queued item is
`work-review-project-baselines`, “Review representative project workflows and
define initial canonical baselines.” The current revision has five unmet
criteria covering project baselines, browser acceptance, canonical operations,
recovery/identity, and Dev Manager cutover. No gate or evidence is recorded on
that intent. The 44 standalone intents remain unassigned here.

## Review still required

- Each project owner must confirm their project boundary and representative
  active, blocked, decided and evidenced histories. An absent journal means
  unknown history, not an empty backlog.
- Only after that review should an operator create project-linked baselines
  for existing work. Standalone intents must remain unassigned unless an
  operator reviews their project association.
- The current Dev Manager candidate and context artifacts have 57 rows, no
  reviewer decisions and no intent mappings. The migration scope question is
  still pending; this inventory makes no legacy project/task mapping.
- Those rows cover legacy Ozagia (27), Ozma (6), Website (5), Connect (8) and
  Dev Manager implementation (11). There are no Ozma AI or Ozma Widgets rows
  in this pending-candidate extract; that omission is not evidence those
  projects have no work, and their baseline/source coverage needs separate
  owner review.
- The inventory does not establish shared identity, membership, assignment,
  backup cadence/off-host retention, or deployment readiness.
