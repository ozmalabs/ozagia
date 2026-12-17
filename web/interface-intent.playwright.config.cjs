const { defineConfig } = require('@playwright/test');

const port = 18792;

module.exports = defineConfig({
  testDir: './e2e-interface-intent',
  fullyParallel: false,
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    browserName: 'firefox',
    headless: true,
  },
  webServer: {
    command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}/interface-intent-pilot.html`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
