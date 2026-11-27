import { test, expect } from './safeTest';

test('public help and privacy support keyboard navigation and fit a 360px screen', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('lang', 'ru'); document.cookie = 'lang=ru; path=/'; });
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto('/');
  await page.getByRole('link', { name: 'Справка', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL('/help');
  await expect(page.getByRole('heading', { name: 'Справка', exact: true })).toBeFocused();
  await expect(page.getByRole('heading', { name: 'Как пользоваться приложением' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);

  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Справка', exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Приватность', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL('/privacy');
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Приватность', exact: true })).toBeFocused();
  await expect(page.getByText('Изображение с камеры видно только на вашем устройстве.', { exact: false })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole('button', { name: 'Русский', exact: true }).click();
  await page.getByRole('button', { name: /English/ }).click();
  await expect(page.getByRole('heading', { name: 'Privacy', exact: true })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await page.getByRole('link', { name: 'Open the dictionary', exact: true }).click();
  await expect(page).toHaveURL('/dictionary');
  await expect(page.getByRole('heading', { name: 'Dictionary', exact: true })).toBeVisible();
});
