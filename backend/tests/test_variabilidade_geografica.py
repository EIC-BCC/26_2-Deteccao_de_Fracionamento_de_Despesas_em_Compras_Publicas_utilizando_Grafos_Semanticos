from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from geografia.variabilidade import consolidate_variability_geography


class VariabilidadeGeograficaTests(unittest.TestCase):
    def test_consolidates_groups_weighted_by_pairs_and_coverage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            geojson = root / "municipios.geojson"
            aliases = root / "aliases.json"
            geojson.write_text(json.dumps({
                "features": [
                    {"properties": {
                        "codigo_ibge": "3303302", "nome": "Niterói",
                        "uf": "RJ", "area_km2": 100,
                    }}
                ]
            }), encoding="utf-8")
            aliases.write_text('{"aliases": {}}', encoding="utf-8")

            engine = MagicMock()
            read_connection = engine.connect.return_value.__enter__.return_value
            group_result = MagicMock()
            group_result.mappings.return_value.all.return_value = [
                {
                    "ente": "NITEROI", "cnpjraiz": "11111111",
                    "n_empenhos": 3, "pares": 3, "variabilidade": 0.2,
                    "data_media": date(2020, 5, 1),
                    "data_referencia": date(2020, 5, 3), "valor_total": 30,
                },
                {
                    "ente": "NITEROI", "cnpjraiz": "22222222",
                    "n_empenhos": 4, "pares": 6, "variabilidade": 0.5,
                    "data_media": date(2020, 6, 1),
                    "data_referencia": date(2020, 6, 4), "valor_total": 40,
                },
            ]
            coverage_result = MagicMock()
            coverage_result.mappings.return_value.all.return_value = [{
                "ente": "NITEROI", "total_empenhos": 10,
                "total_com_embedding": 9,
                "data_referencia": date(2020, 12, 31),
            }]
            read_connection.execute.side_effect = [group_result, coverage_result]
            write_connection = engine.begin.return_value.__enter__.return_value

            report = consolidate_variability_geography(
                engine,
                schema="pipeline_20260927t143500z_a81f6c2d",
                year=2020,
                geojson_path=geojson,
                aliases_path=aliases,
                min_n=2,
                max_n=50,
            )

        self.assertEqual(report["municipios"], 1)
        self.assertEqual(report["grupos"], 2)
        insert_summary = write_connection.execute.call_args_list[-1]
        summary_rows = insert_summary.args[1]
        self.assertEqual(summary_rows[0]["pares_analisados"], 9)
        self.assertAlmostEqual(summary_rows[0]["variabilidade_media"], 0.4)
        self.assertEqual(summary_rows[0]["cobertura_embeddings"], 90.0)
        self.assertEqual(summary_rows[0]["data_referencia"], date(2020, 12, 31))

    def test_rejects_invalid_group_limits(self):
        with self.assertRaisesRegex(ValueError, "limites"):
            consolidate_variability_geography(
                MagicMock(),
                schema="pipeline_20260927t143500z_a81f6c2d",
                year=2020,
                geojson_path=Path("missing"),
                aliases_path=Path("missing"),
                min_n=10,
                max_n=5,
            )


if __name__ == "__main__":
    unittest.main()
