from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.validation import evaluate_validation


def database(**overrides):
    values = {
        "empenhos": 3,
        "embeddings": 3,
        "missing_embeddings": 0,
        "invalid_embeddings": 0,
        "orphan_embeddings": 0,
        "invalid_distances": 0,
        "credores_catalogo": 2,
        "credores_esperados": 2,
        "elementos_catalogo": 4,
        "elementos_esperados": 4,
        "autocomplete_invalidos": 0,
        "embedding_model_metadata": [{
            "model_name": "model",
            "model_revision": "rev-a",
            "model_artifact_sha256": None,
            "framework": "huggingface",
            "dimension": 384,
            "normalization_spec": {"version": 1, "text": {"case": "upper"}},
            "metadata_schema_version": 1,
            "source": "geracao",
            "generated_at": "2026-09-28T12:00:00+00:00",
        }],
        "distance_group_keys": ["group-a"],
        "cluster_rows_by_year": {"2020": 2},
        "indicator_snapshots": [
            {
                "indicador": indicador,
                "ano": 2020,
                "periodo_inicio": "2020-01-01",
                "periodo_fim": "2020-12-31",
                "data_referencia": "2020-12-30",
                "max_defasagem_dias": 90,
                "politica_versao": "geografia-frescor-v1",
                "registros_fonte": 3,
                "metadata": {"modo_fonte": "recorte_historico"},
            }
            for indicador in ("fracionamento", "variabilidade", "sobrepreco")
        ],
        "variability_by_year": {
            "2020": {"municipios": 1, "grupos": 1, "pares": 3}
        },
        "variability_group_rows_by_year": {"2020": 1},
        "overprice_by_year": {
            "2020": {
                "municipios": 1, "pivos_elegiveis": 3,
                "pivos_suficientes": 2, "sinalizacoes": 1,
                "valor_sinalizado": 100.0,
            }
        },
        "overprice_details_by_year": {
            "2020": {"sinalizacoes": 1, "valor_sinalizado": 100.0}
        },
    }
    values.update(overrides)
    return values


class ValidationEvaluationTests(unittest.TestCase):
    def test_consistent_generation_is_approved(self):
        report = evaluate_validation(
            run_id="run",
            years=[2020],
            database=database(),
            work_units=[
                {
                    "step_name": "load_empenhos", "unit_key": "rows:0:3",
                    "status": "completed", "output_count": 3,
                },
                {
                    "step_name": "generate_embeddings", "unit_key": "rows:0:3",
                    "status": "completed", "output_count": 3,
                },
                {"step_name": "generate_distances", "unit_key": "group-a", "status": "completed"},
                {"step_name": "generate_fraud_groups", "unit_key": "2020", "status": "completed"},
                {"step_name": "generate_variability_geography", "unit_key": "2020", "status": "completed"},
                {"step_name": "generate_overprice_geography", "unit_key": "2020", "status": "completed"},
            ],
            artifact_inspections={"2020": {"rows": 2, "errors": []}},
            expected_model="model",
            expected_framework="huggingface",
            expected_model_revision="rev-a",
            expected_normalization={"version": 1, "text": {"case": "upper"}},
            expected_metadata_schema_version=1,
            expected_freshness_days=90,
            expected_freshness_policy="geografia-frescor-v1",
            expected_source_mode="recorte_historico",
        )

        self.assertTrue(report["valid"])
        self.assertEqual(report["errors"], [])

    def test_divergences_are_all_reported(self):
        report = evaluate_validation(
            run_id="run",
            years=[2020],
            database=database(
                missing_embeddings=1,
                invalid_distances=2,
                credores_catalogo=1,
                credores_esperados=2,
                cluster_rows_by_year={"2020": 4},
                indicator_snapshots=[],
            ),
            work_units=[],
            artifact_inspections={
                "2020": {"rows": 3, "errors": ["checksum divergente"]}
            },
            expected_model="outro-modelo",
            expected_framework="huggingface",
        )

        self.assertFalse(report["valid"])
        combined = " | ".join(report["errors"])
        self.assertIn("sem embedding", combined)
        self.assertIn("distâncias inválidas", combined)
        self.assertIn("sem checkpoint", combined)
        self.assertIn("anos sem grupos", combined)
        self.assertIn("checksum divergente", combined)
        self.assertIn("PostgreSQL possui 4", combined)
        self.assertIn("modelo de embeddings diverge", combined)
        self.assertIn("snapshot temporal", combined)


if __name__ == "__main__":
    unittest.main()
