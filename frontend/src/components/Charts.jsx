import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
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
  negative: "#ef4444",
};

const URGENCY_COLORS = {
  high: "#ef4444",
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

export default function Charts({ metrics }) {
  const sentimentData = ["positive", "neutral", "negative"]
    .map((key) => ({
      name: formatLabel(key),
      key,
      value: metrics?.sentiment_counts?.[key] ?? 0,
    }))
    .filter((entry) => entry.value > 0);

  const issueData = Object.entries(metrics?.issue_counts || {})
    .map(([key, value]) => ({
      name: formatLabel(key),
      count: value,
    }))
    .sort((a, b) => b.count - a.count);

  const urgencyData = ["high", "medium", "low"].map((key) => ({
    name: formatLabel(key),
    key,
    count: metrics?.urgency_counts?.[key] ?? 0,
  }));

  const hasUrgency = urgencyData.some((item) => item.count > 0);

  return (
    <section className="charts-grid" aria-label="Analytics charts">
      <div className="card">
        <div className="card-header">
          <h3>Sentiment Breakdown</h3>
          <span className="card-subtle">Multi-source share</span>
        </div>
        <div className="chart-box">
          {sentimentData.length === 0 ? (
            <EmptyChart message="Run analysis to visualize sentiment." />
          ) : (
            <ResponsiveContainer width="100%" height={240}>
              <PieChart>
                <Pie
                  data={sentimentData}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={56}
                  outerRadius={86}
                  paddingAngle={3}
                >
                  {sentimentData.map((entry) => (
                    <Cell
                      key={entry.key}
                      fill={SENTIMENT_COLORS[entry.key] || "#6366f1"}
                    />
                  ))}
                </Pie>
                <Tooltip />
                <Legend verticalAlign="bottom" height={28} />
              </PieChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Issue Categories</h3>
          <span className="card-subtle">Multi-label counts</span>
        </div>
        <div className="chart-box">
          {issueData.length === 0 ? (
            <EmptyChart message="No issue labels extracted yet." />
          ) : (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart
                data={issueData}
                layout="vertical"
                margin={{ top: 8, right: 16, left: 20, bottom: 8 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis
                  type="category"
                  dataKey="name"
                  width={120}
                  tick={{ fontSize: 12 }}
                />
                <Tooltip />
                <Bar dataKey="count" fill="#4f46e5" radius={[0, 6, 6, 0]} barSize={20} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Urgency Distribution</h3>
          <span className="card-subtle">Triage priority</span>
        </div>
        <div className="chart-box">
          {!hasUrgency ? (
            <EmptyChart message="No urgency scores yet." />
          ) : (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={urgencyData} margin={{ top: 12, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="count" radius={[6, 6, 0, 0]} barSize={42}>
                  {urgencyData.map((entry) => (
                    <Cell
                      key={entry.key}
                      fill={URGENCY_COLORS[entry.key] || "#6366f1"}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </section>
  );
}
