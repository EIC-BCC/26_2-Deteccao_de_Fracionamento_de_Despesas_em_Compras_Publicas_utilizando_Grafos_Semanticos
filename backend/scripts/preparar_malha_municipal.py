"""Converte uma malha municipal do IBGE em GeoJSON simplificado para o NEMESIS.

Requer o utilitário ``ogr2ogr`` (GDAL). O shapefile permanece como fonte externa;
somente o GeoJSON simplificado e os metadados necessários são publicados.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from geografia.indicadores import CatalogoMunicipios


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def descobrir_campo(propriedades: dict, candidatos: list[str], descricao: str) -> str:
    por_maiuscula = {str(k).upper(): k for k in propriedades}
    for candidato in candidatos:
        if candidato.upper() in por_maiuscula:
            return por_maiuscula[candidato.upper()]
    raise ValueError(f"Campo de {descricao} não encontrado. Disponíveis: {sorted(propriedades)}")


def canonizar_geojson(
    bruto: dict,
    *,
    versao: str,
    uf: str,
    tolerancia: float,
    fonte_url: str | None,
    fonte_sha256: str,
) -> dict:
    if not bruto.get("features"):
        raise ValueError("A conversão não produziu municípios")
    amostra = bruto["features"][0].get("properties") or {}
    campo_codigo = descobrir_campo(amostra, ["CD_MUN", "CD_GEOCMU", "GEOCODIGO"], "código IBGE")
    campo_nome = descobrir_campo(amostra, ["NM_MUN", "NM_MUNICIP", "NOME"], "nome")
    campo_uf = descobrir_campo(amostra, ["SIGLA_UF", "UF"], "UF")
    campo_area = next((k for k in amostra if str(k).upper() in {"AREA_KM2", "AREA"}), None)
    features = []
    codigos = set()
    for feature in bruto["features"]:
        props = feature.get("properties") or {}
        codigo = str(props.get(campo_codigo) or "").strip()
        if len(codigo) != 7 or not codigo.isdigit():
            raise ValueError(f"Código IBGE inválido: {codigo!r}")
        if codigo in codigos:
            raise ValueError(f"Código IBGE duplicado: {codigo}")
        codigos.add(codigo)
        area = props.get(campo_area) if campo_area else None
        features.append({
            "type": "Feature",
            "id": codigo,
            "properties": {
                "codigo_ibge": codigo,
                "nome": str(props.get(campo_nome) or "").strip(),
                "uf": str(props.get(campo_uf) or uf).strip(),
                "area_km2": area,
            },
            "geometry": feature.get("geometry"),
        })
    features.sort(key=lambda item: item["properties"]["codigo_ibge"])
    return {
        "type": "FeatureCollection",
        "name": f"municipios_{uf.lower()}_{versao}_simplificado",
        "metadata": {
            "fonte": f"IBGE - Malha Municipal Digital {versao}",
            "versao": versao,
            "uf": uf,
            "crs_origem": "SIRGAS 2000",
            "crs_geojson": "WGS 84 (EPSG:4326)",
            "tolerancia_simplificacao_graus": tolerancia,
            "url": fonte_url,
            "sha256_shapefile": fonte_sha256,
        },
        "features": features,
    }


def auditar_entes(resultados_dir: Path, catalogo: CatalogoMunicipios) -> dict:
    entes = set()
    arquivos = sorted(resultados_dir.glob("grupo_fracionamento_*.parquet"))
    for arquivo in arquivos:
        coluna = pd.read_parquet(arquivo, columns=["ente"])
        entes.update(str(valor) for valor in coluna["ente"].dropna().unique())
    mapeados = {ente: catalogo.codigo_para_ente(ente) for ente in sorted(entes)}
    return {
        "arquivos_analisados": [arquivo.name for arquivo in arquivos],
        "total_entes": len(entes),
        "total_mapeados": sum(codigo is not None for codigo in mapeados.values()),
        "entes_nao_mapeados": [ente for ente, codigo in mapeados.items() if codigo is None],
        "mapeamentos": mapeados,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepara a malha municipal do IBGE para o painel geográfico")
    parser.add_argument("shapefile", type=Path, help="Arquivo .shp da malha municipal")
    parser.add_argument("--output", type=Path, required=True, help="GeoJSON simplificado de saída")
    parser.add_argument("--versao", required=True, help="Versão de referência da malha, por exemplo 2025")
    parser.add_argument("--uf", default="RJ", help="UF esperada (default: RJ)")
    parser.add_argument("--tolerancia", type=float, default=0.002, help="Simplificação em graus (default: 0.002)")
    parser.add_argument("--fonte-url", help="URL oficial do arquivo de origem")
    parser.add_argument("--aliases", type=Path, help="JSON de aliases validados")
    parser.add_argument("--resultados-dir", type=Path, help="Diretório de Parquets para auditar correspondências")
    parser.add_argument("--relatorio", type=Path, help="Arquivo JSON para o relatório de correspondências")
    args = parser.parse_args(argv)

    if not args.shapefile.exists():
        parser.error(f"Shapefile não encontrado: {args.shapefile}")
    if args.tolerancia < 0:
        parser.error("A tolerância não pode ser negativa")
    ogr2ogr = shutil.which("ogr2ogr")
    if not ogr2ogr:
        parser.error("ogr2ogr não encontrado; instale o GDAL para preparar a malha")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        temporario = Path(tmp) / "malha.geojson"
        comando = [
            ogr2ogr, "-f", "GeoJSON", str(temporario), str(args.shapefile),
            "-t_srs", "EPSG:4326", "-simplify", str(args.tolerancia),
        ]
        subprocess.run(comando, check=True)
        bruto = json.loads(temporario.read_text(encoding="utf-8"))

    geojson = canonizar_geojson(
        bruto,
        versao=args.versao,
        uf=args.uf.upper(),
        tolerancia=args.tolerancia,
        fonte_url=args.fonte_url,
        fonte_sha256=sha256(args.shapefile),
    )
    temporario_saida = args.output.with_suffix(args.output.suffix + ".tmp")
    temporario_saida.write_text(
        json.dumps(geojson, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    temporario_saida.replace(args.output)

    relatorio = {
        "geojson": str(args.output),
        "municipios": len(geojson["features"]),
        "sha256_geojson": sha256(args.output),
    }
    if args.resultados_dir:
        catalogo = CatalogoMunicipios.carregar(args.output, args.aliases)
        relatorio["correspondencias"] = auditar_entes(args.resultados_dir, catalogo)
    if args.relatorio:
        args.relatorio.parent.mkdir(parents=True, exist_ok=True)
        args.relatorio.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    return relatorio


if __name__ == "__main__":
    main()
