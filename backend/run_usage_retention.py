"""Executa automaticamente a política de retenção da telemetria funcional."""

from __future__ import annotations

import logging
import os
import signal
from threading import Event

from cleanup_usage_events import cleanup, retention_days


logger = logging.getLogger(__name__)


def interval_seconds(value: int | None = None) -> int:
    interval = (
        value
        if value is not None
        else int(os.getenv("USAGE_RETENTION_INTERVAL_SECONDS", "86400"))
    )
    if interval < 3600 or interval > 2_678_400:
        raise ValueError("O intervalo da retenção deve ficar entre 1 hora e 31 dias.")
    return interval


def run_once() -> dict:
    result = cleanup(retention_days(), execute=True)
    logger.info(
        "Retenção de uso concluída: %s evento(s) removido(s); janela=%s dias",
        result["events"],
        result["retention_days"],
    )
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stop = Event()

    def request_stop(_signum, _frame) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    interval = interval_seconds()
    while not stop.is_set():
        try:
            run_once()
        except Exception:
            logger.exception("Falha na execução automática da retenção de uso")
        stop.wait(interval)


if __name__ == "__main__":
    main()
