// qa-agent: TC-001 | Покриття | Неіснуючий будинок: вулиця Франка І., будинок 99999 показує тарифи по вулиці
import { test, expect } from '@playwright/test';

test('Неіснуючий будинок на вулиці Франка І.: показано тарифи по вулиці, підключення можливе', async ({ page }) => {
  await page.goto('/coverage');

  // Банер cookie перекриває сторінку при першому візиті
  await page.getByRole('button', { name: 'Зрозуміло' }).click();

  const вулиця = page.getByRole('textbox', { name: 'Вулиця' });
  await вулиця.click();
  // Підказки з'являються лише при посимвольному введенні
  await вулиця.pressSequentially('Франка', { delay: 80 });
  await page.getByText('вулиця Франка І.', { exact: true }).click();
  await expect(вулиця).toHaveValue('вулиця Франка І.');

  await page.getByRole('textbox', { name: 'Номер будинку' }).fill('99999');

  // Будинок не знайдено, тож результат — тарифи по вулиці
  const статус = page.getByRole('status');
  await expect(статус).toContainText('Підключення можливе');
  await expect(статус).toContainText('За вашою адресою є тарифи.');
  await expect(статус.getByRole('button', { name: 'Залишити заявку' })).toBeVisible();
});
