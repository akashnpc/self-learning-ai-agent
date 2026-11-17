import { useState } from "react";
import { api } from "../api.js";
import { ErrorNote } from "./common.jsx";

const LABELS = ["Poor", "Weak", "OK", "Good", "Excellent"];

export default function FeedbackForm({ task, onSaved }) {
  const existing = task.feedback;
  const [rating, setRating] = useState(existing?.rating ?? 0);
  const [comment, setComment] = useState(existing?.comment ?? "");
  const [learn, setLearn] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(Boolean(existing));
  const [error, setError] = useState(null);

  async function submit(e) {
    e.preventDefault();
    if (!rating) return;
    setSaving(true);
    setError(null);
    try {
      await api.sendFeedback(task.id, { rating, comment: comment.trim() || null, learn_from_comment: learn });
      setSaved(true);
      onSaved?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="feedback" onSubmit={submit}>
      <h4>How did the agent do?</h4>
      <div className="rating" role="radiogroup" aria-label="Rating">
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={rating === n}
            className={`star ${n <= rating ? "on" : ""}`}
            title={LABELS[n - 1]}
            onClick={() => {
              setRating(n);
              setSaved(false);
            }}
          >
            ★
          </button>
        ))}
        <span className="muted">{rating ? LABELS[rating - 1] : "Select a rating"}</span>
      </div>
      <textarea
        rows={2}
        maxLength={1000}
        placeholder="Optional: what should the agent do differently (or keep doing)?"
        value={comment}
        onChange={(e) => {
          setComment(e.target.value);
          setSaved(false);
        }}
      />
      <label className="check">
        <input type="checkbox" checked={learn} onChange={(e) => setLearn(e.target.checked)} />
        Save my comment as guidance for similar future tasks (visible on the Memory page, deletable)
      </label>
      <div className="row">
        <button className="primary" disabled={!rating || saving}>
          {existing || saved ? "Update feedback" : "Send feedback"}
        </button>
        {saved && <span className="muted">Saved ✓ Ratings re-rank memories and tool hints; the model itself is unchanged.</span>}
      </div>
      <ErrorNote error={error} />
    </form>
  );
}
