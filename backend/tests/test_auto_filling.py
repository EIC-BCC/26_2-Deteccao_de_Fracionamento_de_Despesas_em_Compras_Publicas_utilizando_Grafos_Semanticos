from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.auto_filling import AutoFillingRequest, autofilling, normalize_query
from routes import db_utils


class AutoFillingContractTests(unittest.TestCase):
    def test_tipo_accepts_only_supported_integer_values(self):
        for value in (0, 4, -1, "credor", None, True, 1.0):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                AutoFillingRequest(consulta="abc", tipo=value, unidade="")

    def test_short_creditor_query_returns_422(self):
        request = AutoFillingRequest(consulta="ab", tipo=3, unidade="")
        with self.assertRaises(HTTPException) as raised:
            autofilling(request)
        self.assertEqual(raised.exception.status_code, 422)

    def test_short_element_query_returns_422(self):
        request = AutoFillingRequest(consulta="a", tipo=2, unidade="")
        with self.assertRaises(HTTPException) as raised:
            autofilling(request)
        self.assertEqual(raised.exception.status_code, 422)

    def test_query_is_normalized_and_result_is_limited(self):
        request = AutoFillingRequest(
            consulta="  Empresa   EXEMPLO ", tipo=3, unidade="ignorada"
        )
        expected = [{"best_match": "Empresa Exemplo", "score": 1.0}]
        with patch(
            "routes.auto_filling.get_autocomplete_suggestions",
            return_value=expected,
        ) as search:
            result = autofilling(request)

        self.assertEqual(result, expected)
        search.assert_called_once_with(3, "empresa exemplo", "", limite=5)

    def test_type_one_preserves_units_contract(self):
        expected = {"ENTE": [["UNIDADE", "1"]]}
        request = AutoFillingRequest(tipo=1)
        with patch("routes.auto_filling.get_unidades_uniques", return_value=expected):
            self.assertEqual(autofilling(request), expected)

    def test_normalization_collapses_whitespace_and_case(self):
        self.assertEqual(normalize_query("  A  B\tC "), "a b c")


class AutoFillingQueryTests(unittest.TestCase):
    def test_aporte_suggestions_require_literal_substring(self):
        for tipo in (2, 3):
            with self.subTest(tipo=tipo):
                engine = MagicMock()
                connection = engine.connect.return_value.__enter__.return_value
                connection.execute.return_value.mappings.return_value.all.return_value = []
                with patch.object(db_utils, "get_engine", return_value=engine):
                    db_utils.get_autocomplete_suggestions(tipo, "aporte")
                statement, params = connection.execute.call_args.args
                self.assertIn("valor_normalizado ILIKE :contains", str(statement))
                self.assertEqual(params["contains"], "%aporte%")

    def test_creditor_query_is_bounded_and_uses_trigram_distance(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.all.return_value = [
            {"best_match": "Fornecedor", "score": 0.75}
        ]
        with patch.object(db_utils, "get_engine", return_value=engine):
            result = db_utils.get_autocomplete_suggestions(3, "fornecedor", limite=5)

        self.assertEqual(result, [{"best_match": "Fornecedor", "score": 0.75}])
        statement, params = connection.execute.call_args.args
        self.assertIn("autocomplete_credores", str(statement))
        self.assertIn("<->", str(statement))
        self.assertIn("WITH nearest AS MATERIALIZED", str(statement))
        self.assertEqual(params["candidate_limit"], 50)
        self.assertEqual(params["limite"], 5)

    def test_unsupported_query_type_is_rejected_before_database_access(self):
        with self.assertRaises(ValueError):
            db_utils.get_autocomplete_suggestions(9, "abc")


if __name__ == "__main__":
    unittest.main()
