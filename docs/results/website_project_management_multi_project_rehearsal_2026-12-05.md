# Multi-project workspace rehearsal

Date: 2026-12-05. Playwright-managed Firefox 146.0.1 opened the live loopback
Projects page against two disposable repositories whose workflow state was
created through `OutcomeStore` in separate canonical journals.

## Scenario and result

- **Alpha** had a linked intent with one running work item, one queued item
  blocked by that work, and a separate standalone intent. Its cursor was 6.
- **Beta** had a linked intent with a pending required gate and a current
  evidence record. Its cursor was 5.
- The page rendered two project cards and kept each linked intent in its own
  card. Alpha's standalone intent remained separate.
- The portfolio summary reported two linked intents, two active current
  work items, one pending decision, two blocked intents and one current
  evidence reference. The active-work queue showed Alpha's dependency
  blocker; the review queue showed Alpha's work blocker and Beta's gate.
- The two project cursors appeared in their own rows, and the page said that
  cursors are local to each project and not globally ordered.
- Alpha's expanded intent detail said that its recent event history was
  bounded and showed 2 of 2 current work items. Projection diagnostics named
  the affected intent, cursor and omitted work count.

## Limits

This validates the multi-journal projection and browser rendering using
synthetic data. The gate and evidence were seeded directly through canonical
store operations, so this does not rehearse their web mutation forms. The
scenario does not establish representative Ozma histories, real legacy
mapping, identity or project-owner acceptance.
