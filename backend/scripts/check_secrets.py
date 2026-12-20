"""Detecta atribuições literais de credenciais em arquivos versionados."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess


SCANNED_SUFFIXES = {
    ".cfg",
    ".env",
    ".ini",
    ".js",
    ".json",
    ".md",
    ".py",
    ".sh",
    ".toml",
    ".ts",
    ".tsx",
    ".tex",
    ".yaml",
    ".yml",
}
SCANNED_NAMES = {"Dockerfile", "Caddyfile"}
ASSIGNMENT = re.compile(
    r"(?i)\b(?:api[_-]?key|client[_-]?secret|access[_-]?token|password)\b"
    r"\s*[:=]\s*[\"']([^\"']{8,})[\"']"
)
PORTAL_HEADER = re.compile(
    r"(?i)[\"']chave-api-dados[\"']\s*:\s*[\"']([^\"']+)[\"']"
)
ALLOWED_PREFIXES = (
    "<",
    "${",
    "change-me",
    "changeme",
    "dev-secret",
    "dummy",
    "example",
    "fake",
    "new-password",
    "test",
)
EXCLUDED_DIRECTORIES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}


def default_scan_root() -> Path:
    packaged_backend = Path(__file__).resolve().parents[1]
    repository = packaged_backend.parent
    return repository if (repository / "backend").is_dir() else packaged_backend


def _filesystem_source_files(root: Path) -> list[Path]:
    files = []
    for directory, directory_names, file_names in os.walk(root):
        directory_names[:] = [
            name for name in directory_names if name not in EXCLUDED_DIRECTORIES
        ]
        current = Path(directory)
        for name in file_names:
            path = current / name
            if path.suffix.lower() in SCANNED_SUFFIXES or path.name in SCANNED_NAMES:
                files.append(path)
    return sorted(files)


def tracked_files(root: Path) -> list[Path]:
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            check=False,
            capture_output=True,
        )
    except OSError:
        return _filesystem_source_files(root)
    if completed.returncode != 0:
        return _filesystem_source_files(root)
    return [root / value.decode() for value in completed.stdout.split(b"\0") if value]


def _is_allowed(value: str) -> bool:
    normalized = value.strip().casefold()
    return not normalized or normalized.startswith(ALLOWED_PREFIXES) or set(normalized) <= {"*"}


def scan_file(path: Path) -> list[int]:
    if path.suffix.lower() not in SCANNED_SUFFIXES and path.name not in SCANNED_NAMES:
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []

    findings = []
    for number, line in enumerate(lines, 1):
        values = [match.group(1) for match in ASSIGNMENT.finditer(line)]
        values.extend(match.group(1) for match in PORTAL_HEADER.finditer(line))
        if any(not _is_allowed(value) for value in values):
            findings.append(number)
    return findings


def scan_repository(root: Path) -> list[tuple[Path, int]]:
    findings = []
    for path in tracked_files(root):
        findings.extend((path.relative_to(root), line) for line in scan_file(path))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_scan_root())
    args = parser.parse_args(argv)
    findings = scan_repository(args.root.resolve())
    for path, line in findings:
        print(f"{path}:{line}: possível credencial literal")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
