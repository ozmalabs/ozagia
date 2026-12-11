import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// Runs against serve_run_fixture.py: a token-mode console with a fake agent
// service. A request containing "slow" holds its turn until it is cancelled.
const TOKEN = 'e2e-run-token';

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

async function open(page: Page, path: string) {
  // Opening the token URL sets the auth cookie for the context, as a person would.
  await page.goto(`${path}${path.includes('?') ? '&' : '?'}token=${TOKEN}`);
}

async function startRun(page: Page, text: string) {
  await open(page, '/runs');
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  await page.getByLabel('What should the agent do?').fill(text);
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{32}$/);
}

test('a run starts, shows its output live, finishes, and can be continued', async ({ page }) => {
  const problems = watchForErrors(page);
  await startRun(page, 'Update the release notes for the next version');
  // The worklog fills in while the run is going, without a reload.
  await expect(page.getByText('Reading the request.')).toBeVisible();
  await expect(page.getByText('Live', { exact: true })).toBeVisible();
  // The run finishes on its own and the page says so.
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('The turn has finished')).toBeVisible();
  await expect(page.getByText('Checking the notes.')).toBeVisible();
  await expect(page.getByText(/^You sent \d+ characters at/)).toBeVisible();
  // Continue the same run with a new request.
  await page.getByLabel('Message').fill('Also check the migration notes');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText(/^You sent \d+ characters at/).nth(1)).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  expect(problems).toEqual([]);
});

test('the Agents tab shows the agent and the edit it reported', async ({ page }) => {
  await startRun(page, 'Refresh the changelog summary');
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  await page.getByRole('tab', { name: 'Agents' }).click();
  await expect(page.getByText('Survey release notes · Finished')).toBeVisible();
  await expect(page.getByText('Edit reported: CHANGELOG.md')).toBeVisible();
});

test('a running run can be cancelled and is then marked interrupted', async ({ page }) => {
  await startRun(page, 'slow: hold this turn until I stop it');
  await expect(page.locator('header .chip', { hasText: 'Running' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Send' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await expect(page.locator('header .chip', { hasText: 'Interrupted' })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByLabel('Message')).toBeVisible();
});

test('a second run is refused while another is active, with the reason', async ({ page }) => {
  await startRun(page, 'slow: keep the service busy');
  await expect(page.locator('header .chip', { hasText: 'Running' })).toBeVisible();
  await open(page, '/runs');
  await expect(page.getByText('Busy: another run is active')).toBeVisible();
  await page.getByLabel('What should the agent do?').fill('A second request');
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page.getByRole('alert').getByText('busy with another run')).toBeVisible();
  // Clean up: stop the held run.
  await open(page, '/runs');
  await page.getByRole('link', { name: 'slow: keep the service busy' }).click();
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await expect(page.locator('header .chip', { hasText: 'Interrupted' })).toBeVisible({ timeout: 10_000 });
});

test('the run pages meet WCAG 2.2 AA', async ({ page }) => {
  await open(page, '/runs');
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  const list = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(list.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
  await startRun(page, 'Check the accessibility of the run page');
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  const run = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(run.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
});
