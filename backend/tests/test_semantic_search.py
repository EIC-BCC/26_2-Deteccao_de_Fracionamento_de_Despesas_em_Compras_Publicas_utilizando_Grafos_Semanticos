from pathlib import Path
import os
import sys
import unittest
import uuid
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
from sqlalchemy import URL, create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import db_utils
from pipeline.runner import ensure_semantic_search_indexes


class _ConnectionContext:
    def __enter__(self):
        return object()

    def __exit__(self, *_args):
        return False


class SemanticSearchTests(unittest.TestCase):
    def test_partial_element_keeps_municipality_and_escapes_wildcards(self):
        filters, params = db_utils._structured_filters("ENTE A", "", "", " aporte ")
        self.assertEqual(filters, ["e.ente = :ente", "e.elemdespesatce ILIKE :elemdespesa"])
        self.assertEqual(params, {"ente": "ENTE A", "elemdespesa": "%aporte%"})
        self.assertEqual(db_utils._contains_pattern("50%_"), "%50\\%\\_%")

    def setUp(self):
        self.engine = MagicMock()
        self.engine.connect.return_value = _ConnectionContext()

    @staticmethod
    def row(**changes):
        values = {
            "idempenho": "alvo",
            "historico": "COMPRA DE MATERIAL",
            "ente": "ENTE A",
            "unidade": "UNIDADE A",
            "elemdespesatce": "MATERIAL",
            "credor": "CREDOR A",
            "vlr_empenho": 100,
            "dtempenho": pd.Timestamp("2020-01-02"),
            "cosine_distance": 0.1,
        }
        values.update(changes)
        return values

    @patch.object(db_utils, "create_embeddings", return_value=np.array([[0.1, 0.2]]))
    @patch.object(db_utils, "get_engine")
    @patch.object(db_utils.pd, "read_sql")
    def test_structured_filters_are_applied_before_vector_limit(
        self, read_sql, get_engine, _create_embeddings
    ):
        get_engine.return_value = self.engine
        read_sql.return_value = pd.DataFrame([self.row()])

        result = db_utils.search_db(
            object(), None, "compra", "ENTE A", "UNIDADE A", "CREDOR A", "MATERIAL"
        )

        query = " ".join(str(read_sql.call_args.args[0]).split())
        params = read_sql.call_args.kwargs["params"]
        self.assertIn("FROM empenhos e JOIN empenho_embeddings emb", query)
        self.assertIn("WHERE e.ente = :ente", query)
        self.assertIn("e.unidade = :unidade", query)
        self.assertIn("e.credor ILIKE :credor", query)
        self.assertIn("e.elemdespesatce ILIKE :elemdespesa", query)
        self.assertEqual(params["credor"], "%CREDOR A%")
        self.assertEqual(params["elemdespesa"], "%MATERIAL%")
        self.assertLess(query.index("WHERE"), query.index("ORDER BY"))
        self.assertLess(query.index("ORDER BY"), query.index("LIMIT"))
        self.assertIn("ORDER BY (emb.embedding <=> (:query_vec)::vector) + 0.0", query)
        self.assertNotIn("idempenho = ANY", query)
        self.assertEqual(params["candidate_limit"], 200)
        self.assertEqual(params["query_vec"], "[0.1,0.2]")
        self.assertAlmostEqual(result[0]["distance"], 1 / 1.1)

    @patch.object(db_utils, "create_embeddings", return_value=np.array([[0.1, 0.2]]))
    @patch.object(db_utils, "get_engine")
    @patch.object(db_utils.pd, "read_sql")
    def test_empty_filtered_slice_returns_no_semantic_results(
        self, read_sql, get_engine, _create_embeddings
    ):
        get_engine.return_value = self.engine
        read_sql.return_value = pd.DataFrame(columns=list(self.row()))

        result = db_utils.search_db(
            object(), None, "compra", "ENTE SEM RESULTADO", "", "", ""
        )

        self.assertEqual(result, [])
        self.assertEqual(read_sql.call_count, 1)

    @patch.object(db_utils, "create_embeddings")
    @patch.object(db_utils, "get_engine")
    @patch.object(db_utils.pd, "read_sql")
    def test_empty_history_keeps_relational_search(
        self, read_sql, get_engine, create_embeddings
    ):
        get_engine.return_value = self.engine
        relational_row = self.row()
        relational_row.pop("cosine_distance")
        read_sql.return_value = pd.DataFrame([relational_row])

        result = db_utils.search_db(
            object(), None, "", "ENTE A", "UNIDADE A", "", ""
        )

        query = " ".join(str(read_sql.call_args.args[0]).split())
        self.assertNotIn("empenho_embeddings", query)
        self.assertNotIn("LIMIT", query)
        create_embeddings.assert_not_called()
        self.assertIsNone(result[0]["distance"])

    @patch.object(db_utils, "create_embeddings", return_value=np.array([[0.1, 0.2]]))
    @patch.object(db_utils, "get_engine")
    @patch.object(db_utils.pd, "read_sql")
    def test_similarity_threshold_and_order_are_preserved(
        self, read_sql, get_engine, _create_embeddings
    ):
        get_engine.return_value = self.engine
        read_sql.return_value = pd.DataFrame([
            self.row(idempenho="baixo", cosine_distance=0.8),
            self.row(idempenho="segundo", cosine_distance=0.2),
            self.row(idempenho="primeiro", cosine_distance=0.05),
        ])

        result = db_utils.search_db(object(), None, "compra", "", "", "", "")

        self.assertEqual(
            [item["metadata"]["idempenho"] for item in result],
            ["primeiro", "segundo"],
        )

    @patch.object(db_utils, "create_embeddings", return_value=np.array([[0.1, 0.2]]))
    @patch.object(db_utils, "get_engine")
    @patch.object(db_utils.pd, "read_sql")
    def test_unfiltered_search_remains_eligible_for_ann_index(
        self, read_sql, get_engine, _create_embeddings
    ):
        get_engine.return_value = self.engine
        read_sql.return_value = pd.DataFrame([self.row()])

        db_utils.search_db(object(), None, "compra", "", "", "", "")

        query = " ".join(str(read_sql.call_args.args[0]).split())
        self.assertIn("WHERE TRUE", query)
        self.assertIn("ORDER BY emb.embedding <=> (:query_vec)::vector LIMIT", query)
        self.assertNotIn(") + 0.0", query)


@unittest.skipUnless(
    os.getenv("NEMESIS_TEST_POSTGRES") == "1",
    "Integração PostgreSQL opcional",
)
class SemanticSearchPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured_port = os.getenv("POSTGRES_PORT")
        cls.schema = f"pipeline_semantic_{uuid.uuid4().hex[:12]}"
        cls.admin_engine = create_engine(URL.create(
            "postgresql+psycopg2",
            username=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            host=os.getenv("POSTGRES_HOST"),
            port=int(configured_port) if configured_port else 5432,
            database=os.getenv("POSTGRES_DB"),
        ))
        with cls.admin_engine.begin() as connection:
            vector_available = connection.execute(text(
                "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')"
            )).scalar_one()
            if not vector_available:
                raise unittest.SkipTest("extensão pgvector ausente")
            connection.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
            connection.execute(text(f"""
                CREATE TABLE "{cls.schema}".empenhos (
                    id bigserial PRIMARY KEY,
                    idempenho text UNIQUE NOT NULL,
                    historico text,
                    ente text,
                    unidade text,
                    elemdespesatce text,
                    credor text,
                    vlr_empenho numeric,
                    dtempenho date
                )
            """))
            connection.execute(text(f"""
                CREATE TABLE "{cls.schema}".empenho_embeddings (
                    idempenho text PRIMARY KEY,
                    embedding public.vector(2),
                    id_empenho bigint
                )
            """))

            outsiders = [{
                "idempenho": f"fora-{index:03d}",
                "historico": "FORA DO RECORTE",
                "ente": "OUTRO ENTE",
                "embedding": f"[1,{index / 1000000}]",
            } for index in range(1, 202)]
            rows = outsiders + [{
                "idempenho": "alvo-filtrado",
                "historico": "ALVO DO RECORTE",
                "ente": "ENTE ALVO",
                "embedding": "[0.8,0.6]",
            }]
            connection.execute(text(f"""
                INSERT INTO "{cls.schema}".empenhos (
                    idempenho, historico, ente, unidade, elemdespesatce,
                    credor, vlr_empenho, dtempenho
                ) VALUES (
                    :idempenho, :historico, :ente, 'UNIDADE', 'ELEMENTO',
                    'CREDOR', 100, DATE '2020-01-01'
                )
            """), rows)
            connection.execute(text(f"""
                INSERT INTO "{cls.schema}".empenho_embeddings (idempenho, embedding)
                VALUES (:idempenho, CAST(:embedding AS public.vector))
            """), rows)

        ensure_semantic_search_indexes(cls.admin_engine, cls.schema)
        cls.search_engine = create_engine(
            cls.admin_engine.url,
            connect_args={"options": f"-csearch_path={cls.schema},public"},
        )

    @classmethod
    def tearDownClass(cls):
        cls.search_engine.dispose()
        with cls.admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
        cls.admin_engine.dispose()

    @patch.object(db_utils, "create_embeddings", return_value=np.array([[1.0, 0.0]]))
    def test_relevant_row_is_selected_inside_filtered_universe(self, _create_embeddings):
        with patch.object(db_utils, "get_engine", return_value=self.search_engine):
            result = db_utils.search_db(
                object(), None, "alvo", "ENTE ALVO", "", "", ""
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["metadata"]["idempenho"], "alvo-filtrado")

    def test_pipeline_creates_vector_and_identity_indexes(self):
        with self.admin_engine.connect() as connection:
            indexes = set(connection.execute(text("""
                SELECT indexname
                FROM pg_indexes
                WHERE schemaname = :schema
            """), {"schema": self.schema}).scalars())

        self.assertIn("idx_empenho_embeddings_cosine", indexes)
        self.assertIn("idx_empenho_embeddings_id_empenho_uk", indexes)

    def test_partial_element_is_combined_with_municipality(self):
        with self.search_engine.begin() as connection:
            connection.execute(text("""
                UPDATE empenhos
                SET elemdespesatce = 'APORTE PARA COBERTURA PREVIDENCIÁRIA'
                WHERE idempenho = 'alvo-filtrado'
            """))
        with patch.object(db_utils, "get_engine", return_value=self.search_engine):
            result = db_utils.search_db(None, None, "", "ENTE ALVO", "", "", "aporte")
            other_city = db_utils.search_db(None, None, "", "OUTRO ENTE", "", "", "aporte")
        self.assertEqual([item["metadata"]["idempenho"] for item in result], ["alvo-filtrado"])
        self.assertEqual(other_city, [])


if __name__ == "__main__":
    unittest.main()
