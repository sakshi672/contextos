-- Desktop pairing: one-use, short-lived codes exchanged for a scoped api_token (client_kind 'desktop').
CREATE TABLE desktop_pairings (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    code_hash bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    token_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > created_at AND expires_at <= created_at + interval '10 minutes'),
    FOREIGN KEY (token_id, account_id) REFERENCES api_tokens (id, account_id) ON DELETE SET NULL (token_id)
);
CREATE INDEX desktop_pairings_active ON desktop_pairings (account_id, expires_at) WHERE used_at IS NULL;

-- Desktop quick capture records where the text came from (supplied by the desktop app, never collected silently).
ALTER TABLE memories DROP CONSTRAINT memories_capture_method_check;
ALTER TABLE memories ADD CONSTRAINT memories_capture_method_check
    CHECK (capture_method IN ('browser', 'manual', 'desktop'));
ALTER TABLE memories ADD COLUMN capture_context jsonb
    CHECK (capture_context IS NULL OR jsonb_typeof(capture_context) = 'object');
