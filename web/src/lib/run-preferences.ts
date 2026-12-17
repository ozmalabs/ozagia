import { FOLLOW_UP_TIMEOUT_MAX_S } from './runs';

const KEY = 'ozagia.runTimeout';
const DEFAULT = 1800;

export function readRunTimeout(): number {
  try {
    const value = Number(localStorage.getItem(KEY));
    if (Number.isInteger(value) && value >= 1 && value <= FOLLOW_UP_TIMEOUT_MAX_S) return value;
  } catch {
    // Storage may be disabled.
  }
  return DEFAULT;
}

export function saveRunTimeout(value: number): void {
  if (!Number.isInteger(value) || value < 1 || value > FOLLOW_UP_TIMEOUT_MAX_S) {
    throw new RangeError(`Enter a whole number from 1 to ${FOLLOW_UP_TIMEOUT_MAX_S}.`);
  }
  localStorage.setItem(KEY, String(value));
}
