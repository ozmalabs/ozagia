import { describe, expect, it } from 'vitest';
import { fuzzyFilter, fuzzyScore } from '../src/lib/fuzzy';
import { readPreference, resolveTheme, THEME_KEY } from '../src/lib/theme';

describe('fuzzy matching', () => {
  it('matches characters in order and rejects others', () => {
    expect(fuzzyScore('opn', '/open GOAL')).not.toBeNull();
    expect(fuzzyScore('npo', '/open GOAL')).toBeNull();
    expect(fuzzyScore('', 'anything')).toBe(0);
  });

  it('ranks word-start matches first and keeps order for ties', () => {
    const items = ['Theme: dark', 'Go to Home', 'Go to Components'];
    expect(fuzzyFilter('home', items, (s) => s)[0]).toBe('Go to Home');
    expect(fuzzyFilter('', items, (s) => s)).toEqual(items);
  });
});

describe('theme preference', () => {
  const storage = (value: string | null) => ({ getItem: (key: string) => (key === THEME_KEY ? value : null) });

  it('defaults to dark', () => {
    expect(readPreference(storage(null))).toBe('dark');
    expect(readPreference(storage('neon'))).toBe('dark');
    expect(readPreference(null)).toBe('dark');
    expect(
      readPreference({
        getItem: () => {
          throw new Error('denied');
        },
      }),
    ).toBe('dark');
  });

  it('resolves system from the OS setting', () => {
    expect(readPreference(storage('system'))).toBe('system');
    expect(resolveTheme('system', true)).toBe('light');
    expect(resolveTheme('system', false)).toBe('dark');
    expect(resolveTheme('light', false)).toBe('light');
  });
});
