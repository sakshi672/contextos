-- Unified, scoped, revocable bearer tokens for desktop, MCP, API and (later) extension clients.
-- The existing extension_credentials table and pairing flow are unchanged.

CREATE TABLE api_tokens (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    client_kind text NOT NULL CHECK (client_kind IN ('extension', 'desktop', 'mcp', 'api')),
    token_hash bytea NOT NULL UNIQUE,
    scopes text[] NOT NULL CHECK (
        cardinality(scopes) BETWEEN 1 AND 4
        AND scopes <@ ARRAY['capture', 'read', 'compile', 'write_proposals']::text[]),
    -- NULL means every project; otherwise the token sees only memories in these projects.
    project_ids uuid[] CHECK (project_ids IS NULL OR cardinality(project_ids) BETWEEN 1 AND 100),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    last_used_at timestamptz,
    CHECK (expires_at > created_at),
    UNIQUE (id, account_id)
);
CREATE INDEX api_tokens_account ON api_tokens (account_id, created_at DESC);

-- Records which routes and memory IDs a token touched. Never stores content.
CREATE TABLE token_access_log (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    token_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    method text NOT NULL CHECK (char_length(method) BETWEEN 1 AND 10),
    route text NOT NULL CHECK (char_length(route) BETWEEN 1 AND 300),
    status_code integer CHECK (status_code BETWEEN 100 AND 599),
    memory_ids uuid[] NOT NULL DEFAULT '{}',
    FOREIGN KEY (token_id, account_id) REFERENCES api_tokens (id, account_id) ON DELETE CASCADE
);
CREATE INDEX token_access_log_token ON token_access_log (account_id, token_id, at DESC);
CREATE INDEX token_access_log_memories ON token_access_log USING gin (memory_ids);

-- Deleting a memory removes its ID from access history, wherever the deletion originates.
CREATE OR REPLACE FUNCTION forget_memory_access() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE token_access_log SET memory_ids = array_remove(memory_ids, OLD.id)
        WHERE account_id = OLD.account_id AND memory_ids @> ARRAY[OLD.id];
    RETURN OLD;
END $$;
CREATE TRIGGER memories_forget_access AFTER DELETE ON memories
    FOR EACH ROW EXECUTE FUNCTION forget_memory_access();
