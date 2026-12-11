import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import NodeInspector from '../src/components/NodeInspector.svelte';
import {
  countsLine,
  fieldText,
  filterListing,
  linkedMessage,
  linkProblem,
  matchesInvestigation,
  nodeIdOf,
  nodeTypeLabel,
  unavailableReason,
  unlinkedFor,
} from '../src/lib/research';
import { href, matchRoute } from '../src/lib/routes';
import type {
  InvestigationProjectListing,
  InvestigationSummary,
  ResearchLinkResult,
  ResearchNodeDetail,
} from '../src/lib/types';

const getJson = vi.fn();
vi.mock('../src/lib/api', () => ({
  getJson: (...args: unknown[]) => getJson(...args),
  postJson: vi.fn(),
  describeError: (error: unknown) => String(error),
}));

function investigation(overrides: Partial<InvestigationSummary> = {}): InvestigationSummary {
  return {
    project_id: 'proj',
    investigation_id: 'inv-x',
    question: 'Does X cause Y?',
    mode: 'empirical',
    created_at: '2026-12-10T09:00:00Z',
    last_event_at: '2026-12-10T10:00:00Z',
    file_modified_ms: 0,
    bytes: 100,
    counts: {
      references: 1,
      sources: 1,
      claims: 2,
      evidence: 1,
      contradictions: 1,
      open_contradictions: 1,
      contradicted_claims: 0,
    },
    linked_goals: [{ intent_id: 'goal', title: 'Ship the release' }],
    ...overrides,
  };
}

describe('research helpers', () => {
  it('treats reference cells as nodes, and never edge, scope or investigation IDs', () => {
    expect(nodeIdOf('claim_id', 'claim-0001')).toBe('claim-0001');
    expect(nodeIdOf('reference_id', 'reference-0002')).toBe('reference-0002');
    expect(nodeIdOf('edge_id', 'edge-000004')).toBeNull();
    expect(nodeIdOf('investigation_id', 'inv-x')).toBeNull();
    expect(nodeIdOf('claim_id', '   ')).toBeNull();
    expect(nodeIdOf('wording', 'claim-0001')).toBeNull();
  });

  it('searches by question, ID and linked goal title, one word at a time', () => {
    const item = investigation();
    expect(matchesInvestigation(item, '')).toBe(true);
    expect(matchesInvestigation(item, 'cause  Y')).toBe(true);
    expect(matchesInvestigation(item, 'inv-x')).toBe(true);
    expect(matchesInvestigation(item, 'release')).toBe(true);
    expect(matchesInvestigation(item, 'cause zebra')).toBe(false);
  });

  it('drops projects with no matching investigation from a filtered listing', () => {
    const projects: InvestigationProjectListing[] = [
      {
        project_id: 'a',
        project_name: 'A',
        role: 'viewer',
        can_link: false,
        links: 'current',
        investigations: [investigation({ investigation_id: 'one', question: 'Alpha' })],
        truncated: false,
        limit: 500,
        skipped: [],
        skipped_count: 0,
      },
      {
        project_id: 'b',
        project_name: 'B',
        role: 'viewer',
        can_link: false,
        links: 'absent',
        investigations: [investigation({ investigation_id: 'two', question: 'Beta', linked_goals: [] })],
        truncated: false,
        limit: 500,
        skipped: [],
        skipped_count: 0,
      },
    ];
    expect(filterListing(projects, '').map((p) => p.project_id)).toEqual(['a', 'b']);
    expect(filterListing(projects, 'beta').map((p) => p.project_id)).toEqual(['b']);
    expect(filterListing(projects, 'gamma')).toEqual([]);
  });

  it('summarises counts in plain words, with open contradictions called out', () => {
    expect(countsLine(investigation().counts)).toBe(
      '2 claims · 1 reference · 1 evidence record · 1 open contradiction',
    );
    expect(countsLine({ ...investigation().counts, claims: 0, evidence: 0, references: 3, open_contradictions: 0 })).toBe(
      '0 claims · 3 references · 0 evidence records',
    );
  });

  it('offers only investigations that are not already linked to the goal', () => {
    const items = [investigation({ investigation_id: 'a' }), investigation({ investigation_id: 'b' })];
    expect(unlinkedFor(items, new Set(['a'])).map((i) => i.investigation_id)).toEqual(['b']);
  });

  it('explains an unreadable investigation in plain words and keeps unknown codes safe', () => {
    expect(unavailableReason('too_large')).toMatch(/size limit/);
    expect(unavailableReason('something_new')).toBe('it cannot be read right now');
    expect(unavailableReason(null)).toBe('it cannot be read right now');
  });

  it('shortens long field values and never dumps objects whole', () => {
    expect(fieldText(null)).toBe('—');
    expect(fieldText(3)).toBe('3');
    expect(fieldText('x'.repeat(500)).endsWith('…')).toBe(true);
    expect(fieldText({ a: 1 })).toBe('{"a":1}');
    expect(nodeTypeLabel('Decision')).toBe('Screening decision');
    expect(nodeTypeLabel('Theory')).toBe('Theory');
  });
});

describe('research routes', () => {
  it('matches the investigation view with its stable URL', () => {
    expect(matchRoute('/r/ozagia/research-1/evidence')).toEqual({
      name: 'investigation',
      projectId: 'ozagia',
      investigationId: 'research-1',
      view: 'evidence',
    });
    expect(matchRoute('/r/ozagia/research-1')).toMatchObject({ name: 'investigation', view: 'library' });
    expect(matchRoute('/r/ozagia/research-1/unknown')).toEqual({ name: 'not-found' });
    expect(matchRoute('/research')).toEqual({ name: 'research' });
  });

  it('matches the Investigate lens, with and without a selected investigation', () => {
    expect(matchRoute('/p/ozagia/g/goal-1/investigate')).toEqual({
      name: 'goal',
      projectId: 'ozagia',
      intentId: 'goal-1',
      lens: 'investigate',
    });
    expect(matchRoute('/p/ozagia/g/goal-1/investigate/research-1/citation')).toEqual({
      name: 'goal',
      projectId: 'ozagia',
      intentId: 'goal-1',
      lens: 'investigate',
      investigationId: 'research-1',
      view: 'citation',
    });
    expect(matchRoute('/p/ozagia/g/goal-1/investigate/research-1')).toMatchObject({ view: 'library' });
  });

  it('builds dot-free URLs that round-trip for IDs with dots and colons', () => {
    const url = href.investigation('proj.a', 'research.v1:alpha', 'screening');
    expect(url).not.toContain('.v1');
    expect(matchRoute(url)).toEqual({
      name: 'investigation',
      projectId: 'proj.a',
      investigationId: 'research.v1:alpha',
      view: 'screening',
    });
    const lens = href.goalInvestigate('proj', 'goal:1', 'research.v1', 'evidence');
    expect(matchRoute(lens)).toMatchObject({ lens: 'investigate', investigationId: 'research.v1', view: 'evidence' });
    expect(href.goalInvestigate('proj', 'goal:1')).toBe('/p/proj/g/goal%3A1/investigate');
  });
});

describe('NodeInspector', () => {
  afterEach(() => cleanup());

  beforeEach(() => {
    getJson.mockReset();
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
  });

  function detail(id: string, type: string, label: string, neighbours: ResearchNodeDetail['neighbours']): ResearchNodeDetail {
    return {
      schema: 1,
      schema_name: 'ozagia.research_ui.node',
      investigation_id: 'inv-x',
      project_id: 'proj',
      node: { id, type, label, fields: { wording: label, status: 'open' }, truncated: false },
      neighbours,
      neighbour_count: neighbours.length,
      omitted: { neighbours: 0, reason: 'none', limit: 100 },
      provenance: {},
      not_assessed: ['truth'],
      truth_assessed: false,
      note: 'Read-only projection.',
      read_only: true,
    };
  }

  it('walks claim to source to evidence and back, one record at a time', async () => {
    const records: Record<string, ResearchNodeDetail> = {
      'claim-0001': detail('claim-0001', 'Claim', 'X raises Y', [
        {
          edge_id: 'edge-000001',
          edge_type: 'supports',
          direction: 'in',
          node: { id: 'evidence-0001', type: 'Evidence', label: 'trial result' },
        },
      ]),
      'evidence-0001': detail('evidence-0001', 'Evidence', 'trial result', [
        {
          edge_id: 'edge-000002',
          edge_type: 'cites',
          direction: 'out',
          node: { id: 'source-0001', type: 'Source', label: 'Trial paper' },
        },
      ]),
      'source-0001': detail('source-0001', 'Source', 'Trial paper', []),
    };
    getJson.mockImplementation((_path: string, params: { node: string }) => Promise.resolve(records[params.node]));
    render(NodeInspector, {
      props: { open: true, projectId: 'proj', investigationId: 'inv-x', target: { id: 'claim-0001' } },
    });
    await screen.findByRole('heading', { name: 'X raises Y' });
    await fireEvent.click(screen.getByRole('button', { name: /trial result/ }));
    await screen.findByRole('heading', { name: 'trial result' });
    await fireEvent.click(screen.getByRole('button', { name: /Trial paper/ }));
    await screen.findByRole('heading', { name: 'Trial paper' });
    expect(getJson.mock.calls.map((call) => call[1].node)).toEqual(['claim-0001', 'evidence-0001', 'source-0001']);
    await fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await screen.findByRole('heading', { name: 'trial result' });
    await fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await screen.findByRole('heading', { name: 'X raises Y' });
    expect(screen.queryByRole('button', { name: 'Back' })).toBeNull();
  });

  it('states that the view does not assess truth', async () => {
    getJson.mockResolvedValue(detail('claim-0001', 'Claim', 'X raises Y', []));
    render(NodeInspector, {
      props: { open: true, projectId: 'proj', investigationId: 'inv-x', target: { id: 'claim-0001' } },
    });
    await screen.findByText(/Truth is not assessed by this view/);
    expect(screen.getByText('No recorded edges join this record.')).toBeTruthy();
  });
});

describe('link and unlink messages', () => {
  function coded(code: string, message = 'raw console text') {
    return Object.assign(new Error(message), { code });
  }

  it('says the contributor role is needed when the console refuses the role', () => {
    expect(linkProblem(coded('forbidden'), 'link').message).toBe('You need the contributor role to link investigations.');
    expect(linkProblem(coded('forbidden'), 'unlink').message).toBe('You need the contributor role to link investigations.');
  });

  it('never claims a link was not recorded when the reply could not be read', () => {
    const problem = linkProblem(coded('invalid_response'), 'link');
    expect(problem.title).toBe('The result is not known');
    expect(problem.message).toContain('may have recorded');
  });

  it('keeps the title for each context and explains a stale goal and a read-only journal', () => {
    expect(linkProblem(coded('stale_revision'), 'link')).toMatchObject({ title: 'The link was not recorded' });
    expect(linkProblem(coded('stale_revision'), 'unlink')).toMatchObject({ title: 'The link was not changed' });
    expect(linkProblem(coded('journal_read_only'), 'link').message).toContain('read-only');
  });

  it('turns a key conflict into a plain instruction and passes other messages through', () => {
    expect(linkProblem(coded('idempotency_conflict'), 'link').message).toContain('Reload the goal');
    expect(linkProblem(new Error('something else'), 'link').message).toContain('something else');
  });

  it('names a concurrent change in the success line', () => {
    const base: ResearchLinkResult = {
      schema: 'ozagia.console.research_link_result.v1', project_id: 'proj', intent_id: 'goal',
      investigation_id: 'inv-x', linked: true, changed: true, duplicate: false, record_id: 'event-1',
      superseded_by_concurrent: false,
    };
    expect(linkedMessage(base)).toBe('The investigation is linked to this goal.');
    expect(linkedMessage({ ...base, changed: false })).toBe('The investigation was already linked.');
    expect(linkedMessage({ ...base, linked: false, superseded_by_concurrent: true })).toContain('not linked now');
  });
});
