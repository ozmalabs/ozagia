import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it } from 'vitest';
import RunInstructionNote from '../src/components/RunInstructionNote.svelte';
import { gateInstructionText, isMapFacts, runNote, shortDigest } from '../src/lib/instruction';
import { goalFields } from '../src/lib/run-api';
import { href, matchRoute } from '../src/lib/routes';
import type { RunInstructionFacts } from '../src/lib/types';

const DIGEST = 'ab'.repeat(32);

function facts(overrides: Partial<RunInstructionFacts> = {}): RunInstructionFacts {
  return {
    state: 'confirmed',
    digest: DIGEST,
    rendered_length: 6_500,
    combined_length: 6_520,
    limit: 8_000,
    fits: true,
    ...overrides,
  };
}

describe('run note text', () => {
  it('says the map is sent, with its digest, its length and the limit, when it fits', () => {
    const note = runNote(facts())!;
    expect(note.tone).toBe('ok');
    expect(note.text).toBe(
      `The goal's instruction map (digest ${shortDigest(DIGEST)}) is sent with this request: 6500 characters. With your request the total is 6520 of 8000 characters.`,
    );
    expect(note.canSendWithout).toBe(false);
  });

  it('refuses a map that makes the request too long, and offers the explicit choice', () => {
    const note = runNote(facts({ fits: false, combined_length: 9_100 }))!;
    expect(note.tone).toBe('urgent');
    expect(note.text).toContain('over the 8000-character limit');
    expect(note.text).toContain('Shorten the request, or send it without the map.');
    expect(note.canSendWithout).toBe(true);
  });

  it('says a carried map is proposed and not applied, with its digest', () => {
    const note = runNote(facts({ state: 'carried', digest: DIGEST }))!;
    expect(note.text).toBe(
      `No confirmed instruction map for this revision; the previous one (digest ${shortDigest(DIGEST)}) is proposed and is not applied to this run. The run text says so.`,
    );
  });

  it('says a request sent without the map was that choice', () => {
    expect(runNote(facts({ state: 'omitted', digest: null }))!.text).toBe(
      "This request is sent without the goal's instruction map, at your choice.",
    );
  });

  it('shows nothing for a goal with no map, or for a refusal that carries findings only', () => {
    expect(runNote(facts({ state: 'none', digest: null }))).toBeNull();
    expect(runNote(null)).toBeNull();
    expect(runNote({ findings: [] })).toBeNull();
    expect(isMapFacts({ findings: [] })).toBe(false);
    expect(isMapFacts(facts())).toBe(true);
  });
});

describe('gate instruction text', () => {
  it('says a decision binds to the confirmed map', () => {
    expect(gateInstructionText({ state: 'confirmed', digest: DIGEST, carried_digest: null })).toBe(
      `Instruction map ${shortDigest(DIGEST)} is confirmed for this revision, and this decision binds to it.`,
    );
  });

  it('says a carried map is not bound by the decision', () => {
    expect(gateInstructionText({ state: 'carried', digest: null, carried_digest: DIGEST })).toBe(
      `No confirmed instruction map for this revision. The previous one (digest ${shortDigest(DIGEST)}) is proposed, and this decision does not bind to it.`,
    );
  });

  it('says nothing for a goal with no map', () => {
    expect(gateInstructionText({ state: 'none', digest: null, carried_digest: null })).toBeNull();
    expect(gateInstructionText(undefined)).toBeNull();
  });
});

describe('goal fields on a run request', () => {
  it('names the goal, and only sends the omit flag when the person chose it', () => {
    expect(goalFields(undefined)).toEqual({});
    expect(goalFields({ intent_id: 'intent-1' })).toEqual({ intent_id: 'intent-1' });
    expect(goalFields({ intent_id: 'intent-1', omit_instruction: true })).toEqual({
      intent_id: 'intent-1',
      omit_instruction: true,
    });
  });
});

describe('the goal runs route', () => {
  it('parses the goal from the path and builds it back', () => {
    const path = href.goalRun('fixture', 'intent-i2');
    expect(path).toBe('/p/fixture/g/intent-i2/run');
    expect(matchRoute(path)).toEqual({ name: 'runs', goal: { projectId: 'fixture', intentId: 'intent-i2' } });
  });

  it('keeps the plain runs page without a goal', () => {
    expect(matchRoute('/runs')).toEqual({ name: 'runs' });
  });

  it('keeps the goal page itself', () => {
    expect(matchRoute('/p/fixture/g/intent-i2')).toEqual({
      name: 'goal',
      projectId: 'fixture',
      intentId: 'intent-i2',
      lens: 'overview',
    });
  });
});

describe('RunInstructionNote', () => {
  afterEach(() => cleanup());

  it('offers send without the map only when the map is over the limit', () => {
    render(RunInstructionNote, { props: { facts: facts({ fits: false, combined_length: 9_100 }), onsendwithout: () => {} } });
    expect(screen.getByRole('button', { name: 'Send without the map' })).toBeTruthy();
    expect(screen.getByText(/too long to send with this request/)).toBeTruthy();
  });

  it('shows the length and no choice when the map fits', () => {
    render(RunInstructionNote, { props: { facts: facts(), onsendwithout: () => {} } });
    expect(screen.queryByRole('button', { name: 'Send without the map' })).toBeNull();
    expect(screen.getByText(/6500 characters/)).toBeTruthy();
  });
});
