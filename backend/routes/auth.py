from datetime import datetime, timezone
import math

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from routes.auth_sessions import create_session, revoke_session, rotate_csrf_token
from routes.auth_utils import get_current_user, verify_password
from routes.db import get_engine
from routes.login_throttle import (
    blocked_until,
    clear_account_failures,
    record_login_failure,
)
from routes.security_config import get_security_settings

router = APIRouter()
DUMMY_PASSWORD_HASH = (
    "$pbkdf2-sha256$29000$2jvn/H9PqTWGcA6BEGKsFQ$"
    "j9aQKoJkP7c.V.EpKxykKfwGQyQtFQ8rRfC4VqrCq/4"
)


class LoginRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"username": "auditor", "password": "senha-do-usuario"}]}
    )

    username: str = Field(description="Nome da conta cadastrada.")
    password: str = Field(description="Senha da conta; nunca é registrada pela API.")


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request, response: Response):
    settings = get_security_settings()
    origin = request.client.host if request.client else ""
    query = text(
        """
        SELECT id, password_hash, is_active
        FROM users
        WHERE username = :username
        """
    )
    session = None
    failure_lock = None
    with get_engine().begin() as conn:
        current_lock = blocked_until(conn, payload.username, origin)
        if current_lock is not None:
            retry_after = max(
                1,
                math.ceil((current_lock - datetime.now(timezone.utc)).total_seconds()),
            )
            raise HTTPException(
                status_code=429,
                detail="Muitas tentativas. Tente novamente mais tarde.",
                headers={"Retry-After": str(retry_after)},
            )
        user = conn.execute(query, {"username": payload.username}).mappings().first()
        password_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
        credentials_valid = verify_password(payload.password, password_hash)
        if not user or not user.get("is_active") or not credentials_valid:
            failure_lock = record_login_failure(
                conn,
                payload.username,
                origin,
                settings,
            )
        else:
            clear_account_failures(conn, payload.username)
            session = create_session(
                conn,
                int(user["id"]),
                ip_address=origin,
                user_agent=request.headers.get("user-agent", ""),
            )

    if session is None:
        if failure_lock is not None:
            retry_after = max(
                1,
                math.ceil((failure_lock - datetime.now(timezone.utc)).total_seconds()),
            )
            raise HTTPException(
                status_code=429,
                detail="Muitas tentativas. Tente novamente mais tarde.",
                headers={"Retry-After": str(retry_after)},
            )
        raise HTTPException(status_code=401, detail="Credenciais inválidas.")

    # Torna o login bem-sucedido atribuível ao middleware de telemetria sem
    # expor a senha ou o identificador opaco da sessão.
    request.state.auth_method = "credentials"
    request.state.authenticated_user = {
        "id": int(user["id"]),
        "username": payload.username,
    }

    response.set_cookie(
        key=settings.session_cookie_name,
        value=session["session_token"],
        max_age=settings.session_expire_minutes * 60,
        expires=session["expires_at"],
        path="/",
        secure=settings.session_secure,
        httponly=True,
        samesite=settings.session_samesite,
    )
    result = {
        "token_type": "session",
        "csrf_token": session["csrf_token"],
        "expires_at": session["expires_at"].isoformat(),
    }
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/auth/me")
def me(user: dict = Depends(get_current_user)):
    return {"id": user["id"], "username": user["username"], "permissions": user["permissions"]}


@router.get("/auth/csrf")
def csrf_token(request: Request, user: dict = Depends(get_current_user)):
    del user
    return {"csrf_token": rotate_csrf_token(request.state.session_hash)}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, user: dict = Depends(get_current_user)):
    del user
    settings = get_security_settings()
    session_token = request.cookies.get(settings.session_cookie_name)
    if session_token:
        revoke_session(session_token)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_secure,
        httponly=True,
        samesite=settings.session_samesite,
    )
    response.headers["Cache-Control"] = "no-store"
