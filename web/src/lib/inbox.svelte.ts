/**
 * The Needs you inbox: polled from /api/attention while the page is visible.
 *
 * Presentation rules from the Ozma attention model:
 * - Refreshing or reconnecting rebuilds the list without firing old cues.
 *   Only urgent occurrences that first appear while this page is open, and
 *   that no earlier presentation covered, can raise a browser notification.
 * - A notification is opt-in per device and only opens the item; it never
 *   acts. Showing one is recorded as a presentation, not as "seen".
 * - Snoozing changes when an item is presented again; it never resolves it.
 */
import { describeError, getJson, postJson } from './api';
import type { AttentionItem, AttentionPayload } from './types';

const POLL_MS = 20_000;
const NOTIFY_KEY = 'ozagia.notifyDecisions';

type Load = { status: 'idle' | 'loading' } | { status: 'ready'; data: AttentionPayload } | { status: 'error'; message: string };

export const inbox = $state<{ value: Load; announcement: string; notify: boolean }>({
  value: { status: 'idle' },
  announcement: '',
  notify: readNotify(),
});

/** Occurrences known on this page; anything new after the first load may cue. */
let known: Set<string> | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;
let onOpen: ((item: AttentionItem) => void) | null = null;

function readNotify(): boolean {
  try {
    return localStorage.getItem(NOTIFY_KEY) === '1';
  } catch {
    return false;
  }
}

export function notificationsSupported(): boolean {
  return typeof Notification !== 'undefined';
}

export async function setNotify(enabled: boolean): Promise<boolean> {
  if (enabled && notificationsSupported() && Notification.permission !== 'granted') {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') enabled = false;
  }
  inbox.notify = enabled;
  try {
    localStorage.setItem(NOTIFY_KEY, enabled ? '1' : '0');
  } catch {
    // The choice lasts for this page.
  }
  return enabled;
}

function occurrences(data: AttentionPayload): Set<string> {
  return new Set(data.items.flatMap((item) => item.members.map((m) => m.occurrence)));
}

async function present(item: AttentionItem, occurrence: string, replayOf: string | null = null) {
  if (!inbox.notify || !notificationsSupported() || Notification.permission !== 'granted') return;
  const notification = new Notification(item.title, {
    body: `${item.members.find((m) => m.occurrence === occurrence)?.label ?? 'Needs you'} · ${item.project_name}`,
    tag: occurrence,
  });
  notification.onclick = () => {
    window.focus();
    onOpen?.(item);
    notification.close();
  };
  try {
    await postJson('/api/attention/presented', { occurrence, surface: 'notification', replay_of: replayOf });
  } catch {
    // Recording failed; the notification was still shown once.
  }
}

function cue(data: AttentionPayload) {
  const current = occurrences(data);
  if (known === null) {
    known = current; // the first load never cues
    return;
  }
  const fresh = data.items.flatMap((item) =>
    item.members
      .filter((m) => !known!.has(m.occurrence))
      .map((member) => ({ item, member })),
  );
  known = current;
  if (!fresh.length) return;
  inbox.announcement =
    fresh.length === 1 ? `New: ${fresh[0].member.label} on ${fresh[0].item.title}` : `${fresh.length} new items need you`;
  for (const { item, member } of fresh) {
    if (item.urgent && member.presented.length === 0) present(item, member.occurrence);
  }
}

export async function loadInbox(): Promise<void> {
  if (inbox.value.status !== 'ready') inbox.value = { status: 'loading' };
  try {
    const data = await getJson<AttentionPayload>('/api/attention');
    inbox.value = { status: 'ready', data };
    cue(data);
  } catch (error) {
    if (inbox.value.status !== 'ready') inbox.value = { status: 'error', message: describeError(error) };
  }
}

export function startInbox(open: (item: AttentionItem) => void): () => void {
  onOpen = open;
  const tick = async () => {
    if (document.visibilityState === 'visible' || inbox.notify) await loadInbox();
    timer = setTimeout(tick, POLL_MS);
  };
  tick();
  const onVisible = () => document.visibilityState === 'visible' && loadInbox();
  document.addEventListener('visibilitychange', onVisible);
  return () => {
    if (timer) clearTimeout(timer);
    document.removeEventListener('visibilitychange', onVisible);
  };
}

export async function snooze(item: AttentionItem, until: number | null): Promise<void> {
  await postJson('/api/attention/snooze', { occurrences: item.members.map((m) => m.occurrence), until });
  await loadInbox();
}

/** Show a previous notification again, linked to its original presentation. */
export async function replay(item: AttentionItem): Promise<void> {
  const member = item.members.find((m) => m.presented.length);
  if (!member) return;
  await present(item, member.occurrence, member.presented[member.presented.length - 1].presentation);
  await loadInbox();
}

export function count(): number {
  return inbox.value.status === 'ready' ? inbox.value.data.count : 0;
}

