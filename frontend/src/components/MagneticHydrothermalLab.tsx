import { useEffect, useRef, useState } from "react";
import { Activity, Beaker, Waves } from "lucide-react";
import { api, filmApi, getWorkflow, planWorkflow } from "../api/client";
import { useLanguage } from "../language";
import type { Experiment } from "../types";

const simulationFieldLabels: Record<string, string> = {
  substrate_length_mm: "Substrate length",
  substrate_width_mm: "Substrate width",
  dispensed_volume_ml: "Dispensed solution volume",
  density_kg_m3: "Solution density",
  dynamic_viscosity_pa_s: "Dynamic viscosity",
  nonvolatile_volume_fraction: "Nonvolatile volume fraction",
  solids_volume_fraction: "Nonvolatile volume fraction",
  spin_program: "Spin program",
  drying_temperature_c: "Drying temperature",
  temperature_c: "Drying temperature",
  drying_duration_s: "Drying duration",
  drying_mass_transfer_m_s: "Drying mass-transfer coefficient",
  mass_transfer_m_s: "Drying mass-transfer coefficient",
  solid_molar_volume_m3_mol: "Solid molar volume",
};

export default function MagneticHydrothermalLab({
  experiments = [],
}: {
  experiments?: Experiment[];
}) {
  const { language, t } = useLanguage();
  // 입력 상태는 공정 조건과 모델별 추가 물성으로 나눈다. 실험 기록에서
  // 확인되지 않은 물성은 빈칸으로 남겨 계산 단계에서 추정값처럼 취급하지 않는다.
  const [bar, setBar] = useState({
    bar_length_mm: "",
    bar_diameter_mm: "",
    rpm: "",
    liquid_density_kg_m3: "",
    dynamic_viscosity_pa_s: "",
    liquid_volume_ml: "",
    beaker_inner_diameter_mm: "",
    bottom_clearance_mm: "",
  });
  const [hydro, setHydro] = useState({
    temperature_c: "",
    hold_time_h: "",
    fill_fraction: "",
  });
  const [growthTime, setGrowthTime] = useState(4);
  const [coat, setCoat] = useState({
    substrate_length_mm: "",
    substrate_width_mm: "",
    dispensed_volume_ml: "",
    density_kg_m3: "",
    dynamic_viscosity_pa_s: "",
    rpm: "",
    spin_time_s: "",
    nonvolatile_volume_fraction: "",
    coating_cycles: "",
    substrate_material: "",
    coating_material: "",
  });
  const [mixResult, setMixResult] = useState<any>(null);
  const [hydroResult, setHydroResult] = useState<any>(null);
  const [growthResult, setGrowthResult] = useState<any>(null);
  const [coatResult, setCoatResult] = useState<any>(null);
  const [coatingWorkflow, setCoatingWorkflow] = useState<any[]>([]);
  const [dryResult, setDryResult] = useState<any>(null);
  const [thermalResult, setThermalResult] = useState<any>(null);
  const [prefillResult, setPrefillResult] = useState<any>(null);
  const [solvents, setSolvents] = useState<
    {
      id: string;
      name: string;
      source: string;
      url: string;
      range_k: number[];
    }[]
  >([]);
  const [sourceRunId, setSourceRunId] = useState("");
  const [spinStages, setSpinStages] = useState<
    { rpm: string; duration_s: string }[]
  >([]);
  const [dry, setDry] = useState({
    solvent_id: "",
    second_solvent_id: "",
    solvent_fraction: "",
    solids_volume_fraction: "",
    solid_molar_volume_m3_mol: "",
    temperature_c: "",
    mass_transfer_m_s: "",
    duration_s: "",
  });
  const [thermal, setThermal] = useState({
    ambient_temperature_c: "25",
    anneal_temperature_c: "",
    ramp_rate_c_min: "",
    hold_time_min: "",
    cooling_rate_c_min: "",
    activation_energy_kj_mol: "",
    pre_exponential_s_inv: "",
  });
  const sourceRuns = experiments.filter(
    (run) =>
      !run.demo && run.status !== "planned" && run.status !== "reference",
  );
  const sourceRun =
    sourceRuns.find((run) => String(run.id) === sourceRunId) ?? null;
  const sourceFingerprint = sourceRun
    ? JSON.stringify({
        id: sourceRun.id,
        date: sourceRun.date,
        method_version_id: sourceRun.method_version_id,
        materials: sourceRun.materials,
        steps: sourceRun.steps.map((step) => ({
          name: step.name,
          description: step.description,
          variables: step.variables,
        })),
        results: sourceRun.results,
      })
    : "";
  const mappingRevision = useRef(0);
  // 저장 Run을 고른 경우에만 그 기록을 불러온다. 이 조회는 실험 원본을 수정하지 않는다.
  useEffect(() => {
    void filmApi
      .solvents()
      .then((data) => setSolvents(data.solvents))
      .catch(() => setSolvents([]));
  }, []);
  useEffect(() => {
    if (!sourceRun) return;
    const saved = [
      ...sourceRun.results.map((item) => ({
        name: item.key,
        value: item.value,
        unit: item.unit ?? "",
      })),
      ...sourceRun.steps.flatMap((step) =>
        step.variables.map((item) => ({
          name: item.name,
          value: item.value,
          unit: item.unit ?? "",
        })),
      ),
    ];
    const read = (pattern: RegExp) =>
      saved.find((item) => pattern.test(item.name));
    const numeric = (item: { value: string; unit: string } | undefined) =>
      item ? Number(String(item.value).replace(",", ".")) : NaN;
    const solids = read(
      /(non.?volatile|solid).*(volume.?fraction|vol.?fraction)|^(solids_volume_fraction)$/i,
    );
    const density = read(/(solution|liquid|coating)?.*density/i);
    const viscosity = read(/dynamic.?viscosity|viscosity/i);
    const molarVolume = read(/solid.?molar.?volume/i);
    const hydroTemperature = read(
      /(?:hydrothermal|reaction|synthesis).*temperature/i,
    );
    const hydroDuration = read(
      /(?:hydrothermal|reaction|synthesis).*(?:time|duration)/i,
    );
    const vesselFill = read(
      /(?:vessel|autoclave|reactor).*fill.?fraction|fill.?fraction/i,
    );
    const annealTemperature = read(/(?:anneal|heat.?treatment|thermal).*temperature/i);
    const annealDuration = read(/(?:anneal|heat.?treatment|thermal).*(?:time|duration|hold)/i);
    const annealRamp = read(/(?:anneal|heat.?treatment|thermal).*(?:ramp|heating.?rate)/i);
    const annealCooling = read(/(?:anneal|heat.?treatment|thermal).*(?:cooling.?rate)/i);
    const densityValue = numeric(density);
    const viscosityValue = numeric(viscosity);
    const hydroTemperatureValue = numeric(hydroTemperature);
    const hydroDurationValue = numeric(hydroDuration);
    const fillValue = numeric(vesselFill);
    const annealTemperatureValue = numeric(annealTemperature);
    const annealDurationValue = numeric(annealDuration);
    const annealRampValue = numeric(annealRamp);
    const annealCoolingValue = numeric(annealCooling);
    const barSources: [keyof typeof bar, RegExp][] = [
      ["bar_length_mm", /(?:stirring.?bar|bar).*(?:length|long)/i],
      ["bar_diameter_mm", /(?:stirring.?bar|bar).*(?:diameter|width)/i],
      ["rpm", /(?:stirring|mixing|bar).*(?:speed|rpm)/i],
      ["liquid_density_kg_m3", /(?:liquid|solution).*(?:density)/i],
      ["dynamic_viscosity_pa_s", /(?:dynamic)?.*viscosity/i],
      ["liquid_volume_ml", /(?:liquid|solution|working).*(?:volume)/i],
      ["beaker_inner_diameter_mm", /(?:beaker|vessel).*(?:inner)?.*(?:diameter)/i],
      ["bottom_clearance_mm", /(?:bottom|bar).*(?:clearance|gap)/i],
    ];
    const hydroTemperatureUnit = hydroTemperature?.unit.trim().toLowerCase();
    const hydroDurationUnit = hydroDuration?.unit.trim().toLowerCase();
    const annealTemperatureUnit = annealTemperature?.unit.trim().toLowerCase();
    const annealDurationUnit = annealDuration?.unit.trim().toLowerCase();
    const annealRampUnit = annealRamp?.unit.trim().toLowerCase().replace(/\s/g, "");
    const annealCoolingUnit = annealCooling?.unit.trim().toLowerCase().replace(/\s/g, "");
    setHydro((previous) => ({
      ...previous,
      temperature_c:
        hydroTemperature &&
        Number.isFinite(hydroTemperatureValue) &&
        /^(?:°?c|k)$/.test(hydroTemperatureUnit ?? "")
          ? String(hydroTemperatureUnit === "k" ? hydroTemperatureValue - 273.15 : hydroTemperatureValue)
          : "",
      hold_time_h:
        hydroDuration &&
        Number.isFinite(hydroDurationValue) &&
        /^(?:h|hr|hour|hours|min|minute|minutes|s|sec|second|seconds|d|day|days)$/.test(hydroDurationUnit ?? "")
          ? String(
              /^(?:min|minute|minutes)$/.test(hydroDurationUnit ?? "")
                ? hydroDurationValue / 60
                : /^(?:s|sec|second|seconds)$/.test(hydroDurationUnit ?? "")
                  ? hydroDurationValue / 3600
                  : /^(?:d|day|days)$/.test(hydroDurationUnit ?? "")
                    ? hydroDurationValue * 24
                    : hydroDurationValue,
            )
          : "",
      fill_fraction:
        vesselFill &&
        Number.isFinite(fillValue) &&
        (vesselFill.unit.includes("%") || /^(?:fraction|ratio|0.?1)?$/i.test(vesselFill.unit.trim()))
          ? String(vesselFill.unit.includes("%") ? fillValue / 100 : fillValue)
          : "",
    }));
    setThermal((previous) => ({
      ...previous,
      anneal_temperature_c:
        annealTemperature &&
        Number.isFinite(annealTemperatureValue) &&
        /^(?:°?c|k)$/.test(annealTemperatureUnit ?? "")
          ? String(annealTemperatureUnit === "k" ? annealTemperatureValue - 273.15 : annealTemperatureValue)
          : "",
      hold_time_min:
        annealDuration &&
        Number.isFinite(annealDurationValue) &&
        /^(?:h|hr|hour|hours|min|minute|minutes|s|sec|second|seconds)$/.test(annealDurationUnit ?? "")
          ? String(
              /^(?:h|hr|hour|hours)$/.test(annealDurationUnit ?? "")
                ? annealDurationValue * 60
                : /^(?:s|sec|second|seconds)$/.test(annealDurationUnit ?? "")
                  ? annealDurationValue / 60
                  : annealDurationValue,
            )
          : "",
      ramp_rate_c_min:
        annealRamp &&
        Number.isFinite(annealRampValue) &&
        /^(?:°?c|celsius)\/min(?:ute)?$/.test(annealRampUnit ?? "")
          ? String(annealRampValue)
          : annealRamp && /immediate|instant|즉시|바로/i.test(annealRamp.value)
            ? "0"
            : "",
      cooling_rate_c_min:
        annealCooling &&
        Number.isFinite(annealCoolingValue) &&
        /^(?:°?c|celsius)\/min(?:ute)?$/.test(annealCoolingUnit ?? "")
          ? String(annealCoolingValue)
          : "",
    }));
    setBar((previous) => {
      const mapped = { ...previous };
      for (const [key, pattern] of barSources) {
        const value = read(pattern);
        if (!value || !Number.isFinite(numeric(value))) {
          mapped[key] = "";
          continue;
        }
        const amount = numeric(value);
        const unit = value.unit.toLowerCase().replace(/\s/g, "").replace(/³/g, "3");
        const factor = key.endsWith("_mm") && unit === "mm" ? 1
          : key.endsWith("_mm") && unit === "cm" ? 10
          : key.endsWith("_mm") && (unit === "um" || unit === "µm") ? 0.001
          : key === "rpm" && unit === "rpm" ? 1
          : key === "liquid_volume_ml" && unit === "ml" ? 1
          : key === "liquid_volume_ml" && unit === "l" ? 1000
          : key === "liquid_density_kg_m3" && unit === "kg/m3" ? 1
          : key === "liquid_density_kg_m3" && (unit === "g/cm3" || unit === "g/ml") ? 1000
          : key === "dynamic_viscosity_pa_s" && (unit === "pa·s" || unit === "pa.s") ? 1
          : key === "dynamic_viscosity_pa_s" && (unit === "mpa·s" || unit === "mpa.s") ? 0.001
          : 0;
        mapped[key] = factor > 0 ? String(amount * factor) : "";
      }
      return mapped;
    });
    setCoat((previous) => ({
      ...previous,
      nonvolatile_volume_fraction:
        solids && Number.isFinite(numeric(solids))
          ? String(numeric(solids) / (solids.unit.includes("%") ? 100 : 1))
          : "",
      density_kg_m3:
        density && Number.isFinite(densityValue)
          ? String(
              density.unit.toLowerCase().includes("g/cm")
                ? densityValue * 1000
                : densityValue,
            )
          : "",
      dynamic_viscosity_pa_s:
        viscosity && Number.isFinite(viscosityValue)
          ? String(
              viscosity.unit.toLowerCase().includes("mpa")
                ? viscosityValue / 1000
                : viscosityValue,
            )
          : "",
    }));
    setDry((previous) => ({
      ...previous,
      solids_volume_fraction:
        solids && Number.isFinite(numeric(solids))
          ? String(numeric(solids) / (solids.unit.includes("%") ? 100 : 1))
          : "",
      solid_molar_volume_m3_mol:
        molarVolume && Number.isFinite(numeric(molarVolume))
          ? String(numeric(molarVolume))
          : "",
    }));
  }, [sourceFingerprint]);
  const [substrateContext, setSubstrateContext] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  // 각 카드의 단일 실행 경계: 입력을 API 계약 단위로 변환하고 모델별 결과를 분리한다.
  const run = async (
    kind: "mix" | "hydro" | "growth" | "coat" | "dry" | "thermal",
  ) => {
    setError("");
    if (
      kind === "hydro" &&
      [hydro.temperature_c, hydro.hold_time_h, hydro.fill_fraction].some(
        (value) => !value.trim() || !Number.isFinite(Number(value)),
      )
    ) {
      setError(
        t("Hydrothermal temperature, hold time, and recorded vessel fill fraction are needed."),
      );
      return;
    }
    if (
      kind === "mix" &&
      [
        bar.bar_length_mm,
        bar.bar_diameter_mm,
        bar.rpm,
        bar.liquid_density_kg_m3,
        bar.dynamic_viscosity_pa_s,
      ].some(
        (value) =>
          !value.trim() || !Number.isFinite(Number(value)) || Number(value) <= 0,
      )
    ) {
      setError(
        t("Stir-bar length, diameter, actual speed, and known liquid density and viscosity are required for these descriptors."),
      );
      return;
    }
    if (
      kind === "coat" &&
      (!Number.isInteger(Number(coat.coating_cycles)) || Number(coat.coating_cycles) < 1)
    ) {
      setError(
        t("Enter the recorded number of coating cycles, or select a run that contains it."),
      );
      return;
    }
    if (
      kind === "thermal" &&
      [thermal.anneal_temperature_c, thermal.ramp_rate_c_min, thermal.hold_time_min].some(
        (value) => !value.trim() || !Number.isFinite(Number(value)),
      )
    ) {
      setError(
        t("Enter the recorded heat-treatment temperature, ramp rate, and hold time; use 0 only for a recorded immediate ramp."),
      );
      return;
    }
    setBusy(kind);
    try {
      if (kind === "mix")
        setMixResult(
          await api.magneticStirBar(
            Object.fromEntries(
              Object.entries(bar).map(([key, value]) => [
                key,
                value.trim() ? Number(value) : null,
              ]),
            ),
          ),
        );
      if (kind === "hydro")
        setHydroResult(
          await api.hydrothermalWaterState({
            temperature_c: Number(hydro.temperature_c),
            hold_time_h: Number(hydro.hold_time_h),
            fill_fraction: Number(hydro.fill_fraction),
            substrate_context: substrateContext,
          }),
        );
      if (kind === "growth")
        setGrowthResult(
          await api.hydrothermalGrowthReference({ time_h: growthTime }),
        );
      if (kind === "coat")
        setCoatResult(
          await api.spinCoating({
            ...coat,
            substrate_length_mm: Number(coat.substrate_length_mm),
            substrate_width_mm: Number(coat.substrate_width_mm),
            dispensed_volume_ml: Number(coat.dispensed_volume_ml),
            density_kg_m3: Number(coat.density_kg_m3),
            dynamic_viscosity_pa_s: Number(coat.dynamic_viscosity_pa_s),
            rpm: Number(coat.rpm),
            spin_time_s: Number(coat.spin_time_s),
            nonvolatile_volume_fraction: coat.nonvolatile_volume_fraction.trim()
              ? Number(coat.nonvolatile_volume_fraction)
              : undefined,
            coating_cycles: Number(coat.coating_cycles),
            spin_program: spinStages.map((stage) => ({
              rpm: Number(stage.rpm),
              duration_s: Number(stage.duration_s),
            })),
            coating_material: sourceRun
              ? `${sourceRun.name} · ${sourceRun.materials.map((m) => m.name).join(", ")}`
              : coat.coating_material,
            ...(sourceRun ? { source_experiment_id: sourceRun.id } : {}),
          }),
        );
      if (kind === "dry")
        setDryResult(
          await filmApi.drying({
            wet_thickness_um: Number(
              coatResult?.results?.end_of_spin_wet_thickness_um,
            ),
            solids_volume_fraction: Number(dry.solids_volume_fraction),
            solid_molar_volume_m3_mol: Number(dry.solid_molar_volume_m3_mol),
            solvents: dry.second_solvent_id
              ? [
                  {
                    solvent_id: dry.solvent_id,
                    volume_fraction: Number(dry.solvent_fraction),
                  },
                  {
                    solvent_id: dry.second_solvent_id,
                    volume_fraction: 1 - Number(dry.solvent_fraction),
                  },
                ]
              : [{ solvent_id: dry.solvent_id, volume_fraction: 1 }],
            temperature_c: Number(dry.temperature_c),
            mass_transfer_m_s: Number(dry.mass_transfer_m_s),
            duration_s: Number(dry.duration_s),
          }),
        );
      if (kind === "thermal") {
        const payload: any = {
          ambient_temperature_c: Number(thermal.ambient_temperature_c),
          anneal_temperature_c: Number(thermal.anneal_temperature_c),
          ramp_rate_c_min: Number(thermal.ramp_rate_c_min),
          hold_time_min: Number(thermal.hold_time_min),
        };
        if (thermal.cooling_rate_c_min)
          payload.cooling_rate_c_min = Number(thermal.cooling_rate_c_min);
        if (thermal.activation_energy_kj_mol && thermal.pre_exponential_s_inv) {
          payload.activation_energy_kj_mol = Number(
            thermal.activation_energy_kj_mol,
          );
          payload.pre_exponential_s_inv = Number(thermal.pre_exponential_s_inv);
        }
        setThermalResult(await filmApi.thermalCycle(payload));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  };
  const applyPrefill = (result: any, run: Experiment) => {
    setPrefillResult(result);
    const values = result.simulation_inputs ?? {};
    setCoat((previous) => ({
      ...previous,
      substrate_length_mm:
        values.substrate_length_mm == null
          ? ""
          : String(values.substrate_length_mm),
      substrate_width_mm:
        values.substrate_width_mm == null
          ? ""
          : String(values.substrate_width_mm),
      dispensed_volume_ml:
        values.dispensed_volume_ml == null
          ? ""
          : String(values.dispensed_volume_ml),
      density_kg_m3:
        values.density_kg_m3 == null ? "" : String(values.density_kg_m3),
      dynamic_viscosity_pa_s:
        values.dynamic_viscosity_pa_s == null
          ? ""
          : String(values.dynamic_viscosity_pa_s),
      nonvolatile_volume_fraction:
        values.nonvolatile_volume_fraction == null
          ? ""
          : String(values.nonvolatile_volume_fraction),
      coating_cycles: String(values.coating_cycles ?? ""),
      coating_material: `${run.name} · ${run.materials.map((m) => m.name).join(", ")}`,
    }));
    setSpinStages(
      Array.isArray(values.spin_program)
        ? values.spin_program.map((item: any) => ({
            rpm: String(item.rpm),
            duration_s: String(item.duration_s),
          }))
        : [],
    );
    setDry((previous) => ({
      ...previous,
      solvent_id: values.solvent_id ?? "",
      second_solvent_id: values.second_solvent_id ?? "",
      solvent_fraction:
        values.solvent_fraction == null ? "" : String(values.solvent_fraction),
      solids_volume_fraction:
        values.solids_volume_fraction == null
          ? ""
          : String(values.solids_volume_fraction),
      solid_molar_volume_m3_mol:
        values.solid_molar_volume_m3_mol == null
          ? ""
          : String(values.solid_molar_volume_m3_mol),
      temperature_c:
        values.drying_temperature_c == null
          ? ""
          : String(values.drying_temperature_c),
      mass_transfer_m_s:
        values.drying_mass_transfer_m_s == null
          ? ""
          : String(values.drying_mass_transfer_m_s),
      duration_s:
        values.drying_duration_s == null
          ? ""
          : String(values.drying_duration_s),
    }));
    setCoatResult(null);
    setDryResult(null);
    setThermalResult(null);
  };
  // Gemma는 저장된 기록의 원본 경로를 연결한다. 수치 변환, 누락 입력 판정,
  // 다음 단계 실행 여부는 서버의 결정론적 검증 결과만 사용한다.
  const autoFillCoating = async () => {
    if (!sourceRun) return;
    const run = sourceRun;
    const revision = ++mappingRevision.current;
    setError("");
    setBusy("prefill");
    try {
      const result = await filmApi.prefill(
        run.id,
        coat.coating_cycles.trim() ? Number(coat.coating_cycles) : undefined,
      );
      if (revision !== mappingRevision.current) return;
      applyPrefill(result, run);
    } catch (e) {
      if (revision === mappingRevision.current)
        setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (revision === mappingRevision.current) setBusy("");
    }
  };
  useEffect(() => {
    if (!sourceRun) {
      mappingRevision.current += 1;
      setPrefillResult(null);
      setCoat((previous) => ({
        ...previous,
        substrate_length_mm: "",
        substrate_width_mm: "",
        dispensed_volume_ml: "",
        density_kg_m3: "",
        dynamic_viscosity_pa_s: "",
        nonvolatile_volume_fraction: "",
        coating_material: "",
      }));
      setSpinStages([]);
      setDry((previous) => ({
        ...previous,
        solvent_id: "",
        second_solvent_id: "",
        solvent_fraction: "",
        solids_volume_fraction: "",
        solid_molar_volume_m3_mol: "",
        temperature_c: "",
        mass_transfer_m_s: "",
        duration_s: "",
      }));
      setCoatResult(null);
      setDryResult(null);
      setThermalResult(null);
      return;
    }
    void autoFillCoating();
  }, [sourceFingerprint]);
  const dependencyFor = (field: string) =>
    prefillResult?.dependency_plan?.find((entry: any) => entry.field === field);
  // 백엔드 필드 ID는 계산 계약으로 유지하고, 화면에서는 번역 가능한 이름으로 보여준다.
  const fieldLabel = (field: string) =>
    t(simulationFieldLabels[field] ?? field);
  const runCoatingWorkflow = async () => {
    setError("");
    setBusy("workflow");
    setCoatingWorkflow([]);
    const stages: any[] = [];
    let spinOutput: any = null;
    let dryingInputs: Record<string, unknown> | undefined;
    let thermalInputs: Record<string, unknown> | undefined;
    // 저장 실험에서는 planner가 기록된 입력으로 durable DAG를 만들고,
    // Worker가 각 모델을 실행·저장한 뒤 typed output을 다음 모델로 전달한다.
    if (sourceRun?.topic_id) {
      const spinInputs={
        substrate_length_mm:Number(coat.substrate_length_mm),
        substrate_width_mm:Number(coat.substrate_width_mm),
        dispensed_volume_ml:Number(coat.dispensed_volume_ml),
        density_kg_m3:Number(coat.density_kg_m3),
        dynamic_viscosity_pa_s:Number(coat.dynamic_viscosity_pa_s),
        nonvolatile_volume_fraction:coat.nonvolatile_volume_fraction.trim()?Number(coat.nonvolatile_volume_fraction):undefined,
        coating_cycles:Number(coat.coating_cycles),
        spin_program:spinStages.map(stage=>({rpm:Number(stage.rpm),duration_s:Number(stage.duration_s)})),
      };
      const dryingTouched=Boolean(dry.solvent_id||dry.second_solvent_id||dry.solids_volume_fraction||dry.solid_molar_volume_m3_mol||dry.temperature_c||dry.mass_transfer_m_s||dry.duration_s);
      const processStepIds={
        spin:sourceRun.steps.find(step=>/spin|coat|회전|코팅/i.test(step.name))?.id??null,
        drying:sourceRun.steps.find(step=>/dry|건조/i.test(step.name))?.id??null,
        thermal:sourceRun.steps.find(step=>/anneal|heat|thermal|열처리|가열/i.test(step.name))?.id??null,
        stirring:sourceRun.steps.find(step=>/stir|mix|교반|혼합/i.test(step.name))?.id??null,
      };
      const dryingDraft=dryingTouched?{
        solids_volume_fraction:dry.solids_volume_fraction.trim()?Number(dry.solids_volume_fraction):undefined,
        solid_molar_volume_m3_mol:dry.solid_molar_volume_m3_mol.trim()?Number(dry.solid_molar_volume_m3_mol):undefined,
        solvents:dry.second_solvent_id&&dry.solvent_fraction.trim()?[{solvent_id:dry.solvent_id,volume_fraction:Number(dry.solvent_fraction)},{solvent_id:dry.second_solvent_id,volume_fraction:1-Number(dry.solvent_fraction)}]:dry.solvent_id?[{solvent_id:dry.solvent_id,volume_fraction:1}]:undefined,
        temperature_c:dry.temperature_c.trim()?Number(dry.temperature_c):undefined,
        mass_transfer_m_s:dry.mass_transfer_m_s.trim()?Number(dry.mass_transfer_m_s):undefined,
        duration_s:dry.duration_s.trim()?Number(dry.duration_s):undefined,
      }:undefined;
      const thermalTouched=Boolean(thermal.anneal_temperature_c||thermal.ramp_rate_c_min||thermal.hold_time_min);
      const thermalDraft=thermalTouched?{
        ambient_temperature_c:Number(thermal.ambient_temperature_c),
        anneal_temperature_c:thermal.anneal_temperature_c.trim()?Number(thermal.anneal_temperature_c):undefined,
        ramp_rate_c_min:thermal.ramp_rate_c_min.trim()?Number(thermal.ramp_rate_c_min):undefined,
        hold_time_min:thermal.hold_time_min.trim()?Number(thermal.hold_time_min):undefined,
        ...(thermal.cooling_rate_c_min.trim()?{cooling_rate_c_min:Number(thermal.cooling_rate_c_min)}:{}),
      }:undefined;
      const estimatedProperties=prefillResult?.property_estimate;
      const keepRecordedEstimate=Boolean(estimatedProperties
        && Math.abs(Number(coat.density_kg_m3)-estimatedProperties.density_kg_m3)<1e-8
        && Math.abs(Number(coat.dynamic_viscosity_pa_s)-estimatedProperties.dynamic_viscosity_pa_s)<1e-12);
      // 기록된 바 길이·지름·RPM만으로 지표를 만들고, 물성이 비어 있을 때에만
      // 같은 저장 재료에서 재계산되는 screening 물성을 typed DAG handoff로 받는다.
      const barHasGeometryAndSpeed=[bar.bar_length_mm,bar.bar_diameter_mm,bar.rpm].every(value=>
        value.trim()&&Number.isFinite(Number(value))&&Number(value)>0);
      const recordedBarDensity=bar.liquid_density_kg_m3.trim()?Number(bar.liquid_density_kg_m3):undefined;
      const recordedBarViscosity=bar.dynamic_viscosity_pa_s.trim()?Number(bar.dynamic_viscosity_pa_s):undefined;
      const estimateBarProperties=Boolean(estimatedProperties&&!recordedBarDensity&&!recordedBarViscosity);
      const stirBarDraft=barHasGeometryAndSpeed&&(estimateBarProperties||(recordedBarDensity&&recordedBarViscosity))?{
        bar_length_mm:Number(bar.bar_length_mm),bar_diameter_mm:Number(bar.bar_diameter_mm),rpm:Number(bar.rpm),
        liquid_density_kg_m3:recordedBarDensity??Number(estimatedProperties?.density_kg_m3),
        dynamic_viscosity_pa_s:recordedBarViscosity??Number(estimatedProperties?.dynamic_viscosity_pa_s),
        ...(bar.liquid_volume_ml.trim()?{liquid_volume_ml:Number(bar.liquid_volume_ml)}:{}),
        ...(bar.beaker_inner_diameter_mm.trim()?{beaker_inner_diameter_mm:Number(bar.beaker_inner_diameter_mm)}:{}),
        ...(bar.bottom_clearance_mm.trim()?{bottom_clearance_mm:Number(bar.bottom_clearance_mm)}:{}),
      }:undefined;
      const planning={topic_id:sourceRun.topic_id,experiment_id:sourceRun.id,goal:"spin coating process simulation and film drying",
        simulation_inputs:{spin:spinInputs,...(keepRecordedEstimate?{use_recorded_solvent_estimate:true}:{}),...(estimateBarProperties?{use_recorded_solvent_estimate_for_stirring:true}:{}),...(dryingDraft?{drying:dryingDraft}:{}),...(thermalDraft?{thermal:thermalDraft}:{}),...(stirBarDraft?{stir_bar:stirBarDraft}:{}),process_step_ids:processStepIds}};
      try {
        const preview=await planWorkflow(planning);
        if ("workflow" in preview) throw new Error("계획 미리보기 응답 형식이 올바르지 않습니다.");
        if (!preview.executable) {
          stages.push({name:"스핀 코팅",status:"needs_input",missing:preview.missing_inputs});
          setCoatingWorkflow(stages);setBusy("");return;
        }
        const queued=await planWorkflow({...planning,enqueue:true});
        if (!("workflow" in queued) || !queued.workflow) throw new Error("DAG 작업을 대기열에 넣지 못했습니다.");
        let workflow=queued.workflow;
        stages.push(...workflow.nodes.filter(node=>node.tool_id.startsWith("coating.")||node.tool_id==="mixing.magnetic_stir_bar.v1").map(node=>({
          name:node.tool_id==="coating.solvent.matrix.v1"?t("Estimated solvent density and viscosity"):node.tool_id==="coating.spin.ebp.v1"?t("Spin coating"):node.tool_id==="coating.drying.solvent.v1"?t("Drying"):node.tool_id==="mixing.magnetic_stir_bar.v1"?t("Magnetic stir-bar characterization"):t("Thermal profile"),
          status:"waiting",
        })));
        setCoatingWorkflow([...stages]);
        // 여러 Worker 단계가 직렬 실행될 수 있어 10초 제한으로 완료값을 놓치지 않도록 조회한다.
        for (let attempt=0;attempt<120&&!(["COMPLETED","PARTIAL","FAILED","CANCELLED","REQUIRES_REVIEW"].includes(workflow.status));attempt++) {
          await new Promise(resolve=>window.setTimeout(resolve,500));
          workflow=await getWorkflow(workflow.id,sourceRun.topic_id);
        }
        // 대기 중 행을 완료 결과 행으로 교체해 동일 단계가 중복되어 보이지 않게 한다.
        stages.length=0;
        for (const node of workflow.nodes) {
          const result=(node.output as any)?.result;
          if (node.tool_id==="coating.spin.ebp.v1"&&result) {
            spinOutput=result;setCoatResult(result);
            stages.push({name:t("Spin coating"),status:node.status==="COMPLETED"?"completed":"blocked",
              result:node.status==="COMPLETED"?`${result.results.end_of_spin_wet_thickness_um.toPrecision(4)} μm · ${t("Estimated wet-film thickness")}`:node.error});
          } else if (node.tool_id==="coating.drying.solvent.v1"&&result) {
            setDryResult(result);
            stages.push({name:t("Drying"),status:node.status==="COMPLETED"?"completed":"blocked",
              result:node.status==="COMPLETED"?`${result.results.nominal_nonvolatile_thickness_um.toPrecision(4)} μm · ${t("Estimated nominal dry-film thickness")}`:node.error});
          } else if (node.tool_id==="coating.thermal.profile.v1"&&result) {
            setThermalResult(result);
            stages.push({name:t("Thermal profile"),status:node.status==="COMPLETED"?"completed":"blocked",
              result:node.status==="COMPLETED"?`${result.results.total_cycle_min.toPrecision(4)} min · ${t("Programmed thermal-cycle duration")}`:node.error});
          } else if (node.tool_id==="coating.solvent.matrix.v1"&&result) {
            const density=result.properties?.density_kg_m3;
            const viscosity=result.properties?.dynamic_viscosity_pa_s;
            stages.push({name:t("Estimated solvent density and viscosity"),status:node.status==="COMPLETED"?"completed":"blocked",
              result:node.status==="COMPLETED"?`${density.toPrecision(4)} kg/m³ · ${(viscosity*1000).toPrecision(4)} mPa·s · ${t("Screening estimate")}`:node.error});
          } else if (node.tool_id==="mixing.magnetic_stir_bar.v1"&&result) {
            const values=result.results??{};
            stages.push({name:t("Magnetic stir-bar characterization"),status:node.status==="COMPLETED"?"completed":"blocked",
              result:node.status==="COMPLETED"?`${Number(values.bar_tip_speed_m_s).toPrecision(4)} m/s · Re ${Number(values.bar_length_reynolds_number).toPrecision(4)} · Fr ${Number(values.bar_length_froude_number).toPrecision(4)}`:node.error});
          } else if (node.tool_id.startsWith("coating.")||node.tool_id==="mixing.magnetic_stir_bar.v1") {
            const name=node.tool_id==="coating.solvent.matrix.v1"?t("Estimated solvent density and viscosity"):node.tool_id==="coating.spin.ebp.v1"?t("Spin coating"):node.tool_id==="coating.drying.solvent.v1"?t("Drying"):node.tool_id==="mixing.magnetic_stir_bar.v1"?t("Magnetic stir-bar characterization"):t("Thermal profile");
            stages.push({name,status:["QUEUED","RUNNING","WAITING_FOR_CACHE"].includes(node.status)?"waiting":"blocked",reason:node.error||undefined});
          }
        }
        if (preview.missing_inputs.length) stages.push({name:"다음 단계에 필요한 입력",status:"needs_input",missing:preview.missing_inputs});
        if (!["COMPLETED","PARTIAL"].includes(workflow.status)) stages.push({name:"DAG 실행 상태",status:"waiting",reason:`${workflow.status} · ${workflow.error||"Worker 처리 대기"}`});
        setCoatingWorkflow(stages.map(stage=>({...stage})));setBusy("");return;
      } catch (e) {
        setError(e instanceof Error?e.message:String(e));setBusy("");return;
      }
    }
    const spinRequired = [
      "substrate_length_mm",
      "substrate_width_mm",
      "dispensed_volume_ml",
      "density_kg_m3",
      "dynamic_viscosity_pa_s",
    ] as const;
    const missingSpin = spinRequired.filter(
      (key) =>
        !String(coat[key] ?? "").trim() ||
        !Number.isFinite(Number(coat[key])) ||
        Number(coat[key]) <= 0,
    );
    const missingProgram = spinStages.some(
      (stage) =>
        !Number.isFinite(Number(stage.rpm)) ||
        Number(stage.rpm) <= 0 ||
        !Number.isFinite(Number(stage.duration_s)) ||
        Number(stage.duration_s) <= 0,
    );
    const missingCycles =
      !Number.isInteger(Number(coat.coating_cycles)) || Number(coat.coating_cycles) < 1;
    if (missingSpin.length || missingProgram || missingCycles) {
      stages.push({
        name: "스핀 코팅",
        status: "needs_input",
        missing: [
          ...missingSpin,
          ...(missingCycles ? ["coating_cycles"] : []),
          ...(missingProgram ? ["spin_program"] : []),
        ],
      });
    } else {
      try {
        spinOutput = await api.spinCoating({
          ...coat,
          substrate_length_mm: Number(coat.substrate_length_mm),
          substrate_width_mm: Number(coat.substrate_width_mm),
          dispensed_volume_ml: Number(coat.dispensed_volume_ml),
          density_kg_m3: Number(coat.density_kg_m3),
          dynamic_viscosity_pa_s: Number(coat.dynamic_viscosity_pa_s),
          nonvolatile_volume_fraction: coat.nonvolatile_volume_fraction.trim()
            ? Number(coat.nonvolatile_volume_fraction)
            : undefined,
          coating_cycles: Number(coat.coating_cycles),
          spin_program: spinStages.map((stage) => ({
            rpm: Number(stage.rpm),
            duration_s: Number(stage.duration_s),
          })),
          coating_material: sourceRun
            ? `${sourceRun.name} · ${sourceRun.materials.map((m) => m.name).join(", ")}`
            : coat.coating_material,
          ...(sourceRun ? { source_experiment_id: sourceRun.id } : {}),
        });
        if (prefillResult?.property_estimate)
          spinOutput = {
            ...spinOutput,
            input_property_estimate: prefillResult.property_estimate,
          };
        setCoatResult(spinOutput);
        stages.push({
          name: "스핀 코팅",
          status: "completed",
          result: `${spinOutput.results.end_of_spin_wet_thickness_um.toPrecision(4)} μm 습윤막`,
        });
      } catch (e) {
        stages.push({
          name: "스핀 코팅",
          status: "blocked",
          reason: e instanceof Error ? e.message : String(e),
        });
      }
    }
    if (!spinOutput) {
      stages.push({
        name: "용매 건조",
        status: "waiting",
        reason: "스핀 코팅 결과가 있어야 습윤막 두께를 전달할 수 있습니다.",
      });
    } else {
      const dryRequired = [
        "solids_volume_fraction",
        "solid_molar_volume_m3_mol",
        "temperature_c",
        "mass_transfer_m_s",
        "duration_s",
      ] as const;
      const missingDry: string[] = dryRequired.filter(
        (key) =>
          !String(dry[key] ?? "").trim() ||
          !Number.isFinite(Number(dry[key])) ||
          Number(dry[key]) <= 0,
      );
      if (!dry.solvent_id) missingDry.push("solvent_id");
      if (dry.second_solvent_id && (!dry.solvent_fraction.trim() || !Number.isFinite(Number(dry.solvent_fraction)) || Number(dry.solvent_fraction) <= 0 || Number(dry.solvent_fraction) >= 1)) {
        missingDry.push("solvent_fraction");
      }
      if (missingDry.length) {
        stages.push({
          name: "용매 건조",
          status: "needs_input",
          missing: missingDry,
        });
      } else {
        try {
          dryingInputs = {
            solids_volume_fraction: Number(dry.solids_volume_fraction),
            solid_molar_volume_m3_mol: Number(dry.solid_molar_volume_m3_mol),
            solvents: dry.second_solvent_id
              ? [
                  {
                    solvent_id: dry.solvent_id,
                    volume_fraction: Number(dry.solvent_fraction),
                  },
                  {
                    solvent_id: dry.second_solvent_id,
                    volume_fraction: 1 - Number(dry.solvent_fraction),
                  },
                ]
              : [{ solvent_id: dry.solvent_id, volume_fraction: 1 }],
            temperature_c: Number(dry.temperature_c),
            mass_transfer_m_s: Number(dry.mass_transfer_m_s),
            duration_s: Number(dry.duration_s),
          };
          const dryOutput = await filmApi.drying({
            wet_thickness_um: spinOutput.results.end_of_spin_wet_thickness_um,
            ...dryingInputs,
          } as any);
          setDryResult(dryOutput);
          stages.push({
            name: "용매 건조",
            status: "completed",
            result: `${dryOutput.results.nominal_nonvolatile_thickness_um.toPrecision(4)} μm 명목 건조막`,
          });
        } catch (e) {
          stages.push({
            name: "용매 건조",
            status: "unsupported",
            reason: e instanceof Error ? e.message : String(e),
          });
        }
      }
    }
    const missingThermal = [
      ...(!thermal.anneal_temperature_c.trim() || !Number.isFinite(Number(thermal.anneal_temperature_c)) ? ["anneal_temperature_c"] : []),
      ...(!thermal.ramp_rate_c_min.trim() || !Number.isFinite(Number(thermal.ramp_rate_c_min)) || Number(thermal.ramp_rate_c_min) < 0 ? ["ramp_rate_c_min"] : []),
      ...(!thermal.hold_time_min.trim() || !Number.isFinite(Number(thermal.hold_time_min)) || Number(thermal.hold_time_min) <= 0 ? ["hold_time_min"] : []),
    ];
    if (missingThermal.length) {
      stages.push({
        name: "열처리 일정",
        status: "needs_input",
        missing: missingThermal,
      });
    } else {
      try {
        // 건조 온도와 시간을 어닐링 조건으로 재사용하지 않는다. 열처리 공정에 기록된 값만 적용한다.
        thermalInputs = {
          ambient_temperature_c: Number(thermal.ambient_temperature_c),
          anneal_temperature_c: Number(thermal.anneal_temperature_c),
          ramp_rate_c_min: Number(thermal.ramp_rate_c_min),
          hold_time_min: Number(thermal.hold_time_min),
          ...(thermal.cooling_rate_c_min
            ? { cooling_rate_c_min: Number(thermal.cooling_rate_c_min) }
            : {}),
        };
        const heat = await filmApi.thermalCycle(thermalInputs as any);
        setThermalResult(heat);
        stages.push({
          name: "열처리 일정",
          status: "completed",
          result: `${heat.results.total_cycle_min.toPrecision(4)}분 온도 프로파일`,
        });
      } catch (e) {
        stages.push({
          name: "열처리 일정",
          status: "blocked",
          reason: e instanceof Error ? e.message : String(e),
        });
      }
    }
    // 저장 결과는 클라이언트 미리보기 값을 신뢰하지 않고 서버가 같은 입력으로 다시 계산한다.
    if (sourceRun && spinOutput) {
      try {
        const saved = await filmApi.saveRun(sourceRun.id, {
          property_estimate: prefillResult?.property_estimate ?? null,
          chemistry_estimate: prefillResult?.chemistry_estimate ?? null,
          process_step_ids: {
            spin: sourceRun.steps.find((step) => /spin|coat|회전|코팅/i.test(step.name))?.id ?? null,
            drying: sourceRun.steps.find((step) => /dry|건조/i.test(step.name))?.id ?? null,
            thermal: sourceRun.steps.find((step) => /anneal|heat|thermal|열처리|가열/i.test(step.name))?.id ?? null,
          },
          spin: {
            substrate_length_mm: Number(coat.substrate_length_mm),
            substrate_width_mm: Number(coat.substrate_width_mm),
            dispensed_volume_ml: Number(coat.dispensed_volume_ml),
            density_kg_m3: Number(coat.density_kg_m3),
            dynamic_viscosity_pa_s: Number(coat.dynamic_viscosity_pa_s),
            nonvolatile_volume_fraction: coat.nonvolatile_volume_fraction.trim()
              ? Number(coat.nonvolatile_volume_fraction)
              : undefined,
            coating_cycles: Number(coat.coating_cycles),
            spin_program: spinStages.map((stage) => ({
              rpm: Number(stage.rpm),
              duration_s: Number(stage.duration_s),
            })),
          },
          ...(dryingInputs ? { drying: dryingInputs } : {}),
          ...(thermalInputs ? { thermal: thermalInputs } : {}),
        });
        stages.push({
          name: "연구 주제 기록 저장",
          status: "completed",
          result: `시뮬레이션 #${saved.id}`,
        });
      } catch (e) {
        stages.push({
          name: "연구 주제 기록 저장",
          status: "blocked",
          reason: e instanceof Error ? e.message : String(e),
        });
      }
    }
    setCoatingWorkflow(stages);
    setBusy("");
  };
  const field = (label: string, key: keyof typeof bar, unit: string) => (
    <label className="simulation-param" key={key}>
      <span>
        {t(label)} <small>{unit}</small>
      </span>
      <input
        type="number"
        min="0"
        step="any"
        value={bar[key]}
        onChange={(e) => setBar({ ...bar, [key]: e.target.value })}
      />
    </label>
  );
  return (
    // 모델별 패널을 한 화면에 두되, 실제로 이어지는 코팅→건조→열처리 흐름은
    // 앞 단계의 계산 출력이 존재할 때만 다음 단계가 사용할 수 있다.
    <section className="card magnetic-hydrothermal-lab">
      <div className="card-head">
        <div>
          <div className="card-title">
            <Waves size={16} />
            {t("Magnetic stirring · general liquid tool")}
          </div>
          <div className="card-sub">
            {t(
              "Separates magnetic-bar descriptors from impeller CFD. Enter the bar actual rotation speed when known.",
            )}
          </div>
        </div>
        <span className="simulation-state-pill partial-pill">
          {t("CHARACTERIZATION")}
        </span>
      </div>
      <div className="simulation-model-grid">
        <article className="simulation-model-card coating-model-card">
          <h3>{t("Thin-film coating · spin coating")}</h3>
          <p>
            {t(
              "Emslie–Bonner–Peck rotating-disk estimate. Suitable as an initial liquid-film estimate for solution coating; dry-film thickness remains an approximation.",
            )}
          </p>
          {sourceRuns.length === 0 && (
            <p className="simulation-caveat">
              {t(
                "No saved non-demo lab synthesis is available yet. Imported literature references and demo runs are excluded from the coating-solution source list.",
              )}
            </p>
          )}
          {sourceRuns.length > 0 && (
            <label className="simulation-param process-simulation-source">
              <span>
                {t(
                  "Select your synthesized material record as the coating source",
                )}
              </span>
              <select
                value={sourceRun?.id ?? sourceRunId}
                onChange={(e) => {
                  setSourceRunId(e.target.value);
                  setDryResult(null);
                  setCoatResult(null);
                }}
              >
                <option value="">{t("Choose a saved lab experiment")}</option>
                {sourceRuns.map((run) => (
                  <option key={run.id} value={run.id}>
                    {run.code} · {run.name} · {run.date ?? "—"}
                  </option>
                ))}
              </select>
            </label>
          )}
          {sourceRun && (
            <div className="simulation-source-summary">
              <b>
                {sourceRun.name} · {sourceRun.date ?? "—"}
              </b>
              <span>
                {busy === "prefill"
                  ? t("Gemma is updating inputs from the current process…")
                  : prefillResult?.record_code === sourceRun.code
                    ? t(
                        "Simulation inputs are linked to this process version. Changes trigger a remap.",
                      )
                    : t(
                        "Selecting this record maps its conditions into simulation inputs.",
                      )}
              </span>
              <span>
                {t("Recorded materials")}:{" "}
                {sourceRun.materials
                  .map((m) => `${m.name} (${m.amount} ${m.unit ?? ""})`)
                  .join(" · ") || t("none recorded")}
              </span>
              <span>
                {t("Recorded results")}:{" "}
                {sourceRun.results
                  .map((r) => `${r.key}: ${r.value} ${r.unit ?? ""}`)
                  .join(" · ") || t("none recorded")}
              </span>
              <span>{t("Known process values are linked automatically. Only values no available model can derive are requested.")}</span>
              <small>
                {t(
                  "Gemma maps this saved process into the simulation. When its recorded conditions or materials change, the inputs are mapped again; values missing from the updated record are cleared. Unknown solids fraction is never substituted.",
                )}
              </small>
              <button
                className="button outline small"
                type="button"
                disabled={!!busy}
                onClick={() => void autoFillCoating()}
              >
                <Activity size={14} />
                {busy === "prefill"
                  ? t("Gemma is mapping the saved experiment…")
                  : t("Gemma: auto-fill simulation inputs")}
              </button>
            </div>
          )}
          {prefillResult && (
            <div className="simulation-source-summary gemma-prefill-summary">
              <b>
                {t(
                  "Gemma filled supported values; deterministic unit conversion was applied.",
                )}
              </b>
              {prefillResult.chemistry_estimate && (
                <span>
                  {t("Calculated from saved recipe")}: Zn{" "}
                  {prefillResult.chemistry_estimate.nominal_zinc_concentration_mol_l.toFixed(
                    4,
                  )}{" "}
                  M · MEA:Zn{" "}
                  {prefillResult.chemistry_estimate.mea_to_zinc_molar_ratio.toFixed(
                    3,
                  )}{" "}
                  · {t("theoretical ZnO")}{" "}
                  {prefillResult.chemistry_estimate.theoretical_zno_mass_g_full_batch.toFixed(
                    4,
                  )}{" "}
                  g
                </span>
              )}
              {prefillResult.property_estimate && (
                <>
                  <b>{t("Linked property-estimation simulator")}</b>
                  <span>
                    {t("Solvent-matrix estimate")}:{" "}
                    {prefillResult.property_estimate.density_kg_m3.toFixed(1)}{" "}
                    kg/m³ ·{" "}
                    {(
                      prefillResult.property_estimate.dynamic_viscosity_pa_s *
                      1000
                    ).toFixed(3)}{" "}
                    mPa·s · {prefillResult.property_estimate.temperature_c} °C
                  </span>
                  <small>
                    {prefillResult.property_estimate.limitations.join(" ")}
                  </small>
                </>
              )}
              {prefillResult.missing_inputs?.length > 0 && (
                <>
                  <b>{t("Still needed before running")}</b>
                  <ul>
                    {prefillResult.missing_inputs.map(
                      (item: any, index: number) => {
                        const dependency = dependencyFor(item.field);
                        return (
                          <li key={index}>
                            {fieldLabel(item.field)} —{" "}
                            {language === "ko"
                              ? t(item.why_needed)
                              : (dependency?.action_en ?? t(item.why_needed))}
                            {dependency?.action && (
                              <small className="dependency-next-step">
                                {language === "ko"
                                  ? "다음 단계: "
                                  : "Next step: "}
                                {language === "ko"
                                  ? dependency.action
                                  : (dependency.action_en ?? dependency.action)}
                              </small>
                            )}
                          </li>
                        );
                      },
                    )}
                  </ul>
                </>
              )}
              {prefillResult.rejected_mappings?.length > 0 && (
                <small>
                  {t(
                    "Unsupported or unverified Gemma suggestions were ignored.",
                  )}
                </small>
              )}
            </div>
          )}
          <details className="simulation-input-disclosure">
            <summary>{t("Review or edit mapped coating inputs")}</summary>
          <div className="simulation-param-grid">
            {(
              [
                ["Substrate length", "substrate_length_mm", "mm"],
                ["Substrate width", "substrate_width_mm", "mm"],
                ["Dispensed solution volume", "dispensed_volume_ml", "mL"],
                ["Solution density", "density_kg_m3", "kg/m³"],
                ["Dynamic viscosity", "dynamic_viscosity_pa_s", "Pa·s"],
                [
                  "Nonvolatile volume fraction",
                  "nonvolatile_volume_fraction",
                  "0–1",
                ],
                ["Coating cycles", "coating_cycles", "times"],
              ] as const
            ).map(([label, key, unit]) => (
              <label className="simulation-param" key={key}>
                <span>
                  {t(label)} <small>{unit}</small>
                </span>
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={coat[key]}
                  onChange={(e) => setCoat({ ...coat, [key]: e.target.value })}
                />
              </label>
            ))}
            <label className="simulation-param">
              <span>{t("Substrate material")}</span>
              <input
                value={coat.substrate_material}
                onChange={(e) =>
                  setCoat({ ...coat, substrate_material: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Coating solution / material")}</span>
              <input
                value={coat.coating_material}
                onChange={(e) =>
                  setCoat({ ...coat, coating_material: e.target.value })
                }
              />
            </label>
          </div>
          <div className="simulation-param-grid spin-stage-inputs">
            <b>{t("Spin speed program")}</b>
            {spinStages.map((stage, index) => (
              <div className="spin-stage-row" key={index}>
                <span>
                  {t("Stage")} {index + 1}
                </span>
                <label>
                  {t("Speed")} rpm
                  <input
                    type="number"
                    min="1"
                    value={stage.rpm}
                    onChange={(e) =>
                      setSpinStages(
                        spinStages.map((item, i) =>
                          i === index ? { ...item, rpm: e.target.value } : item,
                        ),
                      )
                    }
                  />
                </label>
                <label>
                  {t("Duration")} s
                  <input
                    type="number"
                    min="0.1"
                    step="any"
                    value={stage.duration_s}
                    onChange={(e) =>
                      setSpinStages(
                        spinStages.map((item, i) =>
                          i === index
                            ? { ...item, duration_s: e.target.value }
                            : item,
                        ),
                      )
                    }
                  />
                </label>
                {spinStages.length > 1 && (
                  <button
                    className="button outline small"
                    type="button"
                    onClick={() =>
                      setSpinStages(spinStages.filter((_, i) => i !== index))
                    }
                  >
                    {t("Remove")}
                  </button>
                )}
              </div>
            ))}
            <button
              className="button outline small"
              type="button"
              onClick={() =>
                setSpinStages([...spinStages, { rpm: "", duration_s: "" }])
              }
            >
              {t("Add spin stage")}
            </button>
          </div>
          </details>
          <button
            className="button primary"
            disabled={!!busy}
            onClick={() => void run("coat")}
          >
            <Activity size={15} />
            {busy === "coat"
              ? t("Calculating…")
              : t("Estimate coating thickness")}
          </button>
          <button
            className="button outline"
            disabled={!!busy}
            onClick={() => void runCoatingWorkflow()}
          >
            <Activity size={15} />
            {busy === "workflow"
              ? t("Running linked simulations…")
              : t("Run available linked simulations")}
          </button>
          {coatingWorkflow.length > 0 && (
            <div className="simulation-source-summary">
              <b>{t("Linked simulation workflow")}</b>
              <ol>
                {coatingWorkflow.map((stage: any, index: number) => (
                  <li key={index}>
                    <strong>{stage.name}</strong> · {t(stage.status)}
                    {stage.result && <span> — {stage.result}</span>}
                    {stage.reason && (
                      <small className="dependency-next-step">
                        {stage.reason}
                      </small>
                    )}
                    {stage.missing?.length > 0 && (
                      <small className="dependency-next-step">
                        {t("Need input")}:{" "}
                        {stage.missing
                          .map((key: string) => fieldLabel(key))
                          .join(", ")}
                      </small>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}
          {coatResult && (
            <>
              <div className="simulation-result-grid">
                <div>
                  <small>{t("Wet film at end of spin")}</small>
                  <b>
                    {coatResult.results.end_of_spin_wet_thickness_um.toFixed(3)}{" "}
                    μm
                  </b>
                </div>
                <div>
                  <small>{t("Dry film · one cycle")}</small>
                  <b>
                    {coatResult.results.single_cycle_nominal_dry_thickness_um ==
                    null
                      ? t("Not calculated · missing solids fraction")
                      : `${coatResult.results.single_cycle_nominal_dry_thickness_um.toPrecision(4)} μm`}
                  </b>
                </div>
                <div>
                  <small>{t("Nominal dry film · all cycles")}</small>
                  <b>
                    {coatResult.results.cycles_nominal_dry_thickness_um == null
                      ? t("Not calculated · missing solids fraction")
                      : `${coatResult.results.cycles_nominal_dry_thickness_um.toPrecision(4)} μm`}
                  </b>
                </div>
              </div>
              <svg
                className="coating-thickness-chart"
                viewBox="0 0 480 130"
                role="img"
                aria-label={t("Wet film thickness over spin time")}
              >
                <line x1="42" x2="465" y1="106" y2="106" />
                <line x1="42" x2="42" y1="12" y2="106" />
                <polyline
                  points={coatResult.results.thickness_time_curve
                    .map(
                      (p: any, i: number) =>
                        `${42 + i * 21.15},${100 - (88 * p.wet_thickness_um) / coatResult.results.thickness_time_curve[0].wet_thickness_um}`,
                    )
                    .join(" ")}
                />
                <text x="43" y="124">
                  0 s
                </text>
                <text x="430" y="124">
                  {coatResult.inputs.spin_time_s} s
                </text>
                <text x="6" y="18">
                  μm
                </text>
              </svg>
              <button
                className="button outline small"
                type="button"
                onClick={() =>
                  setSubstrateContext({
                    substrate_material: coat.substrate_material || null,
                    coating_material: coat.coating_material || null,
                    nominal_dry_thickness_um:
                      coatResult.results.cycles_nominal_dry_thickness_um,
                    coating_cycles: coat.coating_cycles,
                    coating_model_id: coatResult.model_id,
                  })
                }
              >
                {t("Use this coated substrate in hydrothermal step")}
              </button>
              {substrateContext && (
                <p className="simulation-caveat">
                  {t(
                    "Coated-substrate context attached for handoff to the hydrothermal stage. It will not alter the pressure calculation.",
                  )}
                </p>
              )}
              <p className="simulation-caveat">
                {coatResult.limitations
                  .map((item: string) => t(item))
                  .join(" ")}
              </p>
            </>
          )}
        </article>
        <article className="simulation-model-card coating-postprocess-card">
          <h3>{t("Film drying and solvent evaporation")}</h3>
          <p>
            {t(
              "The calculated wet layer from spin coating is passed into a mixed-solvent evaporation model. Enter recorded solids fraction, solid molar volume, airflow transfer coefficient, and solvent.",
            )}
          </p>
          {!coatResult && (
            <p className="simulation-caveat">
              {t(
                "Run the spin-coating estimate first; its end-of-spin wet thickness becomes the drying input.",
              )}
            </p>
          )}
          <details className="simulation-input-disclosure">
            <summary>{t("Review or edit drying inputs")}</summary>
          <div className="simulation-param-grid">
            <label className="simulation-param">
              <span>{t("Solvent")}</span>
              <select
                value={dry.solvent_id}
                onChange={(e) =>
                  setDry({
                    ...dry,
                    solvent_id: e.target.value,
                    solvent_fraction: dry.second_solvent_id
                      ? dry.solvent_fraction
                      : e.target.value
                        ? "1"
                        : "",
                  })
                }
              >
                <option value="">{t("Select solvent")}</option>
                {solvents.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="simulation-param">
              <span>{t("Solvent volume fraction")} (0–1)</span>
              <input
                type="number"
                min="0.01"
                max="1"
                step="0.01"
                value={dry.solvent_fraction}
                onChange={(e) =>
                  setDry({ ...dry, solvent_fraction: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Optional second solvent")}</span>
              <select
                value={dry.second_solvent_id}
                onChange={(e) =>
                  setDry({
                    ...dry,
                    second_solvent_id: e.target.value,
                    solvent_fraction: e.target.value ? "" : dry.solvent_id ? "1" : "",
                  })
                }
              >
                <option value="">{t("Single solvent")}</option>
                {solvents
                  .filter((item) => item.id !== dry.solvent_id)
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            <label className="simulation-param">
              <span>{t("Solids volume fraction")} (0–1)</span>
              <input
                type="number"
                min="0.001"
                max="0.999"
                step="0.001"
                value={dry.solids_volume_fraction}
                onChange={(e) =>
                  setDry({ ...dry, solids_volume_fraction: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Solid molar volume")} m³/mol</span>
              <input
                type="number"
                min="0"
                step="any"
                value={dry.solid_molar_volume_m3_mol}
                onChange={(e) =>
                  setDry({ ...dry, solid_molar_volume_m3_mol: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Drying temperature")} °C</span>
              <input
                type="number"
                value={dry.temperature_c}
                onChange={(e) =>
                  setDry({ ...dry, temperature_c: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Effective mass transfer coefficient")} m/s</span>
              <input
                type="number"
                min="0"
                step="any"
                value={dry.mass_transfer_m_s}
                onChange={(e) =>
                  setDry({ ...dry, mass_transfer_m_s: e.target.value })
                }
              />
            </label>
          </div>
          </details>
          <button
            className="button primary"
            disabled={!!busy || !coatResult}
            onClick={() => void run("dry")}
          >
            <Activity size={15} />
            {busy === "dry"
              ? t("Calculating…")
              : t("Calculate drying and evaporation")}
          </button>
          {dryResult && (
            <>
              <div className="simulation-result-grid">
                <div>
                  <small>{t("Estimated drying time")}</small>
                  <b>
                    {dryResult.results.estimated_drying_time_s === null
                      ? t("Not reached within calculation window")
                      : `${(dryResult.results.estimated_drying_time_s / 60).toFixed(1)} min`}
                  </b>
                </div>
                <div>
                  <small>
                    {t("Nominal dry thickness before heat treatment")}
                  </small>
                  <b>
                    {dryResult.results.nominal_nonvolatile_thickness_um.toPrecision(
                      4,
                    )}{" "}
                    μm
                  </b>
                </div>
              </div>
              <svg
                className="coating-thickness-chart"
                viewBox="0 0 480 130"
                role="img"
                aria-label={t("Film thickness during drying")}
              >
                <line x1="42" x2="465" y1="106" y2="106" />
                <line x1="42" x2="42" y1="12" y2="106" />
                <polyline
                  points={dryResult.results.curve
                    .map(
                      (p: any, i: number) =>
                        `${42 + (i * 423) / Math.max(dryResult.results.curve.length - 1, 1)},${100 - (88 * p.film_thickness_um) / Math.max(coatResult.results.end_of_spin_wet_thickness_um, 0.001)}`,
                    )
                    .join(" ")}
                />
                <text x="43" y="124">
                  0 s
                </text>
                <text x="410" y="124">
                  {dryResult.results.curve.at(-1)?.time_s.toFixed(0)} s
                </text>
                <text x="5" y="18">
                  μm
                </text>
              </svg>
              <p className="simulation-caveat">
                {dryResult.limitations.map((item: string) => t(item)).join(" ")}
              </p>
              {dryResult.sources.map((src: any) => (
                <a
                  key={src.url}
                  href={src.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {src.name} · {src.source} ↗
                </a>
              ))}
            </>
          )}
        </article>
        <article className="simulation-model-card">
          <h3>{t("Heat treatment · ramp, hold, cool")}</h3>
          <p>
            {t(
              "Builds and plots the programmed furnace temperature profile. Material transformation is only estimated when material-specific Arrhenius constants are supplied.",
            )}
          </p>
          {dryResult && (
            <p className="process-simulation-source">
              {t("Input from previous drying stage")}:{" "}
              {dryResult.results.nominal_nonvolatile_thickness_um.toPrecision(
                4,
              )}{" "}
              μm{" "}
              {t(
                "nominal dry-film thickness; annealing shrinkage is not modeled.",
              )}
            </p>
          )}
          <details className="simulation-input-disclosure">
            <summary>{t("Review or edit heat-treatment inputs")}</summary>
          <div className="simulation-param-grid">
            {(
              [
                ["Ambient / start temperature", "ambient_temperature_c", "°C"],
                ["Annealing temperature", "anneal_temperature_c", "°C"],
                ["Heating rate (0 = immediate)", "ramp_rate_c_min", "°C/min"],
                ["Hold time", "hold_time_min", "min"],
                ["Cooling rate (optional)", "cooling_rate_c_min", "°C/min"],
                [
                  "Activation energy (optional)",
                  "activation_energy_kj_mol",
                  "kJ/mol",
                ],
                [
                  "Pre-exponential factor (optional)",
                  "pre_exponential_s_inv",
                  "s⁻¹",
                ],
              ] as const
            ).map(([label, key, unit]) => (
              <label className="simulation-param" key={key}>
                <span>
                  {t(label)} <small>{unit}</small>
                </span>
                <input
                  type="number"
                  min="0"
                  step="any"
                  value={thermal[key]}
                  onChange={(e) =>
                    setThermal({ ...thermal, [key]: e.target.value })
                  }
                />
              </label>
            ))}
          </div>
          </details>
          <button
            className="button primary"
            disabled={!!busy}
            onClick={() => void run("thermal")}
          >
            <Activity size={15} />
            {busy === "thermal"
              ? t("Calculating…")
              : t("Calculate heat-treatment profile")}
          </button>
          {thermalResult && (
            <>
              <div className="simulation-result-grid">
                <div>
                  <small>{t("Total cycle")}</small>
                  <b>{thermalResult.results.total_cycle_min.toFixed(1)} min</b>
                </div>
                <div>
                  <small>{t("Ramp / hold / cool")}</small>
                  <b>
                    {thermalResult.results.ramp_time_min.toFixed(1)} /{" "}
                    {thermalResult.results.hold_time_min.toFixed(1)} /{" "}
                    {thermalResult.results.cool_time_min.toFixed(1)} min
                  </b>
                </div>
                <div>
                  <small>{t("Reaction conversion estimate")}</small>
                  <b>
                    {thermalResult.results.first_order_conversion_fraction ===
                    null
                      ? t("Not calculated · no kinetic constants")
                      : (
                          thermalResult.results
                            .first_order_conversion_fraction * 100
                        ).toFixed(1) + "%"}
                  </b>
                </div>
              </div>
              <svg
                className="coating-thickness-chart"
                viewBox="0 0 480 130"
                role="img"
                aria-label={t("Thermal treatment temperature profile")}
              >
                <line x1="42" x2="465" y1="106" y2="106" />
                <line x1="42" x2="42" y1="12" y2="106" />
                <polyline
                  points={thermalResult.results.temperature_time_curve
                    .map(
                      (p: any, i: number) =>
                        `${42 + (i * 423) / Math.max(thermalResult.results.temperature_time_curve.length - 1, 1)},${100 - (88 * (p.temperature_c - Number(thermal.ambient_temperature_c))) / Math.max(Number(thermal.anneal_temperature_c) - Number(thermal.ambient_temperature_c), 1)}`,
                    )
                    .join(" ")}
                />
                <text x="5" y="18">
                  °C
                </text>
                <text x="430" y="124">
                  min
                </text>
              </svg>
              <p className="simulation-caveat">
                {thermalResult.limitations
                  .map((item: string) => t(item))
                  .join(" ")}
              </p>
            </>
          )}
        </article>
        <article className="simulation-model-card">
          <h3>{t("Magnetic stir-bar characterization")}</h3>
          <p>
            {t(
              "Calculates tip speed and dimensionless flow descriptors from measured geometry and fluid properties.",
            )}
          </p>
          <details className="simulation-input-disclosure">
            <summary>{t("Optional stir-bar geometry and liquid properties")}</summary>
          <div className="simulation-param-grid">
            {field("Bar length", "bar_length_mm", "mm")}
            {field("Bar diameter", "bar_diameter_mm", "mm")}
            {field("Actual bar speed", "rpm", "rpm")}
            {field("Liquid density", "liquid_density_kg_m3", "kg/m³")}
            {field("Dynamic viscosity", "dynamic_viscosity_pa_s", "Pa·s")}
            {field("Liquid volume", "liquid_volume_ml", "mL")}
            {field("Beaker inner diameter", "beaker_inner_diameter_mm", "mm")}
            {field("Bottom clearance", "bottom_clearance_mm", "mm")}
          </div>
          </details>
          <button
            className="button primary"
            disabled={!!busy}
            onClick={() => void run("mix")}
          >
            <Activity size={15} />
            {busy === "mix"
              ? t("Calculating…")
              : t("Calculate stir-bar descriptors")}
          </button>
          {mixResult && (
            <div className="simulation-result-grid">
              {Object.entries(mixResult.results).map(([k, v]) => (
                <div key={k}>
                  <small>{t(k)}</small>
                  <b>
                    {v === null
                      ? "—"
                      : typeof v === "number"
                        ? v.toPrecision(4)
                        : String(v)}
                  </b>
                </div>
              ))}
            </div>
          )}
          <p className="simulation-caveat">
            {t(
              "This does not solve 3-D flow or mixing time. A verified magnetic-bar CFD solver still needs an actual geometry case and tracer validation.",
            )}
          </p>
        </article>
        <article className="simulation-model-card">
          <h3>
            <Beaker size={16} />
            {t("General hydrothermal water state")}
          </h3>
          <p>
            {t(
              "Uses IAPWS-IF97 to show pure-water saturation pressure at the selected temperature. This applies across material systems, but does not model the synthesis reaction.",
            )}
          </p>
          <div className="simulation-param-grid">
            <label className="simulation-param">
              <span>{t("Temperature")} °C</span>
              <input
                type="number"
                value={hydro.temperature_c}
                onChange={(e) =>
                  setHydro({ ...hydro, temperature_c: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Hold time")} h</span>
              <input
                type="number"
                min="0.01"
                value={hydro.hold_time_h}
                onChange={(e) =>
                  setHydro({ ...hydro, hold_time_h: e.target.value })
                }
              />
            </label>
            <label className="simulation-param">
              <span>{t("Vessel fill fraction")}</span>
              <input
                type="number"
                min="0.01"
                max="0.99"
                step="0.01"
                value={hydro.fill_fraction}
                onChange={(e) =>
                  setHydro({ ...hydro, fill_fraction: e.target.value })
                }
              />
            </label>
          </div>
          {substrateContext && (
            <p className="process-simulation-source">
              {t("Coated substrate")} ·{" "}
              {String(substrateContext.substrate_material ?? "—")} ·{" "}
              {String(substrateContext.coating_material ?? "—")} ·{" "}
              {Number(substrateContext.nominal_dry_thickness_um).toFixed(3)} μm
            </p>
          )}
          <button
            className="button primary"
            disabled={!!busy}
            onClick={() => void run("hydro")}
          >
            <Activity size={15} />
            {busy === "hydro" ? t("Calculating…") : t("Calculate water state")}
          </button>
          {hydroResult && (
            <div className="simulation-result-grid">
              <div>
                <small>{t("Pure-water saturation pressure")}</small>
                <b>
                  {hydroResult.results.pure_water_saturation_pressure_mpa_abs.toFixed(
                    4,
                  )}{" "}
                  MPa abs
                </b>
              </div>
              <div>
                <small>{t("Temperature / hold")}</small>
                <b>
                  {hydro.temperature_c} °C · {hydro.hold_time_h} h
                </b>
              </div>
              {hydroResult.inputs.substrate_context && (
                <div>
                  <small>{t("Attached substrate")}</small>
                  <b>
                    {String(
                      hydroResult.inputs.substrate_context.substrate_material ??
                        "—",
                    )}{" "}
                    ·{" "}
                    {Number(
                      hydroResult.inputs.substrate_context
                        .nominal_dry_thickness_um,
                    ).toFixed(3)}{" "}
                    μm
                  </b>
                </div>
              )}
            </div>
          )}
          <p className="simulation-caveat">
            {t(
              "Substrate context is passed through only; it does not change this water-state calculation or predict growth.",
            )}
          </p>
          <p className="simulation-caveat">
            {t(
              "Not a pressure-vessel rating or safety calculation. Use the vessel manufacturer’s temperature and pressure rating.",
            )}
          </p>
        </article>
      </div>
      <details className="simulation-model-card literature-growth-card literature-growth-disclosure">
        <summary>
          <h3>{t("Material-specific literature model example · ZnO")}</h3>
          <p>{t("Optional material-specific reference model; open only when reviewing that example.")}</p>
        </summary>
        <div className="literature-growth-body">
          <p>
            {t(
              "An optional material plugin example, not the default for this general research platform. This only plots a published ZnO nanorod-array reference; it does not predict your sample.",
            )}
          </p>
          <label className="simulation-param">
            <span>{t("Reference growth time")} h · 0–8 h</span>
            <input
              type="number"
              min="0"
              max="8"
              step="0.25"
              value={growthTime}
              onChange={(e) => setGrowthTime(Number(e.target.value))}
            />
          </label>
          <button
            className="button outline"
            disabled={!!busy}
            onClick={() => void run("growth")}
          >
            {busy === "growth"
              ? t("Calculating…")
              : t("Show published reference point")}
          </button>
          {growthResult && (
            <div className="simulation-result-grid">
              <div>
                <small>{t("Published array-layer length reference")}</small>
                <b>
                  {growthResult.results.reported_array_layer_length_um_reference.toFixed(
                    3,
                  )}{" "}
                  μm
                </b>
              </div>
              <div>
                <small>{t("Reported rate")}</small>
                <b>5.5 nm/min</b>
              </div>
              <a href={growthResult.source.url} target="_blank" rel="noreferrer">
                {t("Open source paper")} ↗
              </a>
            </div>
          )}
          <p className="simulation-caveat">
            {t(
              "The source reports array-layer length/thickness and an approximate growth rate for its own experiment. It does not provide a universal growth law or individual nanorod animation.",
            )}
          </p>
        </div>
      </details>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </section>
  );
}
