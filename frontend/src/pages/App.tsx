import { lazy, Suspense, useEffect, useState } from "react";
import {
  Activity,
  Beaker,
  BookOpen,
  Database,
  GitCompare,
  FlaskConical,
  Microscope,
  Plus,
  Search,
  Sparkles,
  Upload,
  ArrowRight,
  FileText,
  Workflow,
  TrendingUp,
} from "lucide-react";
import { api } from "../api/client";
import type { Experiment, Evidence } from "../types";
import { useLanguage } from "../language";
import PaperUploadFlow from "../components/PaperUploadFlow";

import type { ResearchTopic } from "../types";
const MethodWorkspace = lazy(() => import("../components/MethodWorkspace"));
const TopicHome = lazy(() => import("../components/TopicHome"));
const AssistantPanel = lazy(() => import("../components/AssistantPanel"));
const AnalysisPanel = lazy(() => import("../components/AnalysisPanel"));
const LiteratureBenchmarks = lazy(
  () => import("../components/LiteratureBenchmarks"),
);
const SimulationPanel = lazy(() => import("../components/SimulationPanel"));
const OptimizationPanel = lazy(() => import("../components/OptimizationPanel"));
const CampaignPanel = lazy(() => import("../components/CampaignPanel"));
const DecisionPanel = lazy(() => import("../components/DecisionPanel"));
const UnifiedLabWorkspace = lazy(
  () => import("../components/UnifiedLabWorkspace"),
);
const PaperReader = lazy(() => import("../components/PaperReader"));
type Tab =
  | "Workspace"
  | "Overview"
  | "Experiments"
  | "Papers"
  | "Analysis"
  | "Simulation"
  | "Benchmarks"
  | "Assistant"
  | "Optimization"
  | "Decision"
  | "Campaign";
export default function App() {
  const { language, setLanguage, t } = useLanguage();
  const [tab, setTab] = useState<Tab>("Workspace"),
    [experiments, setExperiments] = useState<Experiment[]>([]),
    [selected, setSelected] = useState<Experiment | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [analysis, setAnalysis] = useState<any>(null),
    [query, setQuery] = useState(""),
    [evidence, setEvidence] = useState<Evidence[]>([]),
    [papers, setPapers] = useState<any[]>([]),
    [selectedPaper, setSelectedPaper] = useState<any | null>(null),
    [topics, setTopics] = useState<ResearchTopic[]>([]),
    [launchRun, setLaunchRun] = useState(false),
    [launchMethod, setLaunchMethod] = useState(false),
    [editorTarget, setEditorTarget] = useState<{
      methodId: number;
      versionId: number | null;
    } | null>(null),
    [activeRunId, setActiveRunId] = useState<number | null>(null),
    [selectedTopicId, setSelectedTopicId] = useState<number | null>(() => {
      const value = Number(localStorage.getItem("lab-process-topic"));
      return Number.isFinite(value) && value > 0 ? value : null;
    });
  const refreshTopics = async () => {
    try {
      const all = await api.topics();
      setTopics(all);
      if (
        selectedTopicId !== null &&
        !all.some((item) => item.id === selectedTopicId)
      ) {
        localStorage.removeItem("lab-process-topic");
        setActiveRunId(null);
        setSelectedTopicId(null);
      }
    } catch (e) {
      setError(t(e instanceof Error ? e.message : String(e)));
    }
  };
  const refresh = async () => {
    try {
      const xs =
        selectedTopicId === null ? [] : await api.experiments(selectedTopicId);
      setExperiments(xs);
      setSelected((cur) => xs.find((x) => x.id === cur?.id) ?? xs[0] ?? null);
      setPapers(
        selectedTopicId === null ? [] : await api.papers(selectedTopicId),
      );
      await refreshTopics();
    } catch (e) {
      setError(t(e instanceof Error ? e.message : String(e)));
    }
  };
  useEffect(() => {
    void refresh();
  }, [selectedTopicId]);
  const selectedTopic =
    topics.find((item) => item.id === selectedTopicId) ?? null;
  useEffect(() => {
    setSelectedPaper(null);
  }, [selectedTopicId]);
  const seed = async () => {
    setBusy(true);
    try {
      await api.seed(selectedTopicId!);
      await refresh();
    } catch (e) {
      setError(t(e instanceof Error ? e.message : String(e)));
    } finally {
      setBusy(false);
    }
  };
  const runSearch = async () => {
    try {
      setEvidence(await api.search(query, selectedTopicId ?? undefined));
    } catch (e) {
      setError(t(e instanceof Error ? e.message : String(e)));
    }
  };
  const startExperiment = () => {
    setTab("Experiments");
    if (selectedTopic?.methods.length) setLaunchRun(true);
    else setLaunchMethod(true);
  };
  const nav: [Tab, any][] = [
    ["Workspace", Workflow],
    ["Overview", Activity],
    ["Experiments", FlaskConical],
    ["Analysis", Microscope],
  ];
  // 자주 쓰는 작업만 주 메뉴에 두고, 같은 목적의 상세 도구는 해당 화면에 모은다.
  const otherTabs: [Tab, any][] = [
    ["Optimization", TrendingUp],
    ["Simulation", Beaker],
    ["Papers", BookOpen],
    ["Assistant", Sparkles],
  ];
  if (!selectedTopicId)
    return (
      <Suspense
        fallback={
          <main className="topic-home">
            <p>{t("Loading…")}</p>
          </main>
        }
      >
        <TopicHome
          topics={topics}
          onSelect={(id) => {
            localStorage.setItem("lab-process-topic", String(id));
            setSelectedTopicId(id);
          }}
          onCreate={async (name, description) => {
            const topic = await api.createTopic({ name, description });
            const all = await api.topics();
            setTopics(all);
            localStorage.setItem("lab-process-topic", String(topic.id));
            setSelectedTopicId(topic.id);
          }}
        />
      </Suspense>
    );
  return (
    <div
      className={`shell dark-workstation${tab === "Workspace" ? " workspace-active" : ""}`}
    >
      <aside className="app-workstation-sidebar">
        <div className="app-brand">
          <span className="app-brand-mark">
            <Workflow size={18} />
          </span>
          <span>
            <b>LAB PROCESS</b>
            <small>SCIENTIFIC WORKSPACE</small>
          </span>
        </div>
        <div className="app-nav-label">{t("WORKSPACE")}</div>
        {nav.map(([name, Icon]) => (
          <button
            type="button"
            className={`app-nav-item ${tab === name ? "active" : ""}`}
            onClick={() => {
              setTab(name);
            }}
            key={name}
          >
            <Icon size={17} />
            <span>
              {t(
                name === "Overview"
                  ? "Dashboard"
                  : name === "Experiments"
                    ? "Experiments"
                    : name,
              )}
            </span>
          </button>
        ))}
        <div className="app-nav-label app-nav-tools">
          {language === "ko" ? "도구 및 자료" : t("TOOLS & LIBRARY")}
        </div>
        {otherTabs.map(([name, Icon]) => (
          <button
            type="button"
            className={`app-nav-item ${tab === name ? "active" : ""}`}
            onClick={() => setTab(name)}
            key={name}
          >
            <Icon size={17} />
            <span>
              {name === "Optimization"
                ? language === "ko"
                  ? "최적화"
                  : t(name)
                : name === "Decision"
                  ? language === "ko"
                    ? "AI 판단"
                    : t(name)
                  : t(name)}
            </span>
          </button>
        ))}
        <div className="app-sidebar-footer">
          <span className="live">
            <i />
            {t("LOCAL DATABASE")}
          </span>
          <button
            type="button"
            className="language-toggle"
            aria-label={t("Language")}
            onClick={() => setLanguage(language === "ko" ? "en" : "ko")}
          >
            {language === "ko" ? "한국어 · EN" : "KO · English"}
          </button>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <div>
            <button
              type="button"
              className="topic-switch"
              onClick={() => {
                localStorage.removeItem("lab-process-topic");
                setActiveRunId(null);
                setSelectedTopicId(null);
              }}
            >
              {selectedTopic?.name ?? t("Research spaces")} ▾
            </button>
            <span className="slash">/</span>
            <b>{t(tab === "Experiments" ? "Methods & runs" : tab)}</b>
          </div>
          <div className="top-actions">
            <button
              className="button primary small"
              onClick={seed}
              disabled={busy}
            >
              <Plus size={15} />
              {busy ? t("Loading") : t("Load demo data")}
            </button>
          </div>
        </header>
        <div className="content">
          <section className="page-heading">
            <div>
              <div className="eyebrow">
                LAB PROCESS RAG <span>V0.1</span>
              </div>
              <h1>
                {t(
                  tab === "Workspace"
                    ? "Unified laboratory workspace"
                    : tab === "Overview"
                      ? "Experimental process workspace"
                      : tab === "Analysis"
                        ? "Instrument data analysis"
                        : tab === "Papers"
                          ? "Evidence library"
                          : tab === "Assistant"
                            ? "Gemma research assistant"
                            : tab === "Benchmarks"
                              ? "Literature process data"
                              : tab === "Simulation"
                                ? "Simulation and prediction"
                                : tab === "Optimization"
                                  ? "Gaussian process optimization"
                                  : tab === "Decision"
                                    ? "Next-step decision"
                                    : tab === "Campaign"
                                      ? "Autonomous experiment optimization"
                                      : "Experiment history",
                )}
              </h1>
              <p>
                {t(
                  tab === "Workspace"
                    ? "Follow one experiment through process, measured data, analysis, and researcher-reviewed recommendations."
                    : tab === "Simulation"
                      ? "See which simulation tools are live, what they calculate, and which process links are still missing."
                      : tab === "Overview"
                        ? "Dashboard description"
                        : tab === "Experiments"
                          ? "Experiment page description"
                          : tab === "Campaign"
                            ? "Run a review-gated optimization loop from process data to the next candidate."
                            : "Analyze instrument exports with traceable, reviewable methods.",
                )}
              </p>
            </div>
            <div className="policy-pill">
              ◇ &nbsp;{t("Source-aware answers")}
            </div>
          </section>
          {tab === "Workspace" && selectedTopic && (
            <Suspense
              fallback={
                <div className="loading-panel">Loading unified workspace…</div>
              }
            >
              <UnifiedLabWorkspace
                topic={selectedTopic}
                experiments={experiments}
                initialRunId={activeRunId}
                onRunChange={setActiveRunId}
                onOpenAnalysis={() => setTab("Analysis")}
                onEditProcess={(methodId, versionId) => {
                  setEditorTarget({ methodId, versionId });
                  setTab("Experiments");
                }}
              />
            </Suspense>
          )}
          {tab === "Overview" && (
            <section className="quick-start card">
              <div>
                <div className="eyebrow">{t("QUICK START")}</div>
                <b>{t("Start or continue an experiment")}</b>
                <small>
                  {t("Choose a saved method, enter this run once, and save.")}
                </small>
              </div>
              <button className="button primary" onClick={startExperiment}>
                {t(
                  selectedTopic?.methods.length
                    ? "Record a run"
                    : "Create your first method",
                )}
              </button>
              <button
                className="button outline"
                onClick={() => {
                  setTab("Experiments");
                  setLaunchMethod(true);
                  setLaunchRun(false);
                }}
              >
                <Plus size={14} />
                {t("Add a process")}
              </button>
              <button
                className="button outline"
                onClick={() => setTab("Papers")}
              >
                {t("Add a paper")}
              </button>
              <button
                className="button outline"
                onClick={() => setTab("Analysis")}
              >
                {t("Analyze measurements")}
              </button>
              <button
                className="button outline"
                onClick={() => setTab("Simulation")}
              >
                {t("Open simulations")}
              </button>
            </section>
          )}
          {error && (
            <div className="error">
              {error}
              <button onClick={() => setError("")}>{t("Dismiss")}</button>
            </div>
          )}
          {tab === "Overview" && (
            <>
              <div className="stats">
                <Stat
                  icon={<BookOpen />}
                  label={t("PAPERS")}
                  value={papers.length}
                />
                <Stat
                  icon={<FlaskConical />}
                  label={t("EXPERIMENTS")}
                  value={experiments.length}
                />
                <Stat
                  icon={<span className="stat-dot success" />}
                  label={t("SUCCESS")}
                  value={
                    experiments.filter((x) => x.status === "success").length
                  }
                />
                <Stat
                  icon={<span className="stat-dot failure" />}
                  label={t("FAILURES")}
                  value={
                    experiments.filter((x) => x.status === "failure").length
                  }
                />
              </div>
              <section className="card ai-workflow-card">
                <div className="card-head">
                  <div>
                    <div className="card-title">
                      {t("From experiment to next step")}
                    </div>
                    <div className="card-sub">
                      {t(
                        "Measurements and process records feed the explanation; Jev only ranks the options Gemma prepared.",
                      )}
                    </div>
                  </div>
                  <button
                    className="text-button"
                    onClick={() => setTab("Analysis")}
                  >
                    {t("Open analysis")} <ArrowRight size={13} />
                  </button>
                </div>
                <div className="ai-workflow-steps">
                  <article>
                    <span>01</span>
                    <Workflow size={18} />
                    <b>{t("Process and run records")}</b>
                    <small>
                      {t("Compare runs that share the same process steps.")}
                    </small>
                  </article>
                  <i />
                  <article>
                    <span>02</span>
                    <Microscope size={18} />
                    <b>{t("Specialist measurement tools")}</b>
                    <small>
                      {t("Calculate instrument data before interpretation.")}
                    </small>
                  </article>
                  <i />
                  <article>
                    <span>03</span>
                    <Sparkles size={18} />
                    <b>{t("Gemma explains and proposes")}</b>
                    <small>
                      {t(
                        "Combine measured results, lab records, and cited paper evidence.",
                      )}
                    </small>
                  </article>
                  <i />
                  <article>
                    <span>04</span>
                    <GitCompare size={18} />
                    <b>{t("Jev ranks the proposed options")}</b>
                    <small>
                      {t(
                        "Jev does not analyze measurements or invent a new option.",
                      )}
                    </small>
                  </article>
                </div>
                <div className="ai-workflow-note">
                  <FileText size={14} />
                  <span>
                    {t(
                      "Only recorded results are included. Missing evidence and uncertain causes stay marked as unknown.",
                    )}{" "}
                    {t(
                      "Comparable runs are grouped within this research topic; sharing records across labs is not connected.",
                    )}
                  </span>
                </div>
              </section>
              <div className="lower-grid">
                <section className="card">
                  <div className="card-head">
                    <div>
                      <div className="card-title">
                        {t("Recent experiments")}
                      </div>
                      <div className="card-sub">
                        {t("Synthetic examples are marked DEMO DATA")}
                      </div>
                    </div>
                    <button
                      className="text-button"
                      onClick={() => setTab("Experiments")}
                    >
                      {t("View all →")}
                    </button>
                  </div>
                  <ExperimentTable
                    items={experiments.slice(0, 5)}
                    onPick={setSelected}
                  />
                </section>
                <section className="card failure-card">
                  <div className="card-head">
                    <div>
                      <div className="card-title">{t("Failure analysis")}</div>
                      <div className="card-sub">
                        {t("Recorded differences to investigate")}
                      </div>
                    </div>
                    <span className="alert-icon">!</span>
                  </div>
                  <select
                    className="full-select"
                    value={selected?.id ?? ""}
                    onChange={(e) =>
                      setSelected(
                        experiments.find(
                          (x) => x.id === Number(e.target.value),
                        ) ?? null,
                      )
                    }
                  >
                    {experiments
                      .filter(
                        (x) =>
                          x.status === "failure" ||
                          x.status === "partial_success",
                      )
                      .map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.code} · {t(x.name)}
                        </option>
                      ))}
                  </select>
                  <button
                    className="button outline full"
                    disabled={!selected}
                    onClick={async () => {
                      if (selected) {
                        setAnalysis(await api.analyze(selected.id));
                      }
                    }}
                  >
                    {t("Analyze selected failure")}
                  </button>
                  {analysis && (
                    <div className="analysis-result">
                      <Badge
                        status={
                          analysis.candidate_variables.length
                            ? (analysis.candidate_variables[0]
                                ?.evidence_status ?? "UNKNOWN")
                            : "UNKNOWN"
                        }
                      />
                      <p>{t(analysis.statement)}</p>
                      {analysis.candidate_variables.map((c: any) => (
                        <div className="candidate" key={c.variable}>
                          <b>{t(c.label)}</b>
                          <span>
                            {t(c.variable)}: {c.failure_value} →{" "}
                            {c.success_value} ({c.success_experiment})
                          </span>
                          <small>
                            {t(
                              "Candidate variable for next experiment · causation not established",
                            )}
                          </small>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            </>
          )}
          {tab === "Experiments" && selectedTopic && (
            <Suspense
              fallback={
                <div className="loading-panel">
                  Loading experiment workspace…
                </div>
              }
            >
              <MethodWorkspace
                topic={selectedTopic}
                initialMethodId={editorTarget?.methodId}
                initialVersionId={editorTarget?.versionId ?? undefined}
                openEditor={Boolean(editorTarget)}
                onEditorOpened={() => setEditorTarget(null)}
                startRun={launchRun}
                onRunStarted={() => setLaunchRun(false)}
                startCreate={launchMethod}
                onCreateStarted={() => setLaunchMethod(false)}
                onChanged={() => void refreshTopics()}
              />
            </Suspense>
          )}
          {tab === "Papers" &&
            (selectedPaper ? (
              <Suspense
                fallback={
                  <div className="loading-panel">
                    {t("Loading paper reader…")}
                  </div>
                }
              >
                <PaperReader
                  paper={selectedPaper}
                  topicId={selectedTopicId!}
                  onBack={() => setSelectedPaper(null)}
                />
              </Suspense>
            ) : (
              <div className="papers-layout">
                <section className="card upload-card">
                  <PaperUploadFlow
                    topicId={selectedTopicId!}
                    onSaved={() => void refresh()}
                  />
                  <div className="search-box">
                    <Search size={16} />
                    <input
                      placeholder={t("Search indexed papers")}
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && runSearch()}
                    />
                    <button onClick={runSearch}>{t("Search")}</button>
                  </div>
                </section>
                <section className="card">
                  <div className="card-title">
                    {t("Indexed papers")}{" "}
                    <span className="count">{papers.length}</span>
                  </div>
                  <div className="paper-list">
                    {papers.map((p) => (
                      <button
                        type="button"
                        className="paper-row paper-row-button"
                        key={p.id}
                        onClick={() => setSelectedPaper(p)}
                      >
                        <div className="paper-icon">
                          <BookOpen size={18} />
                        </div>
                        <div>
                          <b>{p.title}</b>
                          <small>
                            {p.authors || t("Authors not found")}
                            {p.year ? ` · ${p.year}` : ""}
                            {p.doi ? ` · DOI ${p.doi}` : ""}
                          </small>
                          <small>
                            {p.pdf_available
                              ? t("Original PDF available")
                              : t("Original PDF unavailable")}{" "}
                            · {p.chunk_count} {t("indexed excerpts")}
                          </small>
                        </div>
                        <span
                          className={`paper-source-status ${p.pdf_available ? "available" : ""}`}
                        >
                          {p.pdf_available ? t("Read paper") : t("Details")}
                        </span>
                      </button>
                    ))}
                    {!papers.length && (
                      <div className="empty-hint">
                        {t("No papers uploaded yet.")}
                      </div>
                    )}
                  </div>
                  <div className="evidence-list">
                    {evidence.map((x) => (
                      <EvidenceCard key={x.evidence_id} item={x} />
                    ))}
                  </div>
                </section>
              </div>
            ))}
          {tab === "Decision" && selectedTopicId && (
            <Suspense
              fallback={
                <div className="loading-panel">Loading decision head…</div>
              }
            >
              <DecisionPanel
                topicId={selectedTopicId}
                experiments={experiments}
                initialExperimentId={activeRunId ?? undefined}
              />
            </Suspense>
          )}
          {tab === "Campaign" && selectedTopicId && (
            <Suspense
              fallback={
                <div className="loading-panel">
                  Loading optimization campaign…
                </div>
              }
            >
              <CampaignPanel
                topicId={selectedTopicId}
                experiments={experiments}
                initialExperimentId={activeRunId ?? undefined}
              />
            </Suspense>
          )}
          {tab === "Optimization" && selectedTopic && (
            <>
              {/* GP/BO를 주 흐름으로 두고 캠페인과 JEV 검토는 필요할 때 같은 화면에서 연다. */}
              <Suspense fallback={<div className="loading-panel">Loading optimizer…</div>}><OptimizationPanel topic={selectedTopic} initialMethodVersionId={experiments.find(item => item.id === activeRunId)?.method_version_id ?? undefined} /></Suspense>
              <details className="related-tools-disclosure"><summary>{t("Closed-loop experiment campaign")}<small>{t("Review an iterative sequence of next-step suggestions.")}</small></summary><Suspense fallback={<div className="loading-panel">Loading campaign…</div>}><CampaignPanel topicId={selectedTopicId!} experiments={experiments} initialExperimentId={activeRunId ?? undefined} /></Suspense></details>
              <details className="related-tools-disclosure"><summary>{t("Decision model review")}<small>{t("Inspect model readiness, feedback and shadow decisions.")}</small></summary><Suspense fallback={<div className="loading-panel">Loading decision model…</div>}><DecisionPanel topicId={selectedTopicId!} experiments={experiments} initialExperimentId={activeRunId ?? undefined} /></Suspense></details>
            </>
          )}
          {tab === "Analysis" && (
            <Suspense
              fallback={
                <div className="loading-panel">Loading analysis tools…</div>
              }
            >
              <AnalysisPanel
                experiments={experiments}
                topicId={selectedTopicId!}
                initialExperimentId={activeRunId ?? undefined}
                onExperimentCreated={() => void refresh()}
                onOpenMethods={() => setTab("Experiments")}
              />
            </Suspense>
          )}
          {tab === "Simulation" && (
            <Suspense
              fallback={
                <div className="loading-panel">Loading simulation status…</div>
              }
            >
              <SimulationPanel
                experiments={experiments}
                onOpenExperiments={() => setTab("Experiments")}
                onOpenAnalysis={() => setTab("Analysis")}
                onDataChanged={() => void refresh()}
              />
            </Suspense>
          )}
          {tab === "Benchmarks" && (
            <Suspense
              fallback={
                <div className="loading-panel">Loading literature data…</div>
              }
            >
              <LiteratureBenchmarks />
            </Suspense>
          )}
          {tab === "Papers" && !selectedPaper && <Suspense fallback={<div className="loading-panel">Loading literature reference data…</div>}><LiteratureBenchmarks /></Suspense>}
          {tab === "Assistant" && (
            <Suspense
              fallback={<div className="loading-panel">Loading assistant…</div>}
            >
              <AssistantPanel
                experiments={experiments}
                topicId={selectedTopicId ?? undefined}
                onPaperAdded={() => void refresh()}
              />
            </Suspense>
          )}{" "}
          <div className="footer-note">
            {t(
              "Paper-backed claims cite excerpts. Lab records are labeled separately from Gemma knowledge and causal conclusions.",
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
function Stat({
  icon,
  label,
  value,
}: {
  icon: any;
  label: string;
  value: number;
}) {
  return (
    <div className="stat card">
      <div className="stat-icon">{icon}</div>
      <div>
        <small>{label}</small>
        <b>{value}</b>
      </div>
      <span className="trend">—</span>
    </div>
  );
}
function Badge({ status }: { status: string }) {
  const { t } = useLanguage();
  return <span className={`badge ${status.toLowerCase()}`}>{t(status)}</span>;
}
function ExperimentTable({
  items,
  onPick,
}: {
  items: Experiment[];
  onPick: (e: Experiment) => void;
}) {
  const { t } = useLanguage();
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t("EXPERIMENT")}</th>
            <th>{t("TARGET")}</th>
            <th>{t("PROCESS")}</th>
            <th>{t("RESULT")}</th>
            <th>{t("STATUS")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.id} onClick={() => onPick(e)}>
              <td>
                <b>{e.code}</b>
                <small>
                  {t(e.name)}
                  {e.demo && <em>{t("DEMO DATA")}</em>}
                </small>
              </td>
              <td>{t(e.target)}</td>
              <td>
                {e.steps
                  .flatMap((s) => s.variables)
                  .slice(0, 3)
                  .map(
                    (v) =>
                      `${t(v.name.replaceAll("_", " "))} ${v.value}${v.unit ? ` ${t(v.unit)}` : ""}`,
                  )
                  .join(" · ") || t("No process variables")}
              </td>
              <td>
                {e.results
                  .map(
                    (r) =>
                      `${t(r.key.replaceAll("_", " "))}: ${t(String(r.value))}`,
                  )
                  .join(", ") || "—"}
              </td>
              <td>
                <span className={`status ${e.status}`}>
                  {t(e.status.replace("_", " "))}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!items.length && (
        <div className="empty-hint">
          {t("No experiments. Load the synthetic demo dataset.")}
        </div>
      )}
    </div>
  );
}
function EvidenceCard({ item }: { item: Evidence }) {
  const { t } = useLanguage();
  return (
    <article className="evidence-card">
      <div>
        <Badge status="SUPPORTED" />
        <span className="citation">
          {item.paper_title} · {t("page")} {item.page}
          {item.section ? ` · ${item.section}` : ""}
        </span>
      </div>
      <p>{item.text}</p>
      <small>
        {t("Evidence ID")} {item.evidence_id} · {t("relevance")}{" "}
        {item.relevance_score.toFixed(3)}
      </small>
    </article>
  );
}
function CompareView({ data }: { data: any }) {
  const { t } = useLanguage();
  return (
    <div className="compare-view">
      <h3>
        {data.experiment_a} {t("vs")} {data.experiment_b}
      </h3>
      <div className="compare-columns">
        <div>
          <b>
            {t("Different variables")} · {data.different_variables.length}
          </b>
          {data.different_variables.map((d: any) => (
            <div className="detail-row" key={d.name}>
              <span>{t(d.name)}</span>
              <strong>
                {d.experiment_a} → {d.experiment_b}
              </strong>
            </div>
          ))}
        </div>
        <div>
          <b>
            {t("Same variables")} · {data.same_variables.length}
          </b>
          {data.same_variables.map((d: any) => (
            <div className="detail-row" key={d.name}>
              <span>{t(d.name)}</span>
              <strong>
                {d.value} {d.unit}
              </strong>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
