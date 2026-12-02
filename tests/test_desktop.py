"""Live PostgreSQL tests for desktop pairing and the token-scoped palette endpoints."""

import unittest

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import test_postgres_api as base
except ModuleNotFoundError:
    from tests import test_postgres_api as base
from backend.contextos.database import connection

FIXTURE = base.PostgresApiTest.__dict__


class DesktopTest(unittest.TestCase):
    setUpClass = FIXTURE["setUpClass"]
    tearDownClass = FIXTURE["tearDownClass"]
    _release_test_schema = FIXTURE["_release_test_schema"]
    call = FIXTURE["call"]
    register = FIXTURE["register"]

    def ok(self, result, status=200):
        self.assertEqual(result[0], status, result[1])
        return result[1]["data"]

    def pair(self, opener, csrf, device="Work laptop"):
        code = self.ok(self.call(opener, "/v1/desktop/pairings", "POST", None, csrf), 201)["code"]
        return code, self.ok(self.call(opener, "/v1/desktop/pair", "POST", {"code": code, "device_name": device}), 201)

    def test_pairing_is_one_use_expiring_and_scoped(self):
        user, csrf = self.register()
        self.assertEqual(self.call(user, "/v1/desktop/pairings", "POST")[0], 403)
        code, paired = self.pair(user, csrf)
        self.assertTrue(paired["token"].startswith("ctx_"))
        self.assertEqual((paired["client_kind"], sorted(paired["scopes"]), paired["name"]),
                         ("desktop", ["capture", "compile", "read"], "Work laptop"))
        # The code works once.
        self.assertEqual(self.call(user, "/v1/desktop/pair", "POST", {"code": code, "device_name": "Again"})[0], 401)
        self.assertEqual(self.call(user, "/v1/desktop/pair", "POST", {"code": "not-a-real-code-123", "device_name": "X"})[0], 401)
        # An expired code is refused.
        expired = self.ok(self.call(user, "/v1/desktop/pairings", "POST", None, csrf), 201)["code"]
        with connection() as db:
            db.execute("""UPDATE desktop_pairings SET created_at = now() - interval '11 minutes',
                expires_at = now() - interval '1 minute' WHERE used_at IS NULL""")
        self.assertEqual(self.call(user, "/v1/desktop/pair", "POST", {"code": expired, "device_name": "Late"})[0], 401)
        # A new code replaces an unused one.
        first = self.ok(self.call(user, "/v1/desktop/pairings", "POST", None, csrf), 201)["code"]
        second = self.ok(self.call(user, "/v1/desktop/pairings", "POST", None, csrf), 201)["code"]
        self.assertEqual(self.call(user, "/v1/desktop/pair", "POST", {"code": first, "device_name": "Old"})[0], 401)
        self.ok(self.call(user, "/v1/desktop/pair", "POST", {"code": second, "device_name": "Desk PC"}), 201)
        with connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM desktop_pairings WHERE expires_at > created_at + interval '10 minutes'").fetchone())
        tokens = self.ok(self.call(user, "/v1/tokens"))["items"]
        self.assertEqual(sorted(token["name"] for token in tokens if token["client_kind"] == "desktop"), ["Desk PC", "Work laptop"])
        # Desktop tokens cannot write proposals or use routes outside their scopes, and revocation is immediate.
        self.assertEqual(self.call(user, "/v1/token/session", bearer=paired["token"])[0], 200)
        self.ok(self.call(user, f"/v1/tokens/{paired['id']}/revoke", "POST", None, csrf))
        self.assertEqual(self.call(user, "/v1/token/search?q=x", bearer=paired["token"])[0], 401)

    def test_palette_search_preview_capture_and_access_log(self):
        user, csrf = self.register()
        _, paired = self.pair(user, csrf)
        bearer = paired["token"]
        first = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "snippet", "title": "Tray design",
                                                                   "body": "The tray menu offers Search and Capture."}, csrf), 201)["id"]
        second = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Tray shortcut", "user_note": "Ctrl+Shift+Space opens it"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/memories/{first}/supersede", "POST", {"superseded_by": second}, csrf))
        found = self.ok(self.call(user, "/v1/token/search?q=tray", bearer=bearer))
        labels = {item["id"]: item["status_labels"] for item in found["items"]}
        self.assertEqual(labels, {first: ["superseded"], second: []})
        preview = self.ok(self.call(user, f"/v1/token/memories/{first}/preview", bearer=bearer))
        self.assertEqual(preview["preview"], "The tray menu offers Search and Capture.")
        self.assertEqual([(item["id"], item["relation_type"], item["direction"]) for item in preview["related"]],
                         [(second, "supersedes", "incoming")])
        saved = self.ok(self.call(user, "/v1/token/captures/text", "POST", {
            "text": "Selected text from an editor\nsecond line", "source_app": "VS Code", "window_title": "main.rs",
            "url": "https://example.com/doc"}, bearer=bearer), 201)
        self.assertEqual((saved["title"], saved["kind"], saved["capture_context"]),
                         ("Selected text from an editor", "snippet",
                          {"source": "desktop", "app": "VS Code", "window_title": "main.rs", "url": "https://example.com/doc", "device": "Work laptop"}))
        detail = self.ok(self.call(user, f"/v1/memories/{saved['id']}"))
        self.assertEqual(detail["capture_context"]["device"], "Work laptop")
        self.assertEqual(self.ok(self.call(user, f"/v1/memories/{saved['id']}/content"))["body"], "Selected text from an editor\nsecond line")
        self.assertEqual(self.call(user, "/v1/token/captures/text", "POST", {"text": "x", "url": "javascript:alert(1)"}, bearer=bearer)[0], 422)
        self.assertEqual(self.call(user, "/v1/token/captures/text", "POST", {"text": "   "}, bearer=bearer)[0], 422)
        compiled = self.ok(self.call(user, "/v1/token/context/compile", "POST", {"objective": "tray"}, bearer=bearer), 201)
        self.assertTrue(compiled["sections"])
        log = self.ok(self.call(user, f"/v1/tokens/{paired['id']}/access-log"))["items"]
        self.assertEqual([entry["route"] for entry in log][:4], ["/v1/token/context/compile", "/v1/token/captures/text",
                                                                 "/v1/token/captures/text", "/v1/token/captures/text"])
        self.assertIn(saved["id"], log[3]["memory_ids"])
        self.assertIn("/v1/token/memories/{memory_id}/preview", [entry["route"] for entry in log])
        # A read-only token cannot capture; a capture-only token cannot search.
        reader = self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Reader", "client_kind": "api", "scopes": ["read"]}, csrf), 201)
        writer = self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Writer", "client_kind": "api", "scopes": ["capture"]}, csrf), 201)
        self.assertEqual(self.call(user, "/v1/token/captures/text", "POST", {"text": "x"}, bearer=reader["token"])[0], 403)
        self.assertEqual(self.call(user, "/v1/token/search?q=tray", bearer=writer["token"])[0], 403)
        # Unpairing revokes the desktop token itself.
        self.ok(self.call(user, "/v1/token/revoke", "POST", None, bearer=bearer))
        self.assertEqual(self.call(user, "/v1/token/session", bearer=bearer)[0], 401)

    def test_project_restriction_and_account_isolation(self):
        user, csrf = self.register()
        project = self.ok(self.call(user, "/v1/organization/projects", "POST", {"name": "Desktop"}, csrf), 201)["id"]
        inside = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Palette inside"}, csrf), 201)["id"]
        outside = self.ok(self.call(user, "/v1/memories", "POST", {"kind": "note", "title": "Palette outside"}, csrf), 201)["id"]
        self.ok(self.call(user, f"/v1/organization/memories/{inside}", "PUT", {"project_ids": [project], "tag_ids": [], "collection_ids": []}, csrf))
        restricted = self.ok(self.call(user, "/v1/tokens", "POST", {"name": "Scoped", "client_kind": "desktop",
                                                                     "scopes": ["read", "capture"], "project_ids": [project]}, csrf), 201)["token"]
        self.assertEqual([item["id"] for item in self.ok(self.call(user, "/v1/token/search?q=palette", bearer=restricted))["items"]], [inside])
        self.assertEqual(self.call(user, f"/v1/token/memories/{outside}/preview", bearer=restricted)[0], 404)
        self.assertEqual(self.call(user, "/v1/token/captures/text", "POST", {"text": "No project"}, bearer=restricted)[0], 403)
        saved = self.ok(self.call(user, "/v1/token/captures/text", "POST", {"text": "In project", "project_id": project}, bearer=restricted), 201)
        self.assertEqual(self.ok(self.call(user, f"/v1/memories/{saved['id']}"))["organization"]["projects"][0]["id"], project)
        # Another account's desktop token sees nothing of this account.
        other, other_csrf = self.register()
        _, theirs = self.pair(other, other_csrf, "Their laptop")
        self.assertEqual(self.ok(self.call(other, "/v1/token/search?q=palette", bearer=theirs["token"]))["items"], [])
        self.assertEqual(self.call(other, f"/v1/token/memories/{inside}/preview", bearer=theirs["token"])[0], 404)
        self.assertEqual(self.call(other, "/v1/token/captures/text", "POST", {"text": "x", "project_id": project},
                                   bearer=theirs["token"])[0], 404)
        self.assertNotIn("Their laptop", [token["name"] for token in self.ok(self.call(user, "/v1/tokens"))["items"]])


if __name__ == "__main__":
    unittest.main()
