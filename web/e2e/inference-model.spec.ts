import { expect, test } from '@playwright/test';

test('operator reads OpenCode defaults and saves and clears an Ozagia model override', async ({ page }) => {
  await page.goto('/system/inference');
  await expect(page.getByText('fixture/compact', { exact: true })).toBeVisible();
  await page.getByRole('combobox', { name: 'Role', exact: true }).selectOption('reviewer');
  const model = page.getByLabel('Model for this role');
  await expect(model).toHaveValue('');
  await model.selectOption('fixture/review');
  await page.getByRole('button', { name: 'Review model change' }).click();
  await page.getByRole('button', { name: 'Sign in again to continue' }).click();
  await expect(page.getByText('fixture/default · OpenCode default').first()).toBeVisible();
  await page.getByRole('button', { name: 'Save model selection' }).click();
  await expect(page.getByText('Review: fixture/review saved.')).toBeVisible();
  await expect(model).toHaveValue('fixture/review');
  await page.goto('/runs');
  await expect(page.getByText('Inference for new runs:')).toContainText('Planning: OpenCode default · Review: fixture/review · Workers: OpenCode default');
  await page.goto('/system/inference');
  await page.getByRole('combobox', { name: 'Role', exact: true }).selectOption('reviewer');
  await model.selectOption('');
  await page.getByRole('button', { name: 'Review model change' }).click();
  await page.getByRole('button', { name: 'Sign in again to continue' }).click();
  await page.getByRole('button', { name: 'Save model selection' }).click();
  await expect(page.getByText('Review now follows the OpenCode default.')).toBeVisible();
  await expect(page.getByText('fixture/default · OpenCode default')).toHaveCount(3);
});
