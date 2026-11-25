import { chromium, FullConfig } from '@playwright/test';

// Вхід один раз під QA_USER / QA_PASS, стан зберігається в .auth/state.json
export default async function globalSetup(config: FullConfig) {
  const use = config.projects[0].use;
  const browser = await chromium.launch({ channel: use.channel, headless: true });
  const context = await browser.newContext({ baseURL: use.baseURL, viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Логін:*' }).fill(process.env.QA_USER ?? '');
  await page.getByRole('textbox', { name: 'Пароль:*' }).fill(process.env.QA_PASS ?? '');
  await page.getByRole('button', { name: 'Увійти' }).click();
  await page.getByText('Вхід у систему').waitFor({ state: 'hidden', timeout: 30_000 });
  await page.context().storageState({ path: '.auth/state.json' });
  await browser.close();
}
