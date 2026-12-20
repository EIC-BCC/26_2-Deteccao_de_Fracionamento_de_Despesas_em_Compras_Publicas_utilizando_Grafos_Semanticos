import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
import generate_embeddings as generation
from embedding_config import resolve_model, resolve_model_identity, GLOVE_MODEL
from embedding_normalization import normalization_spec
from embedding_metadata import ensure_compatible, read_embedding_metadata
from routes.model_utils import create_embeddings

TEST_REVISION = "a" * 40


class FakeModel:
    def __init__(self, dimension=384):
        self.dimension = dimension
        self.inputs = []

    def get_sentence_embedding_dimension(self):
        return self.dimension

    def encode(self, texts, **kwargs):
        self.inputs.extend(texts)
        return np.array([np.full(self.dimension, len(t), dtype=np.float32) for t in texts])


class MemoryCheckpoint:
    def __init__(self):
        self.status = {}

    def is_completed(self, unit_key):
        return self.status.get(unit_key) == "completed"

    def start(self, unit_key):
        self.status[unit_key] = "running"

    def complete(self, unit_key, input_count, output_count):
        self.status[unit_key] = "completed"

    def fail(self, unit_key, error):
        self.status[unit_key] = "failed"


class ConfigurationTests(unittest.TestCase):
    def test_cli_precedence_yaml_and_local_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'config.yaml'
            config.write_text('embedding_model: modelo-yaml\n')
            self.assertEqual(resolve_model(config_path=config), ('modelo-yaml', 'config.yaml'))
            self.assertEqual(resolve_model('modelo-cli', config), ('modelo-cli', '--model'))
            self.assertEqual(resolve_model(tmp, config)[0], str(Path(tmp).resolve()))
            revision, digest = resolve_model_identity(str(Path(tmp).resolve()))
            self.assertEqual(revision, f'sha256:{digest}')
            with self.assertRaises(ValueError): resolve_model('  ', config)
            config.write_text('embedding_model: null\n')
            with self.assertRaises(ValueError): resolve_model(config_path=config)
            with self.assertRaisesRegex(ValueError, 'model-revision'):
                resolve_model_identity('outro-modelo', config_path=config)
            with self.assertRaisesRegex(ValueError, 'commit SHA'):
                resolve_model_identity('outro-modelo', 'main', config_path=config)

    def test_incompatible_arguments_do_not_load_model(self):
        factory = Mock()
        for args in (
            ['--framework', 'mindspore', '--model', 'modelo'],
            ['--framework', 'mindspore', '--model-revision', TEST_REVISION],
            ['--existing-model', 'modelo'],
        ):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                generation.main(args, model_factory=factory)
        factory.assert_not_called()

    def test_dimension_and_nonfinite_probe_fail_before_database(self):
        with patch.object(generation, 'create_engine') as database:
            with self.assertRaises(ValueError):
                generation.main(['--model', 'modelo', '--model-revision', TEST_REVISION, '--schema', 'pipeline_teste'], model_factory=lambda *a: FakeModel(768))
            bad = FakeModel()
            bad.encode = lambda *a, **k: np.full((1, 384), np.nan)
            with self.assertRaises(ValueError):
                generation.main(['--model', 'modelo', '--model-revision', TEST_REVISION, '--schema', 'pipeline_teste'], model_factory=lambda *a: bad)
            database.assert_not_called()

    def test_consumer_uses_same_encoder(self):
        model = FakeModel()
        samples = pd.Series(['historico a', 'historico b'])
        encoded = create_embeddings(samples, model)
        self.assertEqual(model.inputs[:2], ['HISTORICO A', 'HISTORICO B'])
        self.assertEqual(encoded.shape, (2, 384))

    def test_legacy_metadata_is_read_without_inventing_missing_identity(self):
        connection = Mock()
        connection.execute.return_value.mappings.return_value.first.return_value = {
            "metadata": {
                "model_name": "modelo-legado",
                "framework": "huggingface",
                "dimension": 384,
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        }
        metadata = read_embedding_metadata(connection, "pipeline_teste")
        self.assertEqual(metadata["metadata_status"], "legacy_incomplete")
        self.assertNotIn("model_revision", metadata)
        with self.assertRaisesRegex(RuntimeError, "metadados completos"):
            read_embedding_metadata(
                connection, "pipeline_teste", allow_legacy=False
            )


@unittest.skipUnless(os.getenv('NEMESIS_TEST_POSTGRES') == '1', 'Integração PostgreSQL opcional')
class GenerationPostgresTests(unittest.TestCase):
    def setUp(self):
        load_dotenv(Path(__file__).resolve().parents[1] / '.env')
        self.engine = create_engine(URL.create('postgresql+psycopg2', username=os.getenv('POSTGRES_USER'),
            password=os.getenv('POSTGRES_PASSWORD'), host=os.getenv('POSTGRES_HOST'),
            port=int(os.getenv('POSTGRES_PORT', '5432')), database=os.getenv('POSTGRES_DB')))
        self.schema = 'nemesis_embeddings_test_' + uuid.uuid4().hex[:12]
        self.tmp = tempfile.TemporaryDirectory()
        self.reduced = str(Path(self.tmp.name) / 'reduced.npy')
        np.save(self.reduced, np.arange(15, dtype=np.float32).reshape(5, 3))
        with self.engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{self.schema}"'))
            conn.execute(text(f'CREATE TABLE "{self.schema}".empenhos (id bigint, idempenho text, historico text)'))
            conn.execute(text(f'''CREATE TABLE "{self.schema}".empenho_embeddings (
                idempenho text CONSTRAINT empenho_embeddings_pkey PRIMARY KEY,
                embedding vector(384), embedding_reduced vector(3), embedding_array real[], id_empenho bigint)'''))
            conn.execute(text(f'''CREATE TABLE "{self.schema}".embedding_model_metadata (
                singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                model_name text NOT NULL,
                model_revision text NOT NULL,
                model_artifact_sha256 text,
                framework text NOT NULL CHECK (framework IN ('huggingface', 'mindspore')),
                dimension integer NOT NULL CHECK (dimension = 384),
                normalization_spec jsonb NOT NULL,
                metadata_schema_version integer NOT NULL,
                source text NOT NULL CHECK (source IN ('geracao', 'declaracao_legado')),
                created_at timestamptz NOT NULL DEFAULT now(),
                generated_at timestamptz)'''))
            conn.execute(text(f'''INSERT INTO "{self.schema}".empenhos VALUES
                (1, 'a', 'histórico a'), (2, 'b', NULL), (5, 'c', 'histórico c')'''))

    def tearDown(self):
        with self.engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        self.engine.dispose()
        self.tmp.cleanup()

    def run_generation(self, model='modelo-a', extra=()):
        fake = FakeModel()
        with contextlib.redirect_stdout(io.StringIO()):
            count = generation.main(['--model', model, '--model-revision', TEST_REVISION, '--reduced-embeds', self.reduced, *extra],
                model_factory=lambda *args: fake, db_engine=self.engine, schema=self.schema)
        return count, fake

    def test_small_generation_incremental_and_model_mismatch(self):
        count, model = self.run_generation()
        self.assertEqual(count, 3)
        self.assertIn('', model.inputs)
        with self.engine.connect() as conn:
            meta = conn.execute(text(f'''SELECT model_name, model_revision, framework,
                dimension, normalization_spec, source, generated_at
                FROM "{self.schema}".embedding_model_metadata''')).one()
            self.assertEqual(tuple(meta[:4]), ('modelo-a', TEST_REVISION, 'huggingface', 384))
            self.assertEqual(meta[4], normalization_spec())
            self.assertEqual(meta[5], 'geracao')
            self.assertIsNotNone(meta[6])
            rows = conn.execute(text(f'''SELECT id_empenho, vector_dims(embedding), cardinality(embedding_array),
                embedding_reduced::text FROM "{self.schema}".empenho_embeddings ORDER BY id_empenho''')).all()
            self.assertEqual([r[0] for r in rows], [1, 2, 5])
            self.assertTrue(all(r[1:3] == (384, 384) for r in rows))
            self.assertEqual(rows[-1][3], '[12,13,14]')
        self.assertEqual(self.run_generation()[0], 0)
        with self.assertRaises(RuntimeError): self.run_generation(model='modelo-b')
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f'SELECT count(*) FROM "{self.schema}".empenho_embeddings')).scalar(), 3)

    def test_legacy_requires_matching_explicit_declaration(self):
        with self.engine.begin() as conn:
            conn.execute(text(f'''INSERT INTO "{self.schema}".empenho_embeddings (idempenho, embedding, embedding_array)
                VALUES ('a', :vector, :array)'''), {'vector': '['+','.join(['1']*384)+']', 'array': [1.]*384})
        with self.assertRaises(RuntimeError): self.run_generation()
        with self.assertRaises(RuntimeError):
            self.run_generation(extra=['--existing-model','modelo-b','--existing-model-revision',TEST_REVISION,'--existing-framework','huggingface'])
        with self.engine.connect() as conn:
            self.assertIsNone(conn.execute(text(f'SELECT id_empenho FROM "{self.schema}".empenho_embeddings')).scalar())
            self.assertEqual(conn.execute(text(f'SELECT count(*) FROM "{self.schema}".embedding_model_metadata')).scalar(), 0)
        self.assertEqual(self.run_generation(extra=['--existing-model','modelo-a','--existing-model-revision',TEST_REVISION,'--existing-framework','huggingface'])[0], 2)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f'SELECT source FROM "{self.schema}".embedding_model_metadata')).scalar(), 'declaracao_legado')
            self.assertEqual(conn.execute(text(f'SELECT id_empenho FROM "{self.schema}".empenho_embeddings WHERE idempenho=\'a\'')).scalar(), 1)

    def test_framework_mismatch_even_when_dimension_matches(self):
        with self.engine.begin() as conn:
            ensure_compatible(conn, GLOVE_MODEL, 'mindspore', 384, schema=self.schema,
                              model_revision=TEST_REVISION, normalization_spec=normalization_spec())
        with self.engine.begin() as conn, self.assertRaises(RuntimeError):
            ensure_compatible(conn, GLOVE_MODEL, 'huggingface', 384, schema=self.schema,
                              model_revision=TEST_REVISION, normalization_spec=normalization_spec())

    def test_legacy_invalid_array_blocks_metadata_and_backfill(self):
        with self.engine.begin() as conn:
            conn.execute(text(f'''INSERT INTO "{self.schema}".empenho_embeddings (idempenho, embedding, embedding_array)
                VALUES ('a', :vector, :array)'''), {'vector': '['+','.join(['1']*384)+']', 'array': [1., 2.]})
        with self.assertRaises(RuntimeError):
            self.run_generation(extra=['--existing-model','modelo-a','--existing-model-revision',TEST_REVISION,'--existing-framework','huggingface'])
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f'SELECT count(*) FROM "{self.schema}".embedding_model_metadata')).scalar(), 0)
            self.assertIsNone(conn.execute(text(f'SELECT id_empenho FROM "{self.schema}".empenho_embeddings')).scalar())

    def test_concurrent_generation_is_rejected(self):
        with self.engine.connect() as guard:
            guard.execute(text('SELECT pg_advisory_lock(731902384)'))
            guard.commit()
            try:
                with self.assertRaises(RuntimeError): self.run_generation()
            finally:
                guard.execute(text('SELECT pg_advisory_unlock(731902384)'))
                guard.commit()
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f'SELECT count(*) FROM "{self.schema}".embedding_model_metadata')).scalar(), 0)

    def test_missing_reduced_file_does_not_register_model(self):
        os.unlink(self.reduced)
        with self.assertRaises(OSError): self.run_generation()
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f'SELECT count(*) FROM "{self.schema}".embedding_model_metadata')).scalar(), 0)

    def test_checkpoint_resumes_after_failed_batch(self):
        checkpoint = MemoryCheckpoint()
        failing_model = FakeModel()
        original_encode = failing_model.encode
        calls = 0

        def fail_on_second_data_batch(texts, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise RuntimeError("falha simulada")
            return original_encode(texts, **kwargs)

        failing_model.encode = fail_on_second_data_batch
        with self.assertRaisesRegex(RuntimeError, "falha simulada"):
            generation.main(
                ["--model", "modelo-a", "--model-revision", TEST_REVISION, "--reduced-embeds", self.reduced,
                 "--batch-size", "1"],
                model_factory=lambda *args: failing_model,
                db_engine=self.engine,
                schema=self.schema,
                checkpoint=checkpoint,
            )

        self.assertEqual(checkpoint.status["rows:000000000000:000000000001"], "completed")
        self.assertEqual(checkpoint.status["rows:000000000001:000000000002"], "failed")
        with self.engine.connect() as conn:
            self.assertIsNone(conn.execute(text(
                f'SELECT generated_at FROM "{self.schema}".embedding_model_metadata'
            )).scalar())

        generation.main(
            ["--model", "modelo-a", "--model-revision", TEST_REVISION, "--reduced-embeds", self.reduced,
             "--batch-size", "1"],
            model_factory=lambda *args: FakeModel(),
            db_engine=self.engine,
            schema=self.schema,
            checkpoint=checkpoint,
        )
        self.assertTrue(all(status == "completed" for status in checkpoint.status.values()))
        with self.engine.connect() as conn:
            self.assertEqual(
                conn.execute(text(f'SELECT count(*) FROM "{self.schema}".empenho_embeddings')).scalar(),
                3,
            )
            self.assertIsNotNone(conn.execute(text(
                f'SELECT generated_at FROM "{self.schema}".embedding_model_metadata'
            )).scalar())


if __name__ == '__main__':
    unittest.main()
