"""
Script de detecção de fracionamento de empenhos em grupos
usando distâncias pré-computadas (tabela empenho_distancias).

- Consulta de distâncias por jurisdicionado (idunid)
- Paralelização por grupo (joblib)
- Uso de itertuples / add_nodes_from em vez de iterrows
- cluster_id_global atribuído corretamente (1 por cluster)
- Salva clusters no Parquet e também no Postgres (replace por ano)
"""

import os
import re
import time
import argparse
import json
import tempfile
from pathlib import Path
import pandas as pd
import networkx as nx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL
from dotenv import load_dotenv
from tqdm import tqdm
from datetime import datetime
from joblib import Parallel, delayed
try:
    from .filtro_natureza import POLITICA_PADRAO, carregar_politica, SQL_SELECAO, SQL_DIAGNOSTICO
except ImportError:
    from filtro_natureza import POLITICA_PADRAO, carregar_politica, SQL_SELECAO, SQL_DIAGNOSTICO


SCHEMA_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")


def validated_schema(schema: str) -> str:
    if not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError(f"Schema inválido: {schema}")
    return schema


def qualified_table(schema: str, name: str) -> str:
    return f'"{validated_schema(schema)}"."{name}"'


def selection_sql(query: str, schema: str) -> str:
    return query.replace("FROM empenhos e", f"FROM {qualified_table(schema, 'empenhos')} e", 1)

def processar_grupo(ente, idunid, elem, grupo, dist_jur, args):
    clusters = []

    # filtra distâncias do grupo (já restritas ao jurisdicionado)
    dist_grupo = dist_jur[dist_jur["elemdespesatce"] == elem]
    if dist_grupo.empty:
        return []

    # monta grafo
    G = nx.Graph()
    G.add_nodes_from(
        (row.idempenho, {
            "vlr_empenhado": row.vlr_empenhado,
            "dtempenho": row.dtempenho,
            "historico": row.historico,
            "credor": row.credor
        })
        for row in grupo.itertuples()
    )

    valid_ids = set(grupo["idempenho"])
    for row in dist_grupo.itertuples():
        if row.idempenho_1 in valid_ids and row.idempenho_2 in valid_ids:
            dt1 = G.nodes[row.idempenho_1].get("dtempenho")
            dt2 = G.nodes[row.idempenho_2].get("dtempenho")
            if dt1 is None or dt2 is None:
                continue

            # Restringe arestas a eventos na mesma janela temporal
            delta_dias = abs((dt1 - dt2).days)
            if delta_dias <= args.janela_dias:
                G.add_edge(row.idempenho_1, row.idempenho_2, weight=row.similaridade)

    # clusters = componentes conexos
    for comp in nx.connected_components(G):
        if len(comp) >= args.min_cluster:
            soma_cluster = sum(G.nodes[idx]["vlr_empenhado"] for idx in comp)
            if soma_cluster <= args.valor_limiar:
                continue

            sims = [G[u][v]["weight"] for u, v in nx.edges(G.subgraph(comp))]
            min_sim, max_sim = (float(min(sims)), float(max(sims))) if sims else (None, None)

            cluster_items = []
            for idempenho in comp:
                item = G.nodes[idempenho]
                cluster_items.append({
                    "cluster_size": len(comp),
                    "soma_cluster": soma_cluster,
                    "min_sim": min_sim,
                    "max_sim": max_sim,
                    "ano": args.ano,
                    "ente": ente,
                    "idunid": idunid,
                    "elemdespesatce": elem,
                    "credor": item["credor"],
                    "idempenho": idempenho,
                    "data": item["dtempenho"],
                    "valor": item["vlr_empenhado"],
                    "historico": item["historico"],
                })
            clusters.append(cluster_items)

    return clusters

COLUNAS_RESULTADO = [
    "cluster_id", "cluster_size", "soma_cluster", "min_sim", "max_sim", "ano", "ente",
    "idunid", "elemdespesatce", "credor", "idempenho", "data", "valor", "historico",
]


def salvar_resultados(engine, df, ano, relatorio, *, schema=None, output_dir=None):
    """Prepara o arquivo antes de substituir o ano no banco, mesmo com zero grupos."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    tipos = {
        "cluster_id": pa.int64(), "cluster_size": pa.int32(), "ano": pa.int32(),
        "idunid": pa.int64(), "data": pa.date32(),
        **{c: pa.float64() for c in ("soma_cluster", "min_sim", "max_sim", "valor")},
    }
    parquet_schema = pa.schema([(c, tipos.get(c, pa.string())) for c in COLUNAS_RESULTADO])
    parquet_schema = parquet_schema.with_metadata(
        {b"nemesis_relatorio": json.dumps(relatorio, ensure_ascii=False).encode()}
    )
    tabela = pa.Table.from_pandas(df, schema=parquet_schema, preserve_index=False)
    output_dir = Path(output_dir or "data/fracionamento")
    output_dir.mkdir(parents=True, exist_ok=True)
    destino = output_dir / f"grupo_fracionamento_{ano}.parquet"
    fd, temporario = tempfile.mkstemp(dir=output_dir, suffix=".parquet.tmp")
    os.close(fd)
    try:
        pq.write_table(tabela, temporario)
        with engine.begin() as conn:
            target = qualified_table(schema, "clusters_fracionamento") if schema else "clusters_fracionamento"
            conn.execute(text(f"DELETE FROM {target} WHERE ano = :ano"), {"ano": ano})
            if not df.empty:
                df.to_sql("clusters_fracionamento", conn, schema=schema, if_exists="append", index=False,
                          method="multi", chunksize=5000)
        os.replace(temporario, destino)
    finally:
        if os.path.exists(temporario):
            os.unlink(temporario)
    print(f"[INFO] Resultado do ano {ano} substituído: {len(df)} linhas; {destino}")


def main(argv=None, *, db_engine=None, output_dir=None):
    # ==============================
    # Parser de argumentos
    # ==============================
    parser = argparse.ArgumentParser(description="Detecção de fracionamento de empenhos (usando distâncias pré-computadas)")
    parser.add_argument("--valor_limiar", type=float, default=8000,
                        help="Limite de valor para considerar empenho suspeito")
    parser.add_argument("--janela_dias", type=int, default=60,
                        help="Janela temporal em dias para detecção de fracionamento")
    parser.add_argument("--ano", type=int, default=2018,
                        help="Ano de análise dos empenhos")
    parser.add_argument("--sim_limiar", type=float, default=0.85,
                        help="Limiar de similaridade entre embeddings")
    parser.add_argument("--min_cluster", type=int, default=3,
                        help="Número mínimo de empenhos para formar um cluster suspeito")
    parser.add_argument("--data_inicio", type=str, default=None,
                        help="Data inicial no formato YYYY-MM-DD (default: 01-01 do ano)")
    parser.add_argument("--data_fim", type=str, default=None,
                        help="Data final no formato YYYY-MM-DD (default: 12-31 do ano)")
    parser.add_argument("--debug", action="store_true",
                        help="Ativa saída detalhada de debug")
    parser.add_argument("--n_jobs", type=int, default=-1,
                        help="Número de núcleos para paralelização (default: -1 usa todos)")
    parser.add_argument("--filtrar_natureza", action="store_true",
                        help="Ativa exclusões por GND ou elemento da política SIGFIS")
    parser.add_argument("--politica_natureza", type=Path, default=POLITICA_PADRAO,
                        help="Arquivo JSON da política de exclusão")
    parser.add_argument("--diagnostico", action="store_true",
                        help="Somente contabiliza a seleção; não gera nem grava grupos")
    parser.add_argument("--dry_run", action="store_true",
                        help="Gera e contabiliza grupos sem gravar arquivos ou banco")
    parser.add_argument("--schema", required=True,
                        help="Schema versionado pipeline_<run_id> de leitura e escrita")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help="Diretório dos Parquets gerados")
    args = parser.parse_args(argv)
    try:
        validated_schema(args.schema)
        politica = carregar_politica(args.politica_natureza) if args.filtrar_natureza else None
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    # ==============================
    # Configura datas de início e fim
    # ==============================
    if args.data_inicio:
        data_inicio = datetime.strptime(args.data_inicio, "%Y-%m-%d")
    else:
        data_inicio = datetime(args.ano, 1, 1)

    if args.data_fim:
        data_fim = datetime.strptime(args.data_fim, "%Y-%m-%d")
    else:
        data_fim = datetime(args.ano, 12, 31)

    if data_inicio > data_fim or data_inicio.year != args.ano or data_fim.year != args.ano:
        parser.error("O intervalo deve estar ordenado e contido no ano informado")

    # ==============================
    # Configurações do banco
    # ==============================
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    DB_USER = os.getenv("POSTGRES_USER")
    DB_PASS = os.getenv("POSTGRES_PASSWORD")
    DB_HOST = os.getenv("POSTGRES_HOST")
    DB_PORT = os.getenv("POSTGRES_PORT")
    DB_NAME = os.getenv("POSTGRES_DB")

    engine = db_engine or create_engine(URL.create(
        "postgresql+psycopg2", username=DB_USER, password=DB_PASS,
        host=DB_HOST, port=int(DB_PORT or 5432), database=DB_NAME,
    ))

    start_time = time.time()
    print("[INFO] Script iniciado.")

    # ==============================
    # Consulta aos empenhos
    # ==============================
    print("[INFO] Consultando empenhos...")

    params = {
        "limite": float(args.valor_limiar), "ano": int(args.ano),
        "data_inicio": data_inicio, "data_fim": data_fim,
        "filtrar": args.filtrar_natureza,
        "gnds": politica["gnds_excluidos"] if politica else [],
        "elementos": politica["elementos_excluidos"] if politica else [],
    }
    with engine.connect() as conn:
        # As duas consultas usam o mesmo snapshot, inclusive se houver importação concorrente.
        with conn.begin():
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            diagnostico = pd.read_sql(text(selection_sql(SQL_DIAGNOSTICO, args.schema)), conn, params=params)
            df = pd.read_sql(text(selection_sql(SQL_SELECAO, args.schema)), conn, params=params) if not args.diagnostico else None

    detalhes = json.loads(diagnostico.to_json(orient="records"))
    relatorio = {
        "ano": args.ano, "data_inicio": data_inicio.isoformat(), "data_fim": data_fim.isoformat(),
        "parametros": {"valor_limiar": args.valor_limiar, "janela_dias": args.janela_dias,
                       "sim_limiar": args.sim_limiar, "min_cluster": args.min_cluster},
        "filtragem_ativa": args.filtrar_natureza, "politica": politica,
        "total_antes": sum(d["quantidade"] for d in detalhes),
        "total_depois": sum(d["quantidade"] for d in detalhes if d["motivo"] == "mantido"),
        "excluidos_gnd": sum(d["quantidade"] for d in detalhes if d["motivo"] == "gnd"),
        "excluidos_elemento": sum(d["quantidade"] for d in detalhes if d["motivo"] == "elemento"),
        "recuperados_elemento": sum(d["quantidade"] for d in detalhes if d["fonte_natureza"] == "elemento"),
        "sem_classificacao": sum(d["quantidade"] for d in detalhes if d["fonte_natureza"] == "desconhecida"),
        "detalhes": detalhes,
    }
    print("[INFO] Diagnóstico da seleção: " + json.dumps(relatorio, ensure_ascii=False))
    if args.diagnostico:
        if db_engine is None:
            engine.dispose()
        return relatorio
    print(f"[INFO] Total de empenhos carregados para {args.ano}: {len(df)}")

    # ==============================
    # Processamento por jurisdicionado
    # ==============================
    print("[INFO] Processando por jurisdicionado...")

    suspeitas_expandidas = []
    cluster_id_global = 0

    with engine.connect() as conn:
        for (ente, idunid), df_jur in tqdm(df.groupby(["ente", "idunid"], sort=False), desc="Jurisdicionados"):
            # O índice começa por (ano, ente, idunid, elemento, similaridade).
            # Consultar cada elemento separadamente permite usar todas essas
            # colunas e evita varrer as distâncias de todo o jurisdicionado.
            # Os IDs elegíveis são filtrados em processar_grupo por um set;
            # arrays grandes no SQL tornavam a comparação quadrática e levavam
            # o caso de Três Rios a exceder o timeout.
            grupos_com_distancias = []
            for elem, grupo in df_jur.groupby("elemdespesatce", sort=False):
                distancias = qualified_table(args.schema, "empenho_distancias")
                dist_grupo = pd.read_sql(text(f"""
                    SELECT d.elemdespesatce, d.idempenho_1, d.idempenho_2, d.similaridade
                    FROM {distancias} d
                    WHERE d.ano = :ano
                      AND d.similaridade >= :sim
                      AND d.ente = :ente
                      AND d.idunid = :idunid
                      AND d.elemdespesatce = :elem
                """), conn, params={
                    "ano": int(args.ano),
                    "sim": float(args.sim_limiar),
                    "ente": ente,
                    "idunid": int(idunid),
                    "elem": str(elem),
                })
                if not dist_grupo.empty:
                    grupos_com_distancias.append((str(elem), grupo, dist_grupo))

            # O acesso ao banco permanece sequencial; somente a montagem dos
            # grafos, já em memória, é paralelizada.
            resultados = Parallel(n_jobs=args.n_jobs, prefer="threads")(
                delayed(processar_grupo)(ente, int(idunid), elem, grupo, dist_grupo, args)
                for elem, grupo, dist_grupo in grupos_com_distancias
            )

            # consolida resultados do jurisdicionado
            for clusters in resultados:          # cada resultado é lista de clusters
                for cluster_items in clusters:   # cada cluster tem vários empenhos
                    cluster_id_global += 1
                    for item in cluster_items:
                        item["cluster_id"] = cluster_id_global
                        suspeitas_expandidas.append(item)

    relatorio["clusters"] = cluster_id_global
    relatorio["linhas_resultado"] = len(suspeitas_expandidas)
    print("[INFO] Resultado: " + json.dumps(relatorio, ensure_ascii=False))
    if not args.dry_run:
        df_suspeitas = pd.DataFrame(suspeitas_expandidas, columns=COLUNAS_RESULTADO)
        destination = Path(output_dir or args.output_dir or "data/fracionamento")
        salvar_resultados(
            engine, df_suspeitas, args.ano, relatorio,
            schema=args.schema, output_dir=destination,
        )
        relatorio["artifact"] = str(destination / f"grupo_fracionamento_{args.ano}.parquet")
    if db_engine is None:
        engine.dispose()
    print(f"[INFO] Tempo total de execução: {time.time() - start_time:.2f} segundos")
    return relatorio


if __name__ == "__main__":
    main()
