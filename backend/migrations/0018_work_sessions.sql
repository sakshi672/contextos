-- Work sessions and Resume. Sessions are memories of type 'session'; these tables hold the checkpoint
-- details the user typed. Nothing here is collected automatically, and file or folder paths are plain
-- text the user supplied (the server never reads them).

CREATE TABLE memory_sessions (
    memory_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    memory_type text NOT NULL DEFAULT 'session' CHECK (memory_type = 'session'),
    project_id uuid,
    objective text NOT NULL CHECK (char_length(objective) BETWEEN 1 AND 2000),
    purpose text NOT NULL DEFAULT '' CHECK (char_length(purpose) <= 4000),
    started_at timestamptz NOT NULL,
    ended_at timestamptz,
    checkpoint_reason text NOT NULL DEFAULT 'other' CHECK (checkpoint_reason IN
        ('meeting', 'task_switch', 'end_of_day', 'break', 'project_switch', 'other')),
    summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 20000),
    completed jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(completed) = 'array'),
    open_questions jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(open_questions) = 'array'),
    unresolved_problems jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(unresolved_problems) = 'array'),
    next_steps jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(next_steps) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (memory_id, account_id),
    CHECK (ended_at IS NULL OR ended_at >= started_at),
    FOREIGN KEY (memory_id, account_id, memory_type) REFERENCES memories (id, account_id, memory_type) ON DELETE CASCADE,
    FOREIGN KEY (project_id, account_id) REFERENCES projects (id, account_id) ON DELETE SET NULL (project_id)
);
CREATE INDEX memory_sessions_recent ON memory_sessions (account_id, project_id, started_at DESC);

CREATE TABLE session_resources (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    session_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('url', 'file', 'folder', 'document', 'ai_conversation', 'workspace')),
    value text NOT NULL CHECK (char_length(value) BETWEEN 1 AND 4000),
    title text NOT NULL DEFAULT '' CHECK (char_length(title) <= 240),
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    -- Links must be web links; other kinds are opaque text shown to the user.
    CHECK (kind NOT IN ('url', 'ai_conversation') OR value ~* '^https?://'),
    FOREIGN KEY (session_id, account_id) REFERENCES memory_sessions (memory_id, account_id) ON DELETE CASCADE
);
CREATE INDEX session_resources_session ON session_resources (account_id, session_id, ordinal);

CREATE TABLE session_memories (
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    session_id uuid NOT NULL,
    memory_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('worked_on', 'decided', 'referenced')),
    PRIMARY KEY (session_id, memory_id, role),
    CHECK (session_id <> memory_id),
    FOREIGN KEY (session_id, account_id) REFERENCES memory_sessions (memory_id, account_id) ON DELETE CASCADE,
    FOREIGN KEY (memory_id, account_id) REFERENCES memories (id, account_id) ON DELETE CASCADE
);
CREATE INDEX session_memories_memory ON session_memories (account_id, memory_id);

-- The compiler can now include where the latest work session left off.
ALTER TABLE context_packet_items DROP CONSTRAINT context_packet_items_section_check;
ALTER TABLE context_packet_items ADD CONSTRAINT context_packet_items_section_check
    CHECK (section IN ('session_handoff', 'corrections', 'confirmed_decisions', 'rejected_alternatives',
        'constraints', 'preferences', 'conflicts', 'open_questions', 'assumptions', 'evidence', 'proposals'));
