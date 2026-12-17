import { expect, test } from '@playwright/test';

// Runs against serve_oidc_fixture.py: the signed-in user is a viewer on
// "Viewing", a contributor on "Working", and has no system access.

test('pages redirect through sign-in and come back to the requested page', async ({ page }) => {
  await page.goto('/p/working');
  await expect(page).toHaveURL(/\/p\/working$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Working' })).toBeVisible();
  await expect(page.locator('summary', { hasText: 'E2E User' })).toBeVisible();
});

test('a viewer sees the project but cannot change it', async ({ page }) => {
  await page.goto('/p/viewing/g/goal-viewing/plan');
  await expect(page.getByRole('heading', { level: 1, name: 'Read the roadmap' })).toBeVisible();
  await expect(page.getByText('Goal actions')).toBeHidden();
  await expect(page.getByRole('button', { name: 'Add work' })).toBeHidden();
});

test('a contributor can add work; the request carries the CSRF token', async ({ page }) => {
  await page.goto('/p/working/g/goal-working/plan');
  await expect(page.getByRole('heading', { level: 1, name: 'Build the release' })).toBeVisible();
  const posted = page.waitForRequest((request) => request.url().endsWith('/api/work/add'));
  await page.getByRole('button', { name: 'Add work' }).click();
  const dialog = page.getByRole('dialog', { name: 'Add work' });
  await dialog.getByLabel('Title').fill('Tag the build');
  await dialog.getByRole('button', { name: 'Review' }).click();
  await dialog.getByRole('button', { name: 'Add work' }).click();
  expect((await posted).headers()['x-ozagia-csrf']).toBeTruthy();
  await expect(page.getByRole('list', { name: 'Current work' }).getByText('Tag the build', { exact: true })).toBeVisible();
});

test('the composer offers only projects where the user can create goals', async ({ page }) => {
  await page.goto('/');
  const composer = page.getByRole('textbox', { name: 'Describe a goal for Ozagia' });
  await composer.fill('Write release notes');
  await composer.press('Enter');
  const select = page.getByRole('dialog', { name: 'Save as a goal' }).getByLabel('Project');
  await expect(select.locator('option')).toHaveText(['Working', 'Policy']);
});

test('operator views and project administration need system access', async ({ page }) => {
  await page.goto('/projects');
  await expect(page.getByRole('heading', { level: 1, name: 'Projects' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add a project' })).toBeHidden();
  const status = await page.request.get('/api/status');
  expect(status.status()).toBe(403);
  for (const path of ['/api/system/settings', '/api/system/inference']) {
    expect((await page.request.get(path)).status()).toBe(403);
  }
  const classic = await page.request.get('/classic', { maxRedirects: 0 });
  expect(classic.status()).toBe(302);
  expect(classic.headers().location).toBe('/system');
  await page.goto('/system');
  await expect(page.getByText('Health reports require console system access.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Refresh health' })).toHaveCount(0);
});

test('signing out ends the session', async ({ page }) => {
  await page.goto('/');
  await page.locator('summary', { hasText: 'E2E User' }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.waitForURL(/\/bye$/);
  const session = await page.request.get('/api/session');
  expect(session.status()).toBe(401);
});

test('a project shows its gate assurance; only owners see the change control', async ({ page }) => {
  await page.goto('/p/working');
  await expect(page.getByRole('heading', { level: 2, name: 'Gate assurance' })).toBeVisible();
  // The fixture stores a per-gate override for this project, so its policy is version 1.
  await expect(page.getByText('working.v1', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Change gate policy' })).toBeVisible();
  await page.goto('/p/viewing');
  await expect(page.getByRole('heading', { level: 2, name: 'Gate assurance' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Change gate policy' })).toBeHidden();
});

test('an approver confirms a decision; the request carries its assurance binding', async ({ page }) => {
  await page.goto('/p/working/g/goal-deciding');
  await expect(page.getByRole('heading', { level: 1, name: 'Decide the release' })).toBeVisible();
  await page.getByRole('button', { name: 'Decide' }).click();
  const dialog = page.getByRole('dialog', { name: 'Record a decision' });
  await dialog.getByLabel('Reject').check();
  await dialog.getByLabel('Reason').fill('Not ready to tag');
  await dialog.getByRole('button', { name: 'Review' }).click();
  await expect(dialog.getByText('Confirm', { exact: true })).toBeVisible();
  const posted = page.waitForResponse((response) =>
    response.url().endsWith('/api/decision/record') && response.request().method() === 'POST');
  await dialog.getByRole('button', { name: 'Record decision' }).click();
  const response = await posted;
  expect(response.status()).toBe(201);
  const body = await response.json();
  expect(body.assurance_level).toBe('confirm');
  expect(body.assurance_policy_version).toBe('working.v1');
  await expect(page.locator('p.notice', { hasText: 'Recorded in the journal.' })).toBeVisible();
});

test('the security keys page is reached from the user menu and starts with no keys', async ({ page }) => {
  await page.goto('/p/working');
  await page.locator('summary', { hasText: 'E2E User' }).click();
  await page.getByRole('link', { name: 'Security keys' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Security keys' })).toBeVisible();
  await expect(page.getByText('No security keys yet. Physical approval needs at least one.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add a security key' })).toBeEnabled();
});

test('a Physical decision with no security key says how to add one, and cannot be recorded', async ({ page }) => {
  await page.goto('/p/working/g/goal-physical');
  await page.getByRole('button', { name: 'Decide' }).click();
  const dialog = page.getByRole('dialog', { name: 'Record a decision' });
  await dialog.getByLabel('Reason').fill('Signed off');
  await dialog.getByRole('button', { name: 'Review' }).click();
  await expect(dialog.getByText('Physical approval needs a security key on your account.')).toBeVisible();
  await expect(dialog.getByRole('link', { name: 'Open Security keys' })).toHaveAttribute('href', '/account');
  await expect(dialog.getByRole('button', { name: 'Record decision' })).toBeDisabled();
});
