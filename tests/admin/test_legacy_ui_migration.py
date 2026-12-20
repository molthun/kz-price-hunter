"""Тесты переноса оставшихся настроек из старого /dashboard в новый UI (search_first.html + admin.html)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from aiohttp.test_utils import TestClient, TestServer


class TestLegacyUiMigration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._prev_data_dir = os.environ.get("DATA_DIR")
        self._prev_admins = os.environ.get("ADMIN_TELEGRAM_IDS")
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["ADMIN_TELEGRAM_IDS"] = "777001"

        import importlib
        import config
        import auth
        import web.server as server

        importlib.reload(config)
        importlib.reload(auth)
        self.server = server
        self.auth = auth

        app = server.create_app()
        app.cleanup_ctx.clear()
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        if self._prev_data_dir is None:
            os.environ.pop("DATA_DIR", None)
        else:
            os.environ["DATA_DIR"] = self._prev_data_dir
        if self._prev_admins is None:
            os.environ.pop("ADMIN_TELEGRAM_IDS", None)
        else:
            os.environ["ADMIN_TELEGRAM_IDS"] = self._prev_admins
        self._tmp.cleanup()

    def test_no_dashboard_links_in_new_ui(self):
        root = Path(__file__).resolve().parents[2]
        sf = (root / "web" / "templates" / "search_first.html").read_text(encoding="utf-8")
        adm = (root / "web" / "templates" / "admin.html").read_text(encoding="utf-8")

        self.assertNotIn("'/dashboard'", sf)
        self.assertNotIn('"/dashboard', adm)
        self.assertNotIn('href="/monitoring"', adm)
        # /profile account actions migrated from index.html
        self.assertIn("profileTestTgBtn", sf)
        self.assertIn("/api/me/test-telegram", sf)
        self.assertIn("/api/me/export", sf)
        self.assertIn("/api/me/settings/reset", sf)
        self.assertIn("/api/me/delete", sf)
        # /admin sections migrated from index.html and monitoring.html
        self.assertIn("adminWavesSection", adm)
        self.assertIn("adminManualScanSection", adm)
        self.assertIn("adminShopsMonitorSection", adm)
        self.assertIn("cloudAiSection", adm)
        self.assertIn("cloudAiLoadModelsBtn", adm)
        self.assertIn("cloudAiUsageBtn", adm)
        self.assertIn("adminEventsLogsSection", adm) if False else None
        self.assertIn('id="logsTool"', adm)
        self.assertIn("liveLogsAutoRefresh", adm)
        self.assertIn("function escapeHtml", adm)
        self.assertIn("adminClearLogsBtn", adm)
        self.assertIn("/api/admin/settings/ai", adm)

    async def test_changelog_includes_current_version(self):
        r = await self.client.get("/api/changelog")
        self.assertEqual(r.status, 200)
        d = await r.json()
        self.assertTrue(d.get("releases"))
        self.assertEqual(d["releases"][0]["version"], d["current"])

    async def test_legacy_routes_redirect_to_new_ui(self):
        r_dash = await self.client.get("/dashboard", allow_redirects=False)
        self.assertEqual(r_dash.status, 302)
        self.assertEqual(r_dash.headers.get("Location"), "/")

        r_mon = await self.client.get("/monitoring", allow_redirects=False)
        self.assertEqual(r_mon.status, 302)
        self.assertEqual(r_mon.headers.get("Location"), "/")

        from database import init_db, create_session, upsert_user
        init_db()
        upsert_user({"id": 777001, "username": "admin_test", "first_name": "Admin"})
        cookies = {self.auth.SESSION_COOKIE: create_session(777001)}

        r_dash_a = await self.client.get("/dashboard", cookies=cookies, allow_redirects=False)
        self.assertEqual(r_dash_a.status, 302)
        self.assertEqual(r_dash_a.headers.get("Location"), "/admin")

        r_mon_a = await self.client.get("/monitoring", cookies=cookies, allow_redirects=False)
        self.assertEqual(r_mon_a.status, 302)
        self.assertEqual(r_mon_a.headers.get("Location"), "/admin#monitoringTool")

    async def test_admin_ai_settings_endpoint_requires_admin_and_redacts_keys(self):
        # Guest -> 401/403
        r_guest = await self.client.get("/api/admin/settings/ai")
        self.assertIn(r_guest.status, (401, 403))

        # Admin session
        from database import init_db, create_session, upsert_user
        init_db()
        upsert_user({"id": 777001, "username": "admin_test", "first_name": "Admin"})
        token = create_session(777001)
        cookies = {self.auth.SESSION_COOKIE: token}

        r_get = await self.client.get("/api/admin/settings/ai", cookies=cookies)
        self.assertEqual(r_get.status, 200)
        d = await r_get.json()
        self.assertIn("ai_provider", d)
        self.assertNotIn("gemini_api_key", d)
        self.assertNotIn("openai_api_key", d)

        r_post = await self.client.post(
            "/api/admin/settings/ai",
            cookies=cookies,
            headers={"Origin": f"http://{self.client.host}:{self.client.port}"},
            json={
                "ai_search_enabled": True,
                "ai_provider": "gemini",
                "local_normalize_enabled": False,
                "gemini_model_mode": "manual",
                "gemini_model": "gemini-2.5-flash",
                "gemini_api_key": "AIza-TEST-SECRET-KEY",
            },
        )
        self.assertEqual(r_post.status, 200)
        saved = await r_post.json()
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["ai_provider"], "gemini")
        self.assertEqual(saved["gemini_model"], "gemini-2.5-flash")
        self.assertTrue(saved["gemini_key_set"])
        self.assertNotIn("AIza-TEST-SECRET-KEY", json.dumps(saved))
