import { expect, test } from '@playwright/test';

// Runs against serve_signed_run_fixture.py without --runs-preset: the single-user
// default. The signed-in owner starts a run with one click; the preview's Confirm
// step is that click. The second test sends a follow-up to a seeded, finished run
// (--seed-run). Both tests share one service, so they run one after the other in
// this file.

test('the owner starts a run in one click under the single-user default, and it finishes', async ({ page }) => {
  await page.goto('/runs');
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  await expect(page.getByTestId('run-policy-summary')).toContainText('Only the owner may start runs');
  await page.getByLabel('What should the agent do?').fill('Update the release notes for the next version');
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{32}$/);
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
});

test('the owner sends a follow-up to a finished run, which takes the turn', async ({ page }) => {
  await page.goto('/runs');
  await page.getByRole('link', { name: 'Summarise the release notes' }).first().click();
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('section.requests').first().locator('li')).toHaveCount(1);
  await page.getByLabel('Message').fill('Add the fix for the retry loop');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.locator('section.requests').first().locator('li')).toHaveCount(2, { timeout: 15_000 });
  await expect(page.getByRole('heading', { level: 2, name: 'Waiting for an approver' })).toBeHidden();
  // Wait for the second turn to run and finish, so the service is idle when the next test starts.
  await expect(page.locator('header .chip', { hasText: 'Running' })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
});

test('an operator switches and rolls back a profile after fresh sign-in and explicit confirmation', async ({ page }) => {
  await page.goto('/settings/inference');
  const standard = page.getByRole('listitem').filter({ has: page.getByText('Standard', { exact: true }) });
  const codeReview = page.getByRole('listitem').filter({ has: page.getByText('Code review', { exact: true }) });
  await expect(standard).toContainText('· Active');
  await page.getByRole('button', { name: 'Review switch to Code review' }).click();
  await expect(page.getByRole('heading', { name: 'Review profile selection' })).toBeVisible();
  await expect(page.getByText('fixture/review', { exact: false }).last()).toBeVisible();
  await page.getByRole('button', { name: 'Sign in again to continue' }).click();
  await expect(page.getByRole('button', { name: 'Confirm profile switch' })).toBeVisible();
  await expect(standard).toContainText('· Active');
  await page.getByRole('button', { name: 'Confirm profile switch' }).click();
  await expect(codeReview).toContainText('· Active');
  await expect(page.getByText('standard · Backend chooses the model · Host configuration')).toBeVisible();
  await page.getByRole('button', { name: 'Review rollback to Standard' }).click();
  await page.getByRole('button', { name: 'Sign in again to continue' }).click();
  await expect(page.getByRole('button', { name: 'Confirm profile switch' })).toBeVisible();
  await expect(codeReview).toContainText('· Active');
  await page.getByRole('button', { name: 'Confirm profile switch' }).click();
  await expect(standard).toContainText('· Active');
});
