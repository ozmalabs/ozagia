/** Research helpers: which table cells open a node, how investigations are searched and summarised. */
import { describeError } from './api';
import type {
  InvestigationCounts,
  InvestigationProjectListing,
  InvestigationSummary,
  ResearchLinkResult,
} from './types';

/** Keys that name another research node. Edge, scope and investigation IDs are not nodes. */
const NOT_A_NODE = new Set(['edge_id', 'investigation_id', 'project_id', 'intent_id']);

/** The node ID a table cell names, or null when the cell is not a node reference. */
export function nodeIdOf(key: string, value: unknown): string | null {
  if (!/_id$/.test(key) || NOT_A_NODE.has(key)) return null;
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : null;
}

/** The text an investigation is listed and searched by: its question when it has one, else its ID. */
export function investigationTitle(item: Pick<InvestigationSummary, 'question' | 'investigation_id'>): string {
  return item.question?.trim() || item.investigation_id;
}

/** Every word of the query must appear in the question, the ID or a linked goal's title. */
export function matchesInvestigation(item: InvestigationSummary, query: string): boolean {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return true;
  const haystack = [
    item.investigation_id,
    item.question ?? '',
    ...item.linked_goals.map((goal) => goal.title),
  ]
    .join(' ')
    .toLowerCase();
  return terms.every((term) => haystack.includes(term));
}

/** The listing narrowed to matching investigations; projects without a match are dropped. */
export function filterListing(
  projects: InvestigationProjectListing[],
  query: string,
): InvestigationProjectListing[] {
  if (query.trim() === '') return projects;
  return projects
    .map((project) => ({
      ...project,
      investigations: project.investigations.filter((item) => matchesInvestigation(item, query)),
    }))
    .filter((project) => project.investigations.length > 0);
}

function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** A short summary line for a row: "3 claims · 2 references · 1 open contradiction". */
export function countsLine(counts: InvestigationCounts): string {
  const parts = [
    plural(counts.claims, 'claim'),
    plural(counts.references, 'reference'),
    plural(counts.evidence, 'evidence record', 'evidence records'),
  ];
  if (counts.open_contradictions > 0) parts.push(plural(counts.open_contradictions, 'open contradiction'));
  return parts.join(' · ');
}

/** Whether an investigation can be linked to a goal: it is not already linked to that goal. */
export function unlinkedFor(
  investigations: InvestigationSummary[],
  linkedIds: ReadonlySet<string>,
): InvestigationSummary[] {
  return investigations.filter((item) => !linkedIds.has(item.investigation_id));
}

/** Tab labels for the six research views. */
export const VIEW_LABELS: Record<string, string> = {
  library: 'Library',
  fetch: 'Fetch',
  screening: 'Screening',
  evidence: 'Evidence',
  consensus: 'Consensus',
  citation: 'Citation',
};

/** Human wording for a node type in the inspector. */
export function nodeTypeLabel(type: string): string {
  const labels: Record<string, string> = {
    Claim: 'Claim',
    Source: 'Source',
    Reference: 'Reference',
    Evidence: 'Evidence',
    Contradiction: 'Contradiction',
    Decision: 'Screening decision',
    Question: 'Question',
  };
  return labels[type] ?? type;
}

/** Plain wording for why a linked investigation cannot be read right now. */
export function unavailableReason(code: string | null): string {
  switch (code) {
    case 'not_found':
      return 'its file is missing from this project';
    case 'too_large':
      return 'its file is over the size limit';
    case 'not_regular':
      return 'its file is a link or not a regular file';
    case 'invalid_graph':
      return 'its file does not validate';
    case 'unreadable':
      return 'its file cannot be read';
    default:
      return 'it cannot be read right now';
  }
}

/** Display text for an inspector field value: short, and never a raw object dump. */
export function fieldText(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value.length > 400 ? `${value.slice(0, 400)}…` : value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  const text = JSON.stringify(value) ?? '';
  return text.length > 300 ? `${text.slice(0, 300)}…` : text;
}

/** A heading and a sentence for a refused or unreadable link write. */
export interface Problem {
  title: string;
  message: string;
}

/**
 * What to tell the person when a link or unlink request fails. The console's
 * error code decides the words. An unreadable successful reply is not a
 * refusal: the change may have been recorded, so the page says that.
 */
export function linkProblem(error: unknown, context: 'link' | 'unlink'): Problem {
  const code = (error as { code?: string }).code;
  if (code === 'invalid_response') {
    return {
      title: 'The result is not known',
      message: 'The console may have recorded this change. Reload the goal to see its current state.',
    };
  }
  const title = context === 'link' ? 'The link was not recorded' : 'The link was not changed';
  switch (code) {
    case 'stale_revision':
      return { title, message: 'The goal changed while you were choosing. Reload the goal, then review it again.' };
    case 'forbidden':
      return { title, message: 'You need the contributor role to link investigations.' };
    case 'journal_read_only':
      return { title, message: "This project's journal is read-only, so nothing was recorded." };
    case 'idempotency_conflict':
      return { title, message: 'This request conflicts with one already recorded. Reload the goal and try again.' };
    default:
      return { title, message: describeError(error) };
  }
}

/** The line shown after a link or unlink that succeeded, naming a concurrent change when there was one. */
export function linkedMessage(result: ResearchLinkResult): string {
  if (result.superseded_by_concurrent) {
    return result.linked
      ? 'The investigation is linked. Another change to this goal’s links was recorded at the same time.'
      : 'The investigation is not linked now. Another change to this goal’s links was recorded at the same time.';
  }
  return result.changed ? 'The investigation is linked to this goal.' : 'The investigation was already linked.';
}
