import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.OZAGIA_E2E_PORT ?? 18780);
const signinPort = port + 1;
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
      // Signed-in mode against a fake identity provider, with fixed roles.
      command: `${python} serve_oidc_fixture.py --port ${signinPort}`,
      url: `http://127.0.0.1:${signinPort}/auth/login`,
      reuseExistingServer: false,
      timeout: 30_000,
      stdout: 'pipe',
    },
  ],
  projects: [
    { name: 'firefox', testMatch: 'shell.spec.ts', use: { ...devices['Desktop Firefox'] } },
    {
      name: 'firefox-signin',
      testMatch: 'signin.spec.ts',
      use: { ...devices['Desktop Firefox'], baseURL: `http://127.0.0.1:${signinPort}` },
    },
    // Chromium's headless shell crashes on some hosts; opt in where it runs.
    ...(process.env.OZAGIA_E2E_CHROMIUM === '1'
      ? [{ name: 'chromium', testMatch: 'shell.spec.ts', use: { ...devices['Desktop Chrome'], launchOptions: { args: ['--disable-gpu'] } } }]
      : []),
  ],
});
