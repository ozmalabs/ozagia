/**
 * Gate assurance on the site. A write that needs a fresh sign-in is parked in
 * this tab's sessionStorage, the person signs in again, and the page resumes
 * with the same request. The console checks the binding digest again, so a
 * parked request cannot be replayed against a gate that has changed.
 */
import { postJson } from './api';
import type { AssuranceLevel } from './types';

const KEY = 'ozagia.pendingAssurance';
/** Parked requests expire after this long; the console's grant lasts five minutes. */
export const PARKED_MS = 10 * 60 * 1000;

export const LEVEL_LABELS: Record<AssuranceLevel, string> = {
  automatic: 'Automatic',
  confirm: 'Confirm',
  reauthenticate: 'Re-authenticate',
  physical: 'Physical',
  terminal: 'Terminal',
};

/**
 * The conditions the automatic-v1 evaluator checks before the policy approves a
 * gate. The policy editor lists them when a project is switched to automatic.
 */
export const AUTOMATIC_CONDITIONS: readonly string[] = [
  'The gate is required, still pending, and bound to the goal’s current revision.',
  'The goal is active and linked to this project.',
  'Every evidence reference names current, passed validation for the current revision, recorded by the validator.',
  'A change applied on this goal matches the gate’s target and action digest.',
  'The gate is an ordinary operator review, not an integration gate such as a telemetry baseline review.',
  'The goal has no effects waiting for reconciliation.',
  'The policy still says automatic for this gate when the decision is recorded.',
];

/** What an automatic level means to the person reviewing a write at that level. */
export function automaticNote(mode: 'decision' | 'evidence'): string {
  return mode === 'decision'
    ? 'Approved automatically when its conditions hold; you may also decide it.'
    : 'Evidence is never recorded automatically. You record it now.';
}

/** Who made a journal change, in words. A policy actor is named by its policy version, not a person. */
export function actorLabel(actor: string): string {
  const at = actor.lastIndexOf('@');
  if (actor.startsWith('policy:') && at > 'policy:'.length) return `Gate policy ${actor.slice(at + 1)}`;
  return actor;
}

/** Why the site cannot take a write at this level, in the person's words. */
export const REFUSAL_TEXT: Record<string, string> = {
  terminal_confirmation_unavailable:
    "This gate needs the owner's typed confirmation at the console's terminal. A signed-in console cannot record it.",
  assurance_unavailable: 'This level needs an approval this console cannot give yet, so nothing can be recorded here.',
  gate_not_pending: 'This gate is no longer waiting for a decision.',
  policy_change_requires_cli:
    'A local console changes gate policy from a terminal: run ozagia access policy set --project PROJECT.',
  policy_unchanged: 'The policy is the same as the one in force.',
  physical_unavailable:
    'Physical approval needs the optional site extra on this server, so nothing can be recorded here.',
  physical_origin_unavailable:
    "Physical approval needs this console's public address to be https, so nothing can be recorded here.",
  no_security_key:
    'Physical approval needs a security key on your account. Add one on the Security keys page, then approve again.',
  webauthn_unavailable: 'The security key registry cannot be read right now, so Physical approval is paused.',
};

export interface ParkedAssurance {
  kind: 'decision' | 'evidence' | 'policy' | 'run' | 'run-decision' | 'inference';
  scope: string;
  digest: string;
  endpoint: string;
  /** The exact request to send once signed in; it keeps its idempotency key. */
  body: Record<string, unknown>;
  at: number;
  /** Who parked it; another person signing in on this tab never sees it. */
  principal?: string;
}

let principal = '';

/** Set from the session: parked requests belong to the person who parked them. */
export function setParkedPrincipal(value: string): void {
  principal = value;
}

function store(): Storage | null {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

export function park(parked: ParkedAssurance): void {
  store()?.setItem(KEY, JSON.stringify({ ...parked, principal }));
}

export function parkedFor(kind: ParkedAssurance['kind'], scope: string): ParkedAssurance | null {
  try {
    const raw = store()?.getItem(KEY);
    if (!raw) return null;
    const parked = JSON.parse(raw) as ParkedAssurance;
    if (!principal || parked.principal !== principal) {
      clearParked();
      return null;
    }
    if (parked.kind !== kind || parked.scope !== scope || Date.now() - parked.at > PARKED_MS) return null;
    return parked;
  } catch {
    return null;
  }
}

export function clearParked(): void {
  store()?.removeItem(KEY);
}

/**
 * Park the request and send the person to sign in again. The promise never
 * settles on success: the page leaves for the identity provider and returns.
 */
export async function signInAgain(parked: ParkedAssurance): Promise<void> {
  park({ ...parked, at: Date.now() });
  try {
    const reply = await postJson<{ login_url: string }>('/api/assurance/reauth', {
      binding_digest: parked.digest,
      return: location.pathname,
    });
    location.assign(reply.login_url);
  } catch (error) {
    clearParked();
    throw error;
  }
  await new Promise<void>(() => {});
}

/** The first characters of a digest, with the full value kept for the title. */
export function shortDigest(digest: string): string {
  return digest.length > 16 ? `${digest.slice(0, 12)}…` : digest;
}
