// qa-agent: TC-005 | SEO | /technical-works: один H1, title, JSON-LD breadcrumb, sitemap
import { test, expect } from '@playwright/test';

test('/technical-works: H1, title, breadcrumb і наявність у sitemap', async ({ page }) => {
  await page.goto('/technical-works');

  const h1 = page.getByRole('heading', { level: 1 });
  await expect(h1).toHaveCount(1);
  await expect(h1).toHaveText('Технічні роботи БіТ');
  await expect(page).toHaveTitle(/Технічні роботи БіТ/);

  const хлібні = page.locator('script#breadcrumb-schema');
  await expect(хлібні).toHaveCount(1);
  const дані = JSON.parse((await хлібні.textContent()) ?? '{}');
  expect(дані['@type']).toBe('BreadcrumbList');
  expect(дані.itemListElement.map((п: { name: string }) => п.name)).toEqual(['Головна', 'Технічні роботи']);

  const відповідь = await page.request.get('/sitemap.xml');
  expect(відповідь.status()).toBe(200);
  expect(await відповідь.text()).toMatch(/\/technical-works<\/loc>/);
});
