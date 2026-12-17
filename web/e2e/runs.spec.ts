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

test('Inference shows startup selection and prepares the first catalog without changing the agent', async ({ page }) => {
  await open(page, '/system/inference');
  await expect(page.getByText('Backend chooses the model', { exact: true })).toBeVisible();
  await expect(page.getByText('Backend chooses the model · Host configuration')).toBeVisible();
  await page.getByLabel('Approved provider/model ID').fill('fixture/review');
  await page.getByRole('button', { name: 'Prepare catalog' }).click();
  const link = page.getByRole('link', { name: 'Download inference-profiles.json' });
  await expect(link).toBeVisible();
  const downloading = page.waitForEvent('download');
  await link.click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe('inference-profiles.json');
  expect(await download.failure()).toBeNull();
  const url = await link.getAttribute('href');
  expect(JSON.parse(decodeURIComponent(url!.split(',')[1])).profiles).toEqual([
    { id: 'current', label: 'Current model selection', model: null },
    { id: 'alternate', label: 'Alternate model', model: 'fixture/review' },
  ]);
  await expect(page.getByText('Backend chooses the model', { exact: true })).toBeVisible();
});

test('Personal run defaults carry the saved time limit into Runs', async ({ page }) => {
  await open(page, '/settings');
  await page.getByLabel('Default time limit (seconds)').fill('900');
  await page.getByRole('button', { name: 'Save run default' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Saved in this browser.' })).toBeVisible();
  await page.getByRole('link', { name: 'Runs', exact: true }).click();
  await expect(page.getByLabel('Time limit (seconds)')).toHaveValue('900');
  await expect(page.getByText('Inference for new runs:')).toContainText('Backend chooses the model');
});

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

test('the activity graph follows two workers and their reported changes without reloading', async ({ page }) => {
  await startRun(page, 'slow: check release notes with two workers');
  try {
    const graph = page.locator('details').filter({ has: page.locator('summary', { hasText: 'Activity graph' }) });
    await graph.getByText('Activity graph · 2 active workers', { exact: true }).click();
    await expect(graph.getByText('Live activity', { exact: true })).toBeVisible();
    const selector = graph.getByLabel('Inspect activity');
    await graph.getByRole('button', { name: /Check migration notes.*Running/ }).click();
    await expect(graph.getByText('reading the migration guide', { exact: true })).toBeVisible();
    await expect(graph.getByRole('button', { name: /Survey release notes.*4 calls.*1 edits/ })).toBeVisible();
    await selector.selectOption({ label: 'CHANGELOG.md' });
    await expect(graph.getByText('Reported by Survey release notes.', { exact: true })).toBeVisible();
  } finally {
    await page.getByRole('button', { name: 'Cancel run' }).click();
    await expect(page.locator('header .chip', { hasText: 'Interrupted' })).toBeVisible({ timeout: 10_000 });
  }
  await expect(page.getByText('Activity graph · 0 active workers', { exact: true })).toBeVisible();
  await expect(page.getByText('Recorded activity', { exact: true })).toBeVisible();
});

test('the activity graph can fill the screen without losing the worker inspector', async ({ page }) => {
  await startRun(page, 'Watch the graph in fullscreen');
  await page.getByText(/^Activity graph ·/).click();
  test.skip(!(await page.evaluate(() => document.fullscreenEnabled)), 'This browser disables fullscreen.');
  await page.getByRole('button', { name: 'Open graph fullscreen' }).click();
  await expect(page.getByRole('button', { name: 'Exit fullscreen' })).toBeVisible();
  await expect(page.locator(':fullscreen').getByLabel('Inspect activity')).toBeVisible();
  await page.getByRole('button', { name: 'Exit fullscreen' }).click();
  await expect(page.getByRole('button', { name: 'Open graph fullscreen' })).toBeFocused();
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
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
