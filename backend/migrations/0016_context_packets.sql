-- Context Compiler v1: saved, editable context packets and content-free editing feedback.

CREATE TABLE context_packets (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    project_id uuid,
    objective text NOT NULL CHECK (char_length(objective) BETWEEN 1 AND 2000),
    mode text NOT NULL CHECK (mode IN ('quick', 'balanced', 'deep', 'custom')),
    destination text NOT NULL CHECK (destination IN ('generic_ai', 'markdown', 'json')),
    token_budget integer NOT NULL CHECK (token_budget BETWEEN 200 AND 32000),
    estimated_tokens integer NOT NULL DEFAULT 0 CHECK (estimated_tokens >= 0),
    include_history boolean NOT NULL DEFAULT false,
    include_proposals boolean NOT NULL DEFAULT false,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved')),
    -- Caller-supplied signals only (nothing is collected automatically), with their provenance.
    active_context jsonb CHECK (active_context IS NULL OR jsonb_typeof(active_context) = 'object'),
    created_via text NOT NULL DEFAULT 'web' CHECK (created_via IN ('web', 'token')),
    approved_at timestamptz,
    secrets_acknowledged_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, account_id),
    CHECK ((status = 'approved') = (approved_at IS NOT NULL)),
    FOREIGN KEY (project_id, account_id) REFERENCES projects(id, account_id) ON DELETE SET NULL (project_id)
);
CREATE INDEX context_packets_account ON context_packets (account_id, updated_at DESC);

CREATE TABLE context_packet_items (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    packet_id uuid NOT NULL,
    section text NOT NULL CHECK (section IN ('corrections', 'confirmed_decisions', 'rejected_alternatives',
        'constraints', 'preferences', 'conflicts', 'open_questions', 'assumptions', 'evidence', 'proposals')),
    -- Deleting a memory removes the packet text derived from it.
    memory_id uuid NOT NULL,
    passage_id uuid,
    page_number integer CHECK (page_number > 0),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 240),
    text text NOT NULL CHECK (char_length(text) BETWEEN 1 AND 8000),
    included boolean NOT NULL,
    exclusion_reason text CHECK (exclusion_reason IN ('superseded', 'duplicate', 'over_budget', 'unconfirmed',
        'out_of_scope', 'inactive')),
    user_edited boolean NOT NULL DEFAULT false,
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 500),
    trust_label text NOT NULL CHECK (trust_label IN ('confirmed', 'evidence', 'historical', 'proposal', 'conflict')),
    score real NOT NULL DEFAULT 0,
    estimated_tokens integer NOT NULL DEFAULT 0 CHECK (estimated_tokens >= 0),
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, account_id),
    FOREIGN KEY (packet_id, account_id) REFERENCES context_packets(id, account_id) ON DELETE CASCADE,
    FOREIGN KEY (memory_id, account_id) REFERENCES memories(id, account_id) ON DELETE CASCADE,
    FOREIGN KEY (passage_id) REFERENCES content_passages(id) ON DELETE SET NULL
);
CREATE INDEX context_packet_items_packet ON context_packet_items (account_id, packet_id, section, ordinal);
CREATE INDEX context_packet_items_memory ON context_packet_items (account_id, memory_id);

-- What the user changed, for evaluating the compiler later. Never stores packet or memory text.
CREATE TABLE context_packet_feedback (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    packet_id uuid NOT NULL,
    item_id uuid,
    action text NOT NULL CHECK (action IN ('excluded', 'included', 'edited', 'reordered', 'objective_edited', 'redacted')),
    section text,
    trust_label text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (packet_id, account_id) REFERENCES context_packets(id, account_id) ON DELETE CASCADE
);
CREATE INDEX context_packet_feedback_packet ON context_packet_feedback (account_id, packet_id);
