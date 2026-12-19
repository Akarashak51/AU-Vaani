const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

export function wsBaseUrl() {
  if (API_BASE.startsWith("https://")) return API_BASE.replace("https://", "wss://");
  if (API_BASE.startsWith("http://")) return API_BASE.replace("http://", "ws://");
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}`;
}

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg = data?.error?.message || data?.detail || `HTTP ${res.status}`;
    const err = new Error(msg);
    err.status = res.status;
    err.code = data?.error?.code || "HTTP_ERROR";
    err.payload = data;
    throw err;
  }
  return data;
}

export const api = {
  ready: () => request("/api/v1/ready"),

  createSession: (body) =>
    request("/api/v1/sessions", { method: "POST", body: JSON.stringify(body) }),

  getSession: (sessionId, wsToken) =>
    request(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      headers: { "X-Session-Token": wsToken },
    }),

  endSession: (sessionId, wsToken) =>
    request(`/api/v1/sessions/${encodeURIComponent(sessionId)}/end`, {
      method: "POST",
      headers: { "X-Session-Token": wsToken },
    }),

  verifyOtp: (sessionId, wsToken, otp) =>
    request(`/api/v1/sessions/${encodeURIComponent(sessionId)}/auth/verify-otp`, {
      method: "POST",
      headers: { "X-Session-Token": wsToken },
      body: JSON.stringify({ otp }),
    }),

  replaySampleAudio: (sessionId, wsToken, recordingId, useMockStt = false) =>
    request(`/api/v1/sessions/${encodeURIComponent(sessionId)}/sample-audio`, {
      method: "POST",
      headers: { "X-Session-Token": wsToken },
      body: JSON.stringify({ recording_id: recordingId, use_mock_stt: useMockStt }),
    }),

  listEscalations: (supToken, department = "", status = "") => {
    const qs = new URLSearchParams();
    if (department) qs.set("department", department);
    if (status) qs.set("status", status);
    const q = qs.toString() ? `?${qs.toString()}` : "";
    return request(`/api/v1/supervisor/escalations${q}`, {
      headers: { Authorization: `Bearer ${supToken}` },
    });
  },

  ackEscalation: (supToken, interactionId, status = "ACKNOWLEDGED") =>
    request(`/api/v1/supervisor/escalations/${encodeURIComponent(interactionId)}/ack`, {
      method: "POST",
      headers: { Authorization: `Bearer ${supToken}` },
      body: JSON.stringify({ status }),
    }),

  listAudits: (supToken, outcome = "") => {
    const q = outcome ? `?outcome=${encodeURIComponent(outcome)}&limit=30` : "?limit=30";
    return request(`/api/v1/audits${q}`, {
      headers: { Authorization: `Bearer ${supToken}` },
    });
  },

  getAuditTimeline: (supToken, interactionId) =>
    request(`/api/v1/audits/${encodeURIComponent(interactionId)}`, {
      headers: { Authorization: `Bearer ${supToken}` },
    }),

  verifyAuditChain: (supToken, interactionId) =>
    request(`/api/v1/audits/${encodeURIComponent(interactionId)}/verify`, {
      headers: { Authorization: `Bearer ${supToken}` },
    }),

  exportAuditsBlob: async (supToken, format = "json") => {
    const res = await fetch(`${API_BASE}/api/v1/audits/export?format=${format}`, {
      headers: { Authorization: `Bearer ${supToken}` },
    });
    if (!res.ok) throw new Error(`Export failed (HTTP ${res.status})`);
    return res.blob();
  },

  analyticsSummary: (supToken) =>
    request("/api/v1/analytics/summary", {
      headers: { Authorization: `Bearer ${supToken}` },
    }),

  getRates: (productType, segment = "GENERAL") =>
    request(
      `/api/v1/kb/rates?product_type=${encodeURIComponent(productType)}&customer_segment=${encodeURIComponent(segment)}`
    ),

  updateFlags: (adminToken, flags) =>
    request("/api/v1/admin/flags", {
      method: "PATCH",
      headers: { Authorization: `Bearer ${adminToken}` },
      body: JSON.stringify(flags),
    }),
};
