import argparse
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generate_distances as generation


def arguments(**overrides):
    values = {
        "schema": "pipeline_run",
        "anos": [2020],
        "skip_backfill_ids": True,
        "limite_grupo": None,
        "batch_size": 100,
        "block_size": 2,
        "janela_dias": None,
        "debug": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class DistanceMathTests(unittest.TestCase):
    def test_block_generation_returns_upper_triangle_once(self):
        vectors = np.eye(3, dtype=np.float32)
        pairs = list(generation.gerar_pares_em_blocos(vectors, block_size=2))
        self.assertEqual([(first, second) for first, second, _ in pairs], [(0, 1), (0, 2), (1, 2)])

    def test_group_key_is_stable_and_unambiguous(self):
        self.assertEqual(
            generation.group_key(2020, "MUNICÍPIO", 12, "MATERIAL"),
            '[2020,"MUNICÍPIO",12,"MATERIAL"]',
        )

    def test_invalid_schema_is_rejected(self):
        with self.assertRaises(ValueError):
            generation.table("public;drop", "empenho_distancias")


class DistanceCheckpointTests(unittest.TestCase):
    def test_completed_group_is_skipped_and_pending_group_is_rebuilt(self):
        groups = pd.DataFrame([
            {"ente": "A", "idunid": 1, "elemdespesatce": "X"},
            {"ente": "B", "idunid": 2, "elemdespesatce": "Y"},
        ])
        checkpoint = MagicMock()
        checkpoint.is_completed.side_effect = [True, False]
        with (
            patch.object(generation, "validar_schema"),
            patch.object(generation, "list_groups", return_value=groups),
            patch.object(generation, "delete_group") as delete,
            patch.object(generation, "process_group", return_value=(3, 3)) as process,
        ):
            result = generation.run_generation(arguments(), object(), checkpoint)

        delete.assert_called_once()
        process.assert_called_once()
        checkpoint.start.assert_called_once()
        checkpoint.complete.assert_called_once()
        self.assertEqual(result["groups_skipped"], 1)
        self.assertEqual(result["groups_completed"], 1)
        self.assertEqual(result["output_count"], 3)

    def test_failed_group_is_marked_for_safe_retry(self):
        groups = pd.DataFrame([
            {"ente": "A", "idunid": 1, "elemdespesatce": "X"},
        ])
        checkpoint = MagicMock()
        checkpoint.is_completed.return_value = False
        with (
            patch.object(generation, "validar_schema"),
            patch.object(generation, "list_groups", return_value=groups),
            patch.object(generation, "delete_group"),
            patch.object(generation, "process_group", side_effect=RuntimeError("falha")),
        ):
            with self.assertRaisesRegex(RuntimeError, "falha"):
                generation.run_generation(arguments(), object(), checkpoint)

        checkpoint.fail.assert_called_once()
        checkpoint.complete.assert_not_called()

    def test_injected_engine_is_not_disposed(self):
        engine = MagicMock()
        with patch.object(generation, "run_generation", return_value={"status": "completed"}):
            generation.main(["--anos", "2020", "--schema", "pipeline_run"], db_engine=engine)
        engine.dispose.assert_not_called()


if __name__ == "__main__":
    unittest.main()
