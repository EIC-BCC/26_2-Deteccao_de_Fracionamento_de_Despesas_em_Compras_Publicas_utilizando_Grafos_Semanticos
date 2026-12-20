from datetime import date, datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.variabilidade_semantica import _variability_geography_payload


class VariabilidadeGeograficaApiTests(unittest.TestCase):
    def test_payload_includes_all_municipalities_metric_and_snapshot(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        summary_result = MagicMock()
        summary_result.mappings.return_value.all.return_value = [{
            "ano": 2020,
            "codigo_ibge": "3303302",
            "nome_municipio": "Niterói",
            "grupos_analisados": 2,
            "empenhos_analisados": 7,
            "pares_analisados": 9,
            "variabilidade_media": 0.4,
            "total_empenhos": 10,
            "total_com_embedding": 9,
            "cobertura_embeddings": 90.0,
            "data_referencia": date(2020, 12, 31),
            "metodo_versao": "pairwise-municipal-weighted-v1",
            "min_n": 5,
            "max_n": 50,
            "processado_em": datetime(2021, 1, 1, tzinfo=timezone.utc),
        }]
        snapshot_result = MagicMock()
        snapshot_result.mappings.return_value.first.return_value = {
            "indicador": "variabilidade",
            "ano": 2020,
            "periodo_inicio": date(2020, 1, 1),
            "periodo_fim": date(2020, 12, 31),
            "data_referencia": date(2020, 12, 31),
            "processado_em": datetime(2021, 1, 1, tzinfo=timezone.utc),
            "max_defasagem_dias": 90,
            "politica_versao": "geografia-frescor-v1",
            "registros_fonte": 10,
            "source_sha256": "a" * 64,
        }
        connection.execute.side_effect = [summary_result, snapshot_result]
        generation = {
            "run_id": "run",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "activated_at": datetime(2021, 1, 2, tzinfo=timezone.utc),
        }

        with (
            patch("routes.variabilidade_semantica.get_engine", return_value=engine),
            patch("routes.variabilidade_semantica.require_active_generation", return_value=generation),
        ):
            payload = _variability_geography_payload(2020, "variabilidade_media")

        self.assertEqual(payload["indicador"], "variabilidade")
        self.assertEqual(len(payload["municipios"]), 92)
        niteroi = next(item for item in payload["municipios"] if item["codigo_ibge"] == "3303302")
        self.assertEqual(niteroi["valor_metrica"], 0.4)
        self.assertEqual(niteroi["numerador_metrica"], 9)
        self.assertEqual(niteroi["denominador_metrica"], 7)
        self.assertEqual(payload["snapshot"]["run_id"], "run")


if __name__ == "__main__":
    unittest.main()
