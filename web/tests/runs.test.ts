import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, getJson } from '../src/lib/api';
import { href, matchRoute, section } from '../src/lib/routes';
import { watchRun } from '../src/lib/run-stream';
import {
  coordinatorLine,
  errorCopy,
  requestError,
  sendBlockedBy,
  shortHash,
  stateLabel,
  stateTone,
  timeoutError,
  timeoutText,
  unavailable,
  updatedText,
} from '../src/lib/runs';
import type { RunState, RunView } from '../src/lib/types';

vi.mock('../src/lib/api', async () => ({
  ...(await vi.importActual<object>('../src/lib/api')),
  getJson: vi.fn(),
}));

function view(overrides: Partial<RunView> = {}): RunView {
  return {
    schema: 'ozagia.console.run.v1',
    session: 'a'.repeat(32),
    state: 'running',
    busy: true,
    project: { id: 'p', name: 'Project' },
    started_by: { label: 'Alice', mine: true },
    owner_session: false,
    owner_known: true,
    turns: [],
    controls: { continue: false, cancel: true },
    goal: null,
    status: { coordinator: 'Waiting', phase: '', active_agent: null, active_workers: 0, totals: { calls: 0, edits: 0 } },
    plan: null,
    project_status: null,
    messages: [],
    agents: [],
    ...overrides,
  };
}

describe('run labels and tones', () => {
  it('names every state the way the TUI does and gives failures the Act level', () => {
    const states: RunState[] = ['running', 'finished', 'failed', 'interrupted', 'unknown'];
    expect(states.map(stateLabel)).toEqual(['Running', 'Finished', 'Failed', 'Interrupted', 'Unknown']);
    expect(stateTone('failed')).toBe('danger');
    expect(stateTone('interrupted')).toBe('act');
    expect(stateTone('finished')).toBe('ok');
    expect(stateTone('running')).toBe('running');
  });

  it('writes the coordinator line as the TUI Status pane does', () => {
    expect(coordinatorLine(view())).toBe('COORDINATOR · Waiting');
    expect(coordinatorLine(view({ status: { ...view().status, coordinator: 'Working', active_workers: 2 } })))
      .toBe('COORDINATOR · Working · 2 active');
  });

  it('keeps hashes short and ages readable', () => {
    expect(shortHash('0123456789abcdef')).toBe('0123456789ab');
    const now = Date.UTC(2026, 11, 11, 12, 0, 0);
    expect(updatedText(now - 5_000, now)).toBe('just now');
    expect(updatedText(now - 5 * 60_000, now)).toBe('5 min ago');
    expect(updatedText(now - 3 * 3_600_000, now)).toBe('3 h ago');
  });
});

describe('unavailable service copy', () => {
  it('says plainly why runs are not available, for each reason the bridge reports', () => {
    expect(unavailable('not_configured', null).title).toBe('No agent service is connected to this console');
    expect(unavailable('socket_missing', null).title).toBe('The agent service is not running');
    expect(unavailable('refused', null).title).toBe('The agent service is not accepting connections');
    expect(unavailable('protocol', null).title).toBe('The agent service speaks another protocol version');
    expect(unavailable('root_mismatch', null).title).toBe('The agent service works on another workspace');
    expect(unavailable('ambiguous_project', null).title).toBe('More than one project matches the agent service');
    expect(unavailable('no_project', 'Register it.').detail).toBe('Register it.');
    expect(unavailable(null, 'boom')).toEqual({ title: 'The agent service is unavailable', detail: 'boom' });
  });

  it('never tells the site to start the service', () => {
    expect(unavailable('socket_missing', null).detail).toMatch(/never starts/);
  });
});

describe('request and timeout rules', () => {
  it('asks for text and reports how far over the limit a request is', () => {
    expect(requestError('   ', 8000)).toBe('Write what the agent should do.');
    expect(requestError('ok', 8000)).toBeNull();
    expect(requestError('x'.repeat(8001), 8000)).toBe('Shorten the request by 1 character. The limit is 8000.');
    expect(requestError('x'.repeat(8003), 8000)).toBe('Shorten the request by 3 characters. The limit is 8000.');
  });

  it('accepts whole seconds from 1 to the maximum', () => {
    expect(timeoutError(1800, 3600)).toBeNull();
    expect(timeoutError(0, 3600)).toMatch(/1 to 3600/);
    expect(timeoutError(3601, 3600)).toMatch(/1 to 3600/);
    expect(timeoutError(12.5, 3600)).toMatch(/whole seconds/);
    expect(timeoutText(1800)).toBe('30 minutes');
    expect(timeoutText(60)).toBe('1 minute');
    expect(timeoutText(90)).toBe('90 seconds');
  });
});

describe('send and error copy', () => {
  it('explains why sending is off', () => {
    expect(sendBlockedBy(view())).toMatch(/still going/);
    expect(
      sendBlockedBy(
        view({ state: 'finished', started_by: { label: 'Bob', mine: false }, controls: { continue: false, cancel: false } }),
      ),
    ).toMatch(/Only the person who started this run, or an owner/);
    // Someone who started this run but no longer meets the policy's start role is told that.
    expect(sendBlockedBy(view({ state: 'finished', controls: { continue: false, cancel: false } }))).toMatch(
      /cannot send to runs on this project/,
    );
    expect(sendBlockedBy(view({ state: 'finished', controls: { continue: true, cancel: false } }))).toBe('');
  });

  it('turns service and access codes into sentences, and keeps unknown messages', () => {
    expect(errorCopy('agent_busy', '')).toMatch(/busy with another run/);
    expect(errorCopy('agent_draining', '')).toMatch(/draining/);
    expect(errorCopy('run_not_visible', '')).toBe('This run is not visible to you.');
    expect(errorCopy('rate_limited', '')).toMatch(/too many runs/);
    expect(errorCopy('unknown_code', 'Server sentence.')).toBe('Server sentence.');
  });
});

describe('run routes', () => {
  it('matches the list and a run by stable URL, and groups both under Runs', () => {
    const id = 'b'.repeat(32);
    expect(matchRoute('/runs')).toEqual({ name: 'runs' });
    expect(matchRoute('/runs/')).toEqual({ name: 'runs' });
    expect(matchRoute(`/runs/${id}`)).toEqual({ name: 'run', session: id });
    expect(href.runs()).toBe('/runs');
    expect(href.run(id)).toBe(`/runs/${id}`);
    expect(section(matchRoute(`/runs/${id}`))).toBe('runs');
    expect(section(matchRoute('/runs'))).toBe('runs');
  });
});

/** A stand-in for EventSource: the test decides which events arrive. */
class FakeSource {
  static last: FakeSource | undefined;
  readyState = 0;
  onerror: ((event: Event) => void) | null = null;
  onopen: ((event: Event) => void) | null = null;
  private listeners = new Map<string, ((event: MessageEvent) => void)[]>();
  constructor(readonly url: string) {
    FakeSource.last = this;
  }
  addEventListener(name: string, listener: (event: MessageEvent) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener]);
  }
  emit(name: string, data: unknown) {
    for (const listener of this.listeners.get(name) ?? []) listener({ data: JSON.stringify(data) } as MessageEvent);
  }
  close() {
    this.readyState = 2;
  }
}

function handlers() {
  return {
    snapshot: vi.fn(),
    ended: vi.fn(),
    connection: vi.fn(),
    failed: vi.fn(),
  };
}

describe('live output', () => {
  beforeEach(() => {
    vi.mocked(getJson).mockReset();
    FakeSource.last = undefined;
  });

  it('opens the run stream and reports each changed view once', () => {
    const seen = handlers();
    watchRun('a'.repeat(32), seen, FakeSource as unknown as typeof EventSource);
    expect(FakeSource.last?.url).toBe(`/api/runs/events?id=${'a'.repeat(32)}`);
    const source = FakeSource.last!;
    source.emit('snapshot', view());
    source.emit('snapshot', view());
    source.emit('snapshot', view({ status: { ...view().status, coordinator: 'Working', active_workers: 1 } }));
    expect(seen.snapshot).toHaveBeenCalledTimes(2);
    expect(seen.connection).toHaveBeenCalledWith('live');
  });

  it('ends once when the turn ends, and closes the stream', () => {
    const seen = handlers();
    watchRun('a'.repeat(32), seen, FakeSource as unknown as typeof EventSource);
    const source = FakeSource.last!;
    source.emit('end', { reason: 'turn_finished', state: 'finished' });
    expect(seen.ended).toHaveBeenCalledWith('turn_finished', 'finished');
    expect(source.readyState).toBe(2);
    source.emit('snapshot', view());
    expect(seen.snapshot).not.toHaveBeenCalled();
  });

  it('reports a dropped connection as reconnecting, and a service problem likewise', () => {
    const seen = handlers();
    watchRun('a'.repeat(32), seen, FakeSource as unknown as typeof EventSource);
    const source = FakeSource.last!;
    source.readyState = 0;
    source.onerror?.(new Event('error'));
    source.emit('problem', { code: 'agent_service_unavailable', reason: 'timeout' });
    expect(seen.connection).toHaveBeenCalledWith('reconnecting');
    expect(seen.failed).not.toHaveBeenCalled();
  });

  it('falls back to polling when the browser gives up on the stream, and reads the reason', async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(getJson).mockRejectedValueOnce(new ApiError(403, 'run_not_visible', 'nope'));
      const seen = handlers();
      watchRun('a'.repeat(32), seen, FakeSource as unknown as typeof EventSource);
      const source = FakeSource.last!;
      source.readyState = 2;
      source.onerror?.(new Event('error'));
      await vi.waitFor(() => expect(seen.failed).toHaveBeenCalledTimes(1));
      expect(seen.failed.mock.calls[0][0]).toBeInstanceOf(ApiError);
    } finally {
      vi.useRealTimers();
    }
  });

  it('polls and reports only changes when there is no EventSource', async () => {
    vi.useFakeTimers();
    try {
      const running = view();
      const finished = view({ state: 'finished', busy: false });
      vi.mocked(getJson).mockResolvedValueOnce(running).mockResolvedValueOnce(running).mockResolvedValueOnce(finished);
      const seen = handlers();
      watchRun('a'.repeat(32), seen, undefined);
      await vi.waitFor(() => expect(seen.snapshot).toHaveBeenCalledTimes(1));
      await vi.advanceTimersByTimeAsync(2000);
      await vi.advanceTimersByTimeAsync(2000);
      await vi.waitFor(() => expect(seen.ended).toHaveBeenCalledWith('turn_finished', 'finished'));
      expect(seen.snapshot).toHaveBeenCalledTimes(2);
      expect(vi.mocked(getJson).mock.calls[0][0]).toBe('/api/runs/session');
    } finally {
      vi.useRealTimers();
    }
  });
});
