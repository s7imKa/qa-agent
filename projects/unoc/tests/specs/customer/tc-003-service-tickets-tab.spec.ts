// qa-agent: TC-003 | Заявки / Користувачі | Вкладка «Заявки» сервісу: колонки та завантаження списку
import { test, expect } from '@playwright/test';
import { searchAgreement } from '../../support/customer';

test('вкладка «Заявки» сервісу RRTD_10000001_1 показує колонки та заявку сервісу', async ({ page }) => {
  // угода 10000001 → «Сервіси»
  const agreementRow = await searchAgreement(page, '10000001');
  await agreementRow.dblclick();
  await page.getByRole('tab', { name: 'Сервіси' }).click();

  // двічі клік по сервісу (комірка «Ідентифтор» з точним значенням)
  const serviceCell = page.getByRole('gridcell', { name: 'RRTD_10000001_1', exact: true });
  await expect(serviceCell).toBeVisible({ timeout: 30_000 });
  await serviceCell.dblclick();

  // відкрилась вкладка сервісу
  await expect(page.getByRole('tab', { name: /RRTD_10000001_1(?!\d)/ })).toBeVisible();

  // вкладка «Заявки»
  await page.getByRole('tab', { name: 'Заявки', exact: true }).click();

  // колонки гріда заявок
  const columns = [
    'ID',
    'B-логін',
    'Тип Заявки',
    'Стан Заявки',
    'Спосіб Вирішення',
    'Дата Заведення',
    'Заведено',
    'Відповідальний',
    'Відповідальний Відділ',
    'Партнери',
  ];
  for (const name of columns) {
    await expect(page.getByRole('columnheader', { name, exact: true })).toBeVisible();
  }

  // у гріді є заявка цього сервісу (B-логін = ідентифікатор сервісу)
  await expect(page.getByRole('gridcell', { name: /^RRTD_10000001_1(?!\d)/ }).first()).toBeVisible();

  // панель «Дії» для заявки
  await expect(page.getByRole('button', { name: 'Взяти в роботу' })).toBeVisible();
});
