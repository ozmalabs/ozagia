/** Words for the Run lens's ends, owners and requests. Pure, so it can be unit-tested. */
import type { RunRequestCreated, RunRequestStatus, RunRequestView, RunState, RunSubmitted } from './types';

/** Why a live view stopped, as the console reports it (agent_bridge.events). */
export function endCopy(reason: string, state?: RunState | string): string {
  switch (reason) {
    case 'turn_finished':
      if (state === 'failed') return 'The turn failed.';
      if (state === 'interrupted') return 'The turn was interrupted before it finished.';
      return 'The turn has finished.';
    case 'access_ended':
      return 'Your access to this run ended, so the live view stopped. Ask the owner for access, or reload to check again.';
    case 'not_found':
      return 'This run is no longer in the agent service, so the live view stopped.';
    case 'server_stopping':
      return 'The console is restarting, so the live view paused. It resumes when the console is back.';
    case 'time_limit':
      return 'The live view reached its time limit and is reconnecting.';
    default:
      return 'The live view stopped.';
  }
}

/** Who started a run, when the console says the owner is not a site principal. */
export function ownerText(session: { owner_session: boolean; owner_known?: boolean }): string {
  if (!session.owner_session) return '';
  return session.owner_known === false
    ? 'owner of this run unknown — older than the run history'
    : 'Owner session';
}

export const REQUEST_STATUS_LABELS: Record<RunRequestStatus, string> = {
  pending: 'Waiting for an approver',
  approving: 'Being sent to the agent service',
  approved: 'Approved and started',
  rejected: 'Rejected',
  expired: 'Expired: nobody decided within a day',
  cancelled: 'Cancelled by the requester',
  revoked: 'Closed: the requester no longer has access',
  unconfirmed: 'The service may have started it. Check the run list before asking again.',
};

export function requestTone(status: RunRequestStatus): 'act' | 'ok' | 'neutral' | 'running' {
  switch (status) {
    case 'pending':
      return 'act';
    case 'approved':
      return 'ok';
    case 'approving':
      return 'running';
    case 'unconfirmed':
      return 'act';
    default:
      return 'neutral';
  }
}

/** Control and bidirectional characters, as the console refuses them in a request. */
const HIDDEN = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g;

/** Replaces hidden characters with a visible mark, so the approver reads what the agent would read. */
export function markHiddenCharacters(text: string): string {
  return text.replace(HIDDEN, (char) => `[U+${char.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')}]`);
}

/** Whether text holds a character from markHiddenCharacters' set. */
export function hasHiddenCharacters(text: string): boolean {
  return new RegExp(HIDDEN.source).test(text);
}

/** What a start or follow-up turned into: a run that started, or a request an approver must decide. */
export type SendOutcome =
  | { kind: 'started'; session: string; replayed: boolean }
  | { kind: 'requested'; request: RunRequestView };

export function sendOutcome(reply: RunSubmitted | RunRequestCreated): SendOutcome {
  if ('request' in reply) return { kind: 'requested', request: reply.request };
  return { kind: 'started', session: reply.session, replayed: reply.replayed === true };
}

/** The line under the composer after a follow-up went to an approver. It never says the turn was sent. */
export function requestedNotice(request: RunRequestView): string {
  if (request.status === 'pending') {
    return 'Sent for approval. The follow-up has not reached this run. It is sent once an approver agrees; this run has not continued.';
  }
  return `The request is ${REQUEST_STATUS_LABELS[request.status].toLowerCase()}.`;
}
