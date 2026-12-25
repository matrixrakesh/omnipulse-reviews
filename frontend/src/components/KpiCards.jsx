import {
  AlertTriangle,
  CheckCircle2,
  Inbox,
  MessageSquareText,
  ShieldAlert,
} from "lucide-react";

const CARDS = [
  {
    key: "total",
    label: "Total Reviews",
    icon: MessageSquareText,
    tone: "indigo",
    getValue: (metrics) => metrics?.total_reviews ?? 0,
  },
  {
    key: "analyzed",
    label: "Analyzed",
    icon: CheckCircle2,
    tone: "emerald",
    getValue: (metrics) => metrics?.analyzed_count ?? 0,
  },
  {
    key: "high_urgency",
    label: "High Urgency",
    icon: AlertTriangle,
    tone: "rose",
    getValue: (metrics) => metrics?.high_urgency_items?.length ?? 0,
  },
  {
    key: "followup",
    label: "Follow-Up Queue",
    icon: Inbox,
    tone: "amber",
    getValue: (metrics) => metrics?.followup_queue?.length ?? 0,
  },
  {
    key: "dlq",
    label: "Unresolved DLQ",
    icon: ShieldAlert,
    tone: "slate",
    getValue: (metrics) => metrics?.dlq_count ?? 0,
  },
];

export default function KpiCards({ metrics, loading }) {
  return (
    <section className="kpi-grid" aria-label="Key metrics">
      {CARDS.map(({ key, label, icon: Icon, tone, getValue }) => (
        <div key={key} className={`kpi-card kpi-${tone}`}>
          <div className="kpi-header">
            <span className="kpi-label">{label}</span>
            <span className="kpi-icon">
              <Icon size={18} />
            </span>
          </div>
          <div className="kpi-value">{loading ? "—" : getValue(metrics)}</div>
        </div>
      ))}
    </section>
  );
}
