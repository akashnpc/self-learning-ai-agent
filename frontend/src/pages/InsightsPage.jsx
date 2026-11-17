import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { ErrorNote, formatTime, useLoad } from "../components/common.jsx";

const pct = (v) => (v == null ? "n/a" : `${Math.round(v * 100)}%`);

function Stat({ label, value, hint }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {hint && <div className="muted small">{hint}</div>}
    </div>
  );
}

function RunDetail({ runId }) {
  const { data, error } = useLoad(() => api.evaluation(runId), [runId]);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <p className="muted">Loading…</p>;
  return (
    <div className="table-wrap">
      <table className="compact">
        <thead><tr><th>Case</th><th>Result</th><th>Tools used</th><th>Steps</th><th>Time</th><th>Failed checks</th></tr></thead>
        <tbody>
          {data.results.map((r) => (
            <tr key={r.case_id}>
              <td><code>{r.case_id}</code></td>
              <td><span className={`badge ${r.passed ? "status-completed" : "status-failed"}`}>{r.passed ? "pass" : "fail"}</span></td>
              <td>{r.tools_used.join(", ") || "–"}</td>
              <td>{r.steps}</td>
              <td>{r.latency_s}s</td>
              <td className="step-error">{r.checks.filter((c) => !c.passed).map((c) => c.name).join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Evaluation({ health, onFinished }) {
  const { data, error, reload } = useLoad(() => api.evaluations(), []);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState(null);
  const [open, setOpen] = useState(null);
  const wasRunning = useRef(false);

  useEffect(() => {
    if (data?.running) {
      wasRunning.current = true;
      const t = setTimeout(reload, 3000);
      return () => clearTimeout(t);
    }
    if (wasRunning.current) {
      wasRunning.current = false;
      onFinished?.();
    }
  }, [data, reload, onFinished]);

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      await api.runEvaluation(null);
      await reload();
    } catch (e) {
      setStartError(e);
    } finally {
      setStarting(false);
    }
  }

  return (
    <section className="card">
      <div className="row between wrap">
        <div>
          <h3>Evaluation dataset</h3>
          <p className="muted">
            16 repeatable cases (tools, errors, safety) checked deterministically against an isolated temporary database. Running
            it uses real LLM calls with your API key.
          </p>
        </div>
        <button className="primary" onClick={start} disabled={starting || data?.running || health?.llm_configured === false}>
          {data?.running ? "Running…" : "Run evaluation"}
        </button>
      </div>
      <ErrorNote error={startError || error} />
      {data?.running && <p role="status"><span className="spinner" /> Evaluation in progress. This takes a minute or two.</p>}
      {data && data.runs.length === 0 && !data.running && <p className="muted">No evaluation runs yet. You can also run <code>python -m app.evaluation.run</code> from the backend folder.</p>}
      {data?.runs.map((run) => (
        <div key={run.run_id} className="run">
          <button className="link" onClick={() => setOpen(open === run.run_id ? null : run.run_id)} aria-expanded={open === run.run_id}>
            <strong>{run.run_id}</strong>
          </button>
          <span className="muted"> {formatTime(run.started_at)}</span>
          <div className="stats-row">
            <Stat label="pass rate" value={pct(run.metrics.pass_rate)} hint={`${run.metrics.passed}/${run.metrics.total} cases`} />
            <Stat label="tool selection" value={pct(run.metrics.tool_selection_accuracy)} />
            <Stat label="avg LLM calls" value={run.metrics.avg_llm_calls} />
            <Stat label="avg latency" value={`${run.metrics.avg_latency_s}s`} />
          </div>
          {open === run.run_id && <RunDetail runId={run.run_id} />}
        </div>
      ))}
    </section>
  );
}

export default function InsightsPage({ health }) {
  const { data, error, reload } = useLoad(() => api.insights(), []);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <p className="muted">Loading…</p>;
  const f = data.feedback;

  return (
    <div className="stack">
      <h2>Insights: how feedback changes the agent</h2>
      <p className="muted">
        The language model is never retrained. Feedback changes three things in this application: memory ranking, guidance included
        in future plans, and the tool hints shown to the planner. Everything below is measured from your own data.
      </p>

      <div className="stats-row card">
        <Stat label="tasks run" value={f.tasks_total} hint={`${f.tasks_completed} completed · ${f.tasks_failed} failed`} />
        <Stat label="average rating" value={f.average_rating ?? "–"} hint={`${f.feedback_count} rated`} />
        <Stat label="agent self-score" value={data.self_assessment.average_score ?? "–"} hint={`${data.self_assessment.count} assessed`} />
        <Stat label="guidance from feedback" value={data.memory.guidance_from_feedback} hint={`${data.memory.total} memories total`} />
      </div>

      <section className="card">
        <h3>Rating trend</h3>
        {data.rating_trend.length === 0 ? (
          <p className="muted">Rate some tasks to see the trend.</p>
        ) : (
          <div className="bars" role="img" aria-label="Ratings of the most recent rated tasks, oldest to newest">
            {data.rating_trend.map((r) => (
              <div key={r.task_id} className="bar" title={`Task #${r.task_id}: ${r.rating}/5`} style={{ height: `${r.rating * 20}%` }} data-rating={r.rating} />
            ))}
          </div>
        )}
      </section>

      <section className="card">
        <h3>Tool performance</h3>
        {data.tools.length === 0 ? (
          <p className="muted">No tools have been used yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="compact">
              <thead><tr><th>Tool</th><th>Runs</th><th>Success</th><th>Avg time</th><th>Avg user rating</th></tr></thead>
              <tbody>
                {data.tools.map((t) => (
                  <tr key={t.tool_name}>
                    <td><code>{t.tool_name}</code></td>
                    <td>{t.runs}</td>
                    <td>{Math.round((100 * t.successes) / t.runs)}%</td>
                    <td>{t.avg_duration_ms} ms</td>
                    <td>{t.avg_rating ? `${t.avg_rating} (${t.rated_tasks} rated)` : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.tool_hints.length > 0 && (
          <>
            <h4>Hints currently given to the planner</h4>
            <ul>{data.tool_hints.map((h) => <li key={h}>{h}</li>)}</ul>
          </>
        )}
      </section>

      <section className="card">
        <h3>Memory re-ranking</h3>
        <div className="two-col">
          <div>
            <h4>Promoted by good ratings</h4>
            {data.memory.promoted.length ? <ul>{data.memory.promoted.map((m) => <li key={m.id}>+{m.usefulness} {m.content}</li>)}</ul> : <p className="muted">None yet.</p>}
          </div>
          <div>
            <h4>Demoted by poor ratings</h4>
            {data.memory.demoted.length ? <ul>{data.memory.demoted.map((m) => <li key={m.id}>{m.usefulness} {m.content}</li>)}</ul> : <p className="muted">None yet.</p>}
          </div>
        </div>
      </section>

      <Evaluation health={health} onFinished={reload} />
    </div>
  );
}
