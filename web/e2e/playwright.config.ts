import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.OZAGIA_E2E_PORT ?? 18780);
const signinPort = port + 1;
const runPort = port + 2;
const signedSinglePort = port + 3;
const signedModelPort = port + 14;
const signedTeamPort = port + 4;
const researchPort = port + 5;
// Dedicated servers for the accessibility matrix, so its tests never share state with the mutating suites.
const a11yTokenPort = port + 6;
const a11yRunPort = port + 7;
const a11yResearchPort = port + 8;
const a11ySignedPort = port + 9;
const a11yNoAccessPort = port + 10;
const a11yApproverPort = port + 11;
// The goal page's instruction map panel, with a proposed map on one goal.
const instructionPort = port + 12;
// The goal page's carried-forward map: a goal revised outside the site, then confirmed for its revision.
const carryPort = port + 13;
const python = process.env.OZAGIA_PYTHON ?? '../../.venv/bin/python';

export default defineConfig({
  testDir: '.',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  reporter: [['list']],
  use: { baseURL: `http://127.0.0.1:${port}` },
  webServer: [
    {
      // A disposable repository and journal; the fixture never touches a real project.
      command: `${python} serve_fixture.py --port ${port}`,
      url: `http://127.0.0.1:${port}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Token mode with a fake agent service connected, for the Run lens.
      command: `${python} serve_run_fixture.py --port ${runPort}`,
      url: `http://127.0.0.1:${runPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Signed-in mode against a fake identity provider, with fixed roles.
      command: `${python} serve_oidc_fixture.py --port ${signinPort}`,
      url: `http://127.0.0.1:${signinPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Signed in, with a fake agent service, under the single-user default run policy.
      command: `${python} serve_signed_run_fixture.py --port ${signedSinglePort} --seed-run --inference-profiles`,
      url: `http://127.0.0.1:${signedSinglePort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      command: `${python} serve_signed_run_fixture.py --port ${signedModelPort} --opencode-models`,
      url: `http://127.0.0.1:${signedModelPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Token mode with fixture investigations, for the Research pages and the Investigate lens.
      command: `${python} serve_research_fixture.py --port ${researchPort}`,
      url: `http://127.0.0.1:${researchPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Signed in as a contributor, with a fake agent service and one seeded run of the signed-in person's own,
      // under the team run policy: contributors send requests and approvers and owners start runs directly.
      command: `${python} serve_signed_run_fixture.py --port ${signedTeamPort} --runs-preset team --role contributor --seed-run`,
      url: `http://127.0.0.1:${signedTeamPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: token mode on its own disposable journal.
      command: `${python} serve_fixture.py --port ${a11yTokenPort}`,
      url: `http://127.0.0.1:${a11yTokenPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: token mode with the fake agent service.
      command: `${python} serve_run_fixture.py --port ${a11yRunPort}`,
      url: `http://127.0.0.1:${a11yRunPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: token mode with investigations.
      command: `${python} serve_research_fixture.py --port ${a11yResearchPort}`,
      url: `http://127.0.0.1:${a11yResearchPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: signed in as the fixture owner, viewer and approver.
      command: `${python} serve_oidc_fixture.py --port ${a11ySignedPort}`,
      url: `http://127.0.0.1:${a11ySignedPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: signed in as an approver under the team run policy, with one pending request from another contributor.
      command: `${python} serve_signed_run_fixture.py --port ${a11yApproverPort} --runs-preset team --role approver --seed-request`,
      url: `http://127.0.0.1:${a11yApproverPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Token mode with one goal whose confirmed map is carried forward to a revision made outside the site.
      command: `${python} serve_carry_fixture.py --port ${carryPort}`,
      url: `http://127.0.0.1:${carryPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Token mode with one goal that has a proposed instruction map, for the goal page's panel.
      command: `${python} serve_instruction_fixture.py --port ${instructionPort}`,
      url: `http://127.0.0.1:${instructionPort}/`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
    {
      // Accessibility matrix: signed in with no project access at all.
      command: `${python} serve_oidc_fixture.py --port ${a11yNoAccessPort} --no-grants`,
      url: `http://127.0.0.1:${a11yNoAccessPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
  ],
  projects: [
    { name: 'firefox', testMatch: ['shell.spec.ts', 'runs-disconnected.spec.ts'], use: { ...devices['Desktop Firefox'] } },
    {
      name: 'firefox-run',
      testMatch: 'runs.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${runPort}` },
    },
    {
      name: 'firefox-signin',
      testMatch: ['signin.spec.ts', 'automatic.spec.ts', 'runs-policy.spec.ts'],
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signinPort}` },
    },
    {
      name: 'firefox-signed-single',
      testMatch: 'signed-runs.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signedSinglePort}` },
    },
    {
      name: 'firefox-signed-model',
      testMatch: 'inference-model.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signedModelPort}` },
    },
    {
      name: 'firefox-research',
      testMatch: 'research.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${researchPort}` },
    },
    {
      name: 'firefox-instruction',
      testMatch: 'instruction.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${instructionPort}` },
    },
    {
      name: 'firefox-carry',
      testMatch: 'carry.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${carryPort}` },
    },
    {
      name: 'firefox-signed-team',
      testMatch: 'signed-runs-team.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signedTeamPort}` },
    },
    // Accessibility matrix (a11y.spec.ts). Each project runs the tests whose title carries its tag.
    { name: 'firefox-a11y-token', testMatch: 'a11y.spec.ts', grep: /@token/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11yTokenPort}` } },
    { name: 'firefox-a11y-run', testMatch: 'a11y.spec.ts', grep: /@run/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11yRunPort}` } },
    { name: 'firefox-a11y-research', testMatch: 'a11y.spec.ts', grep: /@research/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11yResearchPort}` } },
    { name: 'firefox-a11y-signed', testMatch: 'a11y.spec.ts', grep: /@signed/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11ySignedPort}` } },
    { name: 'firefox-a11y-approver', testMatch: 'a11y.spec.ts', grep: /@approver/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11yApproverPort}` } },
    { name: 'firefox-a11y-no-access', testMatch: 'a11y.spec.ts', grep: /@noaccess/, use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${a11yNoAccessPort}` } },
    // Chromium's headless shell crashes on some hosts; opt in where it runs.
    ...(process.env.OZAGIA_E2E_CHROMIUM === '1'
      ? [{ name: 'chromium', testMatch: 'shell.spec.ts', use: { ...devices['Desktop Chrome'], launchOptions: { args: ['--disable-gpu'] } } }]
      : []),
    // Physical approval needs a virtual security key, which only Chromium offers. It
    // runs after the sign-in tests because it changes the fixture's principal.
    ...(process.env.OZAGIA_E2E_CHROMIUM === '1'
      ? [{
          name: 'chromium-physical',
          testMatch: 'physical.spec.ts',
          dependencies: ['firefox-signin'],
          use: { ...devices['Desktop Chrome'], baseURL: `http://127.0.0.1:${signinPort}`, launchOptions: { args: ['--disable-gpu'] } },
        }]
      : []),
  ],
});
