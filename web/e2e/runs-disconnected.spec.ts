import { expect, test } from '@playwright/test';

// Runs against serve_fixture.py, which has no agent service connected.

const TOKEN = 'e2e-fixture-token';

test('without an agent service the Run lens says so and offers no start control', async ({ page }) => {
  await page.goto(`/runs?token=${TOKEN}`);
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'No agent service is connected to this console' })).toBeVisible();
  await expect(page.getByLabel('What should the agent do?')).toHaveCount(0);
});

test('a run page without a service says the same thing', async ({ page }) => {
  await page.goto(`/runs/${'a'.repeat(32)}?token=${TOKEN}`);
  await expect(page.getByRole('heading', { name: 'No agent service is connected to this console' })).toBeVisible();
});

test('the rail links to Runs', async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
  await page.getByRole('link', { name: 'Runs' }).first().click();
  await expect(page).toHaveURL(/\/runs$/);
});

test('project runner activity shows active phases and blockers separately from attempt history', async ({ page }) => {
  await page.route('**/api/runner-activity*', (route) => {
    const project = new URL(route.request().url()).searchParams.get('project_id');
    if (!project) return route.continue();
    return route.fulfill({ json: {
      controller: 'not observable from this server', runs_omitted: 0,
      outcomes_attempts: [], outcomes_attempts_omitted: 0,
      runs: [{ intent_id: 'intent-e2e', title: 'Ship release notes', paused: false, last_status: 'running',
        work: [{ work_id: 'w1', title: 'Publish notes', state: 'queued', blocked_by: ['Review notes'] }],
        attempts: [
          { attempt_id: 'a1', title: 'Review notes', phase: 'verifying', finished_at: null, detail: null, timing: {} },
          { attempt_id: 'a2', title: 'Previous review', phase: 'failed', finished_at: 1, detail: null, timing: {} },
        ], work_omitted: 0, attempts_omitted: 0 }],
    } });
  });
  await page.goto(`/runs?token=${TOKEN}`);
  await page.getByText('Project runner activity', { exact: true }).click();
  await expect(page.getByText('This server cannot observe the runner process.', { exact: false })).toBeVisible();
  await expect(page.getByText('verifying', { exact: true })).toBeVisible();
  await expect(page.getByText('Waiting on Review notes', { exact: false })).toBeVisible();
  await expect(page.getByText('Previous review', { exact: true })).toBeHidden();
  await page.getByText('Earlier attempts (1 shown)', { exact: true }).click();
  await expect(page.getByText('Previous review', { exact: true })).toBeVisible();
});
