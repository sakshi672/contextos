"""Live PostgreSQL tests for account deletion, redaction before AI calls, memory redaction, and the privacy center."""

import os
import uuid
from unittest.mock import patch

import unittest

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:
    from tests import test_postgres_api as base
from backend.contextos.ai_worker import run_once as run_ai_once
from backend.contextos.database import connection
from backend.contextos.storage import path_for
from evaluation.fake_embedding import fake_embed, fake_embed_many

FIXTURE = base.PostgresApiTest.__dict__
AI_ENV = {"CONTEXT_OS_OPENAI_API_KEY": "test-not-real", "CONTEXT_OS_AI_ANSWER_MODEL": "test-answer-model"}
SECRET = "ghp_" + "S3cr3t" * 7


class PrivacyTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]
    extract_test_document = FIXTURE["extract_test_document"]

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def rows_for(self, account_id) -> dict:
        """Count rows referencing the account in every table that has an account_id column."""
        with connection() as db:
            tables = [row["table_name"] for row in db.execute("""SELECT table_name FROM information_schema.columns
                WHERE table_schema = current_schema() AND column_name = 'account_id' ORDER BY table_name""")]
            counts = {table: db.execute(f'SELECT count(*) AS n FROM "{table}" WHERE account_id = %s', (account_id,)).fetchone()["n"]
                      for table in tables}
            counts["accounts"] = db.execute("SELECT count(*) AS n FROM accounts WHERE id = %s", (account_id,)).fetchone()["n"]
        return {table: count for table, count in counts.items() if count}

    def populate(self, user, csrf, account_id):
        """Touch as many owned tables as practical."""
        project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Everything"}, csrf), 201)["id"]
        tag = self.ok(self.call(user, "/v1/organization/tags", "POST", {"name": "All"}, csrf), 201)["id"]
        snippet = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "snippet", "title": "Text", "body": "Body text"}, csrf), 201)["id"]
        note = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Note", "user_note": "x marks"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/memories/{note}/annotations", "POST", {"location_kind": "note", "quote": "x",
                                                                              "start_offset": 0, "end_offset": 1}, csrf), 201)
        self.ok(self.call(user, f"/v1/organization/memories/{snippet}", "PUT", {"project_ids": [project], "tag_ids": [tag], "collection_ids": []}, csrf))
        self.ok(self.call(user, "/v1/relationships", "POST", {"from_memory_id": note, "to_memory_id": snippet,
                                                              "relation_type": "related", "explanation": "x"}, csrf), 201)
        self.ok(self.call(user, "/v1/decisions", "POST", {"statement": "Decide", "project_ids": [project]}, csrf), 201)
        self.ok(self.call(user, "/v1/corrections", "POST", {"corrected_statement": "Fix"}, csrf), 201)
        self.ok(self.call(user, "/v1/preferences", "POST", {"statement": "Prefer", "category": "Style"}, csrf), 201)
        self.ok(self.call(user, "/v1/sessions", "POST", {"objective": "Work", "project_id": project, "next_steps": ["Next"],
                                                          "resources": [{"kind": "url", "value": "https://example.com"}]}, csrf), 201)
        packet = self.ok(self.call(user, "/v1/context/compile", "POST", {"objective": "body text decide", "project_id": project}, csrf), 201)
        self.ok(self.call(user, f"/v1/context/packets/{packet['id']}/items/{packet['sections'][0]['items'][0]['id']}", "PATCH",
                          {"included": False}, csrf))
        token = self.ok(self.call(user, "/v1/tokens", "POST", {"name": "T", "client_kind": "api", "scopes": ["read"]}, csrf), 201)
        self.ok(self.call(user, "/v1/token/memories", bearer=token["token"]))
        self.ok(self.call(user, "/v1/desktop/pairings", "POST", None, csrf), 201)
        self.ok(self.call(user, "/v1/extension/pairings", "POST", None, csrf), 201)
        self.ok(self.call(user, "/v1/account/preferences", "PUT", {"redact_on_capture": True}, csrf))
        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=fake_embed), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many):
            self.ok(self.call(user, "/v1/ai/settings", "PUT", {"enabled": True, "monthly_token_limit": 1_000_000,
                                                                "confirm_cloud_processing": True}, csrf))
            while run_ai_once(account_id=uuid.UUID(account_id)):
                pass
        return snippet

    def test_account_deletion_removes_everything_and_only_that_account(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        bystander, bystander_csrf = self.register()
        bystander_id = self.started_accounts[-1]
        self.populate(user, csrf, account_id)
        kept = self.ok(self.call(bystander, "/v1/memories", "POST", {"kind": "note", "title": "Keep me"}, bystander_csrf), 201)["id"]
        # A stored original file on disk.
        from urllib.request import Request
        request = Request(self.base + "/v1/uploads/text?filename=notes.txt", data=b"original bytes", method="POST",
                          headers={"X-CSRF-Token": csrf, "Content-Type": "text/plain"})
        with user.open(request, timeout=5):
            pass
        with connection() as db:
            key = db.execute("SELECT object_key FROM memory_assets WHERE account_id = %s", (account_id,)).fetchone()["object_key"]
        self.assertTrue(path_for(key).exists())
        before = self.rows_for(account_id)
        for table in ("memories", "memory_decisions", "memory_sessions", "session_resources", "context_packets",
                      "context_packet_items", "context_packet_feedback", "api_tokens", "token_access_log", "memory_embeddings",
                      "ai_usage", "ai_provider_calls", "account_preferences", "desktop_pairings", "sessions", "memory_assets"):
            self.assertIn(table, before, table)
        self.assertEqual(self.call(user, "/v1/account/delete", "POST", {"password": "test-password-very-long", "confirmation": "delete"}, csrf)[0], 422)
        self.assertEqual(self.call(user, "/v1/account/delete", "POST", {"password": "wrong-password-123", "confirmation": "DELETE MY ACCOUNT"}, csrf)[0], 403)
        self.assertEqual(self.call(user, "/v1/account/delete", "POST", {"password": "test-password-very-long", "confirmation": "DELETE MY ACCOUNT"})[0], 403)
        result = self.ok(self.call(user, "/v1/account/delete", "POST", {"password": "test-password-very-long",
                                                                        "confirmation": "DELETE MY ACCOUNT"}, csrf))
        self.assertEqual((result["deleted"], result["files"], result["files_pending_removal"]), (True, 1, 0))
        self.assertEqual(self.rows_for(account_id), {})
        self.assertFalse(path_for(key).exists())
        self.assertEqual(self.call(user, "/v1/memories")[0], 401)
        # The other account is untouched.
        self.assertEqual(self.ok(self.call(bystander, f"/v1/memories/{kept}"))["title"], "Keep me")
        self.assertIn("memories", self.rows_for(bystander_id))

    def test_secrets_are_redacted_before_ai_calls_and_logged_without_content(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        memory_id = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "snippet", "title": "Deploy notes",
                                                                       "body": f"Deploy with token {SECRET} please"}, csrf), 201)["id"]
        sent = []

        def capture_many(texts):
            sent.extend(texts)
            return fake_embed_many(texts)

        def capture_one(text):
            sent.append(text)
            return fake_embed(text)
        answer = {"answer": "ok", "claims": [{"text": "x", "kind": "fact", "source_ids": ["S1"]}]}
        with patch.dict(os.environ, AI_ENV), patch("backend.contextos.ai_worker.embed", side_effect=capture_one), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=capture_many), \
             patch("backend.contextos.ai_search.embed", side_effect=capture_one), \
             patch("backend.contextos.ai_assistant.generate", return_value=(answer, 10, 5)) as model:
            self.ok(self.call(user, "/v1/ai/settings", "PUT", {"enabled": True, "monthly_token_limit": 1_000_000,
                                                                "confirm_cloud_processing": True}, csrf))
            while run_ai_once(account_id=uuid.UUID(account_id)):
                pass
            self.ok(self.call(user, f"/v1/ai/search?q=deploy%20{SECRET}"))
            self.ok(self.call(user, "/v1/ai/assist", "POST", {"task": "summary", "memory_ids": [memory_id]}, csrf))
        prompts = [call.args[1] for call in model.call_args_list]
        self.assertTrue(sent and prompts)
        self.assertTrue(all(SECRET not in text for text in sent + prompts))
        self.assertTrue(any("[redacted]" in text for text in sent))
        with connection() as db:
            calls = db.execute("SELECT purpose, redactions, memory_ids FROM ai_provider_calls WHERE account_id = %s ORDER BY at",
                               (account_id,)).fetchall()
            columns = {row["column_name"] for row in db.execute("""SELECT column_name FROM information_schema.columns
                WHERE table_name = 'ai_provider_calls' AND table_schema = current_schema()""")}
        self.assertEqual({row["purpose"] for row in calls}, {"embedding", "search_query", "answer"})
        self.assertTrue(all(row["redactions"] >= 1 for row in calls if row["purpose"] in ("search_query", "answer")))
        self.assertGreaterEqual(sum(row["redactions"] for row in calls if row["purpose"] == "embedding"), 1)
        self.assertFalse(columns & {"text", "prompt", "body", "content"})
        summary = self.ok(self.call(user, "/v1/privacy/summary"))
        self.assertEqual(summary["ai"]["memories_sent"][0]["id"], memory_id)
        self.assertTrue(summary["ai"]["provider_calls"])

    def test_memory_redaction_keeps_the_original_version(self):
        user, csrf = self.register()
        memory_id = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "snippet", "title": "Config",
                                                                       "body": f"token={SECRET}", "user_note": "password: hunter2hunter2"}, csrf), 201)["id"]
        found = self.ok(self.call(user, f"/v1/memories/{memory_id}/secrets"))
        self.assertEqual({item["field"] for item in found["findings"]}, {"saved_text", "note"})
        self.assertNotIn(SECRET, str(found))
        self.assertEqual(self.ok(self.call(user, f"/v1/search?q={SECRET}"))["total"], 1)
        result = self.ok(self.call(user, f"/v1/memories/{memory_id}/redact", "POST", None, csrf))
        self.assertEqual((result["version"], result["previous_version_kept"]), (2, 1))
        self.assertEqual(self.ok(self.call(user, f"/v1/memories/{memory_id}/content"))["body"], "token=[redacted]")
        with connection() as db:
            old = db.execute("SELECT body, is_active FROM memory_contents WHERE memory_id = %s AND version = 1", (memory_id,)).fetchone()
        self.assertEqual((old["body"], old["is_active"]), (f"token={SECRET}", False))
        self.assertEqual(self.ok(self.call(user, f"/v1/search?q={SECRET}"))["total"], 0)
        self.assertEqual(self.call(user, f"/v1/memories/{memory_id}/redact", "POST", None, csrf)[0], 409)
        other, other_csrf = self.register()
        self.assertEqual(self.call(other, f"/v1/memories/{memory_id}/secrets")[0], 404)
        self.assertEqual(self.call(other, f"/v1/memories/{memory_id}/redact", "POST", None, other_csrf)[0], 404)
        self.assertFalse(self.ok(self.call(user, "/v1/account/preferences"))["redact_on_capture"])
        self.assertTrue(self.ok(self.call(user, "/v1/account/preferences", "PUT", {"redact_on_capture": True}, csrf))["redact_on_capture"])

    def test_privacy_summary_is_account_scoped(self):
        user, csrf = self.register()
        self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Mine"}, csrf), 201)
        token = self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Laptop", "client_kind": "desktop", "scopes": ["read"]}, csrf), 201)
        self.ok(self.call(user, "/v1/token/memories", bearer=token["token"]))
        summary = self.ok(self.call(user, "/v1/privacy/summary"))
        self.assertEqual(summary["stored"]["by_type"], [{"memory_type": "content", "kind": "note", "n": 1}])
        self.assertEqual([item["name"] for item in summary["access"]["tokens"]], ["Laptop"])
        self.assertEqual(summary["access"]["recent_requests"][0]["route"], "/v1/token/memories")
        other, _ = self.register()
        empty = self.ok(self.call(other, "/v1/privacy/summary"))
        self.assertEqual((empty["stored"]["by_type"], empty["access"]["tokens"], empty["access"]["recent_requests"]), ([], [], []))


if __name__ == "__main__":
    unittest.main()
