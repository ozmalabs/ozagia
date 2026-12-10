/**
 * Theme preference. Dark is the default; "system" follows the OS setting.
 * public/theme-init.js applies the same rule before first paint, because the
 * CSP allows no inline script.
 */
export type ThemePreference = 'dark' | 'light' | 'system';
export type Theme = 'dark' | 'light';

export const THEME_KEY = 'ozagia.theme';
const PREFERENCES: readonly ThemePreference[] = ['dark', 'light', 'system'];

export function readPreference(storage: Pick<Storage, 'getItem'> | null): ThemePreference {
  try {
    const value = storage?.getItem(THEME_KEY);
    return PREFERENCES.includes(value as ThemePreference) ? (value as ThemePreference) : 'dark';
  } catch {
    return 'dark';
  }
}

export function resolveTheme(preference: ThemePreference, prefersLight: boolean): Theme {
  if (preference === 'system') return prefersLight ? 'light' : 'dark';
  return preference;
}

export function applyTheme(preference: ThemePreference): Theme {
  const prefersLight = window.matchMedia?.('(prefers-color-scheme: light)').matches ?? false;
  const theme = resolveTheme(preference, prefersLight);
  document.documentElement.dataset.theme = theme;
  return theme;
}

export function savePreference(preference: ThemePreference): void {
  try {
    localStorage.setItem(THEME_KEY, preference);
  } catch {
    // Private browsing can refuse storage; the theme still applies for this page.
  }
  applyTheme(preference);
}
