-- Privacy: a content-free record of calls to the AI provider, and per-account privacy preferences.

CREATE TABLE ai_provider_calls (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    at timestamptz NOT NULL DEFAULT now(),
    purpose text NOT NULL CHECK (purpose IN ('embedding', 'search_query', 'answer', 'analysis', 'question_embedding', 'compile_embedding')),
    provider text NOT NULL CHECK (char_length(provider) BETWEEN 1 AND 40),
    model text NOT NULL CHECK (char_length(model) BETWEEN 1 AND 120),
    tokens integer CHECK (tokens >= 0),
    -- Number of likely secrets replaced with [redacted] before sending. Never the secrets themselves.
    redactions integer NOT NULL DEFAULT 0 CHECK (redactions >= 0),
    memory_ids uuid[] NOT NULL DEFAULT '{}'
);
CREATE INDEX ai_provider_calls_account ON ai_provider_calls (account_id, at DESC);
CREATE INDEX ai_provider_calls_memories ON ai_provider_calls USING gin (memory_ids);

CREATE OR REPLACE FUNCTION forget_memory_provider_calls() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE ai_provider_calls SET memory_ids = array_remove(memory_ids, OLD.id)
        WHERE account_id = OLD.account_id AND memory_ids @> ARRAY[OLD.id];
    RETURN OLD;
END $$;
CREATE TRIGGER memories_forget_provider_calls AFTER DELETE ON memories
    FOR EACH ROW EXECUTE FUNCTION forget_memory_provider_calls();

CREATE TABLE account_preferences (
    account_id uuid PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    -- Flag likely secrets in newly saved text and offer a redacted version (originals are kept).
    redact_on_capture boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);
