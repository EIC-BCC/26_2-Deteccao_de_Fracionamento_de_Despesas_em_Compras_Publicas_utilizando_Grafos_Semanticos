from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import generation


class ActiveArtifactTests(unittest.TestCase):
    def test_registered_artifact_is_resolved_from_active_generation(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        result = MagicMock()
        result.mappings.return_value.all.return_value = [
            {"artifact_name": "fraud_groups_2020", "location": "/runs/new/2020.parquet"}
        ]
        connection.execute.return_value = result
        with (
            patch.object(generation, "active_generation", return_value={"run_id": "new"}),
            patch.object(generation, "get_engine", return_value=engine),
        ):
            run_id, path = generation.resolve_artifact("fraud_groups_2020")

        self.assertEqual(run_id, "new")
        self.assertEqual(path, Path("/runs/new/2020.parquet"))

    def test_active_generation_is_required(self):
        with patch.object(generation, "active_generation", return_value=None):
            with self.assertRaises(generation.HTTPException) as raised:
                generation.resolve_artifact("artifact")
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("Nenhuma geração analítica", raised.exception.detail)

    def test_missing_active_artifact_fails(self):
        with patch.object(generation, "active_artifacts", return_value=("new", {})):
            with self.assertRaisesRegex(FileNotFoundError, "geração ativa"):
                generation.resolve_artifact("artifact")

    def test_relative_artifact_is_resolved_under_configured_runs_directory(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(
            "os.environ", {"PIPELINE_RUNS_DIR": temporary}
        ):
            engine = MagicMock()
            connection = engine.connect.return_value.__enter__.return_value
            connection.execute.return_value.mappings.return_value.all.return_value = [
                {
                    "artifact_name": "fraud_groups_2020",
                    "location": "artifacts/fracionamento/grupo_2020.parquet",
                }
            ]
            with (
                patch.object(generation, "active_generation", return_value={"run_id": "run-1"}),
                patch.object(generation, "get_engine", return_value=engine),
            ):
                run_id, artifacts = generation.active_artifacts()

        self.assertEqual(run_id, "run-1")
        self.assertEqual(
            artifacts["fraud_groups_2020"],
            Path(temporary) / "run-1" / "artifacts/fracionamento/grupo_2020.parquet",
        )

    def test_relative_artifact_rejects_parent_traversal(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.all.return_value = [
            {"artifact_name": "fraud_groups_2020", "location": "../fora.parquet"}
        ]
        with (
            patch.object(generation, "active_generation", return_value={"run_id": "run-1"}),
            patch.object(generation, "get_engine", return_value=engine),
            self.assertRaisesRegex(ValueError, "inválida"),
        ):
            generation.active_artifacts()


if __name__ == "__main__":
    unittest.main()
