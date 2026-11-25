// qa-agent: TC-004 | Технічні роботи | /technical-works без аварій: один H1 і повідомлення «Аварій не виявлено»
import { test, expect } from '@playwright/test';

test.use({ viewport: { width: 390, height: 844 } });

test('/technical-works без аварій: один H1, повідомлення, без таблиці й горизонтального скролу', async ({ page }) => {
  await page.goto('/technical-works');

  const h1 = page.getByRole('heading', { level: 1 });
  await expect(h1).toHaveCount(1);
  await expect(h1).toHaveText('Технічні роботи БіТ');

  await expect(page.getByText('Аварій не виявлено')).toBeVisible();
  await expect(page.getByText('Мережа працює стабільно, перебоїв наразі не зафіксовано')).toBeVisible();
  await expect(page.getByRole('table')).toHaveCount(0);

  // Горизонтального скролу немає
  const надлишок = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(надлишок).toBeLessThanOrEqual(0);
});
