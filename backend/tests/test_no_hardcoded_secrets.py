from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_secrets import (
    default_scan_root,
    scan_file,
    scan_repository,
    tracked_files,
)


class SecretScanningTests(unittest.TestCase):
    def test_literal_api_key_is_reported_without_returning_its_value(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "unsafe.py"
            value = "production-" + "credential-value"
            path.write_text(f'API_KEY = "{value}"\n', encoding="utf-8")
            self.assertEqual(scan_file(path), [1])

    def test_placeholder_is_allowed(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "example.py"
            path.write_text('API_KEY = "<configure-no-ambiente>"\n', encoding="utf-8")
            self.assertEqual(scan_file(path), [])

    def test_repository_scan_falls_back_to_source_tree_without_git(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "safe.py"
            source.write_text('API_KEY = "<configure-no-ambiente>"\n', encoding="utf-8")
            ignored = root / "__pycache__" / "unsafe.py"
            ignored.parent.mkdir()
            credential = "production-" + "credential"
            variable = "API" + "_KEY"
            ignored.write_text(f'{variable} = "{credential}"\n', encoding="utf-8")

            with patch("scripts.check_secrets.subprocess.run", side_effect=FileNotFoundError):
                self.assertEqual(tracked_files(root), [source])
                self.assertEqual(scan_repository(root), [])

    def test_tracked_source_has_no_literal_credentials(self):
        root = default_scan_root()
        findings = scan_repository(root)
        self.assertEqual(findings, [], f"Credenciais literais encontradas: {findings}")


if __name__ == "__main__":
    unittest.main()
