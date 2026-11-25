// qa-agent: TC-002 | Мобільне меню | Мобільне меню: пункти «Покриття» і «Технічні роботи», перехід закриває меню
import { test, expect } from '@playwright/test';

test.use({ viewport: { width: 390, height: 844 } });

test('Мобільне меню: обидва пункти на місці, перехід закриває меню', async ({ page }) => {
  await page.goto('/coverage');

  // Банер cookie перекриває сторінку при першому візиті
  await page.getByRole('button', { name: 'Зрозуміло' }).click();

  await page.getByRole('button', { name: 'Відкрити меню' }).click();
  await expect(page.getByRole('button', { name: 'Закрити меню' })).toBeVisible();

  const меню = page.locator('div[aria-hidden=false] nav');
  const покриття = меню.getByRole('link', { name: 'Покриття', exact: true });
  const роботи = меню.getByRole('link', { name: 'Технічні роботи', exact: true });
  await expect(покриття).toBeVisible();
  await expect(роботи).toBeVisible();

  await роботи.click();

  await expect(page).toHaveURL(/\/technical-works$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Технічні роботи БіТ' })).toBeVisible();
  // Закрите меню інертне й прибране з дерева доступності
  await expect(page.getByRole('button', { name: 'Закрити меню' })).toHaveCount(0);
});
