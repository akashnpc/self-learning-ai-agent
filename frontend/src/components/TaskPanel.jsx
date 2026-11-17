import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import FeedbackForm from "./FeedbackForm.jsx";
import { ErrorNote, StatusBadge, formatTime } from "./common.jsx";

const ACTIVE = new Set(["pending", "running"]);
const STEP_ICON = { pending: "○", running: "◔", completed: "✓", failed: "✕", skipped: "–" };

function StepList({ steps }) {
  if (!steps.length) return <p className="muted">No tool steps (the agent answered directly).</p>;
  return (
    <ol className="steps">
      {steps.map((s) => (
        <li key={s.id} className={`step step-${s.status}`}>
          <span className="icon" aria-hidden="true">{STEP_ICON[s.status]}</span>
          <div className="body">
            <div className="line">
              <strong>{s.title}</strong>
              {s.tool_name ? <span className="badge tool">{s.tool_name}</span> : <span className="badge">reasoning</span>}
              <StatusBadge status={s.status} />
              {s.attempts > 1 && <span className="muted">{s.attempts} attempts</span>}
            </div>
            {s.rationale && <div className="muted">{s.rationale}</div>}
            {s.result_summary && <div className="result">{s.result_summary}</div>}
            {s.error && <div className="step-error">{s.error}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}

function ToolLog({ executions }) {
  if (!executions.length) return <p className="muted">No tools were called.</p>;
  return (
    <div className="log">
      {executions.map((e) => (
        <details key={e.id} className={`log-entry ${e.status}`}>
          <summary>
            <span className={`dot ${e.status}`} />
            <code>{e.tool_name}</code>
            <span className="muted">
              attempt {e.attempt} · {e.duration_ms} ms · {e.status}
            </span>
          </summary>
          <div className="kv"><span>arguments</span><pre>{JSON.stringify(e.arguments, null, 2)}</pre></div>
          {e.output != null && <div className="kv"><span>output</span><pre>{JSON.stringify(e.output, null, 2)}</pre></div>}
          {e.error && <div className="kv"><span>error</span><pre className="step-error">{e.error}</pre></div>}
        </details>
      ))}
    </div>
  );
}

export default function TaskPanel({ taskId, compact = false }) {
  const [task, setTask] = useState(null);
  const [error, setError] = useState(null);
  const timer = useRef(null);

  const load = useCallback(async () => {
    try {
      const t = await api.task(taskId);
      setTask(t);
      setError(null);
      return t;
    } catch (e) {
      setError(e);
      return null;
    }
  }, [taskId]);

  useEffect(() => {
    let cancelled = false;
    async function tick() {
      const t = await load();
      if (!cancelled && (!t || ACTIVE.has(t.status))) timer.current = setTimeout(tick, 1000);
    }
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer.current);
    };
  }, [load]);

  if (!task) return error ? <ErrorNote error={error} /> : <p className="muted">Loading task…</p>;
  const active = ACTIVE.has(task.status);
  const done = task.steps.filter((s) => s.status === "completed").length;

  return (
    <article className="card task">
      <header className="task-head">
        <StatusBadge status={task.status} />
        <h3>{task.goal}</h3>
        <span className="muted">#{task.id} · {formatTime(task.created_at)}</span>
      </header>

      {active && (
        <p className="working" role="status">
          <span className="spinner" /> {task.status === "pending" ? "Queued…" : task.steps.length ? `Running step ${Math.min(done + 1, task.steps.length)} of ${task.steps.length}…` : "Planning…"}
        </p>
      )}

      {task.answer && (
        <section className={`answer ${task.status === "failed" ? "partial" : ""}`}>
          <h4>{task.status === "failed" ? "Result (task did not fully succeed)" : "Answer"}</h4>
          <p>{task.answer}</p>
        </section>
      )}
      {task.error && <div className="alert error">{task.error}</div>}

      {!compact && (
        <>
          <h4>Execution steps</h4>
          <StepList steps={task.steps} />
          <h4>Tool execution log</h4>
          <ToolLog executions={task.tool_executions} />
        </>
      )}

      <details className="context">
        <summary>
          Context &amp; self-assessment
          <span className="muted"> · {task.memories_used.length} memories used · {task.llm_calls} LLM calls</span>
        </summary>
        {task.memories_used.length ? (
          <ul className="plain">
            {task.memories_used.map((m) => (
              <li key={m.id}><span className="badge">{m.category}</span> {m.content}</li>
            ))}
          </ul>
        ) : (
          <p className="muted">No saved memories were relevant to this task.</p>
        )}
        {task.self_assessment ? (
          <p>
            The agent's own assessment: goal {task.self_assessment.goal_met === null ? "not assessed" : task.self_assessment.goal_met ? "met" : "not met"}
            {task.self_assessment.score != null && ` (score ${task.self_assessment.score.toFixed(2)})`}.{" "}
            <span className="muted">{task.self_assessment.rationale}</span>
          </p>
        ) : (
          <p className="muted">No self-assessment was recorded.</p>
        )}
      </details>

      {!active && <FeedbackForm key={task.id} task={task} onSaved={load} />}
    </article>
  );
}
