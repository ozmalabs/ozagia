import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  PARKED_MS,
  clearParked,
  park,
  parkedFor,
  setParkedPrincipal,
  shortDigest,
  type ParkedAssurance,
} from '../src/lib/assurance';

const parked = (over: Partial<ParkedAssurance> = {}): ParkedAssurance => ({
  kind: 'decision',
  scope: 'proj/goal/gate-1',
  digest: 'a'.repeat(64),
  endpoint: '/api/decision/record',
  body: { idempotency_key: 'k1', decision: 'rejected' },
  at: Date.now(),
  ...over,
});

describe('parked sign-in requests', () => {
  beforeEach(() => {
    sessionStorage.clear();
    setParkedPrincipal('iss alice');
  });
  afterEach(() => {
    sessionStorage.clear();
  });

  it('returns a parked request only for the same kind and scope', () => {
    park(parked());
    expect(parkedFor('decision', 'proj/goal/gate-1')?.body.idempotency_key).toBe('k1');
    expect(parkedFor('decision', 'proj/goal/gate-2')).toBeNull();
    expect(parkedFor('evidence', 'proj/goal/gate-1')).toBeNull();
  });

  it('expires after the parking window', () => {
    park(parked({ at: Date.now() - PARKED_MS - 1000 }));
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
    park(parked({ at: Date.now() - 1000 }));
    expect(parkedFor('decision', 'proj/goal/gate-1')).not.toBeNull();
  });

  it('belongs to the person who parked it', () => {
    park(parked());
    setParkedPrincipal('iss bob');
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
    setParkedPrincipal('iss alice');
    // Seen by someone else, it was discarded, not just hidden.
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
  });

  it('is not returned when nobody is signed in', () => {
    park(parked());
    setParkedPrincipal('');
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
  });

  it('clears what it stored', () => {
    park(parked());
    clearParked();
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
  });

  it('ignores damaged storage rather than failing', () => {
    sessionStorage.setItem('ozagia.pendingAssurance', '{not json');
    expect(parkedFor('decision', 'proj/goal/gate-1')).toBeNull();
  });
});

describe('shortDigest', () => {
  it('shortens long digests and keeps short ones', () => {
    expect(shortDigest('a'.repeat(64))).toBe('aaaaaaaaaaaa…');
    expect(shortDigest('abc')).toBe('abc');
  });
});

describe('automatic gates', () => {
  it('explains an automatic decision and says evidence is never automatic', async () => {
    const { automaticNote, AUTOMATIC_CONDITIONS } = await import('../src/lib/assurance');
    expect(automaticNote('decision')).toBe('Approved automatically when its conditions hold; you may also decide it.');
    expect(automaticNote('evidence')).toMatch(/never recorded automatically/);
    expect(AUTOMATIC_CONDITIONS).toHaveLength(7);
    expect(AUTOMATIC_CONDITIONS.join(' ')).toMatch(/current, passed validation/);
  });

  it('names a policy actor by its policy version, and leaves a person as written', async () => {
    const { actorLabel } = await import('../src/lib/assurance');
    expect(actorLabel('policy:proj@proj.v3')).toBe('Gate policy proj.v3');
    expect(actorLabel('oidc:user-1@https://issuer.example/')).toBe('oidc:user-1@https://issuer.example/');
    expect(actorLabel('policy:')).toBe('policy:');
  });
});
