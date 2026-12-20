from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bootstrap_admin


class CredentialValidationTests(unittest.TestCase):
    def test_normalizes_valid_username(self):
        username = bootstrap_admin.validate_credentials(
            "  administrador  ", "senha-segura-123", "senha-segura-123"
        )
        self.assertEqual(username, "administrador")

    def test_rejects_short_or_mismatched_password(self):
        with self.assertRaisesRegex(ValueError, "12 caracteres"):
            bootstrap_admin.validate_credentials("admin", "curta", "curta")
        with self.assertRaisesRegex(ValueError, "não coincidem"):
            bootstrap_admin.validate_credentials(
                "admin", "senha-segura-123", "senha-diferente-123"
            )


class BootstrapTests(unittest.TestCase):
    def test_creates_first_admin_without_persisting_plaintext_password(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        count_result = MagicMock()
        count_result.scalar_one.return_value = 0
        role_result = MagicMock()
        role_result.scalar_one_or_none.return_value = 4
        user_result = MagicMock()
        user_result.scalar_one.return_value = 7
        connection.execute.side_effect = [
            MagicMock(),
            count_result,
            role_result,
            user_result,
            MagicMock(),
            MagicMock(),
        ]

        with patch.object(bootstrap_admin, "hash_password", return_value="hash-seguro"):
            user_id = bootstrap_admin.bootstrap_first_admin(
                engine, "admin", "senha-segura-123"
            )

        self.assertEqual(user_id, 7)
        all_parameters = [
            call.args[1]
            for call in connection.execute.call_args_list
            if len(call.args) > 1
        ]
        self.assertTrue(
            any(parameters.get("password_hash") == "hash-seguro" for parameters in all_parameters)
        )
        self.assertFalse(
            any("senha-segura-123" in parameters.values() for parameters in all_parameters)
        )

    def test_refuses_bootstrap_when_any_user_exists(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        count_result = MagicMock()
        count_result.scalar_one.return_value = 1
        connection.execute.side_effect = [MagicMock(), count_result]

        with (
            patch.object(bootstrap_admin, "hash_password") as hash_password,
            self.assertRaisesRegex(RuntimeError, "já existe usuário"),
        ):
            bootstrap_admin.bootstrap_first_admin(
                engine, "admin", "senha-segura-123"
            )
        hash_password.assert_not_called()


if __name__ == "__main__":
    unittest.main()
