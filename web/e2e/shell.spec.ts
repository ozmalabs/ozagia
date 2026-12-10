import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
const THEMES = ['dark', 'light'] as const;
const PAGES = ['/', '/system/components', '/no/such/page'];

/** Fail on any CSP violation or page error: the site must run under its strict CSP. */
function watchForErrors(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    const text = message.text();
    if (message.type() === 'error' || /Content[- ]Security[- ]Policy|CSP/i.test(text)) {
      problems.push(`console: ${text}`);
    }
  });
  return problems;
}

async function setTheme(page: Page, theme: 'dark' | 'light') {
  await page.addInitScript((value) => localStorage.setItem('ozagia.theme', value), theme);
}

test('dark is the default theme and the token leaves the address bar', async ({ page }) => {
  const problems = watchForErrors(page);
  await page.goto(`/?token=${TOKEN}`);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.getByRole('heading', { level: 1, name: 'Needs you' })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('token')).toBe(false);
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === 'ozagia_console')?.httpOnly).toBe(true);
  expect(problems).toEqual([]);
});

for (const theme of THEMES) {
  for (const path of PAGES) {
    test(`${path} in ${theme}: no accessibility violations or CSP errors`, async ({ page }) => {
      const problems = watchForErrors(page);
      await setTheme(page, theme);
      await page.goto(path);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
      expect(problems).toEqual([]);
    });
  }
}

test('theme choice persists across reloads', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Theme').selectOption('light');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

test('keyboard: skip link, palette navigation and focus on the new page', async ({ page }) => {
  await page.goto('/');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused();

  await page.keyboard.press('Control+k');
  const input = page.getByRole('combobox', { name: 'Search commands' });
  await expect(input).toBeFocused();
  await input.fill('compo');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/system\/components$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Components' })).toBeFocused();

  await page.goBack();
  await expect(page.getByRole('heading', { level: 1, name: 'Needs you' })).toBeVisible();
});

test('palette closes on Escape and returns focus', async ({ page }) => {
  await page.goto('/');
  const opener = page.getByRole('button', { name: /Commands/ });
  await opener.click();
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
  await expect(opener).toBeFocused();
});

test('inspector opens beside the page and Escape returns focus to its opener', async ({ page }) => {
  await page.goto('/system/components');
  const opener = page.getByRole('button', { name: 'Show provenance' });
  await opener.click();
  const inspector = page.getByRole('complementary', { name: 'Provenance' });
  await expect(inspector).toBeVisible();
  await expect(inspector).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(inspector).toBeHidden();
  await expect(opener).toBeFocused();
});

test('deep links load directly and /classic is the classic console', async ({ page }) => {
  await page.goto('/system/components');
  await expect(page.getByRole('heading', { level: 1, name: 'Components' })).toBeVisible();
  await page.goto('/classic');
  await expect(page.getByRole('heading', { level: 1, name: 'Ozagia workspace' })).toBeVisible();
});

for (const width of [320, 768, 1440, 1920]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ['/', '/system/components']) {
      await page.goto(path);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, path).toBeLessThanOrEqual(0);
    }
  });
}
