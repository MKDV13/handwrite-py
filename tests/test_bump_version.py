from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COPIED_PATHS = (
    "scripts/bump_version.py",
    "src/handwrite/__init__.py",
    "ui/index.html",
    "ui/js/app.js",
    "ui/js/settings.js",
    "README.md",
    "docs/README.en.md",
    "docs/README.es.md",
    "docs/README.fr.md",
    "docs/README.ru.md",
)


@pytest.fixture
def copied_repository(tmp_path: Path) -> Path:
    for relative_path in COPIED_PATHS:
        source = REPOSITORY_ROOT / relative_path
        destination = tmp_path / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    return tmp_path


def run_bump(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "scripts/bump_version.py"), *arguments],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )


def fixture_version(root: Path) -> str:
    init_path = root / "src/handwrite/__init__.py"
    match = re.search(
        r'(?m)^__version__\s*=\s*"([^"]+)"$', init_path.read_text(encoding="utf-8")
    )
    assert match is not None
    return match.group(1)


def test_check_accepts_consistent_versions(copied_repository: Path) -> None:
    result = run_bump(copied_repository, "--check")

    assert result.returncode == 0, result.stderr
    assert fixture_version(copied_repository) in result.stdout


def test_check_rejects_a_divergent_version(copied_repository: Path) -> None:
    current_version = fixture_version(copied_repository)
    divergent_version = "0.0.0" if current_version != "0.0.0" else "0.0.1"
    settings_path = copied_repository / "ui/js/settings.js"
    settings_path.write_text(
        settings_path.read_text(encoding="utf-8").replace(
            f"v{current_version}", f"v{divergent_version}"
        ),
        encoding="utf-8",
    )

    result = run_bump(copied_repository, "--check")

    assert result.returncode != 0
    assert "Version references differ" in result.stderr


def test_bump_updates_all_anchors_and_preserves_omr_history(
    copied_repository: Path,
) -> None:
    history_before = {}
    for relative_path in COPIED_PATHS[5:]:
        path = copied_repository / relative_path
        content = path.read_text(encoding="utf-8")
        history_before[relative_path] = [
            line for line in content.splitlines() if "v1.0.x" in line or "v1.1.0" in line
        ]

    result = run_bump(copied_repository, "2.4.0-rc.1")

    assert result.returncode == 0, result.stderr
    check_result = run_bump(copied_repository, "--check")
    assert check_result.returncode == 0, check_result.stderr
    for relative_path, historical_lines in history_before.items():
        path = copied_repository / relative_path
        content = path.read_text(encoding="utf-8")
        assert [
            line
            for line in content.splitlines()
            if "v1.0.x" in line or "v1.1.0" in line
        ] == historical_lines
    assert "v2.4.0-rc.1" in (copied_repository / "README.md").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("version", ["1.2", "1.2.3+build", "01.2.3", "1.2.3-01"])
def test_rejects_invalid_versions_without_changes(
    copied_repository: Path, version: str
) -> None:
    before = {
        relative_path: (copied_repository / relative_path).read_bytes()
        for relative_path in COPIED_PATHS[1:]
    }

    result = run_bump(copied_repository, version)

    assert result.returncode != 0
    assert "Invalid version" in result.stderr
    assert {
        relative_path: (copied_repository / relative_path).read_bytes()
        for relative_path in COPIED_PATHS[1:]
    } == before
