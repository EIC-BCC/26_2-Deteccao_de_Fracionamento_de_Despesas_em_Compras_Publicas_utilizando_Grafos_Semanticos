import csv
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import get_empenhos_from_api as portal


class FakeResponse:
    def __init__(self, payload, *, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            response = requests.Response()
            response.status_code = self.status_code
            raise requests.HTTPError(response=response)

    def json(self):
        return self.payload


class PortalTransparenciaTests(unittest.TestCase):
    def test_missing_key_fails_before_http_request(self):
        called = False

        def http_get(*args, **kwargs):
            nonlocal called
            called = True

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, portal.API_KEY_ENV):
                portal.buscar_empenhos_por_data("16/08/2025", http_get=http_get)
        self.assertFalse(called)

    def test_request_uses_environment_key_timeout_and_writes_csv(self):
        captured = {}

        def http_get(url, **kwargs):
            captured.update(url=url, **kwargs)
            return FakeResponse([{"id": 1, "valor": 10}, {"id": 2, "extra": "x"}])

        with TemporaryDirectory() as temporary, patch.dict(
            os.environ, {portal.API_KEY_ENV: "test-api-key"}, clear=True
        ):
            output = portal.buscar_empenhos_por_data(
                "16/08/2025",
                limite=100,
                output_dir=temporary,
                timeout=12,
                http_get=http_get,
            )
            self.assertEqual(output, Path(temporary) / "empenhos_20250816.csv")
            with output.open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))

        self.assertEqual(captured["headers"]["chave-api-dados"], "test-api-key")
        self.assertEqual(captured["timeout"], 12)
        self.assertEqual(captured["params"]["tamanhoPagina"], 100)
        self.assertEqual(len(rows), 2)
        self.assertIn("extra", rows[0])

    def test_http_error_does_not_expose_key_or_response_body(self):
        def http_get(*args, **kwargs):
            return FakeResponse(None, status_code=401)

        with self.assertRaises(RuntimeError) as raised:
            portal.buscar_empenhos_por_data(
                "16/08/2025",
                api_key="test-api-key",
                http_get=http_get,
            )
        message = str(raised.exception)
        self.assertIn("HTTP 401", message)
        self.assertNotIn("test-api-key", message)

    def test_invalid_date_and_limit_fail_before_request(self):
        with self.assertRaisesRegex(ValueError, "DD/MM/AAAA"):
            portal.buscar_empenhos_por_data("2025-08-16", api_key="test-api-key")
        with self.assertRaisesRegex(ValueError, "maior que zero"):
            portal.buscar_empenhos_por_data("16/08/2025", 0, api_key="test-api-key")


if __name__ == "__main__":
    unittest.main()
