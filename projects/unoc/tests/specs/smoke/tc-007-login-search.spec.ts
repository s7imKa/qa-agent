// qa-agent: TC-007 | Smoke | Smoke: логін і відкриття модуля «Користувачі», пошук угоди 10000001
import { test, expect } from '@playwright/test';
import { searchAgreement } from '../../support/customer';

test('логін, модуль «Користувачі», пошук і відкриття угоди 10000001', async ({ page }) => {
  const row = await searchAgreement(page, '10000001');
  await row.dblclick();
  // угода відкрилась з вкладками
  await expect(page.getByText('Сервіси', { exact: true }).first()).toBeVisible();
});
