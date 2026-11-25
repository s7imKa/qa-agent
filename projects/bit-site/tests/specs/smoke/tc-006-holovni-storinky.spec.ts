// qa-agent: TC-006 | Smoke | Головні сторінки відповідають 200, один H1, є title
import { test, expect } from '@playwright/test';

const шляхи = [
  '/',
  '/tariffs',
  '/television',
  '/coverage',
  '/technical-works',
  '/support',
  '/support/faq/internet-not-working',
  '/news',
  '/payment',
  '/business/contacts',
];

for (const шлях of шляхи) {
  test(`smoke ${шлях}: 200, один H1, заповнений title`, async ({ page }) => {
    const відповідь = await page.goto(шлях);
    expect(відповідь?.status()).toBe(200);

    await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
    await expect(page).toHaveTitle(/\S/);
  });
}
