"""Cria o primeiro administrador de uma instalação nova do NEMESIS."""

from __future__ import annotations

import argparse
from getpass import getpass
import json
import os
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL

from routes.auth_utils import hash_password


def create_database_engine() -> Engine:
    required = {
        "POSTGRES_USER": os.getenv("POSTGRES_USER"),
        "POSTGRES_PASSWORD": os.getenv("POSTGRES_PASSWORD"),
        "POSTGRES_HOST": os.getenv("POSTGRES_HOST"),
        "POSTGRES_DB": os.getenv("POSTGRES_DB"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            "Variáveis obrigatórias ausentes: " + ", ".join(sorted(missing))
        )
    configured_port = os.getenv("POSTGRES_PORT", "5432")
    try:
        port = int(configured_port)
    except ValueError as exc:
        raise RuntimeError("POSTGRES_PORT deve ser um inteiro.") from exc

    return create_engine(
        URL.create(
            "postgresql+psycopg2",
            username=required["POSTGRES_USER"],
            password=required["POSTGRES_PASSWORD"],
            host=required["POSTGRES_HOST"],
            port=port,
            database=required["POSTGRES_DB"],
        ),
        pool_pre_ping=True,
    )


def validate_credentials(username: str, password: str, confirmation: str) -> str:
    normalized_username = username.strip()
    if not normalized_username:
        raise ValueError("O nome do usuário não pode ser vazio.")
    if len(password) < 12:
        raise ValueError("A senha inicial deve ter pelo menos 12 caracteres.")
    if password != confirmation:
        raise ValueError("As senhas informadas não coincidem.")
    return normalized_username


def bootstrap_first_admin(engine: Engine, username: str, password: str) -> int:
    """Cria o único usuário permitido pelo bootstrap e atribui o papel admin."""
    with engine.begin() as connection:
        connection.execute(text("LOCK TABLE public.users IN EXCLUSIVE MODE"))
        user_count = connection.execute(
            text("SELECT COUNT(*) FROM public.users")
        ).scalar_one()
        if user_count:
            raise RuntimeError(
                "O bootstrap foi recusado porque já existe usuário cadastrado. "
                "Use a API administrativa com uma conta que possua admin.manage."
            )

        role_id = connection.execute(
            text("SELECT id FROM public.roles WHERE name = 'admin'")
        ).scalar_one_or_none()
        if role_id is None:
            raise RuntimeError(
                "O papel admin não existe. Confirme a aplicação de sql/auth_schema.sql."
            )

        password_digest = hash_password(password)
        user_id = connection.execute(
            text(
                """
                INSERT INTO public.users (username, password_hash)
                VALUES (:username, :password_hash)
                RETURNING id
                """
            ),
            {"username": username, "password_hash": password_digest},
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO public.user_roles (user_id, role_id)
                VALUES (:user_id, :role_id)
                """
            ),
            {"user_id": user_id, "role_id": role_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO public.admin_audit_events (
                    request_id, actor_user_id, actor_username, action,
                    target_type, target_id, before_state, after_state
                ) VALUES (
                    :request_id, NULL, 'system/bootstrap', 'user.bootstrapped',
                    'user', :target_id, NULL, CAST(:after_state AS jsonb)
                )
                """
            ),
            {
                "request_id": str(uuid4()),
                "target_id": str(user_id),
                "after_state": json.dumps(
                    {
                        "id": user_id,
                        "username": username,
                        "is_active": True,
                        "roles": ["admin"],
                    }
                ),
            },
        )
    return int(user_id)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cria o primeiro usuário administrador do NEMESIS."
    )
    parser.add_argument("--username", default="admin")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    password = getpass("Senha inicial: ")
    confirmation = getpass("Confirme a senha: ")
    username = validate_credentials(args.username, password, confirmation)

    engine = create_database_engine()
    try:
        user_id = bootstrap_first_admin(engine, username, password)
    finally:
        engine.dispose()
    print(f"Administrador criado: username={username!r}, id={user_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
