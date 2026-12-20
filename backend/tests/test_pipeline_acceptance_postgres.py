import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.registry import PipelineRegistry, create_registry_engine
from routes import db as route_db
from routes.generation import active_artifacts


@unittest.skipUnless(
    os.getenv("NEMESIS_TEST_POSTGRES") == "1",
    "Integração PostgreSQL opcional",
)
class PipelineAcceptancePostgresTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_registry_engine()
        self.registry = PipelineRegistry(self.engine)
        self.created = []
        self.temporary = tempfile.TemporaryDirectory()

    def tearDown(self):
        route_db.dispose_engine()
        with self.engine.begin() as connection:
            for run_id in reversed(self.created):
                connection.execute(
                    text(
                        "DELETE FROM public.pipeline_active_generation "
                        "WHERE run_id = :run_id"
                    ),
                    {"run_id": run_id},
                )
                connection.execute(
                    text("DELETE FROM public.pipeline_runs WHERE run_id = :run_id"),
                    {"run_id": run_id},
                )
        self.engine.dispose()
        self.temporary.cleanup()

    def insert_run(self, status="validated", *, parameters=None):
        suffix = uuid.uuid4().hex[:12]
        run_id = f"accept-{suffix}"
        schema = f"pipeline_accept_{suffix}"
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_runs (
                        run_id, status, source_path, source_sha256, source_size,
                        staging_schema, parameters, code_revision, code_dirty
                    ) VALUES (
                        :run_id, :status, :source_path, :source_sha256, 123,
                        :schema, CAST(:parameters AS jsonb), 'revision-test', false
                    )
                    """
                ),
                {
                    "run_id": run_id,
                    "status": status,
                    "source_path": "/data/input.parquet",
                    "source_sha256": "a" * 64,
                    "schema": schema,
                    "parameters": json.dumps(parameters or {"years": [2020]}),
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_steps (run_id, step_name, position)
                    VALUES (:run_id, 'activate_generation', 1)
                    """
                ),
                {"run_id": run_id},
            )
        self.created.append(run_id)
        return run_id

    def active_run_id(self):
        with self.engine.connect() as connection:
            return connection.execute(
                text(
                    "SELECT run_id FROM public.pipeline_active_generation "
                    "WHERE singleton = true"
                )
            ).scalar()

    def test_failed_batch_does_not_change_active_generation(self):
        before = self.active_run_id()
        failed = self.insert_run(status="failed")
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_steps (
                        run_id, step_name, position, status, error_message
                    ) VALUES (
                        :run_id, 'load_empenhos', 2, 'failed', 'falha simulada'
                    )
                    """
                ),
                {"run_id": failed},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_work_units (
                        run_id, step_name, unit_key, status, attempt, error_message
                    ) VALUES (
                        :run_id, 'load_empenhos', 'rows:0:10',
                        'failed', 1, 'falha simulada'
                    )
                    """
                ),
                {"run_id": failed},
            )
        self.assertEqual(self.active_run_id(), before)

    def test_concurrent_execution_is_rejected_by_postgresql_lock(self):
        with self.registry.exclusive_lock():
            with self.assertRaisesRegex(RuntimeError, "atualização do pipeline"):
                with PipelineRegistry(self.engine).exclusive_lock():
                    pass

    def test_activation_rollback_artifacts_and_traceability(self):
        from routes.fracionamentos import ConsultaVSRequest, get_table_fracionamentos

        if self.active_run_id() is not None:
            self.skipTest("Banco já possui geração ativa externa ao teste")

        parameters = {"years": [2020], "model": "model-test", "load_batch_size": 10}
        first = self.insert_run(parameters=parameters)
        second = self.insert_run(parameters=parameters)
        root = Path(self.temporary.name)
        for run_id, cluster_id in ((first, 1), (second, 2)):
            artifact = root / run_id / "artifacts" / "result.parquet"
            artifact.parent.mkdir(parents=True)
            pd.DataFrame(
                [{
                    "idunid": 10,
                    "cluster_id": cluster_id,
                    "cluster_size": 3,
                    "min_sim": 0.9,
                    "max_sim": 0.95,
                    "valor": 1000.0,
                }]
            ).to_parquet(artifact, index=False)
            self.registry.register_artifact(
                run_id,
                "fraud_groups_2020",
                "parquet",
                "artifacts/result.parquet",
                row_count=1,
            )

        self.registry.activate_generation(first)
        self.registry.activate_generation(second)
        rolled_back = self.registry.rollback_generation()
        self.assertEqual(rolled_back["run_id"], first)
        self.assertEqual(self.active_run_id(), first)

        os.environ["PIPELINE_RUNS_DIR"] = str(root)
        try:
            route_db.initialize_engine()
            active_id, artifacts = active_artifacts()
            response = get_table_fracionamentos(
                ConsultaVSRequest(idunid="10", cluster_id="", ano="2020")
            )
        finally:
            os.environ.pop("PIPELINE_RUNS_DIR", None)
        self.assertEqual(active_id, first)
        self.assertTrue(artifacts["fraud_groups_2020"].is_file())
        payload = json.loads(response.body)
        self.assertEqual(payload[0]["cluster_id"], 1)

        stored = self.registry.get_run(first)
        self.assertEqual(stored["source_sha256"], "a" * 64)
        self.assertEqual(stored["code_revision"], "revision-test")
        self.assertEqual(stored["parameters"], parameters)


if __name__ == "__main__":
    unittest.main()
