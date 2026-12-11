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
