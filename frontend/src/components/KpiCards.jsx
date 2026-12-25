import {
  AlertTriangle,
  CheckCircle2,
  Inbox,
  MessageSquareText,
  ShieldAlert,
} from "lucide-react";

function pct(part, total) {
  if (!total) return 0;
  return Math.round((part / total) * 100);
}

export default function KpiCards({ metrics, loading }) {
  const total = metrics?.total_reviews ?? 0;
  const analyzed = metrics?.analyzed_count ?? 0;
  const highUrgency = metrics?.high_urgency_items?.length ?? 0;
  const followup = metrics?.followup_queue?.length ?? 0;
  const dlq = metrics?.dlq_count ?? 0;
  const coverage = pct(analyzed, total);

  const cards = [
    {
      key: "total",
      label: "Total Reviews",
      value: total,
      meta: total > 0 ? "Deduplicated across sources" : "Awaiting ingestion",
      icon: MessageSquareText,
      tone: "indigo",
    },
    {
      key: "analyzed",
      label: "Analyzed",
      value: analyzed,
      meta: total > 0 ? `${coverage}% coverage` : "Ready for extraction",
      icon: CheckCircle2,
      tone: "emerald",
      progress: total > 0 ? coverage : 0,
    },
    {
      key: "high_urgency",
      label: "High Urgency",
      value: highUrgency,
      meta: analyzed > 0 ? `${pct(highUrgency, analyzed)}% of analyzed` : "No urgent alerts",
      icon: AlertTriangle,
      tone: "rose",
    },
    {
      key: "followup",
      label: "Follow-Up Queue",
      value: followup,
      meta: followup > 0 ? "Warrants support action" : "Queue is clear",
      icon: Inbox,
      tone: "amber",
    },
    {
      key: "dlq",
      label: "Unresolved DLQ",
      value: dlq,
      meta: dlq > 0 ? "Needs retry inspection" : "All validations passing",
      icon: ShieldAlert,
      tone: dlq > 0 ? "rose" : "slate",
    },
  ];

  return (
    <section className="kpi-grid" aria-label="Key metrics">
      {cards.map(({ key, label, value, meta, icon: Icon, tone, progress }) => (
        <div key={key} className={`kpi-card kpi-${tone}`}>
          <div className="kpi-accent" aria-hidden="true" />
          <div className="kpi-header">
            <span className="kpi-label">{label}</span>
            <span className="kpi-icon">
              <Icon size={17} strokeWidth={2.1} />
            </span>
          </div>
          <div className="kpi-value">{loading ? "—" : value}</div>
          <div className="kpi-meta">{loading ? "Loading..." : meta}</div>
          {progress !== undefined && !loading && (
            <div className="kpi-progress" aria-label={`${progress}% analyzed`}>
              <div className="kpi-progress-bar" style={{ width: `${progress}%` }} />
            </div>
          )}
        </div>
      ))}
    </section>
  );
}
