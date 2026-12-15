import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { WebSocket } from '@playwright/test';
import { test, expect } from './safeTest';

const fixture = JSON.parse(readFileSync(resolve('../.local-test-artifacts/e2e-fixture.json'), 'utf8')) as { run_id: string };
const password = process.env.RSL_E2E_PASSWORD;
if (!password) throw new Error('RSL_E2E_PASSWORD is required for browser login');
const demoEnabled = process.env.RSL_E2E_RECOGNITION_DEMO === '1';

test('the recognition stream is opt-in and returns test results only in the demo stack', async ({ page }) => {
  const sockets: WebSocket[] = [];
  page.on('websocket', socket => {
    if (new URL(socket.url()).pathname === '/recognize') sockets.push(socket);
  });
  await page.addInitScript(() => { localStorage.setItem('lang', 'ru'); document.cookie = 'lang=ru; path=/'; });
  await page.goto('/translator');
  await expect(page).toHaveURL('/login');
  await page.getByLabel('Email', { exact: true }).fill(`e2e_${fixture.run_id}@example.com`);
  await page.getByLabel('Пароль', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Войти', exact: true }).click();
  await expect(page).toHaveURL('/translator');

  await page.getByRole('checkbox', { name: 'Разрешаю использовать камеру для самопроверки' }).check();
  await page.getByRole('button', { name: 'Включить камеру', exact: true }).click();
  await expect(page.getByLabel('Просмотр камеры')).toBeVisible();
  const panel = page.getByRole('region', { name: 'Проверка передачи кадров' });
  const start = panel.getByRole('button', { name: 'Начать тестовую передачу' });
  if (!demoEnabled) {
    await expect(panel).toHaveCount(0);
    await expect(page.getByText('Автоматическое распознавание сейчас недоступно.', { exact: true })).toBeVisible();
    expect(sockets).toHaveLength(0);
    return;
  }

  await expect(page.getByText('Камера включена. Передача кадров запускается отдельно.', { exact: true })).toBeVisible();
  await expect(start).toBeDisabled();
  expect(sockets).toHaveLength(0);
  await panel.getByRole('checkbox', { name: 'Разрешаю передачу кадров локальному тестовому сервису' }).check();
  expect(sockets).toHaveLength(0);
  await start.click();
  await expect(panel.getByText(/Тестовый результат получен для кадра (?:[2-9]|[1-9]\d+)\./)).toBeVisible();
  expect(sockets).toHaveLength(1);
  await panel.getByRole('button', { name: 'Остановить передачу' }).click();
  await expect.poll(() => sockets[0].isClosed()).toBe(true);
  await expect(start).toBeDisabled();

  await panel.getByRole('checkbox').check();
  await start.click();
  await expect(panel.getByText(/Тестовый результат получен для кадра/)).toBeVisible();
  expect(sockets).toHaveLength(2);
  await page.getByRole('link', { name: 'Справка', exact: true }).click();
  await expect(page).toHaveURL('/help');
  await expect.poll(() => sockets[1].isClosed()).toBe(true);
});
