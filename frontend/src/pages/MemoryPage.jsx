import { useState } from "react";
import { api } from "../api.js";
import { ErrorNote, formatTime, useLoad } from "../components/common.jsx";

function MemoryItem({ memory, onChanged, onError }) {
  const [editing, setEditing] = useState(false);
  const [content, setContent] = useState(memory.content);
  const [category, setCategory] = useState(memory.category);

  async function save() {
    try {
      await api.updateMemory(memory.id, { content, category });
      setEditing(false);
      onChanged();
    } catch (e) {
      onError(e);
    }
  }

  async function remove() {
    if (!window.confirm("Delete this memory permanently?")) return;
    try {
      await api.deleteMemory(memory.id);
      onChanged();
    } catch (e) {
      onError(e);
    }
  }

  return (
    <li className="memory">
      {editing ? (
        <div className="stack tight">
          <textarea rows={2} maxLength={500} value={content} onChange={(e) => setContent(e.target.value)} />
          <div className="row">
            <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
              <option value="fact">fact</option>
              <option value="preference">preference</option>
              <option value="guidance">guidance</option>
            </select>
            <button className="primary" onClick={save} disabled={!content.trim()}>Save</button>
            <button onClick={() => { setEditing(false); setContent(memory.content); setCategory(memory.category); }}>Cancel</button>
          </div>
        </div>
      ) : (
        <>
          <div className="mem-text">{memory.content}</div>
          <div className="row between wrap">
            <div className="row wrap">
              <span className={`badge cat-${memory.category}`}>{memory.category}</span>
              <span className="badge">{memory.source === "feedback" ? "from your feedback" : memory.source === "agent" ? "saved by agent on request" : "added by you"}</span>
              <span className="muted" title="Feedback-driven ranking signal (-5..+5)">
                usefulness {memory.usefulness > 0 ? "+" : ""}{memory.usefulness} · used {memory.use_count}×
              </span>
              <span className="muted">{formatTime(memory.updated_at)}</span>
            </div>
            <div className="row">
              <button onClick={() => setEditing(true)}>Edit</button>
              <button className="danger" onClick={remove}>Delete</button>
            </div>
          </div>
        </>
      )}
    </li>
  );
}

export default function MemoryPage() {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const { data: memories, error, reload } = useLoad(() => api.memories({ q, category }), [q, category]);
  const [actionError, setActionError] = useState(null);

  const [content, setContent] = useState("");
  const [newCategory, setNewCategory] = useState("fact");
  const [adding, setAdding] = useState(false);

  const [probe, setProbe] = useState("");
  const [hits, setHits] = useState(null);

  async function add(e) {
    e.preventDefault();
    setAdding(true);
    setActionError(null);
    try {
      await api.createMemory({ content: content.trim(), category: newCategory });
      setContent("");
      reload();
    } catch (err) {
      setActionError(err);
    } finally {
      setAdding(false);
    }
  }

  async function preview(e) {
    e.preventDefault();
    if (!probe.trim()) return;
    try {
      setHits(await api.searchMemories(probe.trim()));
      setActionError(null);
    } catch (err) {
      setActionError(err);
    }
  }

  return (
    <div className="stack">
      <h2>Long-term memory</h2>
      <p className="muted">
        Only information you save explicitly lives here (plus guidance created from your feedback comments). It is separate from
        conversation history, stored locally in SQLite, and never includes passwords, keys or card numbers.
      </p>

      <form className="card" onSubmit={add}>
        <label className="label" htmlFor="mem">Add a memory</label>
        <textarea id="mem" rows={2} maxLength={500} placeholder='e.g. "I prefer metric units" or "My team is called Atlas"' value={content} onChange={(e) => setContent(e.target.value)} />
        <div className="row">
          <select value={newCategory} onChange={(e) => setNewCategory(e.target.value)} aria-label="Category">
            <option value="fact">fact</option>
            <option value="preference">preference</option>
          </select>
          <button className="primary" disabled={adding || !content.trim()}>Save memory</button>
        </div>
      </form>

      <ErrorNote error={actionError || error} />

      <div className="row between wrap">
        <div className="row wrap">
          <input type="search" placeholder="Filter memories…" aria-label="Filter memories" value={q} onChange={(e) => setQ(e.target.value)} />
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter by category">
            <option value="">All categories</option>
            <option value="fact">facts</option>
            <option value="preference">preferences</option>
            <option value="guidance">guidance</option>
          </select>
        </div>
        <span className="muted">{memories ? `${memories.length} stored` : ""}</span>
      </div>

      {memories && memories.length === 0 && <p className="muted center">No memories yet.</p>}
      <ul className="plain memories">
        {memories?.map((m) => (
          <MemoryItem key={m.id} memory={m} onChanged={reload} onError={setActionError} />
        ))}
      </ul>

      <form className="card" onSubmit={preview}>
        <label className="label" htmlFor="probe">Retrieval preview</label>
        <p className="muted">See which memories the agent would use for a task, and their ranking scores (feedback raises or lowers these).</p>
        <div className="row">
          <input id="probe" className="grow" placeholder="Type a task…" value={probe} onChange={(e) => setProbe(e.target.value)} />
          <button disabled={!probe.trim()}>Preview</button>
        </div>
        {hits && (hits.length === 0 ? (
          <p className="muted">No memory is relevant to that task.</p>
        ) : (
          <ol className="hits">
            {hits.map((h) => (
              <li key={h.id}><strong>{h.score.toFixed(2)}</strong> {h.content} <span className="badge">{h.category}</span></li>
            ))}
          </ol>
        ))}
      </form>
    </div>
  );
}
