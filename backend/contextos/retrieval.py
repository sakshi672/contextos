"""Shared ranking configuration and trust labels for hybrid search and assistant source selection."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RankingConfig:
    # UNTUNED: these values were chosen by hand and have not been evaluated against observed
    # retrieval tasks. Change them only together with a recorded evaluation run.
    rrf_k: int = 60                          # reciprocal-rank-fusion constant
    clue_bonus: float = 0.006                # per matched soft clue (date, source, type)
    low_confidence_similarity: float = 0.55  # best cosine similarity below this offers keyword alternatives
    keyword_candidates: int = 100
    memory_vector_candidates: int = 100
    passage_vector_candidates: int = 200
    # Multipliers applied to fused scores so current, confirmed knowledge ranks first.
    currency_weights: dict = field(default_factory=lambda: {
        "current": 1.0, "historical": 0.8, "outdated": 0.5, "superseded": 0.4})
    unconfirmed_weight: float = 0.6          # AI- or user-proposed typed memories awaiting confirmation


RANKING = RankingConfig()
HISTORICAL_CURRENCIES = ("superseded", "outdated")


def trust_labels(db, account_id, memory_ids) -> dict[str, dict]:
    """Return {memory_id: {currency, labels, weight}} for ranking and visible labelling."""
    ids = list({str(value) for value in memory_ids})
    if not ids:
        return {}
    rows = db.execute("""SELECT m.id, m.currency,
            (d.status = 'proposed' OR c.confirmation = 'proposed' OR p.confirmation = 'proposed') AS unconfirmed
        FROM memories m
        LEFT JOIN memory_decisions d ON d.memory_id = m.id AND d.account_id = m.account_id
        LEFT JOIN memory_corrections c ON c.memory_id = m.id AND c.account_id = m.account_id
        LEFT JOIN memory_preferences p ON p.memory_id = m.id AND p.account_id = m.account_id
        WHERE m.account_id = %s AND m.id = ANY(%s::uuid[])""", (account_id, ids)).fetchall()
    result = {}
    for row in rows:
        labels = [] if row["currency"] == "current" else [row["currency"]]
        weight = RANKING.currency_weights.get(row["currency"], 1.0)
        if row["unconfirmed"]:
            labels.append("unconfirmed")
            weight *= RANKING.unconfirmed_weight
        result[str(row["id"])] = {"currency": row["currency"], "labels": labels, "weight": weight}
    return result
