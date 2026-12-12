# Tracker UI acceptance

Build on the [conversation-first workspace](2026-12-04_website_project_management_stream.md).
The browser and terminal should answer three questions: where will this update
go, what changed since review, and what evidence shows it was posted?

| Workstream | Deliverable | Acceptance |
| --- | --- | --- |
| Terminal draft review | Make the current status of each saved draft clear in `/drafts` and `/review-draft` using the latest recorded check for each reported comment. | Reported, matched, and different are distinguishable. A prior matching check cannot hide a later mismatch. Legacy drafts still work. |
| Browser tracker review | Make the project-scoped tracker history readable and navigable, with a clear distinction between a reported post and a check. | Keyboard users can open relevant tracker links. Untrusted or non-HTTPS URLs are never made actionable. Older records remain discoverable in journal history. |
| Acceptance | Run the terminal, connector, and console tests; review changes together against the shared journal contract. | No live credentials or tracker writes are needed for automated acceptance. Record any representative-user or live-provider checks still outstanding. |

Automated tracker posting requires an adapter that can enforce the reviewed
revision. This slice uses the existing manual handoff and read-only checks.

## Human acceptance walkthrough and remaining checkpoints

Implementation complete for this slice. Integrated verification passed 59
focused tests and a disposable headless Firefox keyboard check. Firefox reached
the supported item and comment links, left untrusted URLs as text, showed the
history cutoff, and left the journal unchanged.

Use a disposable repository and outcomes state. Seed a linked goal with a
tracker mapping, a saved draft citing journal evidence, and stubbed item and
comment reads. Keep the browser offline from tracker hosts; inspect link targets
without navigating to a live tracker.

1. In the terminal, open the goal. In `/drafts` and `/review-draft ID`, find
   the draft and its exact destination; in review, find its text and evidence.
   Refresh against a newer stubbed revision and confirm the review calls out
   what changed. Repeat with a legacy draft that has no stored provider.
2. Use `/record-post ID` to simulate the manual handoff with a fixture comment
   permalink. Confirm both terminal views show a reported post without a match
   claim. Use `/verify-post ID` with the stub returning matching text, then
   different text for the same permalink. Confirm both views now show the
   mismatch. A denied read should leave the last recorded result intact.
3. In the browser, open the same project's linked goal and expand **Tracker
   references**. Confirm the report and both checks are distinguishable, and a
   record for another project's mapping stays out of this view. Using only the
   keyboard, reach and identify the supported HTTPS item and comment links;
   fixture URLs on an untrusted host or using HTTP should have no link or tab
   stop. With more than ten records on the reference, confirm older entries are
   discoverable through **Load recent journal events**.

For human sign-off, have a representative operator run this walkthrough and
confirm they can explain the destination, review changes, and evidence of
posting without prompting, including with keyboard-only browser navigation.
Live-provider compatibility remains unchecked: actual GitHub and Jira access and
permalink handling require a separately authorized read-only check against
existing sandbox comments.

## Resolve a draft mismatch across clients

Open one saved draft in the terminal and browser. Change its source evidence, then
deliver an older matching check after a newer mismatch. Both clients must show the
latest applicable result, the intended destination and the evidence that changed.

Exercise keyboard-only navigation, a long history and a removed tracker link.
Verify that manual handoff remains distinct from matched delivery. Keep this test
local with stubbed reads and check the journal for unintended writes.
