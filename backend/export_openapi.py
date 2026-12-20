"""Exporta o contrato OpenAPI da aplicação em formato JSON determinístico."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from main import app


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPOSITORY_ROOT / "docs" / "api" / "openapi.json"


def serialized_schema() -> str:
    return json.dumps(
        app.openapi(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"


def export_schema(output: Path, *, check: bool = False) -> bool:
    expected = serialized_schema()
    if check:
        return output.is_file() and output.read_text(encoding="utf-8") == expected

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(expected, encoding="utf-8")
    temporary.replace(output)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"arquivo de destino (padrão: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="não grava; falha quando o arquivo versionado está desatualizado",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    output = args.output.expanduser().resolve()
    if not export_schema(output, check=args.check):
        print(
            f"Contrato OpenAPI desatualizado: execute python export_openapi.py --output {output}",
            file=sys.stderr,
        )
        return 1
    action = "validado" if args.check else "exportado"
    print(f"Contrato OpenAPI {action}: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
