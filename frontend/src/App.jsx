import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api.js";
import TaskPage from "./pages/TaskPage.jsx";
import HistoryPage from "./pages/HistoryPage.jsx";
import MemoryPage from "./pages/MemoryPage.jsx";
import DocumentsPage from "./pages/DocumentsPage.jsx";
import InsightsPage from "./pages/InsightsPage.jsx";

const NAV = [
  ["/", "Run task", true],
  ["/history", "History"],
  ["/memory", "Memory"],
  ["/documents", "Documents"],
  ["/insights", "Insights"],
];

export default function App() {
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setHealthError(e.message));
  }, []);

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true">◎</span>
          <span>Self-Learning Agent</span>
        </div>
        <nav aria-label="Main">
          {NAV.map(([to, label, end]) => (
            <NavLink key={to} to={to} end={end}>
              {label}
            </NavLink>
          ))}
        </nav>
        <span className={`pill ${health?.llm_configured ? "ok" : "warn"}`} title="LLM connection">
          {health ? (health.llm_configured ? health.model : "no API key") : healthError ? "offline" : "…"}
        </span>
      </header>

      <main>
        {healthError && <div className="alert error">{healthError}</div>}
        {health && !health.llm_configured && (
          <div className="alert warn">
            No LLM API key configured, so tasks can't run yet. Copy <code>backend/.env.example</code> to{" "}
            <code>backend/.env</code>, set <code>GROQ_API_KEY</code>, and restart the backend. Memory, documents and
            history still work.
          </div>
        )}
        <Routes>
          <Route path="/" element={<TaskPage health={health} />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/history/:id" element={<HistoryPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/insights" element={<InsightsPage health={health} />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  );
}
