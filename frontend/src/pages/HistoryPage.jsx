import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api.js";
import TaskPanel from "../components/TaskPanel.jsx";
import { ErrorNote, StatusBadge, Stars, formatTime, useLoad } from "../components/common.jsx";

function TaskDetail({ id }) {
  const navigate = useNavigate();
  const [error, setError] = useState(null);
  const { data: task } = useLoad(() => api.task(id), [id]);

  async function remove() {
    if (!task || !window.confirm("Delete this conversation with all its tasks, steps and tool logs? Saved memories are kept.")) return;
    try {
      await api.deleteConversation(task.conversation_id);
      navigate("/history");
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="stack">
      <div className="row between">
        <Link to="/history">← Back to history</Link>
        <button className="danger" onClick={remove} disabled={!task}>Delete conversation</button>
      </div>
      <ErrorNote error={error} />
      <TaskPanel taskId={id} />
    </div>
  );
}

export default function HistoryPage() {
  const { id } = useParams();
  const [status, setStatus] = useState("");
  const { data: tasks, error, loading, reload } = useLoad(() => api.tasks({ status, limit: 100 }), [status]);

  if (id) return <TaskDetail id={id} />;

  return (
    <div className="stack">
      <div className="row between">
        <h2>Execution history</h2>
        <div className="row">
          <label className="muted" htmlFor="status">Status</label>
          <select id="status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
            <option value="running">Running</option>
            <option value="pending">Pending</option>
          </select>
          <button onClick={reload}>Refresh</button>
        </div>
      </div>
      <ErrorNote error={error} />
      {loading && !tasks && <p className="muted">Loading…</p>}
      {tasks && tasks.length === 0 && <p className="muted center">No tasks yet. Run one from the first tab.</p>}
      {tasks && tasks.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>Task</th><th>Status</th><th>Steps</th><th>Rating</th><th>When</th></tr>
            </thead>
            <tbody>
              {tasks.map((t) => (
                <tr key={t.id}>
                  <td>{t.id}</td>
                  <td><Link to={`/history/${t.id}`}>{t.goal.length > 90 ? `${t.goal.slice(0, 90)}…` : t.goal}</Link></td>
                  <td><StatusBadge status={t.status} /></td>
                  <td>{t.step_count}{t.failed_steps ? <span className="step-error"> ({t.failed_steps} failed)</span> : null}</td>
                  <td><Stars value={t.rating} /></td>
                  <td className="muted nowrap">{formatTime(t.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
