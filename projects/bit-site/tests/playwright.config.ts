import { defineConfig } from '@playwright/test';
import * as fs from 'fs';

// Файл створює qa-agent. Змінні середовища: BASE_URL, QA_USER, QA_PASS, QA_BROWSER (chrome | chromium).
const hasSetup = fs.existsSync('support/global-setup.ts');
const hasState = fs.existsSync('.auth/state.json');

export default defineConfig({
  testDir: './specs',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  retries: 1,
  workers: Number(process.env.QA_WORKERS || 2),
  reporter: [['json', { outputFile: 'results.json' }]],
  globalSetup: hasSetup ? './support/global-setup.ts' : undefined,
  use: {
    baseURL: process.env.BASE_URL,
    channel: process.env.QA_BROWSER === 'chromium' ? undefined : 'chrome',
    headless: true,
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    storageState: hasState ? '.auth/state.json' : undefined,
  },
});
