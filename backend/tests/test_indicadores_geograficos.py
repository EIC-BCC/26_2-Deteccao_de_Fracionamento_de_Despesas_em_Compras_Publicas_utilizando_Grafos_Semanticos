"""Execute: python -m unittest discover -s tests -p 'test_indicadores_geograficos.py'."""

from pathlib import Path
from datetime import date, datetime, timezone
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from geografia.indicadores import (
    METODO_ESCALAS,
    METRICAS,
    CatalogoMunicipios,
    Municipio,
    agregar_municipios,
    filtrar_resultados,
    normalizar_nome,
    resumir_grupos,
)
from fastapi import HTTPException
from routes.indicadores_geograficos import (
    calcular_variacoes_serie,
    snapshot_resultado,
    validar_periodo,
)
from geografia.snapshots import calcular_frescor


class CatalogoTests(unittest.TestCase):
    def test_normalizacao_nao_faz_correspondencia_aproximada(self):
        catalogo = CatalogoMunicipios(
            [Municipio("1", "Armação dos Búzios", "RJ")],
            {"ARMACAO DE BUZIOS": "1"},
        )
        self.assertEqual(normalizar_nome("  Armação-dos Búzios "), "ARMACAO DOS BUZIOS")
        self.assertEqual(catalogo.codigo_para_ente("ARMACAO DE BUZIOS"), "1")
        self.assertIsNone(catalogo.codigo_para_ente("ARMACAO DE BUZIO"))

    def test_malha_versionada_e_aliases_reais(self):
        base = Path(__file__).resolve().parents[1] / "data" / "geografia"
        catalogo = CatalogoMunicipios.carregar(
            base / "municipios_rj_2025.geojson",
            base / "aliases_entes_rj.json",
        )
        self.assertEqual(len(catalogo.municipios), 92)
        self.assertEqual(catalogo.codigo_para_ente("TRAJANO DE MORAIS"), "3305901")
        self.assertEqual(catalogo.codigo_para_ente("SAO FRANCISCO DO ITABAPOANA"), "3304755")


class AgregacaoTests(unittest.TestCase):
    def setUp(self):
        self.catalogo = CatalogoMunicipios([
            Municipio("1", "Município A", "RJ"),
            Municipio("2", "Município B", "RJ"),
            Municipio("3", "Município C", "RJ"),
        ])
        self.resultados = pd.DataFrame([
            {"cluster_id": 1, "idempenho": "a", "ente": "MUNICIPIO A", "idunid": 10,
             "elemdespesatce": "MATERIAL", "credor": "FORNECEDOR X", "valor": 3000,
             "data": "2020-01-01", "min_sim": .9, "max_sim": .95},
            {"cluster_id": 1, "idempenho": "b", "ente": "MUNICIPIO A", "idunid": 10,
             "elemdespesatce": "MATERIAL", "credor": "FORNECEDOR Y", "valor": 4000,
             "data": "2020-01-02", "min_sim": .9, "max_sim": .95},
            {"cluster_id": 2, "idempenho": "c", "ente": "MUNICIPIO A", "idunid": 11,
             "elemdespesatce": "SERVICO", "credor": "FORNECEDOR X", "valor": 5000,
             "data": "2020-02-01", "min_sim": .88, "max_sim": .92},
            {"cluster_id": 3, "idempenho": "d", "ente": "SEM MAPA", "idunid": 12,
             "elemdespesatce": "MATERIAL", "credor": "FORNECEDOR X", "valor": 1000,
             "data": "2020-03-01", "min_sim": .85, "max_sim": .9},
        ])

    def test_agrega_sem_contar_linhas_como_grupos(self):
        cobertura = pd.DataFrame([
            {"ente": "MUNICIPIO A", "total_recebidos": 1200, "total_elegiveis": 1000,
             "excluidos_natureza": 100, "valor_elegivel": 100000},
            {"ente": "MUNICIPIO B", "total_recebidos": 50, "total_elegiveis": 40,
             "excluidos_natureza": 5, "valor_elegivel": 5000},
        ])
        municipios, nao_mapeados = agregar_municipios(
            self.resultados, cobertura, self.catalogo,
            metrica="grupos_por_mil_empenhos", minimo_empenhos=100,
        )
        a = next(item for item in municipios if item["codigo_ibge"] == "1")
        b = next(item for item in municipios if item["codigo_ibge"] == "2")
        c = next(item for item in municipios if item["codigo_ibge"] == "3")
        self.assertEqual(a["grupos"], 2)
        self.assertEqual(a["empenhos_indiciados"], 3)
        self.assertEqual(a["valor_indiciado"], 12000)
        self.assertEqual(a["grupos_por_mil_empenhos"], 2)
        self.assertEqual(a["numerador_metrica"], 2)
        self.assertEqual(a["denominador_metrica"], 1000)
        self.assertEqual(a["base_natureza"], 1100)
        self.assertEqual(a["situacao"], "com_indicios")
        self.assertEqual(b["situacao"], "dados_insuficientes")
        self.assertEqual(c["situacao"], "sem_dados")
        self.assertEqual(nao_mapeados, ["SEM MAPA"])

    def test_filtros_e_resumo_preservam_drill_down(self):
        filtrado = filtrar_resultados(
            self.resultados,
            elemento="MATERIAL",
            credor="fornecedor x",
            data_inicio="2020-01-01",
            data_fim="2020-01-31",
        )
        self.assertEqual(filtrado["idempenho"].tolist(), ["a"])
        grupos = resumir_grupos(self.resultados, self.catalogo, "1")
        self.assertEqual(len(grupos), 2)
        self.assertEqual(grupos[0]["valor"], 7000)
        self.assertEqual(grupos[0]["credores"], ["FORNECEDOR X", "FORNECEDOR Y"])


class PeriodoTests(unittest.TestCase):
    def test_periodo_padrao_respeita_intervalo_processado(self):
        configuracao = {
            "data_inicio": "2020-02-01T00:00:00",
            "data_fim": "2020-11-30T00:00:00",
        }
        self.assertEqual(
            validar_periodo(2020, None, None, configuracao),
            (date(2020, 2, 1), date(2020, 11, 30)),
        )
        with self.assertRaises(HTTPException):
            validar_periodo(2020, date(2020, 1, 1), date(2020, 3, 1), configuracao)


class SnapshotTests(unittest.TestCase):
    def test_fonte_continua_usa_atualizacao_operacional_para_frescor(self):
        base = {
            "indicador": "fracionamento",
            "ano": 2026,
            "periodo_inicio": "2026-01-01",
            "periodo_fim": "2026-12-31",
            "data_referencia": "2026-06-30",
            "processado_em": "2026-07-01T10:00:00+00:00",
            "max_defasagem_dias": 90,
            "politica_versao": "geografia-frescor-v1",
            "metadata": {"modo_fonte": "atualizacao_continua"},
        }
        atual = calcular_frescor(
            base, agora=datetime(2026, 7, 15, tzinfo=timezone.utc)
        )
        proximo = calcular_frescor(
            base, agora=datetime(2026, 9, 20, tzinfo=timezone.utc)
        )
        defasado = calcular_frescor(
            base, agora=datetime(2026, 10, 1, tzinfo=timezone.utc)
        )
        self.assertEqual(atual["status_atualizacao"], "atual")
        self.assertEqual(proximo["status_atualizacao"], "proximo_do_limite")
        self.assertEqual(defasado["status_atualizacao"], "defasado")
        self.assertEqual(defasado["atualizacao_prevista_ate"], "2026-09-29")

    def test_snapshot_sem_modo_assume_recorte_historico(self):
        result = calcular_frescor({
            "ano": 2020,
            "processado_em": "2026-01-01T00:00:00+00:00",
            "persistido": False,
        })
        self.assertEqual(result["status_atualizacao"], "historico")
        self.assertIsNone(result["idade_dados_dias"])
        self.assertIsNone(result["atualizacao_prevista_ate"])
        self.assertFalse(result["persistido"])

    def test_recorte_historico_expoe_periodo_e_nao_calcula_defasagem(self):
        result = calcular_frescor({
            "ano": 2021,
            "data_referencia": "2021-09-29",
            "processado_em": "2026-01-01T00:00:00+00:00",
            "max_defasagem_dias": 90,
            "metadata": {
                "modo_fonte": "recorte_historico",
                "descricao_fonte": "Recorte para validação",
                "periodo_observado_inicio": "2018-01-01",
                "periodo_observado_fim": "2021-09-29",
            },
        })
        self.assertEqual(result["status_atualizacao"], "historico")
        self.assertEqual(result["descricao_fonte"], "Recorte para validação")
        self.assertEqual(result["periodo_observado_inicio"], "2018-01-01")
        self.assertIsNone(result["idade_dados_dias"])

    def test_api_usa_snapshot_persistido_e_ativacao_da_geracao(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.first.return_value = {
            "indicador": "fracionamento",
            "ano": 2026,
            "periodo_inicio": date(2026, 1, 1),
            "periodo_fim": date(2026, 12, 31),
            "data_referencia": date(2026, 9, 1),
            "extraido_em": None,
            "processado_em": datetime(2026, 9, 2, tzinfo=timezone.utc),
            "max_defasagem_dias": 90,
            "politica_versao": "geografia-frescor-v1",
            "registros_fonte": 100,
            "source_sha256": "a" * 64,
        }
        with (
            patch("routes.indicadores_geograficos.get_engine", return_value=engine),
            patch(
                "routes.indicadores_geograficos.require_active_generation",
                return_value={
                    "run_id": "run-1",
                    "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
                    "activated_at": datetime(2026, 9, 3, tzinfo=timezone.utc),
                },
            ),
        ):
            snapshot = snapshot_resultado(2026, Path("nao-usado.parquet"), {})

        self.assertTrue(snapshot["persistido"])
        self.assertEqual(snapshot["run_id"], "run-1")
        self.assertEqual(snapshot["data_referencia"], "2026-09-01")
        self.assertEqual(snapshot["ativado_em"], "2026-09-03T00:00:00+00:00")


class ComparabilidadeTests(unittest.TestCase):
    def test_escalas_sao_fixas_e_documentadas(self):
        self.assertEqual(METODO_ESCALAS["anos_referencia"], [2018, 2019, 2020, 2021])
        for definicao in METRICAS.values():
            self.assertEqual(definicao["escala"]["minimo"], 0)
            self.assertGreater(definicao["escala"]["maximo"], 0)
            self.assertIn(definicao["campo_numerador"], {
                "grupos", "empenhos_indiciados", "valor_indiciado",
                "total_elegiveis", "excluidos_natureza",
            })

    def test_variacao_usa_ultimo_ano_com_dado(self):
        pontos = calcular_variacoes_serie([
            {"ano": 2018, "valor": 10, "situacao": "com_indicios"},
            {"ano": 2019, "valor": None, "situacao": "sem_dados"},
            {"ano": 2020, "valor": 15, "situacao": "com_indicios"},
            {"ano": 2021, "valor": 0, "situacao": "zero_indicios"},
        ])
        self.assertIsNone(pontos[0]["ano_referencia"])
        self.assertIsNone(pontos[1]["variacao_absoluta"])
        self.assertEqual(pontos[2]["ano_referencia"], 2018)
        self.assertEqual(pontos[2]["variacao_absoluta"], 5)
        self.assertEqual(pontos[2]["variacao_percentual"], 50)
        self.assertEqual(pontos[3]["ano_referencia"], 2020)
        self.assertEqual(pontos[3]["variacao_absoluta"], -15)
        self.assertEqual(pontos[3]["variacao_percentual"], -100)


if __name__ == "__main__":
    unittest.main()
