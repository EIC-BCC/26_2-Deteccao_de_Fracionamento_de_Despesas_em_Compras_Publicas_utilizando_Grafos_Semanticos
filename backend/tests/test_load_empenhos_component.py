import argparse
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd


backend_dir = Path(__file__).resolve().parents[1]
module_path = backend_dir / "load_empenhos.py"

psycopg2 = ModuleType("psycopg2")
psycopg2_extras = ModuleType("psycopg2.extras")
psycopg2_extras.execute_batch = MagicMock()
psycopg2_extras.execute_values = MagicMock()
psycopg2.extras = psycopg2_extras

module_spec = importlib.util.spec_from_file_location("load_empenhos_under_test", module_path)
load_empenhos = importlib.util.module_from_spec(module_spec)
with patch.dict(
    sys.modules,
    {"psycopg2": psycopg2, "psycopg2.extras": psycopg2_extras},
):
    module_spec.loader.exec_module(load_empenhos)


def arguments(**overrides):
    values = {
        "schema": "pipeline_run",
        "validate_only": False,
        "truncate_empenhos": False,
        "dry_run": False,
        "input": "entrada.parquet",
        "batch_size": 5000,
        "upsert": False,
        "ensure_indexes": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class SchemaSelectionTests(unittest.TestCase):
    def test_insert_targets_validated_schema(self):
        sql = load_empenhos.build_insert_sql(False, "pipeline_abc123")
        self.assertIn('INSERT INTO "pipeline_abc123"."empenhos"', sql)

    def test_invalid_schema_is_rejected(self):
        for schema in ("public; DROP TABLE empenhos", "ComMaiusculas", "dois schemas"):
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                load_empenhos.qualified_table(schema, "empenhos")


class ReusableLoadTests(unittest.TestCase):
    def test_validate_only_does_not_read_input(self):
        engine = object()
        with (
            patch.object(load_empenhos, "validate_database_schema") as validate,
            patch.object(load_empenhos, "load_dataframe") as read,
        ):
            result = load_empenhos.run_load(arguments(validate_only=True), engine)

        validate.assert_called_once_with(engine, "pipeline_run")
        read.assert_not_called()
        self.assertEqual(result, {"status": "validated", "schema": "pipeline_run"})

    def test_dry_run_returns_counts_without_inserting(self):
        engine = object()
        frame = pd.DataFrame([{"idempenho": "1"}, {"idempenho": "2"}])
        with (
            patch.object(load_empenhos, "validate_database_schema"),
            patch.object(load_empenhos, "load_dataframe", return_value=frame),
            patch.object(load_empenhos, "convert_types", return_value=frame),
            patch.object(load_empenhos, "load_dimensions") as dimensions,
            patch.object(load_empenhos, "insert_empenhos") as insert,
        ):
            result = load_empenhos.run_load(
                arguments(schema="pipeline_run", dry_run=True),
                engine,
            )

        dimensions.assert_called_once_with(engine, frame, dry_run=True, schema="pipeline_run")
        insert.assert_not_called()
        self.assertEqual(
            result,
            {"status": "dry_run", "schema": "pipeline_run", "input_rows": 2},
        )

    def test_injected_engine_is_not_disposed(self):
        engine = MagicMock()
        expected = {"status": "completed"}
        with patch.object(load_empenhos, "run_load", return_value=expected):
            result = load_empenhos.main(["--validate-only", "--schema", "pipeline_run"], db_engine=engine)

        self.assertEqual(result, expected)
        engine.dispose.assert_not_called()

    def test_owned_engine_is_disposed(self):
        engine = MagicMock()
        with (
            patch.object(load_empenhos, "get_engine", return_value=engine),
            patch.object(load_empenhos, "run_load", return_value={"status": "validated"}),
        ):
            load_empenhos.main(["--validate-only", "--schema", "pipeline_run"])

        engine.dispose.assert_called_once_with()

    def test_insert_skips_completed_batches_and_checkpoints_new_batch(self):
        frame = pd.DataFrame([{"idempenho": str(index)} for index in range(3)])
        engine = MagicMock()
        raw_connection = engine.raw_connection.return_value
        checkpoint = MagicMock()
        checkpoint.is_completed.side_effect = [True, False]

        with patch.object(load_empenhos, "execute_batch") as execute:
            result = load_empenhos.insert_empenhos(
                engine,
                frame,
                batch_size=2,
                upsert=False,
                schema="pipeline_run",
                checkpoint=checkpoint,
            )

        execute.assert_called_once()
        checkpoint.start.assert_called_once_with("rows:000000000002:000000000003")
        checkpoint.complete.assert_called_once_with(
            "rows:000000000002:000000000003", 1, 1
        )
        checkpoint.fail.assert_not_called()
        raw_connection.commit.assert_called_once_with()
        self.assertEqual(result, {"processed_rows": 3, "skipped_rows": 2})

    def test_insert_marks_failed_batch_and_rolls_back(self):
        frame = pd.DataFrame([{"idempenho": "1"}])
        engine = MagicMock()
        raw_connection = engine.raw_connection.return_value
        checkpoint = MagicMock()
        checkpoint.is_completed.return_value = False

        with (
            patch.object(load_empenhos, "execute_batch", side_effect=RuntimeError("falha")),
            self.assertRaisesRegex(RuntimeError, "falha"),
        ):
            load_empenhos.insert_empenhos(
                engine,
                frame,
                batch_size=2,
                upsert=False,
                schema="pipeline_run",
                checkpoint=checkpoint,
            )

        checkpoint.start.assert_called_once_with("rows:000000000000:000000000001")
        checkpoint.fail.assert_called_once_with(
            "rows:000000000000:000000000001", "falha"
        )
        checkpoint.complete.assert_not_called()
        raw_connection.rollback.assert_called_once_with()

    def test_resume_preserves_staging_when_a_batch_is_complete(self):
        engine = MagicMock()
        frame = pd.DataFrame([{"idempenho": "1"}])
        checkpoint = MagicMock()
        checkpoint.has_completed.return_value = True
        with (
            patch.object(load_empenhos, "validate_database_schema"),
            patch.object(load_empenhos, "truncate_empenhos") as truncate,
            patch.object(load_empenhos, "load_dataframe", return_value=frame),
            patch.object(load_empenhos, "convert_types", return_value=frame),
            patch.object(load_empenhos, "load_dimensions"),
            patch.object(load_empenhos, "attach_id_jurisdicionado", return_value=frame),
            patch.object(
                load_empenhos,
                "insert_empenhos",
                return_value={"processed_rows": 1, "skipped_rows": 1},
            ),
            patch.object(
                load_empenhos,
                "rebuild_autocomplete_catalogs",
                return_value={
                    "autocomplete_credores": 1,
                    "autocomplete_elementos": 1,
                },
            ),
            patch.object(load_empenhos, "final_checks", return_value={"empenhos": 1}),
        ):
            result = load_empenhos.run_load(
                arguments(truncate_empenhos=True), engine, checkpoint=checkpoint
            )

        truncate.assert_not_called()
        self.assertEqual(result["skipped_rows"], 1)

    def test_autocomplete_catalogs_are_rebuilt_in_selected_schema(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        def execute(statement):
            sql = str(statement)
            result = MagicMock()
            if "FROM pg_extension" in sql:
                result.scalar_one.return_value = True
            elif "count(*) FROM \"pipeline_run\".autocomplete_credores" in sql:
                result.scalar_one.return_value = 7
            elif "count(*) FROM \"pipeline_run\".autocomplete_elementos" in sql:
                result.scalar_one.return_value = 11
            return result

        connection.execute.side_effect = execute
        result = load_empenhos.rebuild_autocomplete_catalogs(engine, "pipeline_run")

        self.assertEqual(
            result,
            {"autocomplete_credores": 7, "autocomplete_elementos": 11},
        )
        executed = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)
        self.assertIn('INSERT INTO "pipeline_run".autocomplete_credores', executed)
        self.assertIn("gist_trgm_ops", executed)


if __name__ == "__main__":
    unittest.main()
