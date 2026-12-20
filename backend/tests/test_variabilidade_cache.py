from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.variabilidade_semantica import (
    VARIABILITY_ALGORITHM_VERSION,
    _embedding_model_fingerprint,
    get_variabilidade_semantica,
)


def result_with_first(value):
    result = MagicMock()
    result.mappings.return_value.first.return_value = value
    return result


def result_with_scalar(value):
    result = MagicMock()
    result.scalar_one.return_value = value
    return result


class VariabilidadeCacheTests(unittest.TestCase):
    def setUp(self):
        self.engine = MagicMock()
        self.connection = self.engine.connect.return_value.__enter__.return_value
        self.write_connection = self.engine.begin.return_value.__enter__.return_value
        self.generation = {
            "run_id": "run-new",
            "staging_schema": "pipeline_20260928t120000z_abcdef12",
            "activated_at": None,
        }
        self.aggregate = {
            "n_empenhos": 3,
            "mean_date": date(2020, 1, 2),
            "total_value": 600,
        }
        self.model = {
            "model_name": "sentence-transformers/model",
            "model_revision": "rev-a",
            "model_artifact_sha256": None,
            "framework": "huggingface",
            "dimension": 384,
            "normalization_spec": {"version": 1, "text": {"case": "upper"}},
            "metadata_schema_version": 1,
        }

    def call_endpoint(self):
        return get_variabilidade_semantica(
            group_by="ente",
            min_n=2,
            max_n=50,
            limit=200,
            offset=0,
            group_key="ENTE A",
            cnpjraiz="12345678",
        )

    def test_model_fingerprint_is_stable_and_changes_with_identity(self):
        first = _embedding_model_fingerprint(self.model)
        reordered = _embedding_model_fingerprint({
            "dimension": 384,
            "model_name": "sentence-transformers/model",
            "framework": "huggingface",
            "model_revision": "rev-a",
            "model_artifact_sha256": None,
            "normalization_spec": {"text": {"case": "upper"}, "version": 1},
            "metadata_schema_version": 1,
        })
        changed = _embedding_model_fingerprint({**self.model, "model_name": "outro"})
        changed_revision = _embedding_model_fingerprint({**self.model, "model_revision": "rev-b"})
        changed_normalization = _embedding_model_fingerprint({
            **self.model,
            "normalization_spec": {"version": 1, "text": {"case": "none"}},
        })

        self.assertEqual(first, reordered)
        self.assertNotEqual(first, changed)
        self.assertNotEqual(first, changed_revision)
        self.assertNotEqual(first, changed_normalization)
        self.assertEqual(len(first), 64)

    def test_exact_fingerprint_hit_reuses_semantic_value_and_refreshes_usage(self):
        cache = {
            "group_by": "ente",
            "group_key": "ENTE A",
            "cnpjraiz": "12345678",
            "mode": "pairwise",
            "n_empenhos": 3,
            "semantic_variability": 0.25,
        }
        self.connection.execute.side_effect = [
            result_with_first(self.aggregate),
            result_with_scalar("a" * 64),
            result_with_first(self.model),
            result_with_first(cache),
        ]

        with (
            patch("routes.variabilidade_semantica.get_engine", return_value=self.engine),
            patch(
                "routes.variabilidade_semantica.require_active_generation",
                return_value=self.generation,
            ),
            patch("routes.variabilidade_semantica.pd.read_sql") as read_sql,
        ):
            response = self.call_endpoint()

        read_sql.assert_not_called()
        payload = json.loads(response.body)
        self.assertEqual(payload[0]["semantic_variability"], 0.25)
        self.assertEqual(payload[0]["total_value"], 600)
        lookup_call = self.connection.execute.call_args_list[3]
        self.assertNotIn("source_run_id", str(lookup_call.args[0]))
        self.assertNotIn("source_run_id", lookup_call.args[1])
        update_sql = str(self.write_connection.execute.call_args.args[0])
        self.assertIn("nemesis_cache.variabilidade_semantica", update_sql)
        self.assertIn("last_used_at", update_sql)

    def test_cache_miss_calculates_and_persists_content_addressed_entry(self):
        self.connection.execute.side_effect = [
            result_with_first(self.aggregate),
            result_with_scalar("a" * 64),
            result_with_first(self.model),
            result_with_first(None),
        ]
        calculated = pd.DataFrame([{
            "group_key": "ENTE A",
            "cnpjraiz": "12345678",
            "n_empenhos": 3,
            "semantic_variability": 0.5,
            "mean_date": date(2020, 1, 2),
            "total_value": 600,
        }])

        with (
            patch("routes.variabilidade_semantica.get_engine", return_value=self.engine),
            patch(
                "routes.variabilidade_semantica.require_active_generation",
                return_value=self.generation,
            ),
            patch("routes.variabilidade_semantica.pd.read_sql", return_value=calculated),
        ):
            response = self.call_endpoint()

        self.assertEqual(json.loads(response.body)[0]["semantic_variability"], 0.5)
        insert_sql = str(self.write_connection.execute.call_args.args[0])
        parameters = self.write_connection.execute.call_args.args[1]
        self.assertIn("nemesis_cache.variabilidade_semantica", insert_sql)
        self.assertEqual(parameters["input_fingerprint"], "a" * 64)
        self.assertEqual(parameters["embedding_model_name"], self.model["model_name"])
        self.assertEqual(parameters["embedding_framework"], "huggingface")
        self.assertEqual(parameters["embedding_dimension"], 384)
        self.assertEqual(parameters["algorithm_version"], VARIABILITY_ALGORITHM_VERSION)
        self.assertEqual(parameters["source_run_id"], "run-new")

    def test_input_fingerprint_covers_fields_that_invalidate_the_cache(self):
        cache = {
            "group_by": "ente",
            "group_key": "ENTE A",
            "cnpjraiz": "12345678",
            "mode": "pairwise",
            "n_empenhos": 3,
            "semantic_variability": 0.25,
        }
        self.connection.execute.side_effect = [
            result_with_first(self.aggregate),
            result_with_scalar("a" * 64),
            result_with_first(self.model),
            result_with_first(cache),
        ]

        with (
            patch("routes.variabilidade_semantica.get_engine", return_value=self.engine),
            patch(
                "routes.variabilidade_semantica.require_active_generation",
                return_value=self.generation,
            ),
        ):
            self.call_endpoint()

        aggregate_sql = str(self.connection.execute.call_args_list[0].args[0])
        self.assertNotIn("digest", aggregate_sql)
        fingerprint_sql = str(self.connection.execute.call_args_list[1].args[0])
        fields = (
            "e.idempenho",
            "e.historico",
            "e.vlr_empenhado",
            "e.dtempenho",
            "emb.embedding",
        )
        for field in fields:
            self.assertIn(field, fingerprint_sql)


if __name__ == "__main__":
    unittest.main()
