"""Live PostgreSQL tests for the Context Compiler, context packets, secret scanning, and token access."""

import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZipFile

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:
    from tests import test_postgres_api as base
from backend.contextos.ai_worker import run_once as run_ai_once
from backend.contextos.database import connection
from backend.contextos.secret_scan import redact, scan
from evaluation.fake_embedding import fake_embed, fake_embed_many

FIXTURE = base.PostgresApiTest.__dict__
AI_ENV = {"CONTEXT_OS_OPENAI_API_KEY": "test-not-real", "CONTEXT_OS_AI_ANSWER_MODEL": "test-answer-model"}


class SecretScanTest(unittest.TestCase):
    def test_patterns_and_masking(self):
        samples = {
            "private_key": "-----BEGIN RSA PRIVATE KEY-----\nMIIE",
            "aws_access_key": "key AKIAIOSFODNN7EXAMPLE here",
            "github_token": "ghp_" + "a1B2c3D4e5" * 4,
            "api_key": "sk-proj-" + "x" * 30,
            "contextos_token": "ctx_" + "Q" * 40,
            "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
            "password_in_url": "postgres://admin:hunter22@db.example.com/app",
            "password_assignment": "password = correct-horse-battery",
            "payment_card": "card 4111 1111 1111 1111 exp",
        }
        for kind, text in samples.items():
            found = scan(text)
            self.assertIn(kind, {item["kind"] for item in found}, text)
            self.assertTrue(all("…" in item["excerpt"] or item["excerpt"] == "****" for item in found))
            self.assertNotIn(text.split()[-1] if kind == "payment_card" else "hunter22", json.dumps(found))
        for clean in ("Use Python 3.12 for the backend", "Order 1234 5678 shipped", "4111 1111 1111 1112",
                      "The password policy needs review", "https://example.com/docs"):
            self.assertEqual(scan(clean), [], clean)
        self.assertEqual(redact("token ghp_" + "a" * 36 + " end"), "token [redacted] end")


class CompilerTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def make(self, opener, csrf, path, body, status=201):
        return self.ok(self.call(opener, path, "POST", body, csrf), status)["id"]

    def assign(self, opener, csrf, memory_id, project_id):
        self.ok(self.call(opener, f"/v1/organization/memories/{memory_id}", "PUT",
                          {"project_ids": [project_id], "tag_ids": [], "collection_ids": []}, csrf))

    def corpus(self):
        """A small project with every kind of item the compiler handles."""
        user, csrf = self.register()
        ids = {"account": self.started_accounts[-1]}
        project = self.make(user, csrf, "/v1/organization/projects", {"name": "Billing service"})
        other = self.make(user, csrf, "/v1/organization/projects", {"name": "Marketing site"})
        ids.update(project=project, other=other)
        snippet = lambda title, body: self.make(user, csrf, "/v1/memories", {"kind": "snippet", "title": title, "body": body})
        note = lambda title, text, **extra: self.make(user, csrf, "/v1/memories", {"kind": "note", "title": title, "user_note": text, **extra})
        ids["evidence"] = snippet("Invoice retry design", "Invoice retries use exponential backoff with a 24 hour cap.")
        ids["copy"] = snippet("Invoice retry design copy", "Invoice retries use exponential backoff, with a 24-hour cap!")
        ids["contra"] = snippet("Retry incident review", "Invoice retries without a cap caused duplicate charges.")
        ids["noise"] = snippet("Office plants", "Water the ferns on Mondays.")
        ids["outside"] = snippet("Invoice retries elsewhere", "Invoice retries in the marketing site are not relevant.")
        ids["question"] = note("How should invoice retries notify customers?", "Email or in-app?", memory_type="question")
        ids["old_decision"] = self.make(user, csrf, "/v1/decisions", {"statement": "Retry invoices every hour forever"})
        ids["decision"] = self.make(user, csrf, "/v1/decisions", {
            "statement": "Retry invoices with exponential backoff", "reasoning": "Avoid duplicate charges",
            "rejected_alternatives": ["Fixed hourly retries"], "constraints": ["Never charge twice"]})
        ids["proposal"] = self.make(user, csrf, "/v1/decisions", {"statement": "Move invoices to a queue", "origin": "reviewed_ai"})
        ids["stale_ref"] = note("Invoice retry runbook", "Follows the hourly retry plan")
        for key in ("evidence", "copy", "contra", "noise", "question", "old_decision", "decision", "proposal", "stale_ref"):
            self.assign(user, csrf, ids[key], project)
        self.assign(user, csrf, ids["outside"], other)
        self.ok(self.call(user, f"/v1/memories/{ids['old_decision']}/supersede", "POST", {"superseded_by": ids["decision"]}, csrf))
        self.make(user, csrf, "/v1/relationships", {"from_memory_id": ids["evidence"], "to_memory_id": ids["contra"],
                                                    "relation_type": "contradicts", "explanation": "Cap or no cap"})
        self.make(user, csrf, "/v1/relationships", {"from_memory_id": ids["stale_ref"], "to_memory_id": ids["old_decision"],
                                                    "relation_type": "depends_on", "explanation": "Runbook follows the old plan"})
        correction = lambda body: self.make(user, csrf, "/v1/corrections", body)
        ids["c_global"] = correction({"corrected_statement": "Amounts are in cents, not dollars"})
        ids["c_project"] = correction({"corrected_statement": "Billing uses UTC dates", "scope": "project", "scope_ref": project})
        ids["c_other"] = correction({"corrected_statement": "Marketing uses British spelling", "scope": "project", "scope_ref": other})
        ids["c_app"] = correction({"corrected_statement": "In VS Code use tabs", "scope": "application", "scope_ref": "VS Code"})
        ids["c_disabled"] = correction({"corrected_statement": "Old rule"})
        self.ok(self.call(user, f"/v1/corrections/{ids['c_disabled']}/disable", "POST", None, csrf))
        ids["c_expired"] = correction({"corrected_statement": "Short answers today", "scope": "temporary",
                                       "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()})
        with connection() as db:
            db.execute("UPDATE memory_corrections SET expires_at = now() - interval '1 minute' WHERE memory_id = %s", (ids["c_expired"],))
        ids["c_proposed"] = correction({"corrected_statement": "Invoices are monthly", "origin": "reviewed_ai"})
        ids["pref"] = self.make(user, csrf, "/v1/preferences", {"statement": "Explain trade-offs", "category": "Style"})
        return user, csrf, ids

    def compile(self, user, csrf, **body):
        payload = {"objective": "Plan invoice retry behaviour", "mode": "balanced"} | body
        return self.ok(self.call(user, "/v1/context/compile", "POST", payload, csrf), 201)

    @staticmethod
    def included(packet):
        return {(section["key"], item["memory_id"]) for section in packet["sections"] for item in section["items"]}

    @staticmethod
    def excluded(packet):
        return {(item["memory_id"], item["exclusion_reason"]) for item in packet["excluded"]}

    def test_pipeline_scope_supersession_conflicts_and_sections(self):
        user, csrf, ids = self.corpus()
        packet = self.compile(user, csrf, project_id=ids["project"], active_context={"app": "VS Code", "window_title": "billing.py"})
        self.assertEqual(packet["retrieval"], "keyword")
        included, excluded = self.included(packet), self.excluded(packet)
        sections = [section["key"] for section in packet["sections"]]
        self.assertEqual(sections, ["corrections", "confirmed_decisions", "rejected_alternatives", "constraints",
                                    "preferences", "conflicts", "open_questions", "evidence"])
        # Evidence is saved text from this project, deduplicated; irrelevant and other-project items stay out.
        self.assertIn(("evidence", ids["evidence"]), included)
        self.assertNotIn(("evidence", ids["noise"]), included)
        self.assertNotIn(ids["outside"], {memory for _, memory in included} | {memory for memory, _ in excluded})
        self.assertIn((ids["copy"], "duplicate"), excluded)
        # Decisions: confirmed in, superseded out, AI proposal out until confirmed.
        self.assertIn(("confirmed_decisions", ids["decision"]), included)
        self.assertIn((ids["old_decision"], "superseded"), excluded)
        self.assertIn((ids["proposal"], "unconfirmed"), excluded)
        self.assertIn(("rejected_alternatives", ids["decision"]), included)
        self.assertIn(("constraints", ids["decision"]), included)
        # Corrections: global, this project, and the caller's application apply; the rest are explained.
        for key in ("c_global", "c_project", "c_app"):
            self.assertIn(("corrections", ids[key]), included)
        self.assertIn((ids["c_other"], "out_of_scope"), excluded)
        self.assertIn((ids["c_disabled"], "inactive"), excluded)
        self.assertIn((ids["c_expired"], "inactive"), excluded)
        self.assertIn((ids["c_proposed"], "unconfirmed"), excluded)
        self.assertIn(("open_questions", ids["question"]), included)
        conflicts = next(section for section in packet["sections"] if section["key"] == "conflicts")["items"]
        texts = " ".join(item["text"] for item in conflicts)
        self.assertIn("contradicts", texts)
        self.assertIn("superseded decision", texts)
        # Every included item says why it is there and how much to trust it, with its source.
        for section in packet["sections"]:
            for item in section["items"]:
                self.assertTrue(item["reason"] and item["trust_label"] and item["memory_id"])
        self.assertEqual(packet["active_context"]["provenance"], "supplied by the web app")
        self.assertLessEqual(packet["estimated_tokens"], packet["token_budget"])
        # Same data, same objective: same packet.
        again = self.compile(user, csrf, project_id=ids["project"], active_context={"app": "VS Code", "window_title": "billing.py"})
        flatten = lambda value: [(s["key"], i["memory_id"], i["text"]) for s in value["sections"] for i in s["items"]]
        self.assertEqual(flatten(again), flatten(packet))
        # Without the app signal the application-scoped correction is out of scope.
        plain = self.compile(user, csrf, project_id=ids["project"])
        self.assertIn((ids["c_app"], "out_of_scope"), self.excluded(plain))
        # History and proposals on request, clearly labelled.
        history = self.compile(user, csrf, project_id=ids["project"], include_history=True, include_proposals=True)
        labels = {item["memory_id"]: item["trust_label"] for section in history["sections"] for item in section["items"]}
        self.assertEqual(labels[ids["old_decision"]], "historical")
        self.assertEqual(labels[ids["proposal"]], "proposal")
        self.assertIn("proposals", [section["key"] for section in history["sections"]])
        # Without a project, project-scoped corrections are out of scope.
        unscoped = self.compile(user, csrf)
        self.assertIn((ids["c_project"], "out_of_scope"), self.excluded(unscoped))

    def test_budget_keeps_decisions_and_corrections_first(self):
        user, csrf, ids = self.corpus()
        tight = self.compile(user, csrf, project_id=ids["project"], mode="custom", token_budget=200)
        included = self.included(tight)
        self.assertIn(("confirmed_decisions", ids["decision"]), included)
        self.assertIn(("corrections", ids["c_global"]), included)
        self.assertIn((ids["evidence"], "over_budget"), self.excluded(tight))
        self.assertLessEqual(tight["estimated_tokens"], 200)
        self.assertNotIn("evidence", [section["key"] for section in tight["sections"]])
        self.assertEqual(self.call(user, "/v1/context/compile", "POST", {"objective": "x", "mode": "custom"}, csrf)[0], 422)
        self.assertEqual(self.call(user, "/v1/context/compile", "POST", {"objective": "?!", "mode": "quick"}, csrf)[0], 422)

    def test_packet_editing_feedback_approval_exports_and_secrets(self):
        user, csrf, ids = self.corpus()
        packet = self.compile(user, csrf, project_id=ids["project"])
        evidence = next(section for section in packet["sections"] if section["key"] == "evidence")["items"][0]
        decision = next(section for section in packet["sections"] if section["key"] == "confirmed_decisions")["items"][0]
        base_url = f"/v1/context/packets/{packet['id']}"
        self.assertEqual(self.call(user, f"{base_url}/export")[0], 409)
        edited = self.ok(self.call(user, f"{base_url}/items/{decision['id']}", "PATCH",
                                   {"text": "Retry with backoff. password = hunter2hunter2"}, csrf))
        flagged = edited["secret_findings"]
        self.assertEqual([item["kind"] for item in flagged], ["password_assignment"])
        self.assertNotIn("hunter2hunter2", json.dumps(flagged))
        status, refused = self.call(user, f"{base_url}/approve", "POST", {}, csrf)
        self.assertEqual(status, 409, refused)
        acknowledged = self.ok(self.call(user, f"{base_url}/approve", "POST", {"acknowledge_secrets": True}, csrf))
        self.assertEqual(acknowledged["status"], "approved")
        self.assertIsNotNone(acknowledged["secrets_acknowledged_at"])
        redacted = self.ok(self.call(user, f"{base_url}/redact", "POST", None, csrf))
        self.assertEqual((redacted["status"], redacted["redacted"], redacted["secret_findings"]), ("draft", 1, []))
        self.ok(self.call(user, f"{base_url}/items/{evidence['id']}", "PATCH", {"included": False}, csrf))
        self.ok(self.call(user, f"{base_url}/items/{decision['id']}", "PATCH", {"ordinal": 0}, csrf))
        renamed = self.ok(self.call(user, base_url, "PATCH", {"objective": "Plan invoice retries for Q1"}, csrf))
        self.assertIn(evidence["id"], {item["id"] for item in renamed["excluded"]})
        with connection() as db:
            feedback = db.execute("""SELECT action, section FROM context_packet_feedback WHERE packet_id = %s
                ORDER BY created_at""", (packet["id"],)).fetchall()
            columns = {row["column_name"] for row in db.execute("""SELECT column_name FROM information_schema.columns
                WHERE table_name = 'context_packet_feedback' AND table_schema = current_schema()""")}
        self.assertEqual([row["action"] for row in feedback], ["edited", "redacted", "excluded", "reordered", "objective_edited"])
        self.assertFalse(columns & {"text", "objective", "title"})
        self.assertEqual(self.ok(self.call(user, f"{base_url}/approve", "POST", {}, csrf))["status"], "approved")
        with user.open(self.base + f"{base_url}/export?format=markdown", timeout=5) as response:
            markdown = response.read().decode()
        self.assertIn("# Context: Plan invoice retries for Q1", markdown)
        self.assertIn("## Confirmed decisions", markdown)
        self.assertIn("[redacted]", markdown)
        self.assertIn("## Sources", markdown)
        self.assertRegex(markdown, r"\[1\] .+ \(memory [0-9a-f-]{36}")
        self.assertNotIn("Office plants", markdown)
        with user.open(self.base + f"{base_url}/export?format=json", timeout=5) as response:
            exported = json.load(response)
        self.assertEqual(exported["schema"], "contextos-context-packet/1")
        cited = {item["source"]["memory_id"] for section in exported["sections"] for item in section["items"]}
        self.assertIn(ids["decision"], cited)
        self.assertEqual(len(self.ok(self.call(user, "/v1/context/packets"))["items"]), 1)
        # Deleting a memory removes the packet text derived from it.
        self.ok(self.call(user, f"/v1/memories/{ids['decision']}", "DELETE", None, csrf))
        after = self.ok(self.call(user, base_url))
        self.assertNotIn(ids["decision"], {item["memory_id"] for section in after["sections"] for item in section["items"]})
        self.ok(self.call(user, base_url, "DELETE", None, csrf))
        self.assertEqual(self.call(user, base_url)[0], 404)

    def test_packets_are_account_scoped(self):
        user, csrf, ids = self.corpus()
        packet = self.compile(user, csrf, project_id=ids["project"])
        intruder, intruder_csrf = self.register()
        url = f"/v1/context/packets/{packet['id']}"
        item = packet["sections"][0]["items"][0]["id"]
        self.assertEqual(self.ok(self.call(intruder, "/v1/context/packets"))["items"], [])
        for method, path, body in (("GET", url, None), ("PATCH", url, {"objective": "x"}),
                                   ("PATCH", f"{url}/items/{item}", {"included": False}), ("POST", f"{url}/approve", {}),
                                   ("POST", f"{url}/redact", None), ("GET", f"{url}/export", None), ("DELETE", url, None)):
            self.assertEqual(self.call(intruder, path, method, body, intruder_csrf)[0], 404, (method, path))
        self.assertEqual(self.call(intruder, "/v1/context/compile", "POST",
                                   {"objective": "invoice", "project_id": ids["project"]}, intruder_csrf)[0], 404)
        intruder_packet = self.ok(self.call(intruder, "/v1/context/compile", "POST", {"objective": "invoice retry"}, intruder_csrf), 201)
        self.assertEqual(intruder_packet["sections"], [])
        self.assertEqual(self.call(user, url, "PATCH", {"objective": "x"})[0], 403)

    def test_token_compile_scope_project_restriction_and_log(self):
        user, csrf, ids = self.corpus()
        token = lambda **body: self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Agent", "client_kind": "mcp"} | body, csrf), 201)
        reader = token(scopes=["read"])
        scoped = token(scopes=["compile"], project_ids=[ids["project"]])
        wide = token(scopes=["compile"])
        body = {"objective": "Plan invoice retry behaviour", "project_id": ids["project"]}
        self.assertEqual(self.call(user, "/v1/token/context/compile", "POST", body, bearer=reader["token"])[0], 403)
        self.assertEqual(self.call(user, "/v1/token/context/compile", "POST", {"objective": "invoice"}, bearer=scoped["token"])[0], 403)
        self.assertEqual(self.call(user, "/v1/token/context/compile", "POST", body | {"project_id": ids["other"]},
                                   bearer=scoped["token"])[0], 403)
        packet = self.ok(self.call(user, "/v1/token/context/compile", "POST", body, bearer=scoped["token"]), 201)
        memories = {item["memory_id"] for section in packet["sections"] for item in section["items"]}
        # A project-restricted token sees only memories assigned to its projects (not global corrections).
        self.assertNotIn(ids["c_global"], memories)
        self.assertIn(ids["decision"], memories)
        self.assertNotIn("excluded", packet)
        self.assertEqual(packet["created_via"], "token")
        self.assertIn("Agent", packet["active_context"]["provenance"] if packet["active_context"] else "Agent")
        log = self.ok(self.call(user, f"/v1/tokens/{scoped['id']}/access-log"))["items"]
        self.assertEqual(log[0]["route"], "/v1/token/context/compile")
        self.assertEqual(set(log[0]["memory_ids"]), memories)
        self.assertEqual(self.call(user, f"/v1/token/context/packets/{packet['id']}", bearer=scoped["token"])[0], 200)
        unscoped_packet = self.ok(self.call(user, "/v1/context/compile", "POST", {"objective": "invoice retry"}, csrf), 201)
        self.assertEqual(self.call(user, f"/v1/token/context/packets/{unscoped_packet['id']}", bearer=scoped["token"])[0], 404)
        # Token responses never carry likely secrets.
        self.make(user, csrf, "/v1/memories", {"kind": "snippet", "title": "Invoice retry config",
                                                "body": "Invoice retry webhook token: ghp_" + "Z" * 36})
        leaked = self.ok(self.call(user, "/v1/token/context/compile", "POST", {"objective": "invoice retry webhook"},
                                   bearer=wide["token"]), 201)
        self.assertNotIn("Z" * 10, json.dumps(leaked))
        self.assertIn("[redacted]", json.dumps(leaked))

    def test_hybrid_retrieval_when_ai_enabled(self):
        user, csrf, ids = self.corpus()
        with patch.dict(os.environ, AI_ENV), \
             patch("backend.contextos.ai_worker.embed", side_effect=fake_embed), \
             patch("backend.contextos.ai_worker.embed_many", side_effect=fake_embed_many), \
             patch("backend.contextos.packets.embed", side_effect=fake_embed):
            self.ok(self.call(user, "/v1/ai/settings", "PUT", {"enabled": True, "monthly_token_limit": 1_000_000,
                                                                "confirm_cloud_processing": True}, csrf))
            while run_ai_once(account_id=uuid.UUID(ids["account"])):
                pass
            packet = self.compile(user, csrf, project_id=ids["project"])
        self.assertEqual(packet["retrieval"], "hybrid")
        evidence = next(section for section in packet["sections"] if section["key"] == "evidence")["items"]
        self.assertTrue(any("semantic match" in item["reason"] for item in evidence))
        self.assertTrue(any(item["passage_id"] for item in evidence))

    def test_export_import_round_trip_with_packets(self):
        user, csrf, ids = self.corpus()
        packet = self.compile(user, csrf, project_id=ids["project"])
        self.ok(self.call(user, f"/v1/context/packets/{packet['id']}/approve", "POST", {}, csrf))
        with user.open(self.base + "/v1/export", timeout=10) as response:
            archive = response.read()
        with ZipFile(BytesIO(archive)) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
        self.assertEqual((manifest["version"], manifest["context_packet_count"]), (6, 1))
        target, target_csrf = self.register()
        request = Request(self.base + "/v1/import?format=contextos", data=archive, method="POST",
                          headers={"X-CSRF-Token": target_csrf, "Content-Type": "application/zip"})
        with target.open(request, timeout=10) as response:
            report = json.load(response)["data"]
        self.assertEqual((report["failed"], report["context_packets"]), (0, 1), report)
        imported = self.ok(self.call(target, "/v1/context/packets"))["items"]
        self.assertEqual((len(imported), imported[0]["status"], imported[0]["project_name"]), (1, "draft", "Billing service"))
        restored = self.ok(self.call(target, f"/v1/context/packets/{imported[0]['id']}"))
        mapped = {item["source_id"]: item["memory_id"] for item in report["items"]}
        self.assertEqual(self.included(restored), {(key, mapped[memory]) for key, memory in self.included(packet)})
        with target.open(request, timeout=10) as response:
            self.assertEqual(json.load(response)["data"]["context_packets"], 0)

        def broken(name, body):
            if name == "context_packet_items.jsonl":
                rows = [json.loads(line) for line in body.decode().splitlines()]
                rows[0]["section"] = "gossip"
                return "".join(json.dumps(row) + "\n" for row in rows).encode()
            return body
        damaged = BytesIO()
        with ZipFile(BytesIO(archive)) as source, ZipFile(damaged, "w") as out:
            for name in source.namelist():
                out.writestr(name, broken(name, source.read(name)))
        fresh, fresh_csrf = self.register()
        bad = Request(self.base + "/v1/import?format=contextos", data=damaged.getvalue(), method="POST",
                      headers={"X-CSRF-Token": fresh_csrf})
        with self.assertRaises(HTTPError) as error:
            fresh.open(bad, timeout=10)
        self.assertEqual(error.exception.code, 422)


if __name__ == "__main__":
    unittest.main()
