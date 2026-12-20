from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import db_utils
from routes.visualizacao3d import Empenhos3DRequest, get_empenhos_3d


STATS = {
    "total": 3,
    "mean_x": 2.0,
    "mean_y": 4.0,
    "mean_z": 6.0,
    "std_x": 1.0,
    "std_y": 2.0,
    "std_z": 0.0,
}


class Visualizacao3DContractTests(unittest.TestCase):
    def test_pagination_parameters_are_bounded(self):
        invalid_values = [
            {"limit": 0},
            {"limit": 1001},
            {"limit": "500"},
            {"offset": -1},
            {"offset": "0"},
        ]
        for values in invalid_values:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                Empenhos3DRequest(ente="ENTE", unidade="UNIDADE", **values)

    @patch("routes.visualizacao3d.get_embeddings_3d_page")
    def test_empty_slice_returns_a_valid_empty_page(self, get_page):
        get_page.return_value = ([], {**STATS, "total": 0})

        response = get_empenhos_3d(
            Empenhos3DRequest(ente="ENTE", unidade="UNIDADE")
        )

        self.assertEqual(response.items, [])
        self.assertEqual(response.pagination.total, 0)
        self.assertFalse(response.pagination.has_more)
        self.assertIsNone(response.pagination.next_offset)

    @patch("routes.visualizacao3d.get_embeddings_3d_detail_page")
    def test_detail_uses_global_scale_and_reports_next_page(self, get_page):
        get_page.return_value = ([{
            "embedding_reduced": "[3, 2, 9]",
            "idempenho": "EMP-2",
            "historico": "Material",
            "elemdespesatce": "ELEMENTO",
            "credor": "CREDOR",
            "dtempenho": "2020-01-02",
            "vlr_empenho": 100,
        }], STATS)

        response = get_empenhos_3d(Empenhos3DRequest(
            ente="ENTE",
            unidade="UNIDADE",
            elemdespesatce="ELEMENTO",
            limit=1,
            offset=1,
        ))

        item = response.items[0]
        self.assertEqual((item.x, item.y, item.z), (2.0, -2.0, 0.0))
        self.assertEqual((item.var_x, item.var_y, item.var_z), (10.0, 10.0, 0.0))
        self.assertEqual(response.pagination.next_offset, 2)
        self.assertTrue(response.pagination.has_more)
        get_page.assert_called_once_with(
            "ELEMENTO", "ENTE", "UNIDADE", limit=1, offset=1
        )

    @patch("routes.visualizacao3d.get_embeddings_3d_page")
    def test_summary_has_stable_business_identifier(self, get_page):
        get_page.return_value = ([{
            "embedding_reduced": [2, 4, 6],
            "elemdespesatce": "ELEMENTO",
        }], {**STATS, "total": 1})

        response = get_empenhos_3d(
            Empenhos3DRequest(ente="ENTE", unidade="UNIDADE")
        )

        self.assertEqual(response.items[0].id, "ELEMENTO")
        self.assertEqual(
            (response.items[0].x, response.items[0].y, response.items[0].z),
            (0.0, 0.0, 0.0),
        )

    @patch("routes.visualizacao3d.get_embeddings_3d_page")
    def test_invalid_projection_is_rejected(self, get_page):
        get_page.return_value = ([{
            "embedding_reduced": "[1, 2]",
            "elemdespesatce": "ELEMENTO",
        }], {**STATS, "total": 1})

        with self.assertRaisesRegex(ValueError, "exatamente três"):
            get_empenhos_3d(
                Empenhos3DRequest(ente="ENTE", unidade="UNIDADE")
            )


class Visualizacao3DQueryTests(unittest.TestCase):
    def test_summary_query_aggregates_and_pages_in_stable_order(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        stats_result = MagicMock()
        stats_result.mappings.return_value.one.return_value = STATS
        page_result = MagicMock()
        page_result.mappings.return_value.all.return_value = []
        connection.execute.side_effect = [stats_result, page_result]

        with patch.object(db_utils, "get_engine", return_value=engine):
            rows, stats = db_utils.get_embeddings_3d_page(
                "ENTE", "UNIDADE", limit=25, offset=50
            )

        self.assertEqual(rows, [])
        self.assertEqual(stats["total"], 3)
        stats_query = " ".join(str(connection.execute.call_args_list[0].args[0]).split())
        page_query = " ".join(str(connection.execute.call_args_list[1].args[0]).split())
        page_params = connection.execute.call_args_list[1].args[1]
        self.assertIn("AVG(ee.embedding_reduced)", stats_query)
        self.assertIn("ee.embedding_reduced IS NOT NULL", stats_query)
        self.assertIn("ORDER BY elemdespesatce NULLS LAST", page_query)
        self.assertIn("LIMIT :limit OFFSET :offset", page_query)
        self.assertEqual(page_params["limit"], 25)
        self.assertEqual(page_params["offset"], 50)

    def test_detail_query_filters_nulls_and_pages_in_stable_order(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        stats_result = MagicMock()
        stats_result.mappings.return_value.one.return_value = STATS
        page_result = MagicMock()
        page_result.mappings.return_value.all.return_value = []
        connection.execute.side_effect = [stats_result, page_result]

        with patch.object(db_utils, "get_engine", return_value=engine):
            rows, stats = db_utils.get_embeddings_3d_detail_page(
                "ELEMENTO", "ENTE", "UNIDADE", limit=50, offset=100
            )

        self.assertEqual(rows, [])
        self.assertEqual(stats["total"], 3)
        stats_query = " ".join(str(connection.execute.call_args_list[0].args[0]).split())
        page_query = " ".join(str(connection.execute.call_args_list[1].args[0]).split())
        page_params = connection.execute.call_args_list[1].args[1]
        self.assertIn("STDDEV_POP(x)", stats_query)
        self.assertIn("ee.embedding_reduced IS NOT NULL", stats_query)
        self.assertIn("ORDER BY idempenho", page_query)
        self.assertIn("LIMIT :limit OFFSET :offset", page_query)
        self.assertEqual(page_params["limit"], 50)
        self.assertEqual(page_params["offset"], 100)


if __name__ == "__main__":
    unittest.main()
