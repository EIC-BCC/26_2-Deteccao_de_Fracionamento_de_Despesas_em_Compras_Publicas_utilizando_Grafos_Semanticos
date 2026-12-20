"""Baixa empenhos do Portal da Transparência sem persistir credenciais."""

import argparse
import csv
from datetime import datetime
import os
from pathlib import Path
import sys
from typing import Callable, Mapping

import requests


API_URL = "https://api.portaldatransparencia.gov.br/api-de-dados/empenhos"
API_KEY_ENV = "PORTAL_TRANSPARENCIA_API_KEY"
DEFAULT_TIMEOUT_SECONDS = 30.0


def obter_chave_api(environ: Mapping[str, str] | None = None) -> str:
    ambiente = os.environ if environ is None else environ
    chave = ambiente.get(API_KEY_ENV, "").strip()
    if not chave:
        raise RuntimeError(
            f"Defina {API_KEY_ENV} no ambiente antes de executar o script."
        )
    return chave


def buscar_empenhos_por_data(
    data_str: str,
    limite: int = 50,
    *,
    api_key: str | None = None,
    output_dir: str | Path = ".",
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    http_get: Callable = requests.get,
) -> Path | None:
    if limite < 1:
        raise ValueError("O limite deve ser maior que zero.")
    if timeout <= 0:
        raise ValueError("O timeout deve ser maior que zero.")

    try:
        data = datetime.strptime(data_str, "%d/%m/%Y")
    except ValueError as exc:
        raise ValueError("Formato de data inválido. Use DD/MM/AAAA.") from exc

    chave = api_key.strip() if api_key is not None else obter_chave_api()
    if not chave:
        raise RuntimeError("A chave da API não pode ser vazia.")

    params = {
        "dataInicio": data.strftime("%Y-%m-%d"),
        "dataFim": data.strftime("%Y-%m-%d"),
        "pagina": 1,
        "tamanhoPagina": limite,
    }
    headers = {
        "chave-api-dados": chave,
        "User-Agent": "NEMESIS/1.0",
        "Accept": "application/json",
    }

    try:
        response = http_get(
            API_URL,
            params=params,
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        detalhe = f" (HTTP {status})" if status is not None else ""
        raise RuntimeError(f"Falha ao consultar o Portal da Transparência{detalhe}.") from exc

    try:
        empenhos = response.json()
    except ValueError as exc:
        raise RuntimeError("O Portal da Transparência retornou JSON inválido.") from exc

    if not isinstance(empenhos, list):
        raise RuntimeError("A resposta da API não contém uma lista de empenhos.")
    if not empenhos:
        return None
    if not all(isinstance(empenho, dict) for empenho in empenhos):
        raise RuntimeError("A resposta da API contém um empenho inválido.")

    destino = Path(output_dir)
    destino.mkdir(parents=True, exist_ok=True)
    caminho = destino / f"empenhos_{data.strftime('%Y%m%d')}.csv"
    campos = list(dict.fromkeys(campo for empenho in empenhos for campo in empenho))
    with caminho.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=campos, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(empenhos)
    return caminho


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Baixa empenhos do Portal da Transparência para CSV."
    )
    parser.add_argument("data", help="Data consultada no formato DD/MM/AAAA.")
    parser.add_argument("--limite", type=int, default=50)
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        caminho = buscar_empenhos_por_data(
            args.data,
            args.limite,
            output_dir=args.output_dir,
            timeout=args.timeout,
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    if caminho is None:
        print("Nenhum empenho encontrado para a data especificada.")
    else:
        print(f"Empenhos salvos em {caminho}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
