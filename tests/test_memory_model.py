"""Live PostgreSQL tests for typed memories, temporal status, scoped tokens, and export version 4.

Reuses the isolated-schema fixture from test_postgres_api without re-running its tests.
"""

import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZipFile

import psycopg

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:  # run as tests.test_memory_model from the repository root
    from tests import test_postgres_api as base
from backend.contextos.database import connection

FIXTURE = base.PostgresApiTest.__dict__


def future(days=1):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


class MemoryModelTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]

    # Helpers ---------------------------------------------------------------

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def note(self, opener, csrf, title, **extra):
        return self.ok(self.call(opener, "/v1/memories", "POST",
                                 {"kind": "note", "title": title, **extra}, csrf), 201)["id"]

    def project(self, opener, csrf, name):
        return self.ok(self.call(opener, "/v1/organization/projects", "POST", {"name": name}, csrf), 201)["id"]

    def export(self, opener):
        with opener.open(self.base + "/v1/export", timeout=10) as response:
            return response.read()

    def import_archive(self, opener, csrf, archive):
        request = Request(self.base + "/v1/import?format=contextos", data=archive, method="POST",
                          headers={"X-CSRF-Token": csrf, "Content-Type": "application/zip"})
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    @staticmethod
    def rewrite(archive, change):
        """Return a copy of an export with change(name, body) applied to each file (None drops it)."""
        output = BytesIO()
        with ZipFile(BytesIO(archive)) as source, ZipFile(output, "w") as target:
            for name in source.namelist():
                body = change(name, source.read(name))
                if body is not None:
                    target.writestr(name, body)
        return output.getvalue()

    @staticmethod
    def jsonl(rows):
        return "".join(json.dumps(row) + "\n" for row in rows).encode()

    # Typed memories --------------------------------------------------------

    def test_decisions_require_confirmation_when_ai_originated(self):
        user, csrf = self.register()
        decision = self.ok(self.call(user, "/v1/decisions", "POST", {
            "statement": "Build the desktop utility with Tauri", "reasoning": "Reuses React skills",
            "alternatives": ["Electron", "Tauri"], "rejected_alternatives": ["Electron"],
            "assumptions": ["WebView2 is available"], "constraints": ["Windows first"],
        }, csrf), 201)
        self.assertEqual((decision["memory_type"], decision["kind"], decision["details"]["status"],
                          decision["authoritative"]), ("decision", "note", "confirmed", True))
        self.assertEqual(decision["title"], "Build the desktop utility with Tauri")
        self.assertEqual(decision["details"]["rejected_alternatives"], ["Electron"])
        detail = self.ok(self.call(user, f"/v1/memories/{decision['id']}"))
        self.assertEqual(detail["details"]["statement"], "Build the desktop utility with Tauri")

        self.assertEqual(self.call(user, "/v1/decisions", "POST", {
            "statement": "Inferred plan", "origin": "reviewed_ai", "status": "confirmed"}, csrf)[0], 422)
        proposal = self.ok(self.call(user, "/v1/decisions", "POST", {
            "statement": "Inferred plan", "origin": "reviewed_ai"}, csrf), 201)
        self.assertEqual((proposal["details"]["status"], proposal["authoritative"]), ("proposed", False))
        # Only the confirm action (not a status patch) makes a proposal authoritative.
        self.assertEqual(self.call(user, f"/v1/decisions/{proposal['id']}", "PATCH",
                                   {"status": "confirmed"}, csrf)[0], 422)
        with self.assertRaises(psycopg.errors.CheckViolation), connection() as db:
            db.execute("UPDATE memory_decisions SET status = 'confirmed' WHERE memory_id = %s", (proposal["id"],))
        confirmed = self.ok(self.call(user, f"/v1/decisions/{proposal['id']}/confirm", "POST", None, csrf))
        self.assertEqual((confirmed["details"]["status"], confirmed["authoritative"]), ("confirmed", True))
        self.assertIsNotNone(confirmed["details"]["confirmed_at"])

        updated = self.ok(self.call(user, f"/v1/decisions/{decision['id']}", "PATCH", {
            "actual_outcome": "Shipped on schedule", "constraints": ["Windows first", "No telemetry"],
            "title": "Desktop shell decision"}, csrf))
        self.assertEqual((updated["title"], updated["details"]["actual_outcome"], updated["details"]["constraints"]),
                         ("Desktop shell decision", "Shipped on schedule", ["Windows first", "No telemetry"]))
        self.assertEqual(self.call(user, "/v1/decisions", "POST", {
            "statement": "Too many", "alternatives": ["x"] * 51}, csrf)[0], 422)
        listing = self.ok(self.call(user, "/v1/decisions?status=confirmed"))
        self.assertEqual(listing["total"], 2)
        self.assertEqual(self.ok(self.call(user, "/v1/memories?memory_type=decision"))["total"], 2)
        # Typed memories stay notes and cannot be created through the generic endpoint.
        self.assertEqual(self.call(user, f"/v1/memories/{decision['id']}", "PATCH",
                                   {"kind": "link", "source_uri": "https://example.test"}, csrf)[0], 422)
        self.assertEqual(self.call(user, "/v1/memories", "POST",
                                   {"kind": "note", "title": "x", "memory_type": "decision"}, csrf)[0], 422)
        self.assertEqual(self.ok(self.call(user, f"/v1/decisions/{proposal['id']}", "DELETE", None, csrf)),
                         {"deleted": True})
        with connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM memory_decisions WHERE memory_id = %s",
                                         (proposal["id"],)).fetchone())

    def test_questions_assumptions_and_tasks_have_open_state(self):
        user, csrf = self.register()
        question = self.ok(self.call(user, "/v1/memories", "POST", {
            "kind": "note", "title": "Which sync model?", "memory_type": "question"}, csrf), 201)
        self.assertEqual((question["memory_type"], question["open_state"], question["currency"]),
                         ("question", "open", "current"))
        self.assertEqual(self.call(user, "/v1/memories", "POST", {
            "kind": "link", "title": "x", "source_uri": "https://example.test", "memory_type": "task"}, csrf)[0], 422)
        self.assertEqual(self.call(user, "/v1/memories", "POST", {
            "kind": "note", "title": "x", "open_state": "open"}, csrf)[0], 422)
        session = self.ok(self.call(user, "/v1/memories", "POST", {
            "kind": "note", "title": "Morning session", "memory_type": "session"}, csrf), 201)
        self.assertIsNone(session["open_state"])
        resolved = self.ok(self.call(user, f"/v1/memories/{question['id']}", "PATCH",
                                     {"open_state": "resolved"}, csrf))
        self.assertEqual(resolved["open_state"], "resolved")
        content = self.note(user, csrf, "Plain note")
        self.assertEqual(self.call(user, f"/v1/memories/{content}", "PATCH", {"open_state": "open"}, csrf)[0], 422)
        self.assertEqual(self.call(user, f"/v1/memories/{content}", "PATCH", {
            "valid_from": future(2), "valid_to": future(1)}, csrf)[0], 422)
        self.assertEqual(self.ok(self.call(user, "/v1/memories?memory_type=question"))["total"], 1)
        self.assertEqual(self.ok(self.call(user, "/v1/search?memory_type=session"))["total"], 1)
        # The Inbox filter lists only memories still processing or failed.
        with connection() as db:
            db.execute("UPDATE memories SET status = 'failed' WHERE id = %s", (content,))
        attention = self.ok(self.call(user, "/v1/memories?status=attention"))
        self.assertEqual([item["id"] for item in attention["items"]], [content])
        self.assertEqual(self.call(user, "/v1/memories?status=ready")[0], 422)

    def test_correction_scopes_and_temporary_rules(self):
        user, csrf = self.register()
        other, other_csrf = self.register()
        project = self.project(user, csrf, "Backend")
        foreign_project = self.project(other, other_csrf, "Elsewhere")
        post = lambda body: self.call(user, "/v1/corrections", "POST", {"corrected_statement": "Use Python", **body}, csrf)
        self.assertEqual(post({"scope": "temporary"})[0], 422)
        self.assertEqual(post({"scope": "temporary", "expires_at": future(-1)})[0], 422)
        self.assertEqual(post({"scope": "global", "expires_at": future()})[0], 422)
        self.assertEqual(post({"scope": "global", "scope_ref": "x"})[0], 422)
        self.assertEqual(post({"scope": "application"})[0], 422)
        self.assertEqual(post({"scope": "project", "scope_ref": foreign_project})[0], 404)
        self.assertEqual(post({"scope": "project", "scope_ref": "not-a-uuid"})[0], 422)
        scoped = self.ok(post({"scope": "project", "scope_ref": project,
                               "original_statement": "Use Go", "applicability": "API services"}), 201)
        self.assertEqual((scoped["details"]["scope_ref"], scoped["details"]["confirmation"], scoped["authoritative"]),
                         (project, "confirmed", True))
        temporary = self.ok(post({"scope": "temporary", "expires_at": future()}), 201)
        self.assertTrue(temporary["authoritative"])
        # A temporary instruction never becomes a lasting rule by editing it.
        self.assertEqual(self.call(user, f"/v1/corrections/{temporary['id']}", "PATCH",
                                   {"scope": "global"}, csrf)[0], 422)
        self.assertEqual(self.call(user, f"/v1/corrections/{temporary['id']}", "PATCH",
                                   {"expires_at": None}, csrf)[0], 422)
        with connection() as db:
            db.execute("UPDATE memory_corrections SET expires_at = now() - interval '1 minute' WHERE memory_id = %s",
                       (temporary["id"],))
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("UPDATE memory_corrections SET expires_at = NULL WHERE memory_id = %s", (temporary["id"],))
        self.assertFalse(self.ok(self.call(user, f"/v1/corrections/{temporary['id']}"))["authoritative"])
        # Preferences have no temporary scope at all.
        self.assertEqual(self.call(user, "/v1/preferences", "POST", {
            "statement": "Short answers", "category": "response length", "scope": "temporary"}, csrf)[0], 422)

        ai = self.ok(post({"origin": "reviewed_ai"}), 201)
        self.assertEqual((ai["details"]["confirmation"], ai["authoritative"]), ("proposed", False))
        self.assertEqual(post({"origin": "reviewed_ai", "confirmation": "confirmed"})[0], 422)
        self.assertTrue(self.ok(self.call(user, f"/v1/corrections/{ai['id']}/confirm", "POST", None, csrf))["authoritative"])
        disabled = self.ok(self.call(user, f"/v1/corrections/{ai['id']}/disable", "POST", None, csrf))
        self.assertEqual((disabled["details"]["enabled"], disabled["authoritative"]), (False, False))
        self.assertTrue(self.ok(self.call(user, f"/v1/corrections/{ai['id']}/enable", "POST", None, csrf))["authoritative"])
        active = self.ok(self.call(user, "/v1/corrections?active_only=true"))
        self.assertEqual({item["id"] for item in active["items"]}, {scoped["id"], ai["id"]})
        self.assertEqual(self.ok(self.call(user, "/v1/corrections?scope=project"))["total"], 1)
        edited = self.ok(self.call(user, f"/v1/corrections/{scoped['id']}", "PATCH", {
            "scope": "application", "scope_ref": "VS Code", "corrected_statement": "Use Python 3.12"}, csrf))
        self.assertEqual((edited["details"]["scope"], edited["details"]["scope_ref"],
                          edited["details"]["corrected_statement"]), ("application", "VS Code", "Use Python 3.12"))

    def test_preferences_confirmation_and_effective_dates(self):
        user, csrf = self.register()
        preference = self.ok(self.call(user, "/v1/preferences", "POST", {
            "statement": "Prefer detailed technical explanations", "category": "Response length",
            "scope": "communication"}, csrf), 201)
        self.assertEqual((preference["memory_type"], preference["details"]["confirmation"],
                          preference["authoritative"]), ("preference", "confirmed", True))
        self.assertEqual(self.call(user, "/v1/preferences", "POST", {
            "statement": "x", "category": "y", "effective_from": future(2), "effective_to": future(1)}, csrf)[0], 422)
        proposed = self.ok(self.call(user, "/v1/preferences", "POST", {
            "statement": "Use dark mode", "category": "Design", "origin": "reviewed_ai"}, csrf), 201)
        self.assertFalse(proposed["authoritative"])
        self.assertEqual(self.ok(self.call(user, "/v1/preferences?active_only=true"))["total"], 1)
        self.assertTrue(self.ok(self.call(user, f"/v1/preferences/{proposed['id']}/confirm", "POST", None, csrf))["authoritative"])
        later = self.ok(self.call(user, f"/v1/preferences/{proposed['id']}", "PATCH",
                                  {"effective_from": future(3)}, csrf))
        self.assertFalse(later["authoritative"])
        self.assertFalse(self.ok(self.call(user, f"/v1/preferences/{preference['id']}/disable", "POST",
                                           None, csrf))["authoritative"])
        self.assertEqual(self.ok(self.call(user, "/v1/preferences?category=design"))["total"], 1)

    def test_typed_endpoints_are_account_scoped(self):
        owner, csrf = self.register()
        intruder, intruder_csrf = self.register()
        ids = {
            "decisions": self.ok(self.call(owner, "/v1/decisions", "POST", {"statement": "Private choice"}, csrf), 201)["id"],
            "corrections": self.ok(self.call(owner, "/v1/corrections", "POST",
                                             {"corrected_statement": "Private fix"}, csrf), 201)["id"],
            "preferences": self.ok(self.call(owner, "/v1/preferences", "POST",
                                             {"statement": "Private taste", "category": "Style"}, csrf), 201)["id"],
        }
        patches = {"decisions": {"reasoning": "x"}, "corrections": {"applicability": "x"},
                   "preferences": {"category": "x"}}
        for path, memory_id in ids.items():
            self.assertEqual(self.ok(self.call(intruder, f"/v1/{path}"))["total"], 0)
            self.assertEqual(self.call(intruder, f"/v1/{path}/{memory_id}")[0], 404)
            self.assertEqual(self.call(intruder, f"/v1/{path}/{memory_id}", "PATCH",
                                       patches[path], intruder_csrf)[0], 404)
            self.assertEqual(self.call(intruder, f"/v1/{path}/{memory_id}/confirm", "POST", None, intruder_csrf)[0], 404)
            self.assertEqual(self.call(intruder, f"/v1/{path}/{memory_id}", "DELETE", None, intruder_csrf)[0], 404)
            self.assertEqual(self.call(owner, f"/v1/{path}/{memory_id}", "PATCH", patches[path])[0], 403)
            self.assertEqual(self.call(owner, f"/v1/{path}/{memory_id}")[0], 200)
        for path in ("corrections", "preferences"):
            self.assertEqual(self.call(intruder, f"/v1/{path}/{ids[path]}/disable", "POST", None, intruder_csrf)[0], 404)
        self.assertEqual(self.call(intruder, "/v1/decisions", "POST", {
            "statement": "x", "project_ids": [self.project(owner, csrf, "Owner project")]}, intruder_csrf)[0], 404)
        # The wrong type's endpoint does not expose another type's row either.
        self.assertEqual(self.call(owner, f"/v1/decisions/{ids['corrections']}")[0], 404)

    # Temporal status and relationships ------------------------------------------

    def test_supersede_history_cycles_and_isolation(self):
        user, csrf = self.register()
        other, other_csrf = self.register()
        older = self.note(user, csrf, "Build a robotics startup")
        newer = self.note(user, csrf, "Build AI productivity software")
        third = self.note(user, csrf, "Unrelated")
        foreign = self.note(other, other_csrf, "Someone else's plan")
        self.assertEqual(self.call(user, f"/v1/memories/{older}/supersede", "POST",
                                   {"superseded_by": older}, csrf)[0], 422)
        self.assertEqual(self.call(user, f"/v1/memories/{third}/supersede", "POST",
                                   {"superseded_by": foreign}, csrf)[0], 404)
        self.assertEqual(self.call(other, f"/v1/memories/{older}/supersede", "POST",
                                   {"superseded_by": foreign}, other_csrf)[0], 404)
        self.assertEqual(self.call(user, f"/v1/memories/{older}/supersede", "POST",
                                   {"superseded_by": newer})[0], 403)
        replaced = self.ok(self.call(user, f"/v1/memories/{older}/supersede", "POST", {
            "superseded_by": newer, "explanation": "Changed direction after research"}, csrf))
        self.assertEqual((replaced["currency"], replaced["superseded_by"]), ("superseded", newer))
        self.assertIsNotNone(replaced["valid_to"])
        self.assertIsNotNone(self.ok(self.call(user, f"/v1/memories/{newer}"))["valid_from"])
        links = self.ok(self.call(user, f"/v1/relationships?memory_id={older}"))["items"]
        self.assertEqual([(item["relation_type"], item["from_memory_id"], item["to_memory_id"], item["to_currency"])
                          for item in links], [("supersedes", newer, older, "superseded")])
        # History stays readable and listed; a currency filter can hide it.
        self.assertEqual(self.call(user, f"/v1/memories/{older}")[0], 200)
        self.assertEqual(self.ok(self.call(user, "/v1/memories"))["total"], 3)
        current = self.ok(self.call(user, "/v1/memories?currency=current"))["items"]
        self.assertNotIn(older, {item["id"] for item in current})
        self.assertEqual(self.ok(self.call(user, "/v1/search?q=robotics&currency=superseded"))["total"], 1)
        self.assertEqual(self.call(user, f"/v1/memories/{older}/supersede", "POST",
                                   {"superseded_by": third}, csrf)[0], 409)
        self.assertEqual(self.call(user, f"/v1/memories/{newer}/supersede", "POST",
                                   {"superseded_by": older}, csrf)[0], 409)
        self.ok(self.call(user, f"/v1/memories/{newer}/supersede", "POST", {"superseded_by": third}, csrf))
        self.assertEqual(self.call(user, f"/v1/memories/{third}/supersede", "POST",
                                   {"superseded_by": older}, csrf)[0], 409)
        self.assertEqual(self.call(user, f"/v1/memories/{older}", "PATCH", {"currency": "current"}, csrf)[0], 409)
        self.assertEqual(self.ok(self.call(user, f"/v1/memories/{third}", "PATCH",
                                           {"currency": "historical"}, csrf))["currency"], "historical")
        with self.assertRaises(psycopg.errors.CheckViolation), connection() as db:
            db.execute("UPDATE memories SET superseded_by = id WHERE id = %s", (third,))

        first = self.ok(self.call(user, "/v1/decisions", "POST", {"statement": "Use SQLite"}, csrf), 201)["id"]
        second = self.ok(self.call(user, "/v1/decisions", "POST", {"statement": "Use PostgreSQL"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/memories/{first}/supersede", "POST", {"superseded_by": second}, csrf))
        historical = self.ok(self.call(user, f"/v1/decisions/{first}"))
        self.assertEqual((historical["details"]["status"], historical["authoritative"]), ("superseded", False))
        self.assertEqual(self.call(user, f"/v1/decisions/{first}/confirm", "POST", None, csrf)[0], 409)
        # Deleting the replacement keeps the history but clears the dangling pointer.
        self.ok(self.call(user, f"/v1/memories/{second}", "DELETE", None, csrf))
        remaining = self.ok(self.call(user, f"/v1/memories/{first}"))
        self.assertEqual((remaining["currency"], remaining["superseded_by"]), ("superseded", None))

    def test_new_relationship_and_entity_types(self):
        user, csrf = self.register()
        first = self.note(user, csrf, "Decision memo")
        second = self.note(user, csrf, "Supporting research")
        for relation_type in ("corrects", "depends_on", "resolves", "derived_from", "belongs_to",
                              "mentioned_in", "resulted_in", "associated_with"):
            created = self.ok(self.call(user, "/v1/relationships", "POST", {
                "from_memory_id": first, "to_memory_id": second, "relation_type": relation_type,
                "explanation": f"Example {relation_type}"}, csrf), 201)
            self.assertEqual(created["relation_type"], relation_type)
        self.assertEqual(self.call(user, "/v1/relationships", "POST", {
            "from_memory_id": first, "to_memory_id": second, "relation_type": "supersedes",
            "explanation": "x"}, csrf)[0], 422)
        self.assertEqual(self.call(user, "/v1/relationships", "POST", {
            "from_memory_id": first, "to_memory_id": second, "relation_type": "invented",
            "explanation": "x"}, csrf)[0], 422)
        dated = self.ok(self.call(user, "/v1/relationships", "POST", {
            "from_memory_id": second, "to_memory_id": first, "relation_type": "supports",
            "explanation": "Valid during Q1", "valid_from": "2026-01-01T00:00:00Z",
            "valid_to": "2026-03-31T00:00:00Z"}, csrf), 201)
        self.assertTrue(dated["valid_from"].startswith("2026-01-01"))
        self.assertEqual(self.call(user, f"/v1/relationships/{dated['id']}", "PATCH",
                                   {"valid_to": "2025-01-01T00:00:00Z"}, csrf)[0], 422)
        self.assertEqual(self.call(user, f"/v1/relationships/{dated['id']}", "PATCH",
                                   {"relation_type": "supersedes"}, csrf)[0], 422)
        account_id = self.started_accounts[-1]
        with connection() as db:
            for entity_type in ("project", "idea", "technology", "event"):
                db.execute("INSERT INTO entities (id, account_id, name, entity_type) VALUES (%s, %s, %s, %s)",
                           (uuid.uuid4(), account_id, f"Example {entity_type}", entity_type))
            with self.assertRaises(psycopg.errors.CheckViolation):
                db.execute("INSERT INTO entities (id, account_id, name, entity_type) VALUES (%s, %s, 'x', 'gadget')",
                           (uuid.uuid4(), account_id))
        from backend.contextos.ai_analysis import ENTITY_TYPES, RELATIONS
        self.assertIn("technology", ENTITY_TYPES)
        self.assertIn("depends_on", RELATIONS)
        self.assertNotIn("supersedes", RELATIONS)

    # Scoped tokens -------------------------------------------------------------

    def test_scoped_tokens_scope_expiry_revocation_and_logging(self):
        user, csrf = self.register()
        other, other_csrf = self.register()
        project = self.project(user, csrf, "Shared with desktop")
        hidden_project = self.project(user, csrf, "Private")
        visible = self.note(user, csrf, "Visible in project")
        hidden = self.note(user, csrf, "Outside the project")
        self.ok(self.call(user, f"/v1/organization/memories/{visible}", "PUT",
                          {"project_ids": [project], "tag_ids": [], "collection_ids": []}, csrf))
        create = lambda body, token_csrf=csrf, opener=user: self.call(opener, "/v1/tokens", "POST", body, token_csrf)
        self.assertEqual(self.call(user, "/v1/tokens", "POST", {"name": "x", "client_kind": "mcp", "scopes": ["read"]})[0], 403)
        self.assertEqual(create({"name": "x", "client_kind": "mcp", "scopes": ["admin"]})[0], 422)
        self.assertEqual(create({"name": "x", "client_kind": "mcp", "scopes": []})[0], 422)
        self.assertEqual(create({"name": "x", "client_kind": "robot", "scopes": ["read"]})[0], 422)
        self.assertEqual(create({"name": "x", "client_kind": "mcp", "scopes": ["read"],
                                 "project_ids": [self.project(other, other_csrf, "Not yours")]})[0], 404)
        reader = self.ok(create({"name": "Desktop", "client_kind": "desktop", "scopes": ["read", "compile"]}), 201)
        self.assertTrue(reader["token"].startswith("ctx_"))
        listed = self.ok(self.call(user, "/v1/tokens"))["items"]
        self.assertEqual(len(listed), 1)
        self.assertNotIn("token", listed[0])
        self.assertNotIn("token_hash", listed[0])
        self.assertTrue(listed[0]["active"])
        with connection() as db:
            stored = db.execute("SELECT token_hash FROM api_tokens WHERE id = %s", (reader["id"],)).fetchone()
        self.assertNotIn(reader["token"].encode(), bytes(stored["token_hash"]))

        info = self.ok(self.call(user, "/v1/token/session", bearer=reader["token"]))
        self.assertEqual(sorted(info["scopes"]), ["compile", "read"])
        items = self.ok(self.call(user, "/v1/token/memories", bearer=reader["token"]))["items"]
        self.assertEqual({item["id"] for item in items}, {visible, hidden})
        log = self.ok(self.call(user, f"/v1/tokens/{reader['id']}/access-log"))["items"]
        self.assertEqual([entry["route"] for entry in log], ["/v1/token/memories", "/v1/token/session"])
        self.assertEqual(set(log[0]["memory_ids"]), {visible, hidden})
        self.assertEqual(set(log[0]), {"id", "at", "method", "route", "status_code", "memory_ids", "memories"})
        self.assertEqual({item["title"] for item in log[0]["memories"]}, {"Visible in project", "Outside the project"})

        capture = self.ok(create({"name": "Capture", "client_kind": "extension", "scopes": ["capture"]}), 201)
        self.assertEqual(self.call(user, "/v1/token/memories", bearer=capture["token"])[0], 403)
        denied = self.ok(self.call(user, f"/v1/tokens/{capture['id']}/access-log"))["items"]
        self.assertEqual([entry["status_code"] for entry in denied], [403])

        scoped = self.ok(create({"name": "MCP", "client_kind": "mcp", "scopes": ["read"],
                                 "project_ids": [project]}), 201)
        restricted = self.ok(self.call(user, "/v1/token/memories", bearer=scoped["token"]))["items"]
        self.assertEqual([item["id"] for item in restricted], [visible])
        self.assertEqual(self.call(user, f"/v1/token/memories/{hidden}", bearer=scoped["token"])[0], 404)
        self.assertEqual(self.call(user, f"/v1/token/memories/{visible}", bearer=scoped["token"])[0], 200)
        self.assertEqual(self.call(user, f"/v1/token/memories?project_id={hidden_project}",
                                   bearer=scoped["token"])[0], 403)
        self.assertEqual(self.call(user, f"/v1/token/memories?project_id={project}", bearer=scoped["token"])[0], 200)

        # Another account cannot see, inspect, or revoke these tokens.
        self.assertEqual(self.ok(self.call(other, "/v1/tokens"))["items"], [])
        self.assertEqual(self.call(other, f"/v1/tokens/{reader['id']}/access-log")[0], 404)
        self.assertEqual(self.call(other, f"/v1/tokens/{reader['id']}/revoke", "POST", None, other_csrf)[0], 404)
        self.assertEqual(self.call(other, f"/v1/token/memories/{visible}", bearer=reader["token"])[1]["data"]["id"], visible)

        for bad in ("", "ctx_not-a-real-token", "plain-token-without-prefix"):
            self.assertEqual(self.call(user, "/v1/token/session", bearer=bad or None)[0], 401)
        # The existing extension credential is not accepted by the scoped-token routes.
        pairing = self.ok(self.call(user, "/v1/extension/pairings", "POST", None, csrf), 201)
        extension = self.ok(self.call(user, "/v1/extension/tokens", "POST", {"code": pairing["code"]}))
        self.assertEqual(self.call(user, "/v1/token/session", bearer=extension["token"])[0], 401)
        self.assertEqual(self.call(user, "/v1/extension/session", bearer=extension["token"])[0], 200)

        # Deleting a memory removes it from access history.
        self.ok(self.call(user, f"/v1/memories/{hidden}", "DELETE", None, csrf))
        log = self.ok(self.call(user, f"/v1/tokens/{reader['id']}/access-log"))["items"]
        self.assertTrue(all(hidden not in entry["memory_ids"] for entry in log))
        self.assertIn(visible, log[0]["memory_ids"])

        revoked = self.ok(self.call(user, f"/v1/tokens/{reader['id']}/revoke", "POST", None, csrf))
        self.assertIsNotNone(revoked["revoked_at"])
        self.assertEqual(self.call(user, "/v1/token/session", bearer=reader["token"])[0], 401)
        with connection() as db:
            db.execute("""UPDATE api_tokens SET created_at = now() - interval '2 days',
                expires_at = now() - interval '1 day' WHERE id = %s""", (scoped["id"],))
        self.assertEqual(self.call(user, "/v1/token/session", bearer=scoped["token"])[0], 401)
        self.assertFalse(next(item for item in self.ok(self.call(user, "/v1/tokens"))["items"]
                              if item["id"] == scoped["id"])["active"])

    # Export and import --------------------------------------------------------------

    def test_export_import_round_trip_with_memory_model(self):
        source, csrf = self.register()
        target, target_csrf = self.register()
        project = self.project(source, csrf, "Startup")
        decision = self.ok(self.call(source, "/v1/decisions", "POST", {
            "statement": "Target developers", "alternatives": ["Consumers", "Developers"],
            "rejected_alternatives": ["Consumers"], "project_ids": [project],
            "decided_at": "2026-11-01T09:00:00Z"}, csrf), 201)["id"]
        correction = self.ok(self.call(source, "/v1/corrections", "POST", {
            "original_statement": "Consumer app", "corrected_statement": "Developer tool",
            "scope": "project", "scope_ref": project, "origin": "reviewed_ai"}, csrf), 201)["id"]
        temporary = self.ok(self.call(source, "/v1/corrections", "POST", {
            "corrected_statement": "Keep replies short today", "scope": "temporary",
            "expires_at": future()}, csrf), 201)["id"]
        preference = self.ok(self.call(source, "/v1/preferences", "POST", {
            "statement": "Use Python for backends", "category": "Languages"}, csrf), 201)["id"]
        question = self.ok(self.call(source, "/v1/memories", "POST", {
            "kind": "note", "title": "Who pays?", "memory_type": "question"}, csrf), 201)["id"]
        self.ok(self.call(source, f"/v1/memories/{question}", "PATCH", {"open_state": "resolved"}, csrf))
        old_plan = self.note(source, csrf, "Old plan")
        new_plan = self.note(source, csrf, "New plan")
        self.ok(self.call(source, f"/v1/memories/{old_plan}/supersede", "POST", {"superseded_by": new_plan}, csrf))
        self.ok(self.call(source, "/v1/relationships", "POST", {
            "from_memory_id": new_plan, "to_memory_id": decision, "relation_type": "depends_on",
            "explanation": "Plan depends on audience", "valid_from": "2026-11-02T00:00:00Z"}, csrf), 201)

        archive = self.export(source)
        with ZipFile(BytesIO(archive)) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            exported = {row["id"]: row for row in map(json.loads, bundle.read("memories.jsonl").decode().splitlines())}
        self.assertEqual((manifest["version"], manifest["decision_count"], manifest["correction_count"],
                          manifest["preference_count"], manifest["relationship_count"]), (4, 1, 2, 1, 2))
        self.assertEqual((exported[old_plan]["currency"], exported[old_plan]["superseded_by"]), ("superseded", new_plan))

        status, result = self.import_archive(target, target_csrf, archive)
        self.assertEqual(status, 200, result)
        report = result["data"]
        self.assertEqual((report["imported"], report["failed"], report["relationships"], report["supersessions"],
                          report["context_skipped"]), (7, 0, 2, 1, 0), report)
        mapped = {item["source_id"]: item["memory_id"] for item in report["items"]}
        target_project = self.ok(self.call(target, "/v1/organization"))["projects"][0]["id"]
        restored = self.ok(self.call(target, f"/v1/decisions/{mapped[decision]}"))
        self.assertEqual((restored["details"]["status"], restored["details"]["rejected_alternatives"]),
                         ("confirmed", ["Consumers"]))
        assigned = self.ok(self.call(target, f"/v1/memories/{mapped[decision]}"))["organization"]["projects"]
        self.assertEqual([item["id"] for item in assigned], [target_project])
        self.assertTrue(restored["details"]["decided_at"].startswith("2026-11-01"))
        fix = self.ok(self.call(target, f"/v1/corrections/{mapped[correction]}"))
        self.assertEqual((fix["details"]["scope_ref"], fix["details"]["confirmation"], fix["authoritative"]),
                         (target_project, "proposed", False))
        self.assertEqual(self.ok(self.call(target, f"/v1/corrections/{mapped[temporary]}"))["details"]["scope"], "temporary")
        self.assertTrue(self.ok(self.call(target, f"/v1/preferences/{mapped[preference]}"))["authoritative"])
        self.assertEqual(self.ok(self.call(target, f"/v1/memories/{mapped[question]}"))["open_state"], "resolved")
        replaced = self.ok(self.call(target, f"/v1/memories/{mapped[old_plan]}"))
        self.assertEqual((replaced["currency"], replaced["superseded_by"]), ("superseded", mapped[new_plan]))
        relations = {item["relation_type"]: item for item in self.ok(self.call(target, "/v1/relationships"))["items"]}
        self.assertEqual(set(relations), {"supersedes", "depends_on"})
        self.assertTrue(relations["depends_on"]["valid_from"].startswith("2026-11-02"))

        status, again = self.import_archive(target, target_csrf, archive)
        self.assertEqual((again["data"]["duplicates"], again["data"]["supersessions"],
                          again["data"]["relationships"]), (7, 0, 0), again)
        self.assertEqual(self.ok(self.call(target, "/v1/decisions"))["total"], 1)

        # A detail row attached to the wrong memory type, or a supersession cycle, rejects the archive.
        def mistyped(name, body):
            if name == "decisions.jsonl":
                row = json.loads(body)
                row["memory_id"] = question
                return self.jsonl([row])
            return body

        def cyclic(name, body):
            if name == "memories.jsonl":
                rows = [json.loads(line) for line in body.decode().splitlines()]
                for row in rows:
                    if row["id"] == new_plan:
                        row["superseded_by"] = old_plan
                return self.jsonl(rows)
            return body

        fresh, fresh_csrf = self.register()
        for broken in (self.rewrite(archive, mistyped), self.rewrite(archive, cyclic)):
            self.assertEqual(self.import_archive(fresh, fresh_csrf, broken)[0], 422)
        self.assertEqual(self.ok(self.call(fresh, "/v1/memories"))["total"], 0)

    def test_older_export_versions_still_import(self):
        source, csrf = self.register()
        target, target_csrf = self.register()
        first = self.note(source, csrf, "Version three note", user_note="Before typed memories")
        second = self.note(source, csrf, "Linked note")
        self.ok(self.call(source, "/v1/relationships", "POST", {
            "from_memory_id": first, "to_memory_id": second, "relation_type": "supports",
            "explanation": "Old link"}, csrf), 201)
        archive = self.export(source)
        new_memory_fields = {"memory_type", "open_state", "currency", "valid_from", "valid_to", "superseded_by"}

        def as_version_three(name, body):
            if name in ("decisions.jsonl", "corrections.jsonl", "preferences.jsonl"):
                return None
            if name == "manifest.json":
                manifest = json.loads(body)
                manifest["version"] = 3
                for key in ("decision_count", "correction_count", "preference_count"):
                    manifest.pop(key)
                return json.dumps(manifest).encode()
            if name == "memories.jsonl":
                rows = [{key: value for key, value in json.loads(line).items() if key not in new_memory_fields}
                        for line in body.decode().splitlines()]
                return self.jsonl(rows)
            if name == "relationships.jsonl":
                rows = [{key: value for key, value in json.loads(line).items() if key not in ("valid_from", "valid_to")}
                        for line in body.decode().splitlines()]
                return self.jsonl(rows)
            return body

        older = self.rewrite(archive, as_version_three)
        status, result = self.import_archive(target, target_csrf, older)
        self.assertEqual(status, 200, result)
        self.assertEqual((result["data"]["imported"], result["data"]["relationships"]), (2, 1), result)
        items = self.ok(self.call(target, "/v1/memories"))["items"]
        self.assertEqual({(item["memory_type"], item["currency"], item["open_state"]) for item in items},
                         {("content", "current", None)})

        def typed_in_old_version(name, body):
            body = as_version_three(name, body)
            if name == "memories.jsonl":
                rows = [json.loads(line) for line in body.decode().splitlines()]
                rows[0]["memory_type"] = "decision"
                return self.jsonl(rows)
            return body

        fresh, fresh_csrf = self.register()
        self.assertEqual(self.import_archive(fresh, fresh_csrf, self.rewrite(archive, typed_in_old_version))[0], 422)


if __name__ == "__main__":
    unittest.main()
