"""Configuração central dos controles de autenticação e sessão."""

from dataclasses import dataclass
import os


TRUE_VALUES = {"1", "true", "yes", "on"}


def _boolean(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in TRUE_VALUES


def _integer(name: str, default: int, minimum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} deve ser um inteiro.") from exc
    if value < minimum:
        raise RuntimeError(f"{name} deve ser maior ou igual a {minimum}.")
    return value


@dataclass(frozen=True)
class SecuritySettings:
    environment: str
    session_cookie_name: str
    session_secure: bool
    session_expire_minutes: int
    session_samesite: str
    login_window_seconds: int
    login_account_limit: int
    login_origin_limit: int
    login_lock_seconds: int
    csrf_trusted_origins: tuple[str, ...]


def get_security_settings() -> SecuritySettings:
    environment = os.getenv("APP_ENV", "development").strip().lower()
    production = environment in {"homologation", "staging", "production"}
    default_cookie = "__Host-nemesis_session" if production else "nemesis_session"
    settings = SecuritySettings(
        environment=environment,
        session_cookie_name=os.getenv("AUTH_SESSION_COOKIE_NAME", default_cookie).strip(),
        session_secure=_boolean("AUTH_SESSION_SECURE", production),
        session_expire_minutes=_integer("AUTH_SESSION_EXPIRE_MINUTES", 480, 5),
        session_samesite=os.getenv("AUTH_SESSION_SAMESITE", "strict").strip().lower(),
        login_window_seconds=_integer("AUTH_LOGIN_WINDOW_SECONDS", 900, 60),
        login_account_limit=_integer("AUTH_LOGIN_ACCOUNT_LIMIT", 5, 1),
        login_origin_limit=_integer("AUTH_LOGIN_ORIGIN_LIMIT", 30, 1),
        login_lock_seconds=_integer("AUTH_LOGIN_LOCK_SECONDS", 900, 1),
        csrf_trusted_origins=tuple(
            origin.strip().rstrip("/")
            for origin in os.getenv(
                "CSRF_TRUSTED_ORIGINS",
                os.getenv(
                    "CORS_ORIGINS",
                    "http://localhost:3000,http://localhost:8080",
                ),
            ).split(",")
            if origin.strip()
        ),
    )
    validate_security_settings(settings)
    return settings


def validate_security_settings(settings: SecuritySettings) -> None:
    production = settings.environment in {"homologation", "staging", "production"}
    if settings.session_samesite not in {"strict", "lax"}:
        raise RuntimeError("AUTH_SESSION_SAMESITE deve ser strict ou lax.")
    if not settings.session_cookie_name:
        raise RuntimeError("AUTH_SESSION_COOKIE_NAME não pode ser vazio.")
    if production and not settings.session_secure:
        raise RuntimeError("AUTH_SESSION_SECURE deve estar habilitado fora de desenvolvimento.")
    if production and not settings.session_cookie_name.startswith("__Host-"):
        raise RuntimeError("O cookie de sessão deve usar o prefixo __Host- fora de desenvolvimento.")
    if production and not settings.csrf_trusted_origins:
        raise RuntimeError("CSRF_TRUSTED_ORIGINS deve listar ao menos uma origem confiável.")
