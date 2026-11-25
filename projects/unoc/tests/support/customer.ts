import { expect, Page } from '@playwright/test';

// Відкриває модуль «Користувачі» і шукає угоду за номером (лише читання)
export async function searchAgreement(page: Page, number: string) {
  await page.goto('/');
  await page.getByText('Користувачі', { exact: true }).first().click();
  await page.getByPlaceholder('Значення для пошуку').fill(number);
  await page.getByRole('button', { name: 'Пошук' }).click();
  const row = page.getByRole('row', { name: new RegExp(number) }).first();
  await expect(row).toBeVisible();
  return row;
}
