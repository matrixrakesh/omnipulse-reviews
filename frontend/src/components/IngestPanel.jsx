import { useState } from "react";
import {
  Download,
  FileSpreadsheet,
  Loader2,
  PlaySquare,
  Smartphone,
  Sparkles,
  Store,
} from "lucide-react";
import { analyzeReviews, ingestReviews } from "../api/client";

const DEFAULT_CSV_SAMPLE = `review_id,author,rating,text,timestamp
demo-1,Maya,1,Billing failed twice and support has not replied.,2026-12-20T10:00:00Z
demo-2,Arjun,5,Super fast workflow and clean interface!,2026-12-21T12:00:00Z`;

const SOURCE_OPTIONS = [
  { value: "apple_appstore", label: "App Store", icon: Store },
  { value: "google_play", label: "Play Store", icon: Smartphone },
  { value: "csv", label: "CSV", icon: FileSpreadsheet },
  { value: "youtube", label: "YouTube", icon: PlaySquare },
];

export default function IngestPanel({ llmConfigured, onActionComplete }) {
  const [source, setSource] = useState("apple_appstore");
  const [appId, setAppId] = useState("434613896");
  const [country, setCountry] = useState("in");
  const [lang, setLang] = useState("en");
  const [count, setCount] = useState(50);
  const [sort, setSort] = useState("newest");
  const [csvContent, setCsvContent] = useState(DEFAULT_CSV_SAMPLE);
  const [videoId, setVideoId] = useState("");
  const [maxResults, setMaxResults] = useState(50);
  const [order, setOrder] = useState("time");
  const [youtubeApiKey, setYoutubeApiKey] = useState("");

  const [onlyUnanalyzed, setOnlyUnanalyzed] = useState(true);
  const [maxConcurrency, setMaxConcurrency] = useState(5);

  const [ingesting, setIngesting] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [feedback, setFeedback] = useState(null);

  function buildParams() {
    if (source === "apple_appstore") {
      return { app_id: appId.trim(), country: country.trim() || "in" };
    }
    if (source === "google_play") {
      return {
        app_id: appId.trim(),
        lang: lang.trim() || "en",
        country: country.trim() || "in",
        count: Number(count) || 50,
        sort,
      };
    }
    if (source === "csv") {
      return { csv_content: csvContent };
    }
    const params = {
      video_id: videoId.trim(),
      max_results: Number(maxResults) || 50,
      order,
    };
    if (youtubeApiKey.trim()) {
      params.api_key = youtubeApiKey.trim();
    }
    return params;
  }

  async function handleIngest(event) {
    event.preventDefault();
    setIngesting(true);
    setFeedback(null);
    try {
      const result = await ingestReviews(source, buildParams());
      setFeedback({
        type: "success",
        message: `Fetched ${result.fetched_count} review(s): ${result.new_count} new, ${result.duplicate_count} duplicate.`,
      });
      if (onActionComplete) await onActionComplete();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setIngesting(false);
    }
  }

  async function handleAnalyze() {
    setAnalyzing(true);
    setFeedback(null);
    try {
      const result = await analyzeReviews({
        only_unanalyzed: onlyUnanalyzed,
        max_concurrency: Number(maxConcurrency) || 5,
      });
      const { analyzed_count, dlq_count } = result.metrics;
      setFeedback({
        type: dlq_count > 0 ? "warning" : "success",
        message: `Analysis complete: ${analyzed_count} analyzed, ${dlq_count} routed to DLQ.`,
      });
      if (onActionComplete) await onActionComplete();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setAnalyzing(false);
    }
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h3>Ingest & Analyze</h3>
          <span className="card-subtle">Pull fresh reviews & run extraction</span>
        </div>
      </div>

      <div className="source-tabs" role="tablist" aria-label="Select data source">
        {SOURCE_OPTIONS.map(({ value, label, icon: Icon }) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={source === value}
            className={`source-tab ${source === value ? "active" : ""}`}
            onClick={() => {
              setSource(value);
              setFeedback(null);
            }}
          >
            <Icon size={15} />
            <span>{label}</span>
          </button>
        ))}
      </div>

      <form onSubmit={handleIngest} className="stack-md">
        {source === "apple_appstore" && (
          <div className="field-row">
            <div className="field">
              <label htmlFor="as-app-id">App ID</label>
              <input
                id="as-app-id"
                type="text"
                value={appId}
                onChange={(e) => setAppId(e.target.value)}
                placeholder="e.g. 434613896"
                required
              />
            </div>
            <div className="field field-sm">
              <label htmlFor="as-country">Country</label>
              <input
                id="as-country"
                type="text"
                maxLength={2}
                value={country}
                onChange={(e) => setCountry(e.target.value)}
                placeholder="in"
              />
            </div>
          </div>
        )}

        {source === "google_play" && (
          <>
            <div className="field">
              <label htmlFor="gp-app-id">Package ID</label>
              <input
                id="gp-app-id"
                type="text"
                value={appId}
                onChange={(e) => setAppId(e.target.value)}
                placeholder="e.g. com.example.app"
                required
              />
            </div>
            <div className="field-row">
              <div className="field">
                <label htmlFor="gp-lang">Lang</label>
                <input
                  id="gp-lang"
                  type="text"
                  value={lang}
                  onChange={(e) => setLang(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="gp-country">Country</label>
                <input
                  id="gp-country"
                  type="text"
                  maxLength={2}
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="gp-count">Count</label>
                <input
                  id="gp-count"
                  type="number"
                  min={1}
                  max={1000}
                  value={count}
                  onChange={(e) => setCount(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="gp-sort">Sort</label>
                <select
                  id="gp-sort"
                  value={sort}
                  onChange={(e) => setSort(e.target.value)}
                >
                  <option value="newest">Newest</option>
                  <option value="most_relevant">Most Relevant</option>
                  <option value="rating">Rating</option>
                </select>
              </div>
            </div>
          </>
        )}

        {source === "csv" && (
          <div className="field">
            <label htmlFor="csv-content">CSV Payload</label>
            <textarea
              id="csv-content"
              rows={4}
              value={csvContent}
              onChange={(e) => setCsvContent(e.target.value)}
              placeholder="review_id,author,rating,text,timestamp"
              required
            />
          </div>
        )}

        {source === "youtube" && (
          <>
            <div className="field-row">
              <div className="field">
                <label htmlFor="yt-video-id">Video ID</label>
                <input
                  id="yt-video-id"
                  type="text"
                  value={videoId}
                  onChange={(e) => setVideoId(e.target.value)}
                  placeholder="e.g. dQw4w9WgXcQ"
                  required
                />
              </div>
              <div className="field field-sm">
                <label htmlFor="yt-max">Max</label>
                <input
                  id="yt-max"
                  type="number"
                  min={1}
                  max={500}
                  value={maxResults}
                  onChange={(e) => setMaxResults(e.target.value)}
                />
              </div>
              <div className="field field-sm">
                <label htmlFor="yt-order">Order</label>
                <select
                  id="yt-order"
                  value={order}
                  onChange={(e) => setOrder(e.target.value)}
                >
                  <option value="time">Recent</option>
                  <option value="relevance">Relevance</option>
                </select>
              </div>
            </div>
            <div className="field">
              <label htmlFor="yt-key">
                API Key <span className="muted">(optional if YOUTUBE_API_KEY is in .env)</span>
              </label>
              <input
                id="yt-key"
                type="password"
                value={youtubeApiKey}
                onChange={(e) => setYoutubeApiKey(e.target.value)}
                placeholder="Uses backend .env key when blank"
              />
            </div>
          </>
        )}

        <div className="panel-actions">
          <button type="submit" className="btn btn-primary" disabled={ingesting}>
            {ingesting ? <Loader2 size={15} className="spin" /> : <Download size={15} />}
            {ingesting ? "Ingesting..." : "Ingest Reviews"}
          </button>
        </div>
      </form>

      <div className="divider" />

      <div className="analyze-bar">
        <div className="analyze-options">
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={onlyUnanalyzed}
              onChange={(e) => setOnlyUnanalyzed(e.target.checked)}
            />
            Unanalyzed only
          </label>
          <div className="inline-field">
            <label htmlFor="max-conc">Concurrency</label>
            <input
              id="max-conc"
              type="number"
              min={1}
              max={100}
              value={maxConcurrency}
              onChange={(e) => setMaxConcurrency(e.target.value)}
            />
          </div>
        </div>
        <button
          type="button"
          className="btn btn-accent"
          disabled={analyzing || !llmConfigured}
          onClick={handleAnalyze}
          title={!llmConfigured ? "Configure an LLM API key in .env first" : "Analyze stored reviews"}
        >
          {analyzing ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}
          {analyzing ? "Analyzing..." : "Run Analysis"}
        </button>
      </div>

      {!llmConfigured && (
        <p className="hint-text">
          LLM analysis is disabled until an API key is configured in backend <code>.env</code>.
        </p>
      )}

      {feedback && (
        <div className={`banner banner-${feedback.type}`} role="status">
          {feedback.message}
        </div>
      )}
    </section>
  );
}
