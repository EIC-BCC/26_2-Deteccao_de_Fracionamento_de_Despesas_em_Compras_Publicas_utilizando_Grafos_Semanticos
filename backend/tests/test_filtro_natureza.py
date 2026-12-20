"""Execute: python -m unittest discover -s tests -p 'test_filtro_natureza.py'."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import contextlib
import io
from argparse import Namespace
from datetime import date

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
import pyarrow.parquet as pq
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError
from dotenv import load_dotenv
from auditoria.filtro_natureza import carregar_politica, POLITICA_PADRAO, SQL_SELECAO, SQL_DIAGNOSTICO
from auditoria.gerar_grupos_fracionamento import processar_grupo, salvar_resultados, COLUNAS_RESULTADO
from auditoria import gerar_grupos_fracionamento as geracao


class PoliticaTests(unittest.TestCase):
    def test_consultas_podem_ser_direcionadas_ao_staging(self):
        sql = geracao.selection_sql(SQL_SELECAO, 'pipeline_teste')
        self.assertIn('FROM "pipeline_teste"."empenhos" e', sql)
        with self.assertRaises(ValueError):
            geracao.selection_sql(SQL_SELECAO, 'public;drop')

    def test_codigos_invalidos_rejeitados(self):
        politica = carregar_politica(POLITICA_PADRAO)
        self.assertEqual(politica['gnds_excluidos'], ['1', '2', '5', '6'])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'politica.json'
            for valores in ([14], ['14', '14'], ['00'], ['99; DROP TABLE empenhos']):
                politica['elementos_excluidos'] = valores
                p.write_text(json.dumps(politica))
                with self.assertRaises(ValueError): carregar_politica(p)

    def test_aresta_excluida_nao_reintroduz_empenho(self):
        grupo = pd.DataFrame([
            {'idempenho': i, 'vlr_empenhado': 3000, 'dtempenho': date(2020, 1, 1),
             'historico': '', 'credor': ''} for i in ['a', 'b', 'c']
        ])
        dist = pd.DataFrame([
            {'elemdespesatce': 'MATERIAL', 'idempenho_1': a, 'idempenho_2': b, 'similaridade': .9}
            for a, b in [('a', 'b'), ('b', 'c'), ('c', 'excluido')]
        ])
        args = Namespace(janela_dias=60, min_cluster=3, valor_limiar=8000, ano=2020)
        clusters = processar_grupo('ENTE', 1, 'MATERIAL', grupo, dist, args)
        self.assertEqual({r['idempenho'] for r in clusters[0]}, {'a', 'b', 'c'})


class ModosSemGravacaoTests(unittest.TestCase):
    def test_diagnostico_e_dry_run_nao_gravam(self):
        diagnostico = pd.DataFrame(columns=['motivo', 'fonte_natureza', 'gnd', 'elemento_codigo', 'quantidade'])
        empenhos = pd.DataFrame(columns=['idempenho', 'ente', 'idunid', 'elemdespesatce',
                                        'vlr_empenhado', 'dtempenho', 'historico', 'credor'])
        for modo, consultas in [('--diagnostico', 1), ('--dry_run', 2)]:
            with self.subTest(modo=modo), patch.object(geracao, 'create_engine'), \
                 patch.object(geracao.pd, 'read_sql', side_effect=[diagnostico, empenhos]) as ler, \
                 patch.object(geracao, 'salvar_resultados') as salvar, \
                 contextlib.redirect_stdout(io.StringIO()):
                relatorio = geracao.main([
                    '--ano', '2020', '--schema', 'pipeline_run',
                    '--filtrar_natureza', modo,
                ])
                salvar.assert_not_called()
                self.assertEqual(ler.call_count, consultas)
                self.assertEqual(relatorio['total_depois'], 0)


class PersistenciaTests(unittest.TestCase):
    def test_resultado_nao_vazio_substitui_ano(self):
        engine = create_engine('sqlite://')
        linha = dict(cluster_id=1, cluster_size=3, soma_cluster=9000., min_sim=.9,
                     max_sim=.95, ano=2020, ente='ENTE', idunid=1,
                     elemdespesatce='MATERIAL', credor='CREDOR', idempenho='a',
                     data=date(2020, 1, 1), valor=3000., historico='MATERIAL')
        df = pd.DataFrame([linha], columns=COLUNAS_RESULTADO)
        df.assign(cluster_id=9).to_sql('clusters_fracionamento', engine, index=False)
        with tempfile.TemporaryDirectory() as tmp:
            anterior = os.getcwd()
            os.chdir(tmp)
            try:
                salvar_resultados(engine, df, 2020, {'clusters': 1})
                tabela = pq.read_table('data/fracionamento/grupo_fracionamento_2020.parquet')
                self.assertEqual(tabela.num_rows, 1)
                self.assertEqual(tabela.column('cluster_id').to_pylist(), [1])
                with engine.connect() as conn:
                    self.assertEqual(conn.execute(text('SELECT cluster_id FROM clusters_fracionamento')).all(), [(1,)])
            finally:
                os.chdir(anterior)
        engine.dispose()

    def test_vazio_e_rollback_preservam_resultados_corretos(self):
        engine = create_engine('sqlite://')
        with engine.begin() as conn:
            conn.execute(text('CREATE TABLE clusters_fracionamento (ano INTEGER, cluster_id INTEGER)'))
            conn.execute(text('INSERT INTO clusters_fracionamento VALUES (2020, 7), (2021, 8)'))
        with tempfile.TemporaryDirectory() as tmp:
            anterior = os.getcwd()
            os.chdir(tmp)
            try:
                vazio = pd.DataFrame(columns=COLUNAS_RESULTADO)
                salvar_resultados(engine, vazio, 2020, {'clusters': 0})
                arquivo = Path('data/fracionamento/grupo_fracionamento_2020.parquet')
                tabela = pq.read_table(arquivo)
                self.assertEqual(tabela.num_rows, 0)
                self.assertEqual(tabela.column_names, COLUNAS_RESULTADO)
                self.assertEqual(str(tabela.schema.field('data').type), 'date32[day]')
                self.assertIn(b'nemesis_relatorio', tabela.schema.metadata)
                with engine.connect() as conn:
                    self.assertEqual(conn.execute(text('SELECT ano FROM clusters_fracionamento')).all(), [(2021,)])
                # Força falha na inserção depois do DELETE: tabela simplificada não tem as demais colunas.
                with engine.begin() as conn:
                    conn.execute(text('INSERT INTO clusters_fracionamento VALUES (2020, 9)'))
                antes = arquivo.read_bytes()
                linha = {c: None for c in COLUNAS_RESULTADO}
                linha.update(ano=2020, cluster_id=1)
                with self.assertRaises(SQLAlchemyError):
                    salvar_resultados(engine, pd.DataFrame([linha]), 2020, {})
                self.assertEqual(arquivo.read_bytes(), antes)
                with engine.connect() as conn:
                    self.assertEqual(conn.execute(text('SELECT cluster_id FROM clusters_fracionamento WHERE ano=2020')).scalar(), 9)
                self.assertFalse(list(arquivo.parent.glob('*.tmp')))
            finally:
                os.chdir(anterior)
        engine.dispose()


@unittest.skipUnless(os.getenv('NEMESIS_TEST_POSTGRES') == '1', 'Integração PostgreSQL opcional')
class PostgresTests(unittest.TestCase):
    def test_sql_normalizacao_e_exclusao(self):
        load_dotenv(Path(__file__).resolve().parents[1] / '.env')
        engine = create_engine(URL.create('postgresql+psycopg2',
            username=os.getenv('POSTGRES_USER'), password=os.getenv('POSTGRES_PASSWORD'),
            host=os.getenv('POSTGRES_HOST'), port=int(os.getenv('POSTGRES_PORT', '5432')),
            database=os.getenv('POSTGRES_DB')))
        with engine.begin() as conn:
            conn.execute(text('''CREATE TEMP TABLE empenhos (
                idempenho text, ente text, idunid bigint, elemdespesatce text,
                vlr_empenhado numeric, dtempenho date, historico text, credor text,
                ano int, cod_elem numeric, elemento bigint) ON COMMIT DROP'''))
            casos = [
                ('folha', '31901100', 20200036331901100),
                ('diaria', '33901400', 20200036333901400),
                ('material', '33903096', 20200036333903096),
                ('gnd5', '45903000', 20200036345903000),
                ('nan_recuperado', 'NaN', 20200036333901400),
                ('null_recuperado', None, 20200036333903000),
                ('fracao', '33903000.5', 0), ('infinito', 'Infinity', 0),
                ('desconhecido', None, 123), ('negativo', None, -33901400),
                ('elemento_invalido', '33900000', 0),
                ('principal_prevalece', '33903000', 20200036331901100),
            ]
            conn.execute(text('''INSERT INTO empenhos VALUES
                (:id, 'ENTE', 1, 'DESCRICAO', 3000, '2020-01-01', '', '', 2020, :cod, :elem)'''),
                [{'id': i, 'cod': c, 'elem': e} for i, c, e in casos])
            politica = carregar_politica(POLITICA_PADRAO)
            params = dict(limite=8000, ano=2020, data_inicio=date(2020,1,1), data_fim=date(2020,12,31),
                          filtrar=True, gnds=politica['gnds_excluidos'], elementos=politica['elementos_excluidos'])
            ids = {r.idempenho for r in conn.execute(text(SQL_SELECAO), params)}
            self.assertEqual(ids, {'material', 'null_recuperado', 'fracao', 'infinito',
                                   'desconhecido', 'negativo', 'elemento_invalido', 'principal_prevalece'})
            detalhes = conn.execute(text(SQL_DIAGNOSTICO), params).mappings().all()
            self.assertEqual(sum(r['quantidade'] for r in detalhes), len(casos))
            self.assertEqual(sum(r['quantidade'] for r in detalhes if r['motivo']=='gnd'), 2)
            params.update(filtrar=False, gnds=[], elementos=[])
            self.assertEqual(len(conn.execute(text(SQL_SELECAO), params).all()), len(casos))
        engine.dispose()


if __name__ == '__main__':
    unittest.main()
