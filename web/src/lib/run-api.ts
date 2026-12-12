/** Requests the Run lens makes. Errors surface as ApiError with the server's code. */
import { getJson, postJson } from './api';
import type { RunPreview, RunRequestCreated, RunRequests, RunSubmitted, RunsOverview } from './types';

/** The assurance a start or decision sends after its preview: the digest the person saw, echoed back. */
export interface RunAssurance {
  binding_digest: string;
  assurance_policy_version: string;
  webauthn?: unknown;
}


export function loadRuns(): Promise<RunsOverview> {
  return getJson<RunsOverview>('/api/runs');
}

export function loadRequests(): Promise<RunRequests> {
  return getJson<RunRequests>('/api/runs/requests');
}

/**
 * The goal a run is for, and whether the person chose to send without the goal's map. The map is never
 * dropped silently: without `omit`, a map too long to send is refused with its size, not trimmed.
 */
export interface RunGoal {
  intent_id?: string;
  omit_instruction?: boolean;
}

/** The goal fields of a run request, only when a goal is named. */
export function goalFields(goal: RunGoal | undefined): RunGoal {
  if (!goal?.intent_id) return {};
  return goal.omit_instruction
    ? { intent_id: goal.intent_id, omit_instruction: true }
    : { intent_id: goal.intent_id };
}

export function previewRun(request: string, idempotencyKey: string, timeoutSeconds: number, session?: string, goal?: RunGoal) {
  return postJson<RunPreview>('/api/runs/preview', {
    request,
    idempotency_key: idempotencyKey,
    timeout_seconds: timeoutSeconds,
    ...(session ? { session } : {}),
    ...goalFields(goal),
  });
}

/** Starts a run or continues one. Under an approver policy for this person, the reply is a request instead. */
export function startRun(
  request: string,
  idempotencyKey: string,
  timeoutSeconds: number,
  session?: string,
  assurance?: RunAssurance,
  goal?: RunGoal,
): Promise<RunSubmitted | RunRequestCreated> {
  return postJson<RunSubmitted | RunRequestCreated>('/api/runs/submit', {
    request,
    idempotency_key: idempotencyKey,
    timeout_seconds: timeoutSeconds,
    ...(session ? { session } : {}),
    ...(assurance ?? {}),
    ...goalFields(goal),
  });
}

export function decideRequest(id: string, decision: 'approve' | 'reject', assurance: RunAssurance) {
  return postJson<{ id: string; status: string; run_session: string | null; recorded?: boolean }>(
    '/api/runs/requests/decide',
    { id, decision, ...assurance },
  );
}

export function cancelRequest(id: string) {
  return postJson<{ id: string; status: string }>('/api/runs/requests/cancel', { id });
}

export function cancelRun(session: string): Promise<{ cancelled: boolean }> {
  return postJson<{ cancelled: boolean }>('/api/runs/cancel', { session });
}
