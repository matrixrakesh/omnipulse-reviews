import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const SENTIMENT_COLORS = {
  positive: "#10b981",
  neutral: "#64748b",
  negative: "#f43f5e",
};

const URGENCY_COLORS = {
  high: "#f43f5e",
  medium: "#f59e0b",
  low: "#3b82f6",
};

function formatLabel(value) {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function EmptyChart({ message }) {
  return <div className="chart-empty">{message}</div>;
}

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0];
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-title">{label || item.name}</div>
      <div className="chart-tooltip-row">
        <span
          className="chart-tooltip-dot"
          style={{ background: item.payload?.color || item.color || "#6366f1" }}
        />
        <span>{item.value} review{item.value === 1 ? "" : "s"}</span>
      </div>
    </div>
  );
}

export default function Charts({ metrics, theme = "light" }) {
  const isDark = theme === "dark";
  const gridColor = isDark ? "rgba(148, 163, 184, 0.14)" : "#e2e8f0";
  const axisColor = isDark ? "#94a3b8" : "#64748b";
  const valueColor = isDark ? "#e2e8f0" : "#334155";

  const sentimentTotal = ["positive", "neutral", "negative"].reduce(
    (sum, key) => sum + (metrics?.sentiment_counts?.[key] ?? 0),
    0
  );
  const sentimentData = ["positive", "neutral", "negative"]
    .map((key) => ({
      name: formatLabel(key),
      key,
      value: metrics?.sentiment_counts?.[key] ?? 0,
      color: SENTIMENT_COLORS[key],
      pct: sentimentTotal ? Math.round(((metrics?.sentiment_counts?.[key] ?? 0) / sentimentTotal) * 100) : 0,
    }))
    .filter((entry) => entry.value > 0);

  const positivePct = sentimentData.find((d) => d.key === "positive")?.pct ?? 0;

  const issueData = Object.entries(metrics?.issue_counts || {})
    .map(([key, value]) => ({
      name: formatLabel(key),
      count: value,
      color: "#6366f1",
    }))
    .sort((a, b) => b.count - a.count);

  const urgencyData = ["high", "medium", "low"].map((key) => ({
    name: formatLabel(key),
    key,
    count: metrics?.urgency_counts?.[key] ?? 0,
    color: URGENCY_COLORS[key],
  }));

  const hasUrgency = urgencyData.some((item) => item.count > 0);

  return (
    <section className="charts-grid" aria-label="Analytics charts">
      <div className="card chart-card">
        <div className="card-header">
          <div>
            <h3>Sentiment Breakdown</h3>
            <span className="card-subtle">Multi-source share</span>
          </div>
          {sentimentTotal > 0 && (
            <span className="mini-stat mini-stat-emerald">{positivePct}% positive</span>
          )}
        </div>
        <div className="chart-box chart-donut-wrap">
          {sentimentData.length === 0 ? (
            <EmptyChart message="Run analysis to visualize sentiment." />
          ) : (
            <>
              <div className="donut-canvas">
                <ResponsiveContainer width="100%" height={220}>
                  <PieChart>
                    <Pie
                      data={sentimentData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={62}
                      outerRadius={90}
                      paddingAngle={4}
                      strokeWidth={0}
                      isAnimationActive={false}
                    >
                      {sentimentData.map((entry) => (
                        <Cell key={entry.key} fill={entry.color} />
                      ))}
                    </Pie>
                    <Tooltip content={<CustomTooltip />} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="donut-center">
                  <span className="donut-total">{sentimentTotal}</span>
                  <span className="donut-label">Reviews</span>
                </div>
              </div>
              <div className="chart-legend-pills">
                {sentimentData.map((entry) => (
                  <div key={entry.key} className="legend-pill">
                    <span className="legend-dot" style={{ background: entry.color }} />
                    <span className="legend-name">{entry.name}</span>
                    <strong className="legend-value">
                      {entry.value} ({entry.pct}%)
                    </strong>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>

      <div className="card chart-card">
        <div className="card-header">
          <div>
            <h3>Issue Categories</h3>
            <span className="card-subtle">Multi-label frequency</span>
          </div>
          {issueData.length > 0 && (
            <span className="mini-stat">{issueData.length} labels</span>
          )}
        </div>
        <div className="chart-box">
          {issueData.length === 0 ? (
            <EmptyChart message="No issue labels extracted yet." />
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart
                data={issueData}
                layout="vertical"
                margin={{ top: 6, right: 28, left: 6, bottom: 6 }}
              >
                <defs>
                  <linearGradient id="issueGrad" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0%" stopColor="#6366f1" />
                    <stop offset="100%" stopColor="#8b5cf6" />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} horizontal={false} />
                <XAxis
                  type="number"
                  allowDecimals={false}
                  tick={{ fontSize: 11, fill: axisColor }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  type="category"
                  dataKey="name"
                  width={132}
                  tick={{ fontSize: 11.5, fill: valueColor }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: isDark ? "rgba(99,102,241,0.1)" : "#f1f5f9" }} />
                <Bar dataKey="count" fill="url(#issueGrad)" radius={[0, 7, 7, 0]} barSize={19} isAnimationActive={false}>
                  <LabelList
                    dataKey="count"
                    position="right"
                    style={{ fontSize: 11, fontWeight: 600, fill: valueColor }}
                  />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      <div className="card chart-card">
        <div className="card-header">
          <div>
            <h3>Urgency Distribution</h3>
            <span className="card-subtle">Support triage priority</span>
          </div>
          {hasUrgency && (
            <span className="mini-stat mini-stat-rose">
              {metrics?.urgency_counts?.high ?? 0} high
            </span>
          )}
        </div>
        <div className="chart-box">
          {!hasUrgency ? (
            <EmptyChart message="No urgency scores yet." />
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={urgencyData} margin={{ top: 24, right: 16, left: -12, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
                <XAxis
                  dataKey="name"
                  tick={{ fontSize: 12, fill: valueColor, fontWeight: 500 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  allowDecimals={false}
                  tick={{ fontSize: 11, fill: axisColor }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: isDark ? "rgba(148,163,184,0.08)" : "#f1f5f9" }} />
                <Bar dataKey="count" radius={[8, 8, 2, 2]} barSize={46} isAnimationActive={false}>
                  {urgencyData.map((entry) => (
                    <Cell key={entry.key} fill={entry.color} />
                  ))}
                  <LabelList
                    dataKey="count"
                    position="top"
                    style={{ fontSize: 12, fontWeight: 700, fill: valueColor }}
                  />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </section>
  );
}
