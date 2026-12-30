from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT_DIR / "HandwritePy.spec"
WORKFLOW_PATH = ROOT_DIR / ".github" / "workflows" / "release.yml"
VERIFIER_PATH = ROOT_DIR / "scripts" / "verify_release_exe.py"


def _load_verifier() -> Any:
    spec = importlib.util.spec_from_file_location("verify_release_exe", VERIFIER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _execute_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str | None
) -> dict[str, Any]:
    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_all = lambda _name: ([], [], [])
    utils = types.ModuleType("PyInstaller.utils")
    pyinstaller = types.ModuleType("PyInstaller")
    monkeypatch.setitem(sys.modules, "PyInstaller", pyinstaller)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", utils)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)

    if channel is None:
        monkeypatch.delenv("HANDWRITE_BUILD_CHANNEL", raising=False)
    else:
        monkeypatch.setenv("HANDWRITE_BUILD_CHANNEL", channel)

    analysis = lambda *_args, **_kwargs: types.SimpleNamespace(
        pure=[], scripts=[], binaries=[], datas=[]
    )
    namespace: dict[str, Any] = {
        "SPECPATH": str(tmp_path),
        "Analysis": analysis,
        "PYZ": lambda *_args, **_kwargs: object(),
        "EXE": lambda *_args, **_kwargs: object(),
    }
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), namespace)
    return namespace


@pytest.mark.parametrize("channel", ["github", "itch"])
def test_spec_writes_channel_metadata_under_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str
) -> None:
    namespace = _execute_spec(tmp_path, monkeypatch, f"  {channel.upper()}  ")

    channel_path = tmp_path / "build" / "_channel.json"
    assert json.loads(channel_path.read_text(encoding="utf-8")) == {"channel": channel}
    assert (str(channel_path), ".") in namespace["datas"]
    assert not (tmp_path / "_channel.json").exists()


@pytest.mark.parametrize("channel", [None, "  "])
def test_spec_omits_channel_metadata_when_channel_is_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str | None
) -> None:
    namespace = _execute_spec(tmp_path, monkeypatch, channel)

    assert not (tmp_path / "build" / "_channel.json").exists()
    assert not any(
        str(source).endswith("_channel.json") for source, _ in namespace["datas"]
    )
    assert not (tmp_path / "_channel.json").exists()


def test_spec_rejects_invalid_channel_before_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="HANDWRITE_BUILD_CHANNEL"):
        _execute_spec(tmp_path, monkeypatch, "store")

    assert not (tmp_path / "_channel.json").exists()
    assert not (tmp_path / "build" / "_channel.json").exists()


@pytest.fixture
def verifier() -> Any:
    return _load_verifier()


@pytest.fixture
def fake_archive(monkeypatch: pytest.MonkeyPatch, verifier: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "channel": {"channel": "github"},
        "carchive": ["_channel.json", "pypdfium2_raw/pdfium.dll", "PYZ.pyz"],
        "pyz": [],
    }

    class FakePyzArchive:
        def __init__(self) -> None:
            self.toc = {name: None for name in state["pyz"]}

    class FakeCArchive:
        def __init__(self, _filename: str) -> None:
            self.toc = {name: None for name in state["carchive"]}

        def extract(self, name: str) -> bytes:
            assert name == "_channel.json"
            return json.dumps(state["channel"]).encode("utf-8")

        def open_embedded_archive(self, name: str) -> FakePyzArchive:
            assert name == "PYZ.pyz"
            return FakePyzArchive()

    monkeypatch.setattr(verifier, "CArchiveReader", FakeCArchive)
    return state


def _write_exe(tmp_path: Path) -> Path:
    exe_path = tmp_path / "HandwritePy.exe"
    exe_path.write_bytes(b"MZtest executable")
    return exe_path


def test_verifier_accepts_matching_archive_and_checksum(
    tmp_path: Path, verifier: Any, fake_archive: dict[str, Any]
) -> None:
    exe_path = _write_exe(tmp_path)
    checksum = hashlib.sha256(exe_path.read_bytes()).hexdigest()
    checksums_path = tmp_path / "SHA256SUMS.txt"
    checksums_path.write_text(f"{checksum}  HandwritePy.exe\n", encoding="utf-8")

    result = verifier.verify_exe(exe_path, "github", checksums_path)

    assert result["channel"] == "github"
    assert result["sha256"] == checksum
    assert result["pdfium_dll"] is True


def test_verifier_rejects_wrong_channel(
    tmp_path: Path, verifier: Any, fake_archive: dict[str, Any]
) -> None:
    fake_archive["channel"] = {"channel": "itch"}

    with pytest.raises(verifier.ReleaseVerificationError, match="channel"):
        verifier.verify_exe(_write_exe(tmp_path), "github")


def test_verifier_rejects_missing_channel(
    tmp_path: Path, verifier: Any, fake_archive: dict[str, Any]
) -> None:
    fake_archive["carchive"].remove("_channel.json")

    with pytest.raises(verifier.ReleaseVerificationError, match="_channel.json"):
        verifier.verify_exe(_write_exe(tmp_path), "github")


def test_verifier_rejects_missing_pdfium(
    tmp_path: Path, verifier: Any, fake_archive: dict[str, Any]
) -> None:
    fake_archive["carchive"].remove("pypdfium2_raw/pdfium.dll")

    with pytest.raises(verifier.ReleaseVerificationError, match="pdfium.dll"):
        verifier.verify_exe(_write_exe(tmp_path), "github")


@pytest.mark.parametrize("forbidden", ["pymupdf", "fitz"])
@pytest.mark.parametrize("archive_kind", ["carchive", "pyz"])
def test_verifier_rejects_forbidden_archive_entries(
    tmp_path: Path,
    verifier: Any,
    fake_archive: dict[str, Any],
    forbidden: str,
    archive_kind: str,
) -> None:
    fake_archive[archive_kind].append(f"package/{forbidden}/module.py")

    with pytest.raises(verifier.ReleaseVerificationError, match="Forbidden"):
        verifier.verify_exe(_write_exe(tmp_path), "github")


def test_verifier_rejects_divergent_checksum_manifest(
    tmp_path: Path, verifier: Any, fake_archive: dict[str, Any]
) -> None:
    exe_path = _write_exe(tmp_path)
    checksums_path = tmp_path / "SHA256SUMS.txt"
    checksums_path.write_text(f"{'0' * 64}  HandwritePy.exe\n", encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="Checksum manifest"):
        verifier.verify_exe(exe_path, "github", checksums_path)


def test_release_workflow_contract() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    build = workflow.split("  build:\n", 1)[1].split("\n  publish:\n", 1)[0]
    publish = workflow.split("\n  publish:\n", 1)[1]

    assert 'python-version: "3.12"' in build
    assert "python scripts/gen_third_party_notices.py --check" in build
    assert "run: python scripts/build_store.py" in build
    assert "python -m PyInstaller" not in build
    assert "scripts/verify_release_exe.py" not in build
    assert "name: HandwritePy-itch-windows" in build
    assert "path: dist/HandwritePy/" in build
    assert "run: pytest tests -q" in build
    assert build.index("run: pytest tests -q") < build.index(
        "run: python scripts/build_store.py"
    )
    assert "https://mkdv.itch.io/handwritepy" in publish
    assert "HandwritePy-itch-windows" not in publish
    assert "python scripts/bump_version.py --check" in build


def test_github_release_does_not_publish_binary_assets() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    release_commands = re.findall(r"^\s*gh release (?:create|upload|edit)\b.*$", workflow, re.MULTILINE)

    assert release_commands
    assert not any(
        re.search(r"HandwritePy\.exe|SHA256SUMS\.txt", command, re.IGNORECASE)
        for command in release_commands
    )
    assert not re.search(r"^\s*gh release upload\b", workflow, re.MULTILINE)


def test_butler_push_uses_itch_windows_channel_and_tag_version() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    build = workflow.split("  build:\n", 1)[1].split("\n  publish:\n", 1)[0]
    butler_step = build.split("- name: Push Windows build to itch.io\n", 1)[1].split(
        "\n      - name:", 1
    )[0]

    if_line = re.search(r"^\s*if:.*$", butler_step, re.MULTILINE)
    assert if_line is not None
    assert if_line.group().strip() == "if: startsWith(github.ref, 'refs/tags/v')"
    run_script = butler_step.split("        run: |\n", 1)[1]
    assert run_script.lstrip().startswith(
        "if ([string]::IsNullOrWhiteSpace($env:BUTLER_API_KEY)) {"
    )
    assert "exit 0" in run_script
    assert "BUTLER_API_KEY: ${{ secrets.BUTLER_API_KEY }}" in butler_step
    assert "mkdv/handwritepy:windows" in butler_step
    assert "mkdv13/" not in butler_step
    assert "--userversion $tagVersion" in butler_step
    assert "$env:RELEASE_REF -replace '^refs/tags/v', ''" in butler_step
    assert "& $butler.FullName push 'dist/HandwritePy' " in butler_step


def test_release_workflow_uses_active_butler_domain() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")

    assert "broth.itch.zone" in workflow
    assert "broth.itch.ovh" not in workflow


def test_itch_artifact_includes_hidden_files() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    build = workflow.split("  build:\n", 1)[1].split("\n  publish:\n", 1)[0]
    artifact_step = build.split(
        "- name: Upload Windows build artifact\n", 1
    )[1].split("\n      - name:", 1)[0]

    assert "include-hidden-files: true" in artifact_step
