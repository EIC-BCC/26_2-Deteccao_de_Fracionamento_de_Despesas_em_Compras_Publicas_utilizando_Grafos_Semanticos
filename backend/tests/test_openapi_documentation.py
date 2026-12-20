import json
from pathlib import Path
import unittest

from export_openapi import DEFAULT_OUTPUT, serialized_schema
from main import app
from openapi_documentation import OPERATION_SUMMARIES


HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


class OpenAPIDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = app.openapi()

    def test_metadata_and_documentation_urls(self):
        self.assertEqual("NEMESIS API", self.schema["info"]["title"])
        self.assertEqual("/api/docs", app.docs_url)
        self.assertEqual("/api/redoc", app.redoc_url)
        self.assertEqual("/api/openapi.json", app.openapi_url)

    def test_every_operation_has_curated_summary_description_and_tag(self):
        operations = {
            (method, path): operation
            for path, path_item in self.schema["paths"].items()
            for method, operation in path_item.items()
            if method in HTTP_METHODS
        }
        self.assertEqual(set(OPERATION_SUMMARIES), set(operations))
        declared_tags = {tag["name"] for tag in self.schema["tags"]}
        for key, operation in operations.items():
            with self.subTest(operation=key):
                self.assertEqual(OPERATION_SUMMARIES[key], operation["summary"])
                self.assertTrue(operation.get("description"))
                self.assertTrue(set(operation["tags"]).issubset(declared_tags))

    def test_cookie_and_csrf_security_match_runtime_rules(self):
        schemes = self.schema["components"]["securitySchemes"]
        self.assertEqual("cookie", schemes["SessionCookie"]["in"])
        self.assertEqual("X-CSRF-Token", schemes["CsrfHeader"]["name"])
        self.assertEqual([], self.schema["paths"]["/auth/login"]["post"]["security"])
        self.assertEqual([], self.schema["paths"]["/"]["get"]["security"])
        self.assertEqual(
            [{"SessionCookie": []}],
            self.schema["paths"]["/api/sobrepreco"]["get"]["security"],
        )
        self.assertEqual(
            [{"SessionCookie": [], "CsrfHeader": []}],
            self.schema["paths"]["/api/consulta_vs"]["post"]["security"],
        )

    def test_common_error_responses_are_documented(self):
        protected = self.schema["paths"]["/api/sobrepreco"]["get"]["responses"]
        self.assertTrue({"401", "403", "503"}.issubset(protected))
        login = self.schema["paths"]["/auth/login"]["post"]["responses"]
        self.assertTrue({"401", "429"}.issubset(login))

    def test_request_examples_are_exposed(self):
        schemas = self.schema["components"]["schemas"]
        for name in (
            "LoginRequest",
            "ConsultaVSRequest",
            "FracionamentoRequest",
            "Empenhos3DRequest",
            "AutoFillingRequest",
        ):
            with self.subTest(schema=name):
                self.assertTrue(schemas[name].get("examples"))

    def test_versioned_snapshot_matches_generated_contract(self):
        self.assertTrue(DEFAULT_OUTPUT.is_file())
        self.assertEqual(serialized_schema(), DEFAULT_OUTPUT.read_text(encoding="utf-8"))
        parsed = json.loads(DEFAULT_OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual("3.1.0", parsed["openapi"])

    def test_compose_configures_public_proxy_prefix(self):
        repository_root = Path(__file__).resolve().parents[2]
        compose = (repository_root / "deploy" / "docker-compose.yml").read_text(
            encoding="utf-8"
        )
        caddy = (repository_root / "deploy" / "Caddyfile").read_text(
            encoding="utf-8"
        )
        self.assertIn("ROOT_PATH: /nemesis", compose)
        self.assertIn("handle /nemesis/api/*", caddy)


if __name__ == "__main__":
    unittest.main()
