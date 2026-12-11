/**
 * Live output for one run. Prefers the console's Server-Sent Events stream;
 * falls back to polling the session when EventSource is missing or the
 * stream closes with an error. A view is reported only when it changes.
 */
import { getJson } from './api';
import type { RunView } from './types';

export type Connection = 'live' | 'reconnecting' | 'polling';

export interface WatchHandlers {
  snapshot(view: RunView): void;
  ended(reason: string, state?: string): void;
  connection(state: Connection): void;
  failed(error: unknown): void;
}

export const POLL_MS = 2000;
const CLOSED = 2; // EventSource.CLOSED

type Source = new (url: string) => EventSource;

/** Watch a run until its turn ends. Returns a function that stops watching. */
export function watchRun(
  session: string,
  handlers: WatchHandlers,
  source: Source | undefined = globalThis.EventSource,
): () => void {
  let last = '';
  let stopped = false;
  const fresh = (view: RunView) => {
    const body = JSON.stringify(view);
    if (body === last) return;
    last = body;
    handlers.snapshot(view);
  };

  const poll = (): (() => void) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const view = await getJson<RunView>('/api/runs/session', { id: session });
        if (stopped) return;
        fresh(view);
        handlers.connection('polling');
        if (view.state !== 'running') {
          stopped = true;
          handlers.ended('turn_finished', view.state);
          return;
        }
      } catch (error) {
        if (!stopped) {
          stopped = true;
          handlers.failed(error);
        }
        return;
      }
      timer = setTimeout(tick, POLL_MS);
    };
    void tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  };

  if (!source) return poll();

  let stopPolling: (() => void) | undefined;
  const events = new source(`/api/runs/events?${new URLSearchParams({ id: session })}`);
  const data = (event: Event) => JSON.parse((event as MessageEvent<string>).data) as Record<string, unknown>;
  events.addEventListener('snapshot', (event) => {
    if (stopped) return;
    fresh(data(event) as unknown as RunView);
    handlers.connection('live');
  });
  events.addEventListener('end', (event) => {
    if (stopped) return;
    const body = data(event);
    const reason = String(body.reason ?? 'ended');
    stopped = true;
    events.close();
    handlers.ended(reason, typeof body.state === 'string' ? body.state : undefined);
  });
  events.addEventListener('problem', () => {
    if (!stopped) handlers.connection('reconnecting');
  });
  events.onerror = () => {
    if (stopped) return;
    if (events.readyState === CLOSED) {
      // The browser gave up (for example a 403 or 404 answer): read the reason.
      events.close();
      stopPolling = poll();
      return;
    }
    handlers.connection('reconnecting');
  };
  return () => {
    stopped = true;
    events.close();
    stopPolling?.();
  };
}
