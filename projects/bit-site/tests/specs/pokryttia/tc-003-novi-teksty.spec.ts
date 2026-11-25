// qa-agent: TC-003 | Покриття | /coverage: нові тексти розділів і відсутність старих формулювань
import { test, expect } from '@playwright/test';

test('/coverage: нові тексти є, старих формулювань нема', async ({ page }) => {
  await page.goto('/coverage');

  const основне = page.getByRole('main');
  await expect(основне.getByText('Після цього карта покаже вашу адресу')).toHaveCount(1);
  await expect(основне.getByText('Якщо за вашою адресою є тарифи')).toHaveCount(1);

  await expect(основне.getByText('один із трьох статусів')).toHaveCount(0);
  await expect(основне.getByText('потрібне уточнення')).toHaveCount(0);
});
