---
name: ozagia-tui-ux
description: Design, implement, or review Ozagia terminal interaction, navigation, coordinator sessions, and project work surfaces.
---

# Ozagia terminal UX

Start with the user's task. A conversation is the default entry point; work,
sessions, evidence, and decisions are structured records alongside it.

## Reference interaction patterns

- [Kiro session dashboard](https://kiro.dev/docs/cli/chat/session-management/):
  distinguish open, saved, and remote sessions. An unknown resume ID must not
  silently create a new conversation.
- [Copilot CLI sessions](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/work-with-multiple-sessions):
  offer a fast switcher and a full list view. Show attention state in the list;
  preserve the draft, selection, and scroll on return.
- [Kiro queue steering](https://kiro.dev/docs/cli/chat/queue-steering/): keep the
  composer available; distinguish queued input from delivered steering.
- [Linear issue relations](https://linear.app/docs/issue-relations) and
  [issue selection](https://linear.app/docs/select-issues): show `Blocked by`
  and `Blocking` separately. Offer shortcuts in the context of a selected item.

## Interaction rules

- Give each view a clear title, one keyboard focus, and visible local actions.
  Use arrows to select, Enter to inspect, and Esc to return. Keep fast actions
  discoverable in the palette and in a short footer. Never rely on color alone.
- Worker updates replace one or two lines outside the transcript. A full worker
  view is optional. Distinguish independent worker identity from coordinator
  identity so a handoff does not duplicate the underlying work.
- Show task status, priority, blockers and the next available action before
  evidence details. Keep the selection stable while rows update. Use the existing
  journal and runner for changes; a priority change does not grant permission
  to execute. An unsupported action should say why it is unavailable.
- A countdown follows the reviewed scope. Stop it before applying input,
  including paste, opening a detail view, or switching sessions. Silence does
  not authorize new work.
- Verify with an 80-column PTY and a narrower one. Rehearse keyboard navigation,
  resizing, stale data, concurrent updates, interrupted work and terminal
  cleanup. Test the workflow with a stub before invoking a live model.
