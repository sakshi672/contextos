"""Retryable embedding worker, independent of extraction status and source files.

One job per memory covers both the memory-level vector (title and note) and passage
vectors for its active saved text. Text without extracted passages is split into
offset-anchored passages first. Unchanged passages are skipped by SHA-256, and a job
with more passages than one run handles is re-queued.
"""

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

from .ai_budget import refund, reserve, settle
from .ai_provider import ProviderError, configured, embed, embed_many, embedding_model, vector_literal
from .database import connection
from .privacy import record_provider_call, redact_outgoing

log = logging.getLogger(__name__)
MAX_EMBED_CHARS = 12000
MAX_PASSAGE_CHARS = 4000
CHUNK_CHARS = 1000
PASSAGE_BATCH = 32
MAX_PASSAGES_PER_RUN = 64
TEXT_PROVENANCE = ("source", "user", "extracted")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_for(db, account_id, memory_id):
    """Memory-level text: title and note. Saved text is embedded per passage instead."""
    memory = db.execute("SELECT title, user_note FROM memories WHERE id = %s AND account_id = %s",
                        (memory_id, account_id)).fetchone()
    if memory is None:
        return None
    body = "\n".join(part for part in (memory["title"], memory["user_note"]) if part).strip()[:MAX_EMBED_CHARS]
    return body, digest(body)


def chunk_text(body: str, size: int = CHUNK_CHARS) -> list[tuple[int, int]]:
    """Split text into roughly size-character spans, preferring paragraph or word boundaries."""
    spans, start = [], 0
    while start < len(body):
        end = min(len(body), start + size)
        if end < len(body):
            boundary = max(body.rfind("\n\n", start + size // 2, end), body.rfind(" ", start + size // 2, end))
            if boundary > start:
                end = boundary
        if body[start:end].strip():
            spans.append((start, end))
        start = end
    return spans


def ensure_passages(db, account_id, memory_id) -> None:
    """Give active saved text without passages offset-anchored passages (PDFs already have pages)."""
    contents = db.execute(f"""SELECT c.id, c.body FROM memory_contents c WHERE c.memory_id = %s AND c.account_id = %s
        AND c.is_active AND c.provenance IN {TEXT_PROVENANCE}
        AND NOT EXISTS (SELECT 1 FROM content_passages p WHERE p.content_id = c.id)""",
        (memory_id, account_id)).fetchall()
    for content in contents:
        for ordinal, (start, end) in enumerate(chunk_text(content["body"])):
            db.execute("""INSERT INTO content_passages (id, account_id, memory_id, content_id, ordinal, body,
                start_offset, end_offset) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (content_id, ordinal) DO NOTHING""",
                (uuid.uuid4(), account_id, memory_id, content["id"], ordinal, content["body"][start:end], start, end))


def pending_passages(db, account_id, memory_id, model: str) -> list[dict]:
    """Remove vectors for inactive passages and return active passages whose vector is missing or stale."""
    db.execute(f"""DELETE FROM passage_embeddings pe WHERE pe.account_id = %s AND pe.memory_id = %s
        AND NOT EXISTS (SELECT 1 FROM content_passages p JOIN memory_contents c ON c.id = p.content_id
            WHERE p.id = pe.passage_id AND c.is_active AND c.provenance IN {TEXT_PROVENANCE})""",
        (account_id, memory_id))
    rows = db.execute(f"""SELECT p.id, p.body, pe.source_sha256 FROM content_passages p
        JOIN memory_contents c ON c.id = p.content_id AND c.account_id = p.account_id
        LEFT JOIN passage_embeddings pe ON pe.passage_id = p.id AND pe.model = %s
        WHERE p.account_id = %s AND p.memory_id = %s AND c.is_active AND c.provenance IN {TEXT_PROVENANCE}
        ORDER BY p.content_id, p.ordinal""", (model, account_id, memory_id)).fetchall()
    pending = []
    for row in rows:
        text = row["body"][:MAX_PASSAGE_CHARS].strip()
        if text and row["source_sha256"] != digest(text):
            pending.append({"id": row["id"], "text": text, "sha": digest(text)})
    return pending


def _mark(db, job, status: str) -> None:
    db.execute("""UPDATE ai_embedding_jobs SET status = %s, lease_until = NULL, error_code = NULL,
        attempt_count = CASE WHEN %s = 'pending' THEN 0 ELSE attempt_count END,
        next_retry_at = now(), updated_at = now() WHERE account_id = %s AND memory_id = %s""",
        (status, status, job["account_id"], job["memory_id"]))


def _still_enabled(db, account_id) -> bool:
    active = db.execute("SELECT enabled FROM ai_preferences WHERE account_id = %s", (account_id,)).fetchone()
    return bool(active and active["enabled"])


def run_once(account_id=None) -> bool:
    if not configured("embedding"):
        return False
    model = embedding_model()
    with connection() as db:
        job = db.execute("""SELECT j.account_id, j.memory_id, j.attempt_count, j.max_attempts
            FROM ai_embedding_jobs j JOIN ai_preferences p ON p.account_id = j.account_id AND p.enabled
            WHERE j.next_retry_at <= now() AND (j.status = 'pending' OR
                  (j.status = 'processing' AND j.lease_until < now()))
              AND j.attempt_count < j.max_attempts
              AND (%s::uuid IS NULL OR j.account_id = %s::uuid)
            ORDER BY j.next_retry_at, j.updated_at FOR UPDATE OF j SKIP LOCKED LIMIT 1""",
            (account_id, account_id)).fetchone()
        if job is None:
            return False
        db.execute("""UPDATE ai_embedding_jobs SET status = 'processing', attempt_count = attempt_count + 1,
            lease_until = now() + interval '3 minutes', updated_at = now()
            WHERE account_id = %s AND memory_id = %s""", (job["account_id"], job["memory_id"]))
    owner, memory_id = job["account_id"], job["memory_id"]
    with connection() as db:
        source = source_for(db, owner, memory_id)
        if source is not None:
            prior = db.execute("""SELECT source_sha256 FROM memory_embeddings
                WHERE account_id = %s AND memory_id = %s AND model = %s""", (owner, memory_id, model)).fetchone()
            ensure_passages(db, owner, memory_id)
            passages = pending_passages(db, owner, memory_id, model)
    if source is None:
        return True
    text, memory_digest = source
    reservation = None
    try:
        if text and not (prior and prior["source_sha256"] == memory_digest):
            estimate = len(text.encode("utf-8")) + 100
            reservation = (reserve(owner, estimate), estimate)
            outgoing, hidden = redact_outgoing(text)
            vector, tokens = embed(outgoing)
            settle(owner, estimate, tokens, reservation[0])
            record_provider_call(owner, "embedding", model, tokens, hidden, [memory_id])
            reservation = None
            with connection() as db:
                current = source_for(db, owner, memory_id)
                if not _still_enabled(db, owner):
                    db.execute("DELETE FROM ai_embedding_jobs WHERE account_id = %s AND memory_id = %s",
                               (owner, memory_id))
                    return True
                if current and current[1] == memory_digest:
                    db.execute("""INSERT INTO memory_embeddings
                        (account_id, memory_id, model, source_sha256, embedding, input_tokens)
                        VALUES (%s, %s, %s, %s, %s::vector, %s)
                        ON CONFLICT (account_id, memory_id, model) DO UPDATE SET
                        source_sha256 = EXCLUDED.source_sha256, embedding = EXCLUDED.embedding,
                        input_tokens = EXCLUDED.input_tokens, created_at = now()""",
                        (owner, memory_id, model, memory_digest, vector_literal(vector), tokens))
                elif current:
                    _mark(db, job, "pending")
                    return True
        batch_work = passages[:MAX_PASSAGES_PER_RUN]
        for start in range(0, len(batch_work), PASSAGE_BATCH):
            batch = batch_work[start:start + PASSAGE_BATCH]
            estimate = sum(len(item["text"].encode("utf-8")) for item in batch) + 100
            reservation = (reserve(owner, estimate), estimate)
            outgoing = [redact_outgoing(item["text"]) for item in batch]
            vectors, tokens = embed_many([text for text, _ in outgoing])
            settle(owner, estimate, tokens, reservation[0])
            record_provider_call(owner, "embedding", model, tokens, sum(count for _, count in outgoing), [memory_id])
            reservation = None
            share = tokens // max(1, len(batch))
            with connection() as db:
                if not _still_enabled(db, owner):
                    db.execute("DELETE FROM ai_embedding_jobs WHERE account_id = %s AND memory_id = %s",
                               (owner, memory_id))
                    return True
                for item, vector in zip(batch, vectors):
                    # Insert only while the passage still belongs to active saved text.
                    db.execute(f"""INSERT INTO passage_embeddings
                        (account_id, memory_id, passage_id, model, source_sha256, embedding, input_tokens)
                        SELECT %s, %s, p.id, %s, %s, %s::vector, %s FROM content_passages p
                        JOIN memory_contents c ON c.id = p.content_id AND c.account_id = p.account_id
                        WHERE p.id = %s AND p.account_id = %s AND c.is_active AND c.provenance IN {TEXT_PROVENANCE}
                        ON CONFLICT (passage_id, model) DO UPDATE SET source_sha256 = EXCLUDED.source_sha256,
                        embedding = EXCLUDED.embedding, input_tokens = EXCLUDED.input_tokens, created_at = now()""",
                        (owner, memory_id, model, item["sha"], vector_literal(vector), share, item["id"], owner))
        with connection() as db:
            _mark(db, job, "pending" if len(passages) > MAX_PASSAGES_PER_RUN else "ready")
    except Exception as exc:
        if reservation is not None:
            refund(owner, reservation[1], reservation[0])
        code = "over_budget" if getattr(exc, "status_code", None) == 429 else (
            "provider_unavailable" if isinstance(exc, ProviderError) else "embedding_failed")
        attempts = job["attempt_count"] + 1
        with connection() as db:
            db.execute("""UPDATE ai_embedding_jobs SET status = %s, error_code = %s,
                lease_until = NULL, next_retry_at = %s, updated_at = now()
                WHERE account_id = %s AND memory_id = %s""",
                ("failed" if code == "over_budget" or attempts >= job["max_attempts"] else "pending",
                 code, datetime.now(timezone.utc) + timedelta(seconds=30 * 2 ** attempts), owner, memory_id))
        log.warning("Embedding job failed: %s", code)
    return True
