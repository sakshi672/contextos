"""Hybrid ranked retrieval with visible semantic provenance and keyword fallback.

Keyword search runs once per request. With AI available, its candidates are fused by
reciprocal rank with memory-level (title and note) and passage-level vector matches.
Superseded, outdated, and unconfirmed items are down-weighted and always labelled.
"""

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query

from .ai_budget import refund, reserve, settle
from .ai_clues import interpret, reasons
from .ai_provider import ProviderError, configured, embed, embedding_model, vector_literal
from .auth import current_session
from .database import connection
from .privacy import record_provider_call, redact_outgoing
from .memories import FIELDS, Currency, MemoryType
from .retrieval import RANKING, trust_labels
from .search import _FILTERS, search_memories

router = APIRouter(prefix="/v1/ai", tags=["ai"])
MEMORY_COLUMNS = ", ".join("m." + field.strip() for field in FIELDS.split(","))


def semantic_candidates(db, account_id, vector: list[float], filter_params: tuple) -> tuple[list[dict], list[dict]]:
    """Return (memory-level matches, best passage per memory), each sorted by similarity."""
    literal, model = vector_literal(vector), embedding_model()
    # Filtered approximate search: keep scanning the HNSW index until enough rows pass the filters.
    db.execute("SET LOCAL hnsw.iterative_scan = 'relaxed_order'")
    db.execute(f"SET LOCAL hnsw.ef_search = {int(RANKING.passage_vector_candidates)}")
    memories = db.execute(f"""SELECT {MEMORY_COLUMNS}, 1 - (e.embedding <=> %s::vector) AS similarity
        FROM memory_embeddings e JOIN memories m ON m.id = e.memory_id AND m.account_id = e.account_id
        WHERE e.account_id = %s AND e.model = %s AND {_FILTERS}
        ORDER BY e.embedding <=> %s::vector, m.id LIMIT %s""",
        (literal, account_id, model, *filter_params, literal, RANKING.memory_vector_candidates)).fetchall()
    passages = db.execute(f"""WITH hits AS (
            SELECT pe.memory_id, pe.passage_id, 1 - (pe.embedding <=> %s::vector) AS similarity
            FROM passage_embeddings pe WHERE pe.account_id = %s AND pe.model = %s
            ORDER BY pe.embedding <=> %s::vector LIMIT %s)
        SELECT DISTINCT ON (m.id) {MEMORY_COLUMNS}, h.similarity, h.passage_id,
            p.body AS passage_body, p.page_number AS passage_page
        FROM hits h JOIN memories m ON m.id = h.memory_id AND m.account_id = %s
        JOIN content_passages p ON p.id = h.passage_id
        JOIN memory_contents c ON c.id = p.content_id AND c.is_active
        WHERE {_FILTERS}
        ORDER BY m.id, h.similarity DESC""",
        (literal, account_id, model, literal, RANKING.passage_vector_candidates, account_id,
         *filter_params)).fetchall()
    passages.sort(key=lambda row: -float(row["similarity"]))
    return memories, passages


@router.get("/search")
def hybrid_search(q: str = Query(default="", max_length=200), session: dict = Depends(current_session),
                  kind: Literal["all", "note", "link", "document", "web_page", "snippet", "image", "pdf"] = "all",
                  domain: str | None = Query(default=None, max_length=255),
                  date_from: date | None = None, date_to: date | None = None,
                  project_id: uuid.UUID | None = None, tag_id: uuid.UUID | None = None,
                  collection_id: uuid.UUID | None = None,
                  memory_type: Literal["all"] | MemoryType = "all",
                  currency: Literal["all"] | Currency = "all",
                  limit: int = Query(default=20, ge=1, le=100),
                  offset: int = Query(default=0, ge=0)) -> dict:
    def words(page_limit, page_offset):
        return search_memories(q=q, session=session, kind=kind, domain=domain,
                               date_from=date_from, date_to=date_to, project_id=project_id,
                               tag_id=tag_id, collection_id=collection_id,
                               memory_type=memory_type, currency=currency,
                               limit=page_limit, offset=page_offset)["data"]

    def keyword_only(status: str) -> dict:
        result = words(limit, offset)
        with connection() as db:
            labels = trust_labels(db, account_id, [row["id"] for row in result["items"]])
        for row in result["items"]:
            row["status_labels"] = labels.get(str(row["id"]), {}).get("labels", [])
        result["ai_status"] = status
        return {"data": result, "error": None}

    account_id = session["account_id"]
    with connection() as db:
        preference = db.execute("SELECT enabled FROM ai_preferences WHERE account_id = %s",
                                (account_id,)).fetchone()
    if not preference or not preference["enabled"]:
        return keyword_only("disabled")
    if not q.strip() or not configured("embedding"):
        return keyword_only("unavailable")
    estimate = len(q.encode("utf-8")) + 100
    try:
        month = reserve(account_id, estimate)
    except Exception as exc:
        return keyword_only("limit_reached" if getattr(exc, "status_code", None) == 429 else "unavailable")
    try:
        outgoing, hidden = redact_outgoing(q.strip())
        vector, tokens = embed(outgoing)
    except ProviderError:
        refund(account_id, estimate, month)
        return keyword_only("provider_error")
    except Exception:
        refund(account_id, estimate, month)
        raise
    settle(account_id, estimate, tokens, month)
    record_provider_call(account_id, "search_query", embedding_model(), tokens, hidden)

    keyword = words(RANKING.keyword_candidates, 0)
    filter_params = (account_id, kind, kind, domain, domain, date_from, date_from,
                     date_to, date_to, project_id, project_id, tag_id, tag_id,
                     collection_id, collection_id, memory_type, memory_type, currency, currency)
    with connection() as db:
        memory_hits, passage_hits = semantic_candidates(db, account_id, vector, filter_params)

    fused: dict[str, list] = {}

    def add(row: dict, rank: int) -> dict:
        key = str(row["id"])
        if key not in fused:
            base = {name: row[name] for name in row if name not in
                    ("similarity", "passage_id", "passage_body", "passage_page")}
            base.setdefault("match_reasons", [])
            base.setdefault("snippet", None)
            base.setdefault("page_number", None)
            fused[key] = [base, 0.0]
        fused[key][1] += 1 / (RANKING.rrf_k + rank + 1)
        return fused[key][0]

    for rank, row in enumerate(keyword["items"]):
        add(row, rank)
    for rank, row in enumerate(memory_hits):
        value = add(row, rank)
        value["match_reasons"] = list(value["match_reasons"]) + ["semantic"]
        value["semantic_score"] = max(float(row["similarity"]), value.get("semantic_score") or 0.0)
    for rank, row in enumerate(passage_hits):
        value = add(row, rank)
        value["match_reasons"] = list(value["match_reasons"]) + ["semantic_passage"]
        value["semantic_score"] = max(float(row["similarity"]), value.get("semantic_score") or 0.0)
        value["passage_score"] = float(row["similarity"])
        if not value.get("snippet"):
            value["snippet"] = row["passage_body"][:300]
            value["page_number"] = row["passage_page"]

    clues = interpret(q)
    with connection() as db:
        trust = trust_labels(db, account_id, fused.keys())
    rescored = []
    for key, (value, score) in fused.items():
        matched = reasons(value, clues, explicit_date=bool(date_from or date_to),
                          explicit_domain=bool(domain), explicit_kind=kind != "all")
        if matched:
            value["match_reasons"] = list(value["match_reasons"]) + matched
        label = trust.get(key, {"labels": [], "weight": 1.0})
        value["status_labels"] = label["labels"]
        rescored.append((value, (score + RANKING.clue_bonus * len(matched)) * label["weight"]))
    ordered = sorted(rescored, key=lambda pair: (-pair[1], -pair[0]["captured_at"].timestamp(), str(pair[0]["id"])))
    rows = [row | {"hybrid_score": score} for row, score in ordered[offset:offset + limit]]
    similarities = [float(row["similarity"]) for row in (*memory_hits, *passage_hits)]
    best = max(similarities) if similarities else None
    low_confidence = best is not None and best < RANKING.low_confidence_similarity
    # Keyword matches beyond the candidate window are not fetched, so the total is then a lower-bound estimate.
    unseen_keyword = max(0, keyword["total"] - len(keyword["items"]))
    return {"data": {"items": rows, "total": len(ordered) + unseen_keyword,
                     "total_is_estimate": unseen_keyword > 0,
                     "limit": limit, "offset": offset, "match_mode": "hybrid",
                     "ai_status": "ready", "low_confidence": low_confidence,
                     "interpreted_clues": {
                         "approximate_date": clues.get("date_label") if not (date_from or date_to) else None,
                         "source_domain": clues.get("source_domain") if not domain else None,
                         "source_type": clues.get("kind") if kind == "all" else None},
                     "alternative_items": keyword["items"][:3] if low_confidence else [],
                     "alternative_method": "keyword" if low_confidence and keyword["items"] else None},
            "error": None}
