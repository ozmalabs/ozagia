/** Shared rules for reviewed journal operations, matching the console API. */
import { randomId } from './api';

/** Console reference grammar (_REF_RE). */
export const REF_RE = /^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$/;

export function lines(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

/** A problem with a list of references, or null when it is valid. */
export function refsProblem(refs: string[], { min = 0, max = 32, label = 'references' } = {}): string | null {
  if (refs.length < min) return min === 1 ? `Give at least one of the ${label}.` : `Give at least ${min} ${label}.`;
  if (refs.length > max) return `Use at most ${max} ${label}.`;
  if (new Set(refs).size !== refs.length) return `Each of the ${label} must be different.`;
  const bad = refs.find((ref) => !REF_RE.test(ref));
  return bad ? `"${bad.slice(0, 40)}" is not a valid reference: use letters, digits and . _ / @ { } ~ ^ -` : null;
}

/** A fresh idempotency key; created once per opened review so retries match. */
export function requestKey(kind: string): string {
  return `site-${kind}-${randomId()}`;
}
