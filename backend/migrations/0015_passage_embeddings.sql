-- Passage-level embeddings for retrieval and assistant source selection.
-- content_passages already has a generated tsvector with a GIN index (migration 0006),
-- which passage-level keyword matching reuses.

CREATE TABLE passage_embeddings (
    account_id uuid NOT NULL,
    memory_id uuid NOT NULL,
    passage_id uuid NOT NULL REFERENCES content_passages(id) ON DELETE CASCADE,
    model text NOT NULL,
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    embedding public.vector(1536) NOT NULL,
    input_tokens integer NOT NULL CHECK (input_tokens >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (passage_id, model),
    FOREIGN KEY (memory_id, account_id) REFERENCES memories(id, account_id) ON DELETE CASCADE
);
CREATE INDEX passage_embeddings_owned ON passage_embeddings (account_id, memory_id, model);
CREATE INDEX passage_embeddings_hnsw ON passage_embeddings
    USING hnsw (embedding public.vector_cosine_ops);

-- When content stops being active (reprocessing, edits), its passage vectors are stale.
CREATE OR REPLACE FUNCTION drop_inactive_passage_embeddings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT NEW.is_active THEN
        DELETE FROM passage_embeddings pe USING content_passages p
            WHERE pe.passage_id = p.id AND p.content_id = NEW.id AND p.account_id = NEW.account_id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER ai_content_passages_stale AFTER UPDATE OF is_active ON memory_contents
    FOR EACH ROW EXECUTE FUNCTION drop_inactive_passage_embeddings();
