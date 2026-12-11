import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
// The tests share one fixture journal, so they run one after another, in order.
test.describe.configure({ mode: 'serial' });

const GOAL_PATH = '/p/fixture/g/intent-r6';
const INVESTIGATION = 'Does X raise Y in adults?';

/** Fail on any page error or CSP violation: the investigation pages run under the strict policy. */
function watchForErrors(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error' || /Content[- ]Security[- ]Policy|CSP/i.test(message.text())) {
      problems.push(`console: ${message.text()}`);
    }
  });
  return problems;
}

async function settle(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator('main h1')).toBeVisible({ timeout: 10_000 });
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
}

/** Link the fixture investigation to the goal, if it is not linked already. */
async function ensureLinked(page: Page) {
  await settle(page, `${GOAL_PATH}/investigate`);
  const linked = page.getByRole('heading', { name: 'Linked investigations' });
  await expect(linked).toBeVisible();
  if (await page.getByRole('link', { name: INVESTIGATION }).count()) return;
  await page.getByRole('button', { name: 'Link investigation' }).click();
  const dialog = page.getByRole('dialog', { name: 'Link an investigation' });
  await dialog.getByRole('radio', { name: new RegExp(INVESTIGATION) }).check();
  await dialog.getByRole('button', { name: 'Link to goal' }).click();
  await expect(page.getByRole('link', { name: INVESTIGATION })).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
});

test('opens an investigation from Research without typing an ID', async ({ page }) => {
  const problems = watchForErrors(page);
  await settle(page, '/research');
  await expect(page.getByRole('heading', { level: 1, name: 'Research' })).toBeVisible();
  await expect(page.getByLabel('Investigation ID')).toHaveCount(0);
  await page.getByRole('link', { name: INVESTIGATION }).click();
  await expect(page).toHaveURL(/\/r\/fixture\/research-x\/library$/);
  await expect(page.getByRole('heading', { level: 1, name: INVESTIGATION })).toBeVisible();
  await expect(page.getByText('Truth is not assessed by this view.').first()).toBeVisible();
  expect(problems).toEqual([]);
});

test('search narrows the list by question and says when nothing matches', async ({ page }) => {
  await settle(page, '/research');
  await page.getByRole('searchbox', { name: 'Search investigations' }).fill('zebra');
  await expect(page.getByText('No investigation matches “zebra”.')).toBeVisible();
  await page.getByRole('searchbox', { name: 'Search investigations' }).fill('adults');
  await expect(page.getByRole('link', { name: INVESTIGATION })).toBeVisible();
});

test('links an investigation to a goal and unlinks it again', async ({ page }) => {
  const problems = watchForErrors(page);
  await settle(page, `${GOAL_PATH}/investigate`);
  // The fixture journal is shared by every test in this file, so start unlinked.
  if (await page.getByRole('link', { name: INVESTIGATION }).count()) {
    await page.getByRole('button', { name: `Unlink ${INVESTIGATION}` }).click();
    await page.getByRole('button', { name: 'Confirm unlink' }).click();
  }
  await expect(page.getByText('No investigation is linked to this goal')).toBeVisible();
  await page.getByRole('button', { name: 'Link investigation' }).click();
  const dialog = page.getByRole('dialog', { name: 'Link an investigation' });
  await expect(dialog.getByRole('radio', { name: new RegExp(INVESTIGATION) })).toBeVisible();
  await expect(dialog.getByRole('radio', { name: /A standalone scope/ })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Link to goal' })).toBeDisabled();
  await dialog.getByRole('radio', { name: new RegExp(INVESTIGATION) }).check();
  await dialog.getByRole('button', { name: 'Link to goal' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole('link', { name: INVESTIGATION })).toBeVisible();
  await expect(page.getByRole('status').filter({ hasText: 'linked' }).first()).toBeAttached();

  await page.getByRole('button', { name: `Unlink ${INVESTIGATION}` }).click();
  await page.getByRole('button', { name: 'Confirm unlink' }).click();
  await expect(page.getByText('No investigation is linked to this goal')).toBeVisible();
  expect(problems).toEqual([]);
});

test('moves from claim to source to evidence in the inspector', async ({ page }) => {
  const problems = watchForErrors(page);
  await ensureLinked(page);
  await page.goto(`/r/fixture/research-x/evidence`);
  await expect(page.getByRole('heading', { level: 1, name: INVESTIGATION })).toBeVisible();
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });

  await page.getByRole('button', { name: 'claim-0001' }).first().click();
  const inspector = page.getByRole('complementary', { name: 'Research record' });
  await expect(inspector.getByRole('heading', { name: 'X raises Y' })).toBeVisible();

  await inspector.getByRole('button', { name: /Effect 0\.4 in the trial/ }).click();
  await expect(inspector.getByRole('heading', { name: 'Effect 0.4 in the trial' })).toBeVisible();

  await inspector.getByRole('button', { name: /Trial report 2020/ }).first().click();
  await expect(inspector.getByRole('heading', { name: 'Trial report 2020' })).toBeVisible();
  await expect(inspector.getByRole('button', { name: 'Back' })).toBeVisible();

  await inspector.getByRole('button', { name: 'Back' }).click();
  await expect(inspector.getByRole('heading', { name: 'Effect 0.4 in the trial' })).toBeVisible();
  expect(problems).toEqual([]);
});

test('a recorded contradiction is an item in Needs you that opens the goal', async ({ page }) => {
  await ensureLinked(page);
  await page.goto('/');
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
  const item = page.locator('li', { hasText: 'Research contradiction' });
  await expect(item).toBeVisible();
  await expect(item.getByText('Contradiction to review: X raises Y vs X does not raise Y')).toBeVisible();
  await expect(item.getByRole('link', { name: /^Review/ })).toHaveAttribute(
    'href',
    '/p/fixture/g/intent-r6/investigate',
  );
});

test('the investigation page passes the accessibility checks in both themes', async ({ page }) => {
  for (const theme of ['dark', 'light']) {
    await page.addInitScript((value) => localStorage.setItem('ozagia.theme', value), theme);
    await settle(page, '/r/fixture/research-x/consensus');
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
  }
});

test('the command palette finds an investigation by its question and opens it', async ({ page }) => {
  await settle(page, '/');
  await page.keyboard.press('Control+k');
  const input = page.getByRole('combobox', { name: 'Search commands' });
  await input.fill('adults');
  await expect(page.getByText(`/open ${INVESTIGATION}`)).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/r\/fixture\/research-x\/library$/);
  await expect(page.getByRole('heading', { level: 1, name: INVESTIGATION })).toBeVisible();
});
