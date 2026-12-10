/**
 * Preserve place: scroll position per URL for this tab, and the last project
 * across visits. Storage failures (private browsing) only lose the place.
 */
const SCROLL_KEY = 'ozagia.scroll';
const PROJECT_KEY = 'ozagia.lastProject';

function readScroll(): Record<string, number> {
  try {
    return JSON.parse(sessionStorage.getItem(SCROLL_KEY) ?? '{}') as Record<string, number>;
  } catch {
    return {};
  }
}

export function saveScroll(path: string, y: number): void {
  try {
    const all = readScroll();
    all[path] = Math.max(0, Math.round(y));
    const keys = Object.keys(all);
    // Keep the map small; drop the oldest entries first.
    for (const key of keys.slice(0, Math.max(0, keys.length - 50))) delete all[key];
    sessionStorage.setItem(SCROLL_KEY, JSON.stringify(all));
  } catch {
    // ignore
  }
}

export function savedScroll(path: string): number {
  return readScroll()[path] ?? 0;
}

export function rememberProject(projectId: string): void {
  try {
    localStorage.setItem(PROJECT_KEY, projectId);
  } catch {
    // ignore
  }
}

export function lastProject(): string | null {
  try {
    return localStorage.getItem(PROJECT_KEY);
  } catch {
    return null;
  }
}
