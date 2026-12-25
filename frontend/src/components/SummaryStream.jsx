import { useRef, useState } from "react";
import { Check, Copy, Play, Square, Sparkles } from "lucide-react";
import { subscribeSummaryStream } from "../api/client";

function renderInlineBold(text) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={idx}>{part.slice(2, -2)}</strong>
    ) : (
      <span key={idx}>{part}</span>
    )
  );
}

function FormattedSummary({ content }) {
  const lines = content.split("\n");
  return (
    <div className="summary-formatted">
      {lines.map((line, index) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={index} className="summary-spacer" />;
        if (trimmed.startsWith("### ")) {
          return <h4 key={index}>{renderInlineBold(trimmed.slice(4))}</h4>;
        }
        if (trimmed.startsWith("## ")) {
          return <h4 key={index}>{renderInlineBold(trimmed.slice(3))}</h4>;
        }
        if (trimmed.startsWith("* ") || trimmed.startsWith("- ")) {
          return (
            <div key={index} className="summary-bullet">
              <span className="summary-bullet-dot" aria-hidden="true" />
              <span>{renderInlineBold(trimmed.slice(2))}</span>
            </div>
          );
        }
        return <p key={index}>{renderInlineBold(trimmed)}</p>;
      })}
    </div>
  );
}

export default function SummaryStream({ source, llmConfigured, modelLabel }) {
  const [text, setText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [doneStats, setDoneStats] = useState(null);
  const [error, setError] = useState(null);
  const [copied, setCopied] = useState(false);
  const closeRef = useRef(null);

  function handleStart() {
    if (closeRef.current) closeRef.current();
    setText("");
    setDoneStats(null);
    setError(null);
    setCopied(false);
    setStreaming(true);

    closeRef.current = subscribeSummaryStream({
      source,
      onChunk: (chunk) => setText((prev) => prev + chunk),
      onDone: (stats) => {
        setDoneStats(stats);
        setStreaming(false);
        closeRef.current = null;
      },
      onError: (message) => {
        setError(message);
        setStreaming(false);
        closeRef.current = null;
      },
    });
  }

  function handleStop() {
    if (closeRef.current) {
      closeRef.current();
      closeRef.current = null;
    }
    setStreaming(false);
  }

  async function handleCopy() {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  }

  return (
    <section className="card summary-card">
      <div className="card-header">
        <div>
          <div className="title-with-pill">
            <h3>Live Executive Summary</h3>
            <span className="ai-pill">
              <Sparkles size={11} /> SSE
            </span>
          </div>
          <span className="card-subtle">
            {source ? `Filtered: ${source}` : "All sources"}
            {modelLabel ? ` • ${modelLabel}` : ""}
          </span>
        </div>
        <div className="summary-actions">
          {text && !streaming && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={handleCopy}
              title="Copy summary text"
            >
              {copied ? <Check size={14} /> : <Copy size={14} />}
              {copied ? "Copied" : "Copy"}
            </button>
          )}
          {doneStats && !streaming && (
            <span className="badge badge-neutral">
              {doneStats.analyzed_count ?? 0} analyzed • {doneStats.dlq_count ?? 0} DLQ
            </span>
          )}
          {streaming ? (
            <button type="button" className="btn btn-outline" onClick={handleStop}>
              <Square size={13} /> Stop
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleStart}
              disabled={!llmConfigured}
              title={!llmConfigured ? "Configure an LLM API key in .env first" : "Generate summary"}
            >
              <Play size={13} /> Generate Summary
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}

      <div className="summary-output">
        {!text && !streaming && !error && (
          <div className="summary-placeholder">
            <div className="summary-placeholder-icon">
              <Sparkles size={20} />
            </div>
            <div className="summary-placeholder-title">AI Executive Briefing</div>
            <p className="summary-placeholder-sub">
              Click <strong>Generate Summary</strong> to stream live trends, top issues, urgent
              risks, and follow-up priorities from your analyzed reviews.
            </p>
          </div>
        )}
        {(text || streaming) && (
          <>
            <FormattedSummary content={text} />
            {streaming && (
              <div className="typing-indicator" aria-label="Streaming">
                <span />
                <span />
                <span />
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
