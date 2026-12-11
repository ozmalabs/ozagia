// @vitest-environment node
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// WCAG 2.2 AA: 4.5:1 for text, 3:1 for icons, borders and focus indicators.
const css = readFileSync(new URL('../src/lib/tokens.css', import.meta.url), 'utf8');

function themeBlock(theme: 'dark' | 'light'): Record<string, string> {
  const pattern =
    theme === 'dark'
      ? /:root,\s*:root\[data-theme='dark'\]\s*\{([^}]*)\}/
      : /:root\[data-theme='light'\]\s*\{([^}]*)\}/;
  const body = css.match(pattern)?.[1];
  if (!body) throw new Error(`no ${theme} block`);
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

function luminance(hex: string): number {
  const value = hex.replace('#', '');
  const channels = [0, 2, 4].map((i) => parseInt(value.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const SURFACES = ['color-bg', 'color-surface', 'color-surface-raised'];
const TEXT = ['color-text', 'color-text-muted', 'color-text-ambient', 'color-act', 'color-danger', 'color-brand'];
const NON_TEXT = ['color-border-strong', 'color-focus', 'color-ok', 'color-running', 'color-act'];

describe.each(['dark', 'light'] as const)('%s theme', (theme) => {
  const tokens = themeBlock(theme);

  it('defines the same variables as the other theme', () => {
    const other = themeBlock(theme === 'dark' ? 'light' : 'dark');
    expect(Object.keys(tokens).sort()).toEqual(Object.keys(other).sort());
  });

  it.each(TEXT.flatMap((fg) => SURFACES.map((bg) => [fg, bg])))('%s on %s meets 4.5:1', (fg, bg) => {
    expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(4.5);
  });

  it.each(['color-text', 'color-text-muted', 'color-act'])('%s on the act row surface meets 4.5:1', (fg) => {
    expect(contrast(tokens[fg], tokens['color-act-surface'])).toBeGreaterThanOrEqual(4.5);
  });

  it('act button text meets 4.5:1', () => {
    expect(contrast(tokens['color-act-contrast'], tokens['color-act'])).toBeGreaterThanOrEqual(4.5);
  });

  it.each(NON_TEXT.flatMap((fg) => SURFACES.map((bg) => [fg, bg])))('%s on %s meets 3:1', (fg, bg) => {
    expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(3);
  });
});

/**
 * The four attention levels (see tokens.css) and the surfaces each one sits on.
 * Text pairs need 4.5:1. Icons, shapes and borders that carry state need 3:1.
 */
const ATTENTION: Record<string, { text: string[]; icon: string[] }> = {
  // Act: the one accent, on the plain and the Act row surfaces, and the primary button.
  act: { text: ['color-act', 'color-text'], icon: ['color-act'] },
  // Aware: normal text, and the running and changed-state shapes.
  aware: { text: ['color-text', 'color-text-muted'], icon: ['color-running', 'color-ok'] },
  // Ambient: healthy state and history, low contrast but still text.
  ambient: { text: ['color-text-ambient'], icon: [] },
  // Recessed: provenance and diagnostics, shown in the inspector on the raised surface.
  recessed: { text: ['color-text-ambient', 'color-text-muted'], icon: ['color-danger'] },
};

describe.each(['dark', 'light'] as const)('%s theme attention levels', (theme) => {
  const tokens = themeBlock(theme);
  const surfaces = (level: string) =>
    level === 'act' ? [...SURFACES, 'color-act-surface'] : SURFACES;

  it.each(
    Object.entries(ATTENTION).flatMap(([level, spec]) =>
      spec.text.flatMap((fg) => surfaces(level).map((bg) => [level, fg, bg] as const)),
    ),
  )('%s level: %s on %s meets 4.5:1', (_level, fg, bg) => {
    expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(4.5);
  });

  it.each(
    Object.entries(ATTENTION).flatMap(([level, spec]) =>
      spec.icon.flatMap((fg) => surfaces(level).map((bg) => [level, fg, bg] as const)),
    ),
  )('%s level: icon %s on %s meets 3:1', (_level, fg, bg) => {
    expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(3);
  });

  it.each(['color-danger', 'color-running', 'color-ok'].flatMap((fg) => SURFACES.map((bg) => [fg, bg])))(
    'state icon %s on %s meets 3:1',
    (fg, bg) => {
      expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(3);
    },
  );

  it.each(['color-border-strong', 'color-focus'].flatMap((fg) => SURFACES.map((bg) => [fg, bg])))(
    'control edge or focus %s on %s meets 3:1',
    (fg, bg) => {
      expect(contrast(tokens[fg], tokens[bg])).toBeGreaterThanOrEqual(3);
    },
  );

  it('the primary button label meets 4.5:1 on its fill', () => {
    expect(contrast(tokens['color-act-contrast'], tokens['color-act'])).toBeGreaterThanOrEqual(4.5);
  });
});
