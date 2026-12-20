"""Limitação compartilhada de tentativas de login no PostgreSQL."""

from datetime import datetime
import hashlib

from sqlalchemy import text

from routes.security_config import SecuritySettings


def _bucket_key(value: str) -> str:
    return hashlib.sha256(value.strip().casefold().encode("utf-8")).hexdigest()


def login_buckets(username: str, origin: str) -> tuple[tuple[str, str], ...]:
    return (
        ("account", _bucket_key(username)),
        ("origin", _bucket_key(origin or "unknown")),
    )


def blocked_until(conn, username: str, origin: str) -> datetime | None:
    rows = conn.execute(
        text(
            """
            SELECT locked_until
            FROM public.auth_login_throttles
            WHERE (bucket_type, bucket_key) IN (
                ('account', :account_key), ('origin', :origin_key)
            )
              AND locked_until > now()
            ORDER BY locked_until DESC
            LIMIT 1
            """
        ),
        {
            "account_key": login_buckets(username, origin)[0][1],
            "origin_key": login_buckets(username, origin)[1][1],
        },
    ).scalar_one_or_none()
    return rows


def _record_bucket_failure(
    conn,
    bucket_type: str,
    bucket_key: str,
    *,
    limit: int,
    settings: SecuritySettings,
) -> datetime | None:
    return conn.execute(
        text(
            """
            INSERT INTO public.auth_login_throttles (
                bucket_type, bucket_key, window_started_at, failed_attempts,
                locked_until, updated_at
            ) VALUES (
                :bucket_type, :bucket_key, now(), 1,
                CASE WHEN :attempt_limit <= 1
                     THEN now() + make_interval(secs => :lock_seconds)
                     ELSE NULL END,
                now()
            )
            ON CONFLICT (bucket_type, bucket_key) DO UPDATE SET
                window_started_at = CASE
                    WHEN auth_login_throttles.window_started_at
                         <= now() - make_interval(secs => :window_seconds)
                    THEN now()
                    ELSE auth_login_throttles.window_started_at
                END,
                failed_attempts = CASE
                    WHEN auth_login_throttles.window_started_at
                         <= now() - make_interval(secs => :window_seconds)
                    THEN 1
                    ELSE auth_login_throttles.failed_attempts + 1
                END,
                locked_until = CASE
                    WHEN (CASE
                        WHEN auth_login_throttles.window_started_at
                             <= now() - make_interval(secs => :window_seconds)
                        THEN 1
                        ELSE auth_login_throttles.failed_attempts + 1
                    END) >= :attempt_limit
                    THEN now() + make_interval(secs => :lock_seconds)
                    ELSE auth_login_throttles.locked_until
                END,
                updated_at = now()
            RETURNING locked_until
            """
        ),
        {
            "bucket_type": bucket_type,
            "bucket_key": bucket_key,
            "attempt_limit": limit,
            "window_seconds": settings.login_window_seconds,
            "lock_seconds": settings.login_lock_seconds,
        },
    ).scalar_one_or_none()


def record_login_failure(
    conn,
    username: str,
    origin: str,
    settings: SecuritySettings,
) -> datetime | None:
    account, source = login_buckets(username, origin)
    locks = [
        _record_bucket_failure(
            conn,
            *account,
            limit=settings.login_account_limit,
            settings=settings,
        ),
        _record_bucket_failure(
            conn,
            *source,
            limit=settings.login_origin_limit,
            settings=settings,
        ),
    ]
    active = [value for value in locks if value is not None]
    return max(active) if active else None


def clear_account_failures(conn, username: str) -> None:
    conn.execute(
        text(
            """
            DELETE FROM public.auth_login_throttles
            WHERE bucket_type = 'account' AND bucket_key = :bucket_key
            """
        ),
        {"bucket_key": login_buckets(username, "")[0][1]},
    )
