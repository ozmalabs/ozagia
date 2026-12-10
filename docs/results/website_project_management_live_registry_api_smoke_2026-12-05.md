# Live project-registry API smoke

Date: 2026-12-05. This is a read-only HTTP smoke against the current local
project registry and canonical outcomes stores.

The actual `python -m ozagia.console --root OWNER --host 127.0.0.1 --port 0`
CLI was started with a disposable token. It loaded the six active registrations
from the owner-local project registry. An authenticated `GET /api/projects`
returned HTTP 200 and six project rows:

| Project | Journal state | Cursor |
| --- | --- | ---: |
| `ozagia` | current | 180 |
| `ozma` | absent | 0 |
| `ozma-ai` | absent | 0 |
| `ozmaconnect` | absent | 0 |
| `ozma-widgets` | absent | 0 |
| `ozma-website` | absent | 0 |

For each project, the outcomes journal's presence and complete bytes were
captured before and after the request. They were identical; the five absent
journals remained absent. The ephemeral server was shut down after the
request.

The same CLI startup path was opened in headless Firefox at a 1,280 by 900
CSS-pixel viewport. A full-page render showed the Projects home, all six
registered project cards, the Ozagia linked management intent, its portfolio
summary and recent activity, and explicit missing-journal notices and empty
tables for the other five projects. No project forms were submitted. The
journal presence and bytes were again unchanged after the browser session.

After adding the on-demand journal-history control, Firefox expanded the live
Ozagia management intent and loaded all three of its events (`intent.submitted`,
`project.linked`, `work.added`) through cursor 180. The page reported the
complete count, showed event sequence/time/type/record/actor, and exposed each
payload in a collapsed detail. No JavaScript page errors occurred, and all six
journal paths remained byte-for-byte unchanged. A disposable Firefox
screenshot was inspected locally and not retained in the repository.

A follow-up Firefox check activated the named history button with Enter,
verified all five event-table headers have column scope, and confirmed the
three event payload disclosures have native `details`/`summary` controls. At
1,280 CSS pixels, the page had no horizontal overflow or JavaScript errors;
journal presence and bytes remained unchanged. This targeted browser check
does not replace the earlier axe/Orca rehearsal or a manual screen-reader
review.

This confirms the CLI startup path loads the live registry, the browser
renders its current source states, and workspace reads do not create or alter
journals. It does not verify representative histories, imported Dev Manager
work, or team authorization. The lower-level `console.create_server()` test
helper defaults to a single `local` project when no registrations are passed;
the CLI loads active registrations before serving.

## Current registered-project API follow-up

A fresh read-only API smoke loaded all six active registrations from the owner
registry and passed them to the same server construction path used by the CLI.
An authenticated `GET /api/projects?project_id=ozagia` returned HTTP 200,
`read_only: true`, source cursor 231, a consistent current journal, one linked
management intent with its queued review work, and 37 separate standalone
intents. The response reported no omitted rows, torn tail or sequence gap.
The source cursor had advanced from 226 between independent earlier reads; the
API snapshot at 231 was internally consistent. All six registered journal
paths were captured before and after the request and remained byte-for-byte
unchanged. The absent journals remained absent. This is an API and projection
smoke against current state, not a browser rerun or project-owner review of
the standalone Ozagia intents.

## Current Firefox project-workspace follow-up

Firefox 153.0.3, driven headlessly through geckodriver 0.37.0, opened the
loopback console with the current six registrations. The Projects view rendered
all six project cards. Ozagia showed a current cursor of 236, the linked
management intent's queued baseline-review task, and its separate standalone
work section. The other five cards showed cursor 0 and the explicit message
that no journal exists and the empty list does not establish that the project
has no work. The effective viewport was 1,268 CSS pixels wide; the document
had no horizontal overflow. All six journal paths were captured before and
after the browser session and remained byte-for-byte unchanged. The screenshot
was inspected locally and not retained. This is a current read-only UI smoke,
not a project-owner review of representative histories or a manual
screen-reader acceptance.

## Standalone-work disclosure update

After the journal recovery, the Projects card was adjusted so each project's
standalone intents appear inside a collapsed disclosure explicitly labeled
“Standalone work (not linked to this project)” with the current count. Expanding
it retains the existing work table and intent detail controls. This prevents
unlinked intents in the owner repository from appearing to be that project's
managed backlog by default. Python compilation and `git diff --check` passed.
The Firefox follow-up below verifies the rendered state.

The follow-up was then verified in Firefox 153.0.3 through geckodriver 0.37.0
against a fresh loopback console using the current six project registrations.
The Projects page rendered all six cards, loaded Ozagia's current 44 standalone
intents under the new collapsed disclosure, and showed its explicit
“not linked to this project” label. The disclosure started closed, had no
horizontal page overflow, and the notice reported all six projects loaded.
No form was submitted. This confirms the live rendering and default disclosure
state; no journal writes were requested. A subsequent authenticated read-only
`GET /api/projects` returned all six registrations with Ozagia at cursor 267,
44 standalone intents and the other five journals absent. SHA-256 hashes of
all six journal paths matched before and after that request. A second
read-only browser interaction opened the disclosure and confirmed it exposed
44 table rows and 44 intent details.

## Project-scoped activity follow-up

The project card's recent-activity table now uses project-linked intents only.
Standalone journal entries remain available in their labeled disclosure and
are no longer presented as project activity. A Firefox read-only render showed
one activity row for Ozagia's one linked intent, and “No recent activity from
intents linked to this project” for the five projects with absent journals.
The six-card view had no horizontal overflow. An authenticated
`GET /api/projects` afterward returned Ozagia at cursor 267 with one linked and 44
standalone intents; the other five remained absent. All six journal hashes
matched before and after the request. Python compilation and
`git diff --check` passed.

An additional read-only history request for an unlinked standalone Ozagia
intent succeeded through `/api/project/intent-events`: it returned that
intent's two events at cursor 267 with `project_links: []`. This verifies the
existing history control can inspect standalone detail from the selected
repository journal without treating that intent as project-linked.

## Replay-recovered HTTP follow-up

After the shared outcomes source regained v5 receipt compatibility, a
temporary loopback `ConsoleServer` was started with the current six registry
entries. Direct HTTP reads returned 200 for the Projects page, `/api/projects`
and `/api/project/intent-events`. The workspace response contained six
projects; Ozagia was current at cursor 267 with one linked and 44 standalone
intents, while the other five sources were absent. The linked management
intent history returned its three events at cursor 267. The journal SHA-256
was identical before and after the requests:
`8f5dc819117b466707130cd3a072777e4e389ba0c7ac3e6eaf833f5bf72dae4d`.

This refreshes the current server/API evidence after replay recovery. It is not
a browser-rendering run, project-owner acceptance, or manual screen-reader
review; the earlier browser observations above remain at their recorded
cursors.

## Recovered live Firefox follow-up

A headless Firefox WebDriver session then opened the current loopback console.
It rendered all six registered project cards, showing Ozagia at cursor 267 and
the other five journals as absent. The Ozagia card showed its one linked and
44 standalone intents. WebDriver clicked each of the seven tabs separately;
each selected tab matched its active panel. The current linked management
intent disclosure opened, and its history button loaded all three events
through cursor 267. At a 1,280-pixel viewport, both document and body widths
were 1,268 pixels, with no horizontal page overflow. The Ozagia journal hash
matched before and after the browser session:
`8f5dc819117b466707130cd3a072777e4e389ba0c7ac3e6eaf833f5bf72dae4d`.

A follow-up requested a 320-pixel Firefox window, but this environment
clamped the actual viewport to 500 pixels. At that width, all six cards
rendered, the Ozagia project card measured 428 pixels, and document/body width
was 488 pixels, with no overflow. The journal hash was unchanged. This adds a
live-data narrow-width check at 500 pixels; the earlier Playwright rehearsal
provides the 320- to 375-pixel checks for its recorded scenarios.

This is current real-project browser interaction evidence after replay
recovery. It does not provide representative histories for the five absent
project journals, manual screen-reader acceptance, or project-owner sign-off.

## Current source-to-screen consistency follow-up

A read-only API response and the rendered Projects view were compared in one
Firefox session. At cursor 253, both reported one linked Ozagia intent, 37
standalone intents, and one queued current-revision work item. The project
table showed the intent outcome, work title, queued state, and local cursor;
the cross-project queue showed that same work item. Portfolio counts showed
six registered projects, one present journal, five absent journals, one
linked intent, one active current-revision work item, zero omitted intent rows,
and six sources with incomplete or uncertain coverage. The one linked intent's
bounded event history was visibly counted as incomplete. All six journal
hashes matched before and after the API/browser reads. This validates the
current Ozagia sample's projection-to-UI consistency, not representative
histories for the other five projects.

## All-view interaction and control-label follow-up

A disposable loopback Firefox session opened each console tab in turn:
Projects, Graph, Status, Worktree, Testing, Research and Actions. Each selected
tab had its matching active panel. A DOM-level name check found no visible
unnamed buttons or unlabeled visible form controls in any view. SHA-256 hashes
for the six expected journal paths were identical before and after navigation.
This is browser interaction and control-label evidence; it does not assess
control descriptions, focus order within every workflow, screen-reader
announcements, or user acceptance.

A follow-up used actual WebDriver key input on the tab controls. ArrowRight
walked all seven tabs in order and wrapped from Actions back to Projects;
ArrowLeft from Projects wrapped to Actions, and Home returned focus and
selection to Projects. At each step the selected tab and active panel matched.

Firefox WebDriver's computed accessibility properties were then checked for
the seven tabs and every visible button, input, select, textarea and link in
each active panel. Each tab exposed role `tab` and its matching label; all 49
visible controls across the seven views had a non-empty computed accessible
name. Collapsed disclosure descendants were excluded with the browser's
visibility check. The six journal hashes were identical before and after this
read-only accessibility query. This confirms browser-computed roles/names; it
does not replace Orca review or user acceptance.

## Current console-surface follow-up

A second read-only Firefox 153.0.3 session started the console against the
current six registrations and waited for the asynchronous Projects request to
complete. All six cards rendered at the current source cursors: Ozagia 253 and
the five absent journals at 0. The browser switched to Graph and Status and
confirmed that each selected tab had its matching active panel, then returned
to Projects. The Projects view had no horizontal overflow at the 1,268 CSS
pixel viewport. SHA-256 hashes for all six expected journal paths matched
before and after the browser session. This refreshes the live UI state evidence;
it does not review representative Ozma histories or provide manual
screen-reader acceptance.
