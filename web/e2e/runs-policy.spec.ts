import { expect, test } from '@playwright/test';

// Runs against serve_oidc_fixture.py. The signed-in owner of "Working" sees the
// run policy in the gate assurance editor. Previewing a team policy shows the
// level the change needs; nothing is recorded.

test('the editor shows the single-user default and previews a team policy as a loosening', async ({ page }) => {
  await page.goto('/p/working');
  await expect(page.getByTestId('gate-runs-summary')).toContainText('One person');
  await page.getByRole('button', { name: 'Change gate policy' }).click();
  const dialog = page.getByRole('dialog', { name: 'Change gate policy' });
  await dialog.getByRole('radio', { name: /A team with approval/ }).check();
  await expect(dialog.getByTestId('runs-effect')).toContainText('Contributors and above may start runs');
  await dialog.getByRole('button', { name: 'Review' }).click();
  // Letting more people start runs is a loosening, so it needs a fresh sign-in.
  await expect(dialog.locator('dd', { hasText: /^Re-authenticate$/ }).first()).toBeVisible();
  await expect(page.getByTestId('gate-runs-summary')).toContainText('One person');
});
