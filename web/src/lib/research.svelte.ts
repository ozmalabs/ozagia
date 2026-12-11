/**
 * The investigation index for the Research list and the command palette: one
 * read of /api/research/investigations per visit, refreshed on request.
 */
import { describeError, getJson } from './api';
import type { InvestigationListing } from './types';

type Load = { status: 'idle' | 'loading' } | { status: 'ready'; data: InvestigationListing } | { status: 'error'; message: string };

export const research = $state<{ value: Load }>({ value: { status: 'idle' } });

let request: Promise<void> | null = null;

export function loadResearch(force = false): Promise<void> {
  if (request && !force) return request;
  if (research.value.status !== 'ready') research.value = { status: 'loading' };
  request = getJson<InvestigationListing>('/api/research/investigations')
    .then((data) => {
      research.value = { status: 'ready', data };
    })
    .catch((error) => {
      research.value = { status: 'error', message: describeError(error) };
    });
  return request;
}
