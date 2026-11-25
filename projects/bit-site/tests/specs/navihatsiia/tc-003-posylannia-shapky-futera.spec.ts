// qa-agent: TC-003 | Навігація | Footer і шапка: посилання на 404 не ведуть
import { test, expect } from '@playwright/test';

test.use({ viewport: { width: 1280, height: 800 } });

test('Шапка й футер: усі внутрішні посилання відповідають 200', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('contentinfo')).toBeVisible();

  const усі = await page
    .locator('header a[href], footer a[href]')
    .evaluateAll(елементи => елементи.map(e => e.getAttribute('href') ?? ''));
  const внутрішні = [...new Set(усі.filter(h => h.startsWith('/')))];

  // Мінімум: покриття, технічні роботи, тарифи — отже збір справді спрацював
  expect(внутрішні).toContain('/coverage');
  expect(внутрішні).toContain('/technical-works');
  expect(внутрішні.length).toBeGreaterThan(10);

  for (const шлях of внутрішні) {
    const відповідь = await page.request.get(шлях);
    expect(відповідь.status(), `Статус для ${шлях}`).toBe(200);
  }
});
