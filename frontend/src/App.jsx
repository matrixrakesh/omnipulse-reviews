import { useCallback, useEffect, useState } from "react";
import { Activity, RefreshCw } from "lucide-react";
import { fetchDashboard, fetchHealth, getApiBaseUrl } from "./api/client";
import Charts from "./components/Charts";
import IngestPanel from "./components/IngestPanel";
import KpiCards from "./components/KpiCards";
import ReviewsTable from "./components/ReviewsTable";
import SummaryStream from "./components/SummaryStream";

export default function App() {
  const [health, setHealth] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [sourceFilter, setSourceFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadData = useCallback(async (selectedSource = sourceFilter) => {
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
  }, [sourceFilter]);

  useEffect(() => {
    loadData(sourceFilter);
  }, [sourceFilter, loadData]);

  const sources = dashboard?.sources || ["apple_appstore", "csv", "google_play", "youtube"];
  const llmConfigured = Boolean(health?.llm_configured);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Activity size={20} />
          </div>
          <div>
            <h1>OmniPulse</h1>
            <p className="brand-sub">Multi-Source Review Intelligence Engine</p>
          </div>
        </div>

        <div className="topbar-controls">
          {health && (
            <div className="status-pills">
              <span className="badge badge-neutral">
                <span className="dot dot-online" /> API Online
              </span>
              <span
                className={`badge ${
                  llmConfigured ? "badge-sentiment-positive" : "badge-urgency-medium"
                }`}
              >
                {llmConfigured
                  ? `${health.llm_provider} • ${health.llm_model}`
                  : "LLM Key Missing"}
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
          <SummaryStream source={sourceFilter} llmConfigured={llmConfigured} />
        </div>

        <Charts metrics={dashboard?.metrics} />

        <ReviewsTable
          insights={dashboard?.insights}
          dlq={dashboard?.dlq}
          sources={sources}
        />
      </main>
    </div>
  );
}
