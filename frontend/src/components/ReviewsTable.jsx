import { useMemo, useState } from "react";
import { Search, Star } from "lucide-react";

function formatLabel(value) {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function getInitials(name) {
  const parts = String(name || "A")
    .trim()
    .split(/\s+/)
    .slice(0, 2);
  return parts.map((p) => p[0]?.toUpperCase() || "").join("") || "A";
}

const AVATAR_TONES = ["av-indigo", "av-emerald", "av-violet", "av-amber", "av-sky", "av-rose"];
function avatarTone(name) {
  let hash = 0;
  for (const ch of String(name || "")) hash = (hash * 31 + ch.charCodeAt(0)) % AVATAR_TONES.length;
  return AVATAR_TONES[Math.abs(hash) % AVATAR_TONES.length];
}

export default function ReviewsTable({ insights = [], dlq = [], sources = [] }) {
  const [tab, setTab] = useState("insights");
  const [search, setSearch] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [sentimentFilter, setSentimentFilter] = useState("");
  const [urgencyFilter, setUrgencyFilter] = useState("");
  const [followupOnly, setFollowupOnly] = useState(false);

  const filteredInsights = useMemo(() => {
    const q = search.trim().toLowerCase();
    return insights.filter((item) => {
      if (sourceFilter && item.review.source !== sourceFilter) return false;
      if (sentimentFilter && item.insight.sentiment !== sentimentFilter) return false;
      if (urgencyFilter && item.insight.urgency !== urgencyFilter) return false;
      if (followupOnly && !item.insight.requires_followup) return false;
      if (!q) return true;
      return (
        item.review.text.toLowerCase().includes(q) ||
        item.review.author.toLowerCase().includes(q) ||
        item.review.review_id.toLowerCase().includes(q) ||
        item.insight.actionable_summary.toLowerCase().includes(q)
      );
    });
  }, [insights, search, sourceFilter, sentimentFilter, urgencyFilter, followupOnly]);

  const filteredDlq = useMemo(() => {
    const q = search.trim().toLowerCase();
    return dlq.filter((record) => {
      if (sourceFilter && record.review.source !== sourceFilter) return false;
      if (!q) return true;
      return (
        record.review.text.toLowerCase().includes(q) ||
        record.review.review_id.toLowerCase().includes(q) ||
        record.error_type.toLowerCase().includes(q) ||
        (record.last_error || record.error_message).toLowerCase().includes(q)
      );
    });
  }, [dlq, search, sourceFilter]);

  return (
    <section className="card table-card">
      <div className="card-header table-header">
        <div className="tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "insights"}
            className={`tab-btn ${tab === "insights" ? "active" : ""}`}
            onClick={() => setTab("insights")}
          >
            Analyzed Reviews <span className="tab-count">{insights.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "dlq"}
            className={`tab-btn ${tab === "dlq" ? "active" : ""}`}
            onClick={() => setTab("dlq")}
          >
            DLQ Records <span className="tab-count">{dlq.length}</span>
          </button>
        </div>

        <div className="filters-row">
          <div className="search-input">
            <Search size={15} />
            <input
              type="search"
              placeholder="Search text, author, ID..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>

          <select
            aria-label="Filter by source"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
          >
            <option value="">All sources</option>
            {sources.map((src) => (
              <option key={src} value={src}>
                {src}
              </option>
            ))}
          </select>

          {tab === "insights" && (
            <>
              <select
                aria-label="Filter by sentiment"
                value={sentimentFilter}
                onChange={(e) => setSentimentFilter(e.target.value)}
              >
                <option value="">All sentiment</option>
                <option value="positive">Positive</option>
                <option value="neutral">Neutral</option>
                <option value="negative">Negative</option>
              </select>

              <select
                aria-label="Filter by urgency"
                value={urgencyFilter}
                onChange={(e) => setUrgencyFilter(e.target.value)}
              >
                <option value="">All urgency</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>

              <label className="checkbox-label">
                <input
                  type="checkbox"
                  checked={followupOnly}
                  onChange={(e) => setFollowupOnly(e.target.checked)}
                />
                Follow-up only
              </label>
            </>
          )}
        </div>
      </div>

      {tab === "insights" ? (
        <div className="table-wrap">
          {filteredInsights.length === 0 ? (
            <div className="table-empty">
              {insights.length === 0
                ? "No analyzed reviews yet. Ingest reviews and run analysis."
                : "No reviews match your current filters."}
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Author & Source</th>
                  <th>Review</th>
                  <th>Sentiment</th>
                  <th>Issues</th>
                  <th>Urgency</th>
                  <th>Actionable Summary</th>
                </tr>
              </thead>
              <tbody>
                {filteredInsights.map((item) => (
                  <tr key={`${item.review.source}-${item.review.review_id}`}>
                    <td>
                      <div className="author-cell">
                        <span className={`avatar ${avatarTone(item.review.author)}`}>
                          {getInitials(item.review.author)}
                        </span>
                        <div>
                          <div className="cell-primary">{item.review.author}</div>
                          <div className="cell-meta">
                            <span className={`source-pill source-${item.review.source}`}>
                              {item.review.source}
                            </span>
                            {item.review.rating != null && (
                              <span className="rating-pill">
                                <Star size={11} fill="currentColor" /> {item.review.rating}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="cell-review">{item.review.text}</td>
                    <td>
                      <span className={`badge badge-sentiment-${item.insight.sentiment}`}>
                        {formatLabel(item.insight.sentiment)}
                      </span>
                    </td>
                    <td>
                      <div className="chip-list">
                        {item.insight.issues.length === 0 ? (
                          <span className="muted">—</span>
                        ) : (
                          item.insight.issues.map((issue) => (
                            <span key={issue} className="chip">
                              {formatLabel(issue)}
                            </span>
                          ))
                        )}
                      </div>
                    </td>
                    <td>
                      <span className={`badge badge-urgency-${item.insight.urgency}`}>
                        {formatLabel(item.insight.urgency)}
                      </span>
                      {item.insight.requires_followup && (
                        <div className="followup-tag">● Follow-up</div>
                      )}
                    </td>
                    <td className="cell-summary">{item.insight.actionable_summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ) : (
        <div className="table-wrap">
          {filteredDlq.length === 0 ? (
            <div className="table-empty">
              {dlq.length === 0
                ? "No DLQ records — all analyzed reviews validated cleanly."
                : "No DLQ records match your current filters."}
            </div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Source & ID</th>
                  <th>Review Text</th>
                  <th>Error Type</th>
                  <th>Last Error</th>
                  <th>Attempts</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {filteredDlq.map((record) => (
                  <tr key={`${record.review.source}-${record.review.review_id}`}>
                    <td>
                      <div className="cell-primary mono">{record.review.review_id}</div>
                      <span className={`source-pill source-${record.review.source}`}>
                        {record.review.source}
                      </span>
                    </td>
                    <td className="cell-review">{record.review.text}</td>
                    <td>
                      <code className="error-code">{record.error_type}</code>
                    </td>
                    <td className="cell-summary">{record.last_error || record.error_message}</td>
                    <td className="mono">{record.attempts}</td>
                    <td>
                      {record.resolved_at ? (
                        <span className="badge badge-sentiment-positive">Resolved</span>
                      ) : (
                        <span className="badge badge-sentiment-negative">Open</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
