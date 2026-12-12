import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
const GOAL_PATH = '/p/fixture/g/intent-carry';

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

test('a map carried forward from an earlier revision is confirmed for this revision in one step', async ({ page }) => {
  const problems = watchForErrors(page);
  await settle(page, GOAL_PATH);
  const panel = page.getByRole('region', { name: 'Instruction map' });
  await expect(panel.getByText('Carried forward', { exact: true })).toBeVisible();
  await expect(panel.getByText(/Carried forward from revision 1\. Not in effect for this revision/)).toBeVisible();
  await expect(panel.getByRole('heading', { name: 'What changed since revision 1' })).toBeVisible();
  await expect(panel.getByText(/requested outcome changed from/)).toBeVisible();
  await panel.getByRole('button', { name: 'Confirm for this revision' }).click();
  await expect(panel.getByRole('status')).toContainText('The instruction map is confirmed');
  await expect(panel.getByText(/Confirmed by/)).toBeVisible();
  await expect(panel.getByRole('button', { name: 'Confirm for this revision' })).toHaveCount(0);
  await settle(page, GOAL_PATH);
  await expect(page.getByRole('region', { name: 'Instruction map' }).getByText('Confirmed', { exact: true })).toBeVisible();
  expect(problems).toEqual([]);
});
