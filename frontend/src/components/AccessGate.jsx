import { useState } from "react";
import { api, setAccessPassword } from "../api.js";

/** Asks for the shared access password and verifies it against a protected endpoint. */
export default function AccessGate({ onUnlock }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setAccessPassword(value);
    try {
      await api.tools(); // any protected endpoint works as the check
      onUnlock();
    } catch (err) {
      setAccessPassword("");
      setError(err.status === 401 || err.status === 429 ? err.message : "Cannot reach the server. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <main style={{ display: "grid", placeItems: "center", minHeight: "70vh" }}>
        <form className="card" onSubmit={submit} style={{ width: "min(380px, 100%)" }}>
          <h1 style={{ margin: 0, fontSize: "1.3rem" }}>◎ Self-Learning Agent</h1>
          <p style={{ margin: 0, opacity: 0.75 }}>This demo is protected. Enter the access password to continue.</p>
          <label htmlFor="access-password">Access password</label>
          <input
            id="access-password"
            type="password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            autoComplete="current-password"
            autoFocus
            required
          />
          {error && <div className="alert error" role="alert">{error}</div>}
          <button className="primary" type="submit" disabled={busy || !value}>
            {busy ? "Checking…" : "Unlock"}
          </button>
        </form>
      </main>
    </div>
  );
}
