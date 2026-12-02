"""Live PostgreSQL tests for provider settings, budget months, passage embeddings, hybrid
retrieval, assistant source selection, and project deletion guards. The provider is always mocked.
"""

import os
import unittest
import uuid
from datetime import date, datetime, timezone
from unittest.mock import patch

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:
    from tests import test_postgres_api as base
from backend.contextos import ai_budget, ai_provider
from backend.contextos.ai_worker import run_once as run_ai_once
from backend.contextos.database import connection
from evaluation.fake_embedding import fake_embed, fake_embed_many, fake_embedding

FIXTURE = base.PostgresApiTest.__dict__
AI_ENV = {"CONTEXT_OS_OPENAI_API_KEY": "test-not-real", "CONTEXT_OS_AI_ANSWER_MODEL": "test-answer-model"}
ANSWER = {"answer": "From the sources.", "claims": [{"text": "Supported", "kind": "fact", "source_ids": ["S1"]}]}


class FrozenDateTime(datetime):
    current = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current


class RetrievalTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def enable_ai(self, opener, csrf, limit=1_000_000):
        self.ok(self.call(opener, "/v1/ai/settings", "PUT", {
            "enabled": True, "monthly_token_limit": limit, "confirm_cloud_processing": True}, csrf))

    def drain(self, account_id, limit=20):
        runs = 0
        while run_ai_once(account_id=uuid.UUID(str(account_id))) and runs < limit:
            runs += 1
        return runs

    def snippet(self, opener, csrf, title, body, **extra):
        return self.ok(self.call(opener, "/v1/memories", "POST",
                                 {"kind": "snippet", "title": title, "body": body, **extra}, csrf), 201)["id"]

    def note(self, opener, csrf, title, note=""):
        return self.ok(self.call(opener, "/v1/memories", "POST",
                                 {"kind": "note", "title": title, "user_note": note}, csrf), 201)["id"]

    def assign(self, opener, csrf, memory_id, project_id):
        self.ok(self.call(opener, f"/v1/organization/memories/{memory_id}", "PUT",
                          {"project_ids": [project_id], "tag_ids": [], "collection_ids": []}, csrf))

    # 4a provider configuration ------------------------------------------------------

    def test_answer_model_has_no_default_and_provider_is_selectable(self):
        with patch.dict(os.environ, {"CONTEXT_OS_OPENAI_API_KEY": "test-not-real"}, clear=False):
            os.environ.pop("CONTEXT_OS_AI_ANSWER_MODEL", None)
            os.environ.pop("CONTEXT_OS_AI_EMBEDDING_MODEL", None)
            self.assertTrue(ai_provider.configured("embedding"))
            self.assertFalse(ai_provider.configured("answer"))
            self.assertIsNone(ai_provider.answer_model())
            self.assertEqual(ai_provider.embedding_model(), "text-embedding-3-small")
            with self.assertRaises(ai_provider.ProviderError):
                ai_provider.generate("x", "y", {})
            user, csrf = self.register()
            memory_id = self.note(user, csrf, "Ring observation")
            self.enable_ai(user, csrf)
            settings = self.ok(self.call(user, "/v1/ai/settings"))
            self.assertEqual((settings["configured"], settings["answers_available"], settings["answer_model"],
                              settings["embedding_model"], settings["provider"]),
                             (True, False, None, "text-embedding-3-small", "openai"))
            self.assertEqual(self.call(user, "/v1/ai/assist", "POST",
                                       {"task": "summary", "memory_ids": [memory_id]}, csrf)[0], 503)
            self.assertEqual(self.call(user, "/v1/ai/suggestions/analyze", "POST",
                                       {"memory_id": memory_id}, csrf)[0], 503)
            with patch("backend.contextos.ai_search.embed", side_effect=fake_embed):
                self.assertEqual(self.ok(self.call(user, "/v1/ai/search?q=ring"))["ai_status"], "ready")
            with patch.dict(os.environ, {"CONTEXT_OS_AI_EMBEDDING_MODEL": "custom-embed",
                                         "CONTEXT_OS_AI_ANSWER_MODEL": "verified-answer-model"}):
                settings = self.ok(self.call(user, "/v1/ai/settings"))
                self.assertEqual((settings["embedding_model"], settings["answer_model"], settings["answers_available"]),
                                 ("custom-embed", "verified-answer-model", True))
            with patch.dict(os.environ, {"CONTEXT_OS_AI_PROVIDER": "unknown"}):
                self.assertFalse(ai_provider.configured("embedding"))
                self.assertFalse(self.ok(self.call(user, "/v1/ai/settings"))["configured"])
        with patch.object(ai_provider.OpenAIProvider, "embed_many", return_value=([[0.1] * 12], 3)), \
             patch.dict(os.environ, {"CONTEXT_OS_OPENAI_API_KEY": "test-not-real"}):
            with self.assertRaises(ai_provider.ProviderError):
                ai_provider.embed("wrong width")

    # 4b budget month ---------------------------------------------------------------------

    def test_budget_settles_against_the_reserved_month(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        with patch.dict(os.environ, AI_ENV):
            self.enable_ai(user, csrf, limit=1000)
        with patch("backend.contextos.ai_budget.datetime", FrozenDateTime):
            FrozenDateTime.current = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
            month = ai_budget.reserve(account_id, 400)
            self.assertEqual(month, date(2026, 11, 1))
            refund_month = ai_budget.reserve(account_id, 300)
            FrozenDateTime.current = datetime(2026, 12, 1, 0, 0, 1, tzinfo=timezone.utc)
            ai_budget.settle(account_id, 400, 250, month)
            ai_budget.refund(account_id, 300, refund_month)
            december = ai_budget.reserve(account_id, 900)
        with connection() as db:
            rows = {row["month"]: row for row in db.execute(
                "SELECT month, used_tokens, reserved_tokens FROM ai_usage WHERE account_id = %s", (account_id,))}
        self.assertEqual((rows[date(2026, 11, 1)]["used_tokens"], rows[date(2026, 11, 1)]["reserved_tokens"]), (250, 0))
        self.assertEqual((december, rows[date(2026, 12, 1)]["reserved_tokens"]), (date(2026, 12, 1), 900))

    # 4c passage embeddings -----------------------------------------------------------------

    def test_passage_embeddings_batch_skip_requeue_and_cleanup(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        body = "\n\n".join(f"Paragraph {index} about orchard irrigation schedules and soil moisture readings. " * 12
                           for index in range(80))
        memory_id = self.snippet(user, csrf, "Orchard log", body)
        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=fake_embed) as single, \
             patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many) as batch:
            self.enable_ai(user, csrf)
            self.assertTrue(run_ai_once(account_id=uuid.UUID(account_id)))
            with connection() as db:
                passages = db.execute("SELECT count(*) AS n FROM content_passages WHERE memory_id = %s",
                                      (memory_id,)).fetchone()["n"]
                embedded = db.execute("SELECT count(*) AS n FROM passage_embeddings WHERE memory_id = %s",
                                      (memory_id,)).fetchone()["n"]
                job = db.execute("SELECT status FROM ai_embedding_jobs WHERE memory_id = %s", (memory_id,)).fetchone()
            self.assertGreater(passages, 64)
            self.assertEqual((embedded, job["status"]), (64, "pending"))
            self.assertTrue(all(len(call.args[0]) <= 32 for call in batch.call_args_list))
            self.drain(account_id)
            with connection() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM passage_embeddings WHERE memory_id = %s",
                                            (memory_id,)).fetchone()["n"], passages)
                self.assertEqual(db.execute("SELECT status FROM ai_embedding_jobs WHERE memory_id = %s",
                                            (memory_id,)).fetchone()["status"], "ready")
                memory_text = db.execute("SELECT count(*) AS n FROM memory_embeddings WHERE memory_id = %s",
                                         (memory_id,)).fetchone()["n"]
            self.assertEqual((memory_text, single.call_count), (1, 1))
            # Re-running an unchanged memory makes no provider calls.
            calls = batch.call_count
            with connection() as db:
                db.execute("UPDATE ai_embedding_jobs SET status = 'pending', attempt_count = 0 WHERE memory_id = %s",
                           (memory_id,))
            self.drain(account_id)
            self.assertEqual((batch.call_count, single.call_count), (calls, 1))
            # Editing the text deactivates the old content; its passage vectors go and new ones are queued.
            self.ok(self.call(user, f"/v1/memories/{memory_id}", "PATCH", {"body": "Short replacement about drip lines."}, csrf))
            with connection() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM passage_embeddings WHERE memory_id = %s",
                                            (memory_id,)).fetchone()["n"], 0)
            self.drain(account_id)
            with connection() as db:
                rows = db.execute("""SELECT p.body FROM passage_embeddings pe JOIN content_passages p ON p.id = pe.passage_id
                    WHERE pe.memory_id = %s""", (memory_id,)).fetchall()
            self.assertEqual([row["body"] for row in rows], ["Short replacement about drip lines."])
            self.ok(self.call(user, f"/v1/memories/{memory_id}", "DELETE", None, csrf))
            with connection() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM passage_embeddings WHERE account_id = %s",
                                            (account_id,)).fetchone()["n"], 0)
            # Disabling AI with derived-data deletion also removes passage vectors.
            other = self.snippet(user, csrf, "Second log", "Pruning notes for the pear trees.")
            self.drain(account_id)
            self.ok(self.call(user, "/v1/ai/settings", "PUT", {
                "enabled": False, "monthly_token_limit": 0, "delete_derived_data": True}, csrf))
            with connection() as db:
                self.assertEqual(db.execute("SELECT count(*) AS n FROM passage_embeddings WHERE memory_id = %s",
                                            (other,)).fetchone()["n"], 0)

    def test_passage_embedding_stops_when_over_budget(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        memory_id = self.snippet(user, csrf, "Budget", "word " * 3000)
        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=fake_embed), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many):
            self.enable_ai(user, csrf, limit=500)
            self.drain(account_id)
        with connection() as db:
            job = db.execute("SELECT status, error_code FROM ai_embedding_jobs WHERE memory_id = %s",
                             (memory_id,)).fetchone()
            reserved = db.execute("SELECT coalesce(sum(reserved_tokens), 0) AS n FROM ai_usage WHERE account_id = %s",
                                  (account_id,)).fetchone()["n"]
        self.assertEqual((job["status"], job["error_code"], reserved), ("failed", "over_budget", 0))

    # 4d hybrid search ------------------------------------------------------------------------------

    def test_hybrid_search_uses_passages_trust_weights_and_one_keyword_pass(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        filler = "General background on regional agriculture and planning. " * 30
        deep = self.snippet(user, csrf, "Field report", filler + "\n\nThe quantum lattice sensor failed at dawn. " + filler)
        newer = self.note(user, csrf, "Solar panel plan", "Install solar panel arrays")
        older = self.note(user, csrf, "Old solar panel plan", "solar panel solar panel solar panel roof")
        proposal = self.ok(self.call(user, "/v1/decisions", "POST", {
            "statement": "Adopt solar panel leasing", "origin": "reviewed_ai"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/memories/{older}/supersede", "POST", {"superseded_by": newer}, csrf))
        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=fake_embed), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many), \
             patch("backend.contextos.ai_search.embed", side_effect=fake_embed):
            self.enable_ai(user, csrf)
            self.drain(account_id)
            with connection() as db:
                db.execute("""UPDATE content_passages SET page_number = 4 WHERE memory_id = %s
                    AND body LIKE '%%quantum lattice%%'""", (deep,))
            from backend.contextos import search as search_module
            with patch("backend.contextos.ai_search.search_memories", wraps=search_module.search_memories) as keyword:
                result = self.ok(self.call(user, "/v1/ai/search?q=quantum%20lattice%20sensor"))
                self.assertEqual(keyword.call_count, 1)
            top = result["items"][0]
            self.assertEqual(top["id"], deep)
            self.assertIn("semantic_passage", top["match_reasons"])
            self.assertEqual(top["page_number"], 4)
            self.assertFalse(result["total_is_estimate"])
            self.assertEqual(result["total"], len(result["items"]))
            solar = self.ok(self.call(user, "/v1/ai/search?q=solar%20panel"))["items"]
            order = [item["id"] for item in solar]
            labels = {item["id"]: item["status_labels"] for item in solar}
            self.assertLess(order.index(newer), order.index(older))
            self.assertEqual((labels[older], labels[newer]), (["superseded"], []))
            self.assertIn("unconfirmed", labels[proposal])
            current_only = self.ok(self.call(user, "/v1/ai/search?q=solar%20panel&currency=current"))["items"]
            self.assertNotIn(older, {item["id"] for item in current_only})
            with patch("backend.contextos.ai_search.search_memories", wraps=search_module.search_memories) as keyword:
                self.ok(self.call(user, "/v1/ai/settings", "PUT", {"enabled": False, "monthly_token_limit": 0}, csrf))
                fallback = self.ok(self.call(user, "/v1/ai/search?q=solar%20panel"))
                self.assertEqual((keyword.call_count, fallback["ai_status"]), (1, "disabled"))
                self.assertEqual({item["id"]: item["status_labels"] for item in fallback["items"]}[older], ["superseded"])

    # 4e assistant source selection ------------------------------------------------------------------

    def test_assistant_selects_relevant_project_passages(self):
        user, csrf = self.register()
        account_id = self.started_accounts[-1]
        project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Botany"}, csrf), 201)["id"]
        relevant = self.snippet(user, csrf, "Leaf study", "Stomata close during drought to conserve water.")
        stale = self.note(user, csrf, "Old stomata theory", "Stomata stay open during drought")
        replacement = self.note(user, csrf, "Revised theory", "See the leaf study")
        semantic_only = self.snippet(user, csrf, "Chloroplast notes", "Chlorophyll absorbs light energy.")
        for memory_id in (relevant, stale, replacement, semantic_only):
            self.assign(user, csrf, memory_id, project)
        self.ok(self.call(user, f"/v1/memories/{stale}/supersede", "POST", {"superseded_by": replacement}, csrf))
        for index in range(14):  # newer, irrelevant memories that a recency rule would pick instead
            self.assign(user, csrf, self.note(user, csrf, f"Unrelated {index}", "Greenhouse inventory"), project)

        def themed(text):
            # Stand-in for a semantic model: questions and passages about photosynthesis share a vector.
            lowered = text.lower()
            if "photosynthesis" in lowered or "chlorophyll" in lowered:
                return [1.0] + [0.0] * 1535
            return fake_embedding(text)

        prompts = []

        def answer(instructions, prompt, schema, max_tokens):
            prompts.append(prompt)
            return ANSWER, 50, 20

        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=lambda text: (themed(text), 5)), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=lambda texts: ([themed(t) for t in texts], 5)), \
             patch("backend.contextos.ai_assistant.embed", side_effect=lambda text: (themed(text), 5)), \
             patch("backend.contextos.ai_assistant.generate", side_effect=answer):
            self.enable_ai(user, csrf)
            self.drain(account_id, limit=50)
            ask = lambda question, **extra: self.ok(self.call(user, "/v1/ai/assist", "POST", {
                "task": "question", "project_id": project, "question": question, **extra}, csrf))
            first = ask("Why do stomata close during drought?")
            self.assertEqual(first["source_selection"], "relevance")
            memories = [source["memory_id"] for source in first["sources"]]
            self.assertEqual(memories[0], relevant)
            self.assertNotIn(stale, memories)
            self.assertLessEqual(len(first["sources"]), 24)
            self.assertTrue(all(len(source["text"]) <= 1200 for source in first["sources"]))
            history = ask("Why do stomata close during drought?", include_history=True)
            stale_source = next(source for source in history["sources"] if source["memory_id"] == stale)
            self.assertEqual((stale_source["historical"], stale_source["currency"]), (True, "superseded"))
            self.assertFalse(history["cached"])
            self.assertTrue(ask("Why do stomata close during drought?")["cached"])
            semantic = ask("How does photosynthesis capture energy?")
            self.assertEqual(semantic["sources"][0]["memory_id"], semantic_only)
            self.assertIsNotNone(semantic["sources"][0]["passage_id"])
            fallback = ask("Zebra migration timing?")
            self.assertEqual(fallback["source_selection"], "relevance")  # vector search always ranks something
            self.assertEqual(len(prompts), 4)
            # Without embeddings the question falls back to keywords, then to recent project memories.
            with patch("backend.contextos.ai_assistant.configured",
                       side_effect=lambda task="embedding": task == "answer"):
                keyword_only = ask("Zebra migration timing?")
            self.assertEqual(keyword_only["source_selection"], "recent_fallback")
            self.assertNotIn(stale, [source["memory_id"] for source in keyword_only["sources"]])
            summary = self.ok(self.call(user, "/v1/ai/assist", "POST",
                                        {"task": "summary", "memory_ids": [stale]}, csrf))
            self.assertEqual((summary["source_selection"], summary["sources"][0]["historical"]), ("selected", True))

    # 4f project deletion ----------------------------------------------------------------------------

    def test_project_with_scoped_corrections_cannot_be_deleted(self):
        user, csrf = self.register()
        project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Scoped"}, csrf), 201)["id"]
        unrelated = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Free"}, csrf), 201)["id"]
        correction = self.ok(self.call(user, "/v1/corrections", "POST", {
            "corrected_statement": "Use Python", "scope": "project", "scope_ref": project}, csrf), 201)["id"]
        preference = self.ok(self.call(user, "/v1/preferences", "POST", {
            "statement": "Short answers", "category": "Length", "scope": "project", "scope_ref": project}, csrf), 201)["id"]
        status, result = self.call(user, f"/v1/organization/projects/{project}", "DELETE", None, csrf)
        self.assertEqual(status, 409, result)
        self.assertIn("2 correction(s) or preference(s)", result["detail"])
        self.ok(self.call(user, f"/v1/organization/projects/{unrelated}", "DELETE", None, csrf))
        self.ok(self.call(user, f"/v1/corrections/{correction}", "PATCH", {"scope": "global", "scope_ref": None}, csrf))
        self.assertEqual(self.call(user, f"/v1/organization/projects/{project}", "DELETE", None, csrf)[0], 409)
        self.ok(self.call(user, f"/v1/preferences/{preference}", "DELETE", None, csrf))
        self.ok(self.call(user, f"/v1/organization/projects/{project}", "DELETE", None, csrf))
        self.assertEqual(self.ok(self.call(user, f"/v1/corrections/{correction}"))["details"]["scope"], "global")


if __name__ == "__main__":
    unittest.main()
