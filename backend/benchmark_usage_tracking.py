"""Mede e valida a latência isolada de persistência da telemetria de uso."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import math
import time
from uuid import uuid4

from sqlalchemy import bindparam, text

from routes.db import dispose_engine, get_engine, initialize_engine
from routes.usage_tracking import UsageDefinition, record_usage_event


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * quantile) - 1)]


def benchmark(iterations: int, max_p95_ms: float) -> dict:
    if iterations < 5 or iterations > 10_000:
        raise ValueError("Use entre 5 e 10000 iterações.")
    request_ids = [str(uuid4()) for _ in range(iterations)]
    durations: list[float] = []
    definition = UsageDefinition("autenticacao", "login")
    try:
        for request_id in request_ids:
            started = time.perf_counter()
            record_usage_event(
                occurred_at=datetime.now(timezone.utc),
                request_id=request_id,
                user=None,
                definition=definition,
                route="/auth/login",
                method="POST",
                status=401,
                duration_ms=0,
            )
            durations.append((time.perf_counter() - started) * 1000)
        statement = text(
            "SELECT COUNT(*) FROM public.usage_events WHERE request_id IN :request_ids"
        ).bindparams(bindparam("request_ids", expanding=True))
        with get_engine().connect() as conn:
            stored = conn.execute(statement, {"request_ids": request_ids}).scalar_one()
        if stored != iterations:
            raise RuntimeError(
                f"Foram persistidos {stored} de {iterations} eventos; verifique os logs."
            )
        result = {
            "iterations": iterations,
            "average_ms": sum(durations) / len(durations),
            "p95_ms": percentile(durations, 0.95),
            "max_ms": max(durations),
            "threshold_ms": max_p95_ms,
        }
        if result["p95_ms"] > max_p95_ms:
            raise RuntimeError(
                f"p95 {result['p95_ms']:.2f} ms excede o limite {max_p95_ms:.2f} ms."
            )
        return result
    finally:
        if request_ids:
            statement = text(
                "DELETE FROM public.usage_events WHERE request_id IN :request_ids"
            ).bindparams(bindparam("request_ids", expanding=True))
            with get_engine().begin() as conn:
                conn.execute(statement, {"request_ids": request_ids})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--max-p95-ms", type=float, default=250.0)
    args = parser.parse_args()
    initialize_engine()
    try:
        result = benchmark(args.iterations, args.max_p95_ms)
    finally:
        dispose_engine()
    print(
        "telemetria: {iterations} eventos; média={average_ms:.2f} ms; "
        "p95={p95_ms:.2f} ms; máximo={max_ms:.2f} ms; limite={threshold_ms:.2f} ms".format(
            **result
        )
    )


if __name__ == "__main__":
    main()
