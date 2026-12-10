import { expect, test } from '@playwright/test';

// Physical approval with a software authenticator. Chromium's DevTools protocol
// is the only way Playwright can drive a virtual WebAuthn key, so this runs
// only in the Chromium project (OZAGIA_E2E_CHROMIUM=1), after the sign-in tests,
// because it adds a key to the fixture's only principal.

test('a person adds a security key and approves a Physical decision with it', async ({ page, context }) => {
  const cdp = await context.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  await cdp.send('WebAuthn.addVirtualAuthenticator', {
    options: {
      protocol: 'ctap2',
      transport: 'internal',
      hasResidentKey: false,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });

  // Adding a key needs a fresh sign-in. The fixture's provider reports auth_time
  // in whole seconds, so wait a second: the new sign-in must be a newer one.
  await page.goto('/account');
  await expect(page.getByRole('heading', { level: 1, name: 'Security keys' })).toBeVisible();
  await page.waitForTimeout(1100);
  await page.getByRole('button', { name: 'Add a security key' }).click();
  // The first click sends the person to sign in again; the page comes back here.
  await expect(page.getByRole('heading', { level: 1, name: 'Security keys' })).toBeVisible();
  await page.getByLabel('Label').fill('Test key');
  await page.getByRole('button', { name: 'Add a security key' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added Test key.' })).toBeVisible();

  await page.goto('/p/working/g/goal-physical');
  await page.getByRole('button', { name: 'Decide' }).click();
  const dialog = page.getByRole('dialog', { name: 'Record a decision' });
  await dialog.getByLabel('Approve').check();
  await dialog.getByLabel('Reason').fill('Signed off with the key');
  await dialog.getByRole('button', { name: 'Review' }).click();
  await expect(dialog.getByText('Security key:', { exact: false })).toBeVisible();
  const posted = page.waitForResponse((response) =>
    response.url().endsWith('/api/decision/record') && response.request().method() === 'POST');
  await dialog.getByRole('button', { name: 'Record decision with security key' }).click();
  const response = await posted;
  expect(response.status()).toBe(201);
  expect((await response.json()).assurance_level).toBe('physical');
  await expect(page.locator('p.notice', { hasText: 'Recorded in the journal.' })).toBeVisible();
});
