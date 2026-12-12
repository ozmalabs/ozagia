/** The instruction map panel on the goal page, and the run and gate text that says what a map does. */
import { describeError } from './api';
import type {
  InstructionFinding,
  InstructionPanel,
  RunInstructionFacts,
  RunPreviewInstruction,
} from './types';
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
  if (shown.status === 'carried') {
    return `Carried forward from revision ${panel.carry?.source_revision ?? 'earlier'}. Not in effect for this revision until you confirm it. Runs send the message alone until then.`;
  }
  const carried = panel.carry?.recorded ? ` It was carried forward from revision ${panel.carry.source_revision}.` : '';
  const runs =
    panel.effective_digest !== null
      ? ` Runs still use the map confirmed as ${shortDigest(panel.effective_digest)}.`
      : ' Runs do not use it until it is confirmed.';
  return `Proposed by ${shown.by}. Not in effect yet.${carried}${runs}`;
}

/** The confirm button's label: a carried map is confirmed for this revision, in one step. */
export function confirmLabel(panel: InstructionPanel): string {
  return panel.shown?.status === 'carried' || panel.carry?.recorded ? 'Confirm for this revision' : 'Confirm this map';
}

/** The findings that stop a confirmation or a run. */
export function blockingFindings(findings: InstructionFinding[]): InstructionFinding[] {
  return findings.filter((item) => item.severity === 'block');
}

/** The one sentence a person needs about a blocked map: what to add to make it dispatchable. */
export function blockedText(findings: InstructionFinding[]): string {
  const count = blockingFindings(findings).length;
  if (count === 0) return '';
  return `${count === 1 ? 'One check blocks' : `${count} checks block`} confirmation. Read each finding below. A decision that names the items in its conflicts_with resolves a scope or decision conflict; an unverified criterion needs a check.`;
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
    case 'dispatch_blocked':
      return {
        title,
        message: 'The map has a blocking finding, so it cannot be confirmed. Read the findings on this page, then add a decision that resolves each one or change the map.',
      };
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

/** Whether a preview's instruction facts are the goal's map facts (not a refusal's findings). */
export function isMapFacts(value: RunPreviewInstruction | null | undefined): value is RunInstructionFacts {
  return !!value && typeof (value as RunInstructionFacts).state === 'string';
}

/** What the run composer says about the goal's map for a request. Plain text, one sentence per state. */
export interface RunNote {
  tone: 'ok' | 'warn' | 'urgent';
  text: string;
  /** The request with the map is over the limit, so the person may send without the map. */
  canSendWithout: boolean;
}

export function runNote(facts: RunPreviewInstruction | null | undefined): RunNote | null {
  if (!isMapFacts(facts)) return null;
  if (facts.state === 'none') return null;
  if (facts.state === 'omitted') {
    return { tone: 'warn', text: 'This request is sent without the goal\'s instruction map, at your choice.', canSendWithout: false };
  }
  if (facts.state === 'carried') {
    return {
      tone: 'warn',
      text: `No confirmed instruction map for this revision; the previous one (digest ${shortDigest(facts.digest ?? '')}) is proposed and is not applied to this run. The run text says so.`,
      canSendWithout: false,
    };
  }
  const map = `The goal's instruction map (digest ${shortDigest(facts.digest ?? '')}) is sent with this request: ${facts.rendered_length} characters.`;
  if (facts.fits) {
    return {
      tone: 'ok',
      text: `${map} With your request the total is ${facts.combined_length} of ${facts.limit} characters.`,
      canSendWithout: false,
    };
  }
  return {
    tone: 'urgent',
    text: `${map} With your request the total is ${facts.combined_length} characters, over the ${facts.limit}-character limit, so it cannot be sent as one request. Shorten the request, or send it without the map.`,
    canSendWithout: true,
  };
}

/** The gate decision's line about the goal's map. A decision binds to the confirmed map, or to none. */
export function gateInstructionText(
  instruction: { state: 'confirmed' | 'carried' | 'none'; digest: string | null; carried_digest: string | null } | null | undefined,
): string | null {
  if (!instruction) return null;
  if (instruction.state === 'confirmed' && instruction.digest) {
    return `Instruction map ${shortDigest(instruction.digest)} is confirmed for this revision, and this decision binds to it.`;
  }
  if (instruction.state === 'carried' && instruction.carried_digest) {
    return `No confirmed instruction map for this revision. The previous one (digest ${shortDigest(instruction.carried_digest)}) is proposed, and this decision does not bind to it.`;
  }
  return null;
}
