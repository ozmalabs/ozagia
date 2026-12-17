/**
 * Pure helpers for the Run lens: labels, validation and error copy. No DOM,
 * so the rules can be unit-tested. Wording follows the TUI's Status and
 * Worklog (terminal_screen.py) where the TUI has a term for it.
 */
import type { Tone } from './attention';
import type { InferenceRole, InferenceSelection, RunState, RunsOverview, RunView } from './types';

export const INFERENCE_ROLES: Record<InferenceRole, string> = {
  planner: 'Planning', reviewer: 'Review', worker: 'Workers',
};

export function modelSelection(selection: InferenceSelection | null | undefined): string {
  if (!selection) return 'Not reported';
  if (selection.role_models) return (Object.keys(INFERENCE_ROLES) as InferenceRole[])
    .map((role) => `${INFERENCE_ROLES[role]}: ${selection.role_models?.[role] ?? 'OpenCode default'}`).join(' · ');
  const model = selection.model_override ?? 'Backend chooses the model';
  return selection.profile_id ? `${selection.profile_id} · ${model}` : model;
}

/** The most a follow-up's time limit may be: the console's TIMEOUT_MAX_S. */
export const FOLLOW_UP_TIMEOUT_MAX_S = 3600;

export const NOT_CONNECTED = 'No agent service is connected to this console';

export function stateLabel(state: RunState): string {
  switch (state) {
    case 'running':
      return 'Running';
    case 'finished':
      return 'Finished';
    case 'failed':
      return 'Failed';
    case 'interrupted':
      return 'Interrupted';
    default:
      return 'Unknown';
  }
}

/** Failed and interrupted runs need a response, so they take the Act level. */
export function stateTone(state: RunState): Tone {
  switch (state) {
    case 'running':
      return 'running';
    case 'finished':
      return 'ok';
    case 'failed':
      return 'danger';
    case 'interrupted':
      return 'act';
    default:
      return 'neutral';
  }
}

export interface Unavailable {
  title: string;
  detail: string;
}

/** Plain words for why the bridge cannot reach the service. Reasons come from agent_bridge.py. */
export function unavailable(reason: string | null, message: string | null): Unavailable {
  switch (reason) {
    case 'not_configured':
      return {
        title: NOT_CONNECTED,
        detail: 'Runs use the owner’s agent service. The console connects to it only when it is started with --agent-service.',
      };
    case 'socket_missing':
      return {
        title: 'The agent service is not running',
        detail: 'Start it from the owner’s terminal. The site never starts the service.',
      };
    case 'refused':
      return {
        title: 'The agent service is not accepting connections',
        detail: 'Restart it from the owner’s terminal, then reload this page.',
      };
    case 'protocol':
      return {
        title: 'The agent service speaks another protocol version',
        detail: 'Update the console and the service so they match.',
      };
    case 'root_mismatch':
      return {
        title: 'The agent service works on another workspace',
        detail: 'This console connects only to the service for its own project.',
      };
    case 'no_project':
      return {
        title: 'No project matches the agent service',
        detail: message ?? 'Register the service’s workspace as a project.',
      };
    case 'ambiguous_project':
      return {
        title: 'More than one project matches the agent service',
        detail: 'Keep one registered project for the service’s workspace.',
      };
    default:
      return { title: 'The agent service is unavailable', detail: message ?? 'Try again shortly.' };
  }
}

/** The Status line the TUI shows: COORDINATOR · Working · 1 active. */
export function coordinatorLine(view: RunView): string {
  const { coordinator, active_workers: active } = view.status;
  return `COORDINATOR · ${coordinator}${active ? ` · ${active} active` : ''}`;
}

export function agentLine(agent: { role: string; calls: number; edits: number }): string {
  return `${agent.role} · ${agent.calls} calls · ${agent.edits} edits`;
}

export function totalsLine(totals: { calls: number; edits: number }): string {
  return `Agent totals · ${totals.calls} calls · ${totals.edits} edits`;
}

/** Why Send or Cancel is off, in one sentence. Empty when the control is on. */
export function sendBlockedBy(view: RunView): string {
  if (view.state === 'running') return 'This run is still going. Wait for it to finish, or cancel it.';
  if (!view.controls.continue) {
    if (view.started_by?.mine) return 'Your role cannot send to runs on this project under its run policy.';
    return 'Only the person who started this run, or an owner, can send to it.';
  }
  return '';
}

export function requestError(text: string, limit: number): string | null {
  if (!text.trim()) return 'Write what the agent should do.';
  const over = text.length - limit;
  if (over > 0) return `Shorten the request by ${over} ${over === 1 ? 'character' : 'characters'}. The limit is ${limit}.`;
  return null;
}

export function timeoutError(value: number, max: number): string | null {
  if (!Number.isInteger(value) || value < 1 || value > max) {
    return `The timeout is whole seconds from 1 to ${max}.`;
  }
  return null;
}

export function timeoutText(seconds: number): string {
  if (seconds % 60 === 0) {
    const minutes = seconds / 60;
    return `${minutes} ${minutes === 1 ? 'minute' : 'minutes'}`;
  }
  return `${seconds} seconds`;
}

/** Short form of a hash or ID that never wraps mid-token. */
export function shortHash(value: string): string {
  return value.slice(0, 12);
}

/** Copy for a Run API error code. Unknown codes keep the server's sentence. */
export function errorCopy(code: string, message: string): string {
  switch (code) {
    case 'agent_service_not_connected':
      return NOT_CONNECTED + '.';
    case 'agent_busy':
      return 'The agent service is busy with another run. Wait for it to finish, then try again.';
    case 'agent_draining':
      return 'The agent service is draining and takes no new runs.';
    case 'agent_service_unavailable':
      return 'The agent service did not answer. Check its status, then try again.';
    case 'run_not_visible':
      return 'This run is not visible to you.';
    case 'run_not_found':
      return 'No such run.';
    case 'run_not_active':
      return 'This run is no longer running.';
    case 'rate_limited':
      return 'You have started too many runs this hour. Try again later.';
    case 'idempotency_conflict':
      return 'That request was already sent with other text. Write it again to send it.';
    case 'too_many_streams':
      return 'Too many live views of runs are open. Close one and reload.';
    case 'csrf_failed':
      return 'Reload the page and try again.';
    case 'forbidden':
      return 'Your role on this project does not allow this.';
    default:
      return message || 'The request failed.';
  }
}

/** True when a run has a state the page should keep watching. */
export function isWatched(state: RunState): boolean {
  return state === 'running';
}

/** Human age for a run's last update, from its millisecond timestamp. */
export function updatedText(ms: number, now: number): string {
  const seconds = Math.max(0, Math.round((now - ms) / 1000));
  if (seconds < 60) return 'just now';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return new Date(ms).toLocaleDateString();
}

export function serviceSummary(overview: RunsOverview): string {
  const parts: string[] = [];
  if (overview.project) parts.push(`Project ${overview.project.name}`);
  if (overview.service?.release) parts.push(`release ${overview.service.release}`);
  return parts.join(' · ');
}
