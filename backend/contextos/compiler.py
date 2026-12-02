"""Context Compiler v1: a deterministic, explainable pipeline from an objective to a context packet.

No model summarises or rewrites anything here. Every included item is saved text or a
user-confirmed statement, carries the memory (and passage/page) it came from, the reason
it was included, and a trust label. Items left out are returned with a reason too.

Pipeline (vision §24): interpret the objective -> resolve the project -> retrieve evidence
(keyword, plus passage/memory vectors when AI is on) -> add typed memories that apply ->
drop duplicates -> drop or label superseded items -> flag conflicts -> separate evidence,
confirmed statements and proposals -> rank -> fit the token budget -> assemble sections.

Token estimate: ceil(characters / 4) per text plus ITEM_OVERHEAD tokens per item for its
citation and label. It is an approximation of common BPE tokenisers, not an exact count.
"""

import hashlib
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .ai_clues import interpret, reasons
from .retrieval import RANKING

MODE_BUDGETS = {"quick": 1000, "balanced": 3000, "deep": 8000}
MODE_EVIDENCE = {"quick": 8, "balanced": 20, "deep": 40, "custom": 30}
ITEM_OVERHEAD = 12
MAX_ITEM_CHARS = 1200
TEXT_PROVENANCE = "('source', 'user', 'extracted')"

# Order in which sections appear in the packet (vision §25). Empty sections are omitted.
SECTIONS = ["session_handoff", "corrections", "confirmed_decisions", "rejected_alternatives", "constraints", "preferences",
            "conflicts", "open_questions", "assumptions", "evidence", "proposals"]
SECTION_TITLES = {
    "session_handoff": "Where you left off",
    "corrections": "Relevant corrections", "confirmed_decisions": "Confirmed decisions",
    "rejected_alternatives": "Rejected alternatives", "constraints": "Constraints",
    "preferences": "Applicable preferences", "conflicts": "Conflicting evidence",
    "open_questions": "Unresolved questions and tasks", "assumptions": "Assumptions",
    "evidence": "Relevant sources", "proposals": "Unconfirmed proposals (not yet approved by you)",
}
# Base priority per section; evidence adds its normalised retrieval score.
PRIORITY = {"session_handoff": 75, "corrections": 100, "confirmed_decisions": 90, "conflicts": 85, "constraints": 80,
            "rejected_alternatives": 70, "preferences": 60, "open_questions": 50, "assumptions": 45, "evidence": 30, "proposals": 20}
# Always kept when they fit the budget, before anything else is considered.
PROTECTED = {"corrections", "confirmed_decisions"}


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


@dataclass
class Item:
    section: str
    memory_id: str
    title: str
    text: str
    reason: str
    trust_label: str
    score: float = 0.0
    passage_id: str | None = None
    page_number: int | None = None
    included: bool = True
    exclusion_reason: str | None = None
    currency: str = "current"
    key: str = ""
    captured_at: object = None
    tokens: int = 0
    ordinal: int = 0
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def exclude(self, reason: str) -> None:
        self.included, self.exclusion_reason = False, reason

    @property
    def priority(self) -> float:
        base = PRIORITY[self.section] + (self.score * 20 if self.section == "evidence" else 0)
        return base * (0.5 if self.trust_label == "historical" else 1.0)


def _clip(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text.strip())
    return text if len(text) <= MAX_ITEM_CHARS else text[:MAX_ITEM_CHARS - 1].rstrip() + "…"


def _normalised_hash(text: str) -> str:
    return hashlib.sha256(re.sub(r"\W+", " ", text.lower()).strip().encode()).hexdigest()


def _scope_sql(project_id, restrict_ids) -> tuple[str, tuple]:
    """Memories (alias m) in the chosen project and, for restricted tokens, in the allowed projects."""
    clause, params = "", ()
    if project_id:
        clause += (" AND EXISTS (SELECT 1 FROM memory_projects mp WHERE mp.memory_id = m.id "
                   "AND mp.account_id = m.account_id AND mp.project_id = %s)")
        params += (project_id,)
    if restrict_ids is not None:
        clause += (" AND EXISTS (SELECT 1 FROM memory_projects rp WHERE rp.memory_id = m.id "
                   "AND rp.account_id = m.account_id AND rp.project_id = ANY(%s::uuid[]))")
        params += ([str(value) for value in restrict_ids],)
    return clause, params


def retrieve_evidence(db, account_id, objective: str, project_id, restrict_ids, vector, limit: int) -> list[dict]:
    """Rank passages and memory text for the objective (keyword; plus vectors when given), fused by rank."""
    scope, scope_params = _scope_sql(project_id, restrict_ids)
    # Typed memories (and work sessions) are added by their own steps, not as raw evidence.
    typed = " AND m.memory_type = 'content'"
    words = re.findall(r"[A-Za-z0-9]+", objective)
    candidates: dict[tuple, dict] = {}
    scores: dict[tuple, float] = {}

    def add(rows, key_of, why):
        for rank, row in enumerate(rows):
            key = key_of(row)
            if key not in candidates:
                candidates[key] = dict(row) | {"why": []}
            if why not in candidates[key]["why"]:
                candidates[key]["why"].append(why)
            scores[key] = scores.get(key, 0.0) + 1 / (RANKING.rrf_k + rank + 1)

    for tsquery, term in (("websearch_to_tsquery('english'::regconfig, %s)", objective),
                          ("to_tsquery('english'::regconfig, %s)", " | ".join(words))):
        if not term.strip():
            continue
        passages = db.execute(f"""SELECT p.id AS passage_id, p.page_number, p.body AS text, m.id AS memory_id,
                m.title, m.currency, m.captured_at
            FROM content_passages p JOIN memory_contents c ON c.id = p.content_id AND c.account_id = p.account_id
            JOIN memories m ON m.id = p.memory_id AND m.account_id = p.account_id
            WHERE p.account_id = %s AND c.is_active AND c.provenance IN {TEXT_PROVENANCE}
              AND p.search_document @@ {tsquery}{typed}{scope}
            ORDER BY ts_rank_cd(p.search_document, {tsquery}) DESC, p.ordinal, p.id LIMIT %s""",
            (account_id, term, *scope_params, term, limit * 2)).fetchall()
        # Saved text without passages (no AI worker run yet): take the matching fragment.
        contents = db.execute(f"""SELECT m.id AS memory_id, m.title, m.currency, m.captured_at,
                ts_headline('english'::regconfig, c.body, {tsquery}, 'MaxWords=80, MinWords=30, StartSel="", StopSel=""') AS text
            FROM memory_contents c JOIN memories m ON m.id = c.memory_id AND m.account_id = c.account_id
            WHERE c.account_id = %s AND c.is_active AND c.provenance IN {TEXT_PROVENANCE}
              AND c.search_document @@ {tsquery}{typed}{scope}
              AND NOT EXISTS (SELECT 1 FROM content_passages p WHERE p.content_id = c.id)
            ORDER BY ts_rank_cd(c.search_document, {tsquery}) DESC, m.id LIMIT %s""",
            (term, account_id, term, *scope_params, term, limit)).fetchall()
        notes = db.execute(f"""SELECT m.id AS memory_id, m.title, m.currency, m.captured_at,
                concat_ws(E'\\n', m.title, nullif(m.user_note, '')) AS text
            FROM memories m WHERE m.account_id = %s AND m.search_document @@ {tsquery}{typed}{scope}
            ORDER BY ts_rank_cd(m.search_document, {tsquery}) DESC, m.id LIMIT %s""",
            (account_id, term, *scope_params, term, limit)).fetchall()
        if passages or contents or notes:
            reason = "keyword match" if tsquery.startswith("websearch") else "partial keyword match"
            add(passages, lambda row: ("p", str(row["passage_id"])), f"{reason} in saved text")
            add(contents, lambda row: ("c", str(row["memory_id"])), f"{reason} in saved text")
            add(notes, lambda row: ("m", str(row["memory_id"])), f"{reason} in title or note")
            break
    if vector is not None:
        from .ai_provider import embedding_model, vector_literal
        literal, model = vector_literal(vector), embedding_model()
        db.execute("SET LOCAL hnsw.iterative_scan = 'relaxed_order'")
        db.execute(f"SET LOCAL hnsw.ef_search = {int(RANKING.passage_vector_candidates)}")
        add(db.execute(f"""SELECT p.id AS passage_id, p.page_number, p.body AS text, m.id AS memory_id,
                m.title, m.currency, m.captured_at
            FROM passage_embeddings pe JOIN content_passages p ON p.id = pe.passage_id
            JOIN memory_contents c ON c.id = p.content_id AND c.is_active
            JOIN memories m ON m.id = pe.memory_id AND m.account_id = pe.account_id
            WHERE pe.account_id = %s AND pe.model = %s{typed}{scope}
            ORDER BY pe.embedding <=> %s::vector, p.id LIMIT %s""",
            (account_id, model, *scope_params, literal, limit * 2)).fetchall(),
            lambda row: ("p", str(row["passage_id"])), "semantic match in saved text")
        add(db.execute(f"""SELECT m.id AS memory_id, m.title, m.currency, m.captured_at,
                concat_ws(E'\\n', m.title, nullif(m.user_note, '')) AS text
            FROM memory_embeddings e JOIN memories m ON m.id = e.memory_id AND m.account_id = e.account_id
            WHERE e.account_id = %s AND e.model = %s{typed}{scope}
            ORDER BY e.embedding <=> %s::vector, m.id LIMIT %s""",
            (account_id, model, *scope_params, literal, limit)).fetchall(),
            lambda row: ("m", str(row["memory_id"])), "semantic match in title or note")
    # A title-only match adds weight to the same memory's saved-text match instead of replacing it.
    text_hits = {}
    for key in scores:
        if key[0] in ("p", "c"):
            memory = str(candidates[key]["memory_id"])
            if memory not in text_hits or scores[key] > scores[text_hits[memory]]:
                text_hits[memory] = key
    for key in [key for key in scores if key[0] == "m" and key[1] in text_hits]:
        target = text_hits[key[1]]
        scores[target] += scores.pop(key)
        candidates[target]["why"] = candidates[target]["why"] + [why for why in candidates[key]["why"] if why not in candidates[target]["why"]]
    ordered = sorted(scores, key=lambda key: (-scores[key], key[1]))[:limit]
    top = scores[ordered[0]] if ordered else 1.0
    clues = interpret(objective)
    result = []
    for key in ordered:
        row = candidates[key]
        hints = reasons(row, clues, explicit_date=False, explicit_domain=True, explicit_kind=True)
        score = scores[key] / top + RANKING.clue_bonus * 10 * len(hints)
        result.append(row | {"score": score, "why": row["why"] + [f"matches remembered {hint.replace('_', ' ')}" for hint in hints]})
    return result


def _applies(scope: str, scope_ref, project_id, active_app: str | None, objective: str) -> bool:
    if scope in ("global", "communication", "temporary"):
        return True
    if scope == "project":
        return project_id is not None and str(scope_ref) == str(project_id)
    if scope == "application":
        return bool(active_app) and active_app.strip().lower() == str(scope_ref).strip().lower()
    if scope == "task":
        return bool(scope_ref) and str(scope_ref).lower() in objective.lower()
    return False


def _scope_reason(scope: str, scope_ref, project_name: str | None) -> str:
    return {"global": "applies everywhere", "communication": "applies to communication style",
            "temporary": "temporary correction still in effect", "project": f"applies to project {project_name}",
            "application": f"applies to the application {scope_ref}", "task": f"applies to the task {scope_ref}"}[scope]


def collect_items(db, account_id, objective: str, project_id, project_name, restrict_ids, evidence: list[dict],
                  active_app: str | None, include_history: bool, include_proposals: bool) -> list[Item]:
    items: list[Item] = []
    scope, scope_params = _scope_sql(project_id, restrict_ids)
    restrict_scope, restrict_params = _scope_sql(None, restrict_ids)
    candidate_ids = [str(row["memory_id"]) for row in evidence]

    def stale(currency: str) -> bool:
        return currency in ("superseded", "outdated")

    # Evidence: saved source text.
    for row in evidence:
        item = Item("evidence", str(row["memory_id"]), row["title"], _clip(row["text"] or row["title"]),
                    "; ".join(row["why"]) or "retrieved for the objective", "evidence", row["score"],
                    str(row["passage_id"]) if row.get("passage_id") else None, row.get("page_number"), currency=row["currency"],
                    captured_at=row.get("captured_at"))
        items.append(item)

    # Decisions: in the project, or (without a project) those the objective retrieved.
    in_scope = f"({scope.removeprefix(' AND ')})" if project_id else "m.id = ANY(%s::uuid[])"
    decision_params = scope_params if project_id else (candidate_ids,)
    if not project_id:
        # Without a project, typed memories are included only when the objective matches them.
        words = " | ".join(re.findall(r"[A-Za-z0-9]+", objective)) or "''"
        typed_hits = db.execute("""SELECT m.id FROM memories m WHERE m.account_id = %s
            AND m.memory_type IN ('decision', 'question', 'assumption', 'task')
            AND (m.search_document @@ websearch_to_tsquery('english'::regconfig, %s)
                 OR m.search_document @@ to_tsquery('english'::regconfig, %s))""", (account_id, objective, words)).fetchall()
        candidate_ids = candidate_ids + [str(row["id"]) for row in typed_hits]
        decision_params = (candidate_ids,)
    decisions = db.execute(f"""SELECT m.id, m.title, m.currency, m.superseded_by, d.* FROM memories m
        JOIN memory_decisions d ON d.memory_id = m.id AND d.account_id = m.account_id
        WHERE m.account_id = %s AND {in_scope}{restrict_scope}
        ORDER BY coalesce(d.decided_at, m.created_at) DESC, m.id""", (account_id, *decision_params, *restrict_params)).fetchall()
    where = f"in project {project_name}" if project_id else "matches the objective"
    for row in decisions:
        memory_id, status = str(row["id"]), row["status"]
        historical = stale(row["currency"]) or status == "superseded"
        label = "historical" if historical else "confirmed"
        if status == "confirmed" or status == "superseded":
            text = row["statement"] + (f"\nWhy: {row['reasoning']}" if row["reasoning"] else "")
            item = Item("confirmed_decisions", memory_id, row["title"], _clip(text), f"confirmed decision {where}", label,
                        currency="superseded" if status == "superseded" else row["currency"])
            items.append(item)
            for alternative in row["rejected_alternatives"]:
                items.append(Item("rejected_alternatives", memory_id, row["title"], _clip(f"Rejected: {alternative}"),
                                  f"rejected while deciding “{row['title']}”", label, currency=item.currency))
            for constraint in row["constraints"]:
                items.append(Item("constraints", memory_id, row["title"], _clip(constraint),
                                  f"constraint of the decision “{row['title']}”", label, currency=item.currency))
            for assumption in row["assumptions"]:
                items.append(Item("assumptions", memory_id, row["title"], _clip(assumption),
                                  f"assumption behind the decision “{row['title']}”", label, currency=item.currency))
        elif status == "rejected":
            items.append(Item("rejected_alternatives", memory_id, row["title"], _clip(f"Rejected: {row['statement']}"),
                              f"decision you rejected {where}", "confirmed", currency=row["currency"]))
        elif status == "unresolved":
            items.append(Item("open_questions", memory_id, row["title"], _clip(f"Unresolved decision: {row['statement']}"),
                              f"unresolved decision {where}", "confirmed", currency=row["currency"]))
        elif status == "proposed":
            item = Item("proposals", memory_id, row["title"], _clip(row["statement"]),
                        f"proposed decision {where}, not confirmed", "proposal", currency=row["currency"])
            if not include_proposals:
                item.exclude("unconfirmed")
            items.append(item)

    # Corrections and preferences: global, this project, the caller's application, or a named task.
    for table, section, text_column in (("memory_corrections", "corrections", "corrected_statement"),
                                        ("memory_preferences", "preferences", "statement")):
        extra = ", d.original_statement" if table == "memory_corrections" else ", d.category"
        active = ("d.enabled AND (d.expires_at IS NULL OR d.expires_at > now())" if table == "memory_corrections" else
                  "d.enabled AND (d.effective_from IS NULL OR d.effective_from <= now()) "
                  "AND (d.effective_to IS NULL OR d.effective_to > now())")
        rows = db.execute(f"""SELECT m.id, m.title, m.currency, d.scope, d.scope_ref, d.confirmation,
                d.{text_column} AS body{extra}, ({active}) AS active
            FROM memories m JOIN {table} d ON d.memory_id = m.id AND d.account_id = m.account_id
            WHERE m.account_id = %s{restrict_scope} ORDER BY m.created_at DESC, m.id""",
            (account_id, *restrict_params)).fetchall()
        for row in rows:
            body = row["body"]
            if section == "corrections" and row["original_statement"]:
                body = f"{body}\n(Instead of: {row['original_statement']})"
            elif section == "preferences":
                body = f"{row['category']}: {body}"
            pending = row["confirmation"] == "proposed"
            item = Item("proposals" if pending else section, str(row["id"]), row["title"], _clip(body),
                        _scope_reason(row["scope"], row["scope_ref"], project_name), "proposal" if pending else "confirmed",
                        currency=row["currency"])
            if not _applies(row["scope"], row["scope_ref"], project_id, active_app, objective):
                item.exclude("out_of_scope")
            elif not row["active"]:
                item.exclude("inactive")
            elif pending and not include_proposals:
                item.exclude("unconfirmed")
            items.append(item)

    # Where the latest work session in this project left off (the user's own checkpoint).
    if project_id:
        restrict_session = " AND s.project_id = ANY(%s::uuid[])" if restrict_ids is not None else ""
        session = db.execute(f"""SELECT s.memory_id, s.started_at, s.next_steps, s.open_questions, s.unresolved_problems, m.title
            FROM memory_sessions s JOIN memories m ON m.id = s.memory_id AND m.account_id = s.account_id
            WHERE s.account_id = %s AND s.project_id = %s{restrict_session}
            ORDER BY s.started_at DESC, s.memory_id DESC LIMIT 1""",
            (account_id, project_id, *(([str(value) for value in restrict_ids],) if restrict_ids is not None else ()))).fetchone()
        if session:
            when = session["started_at"].strftime("%d %b %Y")
            for key, prefix in (("next_steps", "Next step"), ("open_questions", "Open question"), ("unresolved_problems", "Unresolved problem")):
                for value in session[key]:
                    items.append(Item("session_handoff", str(session["memory_id"]), session["title"], _clip(f"{prefix}: {value}"),
                                      f"from your work-session checkpoint of {when}", "confirmed"))

    # Open questions, assumptions, and tasks in scope.
    open_scope = f"({scope.removeprefix(' AND ')})" if project_id else "m.id = ANY(%s::uuid[])"
    open_params = scope_params if project_id else (candidate_ids,)
    rows = db.execute(f"""SELECT m.id, m.title, m.user_note, m.memory_type, m.currency FROM memories m
        WHERE m.account_id = %s AND m.memory_type IN ('question', 'assumption', 'task') AND m.open_state = 'open'
          AND {open_scope}{restrict_scope} ORDER BY m.created_at DESC, m.id""",
        (account_id, *open_params, *restrict_params)).fetchall()
    for row in rows:
        section = "assumptions" if row["memory_type"] == "assumption" else "open_questions"
        text = row["title"] + (f"\n{row['user_note']}" if row["user_note"] else "")
        items.append(Item(section, str(row["id"]), row["title"], _clip(text),
                          f"open {row['memory_type']} {where}", "confirmed", currency=row["currency"]))
    # Questions the objective retrieved as evidence are listed once, under questions.
    question_ids = {item.memory_id for item in items if item.section in ("open_questions", "assumptions")}
    items = [item for item in items if not (item.section == "evidence" and item.memory_id in question_ids)]

    # Superseded and outdated items: left out, or kept and labelled historical.
    for item in items:
        if item.included and stale(item.currency):
            if include_history:
                item.trust_label = "historical"
                item.reason += "; historical (superseded or outdated)"
            else:
                item.exclude("superseded")
    return items


def dedupe(items: list[Item]) -> None:
    """Drop repeated memory/passage pairs and near-identical text (case and punctuation ignored).
    Among near-identical saved sources, the earliest-saved one is kept (later ones are the copies)
    and it takes the highest priority of the group."""
    groups: dict[str, list[Item]] = {}
    for item in items:
        if item.included and item.section == "evidence":
            groups.setdefault(_normalised_hash(item.text), []).append(item)
    for group in groups.values():
        if len(group) > 1:
            original = min(group, key=lambda value: (str(value.captured_at), value.memory_id))
            original.score = max(value.score for value in group)
            for copy in group:
                if copy is not original and copy.memory_id != original.memory_id:
                    copy.exclude("duplicate")
    seen_keys, seen_text = set(), set()
    for item in sorted(items, key=lambda value: (-value.priority, value.memory_id, value.passage_id or "")):
        if not item.included:
            continue
        key = (item.section, item.memory_id, item.passage_id, item.text if item.section != "evidence" else "")
        digest = (item.section, _normalised_hash(item.text))
        if key in seen_keys or digest in seen_text:
            item.exclude("duplicate")
            continue
        seen_keys.add(key)
        seen_text.add(digest)


def conflicts(db, account_id, items: list[Item]) -> list[Item]:
    """Flag `contradicts` links between included items and links to superseded decisions not in the packet."""
    included = {item.memory_id for item in items if item.included}
    if not included:
        return []
    titles = {item.memory_id: item.title for item in items}
    rows = db.execute("""SELECT r.from_memory_id, r.to_memory_id, r.relation_type, r.explanation,
            a.title AS from_title, b.title AS to_title, b.currency AS to_currency, b.memory_type AS to_type,
            b.superseded_by AS to_replacement
        FROM memory_relationships r JOIN memories a ON a.id = r.from_memory_id AND a.account_id = r.account_id
        JOIN memories b ON b.id = r.to_memory_id AND b.account_id = r.account_id
        WHERE r.account_id = %s AND (r.from_memory_id = ANY(%s::uuid[]) OR r.to_memory_id = ANY(%s::uuid[]))
        ORDER BY r.created_at, r.id""", (account_id, list(included), list(included))).fetchall()
    found, seen = [], set()
    for row in rows:
        first, second = str(row["from_memory_id"]), str(row["to_memory_id"])
        if row["relation_type"] == "contradicts" and first in included and second in included:
            key = ("contradicts", *sorted((first, second)))
            text = f"“{row['from_title']}” contradicts “{row['to_title']}”: {row['explanation']}"
            reason = "both sides are in this packet and you linked them as contradicting"
        elif (row["relation_type"] not in ("supersedes",) and first in included and second not in included
              and row["to_type"] == "decision" and row["to_currency"] == "superseded"):
            key = ("stale", first, second)
            text = f"“{row['from_title']}” refers to the superseded decision “{row['to_title']}”; check it against the current decision."
            reason = "an included item relies on a decision that has been replaced"
        else:
            continue
        if key in seen:
            continue
        seen.add(key)
        found.append(Item("conflicts", first, titles.get(first, row["from_title"]), _clip(text), reason, "conflict"))
    return found


def fit_budget(items: list[Item], budget: int, objective: str) -> int:
    """Greedy fit: protected sections first, then by priority; returns estimated tokens used."""
    used = estimate_tokens(objective) + ITEM_OVERHEAD
    for item in items:
        item.tokens = estimate_tokens(item.text) + ITEM_OVERHEAD
    order = sorted((item for item in items if item.included),
                   key=lambda item: (item.section not in PROTECTED or item.trust_label == "historical",
                                     -item.priority, item.memory_id, item.passage_id or "", item.text))
    for item in order:
        if used + item.tokens <= budget:
            used += item.tokens
        else:
            item.exclude("over_budget")
    return used


def assemble(items: list[Item]) -> list[Item]:
    """Order items by section, then priority; give each a per-section ordinal."""
    ordered = sorted(items, key=lambda item: (SECTIONS.index(item.section), not item.included, -item.priority,
                                              item.memory_id, item.passage_id or "", item.text))
    counters: dict[str, int] = {}
    for item in ordered:
        item.ordinal = counters.get(item.section, 0)
        counters[item.section] = item.ordinal + 1
    return ordered


def compile_items(db, account_id, objective: str, project_id, project_name, mode: str, budget: int,
                  include_history: bool, include_proposals: bool, active_app: str | None, vector, restrict_ids=None):
    """Run the whole pipeline; returns (ordered items, estimated tokens). Deterministic for the same data."""
    evidence = retrieve_evidence(db, account_id, objective, project_id, restrict_ids, vector, MODE_EVIDENCE[mode])
    items = collect_items(db, account_id, objective, project_id, project_name, restrict_ids, evidence,
                          active_app, include_history, include_proposals)
    dedupe(items)
    items.extend(conflicts(db, account_id, items))
    used = fit_budget(items, budget, objective)
    return assemble(items), used


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
