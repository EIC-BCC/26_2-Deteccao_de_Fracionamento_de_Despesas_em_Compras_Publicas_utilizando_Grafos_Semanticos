from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from geografia.benchmark_sobrepreco import (
    _plan_summary,
    benchmark_overprice_geography,
)
from pipeline.__main__ import benchmark_overprice_run


class BenchmarkSobreprecoTests(unittest.TestCase):
    def _catalog(self, directory: Path) -> tuple[Path, Path]:
        geojson = directory / "municipios.geojson"
        aliases = directory / "aliases.json"
        geojson.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "codigo_ibge": "3303302",
                    "nome": "Niterói",
                    "uf": "RJ",
                },
                "geometry": None,
            }],
        }), encoding="utf-8")
        aliases.write_text(
            json.dumps({"aliases": {"NITEROI": "3303302"}}),
            encoding="utf-8",
        )
        return geojson, aliases

    def test_benchmark_measures_results_without_writing_consolidates(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execution_options.return_value = connection
        query_result = MagicMock()
        query_result.mappings.return_value = [
            {
                "idempenho": "A", "ente": "NITEROI", "idunid": 1,
                "unidade": "PREFEITURA", "elemdespesatce": "339030",
                "credor": "FORNECEDOR", "historico": "ITEM",
                "dtempenho": date(2020, 6, 1), "valor": 100.0,
                "n_referencias": 20, "n_valores_distintos": 10,
                "q1": 10.0, "mediana": 20.0, "q3": 30.0,
                "distancia_min": 0.1, "distancia_max": 0.3,
            },
            {
                "idempenho": "B", "ente": "DESCONHECIDO", "idunid": 2,
                "unidade": "OUTRA", "elemdespesatce": "339030",
                "credor": "OUTRO", "historico": "ITEM",
                "dtempenho": date(2020, 6, 2), "valor": 25.0,
                "n_referencias": 0, "n_valores_distintos": 0,
                "q1": None, "mediana": None, "q3": None,
                "distancia_min": None, "distancia_max": None,
            },
        ]
        connection.execute.side_effect = [MagicMock(), query_result]
        metadata = {
            "version": "PostgreSQL test",
            "settings": {},
            "indexes": [],
            "relation_sizes_bytes": {},
        }

        with tempfile.TemporaryDirectory() as temporary:
            geojson, aliases = self._catalog(Path(temporary))
            with patch(
                "geografia.benchmark_sobrepreco._database_metadata",
                return_value=metadata,
            ):
                report = benchmark_overprice_geography(
                    engine,
                    schema="pipeline_20260927t143500z_a81f6c2d",
                    year=2020,
                    geojson_path=geojson,
                    aliases_path=aliases,
                )

        self.assertTrue(report["somente_leitura"])
        self.assertEqual(report["resultado"]["pivos_retornados"], 2)
        self.assertEqual(report["resultado"]["pivos_mapeados"], 1)
        self.assertEqual(report["resultado"]["pivos_elegiveis"], 1)
        self.assertEqual(report["resultado"]["pivos_com_referencia"], 1)
        self.assertEqual(report["resultado"]["pivos_amostra_suficiente"], 1)
        self.assertEqual(report["resultado"]["sinalizacoes"], 1)
        self.assertEqual(report["referencias_por_pivo"]["p50"], 0)
        self.assertEqual(report["referencias_por_pivo"]["p95"], 20)
        self.assertGreaterEqual(report["desempenho"]["pivos_por_segundo"], 0)
        engine.begin.assert_not_called()

    def test_plan_summary_reports_buffers_and_indexes(self):
        report = _plan_summary([{
            "Planning Time": 2.5,
            "Execution Time": 11.0,
            "Plan": {
                "Node Type": "Sort",
                "Plan Rows": 10,
                "Actual Rows": 8,
                "Actual Loops": 1,
                "Shared Hit Blocks": 12,
                "Temp Written Blocks": 3,
                "Plans": [{
                    "Node Type": "Index Scan",
                    "Index Name": "idx_empenho_embeddings_cosine",
                }],
            },
        }])

        self.assertEqual(report["execution_time_ms"], 11.0)
        self.assertEqual(report["buffers"]["shared_hit_blocks"], 12)
        self.assertEqual(report["buffers"]["temp_written_blocks"], 3)
        self.assertEqual(
            report["indexes_used"], ["idx_empenho_embeddings_cosine"]
        )


class BenchmarkSobreprecoCommandTests(unittest.TestCase):
    @patch("pipeline.__main__.repository_state", return_value=("revision", False))
    @patch("pipeline.__main__.PipelineRegistry")
    @patch("pipeline.__main__.create_registry_engine")
    @patch("geografia.benchmark_sobrepreco.benchmark_overprice_geography")
    def test_command_writes_report_under_run_directory(
        self, benchmark, create_engine, registry_class, _repository_state
    ):
        benchmark.return_value = {
            "resultado": {"pivos_retornados": 25},
            "desempenho": {"consulta_e_analise_segundos": 5.0},
        }
        engine = create_engine.return_value
        registry = registry_class.return_value
        registry.get_run.return_value = {
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "source_sha256": "a" * 64,
            "code_revision": "original",
            "parameters": {"years": [2020]},
            "steps": [{
                "step_name": "generate_embeddings",
                "status": "completed",
            }],
        }

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = benchmark_overprice_run(
                "run-id",
                root,
                years=[2020],
                output=None,
                explain_analyze=False,
            )
            destination = (
                root / "run-id" / "benchmarks" / "sobrepreco_2020.json"
            )
            stored = json.loads(destination.read_text(encoding="utf-8"))

        self.assertEqual(payload["resumo"]["pivos_retornados"], 25)
        self.assertEqual(stored["benchmark_code_revision"], "revision")
        benchmark.assert_called_once()
        engine.dispose.assert_called_once()

    @patch("pipeline.__main__.PipelineRegistry")
    @patch("pipeline.__main__.create_registry_engine")
    def test_command_rejects_year_outside_manifest(
        self, create_engine, registry_class
    ):
        registry_class.return_value.get_run.return_value = {
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "parameters": {"years": [2020]},
            "steps": [{
                "step_name": "generate_embeddings",
                "status": "completed",
            }],
        }
        with self.assertRaisesRegex(ValueError, "fora do manifesto"):
            benchmark_overprice_run(
                "run-id",
                Path("runs"),
                years=[2021],
                output=None,
                explain_analyze=False,
            )
        create_engine.return_value.dispose.assert_called_once()


if __name__ == "__main__":
    unittest.main()
