const API_KEY_STORAGE = "anvaya_api_key";

// The key lives in sessionStorage (cleared when the tab closes), not localStorage, so a shared
// workstation does not keep it. A real deployment should use a login session instead.
export function getStoredApiKey() {
  try {
    return sessionStorage.getItem(API_KEY_STORAGE) || "";
  } catch {
    return "";
  }
}

export function setStoredApiKey(key) {
  try {
    localStorage.removeItem(API_KEY_STORAGE); // drop keys saved by earlier builds
    if (key) {
      sessionStorage.setItem(API_KEY_STORAGE, key);
    } else {
      sessionStorage.removeItem(API_KEY_STORAGE);
    }
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

function formatError(status, body, headers) {
  if (status === 401) return "API key missing or invalid. Set it with the API Key button in the header.";
  if (status === 429) {
    const wait = headers?.get("Retry-After");
    return `Rate limit reached. Try again${wait ? ` in ${wait}s` : " shortly"}.`;
  }
  if (!body) return `Request failed with HTTP ${status}`;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail
      .map((err) => {
        const loc = Array.isArray(err.loc) ? err.loc.slice(1).join(".") : "";
        return loc ? `${loc}: ${err.msg}` : err.msg;
      })
      .join(" · ");
  }
  return `Request failed with HTTP ${status}`;
}

async function request(path, options = {}) {
  const headers = {
    Accept: "application/json",
    ...(options.body ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };
  const apiKey = getStoredApiKey().trim();
  if (apiKey && path.startsWith("/api/")) {
    headers["X-API-Key"] = apiKey;
  }

  let res;
  try {
    res = await fetch(path, { ...options, headers });
  } catch {
    // fetch only fails like this when the server that served the page is gone; when the API is
    // down behind a running console server, that server answers 500/502 instead (see App.jsx)
    const err = new Error("Lost connection to the console server. Reload the page once it is running again.");
    err.status = 0;
    throw err;
  }
  const text = await res.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }

  if (!res.ok) {
    const err = new Error(formatError(res.status, data, res.headers));
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return { status: res.status, data };
}

export const api = {
  health: () => request("/health").then((r) => r.data),
  version: () => request("/version").then((r) => r.data),

  reviewReasons: () => request("/api/v1/reviews/reasons").then((r) => r.data),
  listReviews: (params = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
    });
    return request(`/api/v1/reviews?${q.toString()}`).then((r) => r.data);
  },
  resolveReview: (reviewId, decision) =>
    request(`/api/v1/reviews/${reviewId}`, {
      method: "PATCH",
      body: JSON.stringify({ decision }),
    }).then((r) => r.data),

  matchRecord: (payload, limit = 10) =>
    request(`/api/v1/match?limit=${limit}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }).then((r) => r.data),

  ingestRecord: (payload) =>
    request("/api/v1/records", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  ingestBatch: (records) =>
    request("/api/v1/batches", {
      method: "POST",
      body: JSON.stringify({ records }),
    }).then((r) => r.data),

  getRecord: (recordId) =>
    request(`/api/v1/records/${encodeURIComponent(recordId)}`).then((r) => r.data),

  detachRecord: (recordId, reason) =>
    request(`/api/v1/records/${encodeURIComponent(recordId)}/detach`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }).then((r) => r.data),

  getEntityRecords: (entityId) =>
    request(`/api/v1/entities/${encodeURIComponent(entityId)}/records`).then((r) => r.data),
};
