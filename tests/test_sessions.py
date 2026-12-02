"""Live PostgreSQL tests for work sessions, Resume, compiler handoff, tokens, isolation, and export."""

import json
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.request import Request
from zipfile import ZipFile

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:
    from tests import test_postgres_api as base
from backend.contextos.database import connection

FIXTURE = base.PostgresApiTest.__dict__


class SessionsTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def setup_project(self):
        user, csrf = self.register()
        project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Billing"}, csrf), 201)["id"]
        return user, csrf, project

    def checkpoint(self, user, csrf, **body):
        return self.ok(self.call(user, "/v1/sessions", "POST", {"objective": "Fix invoice retries"} | body, csrf), 201)

    def test_checkpoint_rules_and_editing(self):
        user, csrf, project = self.setup_project()
        note = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Retry spec"}, csrf), 201)["id"]
        saved = self.checkpoint(user, csrf, project_id=project, purpose="Customers were charged twice",
            checkpoint_reason="meeting", completed=["Reproduced the bug", "  "], open_questions=["Is the queue idempotent?"],
            unresolved_problems=["Duplicate charge on replay"], next_steps=["Add idempotency keys", "Write a test"],
            resources=[{"kind": "url", "value": "https://example.com/issue/42", "title": "Issue 42"},
                       {"kind": "folder", "value": "C:\\work\\billing"}, {"kind": "ai_conversation", "value": "https://chat.example.com/c/1"}],
            memory_links=[{"memory_id": note, "role": "worked_on"}])
        self.assertEqual((saved["memory_type"], saved["kind"], saved["project_name"], saved["checkpoint_reason"]),
                         ("session", "note", "Billing", "meeting"))
        self.assertEqual(saved["completed"], ["Reproduced the bug"])
        self.assertIsNotNone(saved["ended_at"])
        self.assertEqual([item["kind"] for item in saved["resources"]], ["url", "folder", "ai_conversation"])
        self.assertEqual(saved["memory_links"][0]["title"], "Retry spec")
        bad = lambda **body: self.call(user, "/v1/sessions", "POST", {"objective": "x"} | body, csrf)[0]
        self.assertEqual(bad(resources=[{"kind": "url", "value": "javascript:alert(1)"}]), 422)
        self.assertEqual(bad(resources=[{"kind": "ai_conversation", "value": "file:///etc/passwd"}]), 422)
        self.assertEqual(bad(checkpoint_reason="lunch"), 422)
        self.assertEqual(bad(started_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat()), 422)
        self.assertEqual(bad(memory_links=[{"memory_id": project, "role": "worked_on"}]), 404)
        self.assertEqual(self.call(user, "/v1/sessions", "POST", {"objective": "   "}, csrf)[0], 422)
        with self.assertRaises(Exception), connection() as db:
            db.execute("INSERT INTO session_resources (id, account_id, session_id, kind, value, ordinal) "
                       "SELECT gen_random_uuid(), account_id, memory_id, 'url', 'ftp://x', 9 FROM memory_sessions LIMIT 1")
        open_session = self.checkpoint(user, csrf, project_id=project, end_session=False)
        self.assertIsNone(open_session["ended_at"])
        self.assertEqual([row["id"] for row in self.ok(self.call(user, "/v1/sessions?status=open"))["items"]], [open_session["id"]])
        ended = self.ok(self.call(user, f"/v1/sessions/{open_session['id']}/end", "POST", None, csrf))
        self.assertIsNotNone(ended["ended_at"])
        edited = self.ok(self.call(user, f"/v1/sessions/{saved['id']}", "PATCH", {
            "objective": "Fix invoice retry duplicates", "next_steps": ["Ship the fix"], "resources": []}, csrf))
        self.assertEqual((edited["title"], edited["next_steps"], edited["resources"]),
                         ("Fix invoice retry duplicates", ["Ship the fix"], []))
        self.assertEqual(self.ok(self.call(user, f"/v1/memories?memory_type=session"))["total"], 2)
        self.ok(self.call(user, f"/v1/sessions/{saved['id']}", "DELETE", None, csrf))
        self.assertEqual(self.call(user, f"/v1/sessions/{saved['id']}")[0], 404)
        with connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM session_resources WHERE session_id = %s", (saved["id"],)).fetchone())

    def test_resume_reconstruction_order_and_citations(self):
        user, csrf, project = self.setup_project()
        self.assertEqual(self.call(user, f"/v1/sessions/resume?project_id={project}")[0], 404)
        old_decision = self.ok(self.call(user, "/v1/decisions", "POST", {"statement": "Retry hourly", "project_ids": [project]}, csrf), 201)["id"]
        first = self.checkpoint(user, csrf, project_id=project, objective="Investigate retries",
                                started_at=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())
        with connection() as db:  # the old decision predates the previous session
            db.execute("UPDATE memories SET updated_at = now() - interval '1 day' WHERE id = %s", (old_decision,))
            db.execute("UPDATE memory_decisions SET updated_at = now() - interval '1 day' WHERE memory_id = %s", (old_decision,))
        new_decision = self.ok(self.call(user, "/v1/decisions", "POST", {"statement": "Use idempotency keys", "project_ids": [project]}, csrf), 201)["id"]
        question = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Do refunds need keys?", "memory_type": "question"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/organization/memories/{question}", "PUT", {"project_ids": [project], "tag_ids": [], "collection_ids": []}, csrf))
        latest = self.checkpoint(user, csrf, project_id=project, purpose="Stop duplicate charges", completed=["Added keys"],
            open_questions=["Backfill old jobs?"], unresolved_problems=["Flaky test"], next_steps=["Run the backfill", "Ship"],
            resources=[{"kind": "url", "value": "https://example.com/pr/7", "title": "PR 7"}, {"kind": "file", "value": "C:\\notes.md"}],
            memory_links=[{"memory_id": new_decision, "role": "decided"}])
        later = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Retry metrics"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/organization/memories/{later}", "PUT", {"project_ids": [project], "tag_ids": [], "collection_ids": []}, csrf))
        result = self.ok(self.call(user, f"/v1/sessions/resume?project_id={project}"))
        self.assertEqual(result["session"]["id"], latest["id"])
        self.assertEqual((result["working_on"]["text"], result["working_on"]["project"]), ("Fix invoice retries", "Billing"))
        self.assertEqual([item["text"] for item in result["why"]], ["Stop duplicate charges"])
        self.assertEqual([item["text"] for item in result["completed"]], ["Added keys"])
        self.assertEqual([item["text"] for item in result["problems"]], ["Flaky test"])
        self.assertEqual([item["text"] for item in result["next_steps"]], ["Run the backfill", "Ship"])
        # Decisions changed since the previous session (or decided in this one), not older ones.
        decision_ids = [item["source"]["id"] for item in result["decisions"]]
        self.assertEqual(decision_ids, [new_decision])
        self.assertEqual(result["decisions"][0]["why"], "decided during this session")
        self.assertEqual([item["text"] for item in result["unresolved"]], ["Backfill old jobs?", "Do refunds need keys?"])
        self.assertEqual([(item["kind"], item["openable"]) for item in result["resources"]], [("url", True), ("file", False)])
        self.assertEqual([item["source"]["id"] for item in result["new_since"]], [later])
        self.assertEqual([item["id"] for item in result["earlier_sessions"]], [first["id"]])
        for key in ("why", "completed", "problems", "unresolved", "resources", "next_steps", "decisions", "new_since"):
            for item in result[key]:
                self.assertIn(item["source"]["type"], ("session", "memory"))
                self.assertTrue(item["source"]["id"])
        self.assertIn("does not restore", result["note"])
        # Without a project filter the latest session overall is used.
        self.assertEqual(self.ok(self.call(user, "/v1/sessions/resume"))["session"]["id"], latest["id"])

    def test_compiler_includes_latest_handoff(self):
        user, csrf, project = self.setup_project()
        self.checkpoint(user, csrf, project_id=project, next_steps=["Old step"],
                        started_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        latest = self.checkpoint(user, csrf, project_id=project, next_steps=["Run the backfill"], open_questions=["Backfill old jobs?"])
        packet = self.ok(self.call(user, "/v1/context/compile", "POST", {"objective": "continue invoice retry work",
                                                                          "project_id": project}, csrf), 201)
        self.assertEqual(packet["sections"][0]["key"], "session_handoff")
        texts = [item["text"] for item in packet["sections"][0]["items"]]
        self.assertEqual(sorted(texts), ["Next step: Run the backfill", "Open question: Backfill old jobs?"])
        self.assertTrue(all(item["memory_id"] == latest["id"] for item in packet["sections"][0]["items"]))
        unscoped = self.ok(self.call(user, "/v1/context/compile", "POST", {"objective": "continue invoice retry work"}, csrf), 201)
        self.assertNotIn("session_handoff", [section["key"] for section in unscoped["sections"]])

    def test_token_routes_scope_restriction_and_isolation(self):
        user, csrf, project = self.setup_project()
        other_project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Marketing"}, csrf), 201)["id"]
        self.checkpoint(user, csrf, project_id=other_project, objective="Marketing copy")
        token = lambda scopes, **extra: self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Desk", "client_kind": "desktop",
                                                                                        "scopes": scopes} | extra, csrf), 201)["token"]
        reader, capturer = token(["read"]), token(["capture"])
        scoped = token(["read", "capture"], project_ids=[project])
        body = {"objective": "Palette checkpoint", "project_id": project, "next_steps": ["Continue"]}
        self.assertEqual(self.call(user, "/v1/token/sessions", "POST", body, bearer=reader)[0], 403)
        saved = self.ok(self.call(user, "/v1/token/sessions", "POST", body, bearer=capturer), 201)
        self.assertEqual(saved["capture_method"], "desktop")
        self.assertEqual(self.call(user, "/v1/token/sessions/resume", bearer=capturer)[0], 403)
        self.assertEqual(self.ok(self.call(user, "/v1/token/sessions/resume", bearer=reader))["session"]["id"], saved["id"])
        self.assertEqual(self.call(user, "/v1/token/sessions", "POST", body | {"project_id": other_project}, bearer=scoped)[0], 403)
        self.assertEqual(self.call(user, f"/v1/token/sessions/resume?project_id={other_project}", bearer=scoped)[0], 403)
        # A restricted token never resumes a session from another project, even the newest one.
        self.checkpoint(user, csrf, project_id=other_project, objective="Newest elsewhere")
        self.assertEqual(self.ok(self.call(user, "/v1/token/sessions/resume", bearer=scoped))["session"]["id"], saved["id"])
        intruder, intruder_csrf = self.register()
        self.assertEqual(self.ok(self.call(intruder, "/v1/sessions"))["items"], [])
        for method, path, payload in (("GET", f"/v1/sessions/{saved['id']}", None), ("PATCH", f"/v1/sessions/{saved['id']}", {"summary": "x"}),
                                      ("POST", f"/v1/sessions/{saved['id']}/end", None), ("DELETE", f"/v1/sessions/{saved['id']}", None)):
            self.assertEqual(self.call(intruder, path, method, payload, intruder_csrf)[0], 404, path)
        self.assertEqual(self.call(intruder, f"/v1/sessions/resume?project_id={project}")[0], 404)
        self.assertEqual(self.call(intruder, "/v1/sessions", "POST", {"objective": "x", "project_id": project}, intruder_csrf)[0], 404)

    def test_export_import_round_trip(self):
        user, csrf, project = self.setup_project()
        note = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Retry spec"}, csrf), 201)["id"]
        saved = self.checkpoint(user, csrf, project_id=project, next_steps=["Ship"], resources=[{"kind": "url", "value": "https://example.com"}],
                                memory_links=[{"memory_id": note, "role": "referenced"}])
        with user.open(self.base + "/v1/export", timeout=10) as response:
            archive = response.read()
        with ZipFile(BytesIO(archive)) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
        self.assertEqual((manifest["version"], manifest["work_session_count"], manifest["session_resource_count"],
                          manifest["session_memory_count"]), (6, 1, 1, 1))
        target, target_csrf = self.register()
        request = Request(self.base + "/v1/import?format=contextos", data=archive, method="POST",
                          headers={"X-CSRF-Token": target_csrf, "Content-Type": "application/zip"})
        with target.open(request, timeout=10) as response:
            report = json.load(response)["data"]
        self.assertEqual((report["failed"], report["work_sessions"]), (0, 1), report)
        mapped = {item["source_id"]: item["memory_id"] for item in report["items"]}
        restored = self.ok(self.call(target, f"/v1/sessions/{mapped[saved['id']]}"))
        self.assertEqual((restored["project_name"], restored["next_steps"], restored["resources"][0]["value"],
                          restored["memory_links"][0]["memory_id"]), ("Billing", ["Ship"], "https://example.com", mapped[note]))
        with target.open(request, timeout=10) as response:
            self.assertEqual(json.load(response)["data"]["work_sessions"], 0)


if __name__ == "__main__":
    unittest.main()
