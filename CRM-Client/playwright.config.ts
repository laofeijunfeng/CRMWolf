import { defineConfig } from '@playwright/test'

/**
 * Sales-assistant e2e smoke.
 * Targets already-running dev servers (5173 front / 8000 back); reuseExistingServer
 * prevents Playwright from spawning duplicates.
 */
export default defineConfig({
  outputDir: './test-results/design',
  testDir: './tests/e2e',
  testMatch: ['**/*.spec.ts', '**/*.e2e.ts'],
  timeout: 240_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173',
    headless: true,
    screenshot: 'only-on-failure',
    trace: 'off',
    locale: 'zh-CN'
  },
  reporter: [['list']],
  ...(process.env.E2E_BASE_URL
    ? {}
    : {
        webServer: {
          command: process.env.CI
            ? 'npm run preview -- --host 127.0.0.1 --port 5173 --strictPort'
            : 'npm run dev -- --host 127.0.0.1 --port 5173',
          url: 'http://127.0.0.1:5173',
          reuseExistingServer: !process.env.CI,
          timeout: 60_000
        }
      })
})
