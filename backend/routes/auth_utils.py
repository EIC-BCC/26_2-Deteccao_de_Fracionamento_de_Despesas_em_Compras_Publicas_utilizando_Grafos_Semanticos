from typing import Callable
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from passlib.context import CryptContext

from routes.auth_sessions import get_session_user, secrets_match
from routes.security_config import get_security_settings

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def _get_cookie_user(request: Request) -> dict | None:
    settings = get_security_settings()
    session_token = request.cookies.get(settings.session_cookie_name)
    if not session_token:
        return None
    user = get_session_user(session_token)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão inválida ou expirada.")
    if not user.get("is_active"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuário inativo ou inexistente.")

    if request.method.upper() not in SAFE_METHODS:
        origin = request.headers.get("Origin", "").rstrip("/")
        if not origin:
            referer = request.headers.get("Referer", "")
            parsed = urlsplit(referer)
            if parsed.scheme and parsed.netloc:
                origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in settings.csrf_trusted_origins:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origem não autorizada.")
        csrf_token = request.headers.get("X-CSRF-Token", "")
        if not csrf_token or not secrets_match(csrf_token, user["csrf_token_hash"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token CSRF inválido.")

    request.state.auth_method = "session_cookie"
    request.state.session_hash = user["session_hash"]
    request.state.authenticated_user = user
    return user


def get_current_user(request: Request) -> dict:
    user = _get_cookie_user(request)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticação ausente.")
    return user


def require_permission(permission: str) -> Callable:
    def dependency(user: dict = Depends(get_current_user)) -> dict:
        permissions = set(user.get("permissions") or [])
        if permission not in permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permissão insuficiente.")
        return user

    return dependency
