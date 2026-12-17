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

  await page.evaluate(() => window.dispatchEvent(
    new CustomEvent('ozagia:binding-invalidated', { detail: 'permission-loss' }),
  ));
  await expect(rows).toHaveCount(0);
  await expect(page.getByText('Permission changed. Refresh the authorized operation view.')).toBeVisible();
  await expect(page.locator('#owner-effects')).toHaveText('1');
});

test('browser revocation before confirmation hides the operation without an owner call', async ({ page }) => {
  await page.goto('/interface-intent-pilot.html');
  await page.getByRole('button', { name: 'Review project change' }).click();
  await page.evaluate(() => window.dispatchEvent(
    new CustomEvent('ozagia:binding-invalidated', { detail: 'permission-loss' }),
  ));
  await expect(page.locator('[data-binding-id]')).toHaveCount(0);
  await expect(page.locator('#owner-calls')).toHaveText('0');
  await expect(page.locator('#owner-effects')).toHaveText('0');
});

test('browser invalidates the projection on a host property change or reconnect', async ({ page }) => {
  for (const [eventName, detail, expected] of [
    ['ozagia:binding-invalidated', 'property-change', 'A bound property changed.'],
    ['ozagia:reconnected', null, 'The connection changed.'],
  ]) {
    await page.goto('/interface-intent-pilot.html');
    await page.evaluate(([name, reason]) => {
      window.dispatchEvent(reason
        ? new CustomEvent(name, { detail: reason })
        : new Event(name));
    }, [eventName, detail]);
    await expect(page.locator('[data-binding-id]')).toHaveCount(0);
    await expect(page.getByText(expected, { exact: false })).toBeVisible();
    await expect(page.locator('#owner-effects')).toHaveText('0');
  }
});

test('browser invalidates unexpected DOM mutation and focus leaving the review', async ({ page }) => {
  await page.goto('/interface-intent-pilot.html');
  await page.locator('[data-binding-id] button').first().evaluate((button) => {
    button.textContent = 'Tampered operation label';
  });
  await expect(page.locator('[data-binding-id]')).toHaveCount(0);
  await expect(page.getByText('The bound DOM changed unexpectedly.', { exact: false })).toBeVisible();

  await page.goto('/interface-intent-pilot.html');
  await page.getByRole('button', { name: 'Review project change' }).focus();
  await page.getByRole('button', { name: 'Move focus outside review' }).focus();
  await expect(page.locator('[data-binding-id]')).toHaveCount(0);
  await expect(page.getByText('Focus context changed.', { exact: false })).toBeVisible();
});
