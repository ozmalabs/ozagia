import { expect, test } from '@playwright/test';

// Runs against serve_oidc_fixture.py. The signed-in user approves on "Policy", a
// project whose policy is automatic: its first gate was approved by the policy
// before the server started, and its second gate is still pending.

test('an approver previews an automatic gate and the preview records nothing', async ({ page }) => {
  await page.goto('/p/policy/g/goal-auto-pending');
  await page.getByRole('button', { name: 'Decide' }).click();
  const dialog = page.getByRole('dialog', { name: 'Record a decision' });
  await dialog.getByLabel('Approve').check();
  await dialog.getByLabel('Reason').fill('Checked the notes');
  await dialog.getByRole('button', { name: 'Review' }).click();
  await expect(
    dialog.getByText('Approved automatically when its conditions hold; you may also decide it.'),
  ).toBeVisible();
  await expect(dialog.locator('dd', { hasText: /^Automatic$/ })).toBeVisible();
  // Nothing was recorded: the gate still waits for a decision.
  await page.goto('/p/policy/g/goal-auto-pending');
  await expect(page.getByRole('button', { name: 'Decide' })).toBeVisible();
});

test('the inbox lists the automatic approval as a quiet entry that links to the goal', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1, name: 'Needs you' })).toBeVisible();
  const entry = page.locator('li[data-level]', { hasText: 'Approved automatically by policy policy.v1' });
  await expect(entry).toBeVisible();
  await expect(entry).toHaveAttribute('data-level', 'ambient');
  await expect(entry.getByRole('link', { name: /Review/ })).toHaveAttribute('href', '/p/policy/g/goal-auto');
});
