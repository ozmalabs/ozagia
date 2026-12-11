import { expect, test } from '@playwright/test';

// Runs against serve_signed_run_fixture.py with --runs-preset team --role contributor --seed-run.
// The signed-in person is a contributor, so their sends wait for an approver. The fixture has one
// signed-in person, so the approve step is covered at HTTP level (test_console_run_policy.py).

test('under team, a contributor\'s request waits for an approver, can be cancelled, and is not theirs to approve', async ({ page }) => {
  await page.goto('/runs');
  await expect(page.getByTestId('run-policy-summary')).toContainText('people below approver send a request');
  await page.getByLabel('What should the agent do?').fill('Refresh the changelog summary');
  await page.getByRole('button', { name: 'Send for approval' }).click();
  await expect(page.getByText('Sent to an approver.')).toBeVisible();
  const mine = page.getByRole('heading', { level: 2, name: 'Your requests' });
  await expect(mine).toBeVisible();
  await expect(page.getByText('Refresh the changelog summary')).toBeVisible();
  await expect(page.getByText('Waiting for an approver')).toBeVisible();
  // The contributor asked for this run, so it is not in their queue to approve.
  await expect(page.getByRole('heading', { level: 2, name: 'Waiting for your decision' })).toBeHidden();
  await page.getByRole('button', { name: 'Cancel request' }).click();
  await expect(page.getByText('Request cancelled. Nothing was started.')).toBeVisible();
});

test('a contributor\'s follow-up to their own run is sent for approval, and the run does not continue', async ({ page }) => {
  await page.goto('/runs');
  await page.getByRole('link', { name: 'Summarise the release notes' }).first().click();
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
  await page.getByLabel('Message').fill('Also check the retry notes');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'Waiting for an approver' })).toBeVisible();
  await expect(page.getByText('Sent for approval.')).toBeVisible();
  await expect(page.getByText('this run has not continued')).toBeVisible();
  // The run took no second turn: only the seeded one is listed.
  await expect(page.locator('section.requests').first().locator('li')).toHaveCount(1);
});
