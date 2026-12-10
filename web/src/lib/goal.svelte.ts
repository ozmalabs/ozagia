/** Goal page data: one /api/goal read per goal, refreshed after each write. */
import { describeError, getJson } from './api';
import type { GoalPayload } from './types';

type Load = { status: 'loading' } | { status: 'ready'; data: GoalPayload } | { status: 'error'; message: string; code?: string };

export const goals = $state<Record<string, Load>>({});

const key = (projectId: string, intentId: string) => `${projectId}\u0000${intentId}`;

export function goalEntry(projectId: string, intentId: string): Load | undefined {
  return goals[key(projectId, intentId)];
}

export async function loadGoal(projectId: string, intentId: string): Promise<void> {
  const id = key(projectId, intentId);
  if (goals[id]?.status !== 'ready') goals[id] = { status: 'loading' };
  try {
    const data = await getJson<GoalPayload>('/api/goal', { project_id: projectId, intent_id: intentId });
    goals[id] = { status: 'ready', data };
  } catch (error) {
    const code = (error as { code?: string }).code;
    goals[id] = { status: 'error', message: describeError(error), code };
  }
}

/** Checkpoint for "since you were last here", per goal and browser. */
const SEEN_KEY = 'ozagia.goalCursor';

export function lastCursor(projectId: string, intentId: string): number | null {
  try {
    const all = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '{}') as Record<string, number>;
    return all[key(projectId, intentId)] ?? null;
  } catch {
    return null;
  }
}

export function saveCursor(projectId: string, intentId: string, cursor: number): void {
  try {
    const all = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '{}') as Record<string, number>;
    all[key(projectId, intentId)] = cursor;
    const keys = Object.keys(all);
    for (const old of keys.slice(0, Math.max(0, keys.length - 200))) delete all[old];
    localStorage.setItem(SEEN_KEY, JSON.stringify(all));
  } catch {
    // The summary just starts from the beginning next time.
  }
}
