import { expect, test } from '@playwright/test';

// Runs against serve_fixture.py, which has no agent service connected.

const TOKEN = 'e2e-fixture-token';

test('without an agent service the Run lens says so and offers no start control', async ({ page }) => {
  await page.goto(`/runs?token=${TOKEN}`);
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'No agent service is connected to this console' })).toBeVisible();
  await expect(page.getByLabel('What should the agent do?')).toHaveCount(0);
});

test('a run page without a service says the same thing', async ({ page }) => {
  await page.goto(`/runs/${'a'.repeat(32)}?token=${TOKEN}`);
  await expect(page.getByRole('heading', { name: 'No agent service is connected to this console' })).toBeVisible();
});

test('the rail links to Runs', async ({ page }) => {
  await page.goto(`/?token=${TOKEN}`);
  await page.getByRole('button', { name: /Commands/ }).click();
  await page.keyboard.type('unattended');
  await expect(page.getByRole('option', { name: /Go to Runs/ })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('link', { name: 'Runs' }).first().click();
  await expect(page).toHaveURL(/\/runs$/);
});

test('project runner activity shows active phases and blockers separately from attempt history', async ({ page }) => {
  await page.clock.install();
  let failed = false;
  await page.route('**/api/runner-activity*', (route) => {
    const project = new URL(route.request().url()).searchParams.get('project_id');
    if (!project) return route.continue();
    return route.fulfill({ json: {
      controller: 'not observable from this server', runs_omitted: 0,
      outcomes_attempts: [], outcomes_attempts_omitted: 0,
      runs: [{ intent_id: 'archive', title: 'Archive', paused: false, last_status: 'complete',
        work: [], attempts: [], work_omitted: 0, attempts_omitted: 0 },
      { intent_id: 'intent-e2e', title: 'Ship release notes', paused: false, last_status: 'running',
        work: [{ work_id: 'w1', title: 'Publish notes', state: 'queued', blocked_by: ['Review notes'] },
          { work_id: 'w2', title: 'Review notes', state: failed ? 'failed' : 'running', blocked_by: [] }],
        attempts: [
          { attempt_id: 'a1', work_id: 'w2', title: 'Review notes', phase: failed ? 'failed' : 'verifying',
            finished_at: failed ? 2 : null, detail: null, timing: {} },
          { attempt_id: 'a2', title: 'Previous review', phase: 'failed', finished_at: 1, detail: null, timing: {} },
        ], work_omitted: 0, attempts_omitted: 0 }],
    } });
  });
  await page.goto(`/runs?token=${TOKEN}`);
  await page.getByText('Project runner activity', { exact: true }).click();
  await expect(page.getByText('This server cannot observe the runner process.', { exact: false })).toBeVisible();
  await expect(page.getByText('verifying', { exact: true })).toBeVisible();
  await expect(page.locator('section.run h2').first()).toHaveText('Ship release notes');
  await expect(page.getByText(/No confirmed controller/)).toBeVisible();
  await expect(page.getByText('Publish notes · Waiting on Review notes')).toBeVisible();
  await expect(page.getByText('failed · Previous review')).toBeVisible();
  const run = page.getByRole('region', { name: 'Ship release notes' });
  await expect(run.getByText('Approved scope unavailable', { exact: false })).toBeVisible();
  await expect(run.getByText(/Time limit unavailable/)).toBeVisible();
  await page.getByText('Earlier attempts (1 shown)', { exact: true }).click();
  await expect(page.getByText('Previous review', { exact: true })).toBeVisible();
  failed = true;
  await page.clock.fastForward(5500);
  await expect(page.locator('details.activity [role=status]')).toContainText('Review notes: failed');
  await expect(page.getByText('Previous review', { exact: true })).toBeVisible();
});

test('a newer success cannot hide work requiring review without a runner status', async ({ page }, info) => {
  const states = ['failed', 'cancelled', 'waiting', 'stale'];
  await page.route('**/api/runner-activity*', route => {
    if (!route.request().url().includes('project_id=')) return route.continue();
    return route.fulfill({ json: {
      controller: 'not attached', runs_omitted: 0, outcomes_attempts: [], outcomes_attempts_omitted: 0,
      runs: [{ intent_id: 'intent-e2e', title: 'Review release materials', paused: false, last_status: null,
        authorized_tasks: 5, work_omitted: 0, attempts_omitted: 0,
        work: [...states, 'completed'].map((state, i) => ({
          work_id: `w${i}`, title: ['Draft', 'Check links', 'Translate', 'Proofread', 'Build'][i], state, blocked_by: [],
        })),
        attempts: [
          { attempt_id: 'a1', title: 'Draft', phase: 'failed', finished_at: 1798171200000, detail: null, timing: {} },
          { attempt_id: 'a2', title: 'Build', phase: 'succeeded', finished_at: 1798174800000, detail: null, timing: {} },
        ] }],
    } });
  });
  await page.goto(`/runs?token=${TOKEN}`);
  await page.getByText('Project runner activity', { exact: true }).click();
  await expect(page.getByText('succeeded · Build')).toBeVisible();
  await expect(page.getByText('None reported in shown work')).toHaveCount(0);
  await expect(page.getByText('Needs review', { exact: true })).toBeVisible();
  for (const label of ['Draft · failed', 'Check links · cancelled', 'Translate · waiting', 'Proofread · stale']) {
    await expect(page.getByText(label, { exact: true })).toBeVisible();
  }
  await page.screenshot({ path: info.outputPath('review-states.png') });
});

test('dependency preview separates quota, stale approval and runner holds from eligibility', async ({ page }) => {
  await page.clock.install();
  const run = {
    intent_id: 'intent-e2e', title: 'Preview guide', paused: false, last_status: '',
    approval_scope_known: true, intent_state: 'running', objective_changed: false,
    admission_window: { starts_at_ms: 1, ends_at_ms: 2, observed_at_ms: 1, fresh_until_ms: 900001 },
    work: [{ work_id: 'draft', title: 'Draft', state: 'queued', blocked_by: [], prerequisites: 'clear' }],
    attempts: [], work_omitted: 0, attempts_omitted: 0,
  };
  await page.route('**/api/runner-activity*', route => {
    if (!route.request().url().includes('project_id=')) return route.continue();
    return route.fulfill({ json: { controller: 'lock held', runs: [run], runs_omitted: 0,
      outcomes_attempts: [], outcomes_attempts_omitted: 0 } });
  });
  await page.goto(`/runs?token=${TOKEN}`);
  await page.getByText('Project runner activity', { exact: true }).click();
  const preview = page.locator('.run .next');
  await expect(preview).toContainText('Recorded window ended');
  await expect(preview).toContainText('Start eligibility is unconfirmed');
  run.admission_window.ends_at_ms = Date.now() + 86400000;
  await page.clock.fastForward(5500);
  await expect(preview).toContainText('Quota reading is stale');
  run.admission_window.observed_at_ms = Date.now() - 60000;
  run.admission_window.fresh_until_ms = Date.now() + 840000;
  await page.clock.fastForward(5500);
  await expect(preview).toContainText('remaining quota');
  run.last_status = 'blocked: quota exhausted';
  await page.clock.fastForward(5500);
  await expect(preview).toContainText('Runner reported a block');
  run.objective_changed = true;
  await page.clock.fastForward(5500);
  await expect(preview).toContainText('Approval predates this goal');
  await expect(preview).not.toContainText('Draft');
  run.objective_changed = false;
  run.approval_scope_known = false;
  await page.clock.fastForward(5500);
  await expect(preview).toContainText('Approval evidence incomplete');
  await expect(preview).not.toContainText('Draft');
});

test('a paused partial report distinguishes the current goal from the approval', async ({ page }) => {
  await page.route('**/api/runner-activity*', route => {
    if (!route.request().url().includes('project_id=')) return route.continue();
    return route.fulfill({ json: {
      controller: 'unknown', runs_omitted: 0, outcomes_attempts: [], outcomes_attempts_omitted: 0,
      runs: [{ intent_id: 'intent-e2e', title: 'Publish revised notes', paused: true, last_status: null,
        objective_changed: true, authorized_tasks: 4,
        work: [{ work_id: 'draft', title: 'Draft notes', state: 'completed', blocked_by: [] }],
        attempts: [], work_omitted: 3, attempts_omitted: 0 }],
    } });
  });
  await page.goto(`/runs?token=${TOKEN}`);
  await page.getByText('Project runner activity', { exact: true }).click();
  await expect(page.getByText('Pause recorded')).toBeVisible();
  await expect(page.getByText(/objective changed after approval/)).toBeVisible();
  await expect(page.getByText('1 of 1 shown work item complete')).toBeVisible();
  await expect(page.getByText('3 work items omitted')).toBeVisible();
  await expect(page.getByText(/No finished attempt shown/)).toBeVisible();
});

for (const [size, width] of [['desktop', 1366], ['mobile', 375]] as const) {
  test(`collapsed progress counts only displayed review milestones on ${size}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const cases = [
      { title: 'With review', approved: 4, milestone: true, omitted: 0 },
      { title: 'Tasks only', approved: 5, milestone: false, omitted: 0 },
      { title: 'Legacy report', approved: 4, milestone: false, omitted: 0 },
      { title: 'Review omitted', approved: 6, milestone: false, omitted: 2 },
      { title: 'Review shown', approved: 6, milestone: true, omitted: 2 },
    ];
    const runs = cases.map(({ title, approved, milestone, omitted }, index) => ({
      intent_id: `goal-${index}`, title, authorized_tasks: approved, paused: false, last_status: null,
      work: Array.from({ length: 5 }, (_, i) => ({
        work_id: `w${i}`, title: `Item ${i}`, state: i === 0 ? 'completed' : 'queued', blocked_by: [],
        prerequisites: milestone && i === 0 ? 'milestone' : undefined,
      })),
      attempts: [], work_omitted: omitted, attempts_omitted: 0,
    }));
    await page.route('**/api/runner-activity*', route => route.request().url().includes('project_id=')
      ? route.fulfill({ json: { controller: 'unknown', runs, runs_omitted: 0, outcomes_attempts: [], outcomes_attempts_omitted: 0 } })
      : route.continue());
    await page.goto(`/runs?token=${TOKEN}`);
    await page.getByText('Project runner activity', { exact: true }).click();
    for (const { title, approved, milestone, omitted } of cases) {
      const card = page.getByRole('region', { name: title, exact: true });
      await expect(card.getByText(`${approved} approved tasks`, { exact: false })).toBeVisible();
      await expect(card.getByText(`1 of 5${omitted ? ' shown' : ''} work items complete`)).toBeVisible();
      const note = card.getByText(/Includes 1 review milestone/);
      if (milestone) await expect(note).toBeVisible();
      else await expect(note).toHaveCount(0);
      if (omitted) await expect(card.getByText('2 work items omitted')).toBeVisible();
      await expect(card.locator('details[open]')).toHaveCount(0);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });

  test(`unattended work stays read-only through stale and missing reports on ${size}`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.clock.install();
    const writes: string[] = [];
    page.on('request', request => {
      if (request.method() !== 'GET') writes.push(request.method());
    });
    const report = {
      controller: 'not attached', runs_omitted: 0, outcomes_attempts: [], outcomes_attempts_omitted: 0,
      runs: [{ intent_id: 'intent-e2e', title: 'Prepare the release guide', paused: false,
        authorized_tasks: 3, authorized_at: 1798171200000, last_status_at: 1798174800000,
        admission_window: { starts_at_ms: 1798171200000, ends_at_ms: 1798178400000 },
        last_status: 'blocked: review the failed link check',
        work: [
          { work_id: 'w1', title: 'Draft the guide', state: 'completed', blocked_by: [] },
          { work_id: 'w2', title: 'Check links', state: 'failed', blocked_by: [] },
          { work_id: 'w3', title: 'Package the guide', state: 'queued', blocked_by: ['Check links'] },
        ], work_omitted: 0, attempts_omitted: 0,
        attempts: [{ attempt_id: 'a1', title: 'Check links', phase: 'failed', finished_at: 1798174790000,
          detail: 'Two references need correction.', timing: {} }],
      }],
    };
    let state = 'ready';
    await page.route('**/api/runner-activity*', route => {
      if (!route.request().url().includes('project_id=')) return route.continue();
      if (state === 'error') return route.fulfill({ status: 503, json: { error: { message: 'Journal unavailable' } } });
      if (state === 'denied') return route.fulfill({ status: 403, json: {} });
      return route.fulfill({ json: state === 'empty' ? { ...report, runs: [] } : report });
    });
    await page.goto(`/runs?token=${TOKEN}`);
    await page.getByText('Project runner activity', { exact: true }).click();
    const card = page.getByRole('region', { name: 'Prepare the release guide' });
    const capture = async (name: string) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`${size}-${name}.png`) });
    };
    await expect(card.getByText(/3 approved tasks/)).toBeVisible();
    await expect(card.getByText(/Admission window/)).toBeVisible();
    await expect(card.getByText(/1 of 3.*complete/)).toBeVisible();
    await expect(card.getByText('Two references need correction.', { exact: true })).toBeVisible();
    await expect(card.getByRole('button', { name: 'Pause' })).toBeDisabled();
    await expect(card.getByRole('button', { name: 'Steer' })).toBeDisabled();
    await capture('blocked');
    if (size === 'mobile') {
      await card.getByText('Local controls only').click();
      await card.getByText(/This journal is read-only/).evaluate(el => el.scrollIntoView({ block: 'center' }));
      await capture('controls');
      await page.evaluate(() => window.scrollTo(0, 0));
    }
    state = 'error';
    await page.clock.fastForward(5500);
    await expect(card.getByText('Stale report')).toBeVisible({ timeout: 10000 });
    await capture('stale');
    state = 'denied';
    await page.clock.fastForward(5500);
    await expect(card).toHaveCount(0, { timeout: 10000 });
    state = 'empty';
    await page.clock.fastForward(5500);
    await expect(page.getByText(/No runner or Outcomes attempts/)).toBeVisible({ timeout: 10000 });
    await capture('empty');
    state = 'ready';
    await page.clock.fastForward(5500);
    await card.getByRole('link', { name: 'Inspect goal' }).click({ timeout: 10000 });
    await expect(page).toHaveURL(/intent-e2e$/);
    expect(writes).toEqual([]);
  });
}
