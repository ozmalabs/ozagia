/**
 * Security keys in the browser: base64url conversion, the option shapes the
 * console sends, and the two ceremonies (register a key, approve with one).
 * The console verifies everything; this module only moves bytes.
 */
import { postJson } from './api';

export const UNSUPPORTED_TEXT =
  'This browser cannot use security keys, so Physical approval is not available here. Use a browser with WebAuthn support.';
export const CANCELLED_TEXT = 'The security key approval was cancelled or timed out. Nothing was recorded.';

/** A WebAuthn ceremony the person did not finish, or a browser that cannot run one. */
export class SecurityKeyProblem extends Error {
  constructor(
    readonly kind: 'unsupported' | 'cancelled' | 'failed',
    message: string,
  ) {
    super(message);
  }
}

export function b64urlToBuffer(value: string): ArrayBuffer {
  const padded = value.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(padded + '='.repeat((4 - (padded.length % 4)) % 4));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes.buffer;
}

export function bufferToB64url(buffer: ArrayBuffer | ArrayBufferView): string {
  const bytes = buffer instanceof ArrayBuffer ? new Uint8Array(buffer) : new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** The creation options as the console sends them (base64url in place of ArrayBuffers). */
export interface CreationWire {
  rp: { id: string; name: string };
  user: { id: string; name: string; displayName: string };
  challenge: string;
  pubKeyCredParams: { type: 'public-key'; alg: number }[];
  timeout: number;
  excludeCredentials: { type: 'public-key'; id: string; transports?: AuthenticatorTransport[] }[];
  authenticatorSelection: { userVerification: UserVerificationRequirement; residentKey: ResidentKeyRequirement };
  attestation: AttestationConveyancePreference;
}

/** The request options as the console sends them. */
export interface RequestWire {
  challenge: string;
  timeout: number;
  rpId: string;
  allowCredentials: { type: 'public-key'; id: string; transports?: AuthenticatorTransport[] }[];
  userVerification: UserVerificationRequirement;
}

export function creationOptions(wire: CreationWire): PublicKeyCredentialCreationOptions {
  return {
    rp: wire.rp,
    user: { id: b64urlToBuffer(wire.user.id), name: wire.user.name, displayName: wire.user.displayName },
    challenge: b64urlToBuffer(wire.challenge),
    pubKeyCredParams: wire.pubKeyCredParams,
    timeout: wire.timeout,
    excludeCredentials: wire.excludeCredentials.map((item) => ({
      type: item.type,
      id: b64urlToBuffer(item.id),
      ...(item.transports ? { transports: item.transports } : {}),
    })),
    authenticatorSelection: wire.authenticatorSelection,
    attestation: wire.attestation,
  };
}

export function requestOptions(wire: RequestWire): PublicKeyCredentialRequestOptions {
  return {
    challenge: b64urlToBuffer(wire.challenge),
    timeout: wire.timeout,
    rpId: wire.rpId,
    allowCredentials: wire.allowCredentials.map((item) => ({
      type: item.type,
      id: b64urlToBuffer(item.id),
      ...(item.transports ? { transports: item.transports } : {}),
    })),
    userVerification: wire.userVerification,
  };
}

/** The assertion the console verifies: exactly these fields, base64url. */
export interface AssertionJson {
  id: string;
  rawId: string;
  response: { clientDataJSON: string; authenticatorData: string; signature: string; userHandle?: string };
}

/** The registration the console verifies: exactly these fields, base64url. */
export interface RegistrationJson {
  id: string;
  rawId: string;
  response: { clientDataJSON: string; attestationObject: string; transports?: string[] };
}

export function assertionJson(credential: PublicKeyCredential): AssertionJson {
  const response = credential.response as AuthenticatorAssertionResponse;
  const handle = response.userHandle ? bufferToB64url(response.userHandle) : undefined;
  return {
    id: credential.id,
    rawId: bufferToB64url(credential.rawId),
    response: {
      clientDataJSON: bufferToB64url(response.clientDataJSON),
      authenticatorData: bufferToB64url(response.authenticatorData),
      signature: bufferToB64url(response.signature),
      ...(handle ? { userHandle: handle } : {}),
    },
  };
}

export function registrationJson(credential: PublicKeyCredential): RegistrationJson {
  const response = credential.response as AuthenticatorAttestationResponse;
  const transports = typeof response.getTransports === 'function' ? response.getTransports() : [];
  return {
    id: credential.id,
    rawId: bufferToB64url(credential.rawId),
    response: {
      clientDataJSON: bufferToB64url(response.clientDataJSON),
      attestationObject: bufferToB64url(response.attestationObject),
      ...(transports.length ? { transports } : {}),
    },
  };
}

export function webauthnSupported(): boolean {
  return (
    typeof globalThis.PublicKeyCredential !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    typeof navigator.credentials?.get === 'function' &&
    typeof navigator.credentials?.create === 'function'
  );
}

/** Map a browser ceremony failure to the person's words. */
function problem(error: unknown): SecurityKeyProblem {
  if (error instanceof DOMException && (error.name === 'NotAllowedError' || error.name === 'AbortError')) {
    return new SecurityKeyProblem('cancelled', CANCELLED_TEXT);
  }
  const detail = error instanceof Error ? error.message : 'the browser stopped the request';
  return new SecurityKeyProblem('failed', `The security key did not complete the step: ${detail}.`);
}

/**
 * Ask the console for a challenge bound to ``digest``, then have the security
 * key sign it. Resolves with the assertion to send with the request.
 */
export async function physicalAssertion(digest: string): Promise<AssertionJson> {
  if (!webauthnSupported()) throw new SecurityKeyProblem('unsupported', UNSUPPORTED_TEXT);
  const reply = await postJson<{ publicKey: RequestWire }>('/api/assurance/physical/begin', { binding_digest: digest });
  let credential: Credential | null;
  try {
    credential = await navigator.credentials.get({ publicKey: requestOptions(reply.publicKey) });
  } catch (error) {
    throw problem(error);
  }
  if (!(credential instanceof PublicKeyCredential)) throw new SecurityKeyProblem('cancelled', CANCELLED_TEXT);
  return assertionJson(credential);
}

/**
 * Register a new security key. Needs a fresh sign-in first, and once the
 * account has a key, ``approval`` from one of them over the same binding.
 */
export async function registerSecurityKey(
  label: string | undefined,
  approval?: AssertionJson,
): Promise<{ credential_id: string; label: string }> {
  if (!webauthnSupported()) throw new SecurityKeyProblem('unsupported', UNSUPPORTED_TEXT);
  const reply = await postJson<{ publicKey: CreationWire }>(
    '/api/webauthn/register/begin',
    approval ? { webauthn: approval } : {},
  );
  let credential: Credential | null;
  try {
    credential = await navigator.credentials.create({ publicKey: creationOptions(reply.publicKey) });
  } catch (error) {
    throw problem(error);
  }
  if (!(credential instanceof PublicKeyCredential)) throw new SecurityKeyProblem('cancelled', CANCELLED_TEXT);
  const saved = await postJson<{ credential: { credential_id: string; label: string } }>(
    '/api/webauthn/register/finish',
    { ...registrationJson(credential), ...(label ? { label } : {}) },
  );
  return saved.credential;
}
