/** The instruction map panel on the goal page: its status line, its digest and its errors. */
import { describeError } from './api';
import type { InstructionPanel } from './types';
import type { Problem } from './research';

/** The digest a person can compare: the first twelve characters of the full SHA-256. */
export function shortDigest(digest: string): string {
  return digest.slice(0, 12);
}

/** The status sentence for the map shown, with what runs use when a newer proposal is pending. */
export function instructionStatus(panel: InstructionPanel): string {
  const shown = panel.shown;
  if (!shown) return 'No instruction map is recorded for this revision. Runs send the message alone.';
  if (shown.status === 'confirmed') return `Confirmed by ${shown.by}. Runs for this goal send these requirements.`;
  const runs =
    panel.effective_digest !== null
      ? ` Runs still use the map confirmed as ${shortDigest(panel.effective_digest)}.`
      : ' Runs do not use it until it is confirmed.';
  return `Proposed by ${shown.by}. Not in effect yet.${runs}`;
}

/** The message shown when a confirmation was refused or could not be recorded. */
export function instructionProblem(error: unknown): Problem {
  const code = (error as { code?: string }).code;
  const title = 'The map was not confirmed';
  switch (code) {
    case 'stale_revision':
      return { title, message: 'The goal changed since you opened this. Reload the goal and review the map again.' };
    case 'instruction_not_pending':
      return { title, message: 'A different map is awaiting confirmation now. Reload the goal to see it.' };
    case 'incomplete_instruction_map':
      return { title, message: 'An acceptance criterion has no check. The map must name one before it can be confirmed.' };
    case 'forbidden':
      return { title, message: 'You need the contributor role on this project to confirm a map.' };
    case 'journal_read_only':
      return { title, message: "This project's journal is read-only, so nothing was recorded." };
    case 'instruction_content_missing':
    case 'instruction_content_invalid':
      return { title, message: 'The stored map cannot be read, so it cannot be confirmed. Its digest does not match its content.' };
    default:
      return { title, message: describeError(error) };
  }
}
