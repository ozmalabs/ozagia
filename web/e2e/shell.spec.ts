import AxeBuilder from '@axe-core/playwright';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';

const TOKEN = 'e2e-fixture-token';
const THEMES = ['dark', 'light'] as const;
const LINKED = 'Show the release status on the new site';
const STANDALONE = 'Draft a standalone idea';
test('author, rotate and round-trip a spatial preset without requesting new data', async ({page})=>{
  let reads=0;
  page.on('request',req=>{if(new URL(req.url()).pathname==='/api/projects') reads++;});
  await page.goto('/projects/activity');
  const deck=page.getByRole('region',{name:'Project operations monitor'});
  const canvas=deck.locator('canvas');
  await expect(canvas).toBeVisible();
  const initial=reads;
  await deck.locator('summary').filter({hasText:'Edit experience'}).click();
  await deck.getByLabel('Preset name').fill('Night watch');
  await deck.getByLabel('layout',{exact:false}).selectOption('spatial');
  const audit = await new AxeBuilder({page}).include('.deck').analyze();
  expect(audit.violations.map(v=>v.id)).toEqual([]);
  const pixels=()=>canvas.evaluate((el:HTMLCanvasElement)=>el.toDataURL());
  const before=await pixels();
  await deck.getByRole('button',{name:'Rotate right'}).click();
  await expect.poll(async()=>await pixels()!==before).toBe(true);
  await deck.getByRole('button',{name:'Reset camera'}).click();
  await expect.poll(async()=>await pixels()===before).toBe(true);
  const download=page.waitForEvent('download');
  await deck.getByRole('button',{name:'Export JSON'}).click();
  const file=await (await download).path();
  const text=await readFile(file,'utf8');
  expect(JSON.parse(text)).toMatchObject({name:'Night watch',experience:{layout:'spatial'}});
  expect(text).not.toContain('fixture-worker');
  await deck.getByRole('button',{name:'Reset',exact:true}).click();
  await expect(deck.getByText('Spatial camera')).toHaveCount(0);
  await deck.locator('input[type=file]').setInputFiles(file);
  await expect(deck.getByText('Imported Night watch')).toBeVisible();
  const materials=[{kind:'worker',color:'#aa22cc',scale:1.6}];
  await deck.locator('input[type=file]').setInputFiles({name:'styled.json',mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify({...JSON.parse(text),materials}))});
  await expect(deck.getByText('◆ worker / any state · 1.6×')).toBeVisible();
  await expect.poll(async()=>await pixels()!==before).toBe(true);
  const styledDownload=page.waitForEvent('download');
  await deck.getByRole('button',{name:'Export JSON'}).click();
  expect(JSON.parse(await readFile(await (await styledDownload).path(),'utf8')).materials).toEqual(materials);
  await deck.getByLabel('Group records').selectOption('auto');
  await deck.getByRole('button',{name:'Zoom in'}).click();
  await expect(deck.getByText(/Detail level: .*1.5×/)).toBeVisible();
  expect(reads).toBe(initial);
  await deck.getByRole('button',{name:'Dependencies',exact:true}).click();
  await deck.locator('summary').filter({hasText:'Edit experience'}).click();
  await expect(deck.getByLabel('layout',{exact:false})).toHaveValue('dependencies');
  await expect(canvas).toBeVisible();
});
test('group workers, drill down and export one project recording', async ({page}) => {
  await page.goto('/projects/activity');
  const deck = page.getByRole('region',{name:'Project operations monitor'});
  await expect(deck.locator('canvas')).toBeVisible();
  await deck.getByRole('button',{name:'Workers',exact:true}).click();
  await deck.getByLabel('Group records').selectOption('group-state');
  await deck.getByRole('button',{name:/fixture \/ running/}).click();
  await expect(deck.getByText('Inspect a member')).toBeVisible();
  await deck.getByRole('button',{name:/fixture-worker/}).click();
  await expect(deck.getByRole('heading',{name:'fixture-worker'})).toBeVisible();
  await deck.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(deck.getByRole('slider')).toBeVisible();
  await expect(deck.getByText('Save project recording')).toHaveCount(0);
  await deck.getByLabel('Project scope').selectOption('fixture');
  page.once('dialog',dialog=>dialog.accept());
  const download = page.waitForEvent('download');
  await deck.getByRole('button',{name:'Save project recording'}).click();
  const recording = JSON.parse(await readFile(await (await download).path(),'utf8'));
  expect(recording.schema).toBe('ozma.graph-recording/v1');
  expect(recording.frames).toHaveLength(2);
  page.once('dialog',dialog=>dialog.accept());
  const compact=page.waitForEvent('download');
  await deck.getByRole('button',{name:'Save delta capture'}).click();
  const capture=await compact;
  expect(capture.suggestedFilename()).toMatch(/\.jsonl$/);
  const lines=(await readFile(await capture.path(),'utf8')).trim().split('\n').map(line=>JSON.parse(line));
  expect(lines).toHaveLength(2);
  expect(lines[0].snapshot).toEqual(recording.frames[0].snapshot);
  expect(lines[1].delta).toMatchObject({scope:'project:fixture',baseRevision:lines[0].snapshot.revision});
  for(const {snapshot} of recording.frames) {
    expect(snapshot.aperture.scope).toBe('project:fixture');
    expect(snapshot.graph.nodes.length).toBeGreaterThan(0);
    for(const node of snapshot.graph.nodes) {
      expect(node.group).toBe('fixture');
      expect(node).not.toHaveProperty('detail');
    }
  }
});
test('graph playback compares observations without reissuing a request', async ({page}) => {
  let reads = 0;
  await page.route('**/api/projects', async route => {
    const response = await route.fetch();
    const data = await response.json();
    reads++;
    const intent = data.projects.find((p: {project:{project_id:string}})=>p.project.project_id==='fixture')
      .linked_intents.find((i:{intent_id:string})=>i.intent_id==='intent-e2e-running');
    const attempt = intent.current_revision_work[0].attempts[0];
    attempt.state = reads === 1 ? 'queued' : 'running';
    await route.fulfill({response,json:data});
  });
  await page.goto('/projects/activity');
  const deck = page.getByRole('region',{name:'Project operations monitor'});
  await deck.getByRole('button',{name:'Workers',exact:true}).click();
  const worker = deck.getByRole('button',{name:/fixture-worker/});
  await expect(worker).toContainText('queued');
  await deck.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(worker).toContainText('running');
  await deck.getByText('Observed changes',{exact:true}).click();
  await expect(deck.getByText('queued → running',{exact:true}).first()).toBeVisible();
  await deck.getByRole('slider').press('Home');
  await expect(worker).toContainText('queued');
  await deck.getByRole('button',{name:'Latest'}).click();
  await expect(deck.getByRole('button',{name:/fixture-worker/}).last()).toContainText('running');
  expect(reads).toBe(2);
});
test('worker activity graph follows real attempts and handles lost access', async ({page}) => {
  const errors = watchForErrors(page);
  await page.goto('/projects');
  await page.getByRole('link',{name:'Worker activity graph'}).click();
  const deck = page.getByRole('region',{name:'Project operations monitor'});
  await expect(deck.locator('canvas')).toBeVisible();
  await deck.getByRole('button',{name:'Workers',exact:true}).click();
  await deck.getByRole('button',{name:/fixture-worker/}).click();
  await expect(deck.getByRole('button',{name:/attempt-e2e-run/})).toBeVisible();
  await deck.getByRole('button',{name:'Focus connections'}).click();
  await expect(deck.getByLabel('Focus depth')).toBeVisible();
  await deck.getByLabel('Focus depth').selectOption({label:'2 hops'});
  await deck.getByRole('button',{name:'Clear focus'}).click();
  await deck.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(deck.getByRole('slider',{name:'Observation'})).toBeVisible();
  await deck.getByRole('slider',{name:'Observation'}).press('Home');
  await expect(deck.getByText(/Replay ·/)).toBeVisible();
  await deck.getByRole('button',{name:'Play observations'}).click();
  await expect(deck.getByRole('slider',{name:'Observation'})).toHaveValue('1');
  await deck.getByRole('button',{name:'Latest'}).click();
  await expect(deck.getByText(/Replay ·/)).toHaveCount(0);
  await deck.getByRole('button',{name:'Dependencies',exact:true}).click();
  await expect(deck.locator('canvas')).toBeVisible();
  await page.route('**/api/projects*', route=>route.fulfill({status:403,json:{error:'denied'}}));
  await deck.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(deck.getByRole('alert')).toBeVisible();
  await expect(deck.getByRole('slider',{name:'Observation'})).toHaveCount(0);
  await expect(deck.locator('canvas')).toHaveCount(0);
  expect(errors).toEqual([]);
});
const PAGES = [
  '/',
  '/projects',
  '/p/fixture',
  '/p/fixture/g/intent-e2e',
  '/p/fixture/g/intent-e2e-running/plan',
  '/p/fixture/g/intent-e2e/history',
  '/research',
  '/system',
  '/system/components',
  '/settings',
  '/settings/system',
  '/settings/inference',
  '/no/such/page',
];

/** Fail on any CSP violation or page error: the site must run under its strict CSP. */
function watchForErrors(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    const text = message.text();
    if (message.type() === 'error' || /Content[- ]Security[- ]Policy|CSP/i.test(text)) {
      problems.push(`console: ${text}`);
    }
  });
  return problems;
}

async function setTheme(page: Page, theme: 'dark' | 'light') {
  await page.addInitScript((value) => localStorage.setItem('ozagia.theme', value), theme);
}

/** Every page waits for its h1, and data pages for their content, before checks run. */
async function settle(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator('main h1')).toBeVisible({ timeout: 10_000 });
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
}

test.beforeEach(async ({ page }) => {
  // Set the auth cookie once per context, as opening the token URL does.
  await page.goto(`/?token=${TOKEN}`);
});

test('dark is the default theme and the token leaves the address bar', async ({ page }) => {
  const problems = watchForErrors(page);
  await page.goto(`/?token=${TOKEN}`);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.getByRole('heading', { level: 1, name: 'Needs you' })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('token')).toBe(false);
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === 'ozagia_console')?.httpOnly).toBe(true);
  expect(problems).toEqual([]);
});

for (const theme of THEMES) {
  for (const path of PAGES) {
    test(`${path} in ${theme}: no accessibility violations or CSP errors`, async ({ page }) => {
      const problems = watchForErrors(page);
      await setTheme(page, theme);
      await settle(page, path);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
      expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
      expect(problems).toEqual([]);
    });
  }
}

test('the shell paints projects within a second', async ({ page }) => {
  const started = Date.now();
  await page.goto('/');
  await expect(page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Fixture project' })).toBeVisible();
  expect(Date.now() - started).toBeLessThan(1000);
});

test('System leads with workspace findings and keeps diagnostics behind a disclosure', async ({ page }) => {
  await page.route('**/api/status', (route) => route.fulfill({ json: {
    ok: false, root: '/workspace', checked_at: '2026-12-14T15:00:00Z',
    errors: [{ component: 'doctor', code: 'snapshot_missing', message: 'The graph index is missing.' }], degraded: [],
    doctor: { state: 'error', report: { snapshot: { state: 'missing' } } },
  } }));
  await page.goto('/system');
  await expect(page.getByText('The graph index is missing.', { exact: true })).toBeVisible();
  await expect(page.getByText('Graph and indexing · error')).toBeHidden();
  await page.getByText('Inspect health checks').click();
  await expect(page.getByText('Graph and indexing · error')).toBeVisible();
  await expect(page.locator('a[href^="/classic"]')).toHaveCount(0);
});

test('System reviews a change and previews test selection in place', async ({ page }) => {
  await page.route('**/api/worktree?*', (route) => route.fulfill({ json: {
    findings: [], worktrees: [{ path: '/workspace', branch: 'feature', base: { ahead: 2, behind: 0 } }],
  } }));
  await page.route('**/api/testing/plan?*', (route) => route.fulfill({ json: {
    changed_files: ['src/example.py'], selected_tests: [{ file: 'tests/test_example.py' }],
    omitted: [], not_assessed: [], refused: false, fallback_used: false,
  } }));
  await page.goto('/system');
  await page.getByText('Check worktree state', { exact: true }).click();
  await page.getByRole('button', { name: 'Check worktrees' }).click();
  await expect(page.getByText('/workspace · 2 ahead · 0 behind')).toBeVisible();
  await page.getByText('Preview test selection', { exact: true }).click();
  await page.getByRole('button', { name: 'Preview tests' }).click();
  await expect(page.getByText('tests/test_example.py', { exact: true })).toBeVisible();
  await expect(page).toHaveURL('/system');
});

test('workspace maintenance shows an effect and its preconditions without applying it', async ({ page }) => {
  await page.route('**/api/actions?*', (route) => route.fulfill({ json: {
    action: 'daemon.restart', expected_effect: 'Restart the graph daemon.', current_state: 'Running',
    preconditions: ['The workspace must be available.'], risks: ['Index reads may be interrupted.'],
  } }));
  await page.goto('/system');
  await page.getByText('Preview workspace maintenance', { exact: true }).click();
  await page.getByLabel('What would you like to check?').selectOption('daemon.restart');
  const request = page.waitForRequest((entry) => new URL(entry.url()).searchParams.get('action') === 'daemon.restart');
  await page.getByRole('button', { name: 'Preview effect' }).click();
  expect((await request).method()).toBe('GET');
  await expect(page.getByText('Restart the graph daemon.', { exact: true }).last()).toBeVisible();
  await expect(page.getByText('The workspace must be available.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Apply', exact: true })).toHaveCount(0);
});

test('the graph explorer follows relationships and reloads around a node', async ({ page }) => {
  await page.route('**/api/apertures', (route) => route.fulfill({ json: { architecture: { title: 'Architecture' } } }));
  await page.route('**/api/view?*', (route) => route.fulfill({ json: {
    aperture: 'architecture', snapshot: { freshness: 'stale' }, provenance: { sources: ['graph.json'] },
    nodes: [
      { id: '1', label: 'Release plan', key: 'file:release.py', raw_type: 'File', attrs: {} },
      { id: '2', label: 'Publish notes', key: 'symbol:publish', raw_type: 'Function', attrs: {} },
    ],
    edges: [{ id: 'edge-1', src: '1', tgt: '2', type: 'Defines' }],
    omitted: { nodes: 2, edges: 1, reason: 'scope filter' },
  } }));
  await page.goto('/system');
  await page.getByRole('link', { name: 'Explore code relationships' }).first().click();
  await expect(page.getByText('Snapshot freshness: stale', { exact: false })).toBeVisible();
  await expect(page.getByText('Outside this view:', { exact: false })).toBeVisible();
  for (const layout of ['Orbit','Layers','Matrix']) {
    await page.getByLabel('Graph layout').selectOption(layout);
    await expect(page.getByRole('button', { name:'Zoom in', exact:true })).toBeVisible();
    await expect(page.locator('canvas[aria-label^="Graph of 2 nodes"]')).toBeVisible();
  }
  await page.getByLabel('Filter by name, key, or type').fill('release.py');
  await page.getByRole('button', { name: 'Release plan File' }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Release plan' })).toBeFocused();
  await page.getByRole('button', { name: 'Publish notes Defines' }).click();
  await expect(page.getByRole('heading', { name: 'Incoming relationships (1)' })).toBeVisible();
  const scoped = page.waitForRequest((request) => new URL(request.url()).searchParams.get('node') === '2');
  await page.getByRole('button', { name: 'Focus view on this node' }).click();
  expect(new URL((await scoped).url()).searchParams.get('depth')).toBe('1');
  await expect(page.getByRole('button', { name: 'Clear node scope' })).toBeVisible();
});

test('rail to project to goal, with provenance in the inspector', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Fixture project' }).click();
  await expect(page).toHaveURL(/\/p\/fixture$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Fixture project' })).toBeFocused();
  await page.getByRole('link', { name: LINKED }).click();
  await expect(page.getByRole('heading', { level: 1, name: LINKED })).toBeVisible();
  await page.getByRole('navigation', { name: 'Goal views' }).getByRole('link', { name: 'Plan' }).click();
  await expect(page).toHaveURL(/\/g\/intent-e2e\/plan$/);
  await expect(page.getByText('Render the shell', { exact: true })).toBeVisible();
  await expect(page.getByRole('list', { name: 'Current work' }).getByText('Queued')).toBeVisible();

  const opener = page.getByRole('button', { name: 'Provenance' });
  await opener.click();
  const inspector = page.getByRole('complementary', { name: 'Provenance' });
  await expect(inspector.getByText('intent-e2e', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(inspector).toBeHidden();
  await expect(opener).toBeFocused();
});

test('unlinked goals are collapsed and their encoded IDs deep-link', async ({ page }) => {
  await settle(page, '/p/fixture');
  await expect(page.getByRole('link', { name: STANDALONE })).toBeHidden();
  await page.getByText('Not linked to this project').click();
  const link = page.getByRole('link', { name: STANDALONE });
  await expect(link).toHaveAttribute('href', '/p/fixture/g/intent-e2e%3Astandalone%2Ev2');
  await link.click();
  await expect(page.getByRole('heading', { level: 1, name: STANDALONE })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { level: 1, name: STANDALONE })).toBeVisible();
  await expect(page.getByText('Not linked to this project')).toBeVisible();
});

test('palette finds projects and loaded goals; "/" opens it outside inputs', async ({ page }) => {
  await settle(page, '/p/fixture');
  await page.locator('main h1').click();
  await page.keyboard.press('/');
  const input = page.getByRole('combobox', { name: 'Search commands' });
  await expect(input).toBeFocused();
  await input.fill('release status');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/p\/fixture\/g\/intent-e2e$/);
  await expect(page.getByRole('heading', { level: 1, name: LINKED })).toBeFocused();
});

test('palette closes on Escape and returns focus', async ({ page }) => {
  await page.goto('/');
  const opener = page.getByRole('button', { name: /Commands/ });
  await opener.click();
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeHidden();
  await expect(opener).toBeFocused();
});

test('the home goal composer is labelled and in view on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await page.goto('/');
  const form = page.getByRole('main').getByRole('form', { name: 'Composer' });
  await expect(form.getByText('Describe a goal for Ozagia', { exact: true })).toBeInViewport({ ratio: 1 });
  await expect(form.getByRole('textbox')).toBeInViewport({ ratio: 1 });
  const review = form.getByRole('button', { name: 'Review goal' });
  await expect(review).toBeInViewport({ ratio: 1 });
  await expect(review).toBeDisabled();
  await form.getByRole('textbox').fill('Plan the documentation release');
  await review.click();
  await expect(page.getByRole('dialog', { name: 'Save as a goal' })).toBeVisible();
});

test('composer: "/" opens commands; Enter reviews and saves a goal to the journal', async ({ page }) => {
  await settle(page, '/p/fixture');
  const composer = page.getByRole('textbox', { name: 'Describe a goal for Ozagia' });
  await composer.focus();
  await page.keyboard.press('/');
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  await page.keyboard.press('Escape');

  const outcome = `Ship the site shell ${Date.now()}`;
  await composer.fill(outcome);
  await composer.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Save as a goal' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText('Two records are added to the outcomes journal of')).toBeVisible();
  await expect(dialog.getByLabel('Project')).toHaveValue('fixture');
  await expect(new AxeBuilder({ page }).include('dialog').analyze().then((r) => r.violations.length)).resolves.toBe(0);

  await dialog.getByLabel(/Success criteria/).fill('The shell renders\nThe shell renders');
  await expect(dialog.getByRole('button', { name: 'Save goal' })).toBeDisabled();
  await expect(dialog.getByText('Each success criterion must be different.')).toBeVisible();
  await dialog.getByLabel(/Success criteria/).fill('The shell renders');
  await dialog.getByRole('button', { name: 'Save goal' }).click();

  await expect(page.getByRole('heading', { level: 1, name: outcome })).toBeVisible();
  await expect(composer).toHaveValue('');
  await page.getByRole('link', { name: 'Fixture project' }).first().click();
  await expect(page.getByRole('link', { name: outcome })).toBeVisible();
});

test('keyboard: skip link reaches main content', async ({ page }) => {
  await page.goto('/');
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to content' });
  await expect(skip).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main')).toBeFocused();
});

test('place: scroll position survives navigation and back', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 500 });
  await settle(page, '/system/components');
  await page.evaluate(() => scrollTo({ top: 400 }));
  await page.waitForTimeout(100);
  await page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: 'Projects' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Projects' })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading', { level: 1, name: 'Components' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => Math.round(scrollY))).toBeGreaterThan(300);
});

test('Settings is visible on a phone and appearance choices persist', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await page.goto('/');
  const settings = page.getByRole('banner').getByRole('link', { name: 'Settings' });
  await expect(settings).toBeInViewport({ ratio: 1 });
  await settings.click();
  await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeFocused();
  await page.getByLabel('Theme').selectOption('light');
  await page.getByLabel('Spacing').selectOption('compact');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('html')).toHaveAttribute('data-density', 'compact');
  await expect(page.getByLabel('Spacing')).toHaveValue('compact');
});

test('narrow screens move the rail into a menu sheet', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Menu' }).click();
  const sheet = page.getByRole('dialog', { name: 'Site menu' });
  await expect(sheet).toBeVisible();
  await sheet.getByRole('link', { name: 'System' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'System' })).toBeVisible();
  await expect(sheet).toBeHidden();
});

test('a retired console bookmark opens System', async ({ page }) => {
  await page.goto('/classic');
  await expect(page).toHaveURL('/system');
  await expect(page.getByRole('heading', { level: 1, name: 'System' })).toBeVisible();
});

test('project goal search filters the loaded journal, including unlinked goals', async ({ page }) => {
  await settle(page, '/p/fixture');
  await page.getByLabel('Find a goal').fill('standalone idea');
  await expect(page.getByText('No linked goals match these filters.')).toBeVisible();
  await page.locator('summary').filter({ hasText: 'Not linked to this project' }).click();
  await expect(page.getByRole('link', { name: STANDALONE })).toBeVisible();
});

test('System shows orphaned files from the created-file ledger', async ({ page }) => {
  await page.route('**/api/status', (route) => route.fulfill({ json: {
    ok: true, root: '/workspace', checked_at: '2026-12-14T15:00:00Z', errors: [], degraded: [], files: { state: 'ok' },
  } }));
  await page.route('**/api/files?*', (route) => route.fulfill({ json: {
    ledger: { present: true, path: '/workspace/files.jsonl' }, records: [], counts: { records_limit: 50, orphans: 1, orphans_shown: 1 },
    orphans: [{ path: 'old-report.md', classification: 'artifact', status: 'active', reason: 'No associated session' }],
  } }));
  await page.goto('/system');
  await page.getByText('Inspect health checks', { exact: true }).click();
  await page.getByText('File ledger · ok', { exact: true }).click();
  await page.getByText('Inspect created files', { exact: true }).click();
  await page.getByRole('button', { name: 'Read file ledger' }).click();
  await expect(page.getByText('old-report.md', { exact: true })).toBeVisible();
});

for (const width of [320, 768, 1440, 1920]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ['/', '/p/fixture', '/p/fixture/g/intent-e2e', '/system', '/system/components']) {
      await settle(page, path);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, path).toBeLessThanOrEqual(0);
    }
  });
}

const FAILED = 'failed:intent-e2e-failing:work-e2e-fail:attempt-e2e-fail';

test.describe('Needs you', () => {
  test.beforeEach(async ({ page, baseURL }) => {
    // Each test starts with the failed item presented, whatever ran before.
    const response = await page.request.post('/api/attention/snooze', {
      data: { occurrences: [FAILED], until: null },
      headers: { Origin: baseURL as string },
    });
    expect(response.status()).toBe(201);
  });

  test('lists failed work with one primary action, the running strip and the count', async ({ page }) => {
    await page.goto('/');
    const list = page.getByRole('list', { name: 'Items that need you, most urgent first' });
    await expect(list.getByText('Fix the flaky build', { exact: true })).toBeVisible();
    await expect(list.getByText('Failed: Stabilise the test run')).toBeVisible();
    await expect(page.getByRole('heading', { name: /Running/ })).toBeVisible();
    await expect(page.getByText('Crawl the docs')).toBeVisible();
    await expect(page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: /^Needs you\s*,\s*1 item$/ })).toBeVisible();
    await expect(page).toHaveTitle('(1) ozAGIa');
    await list.getByRole('link', { name: /^Review\s*:\s*Fix the flaky build$/ }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'Fix the flaky build' })).toBeVisible();
  });

  test('snoozing defers an item without resolving it, and Show now brings it back', async ({ page }) => {
    await page.goto('/');
    const list = page.getByRole('list', { name: 'Items that need you, most urgent first' });
    await page.locator('summary', { hasText: 'Later' }).first().click();
    await page.getByRole('button', { name: 'Snooze 1 hour' }).click();
    await expect(page.getByRole('heading', { name: 'Nothing needs you' })).toBeVisible();
    await expect(list).toBeHidden();
    await expect(page).toHaveTitle('ozAGIa');
    await page.getByText(/^Snoozed \(/).click();
    await expect(page.getByText(/snoozed until/)).toBeVisible();
    // The journal still reports the failure on the goal page.
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Nothing needs you' })).toBeVisible();
    await page.getByText(/^Snoozed \(/).click();
    await page.getByRole('button', { name: /^Show now\s*:\s*Fix the flaky build$/ }).click();
    await expect(page.getByRole('list', { name: 'Items that need you, most urgent first' })).toBeVisible();
    await expect(page).toHaveTitle('(1) ozAGIa');
  });

  test('the item menu is reachable and operable by keyboard', async ({ page }) => {
    await page.goto('/');
    const later = page.locator('summary', { hasText: 'Later' }).first();
    await later.focus();
    await page.keyboard.press('Enter');
    const snooze = page.getByRole('button', { name: 'Snooze 1 hour' });
    await expect(snooze).toBeVisible();
    await page.keyboard.press('Tab');
    await expect(snooze).toBeFocused();
  });
});

test.describe('Goal operations', () => {
  async function plan(page: Page, intent: string) {
    await settle(page, `/p/fixture/g/${intent}/plan`);
  }

  async function confirmIn(page: Page, dialogName: string | RegExp, button: string | RegExp) {
    const dialog = page.getByRole('dialog', { name: dialogName });
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByRole('heading', { name: 'What will be recorded' })).toBeVisible();
    await dialog.getByRole('button', { name: button }).click();
    await expect(dialog).toBeHidden();
  }

  test('add work, start it by hand, then finish it as failed', async ({ page }) => {
    await plan(page, 'intent-e2e');
    const title = `Write the docs ${Date.now()}`;
    await page.getByRole('button', { name: 'Add work' }).click();
    const dialog = page.getByRole('dialog', { name: 'Add work' });
    await expect(dialog.getByRole('button', { name: 'Review' })).toBeDisabled();
    await dialog.getByLabel('Title').fill(title);
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText(title).last()).toBeVisible();
    await expect(dialog.getByText('Fixture project outcomes journal')).toBeVisible();
    await dialog.getByRole('button', { name: 'Add work' }).click();
    await expect(dialog).toBeHidden();
    const list = page.getByRole('list', { name: 'Current work' });
    await expect(list.getByText(title, { exact: true })).toBeVisible();

    await list.getByRole('button', { name: new RegExp(`^Start\\s*:\\s*${title}$`) }).click();
    await confirmIn(page, 'Start work', 'Record start');
    await expect(list.getByRole('button', { name: new RegExp(`^Finish\\s*:\\s*${title}$`) })).toBeVisible();

    await list.getByRole('button', { name: new RegExp(`^Finish\\s*:\\s*${title}$`) }).click();
    const finish = page.getByRole('dialog', { name: 'Finish the attempt' });
    await expect(finish.getByText('Add a short note on how it ended.')).toBeVisible();
    await finish.getByLabel('Note').fill('The build broke');
    // Success needs evidence; a failure does not.
    await expect(finish.getByText(/at least one of the evidence references/)).toBeVisible();
    await finish.getByLabel('Outcome').selectOption('failed');
    await confirmIn(page, 'Finish the attempt', 'Record failed');
    await expect(page.getByRole('navigation', { name: 'Site' }).getByRole('link', { name: /^Needs you\s*,\s*2 items$/ })).toBeVisible();
  });

  test('revising the goal shows which work goes stale', async ({ page }) => {
    await plan(page, 'intent-e2e-running');
    await page.getByText('Goal actions').click();
    await page.getByRole('button', { name: 'Revise goal' }).click();
    const dialog = page.getByRole('dialog', { name: 'Revise goal' });
    await expect(dialog.getByText('Change the outcome or the criteria to revise the goal.')).toBeVisible();
    await dialog.getByLabel('Outcome').fill('Index the documentation and the API');
    await dialog.getByLabel('Why is it changing?').fill('The API reference was missing');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText('Crawl the docs')).toBeVisible();
    await dialog.getByRole('button', { name: 'Record revision 2' }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('heading', { level: 1, name: 'Index the documentation and the API' })).toBeVisible();
    await page.getByText(/^Earlier revisions/).click();
    await expect(page.getByText('Crawl the docs')).toBeVisible();
  });

  async function reviewRevision(page: Page, baseURL: string, scenario: string) {
    const intentId = `intent-e2e-${scenario}-${Date.now()}`;
    const response = await page.request.post('/api/intent/create', {
      headers: { Origin: baseURL },
      data: {
        project_id: 'fixture', intent_id: intentId, requested_outcome: 'Original outcome', criteria: [],
        submit_key: `${intentId}-submit`, link_key: `${intentId}-link`,
      },
    });
    expect(response.status()).toBe(201);
    await settle(page, `/p/fixture/g/${intentId}`);
    const opener = page.getByText('Goal actions', { exact: true });
    await opener.press('Enter');
    await page.getByRole('button', { name: 'Revise goal' }).press('Enter');
    const dialog = page.getByRole('dialog', { name: 'Revise goal' });
    await dialog.getByLabel('Outcome').fill('Outcome entered in the browser');
    await dialog.getByLabel('Why is it changing?').fill('Browser recovery rehearsal');
    await dialog.getByRole('button', { name: 'Review' }).press('Enter');
    await expect(dialog.getByRole('heading', { name: 'What will be recorded' })).toBeVisible();
    return { dialog, intentId, opener };
  }

  test('a stale goal revision is refused and can be refreshed with the keyboard', async ({ page, baseURL }) => {
    const { dialog, intentId, opener } = await reviewRevision(page, baseURL!, 'stale');
    const response = await page.request.post('/api/intent/revise', {
      headers: { Origin: baseURL! },
      data: {
        project_id: 'fixture', intent_id: intentId, expected_revision: 1, criteria: [],
        requested_outcome: 'Outcome recorded elsewhere', reason: 'Another operator revised it',
        idempotency_key: `${intentId}-concurrent`,
      },
    });
    expect(response.status()).toBe(201);

    const refused = page.waitForResponse((res) => res.url().endsWith('/api/intent/revise'));
    await dialog.getByRole('button', { name: 'Record revision 2' }).press('Enter');
    expect((await refused).status()).toBe(409);
    await expect(dialog.getByRole('alert')).toContainText('Nothing was recorded');
    const refresh = dialog.getByRole('button', { name: 'Close and refresh goal' });
    await expect(refresh).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('heading', { name: 'Outcome recorded elsewhere' })).toBeVisible();
    await expect(page.getByText('Revision 2', { exact: true })).toBeVisible();
    await expect(opener).toBeFocused();
  });

  test('retrying a revision after losing its reply records it only once', async ({ page, baseURL }) => {
    const { dialog, opener } = await reviewRevision(page, baseURL!, 'reconnect');
    let firstRecord: string | undefined;
    await page.route('**/api/intent/revise', async (route) => {
      const response = await route.fetch();
      expect(response.status()).toBe(201);
      const result = await response.json();
      expect(result.duplicate).toBe(false);
      expect(typeof result.record_id).toBe('string');
      firstRecord = result.record_id;
      await route.abort('connectionreset');
    }, { times: 1 });
    const confirm = dialog.getByRole('button', { name: 'Record revision 2' });
    await confirm.press('Enter');
    await expect(dialog.getByRole('alert')).toContainText('Could not confirm whether this was recorded');
    await expect(confirm).toBeFocused();

    const retried = page.waitForResponse((res) => res.url().endsWith('/api/intent/revise'));
    await page.keyboard.press('Enter');
    expect(await (await retried).json()).toMatchObject({ duplicate: true, revision: 2, record_id: firstRecord });
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('heading', { name: 'Outcome entered in the browser' })).toBeVisible();
    await expect(page.getByText('Revision 2', { exact: true })).toBeVisible();
    await expect(opener).toBeFocused();
  });

  test('evidence needs the terminal and records nothing without it', async ({ page }) => {
    await settle(page, '/p/fixture/g/intent-e2e');
    await page.getByText('Goal actions').click();
    await page.getByRole('button', { name: 'Record evidence' }).click();
    const dialog = page.getByRole('dialog', { name: 'Record evidence' });
    await dialog.getByLabel('Source').fill('ci');
    await dialog.getByLabel(/^References/).fill('build-123');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText(/Terminal confirmation/)).toBeVisible();
    await dialog.getByRole('button', { name: 'Send for terminal confirmation' }).click();
    await expect(dialog.getByText('Nothing was recorded')).toBeVisible();
    await expect(dialog.getByText(/interactive terminal/)).toBeVisible();
  });

  test('an unlinked goal can be linked to the project', async ({ page }) => {
    await settle(page, '/p/fixture/g/intent-e2e-loose');
    await expect(page.getByText('Not linked to this project')).toBeVisible();
    await page.getByRole('button', { name: 'Link to Fixture project' }).click();
    await confirmIn(page, 'Link to this project', 'Record link');
    await expect(page.getByText('Not linked to this project')).toBeHidden();
    await expect(page.getByText('Goal actions')).toBeVisible();
  });

  test('history lists journal records and opens one in the inspector', async ({ page }) => {
    await settle(page, '/p/fixture/g/intent-e2e/history');
    const first = page.getByRole('button', { name: /Intent submitted/ });
    await first.click();
    const inspector = page.getByRole('complementary', { name: 'Journal record' });
    await expect(inspector.getByText('intent.submitted')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(first).toBeFocused();
  });

  test('a project can be added, edited and archived, and archived projects restored', async ({ page }) => {
    await settle(page, '/projects');
    await page.getByRole('button', { name: 'Add a project' }).click();
    const dialog = page.getByRole('dialog', { name: 'Add a project' });
    await dialog.getByLabel('Project ID').fill('extra');
    await dialog.getByLabel('Name').fill('Extra project');
    await dialog.getByLabel('Repository path').fill('extra-repo');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await dialog.getByRole('button', { name: 'Add project' }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('main').getByRole('link', { name: 'Extra project' })).toBeVisible();

    await page.getByRole('main').getByRole('link', { name: 'Extra project' }).click();
    await page.getByRole('button', { name: 'Archive' }).click();
    await confirmIn(page, 'Archive Extra project', 'Archive project');
    await expect(page).toHaveURL(/\/projects$/);
    await expect(page.getByRole('main').getByRole('link', { name: 'Extra project' })).toBeHidden();
    await page.getByText(/^Archived/).click();
    await page.getByRole('button', { name: /^Restore\s*:\s*Extra project$/ }).click();
    await confirmIn(page, 'Restore Extra project', 'Restore project');
    await expect(page.getByRole('main').getByRole('link', { name: 'Extra project' })).toBeVisible();
  });
});
