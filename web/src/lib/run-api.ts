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

export function previewRun(request: string, idempotencyKey: string, timeoutSeconds: number, session?: string) {
  return postJson<RunPreview>('/api/runs/preview', {
    request,
    idempotency_key: idempotencyKey,
    timeout_seconds: timeoutSeconds,
    ...(session ? { session } : {}),
  });
}

/** Starts a run or continues one. Under an approver policy for this person, the reply is a request instead. */
export function startRun(
  request: string,
  idempotencyKey: string,
  timeoutSeconds: number,
  session?: string,
  assurance?: RunAssurance,
): Promise<RunSubmitted | RunRequestCreated> {
  return postJson<RunSubmitted | RunRequestCreated>('/api/runs/submit', {
    request,
    idempotency_key: idempotencyKey,
    timeout_seconds: timeoutSeconds,
    ...(session ? { session } : {}),
    ...(assurance ?? {}),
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
