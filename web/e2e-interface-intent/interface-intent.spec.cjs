const { expect, test } = require('@playwright/test');

test('browser DOM preserves row identity and produces one effect only on confirmation', async ({ page }) => {
  await page.goto('/interface-intent-pilot.html');
  const rows = page.locator('[data-binding-id]');
  await expect(rows).toHaveCount(2);
  const before = await rows.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-binding-id')));
  expect(before.every((id) => id && !id.includes('private-operation'))).toBe(true);

  await page.getByRole('button', { name: 'Reorder operations' }).click();
  const after = await rows.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-binding-id')));
  expect(after).toEqual([...before].reverse());
  await expect(page.locator('#owner-calls')).toHaveText('0');
  await expect(page.locator('#owner-effects')).toHaveText('0');

  await page.getByRole('button', { name: 'Review project change' }).click();
  await expect(page.locator('#owner-effects')).toHaveText('0');
  await page.getByRole('button', { name: 'Confirm operation' }).click();
  await expect(page.locator('#owner-calls')).toHaveText('1');
  await expect(page.locator('#owner-effects')).toHaveText('1');
  await expect(page.getByRole('button', { name: 'Confirm operation' })).toBeDisabled();

  await page.getByRole('button', { name: 'Revoke access' }).click();
  await expect(rows).toHaveCount(0);
  await expect(page.getByText('Permission was removed.')).toBeVisible();
  await expect(page.locator('#owner-effects')).toHaveText('1');
});

test('browser revocation before confirmation hides the operation without an owner call', async ({ page }) => {
  await page.goto('/interface-intent-pilot.html');
  await page.getByRole('button', { name: 'Review project change' }).click();
  await page.getByRole('button', { name: 'Revoke access' }).click();
  await expect(page.locator('[data-binding-id]')).toHaveCount(0);
  await expect(page.locator('#owner-calls')).toHaveText('0');
  await expect(page.locator('#owner-effects')).toHaveText('0');
});
