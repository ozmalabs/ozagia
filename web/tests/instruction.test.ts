import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import InstructionMap from '../src/components/InstructionMap.svelte';
import {
  blockedText,
  blockingFindings,
  confirmLabel,
  instructionProblem,
  instructionStatus,
  shortDigest,
} from '../src/lib/instruction';
import type { GoalPayload, InstructionFinding, InstructionPanel } from '../src/lib/types';

const postJson = vi.fn();
const loadGoal = vi.fn();
vi.mock('../src/lib/api', () => ({
  postJson: (...args: unknown[]) => postJson(...args),
  getJson: vi.fn(),
  randomId: () => 'key-1',
  describeError: (error: unknown) => (error as Error).message ?? 'The request failed.',
}));
vi.mock('../src/lib/goal.svelte', () => ({
  loadGoal: (...args: unknown[]) => loadGoal(...args),
}));

const DIGEST = 'ab'.repeat(32);
const OLD = 'cd'.repeat(32);
const REVISION = '11'.repeat(32);

function proposal(overrides: Partial<InstructionPanel> = {}): InstructionPanel {
  return {
    revision_hash: REVISION,
    effective_digest: null,
    effective: null,
    pending: { digest: DIGEST, mode: 'proposal', by: 'compiler', at: 1, record_id: 'r1', seq: 4 },
    carry: null,
    shown: {
      digest: DIGEST,
      status: 'proposal',
      by: 'compiler',
      at: 1,
      prose: 'Goal\n  Reject duplicate keys.\n\nChecks\n  c1: python -m pytest -q',
      error: null,
      incomplete_acceptance: [],
      findings: [],
    },
    can_confirm: true,
    ...overrides,
  };
}

const BLOCK: InstructionFinding = {
  code: 'scope_conflict',
  severity: 'block',
  nodes: ['docs/private/x.md', 'docs/private/*'],
  message: 'Write path docs/private/x.md is also forbidden by docs/private/*.',
};
const WARN: InstructionFinding = {
  code: 'no_checks',
  severity: 'warn',
  nodes: [],
  message: 'The map names no check to run.',
};

/** A carry: the confirmed map of revision 1, offered for revision 2 and not recorded yet. */
function carried(overrides: Partial<InstructionPanel> = {}): InstructionPanel {
  return proposal({
    pending: null,
    carry: {
      digest: DIGEST,
      source_revision: 1,
      source_revision_hash: OLD,
      recorded: false,
      changes: ['The requested outcome changed from "Ship it" to "Ship it safely".'],
    },
    shown: { ...proposal().shown!, status: 'carried', by: null, at: null },
    ...overrides,
  });
}

function goal(panel: InstructionPanel | null, writes = true): GoalPayload {
  return {
    project_id: 'fixture',
    intent_id: 'intent-i2',
    writes,
    instruction: panel,
  } as unknown as GoalPayload;
}

describe('instruction status', () => {
  it('says a proposal is not in effect and whether runs use a confirmed map', () => {
    expect(instructionStatus(proposal())).toBe('Proposed by compiler. Not in effect yet. Runs do not use it until it is confirmed.');
    const withOld = proposal({
      effective_digest: OLD,
      effective: { digest: OLD, mode: 'confirmed', by: 'owner', at: 0, record_id: 'r0', seq: 2 },
    });
    expect(instructionStatus(withOld)).toContain(`Runs still use the map confirmed as ${shortDigest(OLD)}.`);
  });

  it('says a confirmed map is in effect and who confirmed it', () => {
    const confirmed = proposal({
      pending: null,
      effective_digest: DIGEST,
      shown: { ...proposal().shown!, status: 'confirmed', by: 'owner' },
    });
    expect(instructionStatus(confirmed)).toBe('Confirmed by owner. Runs for this goal send these requirements.');
  });

  it('says a goal with no map sends the message alone', () => {
    expect(instructionStatus(proposal({ shown: null, pending: null }))).toContain('Runs send the message alone');
  });

  it('shows the first twelve characters of a digest', () => {
    expect(shortDigest(DIGEST)).toBe('abababababab');
  });

  it('says a carried map is from an earlier revision and is not in effect until confirmed', () => {
    expect(instructionStatus(carried())).toBe(
      'Carried forward from revision 1. Not in effect for this revision until you confirm it. Runs send the message alone until then.',
    );
  });

  it('says a recorded carry is a proposal that came from an earlier revision', () => {
    const recorded = proposal({ carry: { ...carried().carry!, recorded: true } });
    expect(instructionStatus(recorded)).toBe('Proposed by compiler. Not in effect yet. It was carried forward from revision 1. Runs do not use it until it is confirmed.');
  });

  it('labels the confirm button for a carried map as a confirmation for this revision', () => {
    expect(confirmLabel(carried())).toBe('Confirm for this revision');
    expect(confirmLabel(proposal({ carry: { ...carried().carry!, recorded: true } }))).toBe('Confirm for this revision');
    expect(confirmLabel(proposal())).toBe('Confirm this map');
  });
});

describe('dispatch findings', () => {
  it('keeps only the blocking findings', () => {
    expect(blockingFindings([BLOCK, WARN])).toEqual([BLOCK]);
    expect(blockingFindings([WARN])).toEqual([]);
  });

  it('says how many checks block confirmation, and what the person can add', () => {
    expect(blockedText([BLOCK, WARN])).toMatch(/^One check blocks confirmation\. /);
    expect(blockedText([BLOCK, BLOCK])).toMatch(/^2 checks block confirmation/);
    expect(blockedText([WARN])).toBe('');
  });

  it('names the fix for a refused dispatch', () => {
    expect(instructionProblem({ code: 'dispatch_blocked', message: 'x' }).message).toMatch(/blocking finding/);
  });
});

describe('instruction problems', () => {
  it('names the fix for each refusal the confirm route gives', () => {
    const cases: [string, RegExp][] = [
      ['stale_revision', /Reload the goal/],
      ['instruction_not_pending', /awaiting confirmation now/],
      ['incomplete_instruction_map', /must name one/],
      ['forbidden', /contributor role/],
      ['journal_read_only', /read-only/],
      ['instruction_content_invalid', /digest does not match its content/],
    ];
    for (const [code, message] of cases) {
      expect(instructionProblem({ code, message: 'x' })).toEqual({
        title: 'The map was not confirmed',
        message: expect.stringMatching(message),
      });
    }
  });

  it('falls back to the server message for any other refusal', () => {
    expect(instructionProblem(new Error('the journal is busy')).message).toBe('the journal is busy');
  });
});

describe('InstructionMap panel', () => {
  beforeEach(() => {
    postJson.mockReset();
    postJson.mockResolvedValue({ changed: true, duplicate: false });
    loadGoal.mockReset();
    loadGoal.mockResolvedValue(undefined);
  });

  afterEach(() => cleanup());

  it('shows the heading, the status, the digest and the map as people read it', () => {
    render(InstructionMap, { props: { goal: goal(proposal()) } });
    expect(screen.getByRole('heading', { name: 'Instruction map' })).toBeTruthy();
    expect(screen.getByText('Proposal')).toBeTruthy();
    expect(screen.getByText(/Proposed by compiler/)).toBeTruthy();
    expect(screen.getByTitle(DIGEST).textContent).toBe(shortDigest(DIGEST));
    expect(screen.getByText(/full digest/).textContent).toContain(DIGEST);
    expect(screen.getByText(/Reject duplicate keys/).closest('pre')).toBeTruthy();
  });

  it('confirms the shown digest against the current revision, then reloads the goal', async () => {
    render(InstructionMap, { props: { goal: goal(proposal()) } });
    await fireEvent.click(screen.getByRole('button', { name: 'Confirm this map' }));
    await waitFor(() => expect(loadGoal).toHaveBeenCalledWith('fixture', 'intent-i2'));
    expect(postJson).toHaveBeenCalledWith('/api/instruction/confirm', {
      project_id: 'fixture',
      intent_id: 'intent-i2',
      digest: DIGEST,
      expected_revision_hash: REVISION,
      idempotency_key: 'key-1',
    });
    expect(await screen.findByText(/The instruction map is confirmed/)).toBeTruthy();
  });

  it('reports a refused confirmation and still reloads the goal', async () => {
    postJson.mockRejectedValue(Object.assign(new Error('changed'), { code: 'stale_revision' }));
    render(InstructionMap, { props: { goal: goal(proposal()) } });
    await fireEvent.click(screen.getByRole('button', { name: 'Confirm this map' }));
    expect(await screen.findByText(/Reload the goal and review the map again/)).toBeTruthy();
    expect(loadGoal).toHaveBeenCalled();
  });

  it('offers no confirm button when the viewer cannot confirm, and says why', () => {
    render(InstructionMap, { props: { goal: goal(proposal({ can_confirm: false }), false) } });
    expect(screen.queryByRole('button', { name: 'Confirm this map' })).toBeNull();
    expect(screen.getByText(/Confirming a map needs the contributor role/)).toBeTruthy();
  });

  it('shows no confirm button for a confirmed map', () => {
    const panel = proposal({
      pending: null,
      effective_digest: DIGEST,
      can_confirm: false,
      shown: { ...proposal().shown!, status: 'confirmed', by: 'owner' },
    });
    render(InstructionMap, { props: { goal: goal(panel) } });
    expect(screen.getByText('Confirmed')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Confirm this map' })).toBeNull();
  });

  it('says a proposal with an unnamed check cannot be confirmed yet', () => {
    const panel = proposal({
      can_confirm: false,
      shown: { ...proposal().shown!, incomplete_acceptance: ['a1'] },
    });
    render(InstructionMap, { props: { goal: goal(panel) } });
    expect(screen.getByText(/Needs a check before it can be confirmed: a1/)).toBeTruthy();
  });

  it('says what is wrong when the stored map cannot be read', () => {
    const panel = proposal({
      can_confirm: false,
      shown: { ...proposal().shown!, prose: null, error: 'instruction_content_invalid' },
    });
    render(InstructionMap, { props: { goal: goal(panel) } });
    expect(screen.getByText('This map cannot be shown')).toBeTruthy();
  });

  it('shows the carried map, what changed, and confirms it for this revision in one step', async () => {
    render(InstructionMap, { props: { goal: goal(carried()) } });
    expect(screen.getByText('Carried forward')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'What changed since revision 1' })).toBeTruthy();
    expect(screen.getByText(/requested outcome changed from "Ship it"/)).toBeTruthy();
    await fireEvent.click(screen.getByRole('button', { name: 'Confirm for this revision' }));
    await waitFor(() => expect(loadGoal).toHaveBeenCalledWith('fixture', 'intent-i2'));
    expect(postJson).toHaveBeenCalledWith('/api/instruction/confirm', expect.objectContaining({ digest: DIGEST }));
  });

  it('lists blocking findings, explains them, and offers no confirm button', () => {
    const panel = proposal({ can_confirm: false, shown: { ...proposal().shown!, findings: [BLOCK, WARN] } });
    render(InstructionMap, { props: { goal: goal(panel) } });
    expect(screen.getByText('Blocking checks')).toBeTruthy();
    expect(screen.getByText(/One check blocks confirmation/)).toBeTruthy();
    expect(screen.getByText(/is also forbidden by docs\/private/)).toBeTruthy();
    expect(screen.getByLabelText('Warnings about this map').textContent).toContain('The map names no check to run.');
    expect(screen.queryByRole('button', { name: 'Confirm this map' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Confirm for this revision' })).toBeNull();
  });

  it('shows an empty state for a goal with no map', () => {
    render(InstructionMap, { props: { goal: goal(proposal({ shown: null, pending: null, can_confirm: false })) } });
    expect(screen.getByText('No instruction map is recorded for this revision.')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
