import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  CANCELLED_TEXT,
  SecurityKeyProblem,
  UNSUPPORTED_TEXT,
  assertionJson,
  b64urlToBuffer,
  bufferToB64url,
  creationOptions,
  physicalAssertion,
  registerSecurityKey,
  registrationJson,
  requestOptions,
  webauthnSupported,
} from '../src/lib/webauthn';

const bytes = (...values: number[]) => new Uint8Array(values).buffer;

describe('base64url', () => {
  it('round-trips every length, so padding is restored correctly', () => {
    for (let length = 0; length < 9; length += 1) {
      const data = Uint8Array.from({ length }, (_, index) => (index * 37 + 250) % 256);
      const text = bufferToB64url(data.buffer);
      expect(text).not.toMatch(/[+/=]/);
      expect(new Uint8Array(b64urlToBuffer(text))).toEqual(data);
    }
  });

  it('uses the URL-safe alphabet', () => {
    expect(bufferToB64url(bytes(0xfb, 0xff))).toBe('-_8');
    expect(new Uint8Array(b64urlToBuffer('-_8'))).toEqual(new Uint8Array([0xfb, 0xff]));
  });
});

describe('option conversion', () => {
  it('turns creation options into the ArrayBuffers the browser needs', () => {
    const options = creationOptions({
      rp: { id: 'ozagia.example', name: 'Ozagia' },
      user: { id: bufferToB64url(bytes(1, 2, 3)), name: 'me@example', displayName: 'Me' },
      challenge: bufferToB64url(bytes(9, 9)),
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      timeout: 300000,
      excludeCredentials: [{ type: 'public-key', id: bufferToB64url(bytes(4)), transports: ['usb'] }],
      authenticatorSelection: { userVerification: 'required', residentKey: 'discouraged' },
      attestation: 'none',
    });
    expect(new Uint8Array(options.user.id as ArrayBuffer)).toEqual(new Uint8Array([1, 2, 3]));
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(new Uint8Array([9, 9]));
    const excluded = options.excludeCredentials?.[0];
    expect(new Uint8Array(excluded?.id as ArrayBuffer)).toEqual(new Uint8Array([4]));
    expect(excluded?.transports).toEqual(['usb']);
    expect(options.rp).toEqual({ id: 'ozagia.example', name: 'Ozagia' });
  });

  it('turns request options into the ArrayBuffers the browser needs', () => {
    const options = requestOptions({
      challenge: bufferToB64url(bytes(7)),
      timeout: 300000,
      rpId: 'ozagia.example',
      allowCredentials: [{ type: 'public-key', id: bufferToB64url(bytes(5, 6)) }],
      userVerification: 'required',
    });
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(new Uint8Array([7]));
    expect(new Uint8Array(options.allowCredentials?.[0].id as ArrayBuffer)).toEqual(new Uint8Array([5, 6]));
    expect(options.allowCredentials?.[0].transports).toBeUndefined();
  });
});

describe('what the site sends back', () => {
  it('sends exactly the assertion fields the console verifies', () => {
    const credential = {
      id: 'cred-id',
      rawId: bytes(1, 2),
      response: {
        clientDataJSON: bytes(3),
        authenticatorData: bytes(4),
        signature: bytes(5),
        userHandle: null,
      },
      type: 'public-key',
      authenticatorAttachment: 'cross-platform',
      getClientExtensionResults: () => ({}),
    } as unknown as PublicKeyCredential;
    expect(assertionJson(credential)).toEqual({
      id: 'cred-id',
      rawId: bufferToB64url(bytes(1, 2)),
      response: {
        clientDataJSON: bufferToB64url(bytes(3)),
        authenticatorData: bufferToB64url(bytes(4)),
        signature: bufferToB64url(bytes(5)),
      },
    });
  });

  it('includes a user handle and the transports of a registration when the browser gives them', () => {
    const assertion = assertionJson({
      id: 'x',
      rawId: bytes(1),
      response: { clientDataJSON: bytes(1), authenticatorData: bytes(1), signature: bytes(1), userHandle: bytes(2) },
    } as unknown as PublicKeyCredential);
    expect(assertion.response.userHandle).toBe(bufferToB64url(bytes(2)));
    const registration = registrationJson({
      id: 'x',
      rawId: bytes(1),
      response: {
        clientDataJSON: bytes(1),
        attestationObject: bytes(2),
        getTransports: () => ['usb', 'nfc'],
      },
    } as unknown as PublicKeyCredential);
    expect(registration.response.transports).toEqual(['usb', 'nfc']);
    expect(Object.keys(registration).sort()).toEqual(['id', 'rawId', 'response']);
  });
});

describe('when the browser cannot run a ceremony', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('reports no WebAuthn support, and refuses to start a Physical approval', async () => {
    expect(webauthnSupported()).toBe(false);
    const error = await physicalAssertion('a'.repeat(64)).catch((failure: unknown) => failure);
    expect(error).toBeInstanceOf(SecurityKeyProblem);
    expect((error as SecurityKeyProblem).kind).toBe('unsupported');
    expect((error as Error).message).toBe(UNSUPPORTED_TEXT);
  });

  it('says so plainly when the person cancels the key prompt', async () => {
    class FakeCredential {}
    vi.stubGlobal('PublicKeyCredential', FakeCredential);
    vi.stubGlobal('navigator', {
      credentials: { get: vi.fn().mockRejectedValue(new DOMException('no', 'NotAllowedError')), create: vi.fn() },
    });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ publicKey: { challenge: 'AAAA', timeout: 1, rpId: 'x', allowCredentials: [], userVerification: 'required' } }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ));
    expect(webauthnSupported()).toBe(true);
    const error = (await physicalAssertion('b'.repeat(64)).catch((failure: unknown) => failure)) as SecurityKeyProblem;
    expect(error.kind).toBe('cancelled');
    expect(error.message).toBe(CANCELLED_TEXT);
  });

  it('reports a key that could not complete a registration without a stack trace', async () => {
    vi.stubGlobal('PublicKeyCredential', class {});
    vi.stubGlobal('navigator', { credentials: { get: vi.fn(), create: vi.fn().mockRejectedValue(new Error('device busy')) } });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ publicKey: { rp: { id: 'x', name: 'Ozagia' }, user: { id: 'AQ', name: 'u', displayName: 'u' }, challenge: 'AA', pubKeyCredParams: [], timeout: 1, excludeCredentials: [], authenticatorSelection: { userVerification: 'required', residentKey: 'discouraged' }, attestation: 'none' } }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ));
    const error = (await registerSecurityKey('Desk').catch((failure: unknown) => failure)) as SecurityKeyProblem;
    expect(error.kind).toBe('failed');
    expect(error.message).toContain('device busy');
  });
});
