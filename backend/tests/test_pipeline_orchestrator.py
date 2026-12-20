from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.__main__ import cleanup_runs, ensure_application_model, main, orchestrate_run
from pipeline.models import (
    PIPELINE_STEPS,
    PipelineConfig,
    PipelineManifest,
    generate_run_id,
    repository_state,
    staging_schema_for_run,
)
from pipeline.registry import PipelineRegistry
from pipeline.runner import (
    execute_distances_step,
    execute_embeddings_step,
    execute_groups_step,
    execute_load_step,
    execute_overprice_geography_step,
    execute_variability_geography_step,
    execute_validation_step,
    execute_views_step,
)
from pipeline.staging import create_staging_schema


class PipelineManifestTests(unittest.TestCase):
    def test_repository_state_is_optional_when_git_is_unavailable(self):
        with patch("pipeline.models.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(repository_state(Path("/app")), (None, None))

    def test_manifest_records_source_identity_and_writes_atomically(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "empenhos.parquet"
            source.write_bytes(b"dados de teste")
            config = PipelineConfig(
                source, (2020, 2021), model="modelo-teste", model_revision="rev-a"
            )

            manifest = PipelineManifest.create(
                config,
                repository=Path(__file__).resolve().parents[2],
                run_id="20260927T143500Z-a81f6c2d",
            )
            destination = manifest.write_atomic(root / "runs")
            stored = json.loads(destination.read_text(encoding="utf-8"))

            self.assertEqual(stored["run_id"], manifest.run_id)
            self.assertEqual(stored["source_sha256"], hashlib.sha256(b"dados de teste").hexdigest())
            self.assertEqual(stored["parameters"]["years"], [2020, 2021])
            self.assertEqual(stored["parameters"]["model_revision"], "rev-a")
            self.assertEqual(
                stored["parameters"]["geography_source_mode"], "recorte_historico"
            )
            self.assertEqual(stored["parameters"]["embedding_normalization"]["text"]["case"], "upper")
            self.assertEqual(
                stored["staging_schema"],
                "pipeline_20260927t143500z_a81f6c2d",
            )
            self.assertEqual(stored["steps"], list(PIPELINE_STEPS))
            self.assertEqual(list(destination.parent.glob("*.tmp")), [])

    def test_configuration_rejects_duplicate_years(self):
        with tempfile.NamedTemporaryFile() as source:
            config = PipelineConfig(Path(source.name), (2020, 2020))
            with self.assertRaisesRegex(ValueError, "duplicatas"):
                config.validate()

    def test_configuration_rejects_nonpositive_checkpoint_batches(self):
        with tempfile.NamedTemporaryFile() as source:
            for values in (
                {"load_batch_size": 0},
                {"embedding_batch_size": -1},
            ):
                with self.subTest(values=values):
                    config = PipelineConfig(Path(source.name), (2020,), **values)
                    with self.assertRaisesRegex(ValueError, "carga e dos embeddings"):
                        config.validate()

    def test_configuration_rejects_invalid_geography_source_mode(self):
        with tempfile.NamedTemporaryFile() as source:
            config = PipelineConfig(
                Path(source.name), (2020,), geography_source_mode="indefinido"
            )
            with self.assertRaisesRegex(ValueError, "modo da fonte"):
                config.validate()

    def test_generated_run_id_uses_utc_timestamp(self):
        run_id = generate_run_id(datetime(2026, 9, 27, 14, 35, tzinfo=timezone.utc))
        self.assertRegex(run_id, r"^20260927T143500Z-[0-9a-f]{8}$")

    def test_staging_schema_is_derived_from_validated_run_id(self):
        self.assertEqual(
            staging_schema_for_run("20260927T143500Z-a81f6c2d"),
            "pipeline_20260927t143500z_a81f6c2d",
        )
        with self.assertRaises(ValueError):
            staging_schema_for_run("../../public")

    def test_plan_validates_without_creating_run_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entrada.parquet"
            source.write_bytes(b"entrada")
            output = io.StringIO()
            with redirect_stdout(output):
                result = main([
                    "--runs-dir", str(root / "runs"),
                    "plan", "--input", str(source), "--anos", "2020",
                ])

            plan = json.loads(output.getvalue())
            self.assertEqual(result, 0)
            self.assertFalse(plan["writes_data"])
            self.assertFalse((root / "runs").exists())

    def test_activation_model_must_match_application(self):
        run = {"parameters": {"framework": "huggingface", "model": "stored"}}
        with (
            patch("pipeline.__main__.resolve_model", return_value=("configured", None)),
            patch("pipeline.__main__.resolve_model_identity", return_value=("rev-a", None)),
        ):
            with self.assertRaisesRegex(RuntimeError, "diverge"):
                ensure_application_model(run)

    def test_activation_accepts_configured_huggingface_model(self):
        run = {"parameters": {"framework": "huggingface", "model": "configured"}}
        with (
            patch("pipeline.__main__.resolve_model", return_value=("configured", None)),
            patch("pipeline.__main__.resolve_model_identity", return_value=("rev-a", None)),
        ):
            ensure_application_model(run)

    def test_activation_rejects_different_model_revision(self):
        run = {"parameters": {
            "framework": "huggingface", "model": "configured",
            "model_revision": "stored-revision",
        }}
        with (
            patch("pipeline.__main__.resolve_model", return_value=("configured", None)),
            patch("pipeline.__main__.resolve_model_identity", return_value=("configured-revision", None)),
            self.assertRaisesRegex(RuntimeError, "revisão"),
        ):
            ensure_application_model(run)


class PipelineRegistryTests(unittest.TestCase):
    def test_create_run_registers_all_steps_in_order(self):
        manifest = PipelineManifest(
            run_id="20260927T143500Z-a81f6c2d",
            status="pending",
            created_at="2026-09-27T14:35:00+00:00",
            source_path="/dados/empenhos.parquet",
            source_sha256="a" * 64,
            source_size=123,
            staging_schema="pipeline_20260927t143500z_a81f6c2d",
            parameters={"years": [2020]},
            code_revision="abc123",
            code_dirty=False,
        )
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value

        PipelineRegistry(engine).create_run(manifest)

        self.assertGreater(connection.execute.call_count, 2)
        step_parameters = connection.execute.call_args_list[1].args[1]
        self.assertEqual(
            [item["step_name"] for item in step_parameters],
            list(PIPELINE_STEPS),
        )
        self.assertEqual(
            [item["position"] for item in step_parameters],
            list(range(1, len(PIPELINE_STEPS) + 1)),
        )

    def test_staging_schema_owns_sequences_and_foreign_keys(self):
        connection = MagicMock()
        create_staging_schema(connection, "pipeline_20260927t143500z_a81f6c2d")
        statements = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)

        self.assertIn('CREATE SCHEMA "pipeline_20260927t143500z_a81f6c2d"', statements)
        self.assertIn("pipeline_20260927t143500z_a81f6c2d.empenhos_id_seq", statements)
        self.assertIn("ADD CONSTRAINT fk_jurisdicionado", statements)
        self.assertIn("empenho_embeddings_pkey", statements)
        self.assertIn("embedding_model_metadata", statements)
        self.assertIn("model_revision text NOT NULL", statements)
        self.assertIn("normalization_spec jsonb NOT NULL", statements)
        self.assertIn("generated_at timestamptz", statements)
        self.assertIn("autocomplete_credores", statements)
        self.assertIn("autocomplete_elementos", statements)
        self.assertIn("clusters_fracionamento", statements)
        self.assertIn("indicador_snapshots", statements)
        self.assertNotIn("variabilidade_cache", statements)
        self.assertIn("protect_active_generation", statements)
        self.assertIn("reject_active_generation_mutation", statements)
        self.assertNotIn("LIKE public.", statements)
        self.assertNotIn("INSERT INTO public.empenhos", statements)

    def test_exclusive_lock_is_released(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one.return_value = True

        with PipelineRegistry(engine).exclusive_lock():
            pass

        statements = [str(call.args[0]) for call in connection.execute.call_args_list]
        self.assertIn("pg_try_advisory_lock", statements[0])
        self.assertIn("pg_advisory_unlock", statements[1])

    def test_exclusive_lock_rejects_concurrent_run(self):
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one.return_value = False

        with self.assertRaisesRegex(RuntimeError, "em andamento"):
            with PipelineRegistry(engine).exclusive_lock():
                self.fail("A trava concorrente não deveria ser adquirida.")

    def test_activation_switches_pointer_and_records_previous_run(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        target_result = MagicMock()
        target_result.mappings.return_value.first.return_value = {
            "status": "validated",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
        }
        previous_result = MagicMock()
        previous_result.scalar.return_value = "previous-run"
        connection.execute.side_effect = [
            target_result,
            previous_result,
            MagicMock(),
            MagicMock(),
            MagicMock(),
            MagicMock(),
        ]

        result = PipelineRegistry(engine).activate_generation("new-run")

        self.assertEqual(result["status"], "active")
        self.assertEqual(result["previous_run_id"], "previous-run")
        statements = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)
        self.assertIn("pipeline_active_generation", statements)
        self.assertIn("status = 'superseded'", statements)
        self.assertIn("activate_generation", statements)

    def test_activation_rejects_unvalidated_run(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        target_result = MagicMock()
        target_result.mappings.return_value.first.return_value = {
            "status": "failed",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
        }
        connection.execute.return_value = target_result

        with self.assertRaisesRegex(RuntimeError, "validada"):
            PipelineRegistry(engine).activate_generation("run")

    def test_rollback_restores_previous_pointer(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        active_result = MagicMock()
        active_result.mappings.return_value.first.return_value = {
            "run_id": "current-run",
            "previous_run_id": "previous-run",
        }
        target_result = MagicMock()
        target_result.mappings.return_value.first.return_value = {
            "status": "superseded",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
        }
        connection.execute.side_effect = [
            active_result,
            target_result,
            MagicMock(),
            MagicMock(),
            MagicMock(),
        ]

        result = PipelineRegistry(engine).rollback_generation()

        self.assertEqual(result["run_id"], "previous-run")
        self.assertEqual(result["rolled_back_run_id"], "current-run")
        statements = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)
        self.assertIn("status = 'rolled_back'", statements)
        self.assertIn("UPDATE public.pipeline_active_generation", statements)

    def test_cleanup_deletes_only_eligible_inactive_generation(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        run_result = MagicMock()
        run_result.mappings.return_value.first.return_value = {
            "status": "superseded",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
        }
        active_result = MagicMock()
        active_result.scalar.return_value = None
        connection.execute.side_effect = [
            run_result, active_result, MagicMock(), MagicMock()
        ]

        result = PipelineRegistry(engine).delete_generation("old-run")

        self.assertEqual(result["status"], "deleted")
        statements = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)
        self.assertIn('DROP SCHEMA "pipeline_20260927t143500z_a81f6c2d" CASCADE', statements)
        self.assertIn("DELETE FROM public.pipeline_runs", statements)

    def test_cleanup_rejects_active_generation(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        run_result = MagicMock()
        run_result.mappings.return_value.first.return_value = {
            "status": "superseded",
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
        }
        active_result = MagicMock()
        active_result.scalar.return_value = 1
        connection.execute.side_effect = [run_result, active_result]

        with self.assertRaisesRegex(RuntimeError, "ativa"):
            PipelineRegistry(engine).delete_generation("active-run")

    def test_cleanup_applies_shared_cache_retention_only_when_executed(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        count_result = MagicMock()
        count_result.scalar_one.return_value = 4
        delete_result = MagicMock()
        delete_result.rowcount = 4
        connection.execute.side_effect = [count_result, delete_result]
        registry = MagicMock()
        registry.list_cleanup_candidates.return_value = []

        with (
            patch("pipeline.__main__.create_registry_engine", return_value=engine),
            patch("pipeline.__main__.PipelineRegistry", return_value=registry),
        ):
            result = cleanup_runs(
                Path("/tmp/runs"),
                keep=2,
                execute=True,
                cache_max_age_days=30,
            )

        self.assertEqual(result["cache_candidates"], 4)
        self.assertEqual(result["cache_removed"], 4)
        self.assertEqual(result["cache_max_age_days"], 30)
        statements = "\n".join(
            str(call.args[0]) for call in connection.execute.call_args_list
        )
        self.assertIn("nemesis_cache.variabilidade_semantica", statements)
        self.assertIn("DELETE FROM", statements)


class LoadStepTests(unittest.TestCase):
    def test_load_uses_staging_and_records_completion(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "entrada.parquet"
            source.write_bytes(b"entrada imutavel")
            registry = MagicMock()
            registry.get_run.return_value = {
                "run_id": "20260927T143500Z-a81f6c2d",
                "source_path": str(source),
                "source_sha256": hashlib.sha256(b"entrada imutavel").hexdigest(),
                "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
                "parameters": {"load_batch_size": 250},
            }
            engine = object()
            loader = MagicMock(return_value={"status": "completed", "empenhos": 2})

            result = execute_load_step(
                registry,
                engine,
                "20260927T143500Z-a81f6c2d",
                loader=loader,
            )

        arguments = loader.call_args.args[0]
        self.assertIn("pipeline_20260927t143500z_a81f6c2d", arguments)
        self.assertIn("--truncate-empenhos", arguments)
        self.assertEqual(arguments[arguments.index("--batch-size") + 1], "250")
        self.assertNotIn("public", arguments)
        registry.start_step.assert_called_once()
        registry.complete_step.assert_called_once()
        registry.fail_step.assert_not_called()
        self.assertEqual(result["empenhos"], 2)
        checkpoint = loader.call_args.kwargs["checkpoint"]
        checkpoint.start("lote")
        registry.start_work_unit.assert_called_once_with(
            "20260927T143500Z-a81f6c2d", "load_empenhos", "lote"
        )

    def test_load_rejects_changed_input_before_starting_step(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "entrada.parquet"
            source.write_bytes(b"conteudo novo")
            registry = MagicMock()
            registry.get_run.return_value = {
                "source_path": str(source),
                "source_sha256": hashlib.sha256(b"conteudo antigo").hexdigest(),
                "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            }

            with self.assertRaisesRegex(RuntimeError, "mudou"):
                execute_load_step(registry, object(), "run", loader=MagicMock())

        registry.start_step.assert_not_called()

    def test_load_failure_is_recorded(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "entrada.parquet"
            source.write_bytes(b"entrada")
            registry = MagicMock()
            registry.get_run.return_value = {
                "source_path": str(source),
                "source_sha256": hashlib.sha256(b"entrada").hexdigest(),
                "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            }
            loader = MagicMock(side_effect=RuntimeError("falha no lote"))

            with self.assertRaisesRegex(RuntimeError, "falha no lote"):
                execute_load_step(registry, object(), "run", loader=loader)

        registry.fail_step.assert_called_once_with("run", "load_empenhos", "falha no lote")
        registry.complete_step.assert_not_called()


class EmbeddingsStepTests(unittest.TestCase):
    def test_embeddings_require_load_and_use_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            reduced = Path(temporary) / "reduced.npy"
            reduced.write_bytes(b"projecoes")
            registry = MagicMock()
            registry.get_run.return_value = {
                "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
                "parameters": {
                    "model": "modelo-teste",
                    "model_revision": "rev-a",
                    "embedding_batch_size": 32,
                    "reduced_embeds": str(reduced),
                    "reduced_embeds_sha256": hashlib.sha256(b"projecoes").hexdigest(),
                },
                "steps": [{"step_name": "load_empenhos", "status": "completed"}],
            }
            generator = MagicMock(return_value=12)

            engine = MagicMock()
            result = execute_embeddings_step(
                registry,
                engine,
                "run",
                generator=generator,
            )

        arguments = generator.call_args.args[0]
        self.assertIn("--schema", arguments)
        self.assertIn("pipeline_20260927t143500z_a81f6c2d", arguments)
        self.assertIn("modelo-teste", arguments)
        self.assertEqual(arguments[arguments.index("--model-revision") + 1], "rev-a")
        self.assertEqual(arguments[arguments.index("--batch-size") + 1], "32")
        self.assertEqual(result["output_count"], 12)
        statements = "\n".join(
            str(call.args[0])
            for call in engine.begin.return_value.__enter__.return_value.execute.call_args_list
        )
        self.assertIn("idx_empenho_embeddings_cosine", statements)
        self.assertIn("ANALYZE", statements)
        checkpoint = generator.call_args.kwargs["checkpoint"]
        checkpoint.complete("lote", 4, 4)
        registry.complete_work_unit.assert_called_once_with(
            "run", "generate_embeddings", "lote", 4, 4
        )
        registry.complete_step.assert_called_once()
        registry.fail_step.assert_not_called()

    def test_embeddings_reject_incomplete_load(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "parameters": {},
            "steps": [{"step_name": "load_empenhos", "status": "failed"}],
        }
        with self.assertRaisesRegex(RuntimeError, "carga de empenhos"):
            execute_embeddings_step(registry, object(), "run", generator=MagicMock())
        registry.start_step.assert_not_called()

    def test_embeddings_reject_changed_reduced_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            reduced = Path(temporary) / "reduced.npy"
            reduced.write_bytes(b"novo")
            registry = MagicMock()
            registry.get_run.return_value = {
                "parameters": {
                    "reduced_embeds": str(reduced),
                    "reduced_embeds_sha256": hashlib.sha256(b"antigo").hexdigest(),
                },
                "steps": [{"step_name": "load_empenhos", "status": "completed"}],
            }
            with self.assertRaisesRegex(RuntimeError, "ausente ou foi alterado"):
                execute_embeddings_step(registry, object(), "run", generator=MagicMock())
        registry.start_step.assert_not_called()


class DistancesStepTests(unittest.TestCase):
    def test_distances_use_manifest_parameters_and_registry_checkpoint(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "parameters": {
                "years": [2019, 2020],
                "distance_batch_size": 200,
                "distance_block_size": 20,
                "distance_window_days": 60,
            },
            "steps": [{"step_name": "generate_embeddings", "status": "completed"}],
        }
        generator = MagicMock(return_value={"status": "completed", "output_count": 8})

        result = execute_distances_step(registry, object(), "run", generator=generator)

        arguments = generator.call_args.args[0]
        self.assertIn("pipeline_20260927t143500z_a81f6c2d", arguments)
        self.assertIn("2019", arguments)
        self.assertIn("2020", arguments)
        self.assertIn("60", arguments)
        checkpoint = generator.call_args.kwargs["checkpoint"]
        checkpoint.start("grupo")
        registry.start_work_unit.assert_called_once_with(
            "run", "generate_distances", "grupo"
        )
        registry.complete_step.assert_called_once()
        self.assertEqual(result["output_count"], 8)

    def test_distances_reject_incomplete_embeddings(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "parameters": {"years": [2020]},
            "steps": [{"step_name": "generate_embeddings", "status": "failed"}],
        }
        with self.assertRaisesRegex(RuntimeError, "embeddings"):
            execute_distances_step(registry, object(), "run", generator=MagicMock())
        registry.start_step.assert_not_called()


class ViewsStepTests(unittest.TestCase):
    def test_materialized_view_is_created_inside_staging(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "steps": [{"step_name": "generate_embeddings", "status": "completed"}],
        }
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one.return_value = 12

        result = execute_views_step(registry, engine, "run")

        statements = "\n".join(str(call.args[0]) for call in connection.execute.call_args_list)
        self.assertIn("CREATE MATERIALIZED VIEW", statements)
        self.assertIn('"pipeline_20260927t143500z_a81f6c2d".empenhos_por_ano', statements)
        self.assertNotIn("public.empenhos_por_ano", statements)
        self.assertEqual(result["output_count"], 12)
        registry.complete_step.assert_called_once()


class GroupsStepTests(unittest.TestCase):
    def test_groups_are_written_to_run_directory_and_registered(self):
        with tempfile.TemporaryDirectory() as temporary:
            artifacts = Path(temporary) / "artifacts"
            registry = MagicMock()
            registry.get_run.return_value = {
                "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
                "parameters": {
                    "years": [2020],
                    "filter_nature": False,
                    "fraud_value_threshold": 9000,
                    "fraud_window_days": 45,
                    "fraud_similarity_threshold": 0.9,
                    "fraud_min_cluster": 4,
                    "fraud_jobs": 2,
                },
                "steps": [{"step_name": "generate_distances", "status": "completed"}],
            }
            registry.work_unit_completed.return_value = False

            def generator(arguments, *, db_engine, output_dir):
                artifact = output_dir / "grupo_fracionamento_2020.parquet"
                artifact.parent.mkdir(parents=True, exist_ok=True)
                artifact.write_bytes(b"parquet")
                return {
                    "artifact": str(artifact),
                    "total_depois": 12,
                    "linhas_resultado": 7,
                }

            with patch("pipeline.runner.persist_indicator_snapshot") as persist:
                result = execute_groups_step(
                    registry, object(), "run", run_dir=Path(temporary),
                    artifacts_dir=artifacts, generator=generator
                )

        registry.start_work_unit.assert_called_once_with(
            "run", "generate_fraud_groups", "2020"
        )
        registry.complete_work_unit.assert_called_once_with(
            "run", "generate_fraud_groups", "2020", 12, 7
        )
        registry.register_artifact.assert_called_once()
        persist.assert_called_once()
        self.assertEqual(
            registry.register_artifact.call_args.args[3],
            "artifacts/grupo_fracionamento_2020.parquet",
        )
        registry.complete_step.assert_called_once()
        self.assertEqual(result["output_count"], 7)

    def test_groups_reject_incomplete_distances(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "parameters": {"years": [2020]},
            "steps": [{"step_name": "generate_distances", "status": "failed"}],
        }
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "distâncias"):
                execute_groups_step(
                    registry,
                    object(),
                    "run",
                    run_dir=Path(temporary),
                    artifacts_dir=Path(temporary),
                    generator=MagicMock(),
                )
        registry.start_step.assert_not_called()


class VariabilityGeographyStepTests(unittest.TestCase):
    def test_variability_is_consolidated_by_year_and_checkpointed(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "source_sha256": "a" * 64,
            "parameters": {
                "years": [2020],
                "variability_min_group": 5,
                "variability_max_group": 50,
            },
            "steps": [{"step_name": "generate_embeddings", "status": "completed"}],
        }
        registry.work_unit_completed.return_value = False
        consolidator = MagicMock(return_value={
            "ano": 2020,
            "data_inicio": "2020-01-01",
            "data_fim": "2020-12-31",
            "municipios": 2,
            "empenhos_analisados": 11,
            "parametros": {"min_n": 5, "max_n": 50},
        })

        with patch("pipeline.runner.persist_indicator_snapshot") as persist:
            result = execute_variability_geography_step(
                registry,
                object(),
                "run",
                geojson_path=Path("municipios.geojson"),
                aliases_path=Path("aliases.json"),
                consolidator=consolidator,
            )

        consolidator.assert_called_once()
        self.assertEqual(consolidator.call_args.kwargs["min_n"], 5)
        self.assertEqual(consolidator.call_args.kwargs["max_n"], 50)
        persist.assert_called_once()
        self.assertEqual(persist.call_args.kwargs["indicator"], "variabilidade")
        registry.complete_work_unit.assert_called_once_with(
            "run", "generate_variability_geography", "2020", 11, 2
        )
        self.assertEqual(result["output_count"], 2)

    def test_variability_requires_embeddings(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "parameters": {"years": [2020]},
            "steps": [{"step_name": "generate_embeddings", "status": "failed"}],
        }
        with self.assertRaisesRegex(RuntimeError, "embeddings"):
            execute_variability_geography_step(
                registry,
                object(),
                "run",
                geojson_path=Path("municipios.geojson"),
                aliases_path=Path("aliases.json"),
                consolidator=MagicMock(),
            )
        registry.start_step.assert_not_called()


class OverpriceGeographyStepTests(unittest.TestCase):
    @patch("pipeline.runner.persist_indicator_snapshot")
    def test_overprice_is_consolidated_by_year_and_checkpointed(self, persist):
        registry = MagicMock()
        registry.get_run.return_value = {
            "source_sha256": "a" * 64,
            "staging_schema": "pipeline_20260927t143500z_a81f6c2d",
            "parameters": {"years": [2020]},
            "steps": [{"step_name": "generate_embeddings", "status": "completed"}],
        }
        registry.work_unit_completed.return_value = False
        consolidator = MagicMock(return_value={
            "pivos_elegiveis": 25,
            "pivos_amostra_suficiente": 20,
            "sinalizacoes": 2,
            "municipios": 1,
            "data_inicio": "2020-01-01",
            "data_fim": "2020-12-31",
        })

        result = execute_overprice_geography_step(
            registry,
            object(),
            "run",
            geojson_path=Path("municipios.geojson"),
            aliases_path=Path("aliases.json"),
            consolidator=consolidator,
        )

        self.assertEqual(consolidator.call_args.kwargs["min_sample"], 20)
        self.assertEqual(consolidator.call_args.kwargs["reference_limit"], 200)
        self.assertEqual(persist.call_args.kwargs["indicator"], "sobrepreco")
        registry.complete_work_unit.assert_called_once_with(
            "run", "generate_overprice_geography", "2020", 25, 1
        )
        self.assertEqual(result["output_count"], 1)


class ValidationStepTests(unittest.TestCase):
    def test_valid_report_is_registered_and_run_is_marked_validated(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "run_id": "run",
            "parameters": {"years": [2020]},
            "steps": [
                {"step_name": "generate_variability_geography", "status": "completed"},
                {"step_name": "generate_overprice_geography", "status": "completed"},
            ],
        }
        report = {"valid": True, "errors": [], "artifacts": {"2020": {}}}
        validator = MagicMock(return_value=report)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = execute_validation_step(
                registry,
                object(),
                "run",
                run_dir=root,
                report_path=root / "validation_report.json",
                artifacts_dir=root / "artifacts",
                geojson_path=root / "municipios.geojson",
                aliases_path=root / "aliases.json",
                validator=validator,
            )
            stored = json.loads((root / "validation_report.json").read_text())

        self.assertTrue(stored["valid"])
        self.assertEqual(result, report)
        registry.register_artifact.assert_called_once()
        self.assertEqual(
            registry.register_artifact.call_args.args[3],
            "validation_report.json",
        )
        registry.complete_step.assert_called_once()
        registry.mark_validated.assert_called_once_with("run")
        registry.fail_step.assert_not_called()

    def test_invalid_report_is_preserved_and_step_fails(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "run_id": "run",
            "parameters": {"years": [2020]},
            "steps": [
                {"step_name": "generate_variability_geography", "status": "completed"},
                {"step_name": "generate_overprice_geography", "status": "completed"},
            ],
        }
        validator = MagicMock(return_value={
            "valid": False,
            "errors": ["checksum divergente"],
            "artifacts": {},
        })
        with tempfile.TemporaryDirectory() as temporary:
            report_path = Path(temporary) / "validation_report.json"
            with self.assertRaisesRegex(RuntimeError, "checksum divergente"):
                execute_validation_step(
                    registry,
                    object(),
                    "run",
                    run_dir=Path(temporary),
                    report_path=report_path,
                    artifacts_dir=Path(temporary) / "artifacts",
                    geojson_path=Path(temporary) / "municipios.geojson",
                    aliases_path=Path(temporary) / "aliases.json",
                    validator=validator,
                )
            self.assertFalse(json.loads(report_path.read_text())["valid"])

        registry.register_artifact.assert_called_once()
        registry.fail_step.assert_called_once()
        registry.complete_step.assert_not_called()
        registry.mark_validated.assert_not_called()

    def test_report_serializes_datetime_values(self):
        registry = MagicMock()
        registry.get_run.return_value = {
            "run_id": "run",
            "parameters": {"years": [2020]},
            "steps": [
                {"step_name": "generate_variability_geography", "status": "completed"},
                {"step_name": "generate_overprice_geography", "status": "completed"},
            ],
        }
        processed_at = datetime(2026, 10, 11, 18, 54, 22, tzinfo=timezone.utc)
        report = {
            "valid": True,
            "errors": [],
            "artifacts": {},
            "processed_at": processed_at,
        }

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = execute_validation_step(
                registry,
                object(),
                "run",
                run_dir=root,
                report_path=root / "validation_report.json",
                artifacts_dir=root / "artifacts",
                geojson_path=root / "municipios.geojson",
                aliases_path=root / "aliases.json",
                validator=MagicMock(return_value=report),
            )
            stored = json.loads((root / "validation_report.json").read_text())

        self.assertEqual(stored["processed_at"], processed_at.isoformat())
        self.assertEqual(result, report)


class OrchestrationTests(unittest.TestCase):
    def test_resume_executes_only_missing_steps_in_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entrada.parquet"
            source.write_bytes(b"entrada")
            statuses = {
                "load_empenhos": "completed",
                "generate_embeddings": "completed",
                "refresh_materialized_views": "pending",
                "generate_distances": "failed",
                "generate_fraud_groups": "pending",
                "generate_variability_geography": "pending",
                "generate_overprice_geography": "pending",
                "validate_artifacts": "pending",
                "activate_generation": "pending",
            }
            run = {
                "run_id": "run",
                "status": "failed",
                "source_path": str(source),
                "source_sha256": hashlib.sha256(b"entrada").hexdigest(),
                "code_revision": None,
                "code_dirty": None,
                "parameters": {},
            }
            registry = MagicMock()

            def current_run(_run_id):
                return {
                    **run,
                    "steps": [
                        {"step_name": name, "status": status}
                        for name, status in statuses.items()
                    ],
                }

            registry.get_run.side_effect = current_run
            registry.skip_step.side_effect = lambda *_: statuses.__setitem__(
                "refresh_materialized_views", "skipped"
            )
            registry.activate_generation.side_effect = lambda *_: (
                statuses.__setitem__("activate_generation", "completed"),
                run.__setitem__("status", "active"),
            )
            calls = []

            def complete(name):
                def callback(*_args, **_kwargs):
                    calls.append(name)
                    statuses[name] = "completed"
                    if name == "validate_artifacts":
                        run["status"] = "validated"
                return callback

            components = {
                "load": MagicMock(), "embeddings": MagicMock(),
                "distances": MagicMock(), "groups": MagicMock(),
                "variability_geography": MagicMock(),
                "overprice_geography": MagicMock(),
                "validator": MagicMock(),
            }
            with (
                patch("pipeline.__main__.execute_views_step", side_effect=complete("refresh_materialized_views")),
                patch("pipeline.__main__.execute_distances_step", side_effect=complete("generate_distances")),
                patch("pipeline.__main__.execute_groups_step", side_effect=complete("generate_fraud_groups")),
                patch("pipeline.__main__.execute_variability_geography_step", side_effect=complete("generate_variability_geography")),
                patch("pipeline.__main__.execute_overprice_geography_step", side_effect=complete("generate_overprice_geography")),
                patch("pipeline.__main__.execute_validation_step", side_effect=complete("validate_artifacts")),
                patch("pipeline.__main__.ensure_application_model"),
            ):
                result = orchestrate_run(
                    registry, object(), "run", root, components=components
                )

        self.assertEqual(calls, [
            "refresh_materialized_views", "generate_distances",
            "generate_fraud_groups", "generate_variability_geography",
            "generate_overprice_geography",
            "validate_artifacts"
        ])
        self.assertEqual(result["status"], "active")
        registry.recover_interrupted_steps.assert_called_once_with("run")
        registry.activate_generation.assert_called_once_with("run")
        components["load"].assert_not_called()
        components["embeddings"].assert_not_called()

if __name__ == "__main__":
    unittest.main()
