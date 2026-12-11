import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.OZAGIA_E2E_PORT ?? 18780);
const signinPort = port + 1;
const runPort = port + 2;
const signedSinglePort = port + 3;
const signedTeamPort = port + 4;
const researchPort = port + 5;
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
      command: `${python} serve_signed_run_fixture.py --port ${signedSinglePort} --seed-run`,
      url: `http://127.0.0.1:${signedSinglePort}/auth/login`,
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
      name: 'firefox-research',
      testMatch: 'research.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${researchPort}` },
    },
    {
      name: 'firefox-signed-team',
      testMatch: 'signed-runs-team.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signedTeamPort}` },
    },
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
