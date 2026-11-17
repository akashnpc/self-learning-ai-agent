-- Initial schema for the Self-Learning AI Agent.
-- Conversation history (conversations/messages) is deliberately separate from
-- saved long-term memory (memories).

CREATE TABLE conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE messages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id  INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    task_id          INTEGER,
    role             TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content          TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, id);

CREATE TABLE tasks (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id       INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    goal                  TEXT NOT NULL,
    status                TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    answer                TEXT,
    error                 TEXT,
    goal_met              INTEGER,                       -- NULL = not assessed
    retrieved_memory_ids  TEXT NOT NULL DEFAULT '[]',    -- JSON array of memory ids used as context
    llm_calls             INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT NOT NULL,
    started_at            TEXT,
    finished_at           TEXT
);
CREATE INDEX idx_tasks_conversation ON tasks(conversation_id, id);

CREATE TABLE execution_steps (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id               INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    position              INTEGER NOT NULL,
    title                 TEXT NOT NULL,
    rationale             TEXT NOT NULL DEFAULT '',
    tool_name             TEXT,
    planned_args          TEXT,                          -- JSON or NULL
    depends_on_previous   INTEGER NOT NULL DEFAULT 0,
    status                TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending', 'running', 'completed', 'failed', 'skipped')),
    result_summary        TEXT,
    error                 TEXT,
    attempts              INTEGER NOT NULL DEFAULT 0,
    started_at            TEXT,
    finished_at           TEXT
);
CREATE INDEX idx_steps_task ON execution_steps(task_id, position);

CREATE TABLE tool_executions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id      INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_id      INTEGER REFERENCES execution_steps(id) ON DELETE CASCADE,
    tool_name    TEXT NOT NULL,
    arguments    TEXT NOT NULL,                          -- JSON
    status       TEXT NOT NULL CHECK (status IN ('success', 'error', 'invalid')),
    output       TEXT,                                   -- JSON
    error        TEXT,
    attempt      INTEGER NOT NULL DEFAULT 1,
    duration_ms  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_tool_exec_task ON tool_executions(task_id, id);
CREATE INDEX idx_tool_exec_tool ON tool_executions(tool_name);

CREATE TABLE feedback (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id        INTEGER NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
    rating         INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment        TEXT,
    memory_effect  INTEGER NOT NULL DEFAULT 0,           -- +1 / 0 / -1 applied to retrieved memories
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE memories (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    content      TEXT NOT NULL,
    category     TEXT NOT NULL DEFAULT 'fact'
                 CHECK (category IN ('preference', 'fact', 'guidance')),
    source       TEXT NOT NULL DEFAULT 'user'
                 CHECK (source IN ('user', 'agent', 'feedback')),
    usefulness   INTEGER NOT NULL DEFAULT 0,             -- feedback-driven ranking signal, clamped to [-5, 5]
    use_count    INTEGER NOT NULL DEFAULT 0,
    feedback_id  INTEGER REFERENCES feedback(id) ON DELETE SET NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE evaluation_results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('self_assessment', 'user_feedback', 'dataset')),
    case_id     TEXT,
    task_id     INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    passed      INTEGER,
    score       REAL,
    details     TEXT NOT NULL DEFAULT '{}',              -- JSON
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_eval_run ON evaluation_results(run_id);
CREATE INDEX idx_eval_task ON evaluation_results(task_id);

CREATE TABLE documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE document_chunks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    content      TEXT NOT NULL
);
CREATE INDEX idx_chunks_document ON document_chunks(document_id, position);

CREATE TABLE notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL CHECK (kind IN ('note', 'todo')),
    title       TEXT NOT NULL,
    content     TEXT NOT NULL DEFAULT '',
    done        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
