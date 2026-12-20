"""Planeja ou executa a retenção dos eventos de uso."""

from __future__ import annotations

import argparse
import os

from sqlalchemy import text

from routes.db import get_engine


def retention_days(value: int | None = None) -> int:
    days = value if value is not None else int(os.getenv("USAGE_RETENTION_DAYS", "180"))
    if days < 30 or days > 3650:
        raise ValueError("A retenção deve ficar entre 30 e 3650 dias.")
    return days


def cleanup(days: int, execute: bool = False) -> dict:
    days = retention_days(days)
    statement = (
        "DELETE FROM public.usage_events "
        if execute
        else "SELECT COUNT(*) FROM public.usage_events "
    ) + "WHERE occurred_at < now() - make_interval(days => :days)"
    context = get_engine().begin() if execute else get_engine().connect()
    with context as conn:
        result = conn.execute(text(statement), {"days": days})
        affected = result.rowcount if execute else result.scalar_one()
    return {"execute": execute, "retention_days": days, "events": affected}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=None)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    result = cleanup(retention_days(args.days), args.execute)
    mode = "removidos" if args.execute else "elegíveis para remoção"
    print(f"{result['events']} evento(s) {mode}; retenção: {result['retention_days']} dias.")


if __name__ == "__main__":
    main()
