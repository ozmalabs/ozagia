import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.OZAGIA_E2E_PORT ?? 18780);
const python = process.env.OZAGIA_PYTHON ?? '../../.venv/bin/python';

export default defineConfig({
  testDir: '.',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  reporter: [['list']],
  use: { baseURL: `http://127.0.0.1:${port}` },
  webServer: {
    // A disposable repository and journal; the fixture never touches a real project.
    command: `${python} serve_fixture.py --port ${port}`,
    url: `http://127.0.0.1:${port}/`,
    reuseExistingServer: false,
    timeout: 30_000,
    stdout: 'pipe',
  },
  projects: [
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    // Chromium's headless shell crashes on some hosts; opt in where it runs.
    ...(process.env.OZAGIA_E2E_CHROMIUM === '1'
      ? [{ name: 'chromium', use: { ...devices['Desktop Chrome'], launchOptions: { args: ['--disable-gpu'] } } }]
      : []),
  ],
});
