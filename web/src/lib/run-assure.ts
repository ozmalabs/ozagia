/**
 * Meets the level a run start or decision needs, then sends it with the
 * assurance. Shared by the Runs page and the run page, so a follow-up is
 * assured exactly as a new start is.
 */
import { ApiError } from './api';
import { signInAgain, type ParkedAssurance } from './assurance';
import type { RunAssurance } from './run-api';
import type { RunLevel } from './types';
import { physicalAssertion, UNSUPPORTED_TEXT, webauthnSupported } from './webauthn';

/**
 * Confirm is the digest the preview showed. Re-authenticate needs a fresh
 * sign-in for this digest (parked, so the page resumes after it). Physical
 * needs the security key to sign the digest. Returns undefined when the page
 * has left for a sign-in.
 */
export async function assureRun<T>(
  level: RunLevel,
  digest: string,
  version: string,
  ready: boolean,
  parked: ParkedAssurance,
  send: (assurance: RunAssurance) => Promise<T>,
): Promise<T | undefined> {
  const base = { binding_digest: digest, assurance_policy_version: version };
  if (level === 'physical') {
    if (!webauthnSupported()) throw new Error(UNSUPPORTED_TEXT);
    return send({ ...base, webauthn: await physicalAssertion(digest) });
  }
  if (level === 'reauthenticate') {
    if (!ready) {
      await signInAgain({ ...parked, digest });
      return undefined;
    }
    try {
      return await send(base);
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === 'reauthentication_required') {
        await signInAgain({ ...parked, digest });
        return undefined;
      }
      throw failure;
    }
  }
  return send(base);
}
