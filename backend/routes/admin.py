from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from routes.admin_audit import record_admin_event, revoke_user_sessions
from routes.auth_utils import hash_password, require_permission
from routes.db import get_engine

router = APIRouter()


class CreateUserRequest(BaseModel):
    username: str
    password: str
    roles: list[str] = Field(default_factory=list)


class UpdateUserRequest(BaseModel):
    is_active: bool | None = None
    password: str | None = None


class UpdateUserRolesRequest(BaseModel):
    roles: list[str]


def _user_state(conn, user_id: int) -> dict | None:
    row = conn.execute(
        text(
            """
            SELECT u.id, u.username, u.is_active,
                   COALESCE(array_agg(DISTINCT r.name)
                     FILTER (WHERE r.name IS NOT NULL), '{}') AS roles
            FROM public.users u
            LEFT JOIN public.user_roles ur ON ur.user_id = u.id
            LEFT JOIN public.roles r ON r.id = ur.role_id
            WHERE u.id = :user_id
            GROUP BY u.id, u.username, u.is_active
            """
        ),
        {"user_id": user_id},
    ).mappings().first()
    return dict(row) if row else None


@router.get("/admin/users")
def list_users(user: dict = Depends(require_permission("admin.manage"))):
    del user
    query = text(
        """
        SELECT
            u.id,
            u.username,
            u.is_active,
            u.created_at,
            COALESCE(array_agg(DISTINCT r.name) FILTER (WHERE r.name IS NOT NULL), '{}') AS roles,
            COALESCE(array_agg(DISTINCT p.code) FILTER (WHERE p.code IS NOT NULL), '{}') AS permissions
        FROM users u
        LEFT JOIN user_roles ur ON ur.user_id = u.id
        LEFT JOIN roles r ON r.id = ur.role_id
        LEFT JOIN role_permissions rp ON rp.role_id = r.id
        LEFT JOIN permissions p ON p.id = rp.permission_id
        GROUP BY u.id, u.username, u.is_active, u.created_at
        ORDER BY u.username;
        """
    )
    with get_engine().connect() as conn:
        rows = conn.execute(query).mappings().all()
    return [dict(row) for row in rows]


@router.get("/admin/roles")
def list_roles(user: dict = Depends(require_permission("admin.manage"))):
    del user
    query = text("SELECT id, name FROM roles ORDER BY name;")
    with get_engine().connect() as conn:
        rows = conn.execute(query).mappings().all()
    return [dict(row) for row in rows]


@router.get("/admin/permissions")
def list_permissions(user: dict = Depends(require_permission("admin.manage"))):
    del user
    query = text("SELECT id, code FROM permissions ORDER BY code;")
    with get_engine().connect() as conn:
        rows = conn.execute(query).mappings().all()
    return [dict(row) for row in rows]


@router.post("/admin/users")
def create_user(
    payload: CreateUserRequest,
    request: Request,
    actor: dict = Depends(require_permission("admin.manage")),
):
    if not payload.username.strip():
        raise HTTPException(status_code=400, detail="username inválido.")

    password_hash = hash_password(payload.password)
    with get_engine().begin() as conn:
        existing = conn.execute(
            text("SELECT 1 FROM users WHERE username = :username"),
            {"username": payload.username},
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail="Usuário já existe.")

        user_id = conn.execute(
            text(
                """
                INSERT INTO users (username, password_hash)
                VALUES (:username, :password_hash)
                RETURNING id;
                """
            ),
            {"username": payload.username, "password_hash": password_hash},
        ).scalar_one()

        if payload.roles:
            conn.execute(
                text(
                    """
                    INSERT INTO user_roles (user_id, role_id)
                    SELECT :user_id, r.id
                    FROM roles r
                    WHERE r.name = ANY(:roles);
                    """
                ),
                {"user_id": user_id, "roles": payload.roles},
            )

        after_state = _user_state(conn, user_id)
        record_admin_event(
            conn,
            request,
            actor,
            action="user.created",
            target_type="user",
            target_id=user_id,
            before_state=None,
            after_state=after_state,
        )

    return {"id": user_id, "username": payload.username}


@router.put("/admin/users/{user_id}")
def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    request: Request,
    actor: dict = Depends(require_permission("admin.manage")),
):
    if payload.is_active is None and payload.password is None:
        raise HTTPException(status_code=400, detail="Nenhuma alteração informada.")

    updates = []
    params: dict = {"user_id": user_id}
    if payload.is_active is not None:
        updates.append("is_active = :is_active")
        params["is_active"] = payload.is_active
    if payload.password:
        updates.append("password_hash = :password_hash")
        params["password_hash"] = hash_password(payload.password)

    with get_engine().begin() as conn:
        before_state = _user_state(conn, user_id)
        if before_state is None:
            raise HTTPException(status_code=404, detail="Usuário não encontrado.")
        result = conn.execute(
            text(f"UPDATE users SET {', '.join(updates)} WHERE id = :user_id"),
            params,
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Usuário não encontrado.")

        after_state = _user_state(conn, user_id)
        audit_before = dict(before_state)
        audit_after = dict(after_state or {})
        if payload.password:
            audit_before["password_changed"] = False
            audit_after["password_changed"] = True
        record_admin_event(
            conn,
            request,
            actor,
            action="user.updated",
            target_type="user",
            target_id=user_id,
            before_state=audit_before,
            after_state=audit_after,
        )
        if payload.password or payload.is_active is not None:
            revoke_user_sessions(conn, user_id, "administrative_user_update")

    return {"status": "ok"}


@router.put("/admin/users/{user_id}/roles")
def update_user_roles(
    user_id: int,
    payload: UpdateUserRolesRequest,
    request: Request,
    actor: dict = Depends(require_permission("admin.manage")),
):
    with get_engine().begin() as conn:
        before_state = _user_state(conn, user_id)
        if before_state is None:
            raise HTTPException(status_code=404, detail="Usuário não encontrado.")

        conn.execute(
            text("DELETE FROM user_roles WHERE user_id = :user_id"),
            {"user_id": user_id},
        )

        if payload.roles:
            conn.execute(
                text(
                    """
                    INSERT INTO user_roles (user_id, role_id)
                    SELECT :user_id, r.id
                    FROM roles r
                    WHERE r.name = ANY(:roles);
                    """
                ),
                {"user_id": user_id, "roles": payload.roles},
            )

        after_state = _user_state(conn, user_id)
        record_admin_event(
            conn,
            request,
            actor,
            action="user.roles_replaced",
            target_type="user",
            target_id=user_id,
            before_state=before_state,
            after_state=after_state,
        )
        revoke_user_sessions(conn, user_id, "administrative_role_update")

    return {"status": "ok"}


@router.get("/admin/audit-events")
def list_audit_events(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require_permission("admin.audit.read")),
):
    del user
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, occurred_at, request_id, actor_user_id,
                       actor_username, action, target_type, target_id,
                       before_state, after_state, ip_address::text, user_agent
                FROM public.admin_audit_events
                ORDER BY occurred_at DESC, id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {"limit": limit, "offset": offset},
        ).mappings().all()
    return [dict(row) for row in rows]
