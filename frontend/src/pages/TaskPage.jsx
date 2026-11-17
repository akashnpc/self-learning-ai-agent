import { useState } from "react";
import { api } from "../api.js";
import TaskPanel from "../components/TaskPanel.jsx";
import { ErrorNote } from "../components/common.jsx";

const EXAMPLES = [
  "What is 15% of 240, and what is that plus 36?",
  "What day of the week was 2024-02-29, and how many days until 2025-01-01?",
  "Using the knowledge base, how long is a Pomodoro work interval?",
  "Add a to-do to buy milk, then list my to-dos.",
  "Remember that I prefer answers in metric units.",
];

export default function TaskPage({ health }) {
  const maxChars = health?.limits?.max_task_chars ?? 2000;
  const [text, setText] = useState("");
  const [conversationId, setConversationId] = useState(null);
  const [taskIds, setTaskIds] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  async function submit(e) {
    e.preventDefault();
    if (text.trim().length < 3) return;
    setSubmitting(true);
    setError(null);
    try {
      const task = await api.createTask(text.trim(), conversationId);
      setConversationId(task.conversation_id);
      setTaskIds((ids) => [task.id, ...ids]);
      setText("");
    } catch (err) {
      setError(err);
    } finally {
      setSubmitting(false);
    }
  }

  function newConversation() {
    setConversationId(null);
    setTaskIds([]);
    setError(null);
  }

  return (
    <div className="stack">
      <form className="card" onSubmit={submit}>
        <label htmlFor="task" className="label">What should the agent do?</label>
        <textarea
          id="task"
          rows={3}
          maxLength={maxChars}
          placeholder="Describe a goal in plain language…"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") submit(e);
          }}
        />
        <div className="row between">
          <span className="muted">
            {text.length}/{maxChars} · Ctrl+Enter to run
            {conversationId && <> · continuing conversation #{conversationId}</>}
          </span>
          <div className="row">
            {conversationId && (
              <button type="button" onClick={newConversation}>New conversation</button>
            )}
            <button className="primary" disabled={submitting || text.trim().length < 3 || health?.llm_configured === false}>
              {submitting ? "Starting…" : "Run task"}
            </button>
          </div>
        </div>
        <div className="chips" aria-label="Examples">
          {EXAMPLES.map((ex) => (
            <button type="button" key={ex} className="chip" onClick={() => setText(ex)}>{ex}</button>
          ))}
        </div>
        <ErrorNote error={error} />
      </form>

      {taskIds.length === 0 ? (
        <p className="muted center">Your task execution appears here: plan, step statuses, tool logs and the final answer.</p>
      ) : (
        taskIds.map((id) => <TaskPanel key={id} taskId={id} />)
      )}
    </div>
  );
}
