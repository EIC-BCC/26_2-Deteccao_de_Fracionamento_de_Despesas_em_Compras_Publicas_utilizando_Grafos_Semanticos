import unittest
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import db, resources
from routes import model_utils


class DatabaseLifecycleTests(unittest.TestCase):
    def tearDown(self):
        db.dispose_engine()

    def test_engine_is_created_once_and_disposed(self):
        engine = MagicMock()
        with (
            patch.object(db, "create_engine", return_value=engine) as create,
            patch.object(db.event, "listen") as listen,
        ):
            self.assertIs(db.initialize_engine(), engine)
            self.assertIs(db.initialize_engine(), engine)
            self.assertIs(db.get_engine(), engine)

        create.assert_called_once()
        listen.assert_called_once_with(engine, "checkout", db.configure_active_search_path)
        db.dispose_engine()
        engine.dispose.assert_called_once_with()
        with self.assertRaises(RuntimeError):
            db.get_engine()


class ApplicationLifespanTests(unittest.IsolatedAsyncioTestCase):
    async def test_lifespan_publishes_and_releases_resources(self):
        app = SimpleNamespace(state=SimpleNamespace())
        engine = object()
        model = object()

        with (
            patch.object(resources, "initialize_engine", return_value=engine),
            patch.object(resources, "load_model_tokenizer", return_value=(model, None)),
            patch.object(resources, "validate_active_embedding_identity") as validate,
            patch.object(resources, "dispose_engine") as dispose,
        ):
            async with resources.application_lifespan(app):
                self.assertIs(app.state.engine, engine)
                self.assertIs(app.state.model, model)
                self.assertIsNone(app.state.tokenizer)

            dispose.assert_called_once_with()
            validate.assert_called_once_with(engine)
            self.assertIsNone(app.state.engine)
            self.assertIsNone(app.state.model)
            self.assertIsNone(app.state.tokenizer)

    def test_checkout_selects_active_schema(self):
        select_cursor = MagicMock()
        select_cursor.fetchone.return_value = ("pipeline_20260927t143500z_a81f6c2d",)
        set_cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.side_effect = [select_cursor, set_cursor]

        db.configure_active_search_path(connection)

        self.assertIn("pipeline_active_generation", select_cursor.execute.call_args.args[0])
        set_cursor.execute.assert_called_once_with(
            'SET search_path TO "pipeline_20260927t143500z_a81f6c2d", public'
        )
        self.assertEqual(connection.commit.call_count, 2)

    def test_checkout_keeps_control_schema_before_pipeline_migration(self):
        select_cursor = MagicMock()
        select_cursor.execute.side_effect = RuntimeError("tabela ausente")
        set_cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.side_effect = [select_cursor, set_cursor]

        db.configure_active_search_path(connection)

        connection.rollback.assert_called_once()
        set_cursor.execute.assert_called_once_with("SET search_path TO public")

    async def test_lifespan_disposes_engine_when_model_loading_fails(self):
        app = SimpleNamespace(state=SimpleNamespace())
        with (
            patch.object(resources, "initialize_engine", return_value=object()),
            patch.object(
                resources,
                "load_model_tokenizer",
                side_effect=RuntimeError("modelo indisponível"),
            ),
            patch.object(resources, "validate_active_embedding_identity"),
            patch.object(resources, "dispose_engine") as dispose,
        ):
            with self.assertRaisesRegex(RuntimeError, "modelo indisponível"):
                async with resources.application_lifespan(app):
                    self.fail("O lifespan não deveria iniciar.")

            dispose.assert_called_once_with()


class ActiveModelIdentityTests(unittest.TestCase):
    def test_complete_identity_must_match_configured_revision(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.first.return_value = {
            "staging_schema": "pipeline_20260928t120000z_abcdef12"
        }
        metadata = {
            "model_name": "model",
            "model_revision": "rev-a",
            "model_artifact_sha256": None,
            "framework": "huggingface",
            "dimension": 384,
            "normalization_spec": model_utils.normalization_spec(),
            "metadata_schema_version": 1,
            "generated_at": "2026-09-28T12:00:00+00:00",
            "metadata_status": "complete",
        }
        with (
            patch.object(model_utils, "resolve_model", return_value=("model", None)),
            patch.object(model_utils, "resolve_model_identity", return_value=("rev-a", None)),
            patch.object(model_utils, "read_embedding_metadata", return_value=metadata),
        ):
            model_utils.validate_active_embedding_identity(engine)

        with (
            patch.object(model_utils, "resolve_model", return_value=("model", None)),
            patch.object(model_utils, "resolve_model_identity", return_value=("rev-b", None)),
            patch.object(model_utils, "read_embedding_metadata", return_value=metadata),
            self.assertRaisesRegex(RuntimeError, "revisão"),
        ):
            model_utils.validate_active_embedding_identity(engine)


if __name__ == "__main__":
    unittest.main()
