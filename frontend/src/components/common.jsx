import { useCallback, useEffect, useState } from "react";

export function StatusBadge({ status }) {
  return <span className={`badge status-${status}`}>{status}</span>;
}

export function ErrorNote({ error }) {
  return error ? <div className="alert error" role="alert">{error.message ?? String(error)}</div> : null;
}

export function formatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

export function Stars({ value }) {
  if (!value) return <span className="muted">—</span>;
  return (
    <span className="stars" aria-label={`${value} of 5`}>
      {"★".repeat(value)}
      <span className="dim">{"★".repeat(5 - value)}</span>
    </span>
  );
}

/** Load data on mount / when deps change; exposes reload(). */
export function useLoad(fn, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => {
    setLoading(true);
    return fn()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }, deps);
  useEffect(() => {
    load();
  }, [load]);
  return { data, error, loading, reload: load, setData };
}
