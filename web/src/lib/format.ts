import type { Tone } from './attention';

/** Plain-language labels and tones for canonical states. */
const STATES: Record<string, { label: string; tone: Tone }> = {
  submitted: { label: 'Submitted', tone: 'neutral' },
  accepted: { label: 'Open', tone: 'neutral' },
  active: { label: 'In progress', tone: 'running' },
  running: { label: 'Running', tone: 'running' },
  waiting: { label: 'Waiting', tone: 'running' },
  queued: { label: 'Queued', tone: 'neutral' },
  blocked: { label: 'Blocked', tone: 'danger' },
  completed: { label: 'Done', tone: 'ok' },
  succeeded: { label: 'Succeeded', tone: 'ok' },
  failed: { label: 'Failed', tone: 'danger' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
  closed: { label: 'Closed', tone: 'neutral' },
};

export function stateLabel(state: string): { label: string; tone: Tone } {
  return STATES[state] ?? { label: state.charAt(0).toUpperCase() + state.slice(1), tone: 'neutral' };
}

const RELATIVE = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 365 * 24 * 3600],
  ['month', 30 * 24 * 3600],
  ['week', 7 * 24 * 3600],
  ['day', 24 * 3600],
  ['hour', 3600],
  ['minute', 60],
];

/** "3 hours ago" for epoch milliseconds; "just now" under a minute. */
export function relativeTime(ms: number, now = Date.now()): string {
  const seconds = Math.round((ms - now) / 1000);
  for (const [unit, size] of STEPS) {
    if (Math.abs(seconds) >= size) return RELATIVE.format(Math.round(seconds / size), unit);
  }
  return 'just now';
}

export function absoluteTime(ms: number): string {
  return new Date(ms).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** "2 queued · 1 running" from a work_summary.by_state map, in a stable order. */
export function workSummary(byState: Record<string, number> | undefined): string {
  if (!byState) return '';
  const order = ['running', 'waiting', 'queued', 'blocked', 'failed', 'completed', 'cancelled'];
  const keys = Object.keys(byState).sort((a, b) => {
    const ia = order.indexOf(a);
    const ib = order.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  return keys.map((key) => `${byState[key]} ${stateLabel(key).label.toLowerCase()}`).join(' · ');
}
