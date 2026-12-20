from datetime import date, datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import usage_analytics, usage_tracking
import cleanup_usage_events
import run_usage_retention
import benchmark_usage_tracking


class UsageTrackingTests(unittest.TestCase):
    def test_catalog_tracks_primary_actions_and_excludes_auxiliary_calls(self):
        self.assertEqual(
            "consulta_semantica",
            usage_tracking.usage_definition("POST", "/api/consulta_vs").feature,
        )
        self.assertIsNone(
            usage_tracking.usage_definition("POST", "/api/auto-filling")
        )
        self.assertIsNone(
            usage_tracking.usage_definition("GET", "/auth/csrf")
        )

    def test_failed_login_is_persisted_without_attempted_identity(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        with (
            patch.object(usage_tracking, "get_engine", return_value=engine),
            patch.object(usage_tracking, "usage_analytics_enabled", return_value=True),
        ):
            usage_tracking.record_usage_event(
                occurred_at=datetime.now(timezone.utc),
                request_id="d8933cd8-2cd8-4d7f-a7db-1d82cb0db74c",
                user=None,
                definition=usage_tracking.TRACKED_ROUTES[("POST", "/auth/login")],
                route="/auth/login",
                method="POST",
                status=401,
                duration_ms=10,
            )
        params = conn.execute.call_args.args[1]
        self.assertIsNone(params["user_id"])
        self.assertEqual("anonymous", params["username"])
        self.assertNotIn("attempted_username", params)

    def test_anonymous_non_login_event_is_not_persisted(self):
        engine = MagicMock()
        with patch.object(usage_tracking, "get_engine", return_value=engine):
            usage_tracking.record_usage_event(
                occurred_at=datetime.now(timezone.utc),
                request_id="d8933cd8-2cd8-4d7f-a7db-1d82cb0db74c",
                user=None,
                definition=usage_tracking.TRACKED_ROUTES[("POST", "/api/consulta_vs")],
                route="/api/consulta_vs",
                method="POST",
                status=401,
                duration_ms=10,
            )
        engine.begin.assert_not_called()

    def test_persistence_contains_only_allowlisted_operational_fields(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        with (
            patch.object(usage_tracking, "get_engine", return_value=engine),
            patch.object(usage_tracking, "usage_analytics_enabled", return_value=True),
        ):
            usage_tracking.record_usage_event(
                occurred_at=datetime.now(timezone.utc),
                request_id="d8933cd8-2cd8-4d7f-a7db-1d82cb0db74c",
                user={"id": 7, "username": "auditor"},
                definition=usage_tracking.TRACKED_ROUTES[("POST", "/api/consulta_vs")],
                route="/api/consulta_vs",
                method="POST",
                status=200,
                duration_ms=12.345,
            )
        params = conn.execute.call_args.args[1]
        self.assertEqual("auditor", params["username"])
        self.assertEqual("consulta_semantica", params["feature"])
        self.assertFalse(
            {"password", "cookie", "token", "body", "query", "historico"}
            & set(params)
        )

    def test_persistence_failure_does_not_escape(self):
        engine = MagicMock()
        engine.begin.side_effect = RuntimeError("database unavailable")
        with (
            patch.object(usage_tracking, "get_engine", return_value=engine),
            patch.object(usage_tracking, "usage_analytics_enabled", return_value=True),
            patch.object(usage_tracking.logger, "exception") as logged,
        ):
            usage_tracking.record_usage_event(
                occurred_at=datetime.now(timezone.utc),
                request_id="d8933cd8-2cd8-4d7f-a7db-1d82cb0db74c",
                user={"id": 7, "username": "auditor"},
                definition=usage_tracking.TRACKED_ROUTES[("POST", "/api/consulta_vs")],
                route="/api/consulta_vs",
                method="POST",
                status=200,
                duration_ms=10,
            )
        logged.assert_called_once()


class UsageAnalyticsQueryTests(unittest.TestCase):
    def test_rejects_inverted_or_excessive_period(self):
        with self.assertRaises(HTTPException):
            usage_analytics._period(date(2026, 2, 2), date(2026, 2, 1))
        with self.assertRaises(HTTPException):
            usage_analytics._period(date(2024, 1, 1), date(2026, 1, 1))

    def test_filters_are_parameterized(self):
        start, end = usage_analytics._period(date(2026, 1, 1), date(2026, 1, 31))
        clause, params = usage_analytics._filters(start, end, 9, "sobrepreco")
        self.assertIn("user_id = :user_id", clause)
        self.assertIn("feature_code = :feature", clause)
        self.assertEqual(9, params["user_id"])
        self.assertEqual("sobrepreco", params["feature"])
        self.assertNotIn("sobrepreco", clause)

    def test_migration_grants_read_permission_only_to_admin(self):
        sql = (
            Path(__file__).resolve().parents[2] / "sql" / "usage_analytics.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("admin.usage.read", sql)
        self.assertIn("WHERE r.name = 'admin'", sql)
        self.assertIn("r.name <> 'admin'", sql)
        self.assertNotIn("avaliadorICT", sql)
        self.assertNotIn("avaliadorSOF", sql)
        base_rbac = (
            Path(__file__).resolve().parents[2] / "sql" / "auth_schema.sql"
        ).read_text(encoding="utf-8")
        self.assertNotIn("p.code <> 'admin.manage'", base_rbac)
        self.assertNotIn("p.code NOT IN", base_rbac)

    def test_retention_has_safe_bounds_and_defaults_to_dry_run(self):
        with self.assertRaises(ValueError):
            cleanup_usage_events.retention_days(29)
        engine = MagicMock()
        conn = engine.connect.return_value.__enter__.return_value
        conn.execute.return_value.scalar_one.return_value = 14
        with patch.object(cleanup_usage_events, "get_engine", return_value=engine):
            result = cleanup_usage_events.cleanup(180)
        self.assertFalse(result["execute"])
        self.assertEqual(14, result["events"])
        engine.begin.assert_not_called()

    def test_automatic_retention_has_safe_interval_and_executes_cleanup(self):
        with self.assertRaises(ValueError):
            run_usage_retention.interval_seconds(3599)
        self.assertEqual(86400, run_usage_retention.interval_seconds(86400))
        with (
            patch.object(run_usage_retention, "retention_days", return_value=180),
            patch.object(
                run_usage_retention,
                "cleanup",
                return_value={"execute": True, "retention_days": 180, "events": 3},
            ) as cleanup_mock,
        ):
            result = run_usage_retention.run_once()
        cleanup_mock.assert_called_once_with(180, execute=True)
        self.assertEqual(3, result["events"])

    def test_usage_benchmark_percentile_is_deterministic(self):
        self.assertEqual(
            5.0,
            benchmark_usage_tracking.percentile([5.0, 1.0, 4.0, 2.0, 3.0], 0.95),
        )


if __name__ == "__main__":
    unittest.main()
