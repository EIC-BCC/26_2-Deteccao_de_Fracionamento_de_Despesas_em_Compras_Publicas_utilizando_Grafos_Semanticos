"""Persistência de sessões opacas e tokens CSRF vinculados à sessão."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets

from sqlalchemy import text

from routes.db import get_engine
from routes.security_config import get_security_settings


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def secrets_match(raw_value: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(raw_value), expected_hash)


def create_session(conn, user_id: int, *, ip_address: str = "", user_agent: str = "") -> dict:
    settings = get_security_settings()
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.session_expire_minutes)
    conn.execute(
        text(
            """
            INSERT INTO public.auth_sessions (
                token_hash, csrf_token_hash, user_id, created_at, expires_at,
                last_seen_at, ip_address, user_agent
            ) VALUES (
                :token_hash, :csrf_token_hash, :user_id, :created_at, :expires_at,
                :last_seen_at, NULLIF(:ip_address, '')::inet, :user_agent
            )
            """
        ),
        {
            "token_hash": hash_secret(session_token),
            "csrf_token_hash": hash_secret(csrf_token),
            "user_id": user_id,
            "created_at": now,
            "expires_at": expires_at,
            "last_seen_at": now,
            "ip_address": ip_address,
            "user_agent": user_agent[:512],
        },
    )
    return {
        "session_token": session_token,
        "csrf_token": csrf_token,
        "expires_at": expires_at,
    }


def get_session_user(session_token: str) -> dict | None:
    token_hash = hash_secret(session_token)
    query = text(
        """
        SELECT
            s.token_hash AS session_hash,
            s.csrf_token_hash,
            u.id,
            u.username,
            u.is_active,
            COALESCE(array_agg(DISTINCT p.code)
                FILTER (WHERE p.code IS NOT NULL), '{}') AS permissions
        FROM public.auth_sessions s
        JOIN public.users u ON u.id = s.user_id
        LEFT JOIN public.user_roles ur ON ur.user_id = u.id
        LEFT JOIN public.role_permissions rp ON rp.role_id = ur.role_id
        LEFT JOIN public.permissions p ON p.id = rp.permission_id
        WHERE s.token_hash = :token_hash
          AND s.revoked_at IS NULL
          AND s.expires_at > now()
        GROUP BY s.token_hash, s.csrf_token_hash, u.id, u.username, u.is_active
        """
    )
    with get_engine().connect() as conn:
        row = conn.execute(query, {"token_hash": token_hash}).mappings().first()
    return dict(row) if row else None


def rotate_csrf_token(session_hash: str) -> str:
    csrf_token = secrets.token_urlsafe(32)
    with get_engine().begin() as conn:
        result = conn.execute(
            text(
                """
                UPDATE public.auth_sessions
                SET csrf_token_hash = :csrf_token_hash, last_seen_at = now()
                WHERE token_hash = :session_hash
                  AND revoked_at IS NULL
                  AND expires_at > now()
                """
            ),
            {"csrf_token_hash": hash_secret(csrf_token), "session_hash": session_hash},
        )
    if result.rowcount != 1:
        raise ValueError("Sessão inexistente ou expirada.")
    return csrf_token


def revoke_session(session_token: str, reason: str = "logout") -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                UPDATE public.auth_sessions
                SET revoked_at = COALESCE(revoked_at, now()),
                    revocation_reason = COALESCE(revocation_reason, :reason)
                WHERE token_hash = :token_hash
                """
            ),
            {"token_hash": hash_secret(session_token), "reason": reason},
        )
