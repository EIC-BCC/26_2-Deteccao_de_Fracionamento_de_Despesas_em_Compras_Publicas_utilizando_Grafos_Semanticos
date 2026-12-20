import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from analisar_tokens_historicos import Estatisticas, analisar_lotes, main


TEST_REVISION = 'a' * 40


class TokenizerSimulado:
    model_max_length = 512

    def num_special_tokens_to_add(self, pair=False):
        return 2

    def __call__(self, entradas, **kwargs):
        self.entradas = entradas
        assert kwargs['truncation'] is False
        assert kwargs['padding'] is False
        assert kwargs['add_special_tokens'] is True
        return {'length': [len(t.split()) + 2 for t in entradas]}


def row(texto, ano=2020):
    return SimpleNamespace(historico=texto, ano=ano)


class AnaliseTests(unittest.TestCase):
    def test_limite_estrito_especiais_vazios_e_anos(self):
        tokenizer = TokenizerSimulado()
        r = analisar_lotes([[row('a b'), row('a b c')],
                            [row(None, 2021), row('   ', None)]], tokenizer, [4, 5])
        geral = r['geral']
        self.assertEqual(geral['total_historicos'], 4)
        self.assertEqual(geral['historicos_nulos'], 1)
        self.assertEqual(geral['historicos_vazios'], 2)
        self.assertEqual(geral['limites'][0]['historicos_truncados'], 1)
        self.assertEqual(geral['limites'][0]['percentual_truncado'], 25.)
        self.assertEqual(geral['limites'][0]['percentual_nao_vazios_truncado'], 50.)
        self.assertEqual(geral['limites'][1]['historicos_truncados'], 0)
        self.assertEqual(geral['percentis']['50'], 2)
        self.assertEqual(geral['percentis']['99'], 5)
        self.assertEqual([x['ano'] for x in r['por_ano']], [2020, 2021, None])

    def test_prefixo_lowercase_e_duplicatas_contam_por_empenho(self):
        tokenizer = TokenizerSimulado()
        r = analisar_lotes([[row(' AQUISIÇÃO DE MATERIAL '), row(' AQUISIÇÃO DE MATERIAL ')]],
                           tokenizer, [5], prefixo='query: ', lowercase=True)
        self.assertEqual(tokenizer.entradas, ['query:  aquisição de material', 'query:  aquisição de material'])
        self.assertEqual(r['geral']['limites'][0]['historicos_truncados'], 2)

    def test_base_vazia_nao_divide_por_zero(self):
        r = analisar_lotes([], TokenizerSimulado(), [128])
        self.assertIsNone(r['geral']['limites'][0]['percentual_truncado'])
        self.assertIsNone(r['geral']['maximo_tokens'])
        json.dumps(r, allow_nan=False)

    def test_main_streaming_read_only_relatorio_e_filtro_ano(self):
        engine = MagicMock()
        conn = engine.connect.return_value.__enter__.return_value
        cursor = conn.execution_options.return_value.execute.return_value
        cursor.partitions.return_value = [[row('a b c')]]
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            destino = Path(tmp) / 'relatorio.json'
            r = main(['--model','modelo','--model-revision',TEST_REVISION,'--schema','pipeline_teste',
                      '--limites-tokens','4','5','4','--anos','2021','2020',
                      '--output',str(destino)], db_engine=engine,
                     tokenizer_factory=lambda *a, **k: TokenizerSimulado())
            self.assertEqual(json.loads(destino.read_text())['geral']['total_historicos'], 1)
            self.assertEqual([x['limite_tokens'] for x in r['geral']['limites']], [4, 5])
            self.assertEqual(r['anos_solicitados'], [2020, 2021])
        self.assertIn('READ ONLY', str(conn.execute.call_args.args[0]))
        self.assertTrue(conn.execution_options.call_args.kwargs['stream_results'])
        cursor.close.assert_called_once()

    def test_limite_menor_que_especiais_rejeitado(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['--model','modelo','--model-revision',TEST_REVISION,'--schema','pipeline_teste','--limite-tokens','1'], tokenizer_factory=lambda *a, **k: TokenizerSimulado())


@unittest.skipUnless(os.getenv('NEMESIS_TEST_LOCAL_TOKENIZER') == '1', 'Tokenizer real em cache opcional')
class TokenizerRealTests(unittest.TestCase):
    def test_contagem_sem_truncamento_em_portugues(self):
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', local_files_only=True)
        historicos = ['Aquisição de materiais para manutenção do veículo, processo nº 123/2020.',
                     'aquisição ' * 150, None]
        r = analisar_lotes([[row(h) for h in historicos]], tokenizer, [128])
        tamanhos = [len(tokenizer((h or '').strip(), truncation=False, padding=False)['input_ids']) for h in historicos]
        self.assertEqual(r['geral']['maximo_tokens'], max(tamanhos))
        self.assertEqual(r['geral']['limites'][0]['historicos_truncados'], sum(n > 128 for n in tamanhos))
        self.assertGreater(tamanhos[1], 128)


@unittest.skipUnless(os.getenv('NEMESIS_TEST_POSTGRES') == '1', 'Integração PostgreSQL opcional')
class PostgresTests(unittest.TestCase):
    def test_cursor_em_lotes_com_snapshot_read_only(self):
        load_dotenv(Path(__file__).resolve().parents[1] / '.env')
        engine = create_engine(URL.create('postgresql+psycopg2', username=os.getenv('POSTGRES_USER'),
            password=os.getenv('POSTGRES_PASSWORD'), host=os.getenv('POSTGRES_HOST'),
            port=int(os.getenv('POSTGRES_PORT', '5432')), database=os.getenv('POSTGRES_DB')))
        with engine.connect() as conn:
            conn.execute(text('CREATE TEMP TABLE tokens_historicos_teste (ano int, historico text)'))
            conn.execute(text("INSERT INTO tokens_historicos_teste VALUES (2020,'a b'), (2021,'a b c'), (2021,NULL)"))
            conn.commit()
            with conn.begin():
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
                cursor = conn.execution_options(stream_results=True, yield_per=2).execute(text('SELECT * FROM tokens_historicos_teste'))
                r = analisar_lotes(cursor.partitions(2), TokenizerSimulado(), [4])
                cursor.close()
                self.assertEqual(r['geral']['total_historicos'], 3)
                self.assertAlmostEqual(r['geral']['limites'][0]['percentual_truncado'], 100/3)
        engine.dispose()


if __name__ == '__main__':
    unittest.main()
