import { useRef, useState } from "react";
import { api } from "../api.js";
import { ErrorNote, formatTime, useLoad } from "../components/common.jsx";

export default function DocumentsPage() {
  const { data: docs, error, reload } = useLoad(() => api.documents(), []);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [actionError, setActionError] = useState(null);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef(null);

  async function run(fn) {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      reload();
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  }

  const add = (e) => {
    e.preventDefault();
    run(async () => {
      await api.createDocument({ title: title.trim(), content: content.trim() });
      setTitle("");
      setContent("");
    });
  };

  const upload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    run(() => api.uploadDocument(file)).finally(() => {
      if (fileInput.current) fileInput.current.value = "";
    });
  };

  const remove = (doc) => {
    if (window.confirm(`Delete "${doc.title}"?`)) run(() => api.deleteDocument(doc.id));
  };

  return (
    <div className="stack">
      <h2>Documents</h2>
      <p className="muted">
        Add notes or reference text. The agent's <code>search_documents</code> tool searches these (BM25 over chunks) when a task
        asks about "my documents". Text files only (.txt, .md, up to 200 KB); everything stays on your machine.
      </p>

      <form className="card" onSubmit={add}>
        <label className="label" htmlFor="doc-title">Title</label>
        <input id="doc-title" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Project Atlas notes" />
        <label className="label" htmlFor="doc-content">Content</label>
        <textarea id="doc-content" rows={5} value={content} onChange={(e) => setContent(e.target.value)} placeholder="Paste text here…" />
        <div className="row between wrap">
          <div className="row">
            <button className="primary" disabled={busy || !title.trim() || !content.trim()}>Add document</button>
            <label className="button-like">
              Upload .txt / .md
              <input ref={fileInput} type="file" accept=".txt,.md,.markdown,text/plain,text/markdown" onChange={upload} hidden />
            </label>
          </div>
        </div>
      </form>

      <ErrorNote error={actionError || error} />

      {docs && docs.length === 0 && <p className="muted center">No documents yet.</p>}
      <ul className="plain memories">
        {docs?.map((d) => (
          <li key={d.id} className="memory">
            <div className="row between wrap">
              <div>
                <strong>{d.title}</strong>
                <div className="muted">{d.char_count.toLocaleString()} characters · {d.chunk_count} searchable chunks · {formatTime(d.created_at)}</div>
              </div>
              <button className="danger" onClick={() => remove(d)}>Delete</button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
