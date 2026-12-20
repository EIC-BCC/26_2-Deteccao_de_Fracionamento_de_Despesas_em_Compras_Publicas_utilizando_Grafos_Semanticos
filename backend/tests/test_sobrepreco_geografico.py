from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from geografia.sobrepreco import consolidate_overprice_geography


class SobreprecoGeograficoTests(unittest.TestCase):
    def _catalog(self, directory: Path) -> tuple[Path, Path]:
        geojson = directory / "municipios.geojson"
        aliases = directory / "aliases.json"
        geojson.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"codigo_ibge": "3303302", "nome": "Niterói", "uf": "RJ"},
                "geometry": None,
            }],
        }), encoding="utf-8")
        aliases.write_text(json.dumps({"aliases": {"NITEROI": "3303302"}}), encoding="utf-8")
        return geojson, aliases

    def test_persists_only_signals_and_reconciled_municipal_summary(self):
        engine = MagicMock()
        read_connection = engine.connect.return_value.__enter__.return_value
        read_connection.execution_options.return_value = read_connection
        result = MagicMock()
        result.mappings.return_value = [
            {
                "idempenho": "A", "ente": "NITEROI", "idunid": 1,
                "unidade": "PREFEITURA", "elemdespesatce": "339030",
                "credor": "FORNECEDOR", "historico": "ITEM", "dtempenho": date(2020, 6, 1),
                "valor": 100.0, "n_referencias": 20, "n_valores_distintos": 10,
                "q1": 10.0, "mediana": 20.0, "q3": 30.0,
                "distancia_min": 0.1, "distancia_max": 0.3,
            },
            {
                "idempenho": "B", "ente": "NITEROI", "idunid": 1,
                "unidade": "PREFEITURA", "elemdespesatce": "339030",
                "credor": "OUTRO", "historico": "ITEM", "dtempenho": date(2020, 6, 2),
                "valor": 25.0, "n_referencias": 3, "n_valores_distintos": 3,
                "q1": 10.0, "mediana": 15.0, "q3": 20.0,
                "distancia_min": 0.1, "distancia_max": 0.2,
            },
        ]
        read_connection.execute.return_value = result
        write_connection = engine.begin.return_value.__enter__.return_value

        with tempfile.TemporaryDirectory() as temporary:
            geojson, aliases = self._catalog(Path(temporary))
            report = consolidate_overprice_geography(
                engine,
                schema="pipeline_20260927t143500z_a81f6c2d",
                year=2020,
                geojson_path=geojson,
                aliases_path=aliases,
            )

        self.assertEqual(report["pivos_elegiveis"], 2)
        self.assertEqual(report["pivos_amostra_suficiente"], 1)
        self.assertEqual(report["sinalizacoes"], 1)
        summary_rows = write_connection.execute.call_args_list[-2].args[1]
        detail_rows = write_connection.execute.call_args_list[-1].args[1]
        self.assertEqual(summary_rows[0]["sinalizacoes"], 1)
        self.assertEqual(summary_rows[0]["percentual_sinalizado"], 100.0)
        self.assertEqual(detail_rows[0]["limiar_iqr"], 60.0)
        self.assertEqual(detail_rows[0]["excesso_sobre_limiar"], 40.0)

    def test_rejects_reference_limit_below_minimum_sample(self):
        with self.assertRaisesRegex(ValueError, "limite de referências"):
            consolidate_overprice_geography(
                MagicMock(),
                schema="pipeline_20260927t143500z_a81f6c2d",
                year=2020,
                geojson_path=Path("missing"),
                aliases_path=Path("missing"),
                reference_limit=10,
                min_sample=20,
            )


if __name__ == "__main__":
    unittest.main()
