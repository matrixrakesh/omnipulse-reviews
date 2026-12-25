const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

function formatErrorDetail(detail, fallback) {
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const loc = Array.isArray(item.loc) ? item.loc.slice(1).join(".") : "";
        return loc ? `${loc}: ${item.msg}` : item.msg;
      })
      .join(" | ");
  }
  return fallback;
}

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = await response.json();
      message = formatErrorDetail(payload.detail, message);
    } catch {
      // keep fallback HTTP error text
    }
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }

  return response.json();
}

export function getApiBaseUrl() {
  return API_BASE_URL;
}

export function fetchHealth() {
  return request("/health");
}

export function fetchDashboard({ source = "", includeResolved = true } = {}) {
  const params = new URLSearchParams();
  if (source) params.set("source", source);
  params.set("include_resolved", String(includeResolved));
  return request(`/dashboard?${params.toString()}`);
}

export function ingestReviews(source, params) {
  return request("/ingest", {
    method: "POST",
    body: JSON.stringify({ source, params }),
  });
}

export function analyzeReviews(payload = { only_unanalyzed: true }) {
  return request("/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function subscribeSummaryStream({ source = "", onChunk, onDone, onError }) {
  const params = new URLSearchParams();
  if (source) params.set("source", source);
  const query = params.toString();
  const url = `${API_BASE_URL}/summary/stream${query ? `?${query}` : ""}`;

  const eventSource = new EventSource(url);
  let closedByApp = false;

  eventSource.addEventListener("chunk", (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.text && onChunk) onChunk(data.text);
    } catch (err) {
      if (onError) onError(err.message || "Failed to parse summary chunk.");
    }
  });

  eventSource.addEventListener("done", (event) => {
    closedByApp = true;
    eventSource.close();
    try {
      const data = JSON.parse(event.data);
      if (onDone) onDone(data);
    } catch {
      if (onDone) onDone({});
    }
  });

  eventSource.addEventListener("error", (event) => {
    if (closedByApp) return;
    closedByApp = true;
    eventSource.close();
    if (event.data) {
      try {
        const data = JSON.parse(event.data);
        if (onError) {
          onError(data.message || data.error_type || "Summary stream error.");
          return;
        }
      } catch {
        // fall through to generic message
      }
    }
    if (onError) {
      onError(
        "Unable to stream summary. Verify the backend is running and an LLM API key is configured in .env."
      );
    }
  });

  return () => {
    closedByApp = true;
    eventSource.close();
  };
}
