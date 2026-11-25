// qa-agent: TC-001 | Шапка | Шапка: посилання «Покриття» і «Технічні роботи» на місці й ведуть на /coverage і /technical-works
import { test, expect } from '@playwright/test';

test.use({ viewport: { width: 1280, height: 800 } });

test('Шапка: посилання «Покриття» і «Технічні роботи» на місці й мають правильні href', async ({ page }) => {
  await page.goto('/');

  const шапка = page.getByRole('banner');
  const покриття = шапка.getByRole('link', { name: 'Покриття', exact: true });
  const роботи = шапка.getByRole('link', { name: 'Технічні роботи', exact: true });

  await expect(покриття).toBeVisible();
  await expect(покриття).toHaveAttribute('href', '/coverage');
  await expect(роботи).toBeVisible();
  await expect(роботи).toHaveAttribute('href', '/technical-works');
});
