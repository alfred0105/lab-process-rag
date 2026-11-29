import { expect, test } from '@playwright/test';

test('dark workstation keeps topic context while navigating analysis and campaign tools', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright isolated synthetic topic/ }).click();

  await expect(page.getByLabel('공정 캔버스')).toBeVisible();
  await expect(page.locator('.topbar .topic-switch')).toHaveText('Playwright isolated synthetic topic ▾');
  await expect(page.locator('.app-workstation-sidebar .app-nav-item')).toHaveCount(8);
  await expect(page.locator('.workstation-nav')).toHaveCount(0);
  await expect(page.getByLabel('공정 캔버스')).toBeVisible();
  await expect(page.getByText('이 방법 버전에는 공정 단계가 없습니다')).toBeVisible();

  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: '분석' }).click();
  await expect(page.getByText('저장형 과학 분석 흐름')).toBeVisible();

  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: '최적화' }).click();
  await page.locator('.related-tools-disclosure summary').filter({ hasText: '반복 실험 캠페인' }).click();
  await expect(page.getByRole('heading', { name: '실험 최적화 캠페인' })).toBeVisible();
  await expect(page.getByText('실험 기록 (선택)')).toBeVisible();
});

test('method canvas shows saved run conditions in the inspector and highlights API comparison results', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();

  await expect(page.getByLabel('공정 캔버스')).toBeVisible();
  await page.getByLabel('공정 방법 선택').selectOption({ label: 'Canvas test method' });
  await expect(page.locator('.react-flow__node-default')).toHaveCount(2);
  await expect(page.locator('.workstation-canvas .react-flow__minimap')).toHaveCount(0);
  await expect.poll(() => page.locator('.workstation-canvas-panel').evaluate(element => getComputedStyle(element).backgroundColor)).toBe('rgb(255, 254, 250)');
  await expect.poll(() => page.locator('.workstation-canvas .react-flow__controls-button').first().evaluate(element => getComputedStyle(element).backgroundColor)).toBe('rgb(255, 254, 250)');
  await page.getByLabel('실험 기록 선택').selectOption({ label: 'E2E-CANVAS-A · Canvas run A · 2026-01-03' });
  await page.locator('.react-flow__node-default').first().click();
  await page.getByRole('tab', { name: '조건' }).click();
  await expect(page.locator('.workstation-inspector').getByText('stir speed', { exact: true }).first()).toBeVisible();
  await expect(page.locator('.workstation-inspector').getByText('300 rpm', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Run 비교' }).click();
  const comparisonResponse = page.waitForResponse(response => response.url().includes('/experiments/') && response.url().includes('/compare/') && response.url().includes('comparison_mode=same_version'));
  await page.getByLabel('Run B 비교').selectOption({ label: 'E2E-CANVAS-B · Canvas run B' });
  const response = await comparisonResponse;
  expect(response.ok()).toBeTruthy();
  const comparison = await response.json();
  expect(comparison.different_variables).toHaveLength(1);
  await expect(page.locator('.react-flow__node-default.has-difference')).toHaveCount(1);
  await expect(page.locator('.workstation-inspector').getByText(/300 rpm → 450 rpm/)).toBeVisible();

  await page.getByRole('button', { name: '공정 편집' }).click();
  await expect(page.locator('.method-archive-view')).toBeVisible();
  await expect(page.locator('.method-archive-view').getByText('Canvas test method', { exact: true })).toBeVisible();
});

test('simulation readiness localizes missing coating inputs in English', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('lab-process-language', 'en'));
  await page.route('**/api/simulations/coating/prefill', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      record_code: 'E2E-COATING-001',
      simulation_inputs: { coating_cycles: 5, spin_program: [], solvents: [] },
      missing_inputs: [{ field: 'substrate_length_mm', why_needed: '기판 길이를 직접 측정해야 합니다.' }],
      dependency_plan: [{ field: 'substrate_length_mm', action: '기판 길이를 직접 측정해야 합니다.', action_en: 'Measure the substrate length; no model currently predicts its dimensions.', auto_run: false }],
      rejected_mappings: [],
    }),
  }));
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: 'Simulation' }).click();
  const coatingSource = page.getByLabel('Select your synthesized material record as the coating source');
  await coatingSource.selectOption({ label: 'E2E-COATING-001 · Synthetic coating source · 2026-01-04' });

  await expect(page.getByText('Still needed before running')).toBeVisible();
  await expect(page.getByText(/Substrate length — Measure the substrate length/)).toBeVisible();
  await expect(page.getByText(/Next step: Measure the substrate length/)).toBeVisible();
  await expect(page.getByText(/기판 길이를 직접 측정해야 합니다/)).toHaveCount(0);
});

test('workstation canvas and inspector remain readable on a narrow viewport', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.getByLabel('공정 방법 선택').selectOption({ label: 'Canvas test method' });

  const layout = page.locator('.workstation-layout');
  const canvas = page.locator('.workstation-canvas-panel');
  const inspector = page.locator('.workstation-inspector');
  await expect(layout).toBeVisible();
  await expect(canvas).toBeVisible();
  await expect(inspector).toBeVisible();
  await expect(page.locator('.react-flow__node-default')).toHaveCount(2);

  const geometry = await page.evaluate(() => ({
    viewportWidth: document.documentElement.clientWidth,
    documentWidth: document.documentElement.scrollWidth,
    canvasTop: document.querySelector('.workstation-canvas-panel')!.getBoundingClientRect().top,
    inspectorTop: document.querySelector('.workstation-inspector')!.getBoundingClientRect().top,
  }));
  expect(geometry.documentWidth).toBeLessThanOrEqual(geometry.viewportWidth);
  expect(geometry.inspectorTop).toBeGreaterThan(geometry.canvasTop);
});
