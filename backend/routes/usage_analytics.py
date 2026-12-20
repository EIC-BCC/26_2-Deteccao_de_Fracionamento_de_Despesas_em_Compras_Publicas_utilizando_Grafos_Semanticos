"""Consultas administrativas sobre a telemetria funcional minimizada."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from routes.auth_utils import require_permission
from routes.db import get_engine
from routes.usage_tracking import TRACKED_ROUTES


router = APIRouter(prefix="/admin/usage", tags=["Administração"])
DISPLAY_TIMEZONE = ZoneInfo("America/Sao_Paulo")


def _period(start_date: date | None, end_date: date | None) -> tuple[datetime, datetime]:
    today = datetime.now(DISPLAY_TIMEZONE).date()
    start = start_date or (today - timedelta(days=29))
    end = end_date or today
    if start > end:
        raise HTTPException(status_code=422, detail="A data inicial deve preceder a data final.")
    if (end - start).days > 365:
        raise HTTPException(status_code=422, detail="O período máximo é de 366 dias.")
    return (
        datetime.combine(start, time.min, tzinfo=DISPLAY_TIMEZONE).astimezone(timezone.utc),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=DISPLAY_TIMEZONE).astimezone(timezone.utc),
    )


def _filters(
    start: datetime,
    end: datetime,
    user_id: int | None,
    feature: str | None,
) -> tuple[str, dict]:
    clauses = ["occurred_at >= :start", "occurred_at < :end"]
    params: dict = {"start": start, "end": end}
    if user_id is not None:
        clauses.append("user_id = :user_id")
        params["user_id"] = user_id
    if feature:
        clauses.append("feature_code = :feature")
        params["feature"] = feature
    return " AND ".join(clauses), params


@router.get("/overview")
def usage_overview(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    user_id: int | None = Query(None, ge=1),
    feature: str | None = Query(None, min_length=1, max_length=80),
    status: str | None = Query(None, pattern="^(success|error)$"),
    user: dict = Depends(require_permission("admin.usage.read")),
):
    del user
    start, end = _period(start_date, end_date)
    where, params = _filters(start, end, user_id, feature)
    if status == "success":
        where += " AND response_status < 400"
    elif status == "error":
        where += " AND response_status >= 400"
    with get_engine().connect() as conn:
        summary = conn.execute(
            text(
                f"""
                SELECT COUNT(*) AS total_events,
                       COUNT(DISTINCT user_id) FILTER (WHERE user_id IS NOT NULL) AS active_users,
                       COUNT(*) FILTER (
                           WHERE feature_code = 'autenticacao'
                             AND action_code = 'login'
                             AND response_status < 400
                       ) AS successful_logins,
                       ROUND(AVG(duration_ms), 2) AS average_duration_ms,
                       COUNT(*) FILTER (WHERE response_status >= 400) AS error_events
                FROM public.usage_events
                WHERE {where}
                """
            ),
            params,
        ).mappings().one()
        daily = conn.execute(
            text(
                f"""
                SELECT (occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,
                       COUNT(*) AS events,
                       COUNT(DISTINCT user_id) FILTER (WHERE user_id IS NOT NULL) AS active_users,
                       COUNT(*) FILTER (
                           WHERE feature_code = 'autenticacao'
                             AND action_code = 'login'
                             AND response_status < 400
                       ) AS successful_logins
                FROM public.usage_events
                WHERE {where}
                GROUP BY (occurred_at AT TIME ZONE 'America/Sao_Paulo')::date
                ORDER BY day
                """
            ),
            params,
        ).mappings().all()
        by_feature = conn.execute(
            text(
                f"""
                SELECT feature_code, COUNT(*) AS events,
                       COUNT(DISTINCT user_id) FILTER (WHERE user_id IS NOT NULL) AS active_users,
                       ROUND(AVG(duration_ms), 2) AS average_duration_ms,
                       COUNT(*) FILTER (WHERE response_status >= 400) AS errors
                FROM public.usage_events
                WHERE {where}
                GROUP BY feature_code
                ORDER BY events DESC, feature_code
                """
            ),
            params,
        ).mappings().all()
        by_user = conn.execute(
            text(
                f"""
                SELECT user_id, username_snapshot AS username,
                       COUNT(*) AS events,
                       MAX(occurred_at) AS last_activity_at,
                       COUNT(DISTINCT feature_code) AS features_used
                FROM public.usage_events
                WHERE {where}
                GROUP BY user_id, username_snapshot
                ORDER BY events DESC, username_snapshot
                LIMIT 100
                """
            ),
            params,
        ).mappings().all()
    return {
        "period": {
            "start": start.astimezone(DISPLAY_TIMEZONE).date(),
            "end": (end.astimezone(DISPLAY_TIMEZONE) - timedelta(days=1)).date(),
            "timezone": "America/Sao_Paulo",
        },
        "summary": dict(summary),
        "daily": [dict(row) for row in daily],
        "by_feature": [dict(row) for row in by_feature],
        "by_user": [dict(row) for row in by_user],
    }


@router.get("/events")
def usage_events(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    user_id: int | None = Query(None, ge=1),
    feature: str | None = Query(None, min_length=1, max_length=80),
    status: str | None = Query(None, pattern="^(success|error)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require_permission("admin.usage.read")),
):
    del user
    start, end = _period(start_date, end_date)
    where, params = _filters(start, end, user_id, feature)
    if status == "success":
        where += " AND response_status < 400"
    elif status == "error":
        where += " AND response_status >= 400"
    params.update({"limit": limit, "offset": offset})
    with get_engine().connect() as conn:
        total = conn.execute(
            text(f"SELECT COUNT(*) FROM public.usage_events WHERE {where}"), params
        ).scalar_one()
        rows = conn.execute(
            text(
                f"""
                SELECT id, occurred_at, request_id, user_id, username_snapshot AS username,
                       feature_code, action_code, source, route_template,
                       http_method, response_status, duration_ms
                FROM public.usage_events
                WHERE {where}
                ORDER BY occurred_at DESC, id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        ).mappings().all()
    return {"total": total, "limit": limit, "offset": offset, "items": [dict(row) for row in rows]}


@router.get("/catalog")
def usage_catalog(user: dict = Depends(require_permission("admin.usage.read"))):
    del user
    features = sorted({definition.feature for definition in TRACKED_ROUTES.values()})
    return {"features": features}
