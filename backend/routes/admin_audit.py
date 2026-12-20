"""Registro transacional e sanitizado das alterações administrativas."""

import json
from uuid import UUID, uuid4

from sqlalchemy import text


SENSITIVE_KEY_PARTS = ("password", "senha", "hash", "token", "secret")


def sanitize_state(value):
    if isinstance(value, dict):
        sanitized = {}
        for key, item in value.items():
            normalized_key = str(key).casefold()
            if normalized_key == "password_changed":
                sanitized[key] = sanitize_state(item)
            elif any(part in normalized_key for part in SENSITIVE_KEY_PARTS):
                sanitized[key] = "[REDACTED]"
            else:
                sanitized[key] = sanitize_state(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_state(item) for item in value]
    return value


def request_id(request) -> UUID:
    state_value = getattr(request.state, "request_id", None)
    if state_value:
        try:
            return UUID(str(state_value))
        except (TypeError, ValueError):
            pass
    candidate = request.headers.get("x-request-id", "")
    try:
        return UUID(candidate)
    except (TypeError, ValueError):
        return uuid4()


def record_admin_event(
    conn,
    request,
    actor: dict,
    *,
    action: str,
    target_type: str,
    target_id: str | int | None,
    before_state: dict | None,
    after_state: dict | None,
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO public.admin_audit_events (
                request_id, actor_user_id, actor_username, action,
                target_type, target_id, before_state, after_state,
                ip_address, user_agent
            ) VALUES (
                :request_id, :actor_user_id, :actor_username, :action,
                :target_type, :target_id, CAST(:before_state AS jsonb),
                CAST(:after_state AS jsonb), NULLIF(:ip_address, '')::inet,
                :user_agent
            )
            """
        ),
        {
            "request_id": str(request_id(request)),
            "actor_user_id": actor["id"],
            "actor_username": actor["username"],
            "action": action,
            "target_type": target_type,
            "target_id": str(target_id) if target_id is not None else None,
            "before_state": json.dumps(sanitize_state(before_state)) if before_state is not None else None,
            "after_state": json.dumps(sanitize_state(after_state)) if after_state is not None else None,
            "ip_address": request.client.host if request.client else "",
            "user_agent": request.headers.get("user-agent", "")[:512],
        },
    )


def revoke_user_sessions(conn, user_id: int, reason: str) -> None:
    conn.execute(
        text(
            """
            UPDATE public.auth_sessions
            SET revoked_at = COALESCE(revoked_at, now()),
                revocation_reason = COALESCE(revocation_reason, :reason)
            WHERE user_id = :user_id AND revoked_at IS NULL
            """
        ),
        {"user_id": user_id, "reason": reason},
    )
