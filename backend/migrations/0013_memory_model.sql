-- Typed memories, temporal status, and richer relationship/entity vocabularies.
-- Additive: every existing memory becomes memory_type 'content', currency 'current'.

ALTER TABLE memories
    ADD COLUMN memory_type text NOT NULL DEFAULT 'content'
        CONSTRAINT memories_memory_type_check CHECK (memory_type IN
            ('content', 'decision', 'correction', 'preference', 'question', 'assumption', 'task', 'session')),
    ADD COLUMN open_state text
        CONSTRAINT memories_open_state_check CHECK (open_state IN ('open', 'resolved')),
    ADD COLUMN currency text NOT NULL DEFAULT 'current'
        CONSTRAINT memories_currency_check CHECK (currency IN ('current', 'superseded', 'outdated', 'historical')),
    ADD COLUMN valid_from timestamptz,
    ADD COLUMN valid_to timestamptz,
    ADD COLUMN superseded_by uuid;

ALTER TABLE memories
    -- Non-content memories are user-authored notes; the source kind stays meaningful.
    ADD CONSTRAINT memories_typed_kind CHECK (memory_type = 'content' OR kind = 'note'),
    ADD CONSTRAINT memories_open_state_applies CHECK (
        (memory_type IN ('question', 'assumption', 'task')) = (open_state IS NOT NULL)),
    ADD CONSTRAINT memories_validity_order CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
    ADD CONSTRAINT memories_not_self_superseded CHECK (superseded_by IS NULL OR superseded_by <> id),
    ADD CONSTRAINT memories_superseded_by_owned FOREIGN KEY (superseded_by, account_id)
        REFERENCES memories (id, account_id) ON DELETE SET NULL (superseded_by),
    -- Lets each type table prove that its memory really has that type.
    ADD CONSTRAINT memories_id_account_type UNIQUE (id, account_id, memory_type);

CREATE INDEX memories_account_type ON memories (account_id, memory_type);
CREATE INDEX memories_account_currency ON memories (account_id, currency);
CREATE INDEX memories_superseded_by ON memories (account_id, superseded_by) WHERE superseded_by IS NOT NULL;

CREATE TABLE memory_decisions (
    memory_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    memory_type text NOT NULL DEFAULT 'decision' CHECK (memory_type = 'decision'),
    statement text NOT NULL CHECK (char_length(statement) BETWEEN 1 AND 4000),
    reasoning text NOT NULL DEFAULT '' CHECK (char_length(reasoning) <= 20000),
    alternatives jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(alternatives) = 'array'),
    rejected_alternatives jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(rejected_alternatives) = 'array'),
    assumptions jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(assumptions) = 'array'),
    constraints jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(constraints) = 'array'),
    status text NOT NULL CHECK (status IN ('proposed', 'confirmed', 'rejected', 'superseded', 'unresolved')),
    origin text NOT NULL CHECK (origin IN ('user', 'reviewed_ai')),
    decided_at timestamptz,
    review_at timestamptz,
    expected_outcome text NOT NULL DEFAULT '' CHECK (char_length(expected_outcome) <= 4000),
    actual_outcome text NOT NULL DEFAULT '' CHECK (char_length(actual_outcome) <= 4000),
    confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    -- AI-originated decisions are never authoritative until the user confirms them.
    CONSTRAINT memory_decisions_ai_needs_confirmation CHECK (
        origin = 'user' OR status IN ('proposed', 'rejected') OR confirmed_at IS NOT NULL),
    FOREIGN KEY (memory_id, account_id, memory_type)
        REFERENCES memories (id, account_id, memory_type) ON DELETE CASCADE
);
CREATE INDEX memory_decisions_owned ON memory_decisions (account_id, status);

CREATE TABLE memory_corrections (
    memory_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    memory_type text NOT NULL DEFAULT 'correction' CHECK (memory_type = 'correction'),
    original_statement text NOT NULL DEFAULT '' CHECK (char_length(original_statement) <= 4000),
    corrected_statement text NOT NULL CHECK (char_length(corrected_statement) BETWEEN 1 AND 4000),
    scope text NOT NULL CHECK (scope IN ('global', 'project', 'application', 'task', 'temporary', 'communication')),
    scope_ref text CHECK (scope_ref IS NULL OR char_length(scope_ref) BETWEEN 1 AND 240),
    applicability text NOT NULL DEFAULT '' CHECK (char_length(applicability) <= 2000),
    expires_at timestamptz,
    confirmation text NOT NULL CHECK (confirmation IN ('proposed', 'confirmed')),
    origin text NOT NULL CHECK (origin IN ('user', 'reviewed_ai')),
    enabled boolean NOT NULL DEFAULT true,
    confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT memory_corrections_temporary_expiry CHECK ((scope = 'temporary') = (expires_at IS NOT NULL)),
    CONSTRAINT memory_corrections_scope_ref CHECK (
        (scope NOT IN ('project', 'application', 'task') OR scope_ref IS NOT NULL)
        AND (scope <> 'global' OR scope_ref IS NULL)),
    CONSTRAINT memory_corrections_confirmed_at CHECK (confirmation = 'proposed' OR confirmed_at IS NOT NULL),
    FOREIGN KEY (memory_id, account_id, memory_type)
        REFERENCES memories (id, account_id, memory_type) ON DELETE CASCADE
);
CREATE INDEX memory_corrections_owned ON memory_corrections (account_id, scope, confirmation);

CREATE TABLE memory_preferences (
    memory_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    memory_type text NOT NULL DEFAULT 'preference' CHECK (memory_type = 'preference'),
    statement text NOT NULL CHECK (char_length(statement) BETWEEN 1 AND 4000),
    category text NOT NULL CHECK (char_length(category) BETWEEN 1 AND 80),
    -- No 'temporary' scope: a temporary instruction is never stored as a preference.
    scope text NOT NULL CHECK (scope IN ('global', 'project', 'application', 'task', 'communication')),
    scope_ref text CHECK (scope_ref IS NULL OR char_length(scope_ref) BETWEEN 1 AND 240),
    effective_from timestamptz,
    effective_to timestamptz,
    confirmation text NOT NULL CHECK (confirmation IN ('proposed', 'confirmed')),
    origin text NOT NULL CHECK (origin IN ('user', 'reviewed_ai')),
    enabled boolean NOT NULL DEFAULT true,
    confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT memory_preferences_effective_order CHECK (
        effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from),
    CONSTRAINT memory_preferences_scope_ref CHECK (
        (scope NOT IN ('project', 'application', 'task') OR scope_ref IS NOT NULL)
        AND (scope <> 'global' OR scope_ref IS NULL)),
    CONSTRAINT memory_preferences_confirmed_at CHECK (confirmation = 'proposed' OR confirmed_at IS NOT NULL),
    FOREIGN KEY (memory_id, account_id, memory_type)
        REFERENCES memories (id, account_id, memory_type) ON DELETE CASCADE
);
CREATE INDEX memory_preferences_owned ON memory_preferences (account_id, category, confirmation);

ALTER TABLE memory_relationships
    ADD COLUMN valid_from timestamptz,
    ADD COLUMN valid_to timestamptz,
    ADD CONSTRAINT memory_relationships_validity_order
        CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from);
ALTER TABLE memory_relationships DROP CONSTRAINT memory_relationships_relation_type_check;
ALTER TABLE memory_relationships ADD CONSTRAINT memory_relationships_relation_type_check
    CHECK (relation_type IN ('related', 'supports', 'contradicts', 'inspired_by', 'references',
        'supersedes', 'corrects', 'depends_on', 'resolves', 'derived_from', 'belongs_to',
        'mentioned_in', 'resulted_in', 'associated_with'));

ALTER TABLE entities DROP CONSTRAINT entities_entity_type_check;
ALTER TABLE entities ADD CONSTRAINT entities_entity_type_check
    CHECK (entity_type IN ('person', 'organization', 'place', 'product', 'concept',
        'project', 'idea', 'technology', 'event'));
ALTER TABLE ai_suggestions DROP CONSTRAINT ai_suggestions_entity_type_check;
ALTER TABLE ai_suggestions ADD CONSTRAINT ai_suggestions_entity_type_check
    CHECK (entity_type IN ('person', 'organization', 'place', 'product', 'concept',
        'project', 'idea', 'technology', 'event'));
