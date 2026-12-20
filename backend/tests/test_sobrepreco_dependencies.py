import importlib.util
import unittest
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

class FakeRouter:
    def get(self, _path):
        return lambda function: function


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


fastapi = ModuleType("fastapi")
fastapi.APIRouter = FakeRouter
fastapi.HTTPException = FakeHTTPException
fastapi.Request = object
fastapi.Query = lambda default=None, **_kwargs: default
fastapi_encoders = ModuleType("fastapi.encoders")
fastapi_encoders.jsonable_encoder = lambda value: value
fastapi_responses = ModuleType("fastapi.responses")
fastapi_responses.FileResponse = MagicMock

dotenv = ModuleType("dotenv")
dotenv.load_dotenv = lambda: None

openai = ModuleType("openai")
openai.OpenAI = MagicMock

module_path = Path(__file__).resolve().parents[1] / "routes" / "sobrepreco.py"
module_spec = importlib.util.spec_from_file_location(
    "sobrepreco_dependencies_under_test",
    module_path,
)
sobrepreco = importlib.util.module_from_spec(module_spec)
with patch.dict(
    sys.modules,
    {
        "dotenv": dotenv,
        "fastapi": fastapi,
        "fastapi.encoders": fastapi_encoders,
        "fastapi.responses": fastapi_responses,
        "openai": openai,
    },
):
    module_spec.loader.exec_module(sobrepreco)


class SobreprecoDependencyTests(unittest.TestCase):
    def test_route_does_not_create_duplicated_resources(self):
        self.assertFalse(hasattr(sobrepreco, "db_engine"))
        self.assertFalse(hasattr(sobrepreco, "load_model_tokenizer"))
        self.assertFalse(hasattr(sobrepreco, "create_engine"))

    def test_business_function_uses_injected_model_and_engine(self):
        model = MagicMock()
        model.encode.return_value = np.array([[0.1, 0.2]], dtype="float32")
        engine = object()
        data = pd.DataFrame(
            [
                {
                    "idempenho": 1,
                    "ano": 2020,
                    "ente": "Município",
                    "historico": "ITEM",
                    "vlr_empenhado": 100.0,
                    "elemdespesatce": "Material",
                    "dtempenho": "2020-01-01",
                    "distancia": 0.2,
                }
            ]
        )

        with patch.object(sobrepreco.pd, "read_sql", return_value=data) as read_sql:
            resumo, registros = sobrepreco.sinalizar_sobrepreco(
                2020,
                "item",
                model=model,
                engine=engine,
            )

        model.encode.assert_called_once_with(["ITEM"])
        self.assertIs(read_sql.call_args.args[1], engine)
        self.assertEqual(resumo["n_resultados"], 1)
        self.assertFalse(resumo["sinalizacao_habilitada"])
        self.assertAlmostEqual(registros[0]["similaridade"], 0.8)

    def test_small_sample_keeps_descriptive_statistics_without_signaling(self):
        registros = [
            {"vlr_empenhado": valor}
            for valor in [100.0, 120.0, 140.0, 160.0, 1000.0]
        ]

        resumo = sobrepreco.montar_resumo(2020, "item", registros)

        self.assertEqual(resumo["status_amostra"], "amostra_insuficiente")
        self.assertFalse(resumo["amostra_suficiente"])
        self.assertFalse(resumo["sinalizacao_habilitada"])
        self.assertIsNone(resumo["limiar_iqr"])
        self.assertIsNotNone(resumo["limiar_iqr_exploratorio"])
        self.assertIsNotNone(resumo["q1"])
        self.assertIsNotNone(resumo["q3"])

    def test_minimum_sample_enables_iqr_signaling(self):
        registros = [
            {"vlr_empenhado": float(valor)} for valor in range(100, 2100, 100)
        ]

        resumo = sobrepreco.montar_resumo(2020, "item", registros)

        self.assertEqual(resumo["n_valores_validos"], 20)
        self.assertEqual(resumo["status_amostra"], "amostra_suficiente")
        self.assertTrue(resumo["amostra_suficiente"])
        self.assertTrue(resumo["sinalizacao_habilitada"])
        self.assertEqual(resumo["limiar_iqr"], resumo["limiar_iqr_exploratorio"])

    def test_multiplier_is_applied_to_threshold(self):
        registros = [
            {"vlr_empenhado": float(valor)} for valor in range(100, 2100, 100)
        ]

        resumo = sobrepreco.montar_resumo(
            2020,
            "item",
            registros,
            multiplicador_iqr=2.0,
        )

        esperado = resumo["q3"] + 2.0 * resumo["iqr"]
        self.assertAlmostEqual(resumo["limiar_iqr"], esperado)
        self.assertEqual(resumo["multiplicador_iqr"], 2.0)

    def test_distinct_values_and_zero_iqr_disable_signaling(self):
        poucos_distintos = [
            {"vlr_empenhado": float((indice % 3) + 1)} for indice in range(20)
        ]
        dispersao_nula = [
            {"vlr_empenhado": valor}
            for valor in ([100.0] * 17 + [101.0, 102.0, 103.0])
        ]

        resumo_distintos = sobrepreco.montar_resumo(
            2020, "item", poucos_distintos
        )
        resumo_dispersao = sobrepreco.montar_resumo(
            2020, "item", dispersao_nula
        )

        self.assertEqual(
            resumo_distintos["status_amostra"],
            "valores_distintos_insuficientes",
        )
        self.assertFalse(resumo_distintos["sinalizacao_habilitada"])
        self.assertEqual(resumo_dispersao["status_amostra"], "dispersao_nula")
        self.assertFalse(resumo_dispersao["sinalizacao_habilitada"])

    def test_invalid_values_are_not_used_for_sufficiency(self):
        registros = [
            {"vlr_empenhado": valor}
            for valor in [100.0, None, "inválido", float("nan")]
        ]

        resumo = sobrepreco.montar_resumo(
            2020,
            "item",
            registros,
            min_amostra=4,
            min_valores_distintos=2,
        )

        self.assertEqual(resumo["n_resultados"], 4)
        self.assertEqual(resumo["n_valores_validos"], 1)
        self.assertEqual(resumo["n_valores_invalidos"], 3)
        self.assertEqual(resumo["status_amostra"], "amostra_insuficiente")

    def test_endpoint_passes_application_model_and_shared_engine(self):
        model = object()
        engine = object()
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(model=model, engine=engine))
        )
        resumo = {
            "ano": 2020,
            "descricao": "item",
            "n_resultados": 0,
            "valor_medio": None,
            "valor_mediano": None,
            "valor_min": None,
            "valor_max": None,
            "q1": None,
            "q3": None,
            "limiar_iqr": None,
        }

        with patch.object(
            sobrepreco,
            "sinalizar_sobrepreco",
            return_value=(resumo, []),
        ) as sinalizar:
            resposta = sobrepreco.api_sobrepreco(
                request=request,
                ano=2020,
                descricao="item",
            )

        sinalizar.assert_called_once_with(
            ano=2020,
            descricao="item",
            model=model,
            engine=engine,
            max_dist=0.6,
            limite=500,
            min_amostra=sobrepreco.SOBREPRECO_MIN_AMOSTRA,
            multiplicador_iqr=sobrepreco.SOBREPRECO_IQR_MULTIPLIER,
        )
        self.assertEqual(resposta["resumo"], resumo)
        self.assertEqual(resposta["empenhos"], [])

    def test_endpoint_rejects_parameters_outside_policy_bounds(self):
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(model=object(), engine=object()))
        )

        with self.assertRaises(FakeHTTPException) as min_context:
            sobrepreco.api_sobrepreco(
                request=request,
                ano=2020,
                descricao="item",
                min_amostra=3,
            )
        self.assertEqual(min_context.exception.status_code, 422)

        with self.assertRaises(FakeHTTPException) as multiplier_context:
            sobrepreco.api_sobrepreco(
                request=request,
                ano=2020,
                descricao="item",
                multiplicador_iqr=5.1,
            )
        self.assertEqual(multiplier_context.exception.status_code, 422)

    def test_filtered_sample_is_reassessed_for_sufficiency(self):
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(model=object(), engine=object()))
        )
        empenhos_totais = [
            {"idempenho": indice, "vlr_empenhado": float(indice * 100)}
            for indice in range(1, 21)
        ]
        resumo_total = sobrepreco.montar_resumo(
            2020, "item", empenhos_totais
        )
        empenhos_filtrados = empenhos_totais[:5]
        filtro = {"aplicado": True, "retornados": 5}

        with (
            patch.object(
                sobrepreco,
                "sinalizar_sobrepreco",
                return_value=(resumo_total, empenhos_totais),
            ),
            patch.object(
                sobrepreco,
                "filtrar_empenhos_com_llm",
                return_value=(empenhos_filtrados, filtro),
            ),
        ):
            resposta = sobrepreco.api_sobrepreco(
                request=request,
                ano=2020,
                descricao="item",
            )

        self.assertTrue(resposta["resumo_bruto"]["sinalizacao_habilitada"])
        self.assertEqual(
            resposta["resumo_filtrado"]["status_amostra"],
            "amostra_insuficiente",
        )
        self.assertFalse(resposta["resumo"]["sinalizacao_habilitada"])
        self.assertIsNone(resposta["resumo"]["limiar_iqr"])


if __name__ == "__main__":
    unittest.main()
