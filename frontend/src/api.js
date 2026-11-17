// Thin fetch wrapper around the FastAPI backend. Errors are normalised to ApiError.
const BASE = import.meta.env.VITE_API_URL ?? "";

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request(path, { method = "GET", body, form } = {}) {
  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : form,
    });
  } catch {
    throw new ApiError(0, "network", "Cannot reach the backend. Is it running on http://127.0.0.1:8000 ?");
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    const detail = err?.details?.map((d) => `${d.field}: ${d.message}`).join("; ");
    throw new ApiError(res.status, err?.code ?? "http_error", detail || err?.message || res.statusText, err?.details);
  }
  return data;
}

const qs = (params) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== "" && v !== null));
  return s.toString() ? `?${s}` : "";
};

export const api = {
  health: () => request("/api/health"),
  tools: () => request("/api/tools"),
  createTask: (task, conversation_id) => request("/api/tasks", { method: "POST", body: { task, conversation_id } }),
  task: (id) => request(`/api/tasks/${id}`),
  tasks: (params = {}) => request(`/api/tasks${qs(params)}`),
  sendFeedback: (id, body) => request(`/api/tasks/${id}/feedback`, { method: "POST", body }),
  deleteConversation: (id) => request(`/api/conversations/${id}`, { method: "DELETE" }),
  memories: (params = {}) => request(`/api/memories${qs(params)}`),
  searchMemories: (q) => request(`/api/memories/search${qs({ q })}`),
  createMemory: (body) => request("/api/memories", { method: "POST", body }),
  updateMemory: (id, body) => request(`/api/memories/${id}`, { method: "PATCH", body }),
  deleteMemory: (id) => request(`/api/memories/${id}`, { method: "DELETE" }),
  documents: () => request("/api/documents"),
  createDocument: (body) => request("/api/documents", { method: "POST", body }),
  uploadDocument: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/api/documents/upload", { method: "POST", form });
  },
  deleteDocument: (id) => request(`/api/documents/${id}`, { method: "DELETE" }),
  insights: () => request("/api/insights"),
  evaluations: () => request("/api/evaluations"),
  evaluation: (runId) => request(`/api/evaluations/${encodeURIComponent(runId)}`),
  runEvaluation: (case_ids) => request("/api/evaluations/run", { method: "POST", body: { case_ids } }),
};
