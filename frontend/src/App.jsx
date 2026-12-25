import { useCallback, useEffect, useState } from "react";
import { Activity, Moon, RefreshCw, Sun } from "lucide-react";
import { fetchDashboard, fetchHealth, getApiBaseUrl } from "./api/client";
import Charts from "./components/Charts";
import IngestPanel from "./components/IngestPanel";
import KpiCards from "./components/KpiCards";
import ReviewsTable from "./components/ReviewsTable";
import SummaryStream from "./components/SummaryStream";

export default function App() {
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("omnipulse_theme") || "light";
    } catch {
      return "light";
    }
  });
  const [health, setHealth] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [sourceFilter, setSourceFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("omnipulse_theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const loadData = useCallback(
    async (selectedSource = sourceFilter) => {
      setLoading(true);
      setError(null);
      try {
        const [healthData, dashboardData] = await Promise.all([
          fetchHealth(),
          fetchDashboard({ source: selectedSource, includeResolved: true }),
        ]);
        setHealth(healthData);
        setDashboard(dashboardData);
      } catch (err) {
        setError(
          `Unable to reach backend at ${getApiBaseUrl()}. ${err.message || ""}`.trim()
        );
      } finally {
        setLoading(false);
      }
    },
    [sourceFilter]
  );

  useEffect(() => {
    loadData(sourceFilter);
  }, [sourceFilter, loadData]);

  const sources = dashboard?.sources || ["apple_appstore", "csv", "google_play", "youtube"];
  const llmConfigured = Boolean(health?.llm_configured);
  const modelLabel = health?.llm_configured
    ? `${health.llm_provider} • ${health.llm_model}`
    : null;

  return (
    <div className="app-shell">
      <div className="ambient-bg" aria-hidden="true" />
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Activity size={20} strokeWidth={2.4} />
          </div>
          <div>
            <div className="brand-title-row">
              <h1>OmniPulse</h1>
              <span className="version-tag">v0.1</span>
            </div>
            <p className="brand-sub">Multi-Source Review Intelligence Engine</p>
          </div>
        </div>

        <div className="topbar-controls">
          {health && (
            <div className="status-pills">
              <span className="badge badge-online">
                <span className="dot dot-online" /> API Online
              </span>
              <span
                className={`badge ${
                  llmConfigured ? "badge-model" : "badge-urgency-medium"
                }`}
              >
                {llmConfigured ? modelLabel : "LLM Key Missing"}
              </span>
            </div>
          )}

          <select
            aria-label="Global source filter"
            className="topbar-select"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
          >
            <option value="">All Sources</option>
            {sources.map((src) => (
              <option key={src} value={src}>
                {src}
              </option>
            ))}
          </select>

          <button
            type="button"
            className="btn btn-icon"
            onClick={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
            aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`}
            title={`Switch to ${theme === "light" ? "dark" : "light"} mode`}
          >
            {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
          </button>

          <button
            type="button"
            className="btn btn-outline"
            onClick={() => loadData(sourceFilter)}
            disabled={loading}
          >
            <RefreshCw size={15} className={loading ? "spin" : ""} /> Refresh
          </button>
        </div>
      </header>

      <main className="main-content">
        {error && (
          <div className="banner banner-error" role="alert">
            {error}
          </div>
        )}

        <KpiCards metrics={dashboard?.metrics} loading={loading && !dashboard} />

        <div className="workspace-grid">
          <IngestPanel
            llmConfigured={llmConfigured}
            onActionComplete={() => loadData(sourceFilter)}
          />
          <SummaryStream
            source={sourceFilter}
            llmConfigured={llmConfigured}
            modelLabel={modelLabel}
          />
        </div>

        <Charts metrics={dashboard?.metrics} theme={theme} />

        <ReviewsTable
          insights={dashboard?.insights}
          dlq={dashboard?.dlq}
          sources={sources}
        />
      </main>
    </div>
  );
}
