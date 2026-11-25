// qa-agent: TC-002 | Контакти для бізнесу | /business/contacts: картка зберігає office@bit.uar.net
import { test, expect } from '@playwright/test';

test('/business/contacts: картка «Телефонуйте» має office@bit.uar.net', async ({ page }) => {
  await page.goto('/business/contacts');

  const основне = page.getByRole('main');
  await expect(основне.getByRole('heading', { name: 'Телефонуйте:' })).toBeVisible();

  // Рядок пошти в картці «Телефонуйте:» (на сторінці office@ є ще в картці «Пишіть:»)
  const рядок = основне.getByText('Пошта', { exact: true }).locator('..');
  const посилання = рядок.getByRole('link', { name: 'office@bit.uar.net' });
  await expect(посилання).toBeVisible();
  await expect(посилання).toHaveAttribute('href', 'mailto:office@bit.uar.net');
});
