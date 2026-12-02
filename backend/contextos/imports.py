"""Import account exports and Netscape browser bookmarks."""

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .auth import write_session
from .database import connection
from .exploration import RELATION_TYPES
from .exports import EXPORT_VERSION, TYPED_TABLES
from .memories import OPEN_TYPES, clean_title, source_domain
from .organization import TABLES, cleaned_name
from .storage import delete, object_key, path_for
from .uploads import valid_image
from .extract_docx import MIME as DOCX_MIME, extract as extract_docx
from .extract_text import PermanentExtractionError

router = APIRouter(prefix="/v1", tags=["import"])
MAX_IMPORT_BYTES = 60 * 1024 * 1024
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_RECORDS = 5000
MEMORY_TYPES = {"content", "decision", "correction", "preference", "question", "assumption", "task", "session"}
CURRENCIES = {"current", "superseded", "outdated", "historical"}
# Detail columns restored for each typed memory; account and type come from the import itself.
TYPED_COLUMNS = {
    "decision": ("statement", "reasoning", "alternatives", "rejected_alternatives", "assumptions", "constraints",
                 "status", "origin", "decided_at", "review_at", "expected_outcome", "actual_outcome",
                 "confirmed_at", "created_at", "updated_at"),
    "correction": ("original_statement", "corrected_statement", "scope", "scope_ref", "applicability",
                   "expires_at", "confirmation", "origin", "enabled", "confirmed_at", "created_at", "updated_at"),
    "preference": ("statement", "category", "scope", "scope_ref", "effective_from", "effective_to",
                   "confirmation", "origin", "enabled", "confirmed_at", "created_at", "updated_at"),
}
TYPED_FILES = {"decision": "decisions", "correction": "corrections", "preference": "preferences"}
JSON_COLUMNS = {"alternatives", "rejected_alternatives", "assumptions", "constraints"}
TIME_COLUMNS = {"decided_at", "review_at", "confirmed_at", "created_at", "updated_at", "expires_at",
                "effective_from", "effective_to"}


PACKET_SECTIONS = {"session_handoff", "corrections", "confirmed_decisions", "rejected_alternatives", "constraints", "preferences",
                   "conflicts", "open_questions", "assumptions", "evidence", "proposals"}
TRUST_LABELS = {"confirmed", "evidence", "historical", "proposal", "conflict"}
EXCLUSIONS = {None, "superseded", "duplicate", "over_budget", "unconfirmed", "out_of_scope", "inactive"}


def parse_packets(packets, items, memories):
    """Validate exported context packets before anything is written."""
    if len(packets) > MAX_RECORDS or len(items) > MAX_RECORDS * 20:
        raise ValueError("Too many context packet records")
    memory_ids = {str(uuid.UUID(row["id"])) for row in memories}
    packet_ids = set()
    for row in packets:
        packet_id = str(uuid.UUID(row["id"]))
        if (packet_id in packet_ids or not isinstance(row.get("objective"), str) or not 1 <= len(row["objective"]) <= 2000
                or row.get("mode") not in {"quick", "balanced", "deep", "custom"}
                or row.get("destination") not in {"generic_ai", "markdown", "json"}
                or type(row.get("token_budget")) is not int or not 200 <= row["token_budget"] <= 32000
                or not (row.get("active_context") is None or isinstance(row["active_context"], dict))):
            raise ValueError("Invalid context packet record")
        for field in ("created_at", "updated_at"):
            if row.get(field):
                timestamp(row[field])
        packet_ids.add(packet_id)
    for row in items:
        if (str(uuid.UUID(row["packet_id"])) not in packet_ids or str(uuid.UUID(row["memory_id"])) not in memory_ids
                or row.get("section") not in PACKET_SECTIONS or row.get("trust_label") not in TRUST_LABELS
                or row.get("exclusion_reason") not in EXCLUSIONS
                or not isinstance(row.get("text"), str) or not 1 <= len(row["text"]) <= 8000
                or not isinstance(row.get("title"), str) or not 1 <= len(row["title"]) <= 240
                or not isinstance(row.get("reason"), str) or not 1 <= len(row["reason"]) <= 500
                or type(row.get("ordinal")) is not int or row["ordinal"] < 0 or type(row.get("included")) is not bool):
            raise ValueError("Invalid context packet item")


SESSION_REASONS = {"meeting", "task_switch", "end_of_day", "break", "project_switch", "other"}
RESOURCE_KINDS = {"url", "file", "folder", "document", "ai_conversation", "workspace"}


def parse_work_sessions(work, memories):
    """Validate exported work sessions, their resources, and their memory links."""
    types = {str(uuid.UUID(row["id"])): row.get("memory_type", "content") for row in memories}
    sessions = set()
    for row in work["sessions"]:
        memory_id = str(uuid.UUID(row["memory_id"]))
        if (types.get(memory_id) != "session" or memory_id in sessions
                or not isinstance(row.get("objective"), str) or not 1 <= len(row["objective"]) <= 2000
                or row.get("checkpoint_reason") not in SESSION_REASONS
                or any(not isinstance(row.get(key), list) or not all(isinstance(value, str) for value in row[key])
                       for key in ("completed", "open_questions", "unresolved_problems", "next_steps"))):
            raise ValueError("Invalid work session record")
        timestamp(row["started_at"])
        if row.get("ended_at"):
            timestamp(row["ended_at"])
        sessions.add(memory_id)
    for row in work["resources"]:
        value = row.get("value")
        if (str(uuid.UUID(row["session_id"])) not in sessions or row.get("kind") not in RESOURCE_KINDS
                or not isinstance(value, str) or not 1 <= len(value) <= 4000
                or (row["kind"] in ("url", "ai_conversation") and not value.lower().startswith(("http://", "https://")))):
            raise ValueError("Invalid session resource")
    for row in work["links"]:
        if (str(uuid.UUID(row["session_id"])) not in sessions or str(uuid.UUID(row["memory_id"])) not in types
                or row.get("role") not in {"worked_on", "decided", "referenced"}):
            raise ValueError("Invalid session link")


def parse_memory_model(memories, typed_rows):
    """Validate memory types, temporal fields, supersession, and typed detail rows."""
    by_id = {}
    for row in memories:
        memory_id = str(uuid.UUID(row["id"]))
        memory_type = row.get("memory_type", "content")
        currency = row.get("currency", "current")
        open_state = row.get("open_state")
        if (memory_type not in MEMORY_TYPES or currency not in CURRENCIES
                or (memory_type != "content" and row.get("kind") != "note")
                or (memory_type in OPEN_TYPES) != (open_state is not None)
                or open_state not in (None, "open", "resolved")):
            raise ValueError("Invalid memory type or temporal status")
        for field in ("valid_from", "valid_to"):
            if row.get(field):
                timestamp(row[field])
        by_id[memory_id] = row
    successor = {}
    for memory_id, row in by_id.items():
        if row.get("superseded_by"):
            newer = str(uuid.UUID(row["superseded_by"]))
            if newer == memory_id or newer not in by_id:
                raise ValueError("Invalid supersession reference")
            successor[memory_id] = newer
    for start in successor:
        cursor, seen = start, set()
        while cursor in successor:
            if cursor in seen:
                raise ValueError("Supersession cycle")
            seen.add(cursor)
            cursor = successor[cursor]
    details = {}
    for memory_type, rows in typed_rows.items():
        if len(rows) > MAX_RECORDS:
            raise ValueError(f"Too many {memory_type} records")
        for row in rows:
            memory_id = str(uuid.UUID(row["memory_id"]))
            owner = by_id.get(memory_id)
            if owner is None or owner.get("memory_type", "content") != memory_type or memory_id in details:
                raise ValueError(f"Invalid {memory_type} record")
            if any(not isinstance(row.get(column, []), list) for column in JSON_COLUMNS & set(row)):
                raise ValueError(f"Invalid {memory_type} record")
            for column in TIME_COLUMNS & set(row):
                if row[column]:
                    timestamp(row[column])
            details[memory_id] = row
    missing = [memory_id for memory_id, row in by_id.items()
               if row.get("memory_type", "content") in TYPED_COLUMNS and memory_id not in details]
    if missing:
        raise ValueError("Typed memory is missing its details")
    return details


def parse_context(relationships, annotations, memories, contents):
    """Validate cross-memory context before any account records are written."""
    if len(relationships) > MAX_RECORDS * 10 or len(annotations) > MAX_RECORDS * 20:
        raise ValueError("Too many context records")
    memory_ids = {str(uuid.UUID(row["id"])) for row in memories}
    if len(memory_ids) != len(memories):
        raise ValueError("Duplicate memory ID")
    content_owners = {str(uuid.UUID(row["id"])): str(uuid.UUID(row["memory_id"])) for row in contents}
    if len(content_owners) != len(contents):
        raise ValueError("Duplicate content ID")
    seen = set()
    for row in relationships:
        relation_id = str(uuid.UUID(row["id"]))
        first, second = str(uuid.UUID(row["from_memory_id"])), str(uuid.UUID(row["to_memory_id"]))
        if (relation_id in seen or first not in memory_ids or second not in memory_ids or first == second
                or row.get("relation_type") not in RELATION_TYPES
                or row.get("provenance") not in {"manual", "reviewed_ai"}
                or not isinstance(row.get("explanation"), str)
                or not 1 <= len(row["explanation"]) <= 2000):
            raise ValueError("Invalid relationship record")
        for field in ("valid_from", "valid_to"):
            if row.get(field):
                timestamp(row[field])
        seen.add(relation_id)
    seen.clear()
    for row in annotations:
        annotation_id = str(uuid.UUID(row["id"]))
        memory_id = str(uuid.UUID(row["memory_id"]))
        content_id = str(uuid.UUID(row["content_id"])) if row.get("content_id") else None
        kind = row.get("location_kind")
        start, end = row.get("start_offset"), row.get("end_offset")
        page = row.get("page_number")
        if (annotation_id in seen or memory_id not in memory_ids
                or (kind == "note" and (content_id is not None or page is not None))
                or (kind == "content" and (not content_id or content_owners.get(content_id) != memory_id))
                or kind not in {"note", "content"}
                or type(start) is not int or type(end) is not int or start < 0 or end <= start
                or (page is not None and (type(page) is not int or page <= 0))
                or not isinstance(row.get("source_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"])
                or not isinstance(row.get("quote"), str) or not 1 <= len(row["quote"]) <= 2000
                or not isinstance(row.get("note"), str) or len(row["note"]) > 2000):
            raise ValueError("Invalid annotation record")
        seen.add(annotation_id)
    for row in [*relationships, *annotations]:
        for field in ("created_at", "updated_at"):
            if row.get(field):
                timestamp(row[field])
    return {"relationships": relationships, "annotations": annotations}


class BookmarkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            attributes = dict(attrs)
            self.current = {"source_uri": attributes.get("href", ""),
                            "add_date": attributes.get("add_date"), "title": ""}

    def handle_data(self, data):
        if self.current is not None:
            self.current["title"] += data

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.current is not None:
            self.items.append(self.current)
            self.current = None


def read_jsonl(archive: ZipFile, name: str) -> list[dict]:
    rows = []
    for line in archive.read(name).decode("utf-8").splitlines():
        if line.strip():
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Invalid {name} record")
            rows.append(value)
    return rows


def parse_export(raw: bytes):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_RECORDS * 4 + 11 or sum(info.file_size for info in infos) > MAX_EXPANDED_BYTES:
                raise ValueError("Export exceeds import limits")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or any(
                name.startswith("/") or ".." in PurePosixPath(name).parts for name in names
            ):
                raise ValueError("Unsafe export paths")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != "contextos-account-export" or manifest.get("version") not in set(range(1, EXPORT_VERSION + 1)):
                raise ValueError("Unsupported export version")
            memories = read_jsonl(archive, "memories.jsonl")
            contents = read_jsonl(archive, "contents.jsonl")
            passages = read_jsonl(archive, "passages.jsonl") if "passages.jsonl" in names else []
            assets = read_jsonl(archive, "assets.jsonl")
            has_context = manifest["version"] >= 3
            if has_context and not {"relationships.jsonl", "annotations.jsonl"}.issubset(names):
                raise ValueError("Missing context records")
            relationships = read_jsonl(archive, "relationships.jsonl") if has_context else []
            annotations = read_jsonl(archive, "annotations.jsonl") if has_context else []
            typed_rows = {}
            if manifest["version"] >= 4:
                for memory_type, file in TYPED_FILES.items():
                    if f"{file}.jsonl" not in names:
                        raise ValueError("Missing typed memory records")
                    typed_rows[memory_type] = read_jsonl(archive, f"{file}.jsonl")
                    if manifest.get(f"{memory_type}_count") != len(typed_rows[memory_type]):
                        raise ValueError("Typed memory counts do not match")
            elif any(row.get("memory_type", "content") != "content" for row in memories):
                raise ValueError("Typed memories need export version 4")
            details = parse_memory_model(memories, typed_rows)
            packets, packet_items = [], []
            if manifest["version"] >= 5:
                if not {"context_packets.jsonl", "context_packet_items.jsonl"}.issubset(names):
                    raise ValueError("Missing context packet records")
                packets = read_jsonl(archive, "context_packets.jsonl")
                packet_items = read_jsonl(archive, "context_packet_items.jsonl")
                if (manifest.get("context_packet_count") != len(packets)
                        or manifest.get("context_packet_item_count") != len(packet_items)):
                    raise ValueError("Context packet counts do not match")
                parse_packets(packets, packet_items, memories)
            work = {"sessions": [], "resources": [], "links": []}
            if manifest["version"] >= 6:
                for key, file in (("sessions", "work_sessions"), ("resources", "session_resources"), ("links", "session_memories")):
                    if f"{file}.jsonl" not in names:
                        raise ValueError("Missing work session records")
                    work[key] = read_jsonl(archive, f"{file}.jsonl")
                if (manifest.get("work_session_count") != len(work["sessions"])
                        or manifest.get("session_resource_count") != len(work["resources"])
                        or manifest.get("session_memory_count") != len(work["links"])):
                    raise ValueError("Work session counts do not match")
                parse_work_sessions(work, memories)
            if has_context and (manifest.get("relationship_count") != len(relationships)
                    or manifest.get("annotation_count") != len(annotations)):
                raise ValueError("Context counts do not match")
            organization = {}
            for entity, (_, join_table, foreign_key, maximum) in TABLES.items():
                definitions = read_jsonl(archive, f"{entity}.jsonl") if f"{entity}.jsonl" in names else []
                assignment_file = {"projects": "memory_projects.jsonl", "collections": "collection_memories.jsonl", "tags": "memory_tags.jsonl"}[entity]
                assignments = read_jsonl(archive, assignment_file) if assignment_file in names else []
                if len(definitions) > MAX_RECORDS or len(assignments) > MAX_RECORDS * 10:
                    raise ValueError(f"Too many {entity} records")
                ids = {}
                normalized_names = set()
                for definition in definitions:
                    identifier = str(uuid.UUID(definition["id"]))
                    name = cleaned_name(definition["name"], maximum)
                    if identifier in ids or name.casefold() in normalized_names:
                        raise ValueError(f"Duplicate {entity} definition")
                    ids[identifier] = name
                    normalized_names.add(name.casefold())
                per_memory = {}
                seen_assignments = set()
                for assignment in assignments:
                    memory_id = str(uuid.UUID(assignment["memory_id"]))
                    entity_id = str(uuid.UUID(assignment[foreign_key]))
                    if entity_id not in ids or (memory_id, entity_id) in seen_assignments:
                        raise ValueError(f"Invalid {entity} assignment")
                    seen_assignments.add((memory_id, entity_id))
                    per_memory.setdefault(memory_id, []).append(ids[entity_id])
                organization[entity] = {"names": list(ids.values()), "assignments": per_memory, "ids": ids}
                count_key, assignment_key = {"projects": ("project_count", "assignment_count"),
                                             "collections": ("collection_count", "collection_assignment_count"),
                                             "tags": ("tag_count", "tag_assignment_count")}[entity]
                if (count_key in manifest and manifest[count_key] != len(definitions)) or (
                    assignment_key in manifest and manifest[assignment_key] != len(assignments)):
                    raise ValueError(f"{entity} counts do not match")
            if (len(memories) > MAX_RECORDS or len(contents) > MAX_RECORDS * 5 or
                len(assets) > MAX_RECORDS or len(passages) > MAX_RECORDS * 200 or
                any(manifest.get(key) != count for key, count in (
                    ("memory_count", len(memories)), ("content_count", len(contents)),
                    ("asset_count", len(assets))))):
                raise ValueError("Export counts do not match")
            if "passage_count" in manifest and manifest["passage_count"] != len(passages):
                raise ValueError("Passage counts do not match")
            originals = {}
            for asset in assets:
                path = asset["path"]
                if path != f"originals/{uuid.UUID(asset['id'])}":
                    raise ValueError("Invalid original path")
                info = archive.getinfo(path)
                limit = (50 * 1024 * 1024 if asset.get("mime_type") == "application/pdf" else
                         25 * 1024 * 1024 if asset.get("mime_type") == DOCX_MIME else
                         20 * 1024 * 1024 if asset.get("role") == "screenshot" or asset.get("mime_type", "").startswith("image/") else
                         10 * 1024 * 1024)
                if info.file_size > limit:
                    raise ValueError("Original exceeds its size limit")
                body = archive.read(path)
                if len(body) != asset["byte_size"] or hashlib.sha256(body).hexdigest() != asset["sha256"]:
                    raise ValueError("Original checksum mismatch")
                originals[asset["id"]] = body
            context = parse_context(relationships, annotations, memories, contents)
            context["details"] = details
            context["packets"], context["packet_items"] = packets, packet_items
            context["work"] = work
            # Keyed by the archive's own ID spelling, matching how imported memories are mapped.
            context["supersessions"] = {row["id"]: row["superseded_by"]
                                        for row in memories if row.get("superseded_by")}
            return memories, contents, passages, assets, originals, organization, context
    except (BadZipFile, KeyError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise HTTPException(422, detail=f"Invalid Context OS export: {exc}") from exc


def timestamp(value, default=None):
    if not value:
        return default or datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Date needs a timezone")
    return parsed


def add_organization(db, account_id, memory_id, entity: str, names: list[str]) -> None:
    table, join_table, foreign_key, _ = TABLES[entity]
    for name in names:
        db.execute(f"INSERT INTO {table} (id, account_id, name) VALUES (%s, %s, %s) "
                   "ON CONFLICT (account_id, lower(name)) DO NOTHING",
                   (uuid.uuid4(), account_id, name))
        item = db.execute(f"SELECT id FROM {table} WHERE account_id = %s AND lower(name) = lower(%s)",
                          (account_id, name)).fetchone()
        if memory_id is not None:
            db.execute(f"INSERT INTO {join_table} (account_id, memory_id, {foreign_key}) "
                       "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (account_id, memory_id, item["id"]))


def insert_details(db, account_id, memory_id, memory_type, details, project_names):
    """Restore one typed memory's detail row, remapping a project scope to this account's project."""
    values = {}
    for column in TYPED_COLUMNS[memory_type]:
        if column not in details:
            continue
        value = details[column]
        if column in JSON_COLUMNS:
            value = json.dumps(value)
        elif column in TIME_COLUMNS:
            value = timestamp(value) if value else None
        values[column] = value
    if details.get("scope") == "project":
        name = project_names.get(str(details.get("scope_ref")))
        project = db.execute("SELECT id FROM projects WHERE account_id = %s AND lower(name) = lower(%s)",
                             (account_id, name)).fetchone() if name else None
        if project is None:
            raise ValueError("Project-scoped item refers to a missing project")
        values["scope_ref"] = str(project["id"])
    columns = ", ".join(["memory_id", "account_id", *values])
    placeholders = ", ".join(["%s"] * (len(values) + 2))
    try:
        with db.transaction():
            db.execute(f"INSERT INTO {TYPED_TABLES[TYPED_FILES[memory_type]]} ({columns}) VALUES ({placeholders})",
                       (memory_id, account_id, *values.values()))
    except (psycopg.errors.IntegrityError, psycopg.errors.DataError) as exc:
        raise ValueError(f"Invalid {memory_type} details") from exc


def import_record(account_id, row, contents, passages, assets, originals, organization=None,
                  details=None, project_names=None):
    organization = organization or {"projects": [], "collections": [], "tags": []}
    kind = row["kind"]
    memory_type = row.get("memory_type", "content")
    open_state = row.get("open_state")
    if memory_type in TYPED_COLUMNS and details is None:
        raise ValueError("Typed memory is missing its details")
    if kind not in {"note", "link", "document", "web_page", "snippet", "image", "pdf"}:
        raise ValueError("Unsupported memory type")
    title = clean_title(row["title"])
    if len(title) > 240:
        raise ValueError("Title too long")
    note = row.get("user_note") or ""
    if len(note) > 20000:
        raise ValueError("Note too long")
    uri = row.get("source_uri")
    domain = source_domain(kind, uri) if kind in {"note", "link", "web_page", "snippet"} else None
    if kind in {"document", "image", "pdf"} and uri:
        raise ValueError("Uploaded files cannot have a source URL")
    if kind in {"document", "image", "pdf"} and (len(assets) != 1 or assets[0]["role"] != "original"):
        raise ValueError("Uploaded file needs one original")
    if kind == "pdf" and (assets[0]["mime_type"] != "application/pdf" or
                           not originals[assets[0]["id"]].startswith(b"%PDF-")):
        raise ValueError("Invalid PDF original")
    if kind == "document":
        mime_type = assets[0]["mime_type"]
        if mime_type not in {"text/plain", "text/markdown", DOCX_MIME}:
            raise ValueError("Unsupported document original")
        if mime_type == DOCX_MIME:
            try:
                extract_docx(originals[assets[0]["id"]])
            except PermanentExtractionError as exc:
                raise ValueError(f"Invalid DOCX original ({exc.code})") from exc
    if kind == "image":
        mime_type = assets[0]["mime_type"]
        if mime_type not in {"image/png", "image/jpeg", "image/webp"} or not valid_image(originals[assets[0]["id"]], mime_type):
            raise ValueError("Invalid image original")
    if kind == "web_page" and (len(assets) > 1 or any(asset["role"] != "screenshot" for asset in assets)):
        raise ValueError("Web page assets must be a single screenshot")
    if kind == "web_page" and row.get("capture_method", "browser") not in {"browser", "manual"}:
        raise ValueError("Invalid page capture method")
    if kind != "web_page" and row.get("capture_method", "browser") not in {"browser", "manual", "desktop"}:
        raise ValueError("Invalid capture method")
    if row.get("capture_context") is not None and not isinstance(row["capture_context"], dict):
        raise ValueError("Invalid capture provenance")
    if kind == "web_page" and row.get("source_image_uri"):
        image_url = urlsplit(row["source_image_uri"])
        if image_url.scheme not in {"http", "https"} or not image_url.hostname or len(row["source_image_uri"]) > 2048:
            raise ValueError("Invalid source image URL")
    if kind in {"note", "link", "snippet"} and assets:
        raise ValueError("This memory type cannot include files")
    if kind == "snippet":
        active = [content for content in contents if content.get("provenance") == "user" and content.get("is_active")]
        if (len(active) != 1 or not isinstance(active[0].get("body"), str) or
            not active[0]["body"].strip() or len(active[0]["body"].encode("utf-8")) > 2 * 1024 * 1024):
            raise ValueError("Snippet needs one active pasted text version under 2 MiB")
    memory_id = uuid.uuid4()
    keys = []
    try:
        with connection() as db:
            if kind == "link":
                duplicate = db.execute("SELECT id FROM memories WHERE account_id = %s AND kind = 'link' AND source_uri = %s LIMIT 1",
                                       (account_id, uri)).fetchone()
            elif kind == "note":
                duplicate = db.execute("""SELECT id FROM memories WHERE account_id = %s AND kind = 'note'
                    AND title = %s AND user_note = %s AND memory_type = %s LIMIT 1""",
                    (account_id, title, note, memory_type)).fetchone()
            elif kind == "snippet":
                active_hash = next(content["content_sha256"] for content in contents
                                   if content.get("provenance") == "user" and content.get("is_active"))
                duplicate = db.execute("""SELECT m.id FROM memories m JOIN memory_contents c ON c.memory_id = m.id
                    WHERE m.account_id = %s AND m.kind = 'snippet' AND m.title = %s AND m.user_note = %s
                    AND c.provenance = 'user' AND c.is_active AND c.content_sha256 = %s LIMIT 1""",
                    (account_id, title, note, active_hash)).fetchone()
            elif kind in {"document", "image", "pdf"}:
                duplicate = db.execute("""SELECT m.id FROM memories m JOIN memory_assets a ON a.memory_id = m.id
                    WHERE m.account_id = %s AND m.kind = %s AND a.sha256 = %s LIMIT 1""",
                    (account_id, kind, assets[0]["sha256"])).fetchone()
            else:
                source_content = next((item["content_sha256"] for item in contents if item.get("provenance") == "source" and item.get("is_active")), None)
                duplicate = db.execute("""SELECT m.id FROM memories m LEFT JOIN memory_contents c
                    ON c.memory_id = m.id AND c.provenance = 'source' AND c.is_active
                    WHERE m.account_id = %s AND m.kind = 'web_page' AND m.source_uri = %s
                    AND m.user_note = %s AND c.content_sha256 IS NOT DISTINCT FROM %s LIMIT 1""",
                    (account_id, uri, note, source_content)).fetchone()
            if duplicate:
                for entity, names in organization.items():
                    add_organization(db, account_id, duplicate["id"], entity, names)
                existing_contents = db.execute("""SELECT id, provenance, version, content_sha256
                    FROM memory_contents WHERE account_id = %s AND memory_id = %s""",
                    (account_id, duplicate["id"])).fetchall()
                content_ids = {source["id"]: target["id"] for source in contents for target in existing_contents
                    if source["provenance"] == target["provenance"]
                    and source["version"] == target["version"]
                    and source["content_sha256"] == target["content_sha256"]}
                return "duplicate", str(duplicate["id"]), content_ids
            has_extracted = any(c.get("provenance") == "extracted" and c.get("is_active") for c in contents)
            status = (row.get("status", "partial") if kind == "web_page" else
                      row.get("status", "ready") if kind in {"document", "pdf", "image"} and has_extracted else
                      "pending" if kind in {"document", "pdf", "image"} else "ready")
            if status not in {"pending", "ready", "partial"}:
                status = "pending" if kind == "web_page" and row.get("capture_method") == "manual" else "partial"
            db.execute("""INSERT INTO memories (id, account_id, kind, title, source_uri, source_domain,
                captured_at, published_at, status, user_note, capture_reason, capture_method,
                source_author, source_image_uri, created_at, updated_at,
                memory_type, open_state, currency, valid_from, valid_to, capture_context)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (memory_id, account_id, kind, title, uri, domain, timestamp(row.get("captured_at")),
                 timestamp(row["published_at"]) if row.get("published_at") else None,
                 status,
                 note, row.get("capture_reason") if kind in {"web_page", "pdf"} else None,
                 row.get("capture_method", "browser") if kind == "web_page" else
                 ("desktop" if row.get("capture_method") == "desktop" else "browser"),
                 row.get("source_author") if kind == "web_page" else None,
                 row.get("source_image_uri") if kind == "web_page" else None,
                 timestamp(row.get("created_at")), timestamp(row.get("updated_at")),
                 memory_type, open_state, row.get("currency", "current"),
                 timestamp(row["valid_from"]) if row.get("valid_from") else None,
                 timestamp(row["valid_to"]) if row.get("valid_to") else None,
                 json.dumps(row["capture_context"]) if row.get("capture_context") else None))
            if memory_type in TYPED_COLUMNS:
                insert_details(db, account_id, memory_id, memory_type, details, project_names or {})
            for asset in assets:
                asset_id = uuid.uuid4()
                key = object_key(account_id, memory_id, asset_id)
                keys.append(key)
                body = originals[asset["id"]]
                target = path_for(key)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                db.execute("""INSERT INTO memory_assets (id, account_id, memory_id, role, object_key,
                    mime_type, byte_size, sha256, source_filename, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (asset_id, account_id, memory_id, asset["role"], key, asset["mime_type"],
                     asset["byte_size"], asset["sha256"], asset.get("source_filename"),
                     timestamp(asset.get("created_at"))))
            content_ids = {}
            for content in contents:
                body = content["body"]
                if hashlib.sha256(body.encode("utf-8")).hexdigest() != content["content_sha256"]:
                    raise ValueError("Content checksum mismatch")
                content_id = uuid.uuid4()
                content_ids[content["id"]] = content_id
                db.execute("""INSERT INTO memory_contents (id, account_id, memory_id, version, provenance,
                    body, content_sha256, processor_version, status, is_active, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (content_id, account_id, memory_id, content["version"], content["provenance"],
                     body, content["content_sha256"], content.get("processor_version"),
                     content["status"], content["is_active"], timestamp(content.get("created_at"))))
            for passage in passages:
                if passage["content_id"] not in content_ids:
                    raise ValueError("Passage refers to missing content")
                db.execute("""INSERT INTO content_passages (id, account_id, memory_id, content_id,
                    ordinal, body, page_number, section_label, start_offset, end_offset)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (uuid.uuid4(), account_id, memory_id, content_ids[passage["content_id"]],
                     passage["ordinal"], passage["body"], passage.get("page_number"),
                     passage.get("section_label"), passage.get("start_offset"), passage.get("end_offset")))
            if kind == "pdf" and not any(c.get("provenance") == "extracted" and c.get("is_active") for c in contents):
                db.execute("""INSERT INTO extraction_jobs (id, account_id, memory_id, job_type)
                    VALUES (%s, %s, %s, 'extract_pdf')""", (uuid.uuid4(), account_id, memory_id))
            if kind == "document" and not any(c.get("provenance") == "extracted" and c.get("is_active") for c in contents):
                job_type = "extract_docx" if assets[0]["mime_type"] == DOCX_MIME else "extract_text"
                db.execute("""INSERT INTO extraction_jobs (id, account_id, memory_id, job_type)
                    VALUES (%s, %s, %s, %s)""", (uuid.uuid4(), account_id, memory_id, job_type))
            if kind == "image" and not has_extracted:
                db.execute("""INSERT INTO extraction_jobs (id, account_id, memory_id, job_type)
                    VALUES (%s, %s, %s, 'extract_image')""", (uuid.uuid4(), account_id, memory_id))
            if kind == "web_page" and row.get("capture_method") == "manual" and status == "pending":
                db.execute("""INSERT INTO extraction_jobs (id, account_id, memory_id, job_type)
                    VALUES (%s, %s, %s, 'fetch_url')""", (uuid.uuid4(), account_id, memory_id))
            for entity, names in organization.items():
                add_organization(db, account_id, memory_id, entity, names)
    except BaseException:
        for key in keys:
            delete(key)
        raise
    return "imported", str(memory_id), content_ids


def restore_context(account_id, context, memory_map, content_map):
    restored = {"relationships": 0, "annotations": 0, "supersessions": 0, "context_packets": 0, "work_sessions": 0,
                "context_skipped": 0}
    with connection() as db:
        for row in context["relationships"]:
            first = memory_map.get(row["from_memory_id"])
            second = memory_map.get(row["to_memory_id"])
            if not first or not second or first == second:
                restored["context_skipped"] += 1
                continue
            existing = db.execute("""SELECT 1 FROM memory_relationships WHERE account_id = %s
                AND from_memory_id = %s AND to_memory_id = %s AND relation_type = %s
                AND explanation = %s AND provenance = %s""",
                (account_id, first, second, row["relation_type"], row["explanation"],
                 row["provenance"])).fetchone()
            if existing:
                continue
            db.execute("""INSERT INTO memory_relationships(id, account_id, from_memory_id,
                to_memory_id, relation_type, explanation, provenance, created_at, updated_at,
                valid_from, valid_to)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (uuid.uuid4(), account_id, first, second, row["relation_type"], row["explanation"],
                 row["provenance"], timestamp(row.get("created_at")), timestamp(row.get("updated_at")),
                 timestamp(row["valid_from"]) if row.get("valid_from") else None,
                 timestamp(row["valid_to"]) if row.get("valid_to") else None))
            restored["relationships"] += 1
        for row in context["annotations"]:
            memory_id = memory_map.get(row["memory_id"])
            content_id = content_map.get(row["content_id"]) if row.get("content_id") else None
            if not memory_id or (row["location_kind"] == "content" and not content_id):
                restored["context_skipped"] += 1
                continue
            existing = db.execute("""SELECT 1 FROM memory_annotations WHERE account_id = %s
                AND memory_id = %s AND content_id IS NOT DISTINCT FROM %s::uuid
                AND location_kind = %s AND source_sha256 = %s AND start_offset = %s
                AND end_offset = %s AND quote = %s AND page_number IS NOT DISTINCT FROM %s::int
                AND note = %s""",
                (account_id, memory_id, content_id, row["location_kind"], row["source_sha256"],
                 row["start_offset"], row["end_offset"], row["quote"], row.get("page_number"),
                 row["note"])).fetchone()
            if existing:
                continue
            db.execute("""INSERT INTO memory_annotations(id, account_id, memory_id, content_id,
                location_kind, source_sha256, start_offset, end_offset, quote, page_number,
                note, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (uuid.uuid4(), account_id, memory_id, content_id, row["location_kind"],
                 row["source_sha256"], row["start_offset"], row["end_offset"], row["quote"],
                 row.get("page_number"), row["note"], timestamp(row.get("created_at")),
                 timestamp(row.get("updated_at"))))
            restored["annotations"] += 1
        for older, newer in context.get("supersessions", {}).items():
            target_old, target_new = memory_map.get(older), memory_map.get(newer)
            if not target_old or not target_new or target_old == target_new:
                restored["context_skipped"] += 1
                continue
            current = db.execute("SELECT superseded_by FROM memories WHERE id = %s AND account_id = %s FOR UPDATE",
                                 (target_old, account_id)).fetchone()
            if current is None or current["superseded_by"] is not None:
                continue
            # Never link into a cycle with supersessions already in this account.
            cursor, seen, cycle = target_new, set(), False
            while cursor is not None and str(cursor) not in seen:
                if str(cursor) == str(target_old):
                    cycle = True
                    break
                seen.add(str(cursor))
                step = db.execute("SELECT superseded_by FROM memories WHERE id = %s AND account_id = %s",
                                  (cursor, account_id)).fetchone()
                cursor = step["superseded_by"] if step else None
            if cycle:
                restored["context_skipped"] += 1
                continue
            db.execute("""UPDATE memories SET superseded_by = %s, currency = 'superseded'
                WHERE id = %s AND account_id = %s""", (target_new, target_old, account_id))
            restored["supersessions"] += 1
        work = context.get("work", {"sessions": [], "resources": [], "links": []})
        for row in work["sessions"]:
            target = memory_map.get(row["memory_id"])
            if not target or db.execute("SELECT 1 FROM memory_sessions WHERE memory_id = %s", (target,)).fetchone():
                continue
            project = db.execute("SELECT id FROM projects WHERE account_id = %s AND lower(name) = lower(%s)",
                                 (account_id, row.get("project_name"))).fetchone() if row.get("project_name") else None
            started = timestamp(row["started_at"])
            ended = timestamp(row["ended_at"]) if row.get("ended_at") else None
            db.execute("""INSERT INTO memory_sessions (memory_id, account_id, project_id, objective, purpose, started_at, ended_at,
                checkpoint_reason, summary, completed, open_questions, unresolved_problems, next_steps, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (target, account_id, project["id"] if project else None, row["objective"], row.get("purpose") or "",
                 started, ended if ended is None or ended >= started else started, row["checkpoint_reason"],
                 row.get("summary") or "", *(json.dumps(row[key]) for key in ("completed", "open_questions",
                 "unresolved_problems", "next_steps")), timestamp(row.get("created_at")), timestamp(row.get("updated_at"))))
            for resource in (item for item in work["resources"] if item["session_id"] == row["memory_id"]):
                db.execute("""INSERT INTO session_resources (id, account_id, session_id, kind, value, title, ordinal)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""", (uuid.uuid4(), account_id, target, resource["kind"],
                    resource["value"], (resource.get("title") or "")[:240], int(resource.get("ordinal") or 0)))
            for link in (item for item in work["links"] if item["session_id"] == row["memory_id"]):
                linked = memory_map.get(link["memory_id"])
                if not linked or linked == target:
                    restored["context_skipped"] += 1
                    continue
                db.execute("""INSERT INTO session_memories (account_id, session_id, memory_id, role) VALUES (%s, %s, %s, %s)
                    ON CONFLICT DO NOTHING""", (account_id, target, linked, link["role"]))
            restored["work_sessions"] += 1
        # Packets import as drafts: approval (and its secret check) belongs to the receiving account.
        for packet in context.get("packets", []):
            created = timestamp(packet.get("created_at"))
            if db.execute("""SELECT 1 FROM context_packets WHERE account_id = %s AND objective = %s AND created_at = %s""",
                          (account_id, packet["objective"], created)).fetchone():
                continue
            project = db.execute("SELECT id FROM projects WHERE account_id = %s AND lower(name) = lower(%s)",
                                 (account_id, packet.get("project_name"))).fetchone() if packet.get("project_name") else None
            packet_id = uuid.uuid4()
            db.execute("""INSERT INTO context_packets (id, account_id, project_id, objective, mode, destination, token_budget,
                estimated_tokens, include_history, include_proposals, active_context, created_via, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (packet_id, account_id, project["id"] if project else None, packet["objective"], packet["mode"],
                 packet["destination"], packet["token_budget"], max(0, int(packet.get("estimated_tokens") or 0)),
                 bool(packet.get("include_history")), bool(packet.get("include_proposals")),
                 json.dumps(packet["active_context"]) if packet.get("active_context") else None,
                 packet.get("created_via") if packet.get("created_via") in ("web", "token") else "web",
                 created, timestamp(packet.get("updated_at"))))
            for item in (row for row in context.get("packet_items", []) if row["packet_id"] == packet["id"]):
                memory_id = memory_map.get(item["memory_id"])
                if not memory_id:
                    restored["context_skipped"] += 1
                    continue
                db.execute("""INSERT INTO context_packet_items (id, account_id, packet_id, section, memory_id, page_number,
                    title, text, included, exclusion_reason, user_edited, reason, trust_label, score, estimated_tokens, ordinal)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (uuid.uuid4(), account_id, packet_id, item["section"], memory_id, item.get("page_number"), item["title"],
                     item["text"], item["included"], item.get("exclusion_reason"), bool(item.get("user_edited")),
                     item["reason"], item["trust_label"], float(item.get("score") or 0),
                     max(0, int(item.get("estimated_tokens") or 0)), item["ordinal"]))
            restored["context_packets"] += 1
    return restored


@router.post("/import")
async def import_data(request: Request, format: str = Query(pattern="^(contextos|bookmarks)$"),
                      session: dict = Depends(write_session)):
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_IMPORT_BYTES:
            raise HTTPException(413, detail="Import exceeds 60 MiB")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(422, detail="Import is empty")
    if format == "contextos":
        memories, contents, passages, assets, originals, organization, context = parse_export(raw)
    else:
        try:
            parser = BookmarkParser()
            parser.feed(raw.decode("utf-8-sig"))
        except UnicodeError as exc:
            raise HTTPException(422, detail="Bookmarks must use UTF-8") from exc
        if len(parser.items) > MAX_RECORDS:
            raise HTTPException(413, detail="Too many bookmarks")
        memories = []
        for item in parser.items:
            try:
                captured = datetime.fromtimestamp(int(item["add_date"]), timezone.utc).isoformat()
            except (ValueError, TypeError, OverflowError, OSError):
                captured = None
            memories.append({"id": str(uuid.uuid4()), "kind": "link", "title": item["title"].strip() or item["source_uri"],
                             "source_uri": item["source_uri"], "captured_at": captured})
        contents, passages, assets, originals = [], [], [], {}
        organization = {entity: {"names": [], "assignments": {}} for entity in TABLES}
        context = {"relationships": [], "annotations": [], "details": {}, "supersessions": {}}
    content_by_memory = {}
    passage_by_memory = {}
    asset_by_memory = {}
    for row in contents:
        content_by_memory.setdefault(row.get("memory_id"), []).append(row)
    for row in passages:
        passage_by_memory.setdefault(row.get("memory_id"), []).append(row)
    for row in assets:
        asset_by_memory.setdefault(row.get("memory_id"), []).append(row)
    memory_ids = {row.get("id") for row in memories}
    if format == "contextos" and (set(content_by_memory) | set(passage_by_memory) | set(asset_by_memory)) - memory_ids:
        raise HTTPException(422, detail="Export has unowned content or assets")
    for entity, group in organization.items():
        if set(group["assignments"]) - memory_ids:
            raise HTTPException(422, detail=f"Export has unowned {entity} assignments")
    with connection() as db:
        for entity, group in organization.items():
            add_organization(db, session["account_id"], None, entity, group["names"])
    report = {"imported": 0, "duplicates": 0, "failed": 0, "items": []}
    memory_map = {}
    content_map = {}
    for index, row in enumerate(memories):
        try:
            state, target_id, target_contents = import_record(session["account_id"], row,
                content_by_memory.get(row["id"], []), passage_by_memory.get(row["id"], []),
                asset_by_memory.get(row["id"], []), originals,
                {entity: group["assignments"].get(row["id"], []) for entity, group in organization.items()},
                context["details"].get(str(uuid.UUID(str(row["id"])))), organization["projects"].get("ids", {}))
            memory_map[row["id"]] = target_id
            content_map.update(target_contents)
        except (ValueError, KeyError, TypeError, HTTPException, UnicodeError) as exc:
            state, target_id = "failed", None
            error = exc.detail if isinstance(exc, HTTPException) else str(exc)
        report[{"imported": "imported", "duplicate": "duplicates", "failed": "failed"}[state]] += 1
        report["items"].append({"index": index, "source_id": row.get("id"), "status": state,
                                "memory_id": target_id, **({"reason": error[:200]} if state == "failed" else {})})
    report.update(restore_context(session["account_id"], context, memory_map, content_map))
    return {"data": report, "error": None}
