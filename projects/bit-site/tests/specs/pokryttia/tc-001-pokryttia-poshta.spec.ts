// qa-agent: TC-001 | Покриття | /coverage: картка «Телефонуйте» показує info@bit.uar.net
import { test, expect } from '@playwright/test';

test('/coverage: картка «Телефонуйте» показує info@bit.uar.net', async ({ page }) => {
  await page.goto('/coverage');

  const закрити = page.getByRole('button', { name: 'Зрозуміло' });
  await expect(закрити).toBeVisible();
  await закрити.click();

  const основне = page.getByRole('main');
  await expect(основне.getByText('Телефонуйте:')).toBeVisible();

  // Рядок пошти: підпис «Пошта» і посилання поруч у спільному контейнері
  const рядок = основне.getByText('Пошта', { exact: true }).locator('..');
  const посилання = рядок.getByRole('link', { name: 'info@bit.uar.net' });
  await expect(посилання).toBeVisible();
  await expect(посилання).toHaveText('info@bit.uar.net');
  await expect(посилання).toHaveAttribute('href', 'mailto:info@bit.uar.net');
});
