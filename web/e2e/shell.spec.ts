import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
const THEMES = ['dark', 'light'] as const;
const LINKED = 'Show the release status on the new site';
const STANDALONE = 'Draft a standalone idea';
const PAGES = [
  '/',
  '/projects',
  '/p/fixture',
  '/p/fixture/g/intent-e2e',
  '/research',
  '/system',
  '/system/components',
  '/no/such/page',
];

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

/** Every page waits for its h1, and data pages for their content, before checks run. */
async function settle(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator('main h1')).toBeVisible({ timeout: 10_000 });
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
}

test.beforeEach(async ({ page }) => {
  // Set the auth cookie once per context, as opening the token URL does.
  await page.goto(`/?token=${TOKEN}`);
});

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
      await settle(page, path);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
      expect(problems).toEqual([]);
    });
  }
}

test('the shell paints projects within a second', async ({ page }) => {
  const started = Date.now();
  await page.goto('/');
  await expect(page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Fixture project' })).toBeVisible();
  expect(Date.now() - started).toBeLessThan(1000);
});

test('rail to project to goal, with provenance in the inspector', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Fixture project' }).click();
  await expect(page).toHaveURL(/\/p\/fixture$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Fixture project' })).toBeFocused();
  await page.getByRole('link', { name: LINKED }).click();
  await expect(page.getByRole('heading', { level: 1, name: LINKED })).toBeVisible();
  await expect(page.getByText('Render the shell')).toBeVisible();
  await expect(page.getByText('Queued')).toBeVisible();

  const opener = page.getByRole('button', { name: 'Provenance' });
  await opener.click();
  const inspector = page.getByRole('complementary', { name: 'Provenance' });
  await expect(inspector.getByText('intent-e2e', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(inspector).toBeHidden();
  await expect(opener).toBeFocused();
});

test('unlinked goals are collapsed and their encoded IDs deep-link', async ({ page }) => {
  await settle(page, '/p/fixture');
  await expect(page.getByRole('link', { name: STANDALONE })).toBeHidden();
  await page.getByText('Not linked to this project').click();
  const link = page.getByRole('link', { name: STANDALONE });
  await expect(link).toHaveAttribute('href', '/p/fixture/g/intent-e2e%3Astandalone%2Ev2');
  await link.click();
  await expect(page.getByRole('heading', { level: 1, name: STANDALONE })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { level: 1, name: STANDALONE })).toBeVisible();
  await expect(page.getByText('Not linked to this project')).toBeVisible();
});

test('palette finds projects and loaded goals; "/" opens it outside inputs', async ({ page }) => {
  await settle(page, '/p/fixture');
  await page.locator('main h1').click();
  await page.keyboard.press('/');
  const input = page.getByRole('combobox', { name: 'Search commands' });
  await expect(input).toBeFocused();
  await input.fill('release status');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/p\/fixture\/g\/intent-e2e$/);
  await expect(page.getByRole('heading', { level: 1, name: LINKED })).toBeFocused();
});

test('palette closes on Escape and returns focus', async ({ page }) => {
  await page.goto('/');
  const opener = page.getByRole('button', { name: /Commands/ });
  await opener.click();
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeHidden();
  await expect(opener).toBeFocused();
});

test('composer: "/" opens commands; Enter reviews and saves a goal to the journal', async ({ page }) => {
  await settle(page, '/p/fixture');
  const composer = page.getByRole('textbox', { name: 'Describe a goal for Ozagia' });
  await composer.focus();
  await page.keyboard.press('/');
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  await page.keyboard.press('Escape');

  const outcome = `Ship the site shell ${Date.now()}`;
  await composer.fill(outcome);
  await composer.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Save as a goal' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('Two records are added to the outcomes journal of')).toBeVisible();
  await expect(dialog.getByLabel('Project')).toHaveValue('fixture');
  await expect(new AxeBuilder({ page }).include('dialog').analyze().then((r) => r.violations.length)).resolves.toBe(0);

  await dialog.getByLabel(/Success criteria/).fill('The shell renders\nThe shell renders');
  await expect(dialog.getByRole('button', { name: 'Save goal' })).toBeDisabled();
  await expect(dialog.getByText('Each success criterion must be different.')).toBeVisible();
  await dialog.getByLabel(/Success criteria/).fill('The shell renders');
  await dialog.getByRole('button', { name: 'Save goal' }).click();

  await expect(page.getByRole('heading', { level: 1, name: outcome })).toBeVisible();
  await expect(composer).toHaveValue('');
  await page.getByRole('link', { name: 'Fixture project' }).first().click();
  await expect(page.getByRole('link', { name: outcome })).toBeVisible();
});

test('keyboard: skip link reaches main content', async ({ page }) => {
  await page.goto('/');
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to content' });
  await expect(skip).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main')).toBeFocused();
});

test('place: scroll position survives navigation and back', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 500 });
  await settle(page, '/system/components');
  await page.evaluate(() => scrollTo({ top: 400 }));
  await page.waitForTimeout(100);
  await page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Projects' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Projects' })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading', { level: 1, name: 'Components' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBeGreaterThan(300);
});

test('theme choice persists across reloads', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Theme').selectOption('light');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

test('narrow screens move the rail into a menu sheet', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Menu' }).click();
  const sheet = page.getByRole('dialog', { name: 'Site menu' });
  await expect(sheet).toBeVisible();
  await sheet.getByRole('link', { name: 'System' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'System' })).toBeVisible();
  await expect(sheet).toBeHidden();
});

test('/classic is the classic console', async ({ page }) => {
  await page.goto('/classic');
  await expect(page.getByRole('heading', { level: 1, name: 'Ozagia workspace' })).toBeVisible();
});

for (const width of [320, 768, 1440, 1920]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ['/', '/p/fixture', '/p/fixture/g/intent-e2e', '/system', '/system/components']) {
      await settle(page, path);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, path).toBeLessThanOrEqual(0);
    }
  });
}

const FAILED = 'failed:intent-e2e-failing:work-e2e-fail:attempt-e2e-fail';

test.describe('Needs you', () => {
  test.beforeEach(async ({ page, baseURL }) => {
    // Each test starts with the failed item presented, whatever ran before.
    const response = await page.request.post('/api/attention/snooze', {
      data: { occurrences: [FAILED], until: null },
      headers: { Origin: baseURL as string },
    });
    expect(response.status()).toBe(201);
  });

  test('lists failed work with one primary action, the running strip and the count', async ({ page }) => {
    await page.goto('/');
    const list = page.getByRole('list', { name: 'Items that need you, most urgent first' });
    await expect(list.getByText('Fix the flaky build', { exact: true })).toBeVisible();
    await expect(list.getByText('Failed: Stabilise the test run')).toBeVisible();
    await expect(page.getByRole('heading', { name: /Running/ })).toBeVisible();
    await expect(page.getByText('Crawl the docs')).toBeVisible();
    await expect(page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: /^Needs you\s*,\s*1 item$/ })).toBeVisible();
    await expect(page).toHaveTitle('(1) ozAGIa');
    await list.getByRole('link', { name: /^Review\s*:\s*Fix the flaky build$/ }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'Fix the flaky build' })).toBeVisible();
  });

  test('snoozing defers an item without resolving it, and Show now brings it back', async ({ page }) => {
    await page.goto('/');
    const list = page.getByRole('list', { name: 'Items that need you, most urgent first' });
    await page.locator('summary', { hasText: 'Later' }).first().click();
    await page.getByRole('button', { name: 'Snooze 1 hour' }).click();
    await expect(page.getByRole('heading', { name: 'Nothing needs you' })).toBeVisible();
    await expect(list).toBeHidden();
    await expect(page).toHaveTitle('ozAGIa');
    await page.getByText(/^Snoozed \(/).click();
    await expect(page.getByText(/snoozed until/)).toBeVisible();
    // The journal still reports the failure on the goal page.
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Nothing needs you' })).toBeVisible();
    await page.getByText(/^Snoozed \(/).click();
    await page.getByRole('button', { name: /^Show now\s*:\s*Fix the flaky build$/ }).click();
    await expect(page.getByRole('list', { name: 'Items that need you, most urgent first' })).toBeVisible();
    await expect(page).toHaveTitle('(1) ozAGIa');
  });

  test('the item menu is reachable and operable by keyboard', async ({ page }) => {
    await page.goto('/');
    const later = page.locator('summary', { hasText: 'Later' }).first();
    await later.focus();
    await page.keyboard.press('Enter');
    const snooze = page.getByRole('button', { name: 'Snooze 1 hour' });
    await expect(snooze).toBeVisible();
    await page.keyboard.press('Tab');
    await expect(snooze).toBeFocused();
  });
});
