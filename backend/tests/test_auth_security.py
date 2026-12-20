from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import admin, admin_audit, auth, auth_sessions, auth_utils, login_throttle
from routes.security_config import SecuritySettings, get_security_settings


def settings(**overrides) -> SecuritySettings:
    values = {
        "environment": "development",
        "session_cookie_name": "nemesis_session",
        "session_secure": False,
        "session_expire_minutes": 480,
        "session_samesite": "strict",
        "login_window_seconds": 900,
        "login_account_limit": 5,
        "login_origin_limit": 30,
        "login_lock_seconds": 900,
        "csrf_trusted_origins": ("https://testserver",),
    }
    values.update(overrides)
    return SecuritySettings(**values)


def request(method="GET", *, headers=None, client=("127.0.0.1", 1234)) -> Request:
    encoded = [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()]
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": "/auth/me",
            "raw_path": b"/auth/me",
            "query_string": b"",
            "headers": encoded,
            "client": client,
            "server": ("testserver", 443),
        }
    )


class SecurityConfigurationTests(unittest.TestCase):
    def test_production_requires_secure_host_cookie(self):
        environment = {
            "APP_ENV": "production",
            "AUTH_SESSION_SECURE": "0",
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "AUTH_SESSION_SECURE"):
                get_security_settings()

    def test_production_defaults_to_secure_host_cookie(self):
        environment = {"APP_ENV": "production"}
        with patch.dict(os.environ, environment, clear=True):
            result = get_security_settings()
        self.assertEqual(result.session_cookie_name, "__Host-nemesis_session")
        self.assertTrue(result.session_secure)


class OpaqueSessionTests(unittest.TestCase):
    def test_session_storage_receives_only_hashes(self):
        conn = MagicMock()
        with (
            patch.object(auth_sessions, "get_security_settings", return_value=settings()),
            patch.object(
                auth_sessions.secrets,
                "token_urlsafe",
                side_effect=["raw-session", "raw-csrf"],
            ),
        ):
            created = auth_sessions.create_session(
                conn,
                7,
                ip_address="127.0.0.1",
                user_agent="test-agent",
            )

        params = conn.execute.call_args.args[1]
        self.assertEqual(created["session_token"], "raw-session")
        self.assertEqual(created["csrf_token"], "raw-csrf")
        self.assertEqual(params["token_hash"], auth_sessions.hash_secret("raw-session"))
        self.assertEqual(params["csrf_token_hash"], auth_sessions.hash_secret("raw-csrf"))
        self.assertNotIn("raw-session", params.values())
        self.assertNotIn("raw-csrf", params.values())

    def test_cookie_authentication_requires_csrf_for_unsafe_method(self):
        session_user = {
            "id": 1,
            "username": "admin",
            "is_active": True,
            "permissions": ["admin.manage"],
            "session_hash": "hash",
            "csrf_token_hash": auth_sessions.hash_secret("csrf"),
        }
        with (
            patch.object(auth_utils, "get_security_settings", return_value=settings()),
            patch.object(auth_utils, "get_session_user", return_value=session_user),
        ):
            with self.assertRaises(HTTPException) as raised:
                auth_utils.get_current_user(
                    request(
                        "POST",
                        headers={
                            "cookie": "nemesis_session=raw-session",
                            "origin": "https://testserver",
                        },
                    )
                )
        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(raised.exception.detail, "Token CSRF inválido.")

    def test_cookie_authentication_accepts_bound_csrf_token(self):
        session_user = {
            "id": 1,
            "username": "admin",
            "is_active": True,
            "permissions": ["admin.manage"],
            "session_hash": "hash",
            "csrf_token_hash": auth_sessions.hash_secret("csrf"),
        }
        req = request(
            "POST",
            headers={
                "cookie": "nemesis_session=raw-session",
                "origin": "https://testserver",
                "x-csrf-token": "csrf",
            },
        )
        with (
            patch.object(auth_utils, "get_security_settings", return_value=settings()),
            patch.object(auth_utils, "get_session_user", return_value=session_user),
        ):
            user = auth_utils.get_current_user(req)
        self.assertEqual(user["username"], "admin")
        self.assertEqual(req.state.auth_method, "session_cookie")
        self.assertEqual(req.state.session_hash, "hash")

    def test_bearer_header_is_not_an_authentication_method(self):
        with patch.object(auth_utils, "get_security_settings", return_value=settings()):
            with self.assertRaises(HTTPException) as raised:
                auth_utils.get_current_user(
                    request(headers={"authorization": "Bearer obsolete-token"})
                )
        self.assertEqual(raised.exception.status_code, 401)
        self.assertEqual(raised.exception.detail, "Autenticação ausente.")


class LoginSessionTests(unittest.TestCase):
    def test_login_sets_http_only_cookie_and_returns_session_contract(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        conn.execute.return_value.mappings.return_value.first.return_value = {
            "id": 7,
            "username": "admin",
            "password_hash": "hash",
            "is_active": True,
        }
        expires_at = datetime.now(timezone.utc) + timedelta(hours=8)
        response = Response()
        req = request("POST", headers={"user-agent": "test-agent"})
        with (
            patch.object(auth, "get_engine", return_value=engine),
            patch.object(auth, "verify_password", return_value=True),
            patch.object(
                auth,
                "create_session",
                return_value={
                    "session_token": "raw-session",
                    "csrf_token": "raw-csrf",
                    "expires_at": expires_at,
                },
            ),
            patch.object(auth, "get_security_settings", return_value=settings()),
            patch.object(auth, "blocked_until", return_value=None),
            patch.object(auth, "clear_account_failures"),
        ):
            result = auth.login(auth.LoginRequest(username="admin", password="secret"), req, response)

        cookie = response.headers["set-cookie"]
        self.assertIn("nemesis_session=raw-session", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(result["csrf_token"], "raw-csrf")
        self.assertNotIn("access_token", result)
        self.assertEqual(result["token_type"], "session")

    def test_invalid_credentials_are_counted_without_creating_session(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        conn.execute.return_value.mappings.return_value.first.return_value = None
        response = Response()
        with (
            patch.object(auth, "get_engine", return_value=engine),
            patch.object(auth, "verify_password", return_value=False) as verify,
            patch.object(auth, "get_security_settings", return_value=settings()),
            patch.object(auth, "blocked_until", return_value=None),
            patch.object(auth, "record_login_failure", return_value=None) as failure,
            patch.object(auth, "create_session") as create_session_mock,
        ):
            with self.assertRaises(HTTPException) as raised:
                auth.login(
                    auth.LoginRequest(username="missing", password="wrong"),
                    request("POST"),
                    response,
                )

        self.assertEqual(raised.exception.status_code, 401)
        verify.assert_called_once_with("wrong", auth.DUMMY_PASSWORD_HASH)
        failure.assert_called_once()
        create_session_mock.assert_not_called()


class LoginThrottleTests(unittest.TestCase):
    def test_account_and_origin_use_distinct_non_plaintext_keys(self):
        account, origin = login_throttle.login_buckets("Admin", "127.0.0.1")
        self.assertEqual(account[0], "account")
        self.assertEqual(origin[0], "origin")
        self.assertEqual(len(account[1]), 64)
        self.assertNotIn("admin", account[1])
        self.assertNotEqual(account[1], origin[1])

    def test_failure_uses_independent_account_and_origin_limits(self):
        conn = MagicMock()
        first = MagicMock()
        first.scalar_one_or_none.return_value = None
        second = MagicMock()
        second.scalar_one_or_none.return_value = None
        conn.execute.side_effect = [first, second]

        login_throttle.record_login_failure(
            conn,
            "admin",
            "127.0.0.1",
            settings(login_account_limit=4, login_origin_limit=20),
        )

        first_params = conn.execute.call_args_list[0].args[1]
        second_params = conn.execute.call_args_list[1].args[1]
        self.assertEqual(first_params["attempt_limit"], 4)
        self.assertEqual(second_params["attempt_limit"], 20)


class AdministrativeAuditTests(unittest.TestCase):
    def test_sensitive_fields_are_redacted_recursively(self):
        sanitized = admin_audit.sanitize_state(
            {
                "username": "admin",
                "password_hash": "sensitive",
                "password_changed": True,
                "nested": {"csrf_token": "sensitive", "active": True},
            }
        )
        self.assertEqual(sanitized["username"], "admin")
        self.assertEqual(sanitized["password_hash"], "[REDACTED]")
        self.assertTrue(sanitized["password_changed"])
        self.assertEqual(sanitized["nested"]["csrf_token"], "[REDACTED]")
        self.assertTrue(sanitized["nested"]["active"])

    def test_password_change_audits_and_revokes_in_same_transaction(self):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        conn.execute.return_value.rowcount = 1
        before = {"id": 7, "username": "target", "is_active": True, "roles": ["admin"]}
        after = dict(before)
        actor = {"id": 1, "username": "operator", "permissions": ["admin.manage"]}
        req = request("PUT")

        with (
            patch.object(admin, "get_engine", return_value=engine),
            patch.object(admin, "_user_state", side_effect=[before, after]),
            patch.object(admin, "hash_password", return_value="new-hash"),
            patch.object(admin, "record_admin_event") as audit_event,
            patch.object(admin, "revoke_user_sessions") as revoke,
        ):
            result = admin.update_user(
                7,
                admin.UpdateUserRequest(password="new-password"),
                req,
                actor,
            )

        self.assertEqual(result, {"status": "ok"})
        audit_kwargs = audit_event.call_args.kwargs
        self.assertFalse(audit_kwargs["before_state"]["password_changed"])
        self.assertTrue(audit_kwargs["after_state"]["password_changed"])
        self.assertNotIn("new-password", str(audit_event.call_args))
        revoke.assert_called_once_with(conn, 7, "administrative_user_update")


if __name__ == "__main__":
    unittest.main()
