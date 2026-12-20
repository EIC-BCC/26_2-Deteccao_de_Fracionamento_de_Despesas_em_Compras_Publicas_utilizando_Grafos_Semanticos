from datetime import date, datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.sobrepreco import _overprice_geography_payload


class SobreprecoGeograficoApiTests(unittest.TestCase):
    def test_payload_preserves_denominators_and_no_damage_semantics(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        summary_result = MagicMock()
        summary_result.mappings.return_value.all.return_value = [{
            "ano": 2020, "codigo_ibge": "3303302", "nome_municipio": "Niterói",
            "pivos_elegiveis": 100, "pivos_com_referencia": 90,
            "pivos_amostra_suficiente": 80, "sinalizacoes": 4,
            "valor_sinalizado": 5000, "percentual_sinalizado": 5.0,
            "data_referencia": date(2020, 12, 31),
            "metodo_versao": "semantic-intermunicipal-iqr-v1",
            "max_distance": 0.3, "reference_limit": 200, "min_sample": 20,
            "min_distinct_values": 4, "iqr_multiplier": 1.5,
            "processado_em": datetime(2021, 1, 1, tzinfo=timezone.utc),
        }]
        snapshot_result = MagicMock()
        snapshot_result.mappings.return_value.first.return_value = {
            "indicador": "sobrepreco", "ano": 2020,
            "periodo_inicio": date(2020, 1, 1), "periodo_fim": date(2020, 12, 31),
            "data_referencia": date(2020, 12, 31),
            "processado_em": datetime(2021, 1, 1, tzinfo=timezone.utc),
            "max_defasagem_dias": 90, "politica_versao": "geografia-frescor-v1",
            "registros_fonte": 100, "source_sha256": "a" * 64,
        }
        connection.execute.side_effect = [summary_result, snapshot_result]
        generation = {
            "run_id": "run", "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "activated_at": datetime(2021, 1, 2, tzinfo=timezone.utc),
        }
        with (
            patch("routes.sobrepreco.get_engine", return_value=engine),
            patch("routes.sobrepreco.require_active_generation", return_value=generation),
        ):
            payload = _overprice_geography_payload(2020, "percentual_sinalizado")

        self.assertEqual(len(payload["municipios"]), 92)
        niteroi = next(item for item in payload["municipios"] if item["codigo_ibge"] == "3303302")
        self.assertEqual(niteroi["valor_metrica"], 5.0)
        self.assertEqual(niteroi["numerador_metrica"], 4)
        self.assertEqual(niteroi["denominador_metrica"], 80)
        self.assertIn("não representa dano", payload["avisos"][0])


if __name__ == "__main__":
    unittest.main()
