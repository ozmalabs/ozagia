import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
// The tests share one fixture journal: the confirmation test changes it, so they run in order.
test.describe.configure({ mode: 'serial' });

const GOAL_PATH = '/p/fixture/g/intent-i2';

/** Fail on any page error or CSP violation: the goal page runs under the strict policy. */
function watchForErrors(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error' || /Content[- ]Security[- ]Policy|CSP/i.test(message.text())) {
      problems.push(`console: ${message.text()}`);
    }
  });
  return problems;
}

async function settle(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator('main h1')).toBeVisible({ timeout: 10_000 });
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
}

test.beforeEach(async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
});

test('the goal page shows the proposed map with its status and digest', async ({ page }) => {
  const problems = watchForErrors(page);
  await settle(page, GOAL_PATH);
  const panel = page.getByRole('region', { name: 'Instruction map' });
  await expect(panel).toBeVisible();
  await expect(panel.getByText(/Proposed by compiler\. Not in effect yet/)).toBeVisible();
  await expect(panel.getByText('Reject duplicate keys in the parser.')).toBeVisible();
  await expect(panel.getByText(/Should a warning be logged/)).toBeVisible();
  const digest = await panel.locator('code[title]').getAttribute('title');
  expect(digest).toMatch(/^[0-9a-f]{64}$/);
  await expect(panel.locator('code[title]')).toHaveText(digest!.slice(0, 12));
  expect(problems).toEqual([]);
});

test('confirming the proposal makes it the map in effect', async ({ page }) => {
  const problems = watchForErrors(page);
  await settle(page, GOAL_PATH);
  const panel = page.getByRole('region', { name: 'Instruction map' });
  await panel.getByRole('button', { name: 'Confirm this map' }).click();
  await expect(panel.getByRole('status')).toContainText('The instruction map is confirmed');
  await expect(panel.getByText(/Confirmed by/)).toBeVisible();
  await expect(panel.getByRole('button', { name: 'Confirm this map' })).toHaveCount(0);
  await settle(page, GOAL_PATH);
  await expect(page.getByRole('region', { name: 'Instruction map' }).getByText('Confirmed', { exact: true })).toBeVisible();
  expect(problems).toEqual([]);
});

test('the instruction panel passes the accessibility checks', async ({ page }) => {
  await settle(page, GOAL_PATH);
  const results = await new AxeBuilder({ page })
    .include('section[aria-labelledby="instruction-heading"]')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(results.violations).toEqual([]);
});
