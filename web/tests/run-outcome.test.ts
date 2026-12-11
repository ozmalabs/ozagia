import { describe, expect, it } from 'vitest';
import {
  hasHiddenCharacters,
  markHiddenCharacters,
  REQUEST_STATUS_LABELS,
  requestedNotice,
  sendOutcome,
} from '../src/lib/run-copy';
import type { RunRequestView } from '../src/lib/types';

function request(overrides: Partial<RunRequestView> = {}): RunRequestView {
  return {
    id: 'a'.repeat(32),
    status: 'pending',
    project_id: 'proj',
    requester: { label: 'Bob', mine: true, short_id: 'abcd1234' },
    text: 'continue it',
    text_sha256: 'b'.repeat(64),
    hidden_characters: false,
    timeout_seconds: 1800,
    session: 'c'.repeat(32),
    target: { kind: 'continue', run: 'c'.repeat(32), owner_session: false, started_by: 'Bob' },
    created_at: 1,
    expires_at: 2,
    decided_at: null,
    decided_by: null,
    run_session: null,
    policy_version: 'v1',
    can_decide: false,
    can_cancel: true,
    ...overrides,
  };
}

describe('the outcome of a follow-up that an approver must decide', () => {
  it('a request reply is a requested outcome, never a started run', () => {
    const outcome = sendOutcome({
      schema: 'ozagia.console.run_request_created.v1',
      replayed: false,
      request: request(),
    });
    expect(outcome.kind).toBe('requested');
    if (outcome.kind !== 'requested') throw new Error('expected a request');
    expect(outcome.request.target.run).toBe('c'.repeat(32));
  });

  it('a run reply is a started outcome and keeps the replay flag as the console sent it', () => {
    const started = sendOutcome({
      schema: 'ozagia.console.run_submit.v1',
      session: 'c'.repeat(32),
      state: 'running',
      replayed: false,
      timeout_seconds: 1800,
    });
    expect(started).toEqual({ kind: 'started', session: 'c'.repeat(32), replayed: false });
    const replayed = sendOutcome({
      schema: 'ozagia.console.run_submit.v1',
      session: 'c'.repeat(32),
      state: 'running',
      replayed: true,
      timeout_seconds: 1800,
    });
    expect(replayed).toEqual({ kind: 'started', session: 'c'.repeat(32), replayed: true });
  });

  it('the notice for a pending follow-up says it was sent for approval and that the run has not continued', () => {
    const text = requestedNotice(request());
    expect(text).toMatch(/^Sent for approval\./);
    expect(text).toMatch(/has not reached this run/);
    expect(text).toMatch(/this run has not continued/);
    expect(text).not.toMatch(/was sent to the run|started/i);
  });

  it('a decided request reads as its status', () => {
    expect(requestedNotice(request({ status: 'rejected' }))).toBe('The request is rejected.');
  });

  it('a request closed because the requester lost access says so', () => {
    expect(REQUEST_STATUS_LABELS.revoked).toBe('Closed: the requester no longer has access');
    expect(REQUEST_STATUS_LABELS.approving).toBe('Being sent to the agent service');
  });
});

describe('hidden characters on the approver card', () => {
  it('marks a bidi override and a control character so they can be read', () => {
    const shown = markHiddenCharacters('pay\u202e 10\u0007');
    expect(shown).toBe('pay[U+202E] 10[U+0007]');
    expect(hasHiddenCharacters('pay\u202e 10')).toBe(true);
  });

  it('leaves ordinary text, tabs and newlines alone', () => {
    const plain = 'line one\nline two\tindented — café 😀';
    expect(markHiddenCharacters(plain)).toBe(plain);
    expect(hasHiddenCharacters(plain)).toBe(false);
  });
});
