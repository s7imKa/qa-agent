// qa-agent: TC-004 | Конфігурація JStatic | Конфігурація JStatic показує блоки Radius, CoA, Точки включення, Інформація з роутера
import { test, expect } from '@playwright/test';
import { searchAgreement } from '../../support/customer';

test('вкладка «Конфігурація JStatic» показує всі блоки', async ({ page }) => {
  const row = await searchAgreement(page, '10000001');
  await row.dblclick();
  await page.getByText('Сервіси', { exact: true }).first().click();
  await page.getByText('RRTD_10000001_1', { exact: true }).first().dblclick();
  await page.getByText('Конфігурація JStatic', { exact: true }).first().click();

  await expect(page.getByText('Конфігурація JStatic', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Інформація з Radius', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('CoA Message', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Точки включення', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Інформація з роутера', { exact: true }).first()).toBeVisible();
});
