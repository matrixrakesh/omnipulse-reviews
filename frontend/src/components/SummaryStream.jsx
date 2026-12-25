import { useRef, useState } from "react";
import { Loader2, Play, Square, Sparkles } from "lucide-react";
import { subscribeSummaryStream } from "../api/client";

export default function SummaryStream({ source, llmConfigured }) {
  const [text, setText] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [doneStats, setDoneStats] = useState(null);
  const [error, setError] = useState(null);
  const closeRef = useRef(null);

  function handleStart() {
    if (closeRef.current) {
      closeRef.current();
    }
    setText("");
    setDoneStats(null);
    setError(null);
    setStreaming(true);

    closeRef.current = subscribeSummaryStream({
      source,
      onChunk: (chunk) => {
        setText((prev) => prev + chunk);
      },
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

  return (
    <section className="card summary-card">
      <div className="card-header">
        <div>
          <h3>Live Executive Summary</h3>
          <span className="card-subtle">
            Streamed via SSE{source ? ` • Filtered: ${source}` : " • All sources"}
          </span>
        </div>
        <div className="summary-actions">
          {doneStats && !streaming && (
            <span className="badge badge-neutral">
              {doneStats.analyzed_count ?? 0} analyzed • {doneStats.dlq_count ?? 0} DLQ
            </span>
          )}
          {streaming ? (
            <button type="button" className="btn btn-outline" onClick={handleStop}>
              <Square size={14} /> Stop
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleStart}
              disabled={!llmConfigured}
              title={!llmConfigured ? "Configure an LLM API key in .env first" : "Generate summary"}
            >
              <Play size={14} /> Generate Summary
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
            <Sparkles size={18} />
            <span>
              Click <strong>Generate Summary</strong> to stream a live stakeholder briefing from
              analyzed feedback.
            </span>
          </div>
        )}
        {(text || streaming) && (
          <div className="summary-text">
            {text}
            {streaming && (
              <span className="stream-cursor" aria-label="Streaming">
                <Loader2 size={14} className="spin" />
              </span>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
