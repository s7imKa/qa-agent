// qa-agent: TC-004 | Футер | Футер: «Канали зв'язку» веде на /business/contacts
import { test, expect } from '@playwright/test';

test("Футер: «Канали зв'язку» веде на /business/contacts", async ({ page }) => {
  await page.goto('/coverage');
  await page.getByRole('button', { name: 'Зрозуміло' }).click();

  const посилання = page.getByRole('contentinfo').getByRole('link', { name: "Канали зв'язку" });
  await expect(посилання).toHaveAttribute('href', '/business/contacts');
  await посилання.click();

  await expect(page).toHaveURL(/\/business\/contacts$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
});
