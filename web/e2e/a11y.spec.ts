import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';

// The accessibility matrix (R7). Each project in playwright.config.ts starts its
// own fixture server and runs the tests whose title carries its tag:
//   @token    serve_fixture.py: token mode, goals, the palette, operation dialogs
//   @run      serve_run_fixture.py: token mode with a fake agent service
//   @research serve_research_fixture.py: token mode with investigations
//   @signed   serve_oidc_fixture.py: signed in as viewer, owner and approver
//   @approver serve_signed_run_fixture.py --runs-preset team --role approver: run start and request decisions
//   @noaccess serve_oidc_fixture.py --no-grants: signed in with no project access
// Every state is checked in both themes, dark (the default) and light. Dialogs
// are opened and then closed without recording anything.

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa', 'best-practice'];
const PORT = Number(process.env.OZAGIA_E2E_PORT ?? 18780);
const TOKEN_FIXTURE = 'e2e-fixture-token';
const TOKEN_RUN = 'e2e-run-token';
const THEMES = ['dark', 'light'] as const;
const TOKEN_PARAM = 'token';

type Theme = (typeof THEMES)[number];
type Group = 'token' | 'run' | 'research' | 'signed' | 'approver' | 'noaccess';

interface State {
  name: string;
  path: string;
  /** Opens a dialog, menu or inspector, or types into a form, before the check. */
  prepare?: (page: Page) => Promise<void>;
  /** Narrow-viewport state (the rail becomes the menu sheet). */
  narrow?: boolean;
  /** Served by the server without the site's stylesheet or theme script, so no theme attribute applies. */
  unthemed?: boolean;
}

const ORIGIN: Record<Group, string> = {
  token: `http://127.0.0.1:${PORT + 6}`,
  run: `http://127.0.0.1:${PORT + 7}`,
  research: `http://127.0.0.1:${PORT + 8}`,
  signed: `http://127.0.0.1:${PORT + 9}`,
  approver: `http://127.0.0.1:${PORT + 11}`,
  noaccess: `http://127.0.0.1:${PORT + 10}`,
};

/** Fail on any page error or CSP violation: the site runs under its strict policy. */
function watchForErrors(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    const text = message.text();
    // A run that does not exist answers its event stream with 404. The browser logs that before the page
    // falls back to polling and shows "No such run", so the log line is expected and nothing else is excused.
    if (/establish a connection/.test(text) && /\/api\/runs\/events\?id=[0-9a-f]{32}/.test(text)) return;
    if (message.type() === 'error' || /Content[- ]Security[- ]Policy|CSP/i.test(text)) {
      problems.push(`console: ${text}`);
    }
  });
  return problems;
}

async function setTheme(page: Page, theme: Theme) {
  await page.addInitScript((value) => localStorage.setItem('ozagia.theme', value), theme);
}

/** Open a page on a group's fixture. Token groups set the auth cookie from the URL, as a person would. */
async function open(page: Page, group: Group, path: string) {
  const token = group === 'token' || group === 'research' ? TOKEN_FIXTURE : group === 'run' ? TOKEN_RUN : null;
  const separator = path.includes('?') ? '&' : '?';
  await page.goto(`${ORIGIN[group]}${path}${token ? `${separator}${TOKEN_PARAM}=${token}` : ''}`);
}

/** Pages wait for their h1 and for data to load before checks run. */
async function settle(page: Page) {
  await expect(page.locator('main h1, h1').first()).toBeVisible({ timeout: 10_000 });
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 10_000 });
}

async function axeProblems(page: Page, include?: string): Promise<string[]> {
  let builder = new AxeBuilder({ page }).withTags(AXE_TAGS);
  if (include) builder = builder.include(include);
  const results = await builder.analyze();
  return results.violations.map((v) => `${v.id} (${v.impact ?? 'no impact'}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

async function openDialog(page: Page, name: string | RegExp): Promise<Locator> {
  const dialog = page.getByRole('dialog', { name });
  await expect(dialog).toBeVisible();
  return dialog;
}

async function startRun(page: Page, text: string) {
  await page.goto(`${ORIGIN.run}/runs?${TOKEN_PARAM}=${TOKEN_RUN}`);
  await expect(page.getByRole('heading', { level: 1, name: 'Runs' })).toBeVisible();
  await page.getByLabel('What should the agent do?').fill(text);
  await page.getByRole('button', { name: 'Start run' }).click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{32}$/);
  await expect(page.locator('header .chip', { hasText: 'Finished' })).toBeVisible({ timeout: 15_000 });
}

const TOKEN_STATES: State[] = [
  { name: 'Needs you', path: '/' },
  { name: 'Needs you, Later menu open', path: '/', prepare: async (page) => { await page.locator('summary', { hasText: 'Later' }).first().click(); } },
  { name: 'Projects', path: '/projects' },
  { name: 'Project', path: '/p/fixture' },
  { name: 'Project, Edit project dialog', path: '/p/fixture', prepare: async (page) => {
    await page.getByRole('button', { name: 'Edit project' }).click();
    await openDialog(page, /Edit / );
  } },
  { name: 'Project, Archive dialog', path: '/p/fixture', prepare: async (page) => {
    await page.getByRole('button', { name: 'Archive', exact: true }).click();
    await openDialog(page, /Archive /);
  } },
  { name: 'Projects, Add a project dialog', path: '/projects', prepare: async (page) => {
    await page.getByRole('button', { name: 'Add a project' }).click();
    await openDialog(page, 'Add a project');
  } },
  { name: 'Goal Overview', path: '/p/fixture/g/intent-e2e' },
  { name: 'Goal Plan', path: '/p/fixture/g/intent-e2e-running/plan' },
  { name: 'Goal Plan, no work yet', path: '/p/fixture/g/intent-e2e-loose/plan' },
  { name: 'Goal History', path: '/p/fixture/g/intent-e2e/history' },
  { name: 'Goal Investigate, none linked', path: '/p/fixture/g/intent-e2e/investigate' },
  { name: 'Goal History, journal record inspector', path: '/p/fixture/g/intent-e2e/history', prepare: async (page) => {
    await page.getByRole('button', { name: /Intent submitted/ }).first().click();
    await expect(page.getByRole('complementary', { name: 'Journal record' })).toBeVisible();
  } },
  { name: 'Plan, provenance inspector', path: '/p/fixture/g/intent-e2e/plan', prepare: async (page) => {
    await page.getByRole('button', { name: 'Provenance' }).click();
    await expect(page.getByRole('complementary', { name: 'Provenance' })).toBeVisible();
  } },
  { name: 'Goal Overview, Goal actions open', path: '/p/fixture/g/intent-e2e', prepare: async (page) => {
    await page.getByText('Goal actions').click();
  } },
  { name: 'Record evidence dialog', path: '/p/fixture/g/intent-e2e', prepare: async (page) => {
    await page.getByText('Goal actions').click();
    await page.getByRole('button', { name: 'Record evidence' }).click();
    await openDialog(page, 'Record evidence');
  } },
  { name: 'Revise goal dialog', path: '/p/fixture/g/intent-e2e-running', prepare: async (page) => {
    await page.getByText('Goal actions').click();
    await page.getByRole('button', { name: 'Revise goal' }).click();
    await openDialog(page, 'Revise goal');
  } },
  { name: 'Request approval dialog', path: '/p/fixture/g/intent-e2e', prepare: async (page) => {
    await page.locator('summary', { hasText: 'Goal actions' }).click();
    await page.getByRole('button', { name: 'Request approval' }).click();
    await openDialog(page, 'Request approval');
  } },
  { name: 'Add work dialog', path: '/p/fixture/g/intent-e2e-running/plan', prepare: async (page) => {
    await page.getByRole('button', { name: 'Add work' }).click();
    await openDialog(page, 'Add work');
  } },
  { name: 'Add work, review step', path: '/p/fixture/g/intent-e2e-running/plan', prepare: async (page) => {
    await page.getByRole('button', { name: 'Add work' }).click();
    const dialog = await openDialog(page, 'Add work');
    await dialog.getByLabel('Title').fill('Write the docs');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByRole('button', { name: 'Add work' })).toBeVisible();
  } },
  { name: 'Start work dialog', path: '/p/fixture/g/intent-e2e/plan', prepare: async (page) => {
    await page.getByRole('button', { name: /^Start\s*:/ }).first().click();
    await openDialog(page, 'Start work');
  } },
  { name: 'Finish the attempt dialog', path: '/p/fixture/g/intent-e2e-running/plan', prepare: async (page) => {
    await page.getByRole('button', { name: /^Finish\s*:/ }).first().click();
    await openDialog(page, 'Finish the attempt');
  } },
  { name: 'Link to this project dialog', path: '/p/fixture/g/intent-e2e-loose', prepare: async (page) => {
    await page.getByRole('button', { name: 'Link to Fixture project' }).click();
    await openDialog(page, 'Link to this project');
  } },
  { name: 'Composer: Save as a goal review', path: '/p/fixture', prepare: async (page) => {
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).fill('Ship the site shell');
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).press('Enter');
    await openDialog(page, 'Save as a goal');
  } },
  { name: 'Composer: duplicate criteria error', path: '/p/fixture', prepare: async (page) => {
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).fill('Ship the site shell');
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).press('Enter');
    const dialog = await openDialog(page, 'Save as a goal');
    await dialog.getByLabel(/Success criteria/).fill('The shell renders\nThe shell renders');
    await expect(dialog.getByText('Each success criterion must be different.')).toBeVisible();
  } },
  { name: 'Command palette', path: '/p/fixture/g/intent-e2e', prepare: async (page) => {
    await page.locator('main h1').click();
    await page.keyboard.press('Control+k');
    await openDialog(page, 'Commands');
  } },
  { name: 'Command palette, no matches', path: '/', prepare: async (page) => {
    await page.keyboard.press('Control+k');
    await openDialog(page, 'Commands');
    await page.getByRole('combobox', { name: 'Search commands' }).fill('zzzz-no-such-command');
    await expect(page.getByText('No matching commands')).toBeVisible();
  } },
  { name: 'Runs without a service', path: '/runs' },
  { name: 'System', path: '/system' },
  { name: 'System components', path: '/system/components' },
  { name: 'Unknown page', path: '/no/such/page' },
  { name: 'Unknown project', path: '/p/nosuch' },
  { name: 'Unknown goal', path: '/p/fixture/g/nosuch' },
];

const NARROW_STATES: State[] = [
  { name: 'Needs you, narrow', path: '/', narrow: true },
  { name: 'Menu sheet open, narrow', path: '/', narrow: true, prepare: async (page) => {
    await page.getByRole('button', { name: 'Menu' }).click();
    await openDialog(page, 'Site menu');
  } },
  { name: 'Goal Plan, narrow', path: '/p/fixture/g/intent-e2e-running/plan', narrow: true },
  { name: 'Command palette, narrow', path: '/', narrow: true, prepare: async (page) => {
    await page.keyboard.press('Control+k');
    await openDialog(page, 'Commands');
  } },
];

const RUN_STATES: State[] = [
  { name: 'Runs, none yet', path: '/runs' },
  { name: 'Run not found', path: `/runs/${'a'.repeat(32)}` },
];

const RESEARCH_VIEWS = ['library', 'fetch', 'screening', 'evidence', 'consensus', 'citation'];
const RESEARCH_STATES: State[] = [
  { name: 'Research', path: '/research' },
  { name: 'Research, no match', path: '/research', prepare: async (page) => {
    await page.getByRole('searchbox', { name: 'Search investigations' }).fill('zebra');
    await expect(page.getByText('No investigation matches “zebra”.')).toBeVisible();
  } },
  ...RESEARCH_VIEWS.map((view): State => ({ name: `Investigation ${view}`, path: `/r/fixture/research-x/${view}` })),
  { name: 'Standalone investigation', path: '/r/fixture/research-solo/library' },
  { name: 'Unknown investigation', path: '/r/fixture/research-nosuch/library' },
  { name: 'Research record inspector', path: '/r/fixture/research-x/evidence', prepare: async (page) => {
    await page.getByRole('button', { name: 'claim-0001' }).first().click();
    await expect(page.getByRole('complementary', { name: 'Research record' })).toBeVisible();
  } },
  { name: 'Goal Investigate, link dialog', path: '/p/fixture/g/intent-r6/investigate', prepare: async (page) => {
    await page.getByRole('button', { name: 'Link investigation' }).click();
    await openDialog(page, 'Link an investigation');
  } },
];

const SIGNED_STATES: State[] = [
  { name: 'Needs you, signed in', path: '/' },
  { name: 'Projects, signed in', path: '/projects' },
  { name: 'Project with gate assurance', path: '/p/working' },
  { name: 'Gate policy editor', path: '/p/working', prepare: async (page) => {
    await page.getByRole('button', { name: 'Change gate policy' }).click();
    await openDialog(page, 'Change gate policy');
  } },
  { name: 'Gate policy editor, reviewed change', path: '/p/working', prepare: async (page) => {
    await page.getByRole('button', { name: 'Change gate policy' }).click();
    const dialog = await openDialog(page, 'Change gate policy');
    await dialog.getByRole('radio', { name: /A team with approval/ }).check();
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText('What will be recorded')).toBeVisible();
  } },
  { name: 'Goal Overview, owner', path: '/p/working/g/goal-working' },
  { name: 'Goal Plan, owner', path: '/p/working/g/goal-working/plan' },
  { name: 'Add work, owner', path: '/p/working/g/goal-working/plan', prepare: async (page) => {
    await page.getByRole('button', { name: 'Add work' }).click();
    await openDialog(page, 'Add work');
  } },
  { name: 'Decision dialog', path: '/p/working/g/goal-deciding', prepare: async (page) => {
    await page.getByRole('button', { name: 'Decide' }).click();
    await openDialog(page, 'Record a decision');
  } },
  { name: 'Decision, reviewed', path: '/p/working/g/goal-deciding', prepare: async (page) => {
    await page.getByRole('button', { name: 'Decide' }).click();
    const dialog = await openDialog(page, 'Record a decision');
    await dialog.getByLabel('Reject').check();
    await dialog.getByLabel('Reason').fill('Not ready to tag');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByRole('button', { name: 'Record decision' })).toBeVisible();
  } },
  { name: 'Physical decision with no security key', path: '/p/working/g/goal-physical', prepare: async (page) => {
    await page.getByRole('button', { name: 'Decide' }).click();
    const dialog = await openDialog(page, 'Record a decision');
    await dialog.getByLabel('Reason').fill('Signed off');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText('Physical approval needs a security key on your account.')).toBeVisible();
  } },
  { name: 'Automatic gate preview', path: '/p/policy/g/goal-auto-pending', prepare: async (page) => {
    await page.getByRole('button', { name: 'Decide' }).click();
    const dialog = await openDialog(page, 'Record a decision');
    await dialog.getByLabel('Approve').check();
    await dialog.getByLabel('Reason').fill('Checked the notes');
    await dialog.getByRole('button', { name: 'Review' }).click();
    await expect(dialog.getByText('Approved automatically when its conditions hold; you may also decide it.')).toBeVisible();
  } },
  { name: 'Plan, viewer', path: '/p/viewing/g/goal-viewing/plan' },
  { name: 'Security keys', path: '/account' },
  { name: 'Sign-in failed page', path: '/auth/callback?state=not-a-state&code=x', unthemed: true },
  { name: 'Composer: Save as a goal, signed in', path: '/p/working', prepare: async (page) => {
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).fill('Write release notes');
    await page.getByRole('textbox', { name: 'Describe a goal for Ozagia' }).press('Enter');
    await openDialog(page, 'Save as a goal');
  } },
  { name: 'Account menu open', path: '/p/working', prepare: async (page) => {
    await page.locator('summary', { hasText: 'E2E User' }).click();
    await expect(page.getByRole('link', { name: 'Security keys' })).toBeVisible();
  } },
];

const APPROVER_STATES: State[] = [
  { name: 'Runs for an approver, with a request to decide', path: '/runs' },
];

const NOACCESS_STATES: State[] = [
  { name: 'No project access yet', path: '/' },
  { name: 'Projects, no access', path: '/projects' },
  { name: 'Project without access', path: '/p/working' },
];

const GROUPS: [Group, State[]][] = [
  ['token', [...TOKEN_STATES, ...NARROW_STATES]],
  ['run', RUN_STATES],
  ['research', RESEARCH_STATES],
  ['signed', SIGNED_STATES],
  ['approver', APPROVER_STATES],
  ['noaccess', NOACCESS_STATES],
];

/** Each matrix test is tagged with its group, so each project runs only its own states. */
for (const [group, states] of GROUPS) {
  for (const theme of THEMES) {
    for (const state of states) {
      test(`@${group} ${state.name} in ${theme}: no accessibility violations`, async ({ page }) => {
        // Narrow states use a phone-width viewport, where the rail is a menu sheet.
        await page.setViewportSize(state.narrow ? { width: 375, height: 800 } : { width: 1280, height: 800 });
        const problems = watchForErrors(page);
        await setTheme(page, theme);
        await open(page, group, state.path);
        await settle(page);
        await state.prepare?.(page);
        if (!state.unthemed) await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
        expect(await axeProblems(page)).toEqual([]);
        expect(problems).toEqual([]);
      });
    }
  }
}

/** Nothing scrolls sideways at 320 CSS px, the narrowest supported width, on any route. */
for (const [group, states] of GROUPS) {
  test(`@${group} no horizontal scrolling at 320px on any route`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await setTheme(page, 'dark');
    const failures: string[] = [];
    for (const state of states) {
      await open(page, group, state.path);
      await settle(page);
      await state.prepare?.(page);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 0) failures.push(`${state.name}: ${overflow}px`);
    }
    expect(failures).toEqual([]);
  });
}

// ---------------------------------------------------------------------------
// Keyboard and focus. Scripted with real key presses in Firefox.
// ---------------------------------------------------------------------------

/** Controls a keyboard user can reach. Tab order follows the DOM, so every one should appear once per cycle. */
const CONTROL =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

/** Mark each visible control with an index, so the Tab sequence can be matched against the list. */
async function markControls(page: Page): Promise<number> {
  return page.evaluate((selector) => {
    document.querySelectorAll('[data-a11y-id]').forEach((el) => el.removeAttribute('data-a11y-id'));
    let count = 0;
    document.querySelectorAll<HTMLElement>(selector).forEach((el) => {
      // checkVisibility also hides the content of a closed disclosure, which layout rectangles do not.
      const visible = el.checkVisibility({ checkVisibilityCSS: true, contentVisibilityAuto: true });
      // tabindex -1 is deliberate: an inactive tab is reached with the arrow keys, not Tab.
      if (!visible || el.closest('[inert]') || el.getAttribute('tabindex') === '-1') return;
      el.setAttribute('data-a11y-id', String(count++));
    });
    return count;
  }, CONTROL);
}

interface Stop {
  id: string | null;
  ring: boolean;
  tag: string;
}

/** Press Tab from the top of the document and record where focus lands, and whether it shows a ring. */
async function tabThrough(page: Page, presses: number): Promise<Stop[]> {
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  const stops: Stop[] = [];
  for (let i = 0; i < presses; i++) {
    await page.keyboard.press('Tab');
    stops.push(
      await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return { id: null, ring: false, tag: 'body' };
        const style = getComputedStyle(el);
        const ring = style.boxShadow !== 'none' || (style.outlineStyle !== 'none' && style.outlineWidth !== '0px');
        return { id: el.getAttribute('data-a11y-id'), ring, tag: el.tagName.toLowerCase() };
      }),
    );
  }
  return stops;
}

function expectReachableWithRing(stops: Stop[], controls: number) {
  const reached = new Set(stops.map((s) => s.id).filter((id): id is string => id !== null));
  const unreached = Array.from({ length: controls }, (_, i) => String(i)).filter((id) => !reached.has(id));
  expect(unreached, 'controls Tab never reached').toEqual([]);
  const unringed = stops.filter((s) => s.id !== null && !s.ring).map((s) => s.tag);
  expect(unringed, 'focused controls with no visible focus indicator').toEqual([]);
  // No keyboard trap. The last control in the document is the one place focus may stay: headless Firefox
  // has no browser chrome after it, so further Tab presses leave focus where it is. Anywhere else, a repeat is a trap.
  const last = String(controls - 1);
  const sticky = stops.findIndex((s, i) => i > 0 && s.id !== null && s.id === stops[i - 1].id && s.id !== last);
  expect(sticky, `focus stuck on one control: ${JSON.stringify(stops.map((x) => `${x.tag}#${x.id}`))}`).toBe(-1);
}

/** Focus the opener with the keyboard and press Enter, as a keyboard user would. */
async function activateWithKeyboard(page: Page, opener: Locator) {
  await opener.focus();
  await page.keyboard.press('Enter');
}

test('@token keyboard: Tab reaches every control on Needs you, Project and a Plan lens, each with a focus ring', async ({ page }) => {
  for (const path of ['/', '/p/fixture', '/p/fixture/g/intent-e2e-running/plan']) {
    await open(page, 'token', path);
    await settle(page);
    const controls = await markControls(page);
    expect(controls, `${path} has controls`).toBeGreaterThan(3);
    expectReachableWithRing(await tabThrough(page, controls + 3), controls);
  }
});

test('@run keyboard: Tab reaches every control on a finished run, with a focus ring and no trap', async ({ page }) => {
  await startRun(page, 'Check the keyboard path of the run page');
  await settle(page);
  // Sequential focus starts from where focus last was, and the form above was filled in. A reload starts Tab from the top.
  await page.reload();
  await settle(page);
  const controls = await markControls(page);
  expectReachableWithRing(await tabThrough(page, controls + 3), controls);
});

test('@research keyboard: Tab reaches every control on an investigation view, with a focus ring and no trap', async ({ page }) => {
  await open(page, 'research', '/r/fixture/research-x/evidence');
  await settle(page);
  const controls = await markControls(page);
  expectReachableWithRing(await tabThrough(page, controls + 3), controls);
});

test('@signed keyboard: Tab reaches every control on a goal with an open decision, with a focus ring and no trap', async ({ page }) => {
  await open(page, 'signed', '/p/working/g/goal-deciding');
  await settle(page);
  const controls = await markControls(page);
  expectReachableWithRing(await tabThrough(page, controls + 3), controls);
});

test('@token keyboard: the skip link is first, shows when focused, and moves focus into the page', async ({ page }) => {
  await open(page, 'token', '/');
  await settle(page);
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to content' });
  await expect(skip).toBeFocused();
  const box = await skip.boundingBox();
  expect(box && box.y >= 0, 'skip link is on screen when focused').toBe(true);
  await page.keyboard.press('Enter');
  await expect(page.locator('#main')).toBeFocused();
  await page.keyboard.press('Tab');
  expect(await page.evaluate(() => !!document.activeElement?.closest('#main'))).toBe(true);
});

/** Operation dialogs: focus moves in, Tab stays inside, Escape closes, and focus returns to the opener. */
const DIALOGS: {
  name: string;
  path: string;
  before?: (page: Page) => Promise<void>;
  opener: (page: Page) => Locator;
  dialog: string | RegExp;
  /** Where focus must return, when that is not the opener itself. Goal actions hides its items once one is chosen. */
  returnTo?: (page: Page) => Locator;
}[] = [
  { name: 'Add work', path: '/p/fixture/g/intent-e2e-running/plan', opener: (p) => p.getByRole('button', { name: 'Add work' }), dialog: 'Add work' },
  {
    name: 'Record evidence',
    path: '/p/fixture/g/intent-e2e',
    before: async (p) => p.locator('summary', { hasText: 'Goal actions' }).focus().then(() => p.keyboard.press('Enter')),
    opener: (p) => p.getByRole('button', { name: 'Record evidence' }),
    dialog: 'Record evidence',
    returnTo: (p) => p.locator('summary', { hasText: 'Goal actions' }),
  },
  {
    name: 'Revise goal',
    path: '/p/fixture/g/intent-e2e-running',
    before: async (p) => p.locator('summary', { hasText: 'Goal actions' }).focus().then(() => p.keyboard.press('Enter')),
    opener: (p) => p.getByRole('button', { name: 'Revise goal' }),
    dialog: 'Revise goal',
    returnTo: (p) => p.locator('summary', { hasText: 'Goal actions' }),
  },
  { name: 'Start work', path: '/p/fixture/g/intent-e2e/plan', opener: (p) => p.getByRole('button', { name: /^Start\s*:/ }).first(), dialog: 'Start work' },
  { name: 'Link to this project', path: '/p/fixture/g/intent-e2e-loose', opener: (p) => p.getByRole('button', { name: 'Link to Fixture project' }), dialog: 'Link to this project' },
  { name: 'Edit project', path: '/p/fixture', opener: (p) => p.getByRole('button', { name: 'Edit project' }), dialog: /Edit / },
];

for (const item of DIALOGS) {
  test(`@token dialog ${item.name}: focus stays inside, Escape closes, and focus returns to the opener`, async ({ page }) => {
    await open(page, 'token', item.path);
    await settle(page);
    if (item.before) await item.before(page);
    const opener = item.opener(page);
    await activateWithKeyboard(page, opener);
    const dialog = page.getByRole('dialog', { name: item.dialog });
    await expect(dialog).toBeVisible();
    expect(await dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true);
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press('Tab');
      expect(await dialog.evaluate((d) => d.contains(document.activeElement)), `Tab ${i + 1} left the dialog`).toBe(true);
    }
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(item.returnTo ? item.returnTo(page) : opener).toBeFocused();
  });
}

test('@token composer: the goal review closes on Escape and returns focus to the composer', async ({ page }) => {
  await open(page, 'token', '/p/fixture');
  await settle(page);
  const composer = page.getByRole('textbox', { name: 'Describe a goal for Ozagia' });
  await composer.focus();
  await page.keyboard.type('Ship the site shell');
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Save as a goal' });
  await expect(dialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(composer).toBeFocused();
});

test('@token command palette: Ctrl+K and "/" open it, arrows choose, Escape returns focus to the opener', async ({ page }) => {
  await open(page, 'token', '/p/fixture');
  await settle(page);
  const commands = page.getByRole('button', { name: /Commands/ });
  await activateWithKeyboard(page, commands);
  const input = page.getByRole('combobox', { name: 'Search commands' });
  await expect(input).toBeFocused();
  // The field, not just the caret, shows focus.
  expect(await page.locator('.palette .field').evaluate((el) => getComputedStyle(el).boxShadow)).not.toBe('none');
  await page.keyboard.press('ArrowDown');
  const active = await input.getAttribute('aria-activedescendant');
  expect(active).toMatch(/^palette-option-/);
  await expect(page.locator(`[id="${active}"]`)).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Escape');
  await expect(commands).toBeFocused();

  // "/" from the page, not from a field.
  await page.locator('main h1').focus();
  await page.keyboard.press('/');
  await expect(input).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.locator('main h1')).toBeFocused();

  // Control+K from the page.
  await page.keyboard.press('Control+k');
  await expect(input).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.locator('main h1')).toBeFocused();
});

test('@token inspector: opens with the keyboard, takes focus, is named, and Escape returns focus', async ({ page }) => {
  await open(page, 'token', '/p/fixture/g/intent-e2e/plan');
  await settle(page);
  const opener = page.getByRole('button', { name: 'Provenance' });
  await activateWithKeyboard(page, opener);
  const inspector = page.getByRole('complementary', { name: 'Provenance' });
  await expect(inspector).toBeVisible();
  await expect(inspector).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(inspector).toBeHidden();
  await expect(opener).toBeFocused();
});

test('@token narrow: the menu sheet traps focus, closes on Escape, and returns focus to Menu', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await open(page, 'token', '/');
  await settle(page);
  const menu = page.getByRole('button', { name: 'Menu' });
  await activateWithKeyboard(page, menu);
  const sheet = page.getByRole('dialog', { name: 'Site menu' });
  await expect(sheet).toBeVisible();
  expect(await sheet.evaluate((d) => d.contains(document.activeElement))).toBe(true);
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press('Tab');
    expect(await sheet.evaluate((d) => d.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(sheet).toBeHidden();
  await expect(menu).toBeFocused();
});

test('@token live region: a new inbox item is announced politely and focus stays where it was', async ({ page }) => {
  await open(page, 'token', '/');
  await settle(page);
  // Snooze the failed item, then bring it back. The second load finds an occurrence it has not seen, which cues an announcement.
  await page.locator('summary', { hasText: 'Later' }).first().click();
  await page.getByRole('button', { name: 'Snooze 1 hour' }).click();
  await expect(page.getByRole('heading', { name: 'Nothing needs you' })).toBeVisible();
  await page.getByText(/^Snoozed \(/).click();
  await page.getByRole('button', { name: /^Show now\s*:\s*Fix the flaky build$/ }).focus();
  await page.keyboard.press('Enter');
  const region = page.locator('p[aria-live="polite"][role="status"]');
  await expect(region).toHaveText(/^New: /, { timeout: 10_000 });
  await expect(region).toHaveAttribute('aria-live', 'polite');
  // The announcement never takes focus: focus is on the page, not in the live region.
  expect(await page.evaluate(() => document.activeElement?.closest('[aria-live]') ?? null)).toBeNull();
});

test('@token reduced motion: emulated preference is honoured, and nothing animates', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await open(page, 'token', '/');
  await settle(page);
  const result = await page.evaluate(() => {
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const animations = document.getAnimations().length;
    const durations = Array.from(document.querySelectorAll<HTMLElement>('a, button, main, .row'))
      .map((el) => parseFloat(getComputedStyle(el).transitionDuration) + parseFloat(getComputedStyle(el).animationDuration))
      .filter((value) => Number.isFinite(value));
    return { reduced, animations, longest: Math.max(0, ...durations) };
  });
  expect(result.reduced).toBe(true);
  expect(result.animations).toBe(0);
  expect(result.longest).toBeLessThanOrEqual(0.01);
});

test('@token forced colours: focus, selection and state survive forced-colors mode, with no colour-only state', async ({ page }) => {
  await page.emulateMedia({ forcedColors: 'active' });
  await open(page, 'token', '/');
  await settle(page);
  expect(await page.evaluate(() => matchMedia('(forced-colors: active)').matches)).toBe(true);

  // Focus is drawn as an outline, because forced colours remove box-shadow.
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  const focus = await page.evaluate(() => {
    const style = getComputedStyle(document.activeElement as Element);
    return { outline: style.outlineStyle, shadow: style.boxShadow };
  });
  expect(focus.outline).not.toBe('none');

  // The current section is marked by an outline as well as a background.
  const current = await page.locator('nav[aria-label="Site"] a[aria-current="page"]').first().evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(current).not.toBe('none');

  // Every chip and attention row says its state in text, so colour carries nothing alone.
  const chips = await page.locator('.chip').allTextContents();
  expect(chips.length).toBeGreaterThan(0);
  expect(chips.every((text) => text.trim().length > 0)).toBe(true);
  const rows = await page.locator('[data-level] .chip').count();
  expect(rows).toBeGreaterThan(0);

});

test('@signed forced colours: an Act row keeps a border, where its accent bar and tint are removed', async ({ page }) => {
  await page.emulateMedia({ forcedColors: 'active' });
  await open(page, 'signed', '/');
  await settle(page);
  const act = page.locator('li[data-level="act"]');
  await expect(act.first()).toBeVisible();
  expect(await act.first().evaluate((el) => getComputedStyle(el).borderLeftStyle)).toBe('solid');
  expect(await act.first().locator('.chip').textContent()).toMatch(/\S/);
});

test('@token forced colours: the selected palette option has an outline', async ({ page }) => {
  await page.emulateMedia({ forcedColors: 'active' });
  await open(page, 'token', '/');
  await settle(page);
  await page.keyboard.press('Control+k');
  await expect(page.getByRole('combobox', { name: 'Search commands' })).toBeFocused();
  const selected = page.locator('[role="option"][aria-selected="true"]').first();
  await expect(selected).toBeVisible();
  expect(await selected.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe('none');
});

test('@token semantics: one banner, one main, a named site navigation, a named composer and one heading per page', async ({ page }) => {
  await open(page, 'token', '/p/fixture/g/intent-e2e/plan');
  await settle(page);
  await expect(page.getByRole('banner')).toHaveCount(1);
  await expect(page.getByRole('main')).toHaveCount(1);
  await expect(page.getByRole('navigation', { name: 'Site' }).first()).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Goal views' })).toBeVisible();
  await expect(page.getByRole('form', { name: 'Composer' })).toBeVisible();
  await expect(page.locator('main h1')).toHaveCount(1);
});

test('@token errors: a field-level problem is read with its field and marks it invalid', async ({ page }) => {
  await open(page, 'token', '/p/fixture/g/intent-e2e-running/plan');
  await settle(page);
  await page.getByRole('button', { name: 'Add work' }).click();
  const dialog = page.getByRole('dialog', { name: 'Add work' });
  const title = dialog.getByLabel('Title');
  const message = dialog.getByText('Name the work.');
  await expect(message).toBeVisible();
  await expect(title).toHaveAttribute('aria-invalid', 'true');
  const describedBy = await title.getAttribute('aria-describedby');
  expect(describedBy).toBeTruthy();
  expect(await dialog.locator(`[id="${describedBy}"]`).textContent()).toBe('Name the work.');
  await title.fill('Write the docs');
  await expect(message).toBeHidden();
  await expect(title).not.toHaveAttribute('aria-invalid', 'true');
  await expect(title).not.toHaveAttribute('aria-describedby');
});

test('@token errors: a duplicate success criterion is read with the criteria field', async ({ page }) => {
  await open(page, 'token', '/p/fixture');
  await settle(page);
  const composer = page.getByRole('textbox', { name: 'Describe a goal for Ozagia' });
  await composer.fill('Ship the site shell');
  await composer.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Save as a goal' });
  const criteria = dialog.getByLabel(/Success criteria/);
  await criteria.fill('The shell renders\nThe shell renders');
  const message = dialog.getByText('Each success criterion must be different.');
  await expect(message).toBeVisible();
  const describedBy = await criteria.getAttribute('aria-describedby');
  expect(describedBy).toBeTruthy();
  expect(await dialog.locator(`[id="${describedBy}"]`).textContent()).toBe('Each success criterion must be different.');
});

test('@run worklog tabs: Left, Right, Home and End move between Project and Agents, and the messages are a log', async ({ page }) => {
  await startRun(page, 'Check the tab keys on the run page');
  const project = page.getByRole('tab', { name: 'Project' });
  const agents = page.getByRole('tab', { name: 'Agents' });
  await project.focus();
  await expect(project).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(agents).toBeFocused();
  await expect(agents).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel', { name: 'Agents' })).toBeVisible();
  await expect(project).toHaveAttribute('tabindex', '-1');
  await expect(agents).toHaveAttribute('tabindex', '0');
  await page.keyboard.press('ArrowRight');
  await expect(project).toBeFocused();
  await page.keyboard.press('ArrowLeft');
  await expect(agents).toBeFocused();
  await page.keyboard.press('Home');
  await expect(project).toBeFocused();
  await page.keyboard.press('End');
  await expect(agents).toBeFocused();
  await page.keyboard.press('Home');
  await expect(page.getByRole('tabpanel', { name: 'Project' })).toBeVisible();
  // The project worklog is a log: new lines are announced, and it is named.
  await expect(page.getByRole('log', { name: 'Project worklog' })).toBeVisible();
});

test('@run live status: the run status updates politely and focus stays on the control the person used', async ({ page }) => {
  await startRun(page, 'Check that live status updates keep focus still');
  const tab = page.getByRole('tab', { name: 'Agents' });
  await tab.focus();
  const live = page.locator('p.live[aria-live="polite"]');
  await expect(live).not.toBeEmpty();
  await expect(live).not.toHaveAttribute('role', 'alert');
  expect(await page.evaluate(() => document.activeElement?.id)).toBe('tab-agents');
});

test('@research tables: every column header is a scoped header', async ({ page }) => {
  for (const view of ['library', 'fetch', 'screening', 'evidence', 'consensus', 'citation']) {
    await open(page, 'research', `/r/fixture/research-x/${view}`);
    await settle(page);
    const tables = page.locator('table');
    const count = await tables.count();
    for (let i = 0; i < count; i++) {
      const headers = await tables.nth(i).locator('th').evaluateAll((cells) => cells.map((c) => c.getAttribute('scope')));
      expect(headers.length, `${view} table ${i} has headers`).toBeGreaterThan(0);
      expect(headers.every((scope) => scope === 'col' || scope === 'row'), `${view} table ${i} header scope`).toBe(true);
    }
  }
});

test('@research inspector: the research record is a named complementary region', async ({ page }) => {
  await open(page, 'research', '/r/fixture/research-x/evidence');
  await settle(page);
  await page.getByRole('button', { name: 'claim-0001' }).first().click();
  const inspector = page.getByRole('complementary', { name: 'Research record' });
  await expect(inspector).toBeVisible();
  await expect(inspector.getByRole('heading', { name: 'X raises Y' })).toBeVisible();
});

test('@approver requests: each Approve and Reject control names the request it decides', async ({ page }) => {
  await open(page, 'approver', '/runs');
  await settle(page);
  const approve = page.getByRole('button', { name: /^Approve\s*:\s*Sam Requester's request$/ });
  await expect(approve).toBeVisible();
  await expect(page.getByRole('button', { name: /^Reject\s*:\s*Sam Requester's request$/ })).toBeVisible();
  await expect(page.getByRole('list', { name: 'Run requests waiting for a decision' })).toBeVisible();
});

test('@token every page is titled with its name, with the unread count in front when there is one', async ({ page }) => {
  // The count is optional on every page: the fixture has one open item.
  const count = '(\\(\\d+\\) )?';
  const titles: [string, string][] = [
    ['/', 'ozAGIa'],
    ['/projects', 'Projects · ozAGIa'],
    ['/p/fixture', 'Fixture project · ozAGIa'],
    ['/p/fixture/g/intent-e2e/plan', 'Fixture project goal · ozAGIa'],
    ['/system', 'System · ozAGIa'],
    ['/no/such/page', 'Not found · ozAGIa'],
  ];
  for (const [path, title] of titles) {
    await open(page, 'token', path);
    await settle(page);
    await expect(page).toHaveTitle(new RegExp(`^${count}${title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`));
  }
});
