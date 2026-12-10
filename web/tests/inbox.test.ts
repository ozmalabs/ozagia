import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AttentionItem, AttentionPayload } from '../src/lib/types';

const responses: AttentionPayload[] = [];
const posts: { path: string; body: unknown }[] = [];

vi.mock('../src/lib/api', () => ({
  getJson: vi.fn(async () => responses.shift()),
  postJson: vi.fn(async (path: string, body: unknown) => {
    posts.push({ path, body });
    return { presentation: 'p-000000000000000000000001' };
  }),
  describeError: (error: unknown) => String(error),
}));

function item(occurrence: string, urgent: boolean, presented = false): AttentionItem {
  return {
    id: `${occurrence}-group`,
    kind: urgent ? 'decision' : 'failed',
    rank: urgent ? 1 : 2,
    urgent,
    project_id: 'p',
    project_name: 'P',
    intent_id: 'i',
    title: `Goal ${occurrence}`,
    since: 0,
    members: [
      {
        occurrence,
        label: urgent ? 'Decision needed' : 'Failed',
        since: 0,
        presented: presented ? [{ presentation: 'p-1', at: 0, surface: 'notification', replay_of: null }] : [],
        snoozed_until: null,
      },
    ],
  };
}

function payload(items: AttentionItem[]): AttentionPayload {
  return {
    schema: 'ozagia.attention.v1',
    generated_at: 0,
    items,
    snoozed: [],
    count: items.length,
    running: [],
    sources: [],
    unlinked_decisions: 0,
    coverage: { derived: [], not_yet_derived: [] },
    personal: true,
  };
}

const shown: string[] = [];

beforeEach(() => {
  vi.resetModules();
  responses.length = 0;
  posts.length = 0;
  shown.length = 0;
  class FakeNotification {
    static permission = 'granted';
    static requestPermission = async () => 'granted';
    onclick: (() => void) | null = null;
    constructor(title: string) {
      shown.push(title);
    }
    close() {}
  }
  vi.stubGlobal('Notification', FakeNotification);
  localStorage.setItem('ozagia.notifyDecisions', '1');
});

describe('inbox cues', () => {
  it('never cues on the first load, even for urgent items', async () => {
    const { loadInbox, inbox } = await import('../src/lib/inbox.svelte');
    responses.push(payload([item('decision:a', true)]));
    await loadInbox();
    expect(shown).toEqual([]);
    expect(inbox.announcement).toBe('');
    expect(posts).toEqual([]);
  });

  it('notifies once for a new urgent occurrence and records the presentation', async () => {
    const { loadInbox, inbox } = await import('../src/lib/inbox.svelte');
    responses.push(payload([]), payload([item('decision:b', true)]), payload([item('decision:b', true)]));
    await loadInbox();
    await loadInbox();
    await loadInbox();
    expect(shown).toEqual(['Goal decision:b']);
    expect(posts).toEqual([
      { path: '/api/attention/presented', body: { occurrence: 'decision:b', surface: 'notification', replay_of: null } },
    ]);
    expect(inbox.announcement).toMatch(/New: Decision needed/);
  });

  it('announces new non-urgent items without a notification', async () => {
    const { loadInbox, inbox } = await import('../src/lib/inbox.svelte');
    responses.push(payload([]), payload([item('failed:c', false)]));
    await loadInbox();
    await loadInbox();
    expect(shown).toEqual([]);
    expect(inbox.announcement).toMatch(/New: Failed/);
  });

  it('does not notify again for an occurrence already presented elsewhere', async () => {
    const { loadInbox } = await import('../src/lib/inbox.svelte');
    responses.push(payload([]), payload([item('decision:d', true, true)]));
    await loadInbox();
    await loadInbox();
    expect(shown).toEqual([]);
  });

  it('never notifies about an automatic approval, even one that is new', async () => {
    const { loadInbox, inbox } = await import('../src/lib/inbox.svelte');
    const aware: AttentionItem = { ...item('aware:f', false), kind: 'aware', title: 'Ship it' };
    aware.members[0].label = 'Approved automatically by policy proj.v1';
    responses.push(payload([]), payload([aware]));
    await loadInbox();
    await loadInbox();
    expect(shown).toEqual([]);
    expect(posts).toEqual([]);
    expect(inbox.announcement).toMatch(/New: Approved automatically by policy proj.v1/);
  });

  it('does not notify when the person has not opted in', async () => {
    localStorage.setItem('ozagia.notifyDecisions', '0');
    const { loadInbox } = await import('../src/lib/inbox.svelte');
    responses.push(payload([]), payload([item('decision:e', true)]));
    await loadInbox();
    await loadInbox();
    expect(shown).toEqual([]);
  });
});
