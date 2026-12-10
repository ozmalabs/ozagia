# Live multi-project workspace smoke

Date: 2026-12-04. The owner-local project registry was initialized with six
existing primary `main` checkouts: Ozagia, Ozma, Ozma AI, OzmaConnect, Ozma
Widgets and Ozma Website. Registration metadata is stored at
`.ozagia/projects/registry.json`; it points each project at its existing
repository root and uses the repository-default outcomes state path.

## Read and browser checks

`project_workspace()` read all six registrations. It found an existing
Ozagia outcomes journal at cursor 177 and no journal for the other five
projects. The read did not create journals or change registry revision 6.
Ozagia projected 17 unlinked intents, 16 current-revision work items, no
pending decisions, 46 verified evidence references and five pending
references. Its intent states were 7 accepted, 8 running, 1 partial and 1
satisfied; current work states were 7 completed, 4 failed, 4 skipped and 1
queued. The snapshot was consistent.

A Firefox 153 headless session opened the token-authenticated loopback console
with these real registrations. All six project cards rendered; five visibly
warned that no outcomes journal exists. Arrow-key navigation between Projects
and Graph worked. Registry revision and journal presence were unchanged by the
browser reads. The narrowest Firefox WebDriver window available in this
environment was 500 CSS pixels; the document had no horizontal overflow
(488-pixel scroll width), all six cards remained present, and registry
revision and per-project journal cursors were unchanged. A 375-pixel viewport
was requested but Firefox reported an effective width of 500, so narrower
phone layouts remain unchecked.

A follow-up smoke launched the documented `python -m ozagia.console --root .
--port 0` path, then read `/api/projects` through its token URL. The normal
CLI startup loaded all six persistent registrations, reporting Ozagia at
cursor 177 and the other five as absent at cursor 0. Registry revision stayed
at 6 and all cursors matched the pre-launch projection after shutdown. This
confirms the default CLI path uses the owner-local registry; no registration
arguments were injected into this server run.

## Limits

This confirms local project discovery and explicit empty-source states across
the currently registered checkouts. Only Ozagia has outcomes data; the other
five need reviewed intents before they can track work. It was a GET-only
workspace smoke, not a multi-user access-control test or a review of each
project's application-specific work.
