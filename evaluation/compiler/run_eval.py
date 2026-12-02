"""Compare the Context Compiler with simple retrieval baselines on a SYNTHETIC corpus.

Usage: .venv\\Scripts\\python.exe evaluation\\compiler\\run_eval.py

Creates an isolated PostgreSQL schema, seeds corpus.json through the app's own functions,
runs every method at the same token budget, writes results.json, and drops the schema.
"Hybrid" methods use the deterministic hashed bag-of-words embedding, which only matches
shared words; it exercises the code path and is not a semantic model.
"""

import json
import os
import platform
import re
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from backend.contextos.ai_search import hybrid_search
from backend.contextos.ai_worker import run_once
from backend.contextos.compiler import ITEM_OVERHEAD, compile_items, estimate_tokens
from backend.contextos.database import connection
from backend.contextos.exploration import RelationshipCreate, create_relationship
from backend.contextos.local_db import load_env
from backend.contextos.memories import MemoryInput, SupersedeInput, create_memory, supersede_memory
from backend.contextos.migrate import migrate
from backend.contextos.search import search_memories
from backend.contextos.typed_memories import (CorrectionCreate, DecisionCreate, PreferenceCreate, create_correction,
                                             create_decision, create_preference)
from evaluation.fake_embedding import fake_embed, fake_embed_many, fake_embedding

BUDGETS = [250, 800]  # a tight budget that forces choices, and one where most of the corpus fits
RUNS = 5


def seed(corpus) -> tuple[uuid.UUID, dict, dict]:
    account_id = uuid.uuid4()
    session = {"account_id": account_id}
    with connection() as db:
        db.execute("INSERT INTO accounts (id, email, password_hash) VALUES (%s, %s, 'synthetic')",
                   (account_id, "compiler-eval@example.test"))
        projects = {}
        for key, name in corpus["projects"].items():
            projects[key] = uuid.uuid4()
            db.execute("INSERT INTO projects (id, account_id, name) VALUES (%s, %s, %s)", (projects[key], account_id, name))
    ids = {}
    for row in corpus["memories"]:
        kind = row["type"]
        if kind in ("snippet", "note"):
            data = create_memory(MemoryInput(kind=kind, title=row["title"], body=row.get("body"),
                                             user_note=row.get("note", "")), session)["data"]
        elif kind == "question":
            data = create_memory(MemoryInput(kind="note", title=row["title"], memory_type="question"), session)["data"]
        elif kind == "decision":
            data = create_decision(DecisionCreate(statement=row["statement"], reasoning=row.get("reasoning", ""),
                rejected_alternatives=row.get("rejected_alternatives", []), constraints=row.get("constraints", []),
                origin=row.get("origin", "user"), project_ids=[projects[row["project"]]]), session)["data"]
        elif kind == "correction":
            data = create_correction(CorrectionCreate(corrected_statement=row["corrected"], original_statement=row.get("original", ""),
                scope=row["scope"], scope_ref=str(projects[row["project"]]) if row["scope"] == "project" else None), session)["data"]
        else:
            data = create_preference(PreferenceCreate(statement=row["statement"], category=row["category"]), session)["data"]
        ids[row["key"]] = str(data["id"])
        with connection() as db:
            if row.get("project") and kind not in ("decision",):
                db.execute("INSERT INTO memory_projects (account_id, memory_id, project_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                           (account_id, data["id"], projects[row["project"]]))
            if row.get("currency"):
                db.execute("UPDATE memories SET currency = %s WHERE id = %s", (row["currency"], data["id"]))
    for row in corpus["memories"]:
        if row.get("supersedes"):
            supersede_memory(uuid.UUID(ids[row["supersedes"]]), SupersedeInput(superseded_by=uuid.UUID(ids[row["key"]])), session)
    for rel in corpus["relationships"]:
        create_relationship(RelationshipCreate(from_memory_id=ids[rel["from"]], to_memory_id=ids[rel["to"]],
                                               relation_type=rel["type"], explanation=rel["explanation"]), session)
    # Embed with the fake model so the hybrid paths have vectors.
    with connection() as db:
        db.execute("INSERT INTO ai_preferences (account_id, enabled, monthly_token_limit, consented_at) VALUES (%s, true, 10000000, now())",
                   (account_id,))
        db.execute("INSERT INTO ai_embedding_jobs (account_id, memory_id) SELECT account_id, id FROM memories WHERE account_id = %s",
                   (account_id,))
    with patch("backend.contextos.ai_worker.configured", return_value=True), \
         patch("backend.contextos.ai_worker.embed", side_effect=fake_embed), \
         patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many):
        while run_once(account_id=account_id):
            pass
    return account_id, projects, ids


def full_text(db, account_id, memory_id) -> str:
    """Everything the user saved for a memory, as a baseline would paste it."""
    row = db.execute("""SELECT m.title, m.user_note,
            (SELECT body FROM memory_contents c WHERE c.memory_id = m.id AND c.is_active ORDER BY version DESC LIMIT 1) AS body,
            d.statement, d.reasoning, c2.corrected_statement, p.statement AS preference
        FROM memories m LEFT JOIN memory_decisions d ON d.memory_id = m.id LEFT JOIN memory_corrections c2 ON c2.memory_id = m.id
        LEFT JOIN memory_preferences p ON p.memory_id = m.id WHERE m.id = %s AND m.account_id = %s""",
        (memory_id, account_id)).fetchone()
    parts = [row["title"], row["user_note"], row["body"], row["statement"], row["reasoning"], row["corrected_statement"], row["preference"]]
    return "\n".join(dict.fromkeys(part for part in parts if part))


def fit(db, account_id, memory_ids, budget) -> list[dict]:
    """Baselines: paste whole memories in the given order while they fit the budget."""
    items, used = [], 0
    for memory_id in memory_ids:
        text = full_text(db, account_id, memory_id)
        tokens = estimate_tokens(text) + ITEM_OVERHEAD
        if used + tokens <= budget:
            used += tokens
            items.append({"memory_id": str(memory_id), "text": text, "passage_id": None, "trust_label": "evidence"})
    return items


def baseline(method, db, account_id, project_id, objective, budget) -> list[dict]:
    session = {"account_id": account_id}
    common = dict(session=session, kind="all", domain=None, date_from=None, date_to=None, project_id=project_id,
                  tag_id=None, collection_id=None, memory_type="all", currency="all", limit=100, offset=0)
    if method == "keyword_topk":
        ids = [row["id"] for row in search_memories(q=objective, **common)["data"]["items"]]
    elif method == "hybrid_topk":
        with patch("backend.contextos.ai_search.configured", return_value=True), \
             patch("backend.contextos.ai_search.embed", side_effect=fake_embed):
            ids = [row["id"] for row in hybrid_search(q=objective, **common)["data"]["items"]]
    elif method == "recency_topk":
        ids = [row["memory_id"] for row in db.execute("""SELECT memory_id FROM memory_projects mp JOIN memories m ON m.id = mp.memory_id
            WHERE mp.project_id = %s ORDER BY m.updated_at DESC, m.id""", (project_id,))]
    else:  # naive concatenation: every project memory in saved order
        ids = [row["memory_id"] for row in db.execute("""SELECT memory_id FROM memory_projects mp JOIN memories m ON m.id = mp.memory_id
            WHERE mp.project_id = %s ORDER BY m.created_at, m.id""", (project_id,))]
    return fit(db, account_id, ids, budget)


def compiler(method, db, account_id, project_id, project_name, objective, budget) -> list[dict]:
    vector = fake_embedding(objective) if method == "compiler_hybrid" else None
    items, _ = compile_items(db, account_id, objective, project_id, project_name, "custom", budget, False, False, None, vector)
    return [{"memory_id": item.memory_id, "text": item.text, "passage_id": item.passage_id, "trust_label": item.trust_label,
             "section": item.section} for item in items if item.included]


def citation_valid(db, account_id, item) -> bool:
    """The cited memory exists in this account, the passage belongs to it, and the text comes from it."""
    if item.get("section") == "conflicts":
        return db.execute("SELECT 1 FROM memories WHERE id = %s AND account_id = %s", (item["memory_id"], account_id)).fetchone() is not None
    if item["passage_id"]:
        owner = db.execute("SELECT memory_id FROM content_passages WHERE id = %s", (item["passage_id"],)).fetchone()
        if not owner or str(owner["memory_id"]) != item["memory_id"]:
            return False
    source = db.execute("""SELECT concat_ws(' ', m.title, m.user_note,
            (SELECT string_agg(body, ' ') FROM memory_contents c WHERE c.memory_id = m.id AND c.is_active),
            d.statement, d.reasoning, d.rejected_alternatives::text, d.constraints::text, d.assumptions::text,
            c2.corrected_statement, c2.original_statement, p.category, p.statement) AS text
        FROM memories m LEFT JOIN memory_decisions d ON d.memory_id = m.id LEFT JOIN memory_corrections c2 ON c2.memory_id = m.id
        LEFT JOIN memory_preferences p ON p.memory_id = m.id WHERE m.id = %s AND m.account_id = %s""",
        (item["memory_id"], account_id)).fetchone()
    if not source:
        return False
    norm = lambda value: re.sub(r"\W+", " ", value.lower()).strip()
    pieces = [piece for piece in re.split(r"\n|Why: |Rejected: |\(Instead of: |\)|…|Unresolved decision: |^[^:]{1,40}: ",
                                          item["text"]) if norm(piece)]
    return all(norm(piece) in norm(source["text"]) for piece in pieces)


def metrics(db, account_id, task, ids, items) -> dict:
    included = {item["memory_id"] for item in items}
    labelled_historical = {item["memory_id"] for item in items if item["trust_label"] == "historical"}
    def share(keys):
        gold = {ids[key] for key in keys}
        return round(len(gold & included) / len(gold), 3) if gold else None
    irrelevant = {ids[key] for key in task["irrelevant"]}
    stale = {ids[key] for key in task["stale"]}
    return {
        "relevant_coverage": share(task["relevant"]),
        "required_decision_correction_coverage": share(task["required"]),
        "irrelevant_items_included": len(irrelevant & included),
        "irrelevant_share_of_items": round(len(irrelevant & included) / len(included), 3) if included else 0.0,
        "stale_items_included_unlabelled": len((stale & included) - labelled_historical),
        "unconfirmed_items_included": len({ids[key] for key in task["unconfirmed"]} & included),
        "citation_validity": round(sum(citation_valid(db, account_id, item) for item in items) / len(items), 3) if items else None,
        "items": len(items),
        "estimated_tokens": sum(estimate_tokens(item["text"]) + ITEM_OVERHEAD for item in items),
    }


def main() -> None:
    load_env()
    database_url = os.environ["CONTEXT_OS_DATABASE_URL"]
    schema = f"contextos_eval_{uuid.uuid4().hex}"
    previous = os.environ.get("PGOPTIONS")
    corpus = json.loads((HERE / "corpus.json").read_text(encoding="utf-8"))
    methods = ["compiler_keyword", "compiler_hybrid", "keyword_topk", "hybrid_topk", "recency_topk", "naive_concatenation"]
    try:
        with psycopg.connect(database_url) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        os.environ["PGOPTIONS"] = f"-c search_path={schema},public"
        migrate()
        account_id, projects, ids = seed(corpus)
        results = []
        for budget, task in ((budget, task) for budget in BUDGETS for task in corpus["tasks"]):
            project_id = projects[task["project"]]
            for method in methods:
                timings, items = [], []
                for _ in range(RUNS):
                    start = time.perf_counter()
                    with connection() as db:
                        if method.startswith("compiler"):
                            items = compiler(method, db, account_id, project_id, corpus["projects"][task["project"]], task["objective"], budget)
                        else:
                            items = baseline(method, db, account_id, project_id, task["objective"], budget)
                    timings.append((time.perf_counter() - start) * 1000)
                with connection() as db:
                    row = metrics(db, account_id, task, ids, items)
                results.append({"task": task["id"], "budget": budget, "method": method, **row,
                                "median_latency_ms": round(statistics.median(timings), 1)})
        summary = {}
        for budget, method in ((budget, method) for budget in BUDGETS for method in methods):
            rows = [row for row in results if row["method"] == method and row["budget"] == budget]
            mean = lambda key: round(statistics.mean(row[key] for row in rows if row[key] is not None), 3)
            summary.setdefault(str(budget), {})[method] = {key: mean(key) for key in ("relevant_coverage", "required_decision_correction_coverage",
                "irrelevant_items_included", "irrelevant_share_of_items", "stale_items_included_unlabelled", "unconfirmed_items_included",
                "citation_validity", "items", "estimated_tokens", "median_latency_ms")}
        report = {
            "corpus": "evaluation/compiler/corpus.json (SYNTHETIC)", "token_budgets": BUDGETS,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "hardware": {"machine": platform.machine(), "processor": platform.processor(), "cpus": os.cpu_count(),
                         "system": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
                         "database": "local PostgreSQL 17 + pgvector 0.8 in Docker"},
            "note": ("Synthetic corpus with three tasks; hybrid methods use a hashed bag-of-words fake embedding. "
                     "Latency is the median of five in-process runs including database round trips on this machine. "
                     "These numbers do not establish performance on real libraries or with a real embedding model."),
            "summary": summary, "results": results,
        }
        (HERE / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2))
    finally:
        if previous is None:
            os.environ.pop("PGOPTIONS", None)
        else:
            os.environ["PGOPTIONS"] = previous
        if schema.startswith("contextos_eval_") and len(schema) == len("contextos_eval_") + 32:
            with psycopg.connect(database_url) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    main()
