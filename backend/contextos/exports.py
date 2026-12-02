"""Private account export of source records, content, and originals."""

import json
import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import FileResponse

from .auth import current_session
from .database import connection
from .storage import path_for

router = APIRouter(prefix="/v1", tags=["export"])
EXPORT_ROOT = Path(__file__).resolve().parents[2] / "data" / "exports"
EXPORT_VERSION = 6
# Archive file name -> detail table for typed memories (added in version 4).
TYPED_TABLES = {"decisions": "memory_decisions", "corrections": "memory_corrections",
                "preferences": "memory_preferences"}


def write_jsonl(archive: ZipFile, name: str, records: list[dict]) -> None:
    body = "".join(json.dumps(row, default=str, ensure_ascii=False, separators=(",", ":")) + "\n"
                   for row in records)
    archive.writestr(name, body.encode("utf-8"))


@router.get("/export")
def export_account(background_tasks: BackgroundTasks, session: dict = Depends(current_session)):
    account_id = session["account_id"]
    with connection() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        memories = db.execute(
            "SELECT id, kind, title, source_uri, source_domain, captured_at, published_at, "
            "status, user_note, capture_reason, capture_method, source_author, source_image_uri, created_at, updated_at, "
            "memory_type, open_state, currency, valid_from, valid_to, superseded_by, capture_context "
            "FROM memories WHERE account_id = %s ORDER BY id",
            (account_id,),
        ).fetchall()
        contents = db.execute(
            "SELECT id, memory_id, version, provenance, body, content_sha256, processor_version, "
            "status, is_active, created_at FROM memory_contents WHERE account_id = %s "
            "ORDER BY memory_id, provenance, version", (account_id,),
        ).fetchall()
        passages = db.execute("""SELECT id, memory_id, content_id, ordinal, body, page_number,
            section_label, start_offset, end_offset FROM content_passages WHERE account_id = %s
            ORDER BY memory_id, content_id, ordinal""", (account_id,)).fetchall()
        assets = db.execute(
            "SELECT id, memory_id, role, object_key, mime_type, byte_size, sha256, "
            "source_filename, created_at FROM memory_assets "
            "WHERE account_id = %s AND storage_state = 'stored' ORDER BY memory_id, id",
            (account_id,),
        ).fetchall()
        projects = db.execute(
            "SELECT id, name, created_at FROM projects WHERE account_id = %s ORDER BY id",
            (account_id,),
        ).fetchall()
        assignments = db.execute(
            "SELECT memory_id, project_id FROM memory_projects WHERE account_id = %s ORDER BY memory_id, project_id",
            (account_id,),
        ).fetchall()
        collections = db.execute(
            "SELECT id, name, created_at FROM collections WHERE account_id = %s ORDER BY id", (account_id,),
        ).fetchall()
        collection_assignments = db.execute(
            "SELECT memory_id, collection_id FROM collection_memories WHERE account_id = %s ORDER BY memory_id, collection_id",
            (account_id,),
        ).fetchall()
        tags = db.execute(
            "SELECT id, name, created_at FROM tags WHERE account_id = %s ORDER BY id", (account_id,),
        ).fetchall()
        tag_assignments = db.execute(
            "SELECT memory_id, tag_id FROM memory_tags WHERE account_id = %s ORDER BY memory_id, tag_id",
            (account_id,),
        ).fetchall()
        relationships = db.execute("""SELECT id, from_memory_id, to_memory_id, relation_type,
            explanation, provenance, created_at, updated_at, valid_from, valid_to FROM memory_relationships
            WHERE account_id = %s ORDER BY id""", (account_id,)).fetchall()
        annotations = db.execute("""SELECT id, memory_id, content_id, location_kind, source_sha256,
            start_offset, end_offset, quote, page_number, note, created_at, updated_at
            FROM memory_annotations WHERE account_id = %s ORDER BY id""", (account_id,)).fetchall()
        typed = {name: db.execute(f"SELECT * FROM {table} WHERE account_id = %s ORDER BY memory_id",
                                  (account_id,)).fetchall()
                 for name, table in TYPED_TABLES.items()}
        packets = db.execute("""SELECT p.id, p.objective, p.mode, p.destination, p.token_budget, p.estimated_tokens,
            p.include_history, p.include_proposals, p.status, p.active_context, p.created_via, p.approved_at,
            p.secrets_acknowledged_at, p.created_at, p.updated_at, pr.name AS project_name
            FROM context_packets p LEFT JOIN projects pr ON pr.id = p.project_id AND pr.account_id = p.account_id
            WHERE p.account_id = %s ORDER BY p.id""", (account_id,)).fetchall()
        packet_items = db.execute("""SELECT id, packet_id, section, memory_id, page_number, title, text, included,
            exclusion_reason, user_edited, reason, trust_label, score, estimated_tokens, ordinal
            FROM context_packet_items WHERE account_id = %s ORDER BY packet_id, section, ordinal, id""",
            (account_id,)).fetchall()
        work_sessions = db.execute("""SELECT s.memory_id, pr.name AS project_name, s.objective, s.purpose, s.started_at,
            s.ended_at, s.checkpoint_reason, s.summary, s.completed, s.open_questions, s.unresolved_problems, s.next_steps,
            s.created_at, s.updated_at FROM memory_sessions s
            LEFT JOIN projects pr ON pr.id = s.project_id AND pr.account_id = s.account_id
            WHERE s.account_id = %s ORDER BY s.memory_id""", (account_id,)).fetchall()
        session_resources = db.execute("""SELECT session_id, kind, value, title, ordinal FROM session_resources
            WHERE account_id = %s ORDER BY session_id, ordinal""", (account_id,)).fetchall()
        session_links = db.execute("""SELECT session_id, memory_id, role FROM session_memories
            WHERE account_id = %s ORDER BY session_id, memory_id, role""", (account_id,)).fetchall()
        for rows in typed.values():
            for row in rows:
                row.pop("account_id", None)
                row.pop("memory_type", None)

    EXPORT_ROOT.mkdir(parents=True, exist_ok=True)
    output = EXPORT_ROOT / f"{uuid.uuid4()}.zip"
    try:
        exported_assets = []
        with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            write_jsonl(archive, "memories.jsonl", memories)
            write_jsonl(archive, "contents.jsonl", contents)
            write_jsonl(archive, "passages.jsonl", passages)
            write_jsonl(archive, "projects.jsonl", projects)
            write_jsonl(archive, "memory_projects.jsonl", assignments)
            write_jsonl(archive, "collections.jsonl", collections)
            write_jsonl(archive, "collection_memories.jsonl", collection_assignments)
            write_jsonl(archive, "tags.jsonl", tags)
            write_jsonl(archive, "memory_tags.jsonl", tag_assignments)
            write_jsonl(archive, "relationships.jsonl", relationships)
            write_jsonl(archive, "annotations.jsonl", annotations)
            for name, rows in typed.items():
                write_jsonl(archive, f"{name}.jsonl", rows)
            write_jsonl(archive, "context_packets.jsonl", packets)
            write_jsonl(archive, "context_packet_items.jsonl", packet_items)
            write_jsonl(archive, "work_sessions.jsonl", work_sessions)
            write_jsonl(archive, "session_resources.jsonl", session_resources)
            write_jsonl(archive, "session_memories.jsonl", session_links)
            for asset in assets:
                source = path_for(asset["object_key"])
                archive_path = f"originals/{asset['id']}"
                original = source.read_bytes()
                if hashlib.sha256(original).hexdigest() != asset["sha256"]:
                    raise ValueError("An original asset failed its checksum check")
                archive.writestr(archive_path, original)
                exported_assets.append({
                    key: value for key, value in asset.items() if key != "object_key"
                } | {"path": archive_path})
            write_jsonl(archive, "assets.jsonl", exported_assets)
            archive.writestr("manifest.json", json.dumps({
                "format": "contextos-account-export", "version": EXPORT_VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "memory_count": len(memories), "content_count": len(contents),
                "passage_count": len(passages),
                "asset_count": len(exported_assets),
                "project_count": len(projects), "assignment_count": len(assignments),
                "collection_count": len(collections), "collection_assignment_count": len(collection_assignments),
                "tag_count": len(tags), "tag_assignment_count": len(tag_assignments),
                "relationship_count": len(relationships), "annotation_count": len(annotations),
                "decision_count": len(typed["decisions"]), "correction_count": len(typed["corrections"]),
                "preference_count": len(typed["preferences"]),
                "context_packet_count": len(packets), "context_packet_item_count": len(packet_items),
                "work_session_count": len(work_sessions), "session_resource_count": len(session_resources),
                "session_memory_count": len(session_links),
            }, indent=2).encode("utf-8"))
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    background_tasks.add_task(output.unlink, missing_ok=True)
    return FileResponse(output, filename="contextos-export.zip", media_type="application/zip",
                        background=background_tasks)
