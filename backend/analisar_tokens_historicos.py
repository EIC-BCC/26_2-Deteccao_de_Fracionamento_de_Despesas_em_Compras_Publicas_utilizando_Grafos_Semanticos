"""Diagnóstico de truncamento por tokenizer; leitura em lotes, sem gerar embeddings."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from embedding_config import resolve_model, resolve_model_identity

SCHEMA_PATTERN = re.compile(r"^pipeline_[a-z0-9_]+$")


class Estatisticas:
    def __init__(self):
        self.comprimentos = Counter()
        self.nao_vazios = Counter()
        self.nulos = 0
        self.vazios = 0

    def adicionar(self, historico, tokens):
        self.comprimentos[tokens] += 1
        if historico is None:
            self.nulos += 1
        if historico is None or not historico.strip():
            self.vazios += 1
        else:
            self.nao_vazios[tokens] += 1

    def percentil(self, percentual):
        total = sum(self.comprimentos.values())
        if not total:
            return None
        posicao = max(1, math.ceil(total * percentual / 100))
        acumulado = 0
        for tamanho, quantidade in sorted(self.comprimentos.items()):
            acumulado += quantidade
            if acumulado >= posicao:
                return tamanho

    def relatorio(self, limites):
        total = sum(self.comprimentos.values())
        nao_vazios = total - self.vazios
        resultados = []
        for limite in limites:
            truncados = sum(q for n, q in self.comprimentos.items() if n > limite)
            truncados_nao_vazios = sum(q for n, q in self.nao_vazios.items() if n > limite)
            resultados.append(dict(
                limite_tokens=limite, historicos_truncados=truncados,
                percentual_truncado=100 * truncados / total if total else None,
                historicos_nao_vazios_truncados=truncados_nao_vazios,
                percentual_nao_vazios_truncado=100 * truncados_nao_vazios / nao_vazios if nao_vazios else None,
            ))
        return dict(total_historicos=total, historicos_nulos=self.nulos,
                    historicos_vazios=self.vazios, historicos_nao_vazios=nao_vazios,
                    media_tokens=sum(n*q for n, q in self.comprimentos.items()) / total if total else None,
                    maximo_tokens=max(self.comprimentos) if total else None,
                    percentis={str(p): self.percentil(p) for p in (50, 90, 95, 99)},
                    limites=resultados)


def analisar_lotes(lotes, tokenizer, limites, prefixo='', lowercase=False, progress=None):
    geral = Estatisticas()
    por_ano = {}
    for lote in lotes:
        historicos = [row.historico for row in lote]
        entradas = [(prefixo + (h or '')).strip() for h in historicos]
        if lowercase:
            entradas = [t.lower() for t in entradas]
        # Inclui CLS/SEP etc.; não trunca nem adiciona padding na medição.
        encoded = tokenizer(entradas, add_special_tokens=True, truncation=False,
                            padding=False, return_length=True, return_attention_mask=False,
                            return_token_type_ids=False, verbose=False)
        comprimentos = encoded['length']
        if len(comprimentos) != len(lote):
            raise ValueError('Tokenizer retornou quantidade de sequências diferente do lote')
        for row, historico, tamanho in zip(lote, historicos, comprimentos):
            tamanho = int(tamanho)
            geral.adicionar(historico, tamanho)
            por_ano.setdefault(row.ano, Estatisticas()).adicionar(historico, tamanho)
        if progress:
            progress(len(lote))
    return dict(geral=geral.relatorio(limites),
                por_ano=[dict(ano=ano, **estat.relatorio(limites))
                         for ano, estat in sorted(por_ano.items(), key=lambda item: (item[0] is None, item[0] or 0))])


def positivo(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError('Informe um inteiro positivo')
    return value


def build_parser():
    parser = argparse.ArgumentParser(description='Percentual de históricos que excedem limites de tokens')
    parser.add_argument('--model', help='Modelo/tokenizer Hugging Face ou caminho local; padrão: embedding_model no YAML')
    parser.add_argument('--model-revision', help='Commit SHA imutável do modelo/tokenizer remoto')
    parser.add_argument('--limites-tokens', '--limite-tokens', '--max-tokens', type=positivo, nargs='+', default=[128],
                        help='Um ou mais limites totais, incluindo tokens especiais; padrão: 128')
    parser.add_argument('--anos', type=int, nargs='+', help='Restringe aos anos informados; padrão: todos os empenhos')
    parser.add_argument('--schema', required=True, help='Schema pipeline_<run_id> que contém a geração analisada')
    parser.add_argument('--batch-size', type=positivo, default=1024, help='Históricos por lote; padrão: 1024')
    parser.add_argument('--prefix', default='', help='Prefixo literal incluído na contagem, por exemplo "query: "')
    parser.add_argument('--lowercase', action='store_true', help='Converte entradas para minúsculas antes do tokenizer')
    parser.add_argument('--local-files-only', action='store_true', help='Usa somente tokenizer já disponível no cache/local')
    parser.add_argument('--output', type=Path, help='Grava relatório JSON agregado neste arquivo')
    return parser


def main(argv=None, *, db_engine=None, tokenizer_factory=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not SCHEMA_PATTERN.fullmatch(args.schema):
        parser.error('--schema deve identificar uma geração pipeline_<run_id>')
    limites = sorted(set(args.limites_tokens))
    name, source = resolve_model(args.model)
    revision, artifact_sha256 = resolve_model_identity(name, args.model_revision)
    if tokenizer_factory is None:
        from transformers import AutoTokenizer
        tokenizer_factory = AutoTokenizer.from_pretrained
    tokenizer = tokenizer_factory(
        name, revision=revision, local_files_only=args.local_files_only
    )
    especiais = tokenizer.num_special_tokens_to_add(pair=False)
    if min(limites) < especiais:
        parser.error(f'O tokenizer adiciona {especiais} tokens especiais; escolha limites maiores ou iguais')
    load_dotenv(Path(__file__).with_name('.env'))
    engine = db_engine if db_engine is not None else create_engine(URL.create(
        'postgresql+psycopg2', username=os.getenv('POSTGRES_USER'), password=os.getenv('POSTGRES_PASSWORD'),
        host=os.getenv('POSTGRES_HOST'), port=int(os.getenv('POSTGRES_PORT', '5432')), database=os.getenv('POSTGRES_DB')))
    params = {}
    sql = f'SELECT ano, historico FROM "{args.schema}".empenhos'
    if args.anos:
        sql += ' WHERE ano = ANY(CAST(:anos AS integer[]))'
        params['anos'] = sorted(set(args.anos))
    lidos = 0
    proximo_aviso = 50000

    def progress(quantidade):
        nonlocal lidos, proximo_aviso
        lidos += quantidade
        if lidos >= proximo_aviso:
            print(f'[INFO] Históricos analisados: {lidos:,}', file=sys.stderr)
            proximo_aviso += 50000

    print(f'[INFO] Tokenizer: {name}; limites: {limites}; contagem inclui tokens especiais', file=sys.stderr)
    try:
        with engine.connect() as conn:
            with conn.begin():
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
                result = conn.execution_options(stream_results=True, yield_per=args.batch_size).execute(text(sql), params)
                try:
                    report = analisar_lotes(result.partitions(args.batch_size), tokenizer, limites,
                                            args.prefix, args.lowercase, progress)
                finally:
                    result.close()
    finally:
        if db_engine is None:
            engine.dispose()
    max_length = getattr(tokenizer, 'model_max_length', None)
    report.update(modelo=name, revisao_modelo=revision,
                  hash_artefato_modelo=artifact_sha256,
                  origem_modelo=source, tokenizer_class=type(tokenizer).__name__,
                  limite_declarado_tokenizer=max_length if isinstance(max_length, int) and max_length < 1000000 else None,
                  tokens_especiais=especiais, prefixo=args.prefix, lowercase=args.lowercase,
                  anos_solicitados=params.get('anos'), batch_size=args.batch_size,
                  criado_em=datetime.now(timezone.utc).isoformat(),
                  criterio='tokens > limite; inclui tokens especiais; sem truncamento ou padding; cada empenho conta uma vez')
    print(f'Históricos analisados: {report["geral"]["total_historicos"]:,}')
    print(f'Vazios (incluindo NULL): {report["geral"]["historicos_vazios"]:,}')
    print('Limite | Históricos truncados | Percentual do total')
    for row in report['geral']['limites']:
        pct = row['percentual_truncado']
        percentual = f'{pct:.2f}%' if pct is not None else 'N/A'
        print(f'{row["limite_tokens"]:6} | {row["historicos_truncados"]:20,} | {percentual}')
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        print(f'Relatório JSON: {args.output}')
    return report


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as exc:
        build_parser().exit(2, f'Erro: {exc}\n')
