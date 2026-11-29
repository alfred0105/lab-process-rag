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
      simulation_inputs: { coating_cycles: null, spin_program: [], solvents: [] },
      missing_inputs: [{ field: 'substrate_length_mm', why_needed: '기판 길이를 직접 측정해야 합니다.' }],
      dependency_plan: [{ field: 'substrate_length_mm', action: '기판 길이를 직접 측정해야 합니다.', action_en: 'Measure the substrate length; no model currently predicts its dimensions.', auto_run: false }],
      rejected_mappings: [],
    }),
  }));
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: 'Simulation' }).click();
  const advancedInputs = page.locator('.simulation-input-disclosure');
  await expect(advancedInputs).toHaveCount(4);
  await expect.poll(() => advancedInputs.evaluateAll(items => items.every(item => !(item as HTMLDetailsElement).open))).toBe(true);
  await advancedInputs.nth(0).locator('summary').click();
  await expect(page.getByLabel('Coating cycles')).toHaveValue('');
  const coatingSource = page.getByLabel('Select your synthesized material record as the coating source');
  await coatingSource.selectOption({ label: 'E2E-COATING-001 · Synthetic coating source · 2026-01-04' });

  await expect(page.getByLabel('Coating cycles')).toHaveValue('');
  await expect(page.getByText('Still needed before running')).toBeVisible();
  await expect(page.getByText(/Substrate length — Measure the substrate length/)).toBeVisible();
  await expect(page.getByText(/Next step: Measure the substrate length/)).toBeVisible();
  await expect(page.getByText(/기판 길이를 직접 측정해야 합니다/)).toHaveCount(0);
  await page.getByText('Review or edit heat-treatment inputs').click();
  await expect(page.getByLabel('Annealing temperature °C')).toHaveValue('');
  await expect(page.getByLabel('Heating rate (0 = immediate)')).toHaveValue('');
  await expect(page.getByLabel('Hold time min')).toHaveValue('');
  let enqueuedRequests = 0;
  await page.route('**/api/workflows/plan', async route => {
    const body = route.request().postDataJSON();
    if (body.enqueue) enqueuedRequests += 1;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      action: 'REQUEST_DATA', executable: false, missing_inputs: ['required spin inputs'], nodes: [],
      topic_id: body.topic_id, experiment_id: body.experiment_id, goal: body.goal,
      reasons: [], approval_required: false, approval_confirmed: false, estimated_resources: {},
    }) });
  });
  await page.route('**/api/simulations/coating/spin', async route => { throw new Error('Saved runs must use the durable workflow DAG.'); });
  await page.getByRole('button', { name: 'Run available linked simulations' }).click();
  await expect(page.getByRole('listitem').filter({ hasText: '스핀 코팅' })).toContainText('needs_input');
  await expect.poll(() => enqueuedRequests).toBe(0);
});

test('material-specific ZnO literature reference stays collapsed in the general simulation view', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: '시뮬레이션' }).click();
  const literature = page.locator('.literature-growth-disclosure');
  await expect(literature).toBeVisible();
  await expect(literature).not.toHaveAttribute('open', '');
  await expect(literature).toContainText('재료별 문헌 참고 예시');
  await literature.locator('summary').click();
  await expect(literature).toHaveAttribute('open', '');
  await expect(literature.getByRole('button', { name: '문헌 참고값 표시' })).toBeVisible();
});

test('saved coating process submits recorded inputs to the durable simulation planner', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('lab-process-language', 'en'));
  let planningInput: any;
  let queuedInput: any;
  await page.route('**/api/simulations/coating/prefill', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      record_code: 'E2E-COATING-CHAIN',
      simulation_inputs: {
        coating_cycles: 2, substrate_length_mm: 25, substrate_width_mm: 25,
        dispensed_volume_ml: 0.05, density_kg_m3: 850, dynamic_viscosity_pa_s: 0.002,
        nonvolatile_volume_fraction: 0.04,
        spin_program: [{ rpm: 500, duration_s: 5 }, { rpm: 3000, duration_s: 30 }],
        solvents: [{ solvent_id: 'ethanol', volume_fraction: 1 }], solvent_id: 'ethanol', solvent_fraction: 1,
        solids_volume_fraction: 0.04, solid_molar_volume_m3_mol: 0.0001,
        drying_temperature_c: 130, drying_duration_s: 300, drying_mass_transfer_m_s: 0.001,
      },
      missing_inputs: [], spin_missing_inputs: [], drying_missing_inputs: [],
      dependency_plan: [], rejected_mappings: [], property_estimate: {
        model_id: 'thermo-solvent-matrix-mixture-v1', status: 'SCREENING_ESTIMATE_SOLUTE_EXCLUDED',
        density_kg_m3: 850, dynamic_viscosity_pa_s: 0.002, temperature_c: 25, limitations: ['screening estimate'],
      }, chemistry_estimate: null,
    }),
  }));
  const workflow = { id: 902, topic_id: 1, experiment_id: 1, goal: 'spin coating process simulation and film drying', status: 'COMPLETED', cancel_requested: false, nodes: [
    { id: 1, key: 'validate_record', tool_id: 'experiment.data_quality.v1', depends_on: [], status: 'COMPLETED', attempt: 1, error_code: '', error: '', output: {}, result_id: null },
    { id: 2, key: 'solvent_properties', tool_id: 'coating.solvent.matrix.v1', depends_on: ['validate_record'], status: 'COMPLETED', attempt: 1, error_code: '', error: '', output: { result: { properties: { density_kg_m3: 850, dynamic_viscosity_pa_s: 0.002 } } }, result_id: 900 },
    { id: 3, key: 'spin_coating', tool_id: 'coating.spin.ebp.v1', depends_on: ['validate_record', 'solvent_properties'], status: 'COMPLETED', attempt: 1, error_code: '', error: '', output: { result: { inputs: { spin_time_s: 35 }, results: { end_of_spin_wet_thickness_um: 2.5, single_cycle_nominal_dry_thickness_um: 0.1, cycles_nominal_dry_thickness_um: 0.2, thickness_time_curve: [{ wet_thickness_um: 3 }, { wet_thickness_um: 2.5 }] }, limitations: [] } }, result_id: 901 },
    { id: 3, key: 'film_drying', tool_id: 'coating.drying.solvent.v1', depends_on: ['spin_coating'], status: 'COMPLETED', attempt: 1, error_code: '', error: '', output: { result: { results: { estimated_drying_time_s: 300, nominal_nonvolatile_thickness_um: 0.1, curve: [{ time_s: 0, film_thickness_um: 2.5 }, { time_s: 300, film_thickness_um: 0.1 }] }, limitations: [], sources: [] } }, result_id: 902 },
  ] };
  await page.route('**/api/workflows/plan', async route => {
    const body = route.request().postDataJSON();
    if (!body.enqueue) {
      planningInput = body;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        action: 'RUN_SIMULATION', executable: true, missing_inputs: [], nodes: [], topic_id: body.topic_id,
        experiment_id: body.experiment_id, goal: body.goal, reasons: [], approval_required: false,
        approval_confirmed: false, estimated_resources: {},
      }) });
      return;
    }
    queuedInput = body;
    const queuedWorkflow = { ...workflow, status: 'QUEUED', nodes: workflow.nodes.map(node => ({ ...node, status: 'QUEUED', output: undefined })) };
    await route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify({ plan: {}, workflow: queuedWorkflow }) });
  });
  let workflowPolls = 0;
  await page.route('**/api/workflows/902**', async route => {
    workflowPolls += 1;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(workflow) });
  });
  await page.route('**/api/simulations/coating/spin', async route => { throw new Error('Saved runs must use the durable workflow DAG.'); });
  await page.route('**/api/simulations/coating/drying', async route => { throw new Error('Saved runs must use the durable workflow DAG.'); });
  await page.route('**/api/simulations/coating/runs', async route => { throw new Error('Workflow outputs are persisted by the worker.'); });

  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: 'Simulation' }).click();
  await page.getByLabel('Select your synthesized material record as the coating source').selectOption({ label: 'E2E-COATING-001 · Synthetic coating source · 2026-01-04' });
  await expect(page.getByLabel('Coating cycles')).toHaveValue('2');
  await page.getByRole('button', { name: 'Run available linked simulations' }).click();
  await expect.poll(() => planningInput).not.toBeUndefined();
  await expect.poll(() => queuedInput).not.toBeUndefined();
  await expect.poll(() => workflowPolls).toBeGreaterThan(0);
  const workflowSummary = page.locator('.simulation-source-summary').filter({ hasText: 'Linked simulation workflow' });
  await expect(workflowSummary).toContainText('2.500 μm · Estimated wet-film thickness');
  await expect(workflowSummary).toContainText('0.1000 μm · Estimated nominal dry-film thickness');
  await expect(workflowSummary).toContainText('850.0 kg/m³ · 2.000 mPa·s · Screening estimate');
  await expect(page.locator('.simulation-result-grid').last()).toBeVisible();
  await expect.poll(() => planningInput?.simulation_inputs?.drying?.duration_s).toBe(300);
  expect(planningInput.simulation_inputs.spin.coating_cycles).toBe(2);
  expect(queuedInput.simulation_inputs.use_recorded_solvent_estimate).toBe(true);
  expect(planningInput.simulation_inputs.drying.solvents).toEqual([{ solvent_id: 'ethanol', volume_fraction: 1 }]);
  expect(queuedInput.simulation_inputs.drying.wet_thickness_um).toBeUndefined();
});

test('simulation status does not label installed engines as missing while the local probe is pending', async ({ page }) => {
  let releaseStatus!: () => void;
  const statusGate = new Promise<void>(resolve => { releaseStatus = resolve; });
  await page.route('**/api/simulations/status', async route => {
    await statusGate;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        phreeqc_installed: true,
        aqueous_equilibrium: true,
        openfoam_installed: true,
        openfoam_version: '14',
        openfoam_instance: 'lab-rag-openfoam',
        openfoam_template_available: true,
        openfoam_mixer_tutorial_verified: true,
        source: 'local Python environment',
      }),
    });
  });
  await page.goto('/');
  await page.getByRole('button', { name: /Playwright process canvas fixture/ }).click();
  await page.locator('.app-workstation-sidebar .app-nav-item').filter({ hasText: '시뮬레이션' }).click();

  await expect(page.getByText('시뮬레이션 도구의 실행 상태와 계산 범위를 보고, 공정 단계 간 연결 상태와 추가로 필요한 기능을 확인합니다.')).toBeVisible();
  await expect(page.getByText('pH 추정 · PHREEQC 평형 · XRD 결정상 후보 분석')).toBeVisible();
  const readiness = page.locator('.solution-mixing-card');
  await expect(page.getByText('부분 구현 · DAG 값 전달')).toBeVisible();
  await expect(page.getByText(/워크플로 엔진은 등록된 노드 사이에 형식과 출처를 확인해 값을 전달할 수 있습니다/)).toBeVisible();
  await expect(readiness.locator('.card-head .simulation-state-pill')).toHaveText('연결 확인 중');
  await expect(readiness.getByText('OpenFOAM · 미설치')).toHaveCount(0);
  releaseStatus();
  await expect(page.getByText('로컬 Python 환경 · PHREEQC')).toBeVisible();
  await expect(readiness.getByText(/혼합기 계산 템플릿 사용 가능 · OpenFOAM 14/)).toBeVisible();
  await expect(readiness.getByText(/실험 조건별 계산은 아직 연결 안 됨/)).toBeVisible();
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
