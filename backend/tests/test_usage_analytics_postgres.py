import os
from pathlib import Path
import sys
import unittest
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import db as route_db
from routes.auth_utils import hash_password


@unittest.skipUnless(
    os.getenv("NEMESIS_TEST_POSTGRES") == "1",
    "Integração PostgreSQL opcional",
)
class UsageAnalyticsPostgresTests(unittest.TestCase):
    def setUp(self):
        import main

        self.app = main.app
        self.previous_origin = os.environ.get("CSRF_TRUSTED_ORIGINS")
        self.previous_enabled = os.environ.get("USAGE_ANALYTICS_ENABLED")
        os.environ["CSRF_TRUSTED_ORIGINS"] = "http://127.0.0.1"
        os.environ["USAGE_ANALYTICS_ENABLED"] = "1"
        self.engine = route_db.initialize_engine()
        migration = (
            Path(__file__).resolve().parents[2] / "sql" / "usage_analytics.sql"
        ).read_text(encoding="utf-8")
        suffix = uuid.uuid4().hex[:12]
        self.admin_username = f"usage_admin_{suffix}"
        self.evaluator_username = f"usage_eval_{suffix}"
        self.password = f"Usage-{suffix}-pass"
        with self.engine.begin() as conn:
            conn.exec_driver_sql(migration)
            self.admin_id = self._create_user(conn, self.admin_username, "admin")
            self.evaluator_id = self._create_user(
                conn, self.evaluator_username, "avaliadorICT"
            )

    def _create_user(self, conn, username: str, role: str) -> int:
        user_id = conn.execute(
            text(
                """
                INSERT INTO public.users (username, password_hash, is_active)
                VALUES (:username, :password_hash, true)
                RETURNING id
                """
            ),
            {"username": username, "password_hash": hash_password(self.password)},
        ).scalar_one()
        conn.execute(
            text(
                """
                INSERT INTO public.user_roles (user_id, role_id)
                SELECT :user_id, id FROM public.roles WHERE name = :role
                """
            ),
            {"user_id": user_id, "role": role},
        )
        return int(user_id)

    def tearDown(self):
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM public.usage_events "
                    "WHERE username_snapshot IN (:admin, :evaluator)"
                ),
                {
                    "admin": self.admin_username,
                    "evaluator": self.evaluator_username,
                },
            )
            conn.execute(
                text("DELETE FROM public.users WHERE id IN (:admin_id, :evaluator_id)"),
                {"admin_id": self.admin_id, "evaluator_id": self.evaluator_id},
            )
        route_db.dispose_engine()
        if self.previous_origin is None:
            os.environ.pop("CSRF_TRUSTED_ORIGINS", None)
        else:
            os.environ["CSRF_TRUSTED_ORIGINS"] = self.previous_origin
        if self.previous_enabled is None:
            os.environ.pop("USAGE_ANALYTICS_ENABLED", None)
        else:
            os.environ["USAGE_ANALYTICS_ENABLED"] = self.previous_enabled

    def _login(self, client: TestClient, username: str) -> str:
        response = client.post(
            "/auth/login",
            json={"username": username, "password": self.password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["csrf_token"]

    def test_login_usage_dashboard_and_non_admin_forbidden(self):
        admin = TestClient(
            self.app,
            base_url="http://127.0.0.1",
            client=("127.0.0.1", 50000),
        )
        csrf_token = self._login(admin, self.admin_username)
        tracked = admin.post(
            "/api/client-events",
            json={"event": "fracionamento_geografico.exportar_csv"},
            headers={"Origin": "http://127.0.0.1", "X-CSRF-Token": csrf_token},
        )
        self.assertEqual(tracked.status_code, 204, tracked.text)

        overview = admin.get("/admin/usage/overview")
        self.assertEqual(overview.status_code, 200, overview.text)
        payload = overview.json()
        self.assertGreaterEqual(payload["summary"]["successful_logins"], 1)
        self.assertTrue(
            any(
                row["feature_code"] == "fracionamento_geografico"
                for row in payload["by_feature"]
            )
        )

        evaluator = TestClient(
            self.app,
            base_url="http://127.0.0.1",
            client=("127.0.0.1", 50001),
        )
        self._login(evaluator, self.evaluator_username)
        denied = evaluator.get("/admin/usage/overview")
        self.assertEqual(denied.status_code, 403, denied.text)


if __name__ == "__main__":
    unittest.main()
