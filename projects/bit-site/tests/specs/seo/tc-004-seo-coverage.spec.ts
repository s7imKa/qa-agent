// qa-agent: TC-004 | SEO | /coverage: один H1, title, description, lang, JSON-LD
import { test, expect } from '@playwright/test';

test('/coverage: H1, title, description, lang і JSON-LD', async ({ page }) => {
  await page.goto('/coverage');

  const h1 = page.getByRole('heading', { level: 1 });
  await expect(h1).toHaveCount(1);
  await expect(h1).toHaveText('Карта покриття БіТ');

  await expect(page).toHaveTitle(/Карта покриття БіТ/);
  await expect(page.locator('meta[name=description]')).toHaveAttribute('content', /покриття інтернету БіТ/);
  await expect(page.locator('html')).toHaveAttribute('lang', 'uk');

  const хлібні = page.locator('script#breadcrumb-schema');
  const faq = page.locator('script#coverage-faq-schema');
  await expect(хлібні).toHaveCount(1);
  await expect(faq).toHaveCount(1);

  const хлібніДані = JSON.parse((await хлібні.textContent()) ?? '{}');
  expect(хлібніДані['@type']).toBe('BreadcrumbList');
  expect(хлібніДані.itemListElement.map((п: { name: string }) => п.name)).toEqual(['Головна', 'Покриття']);

  const faqДані = JSON.parse((await faq.textContent()) ?? '{}');
  expect(faqДані['@type']).toBe('FAQPage');
  expect(faqДані.mainEntity.length).toBeGreaterThan(0);
});
