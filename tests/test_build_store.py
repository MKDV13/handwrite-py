from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite  # noqa: E402

SCRIPT_PATH = ROOT_DIR / "scripts" / "build_store.py"
SPEC_PATH = ROOT_DIR / "HandwritePy.spec"
BUILD_BAT_PATH = ROOT_DIR / "build_exe.bat"


def _load_build_store() -> Any:
    spec = importlib.util.spec_from_file_location("build_store", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def build_store() -> Any:
    return _load_build_store()


def _make_valid_store_dir(root: Path) -> Path:
    package_dir = root / "HandwritePy"
    (package_dir / "_internal" / "pypdfium2_raw").mkdir(parents=True, exist_ok=True)
    (package_dir / "_internal" / "handwrite").mkdir(parents=True, exist_ok=True)
    (package_dir / "HandwritePy.exe").write_bytes(b"MZfake")
    (package_dir / "_internal" / "pypdfium2_raw" / "pdfium.dll").write_bytes(b"pdfium")
    channel_json = json.dumps({"channel": "itch"})
    (package_dir / "_internal" / "_channel.json").write_text(channel_json, encoding="utf-8")
    (package_dir / "_internal" / "handwrite" / "_channel.json").write_text(
        channel_json, encoding="utf-8"
    )
    (package_dir / ".itch.toml").write_text(
        '[[actions]]\nname = "play"\npath = "HandwritePy.exe"\n', encoding="utf-8"
    )
    (package_dir / "LICENSE.txt").write_text("MIT", encoding="utf-8")
    (package_dir / "THIRD_PARTY_NOTICES.txt").write_text("NOTICES", encoding="utf-8")
    return package_dir


def test_read_app_version_matches_package_version(build_store: Any) -> None:
    assert build_store.read_app_version() == handwrite.__version__


def test_write_version_info_generates_valid_pyinstaller_version_file(
    tmp_path: Path, build_store: Any
) -> None:
    version = build_store.read_app_version()
    output_path = build_store.write_version_info(tmp_path / "build", version)

    assert output_path == tmp_path / "build" / "version_info.txt"
    versioninfo = pytest.importorskip("PyInstaller.utils.win32.versioninfo")
    info = versioninfo.load_version_info_from_text_file(str(output_path))
    assert isinstance(info, versioninfo.VSVersionInfo)

    expected_tuple = build_store.parse_version_tuple(version)
    expected_packed = (
        (expected_tuple[0] << 16) | expected_tuple[1],
        (expected_tuple[2] << 16) | expected_tuple[3],
    )
    assert (info.ffi.fileVersionMS, info.ffi.fileVersionLS) == expected_packed
    assert (info.ffi.productVersionMS, info.ffi.productVersionLS) == expected_packed

    string_table = info.kids[0].kids[0]
    entries = {kid.name: kid.val for kid in string_table.kids}
    assert entries["CompanyName"] == "MKDV"
    assert entries["ProductName"] == "HandwritePy"
    assert entries["FileDescription"] == "HandwritePy"
    assert entries["OriginalFilename"] == "HandwritePy.exe"
    assert entries["FileVersion"] == version
    assert entries["ProductVersion"] == version
    assert "MKDV" in entries["LegalCopyright"]


def test_write_channel_file_writes_itch_json(tmp_path: Path, build_store: Any) -> None:
    output_path = build_store.write_channel_file(tmp_path / "store")
    assert output_path == tmp_path / "store" / "_channel.json"
    assert json.loads(output_path.read_text(encoding="utf-8")) == {"channel": "itch"}


def test_write_itch_toml_writes_play_action(tmp_path: Path, build_store: Any) -> None:
    output_path = build_store.write_itch_toml(tmp_path / "pkg")
    assert output_path == tmp_path / "pkg" / ".itch.toml"
    assert output_path.read_text(encoding="utf-8").strip() == (
        '[[actions]]\nname = "play"\npath = "HandwritePy.exe"'
    )


def test_build_pyinstaller_env_sets_store_variables(tmp_path: Path, build_store: Any) -> None:
    version_file = tmp_path / "version_info.txt"
    version_file.write_text("# stub\n", encoding="utf-8")
    env = build_store.build_pyinstaller_env(
        version_file=version_file,
        base_env={"HANDWRITE_BUILD_CHANNEL": "github", "KEEP_ME": "1"},
    )
    assert "HANDWRITE_BUILD_CHANNEL" not in env
    assert env["HANDWRITE_CHANNEL"] == "itch"
    assert env["HANDWRITE_BUILD_MODE"] == "onedir"
    assert env["HANDWRITE_VERSION_FILE"] == str(version_file.resolve())
    assert env["KEEP_ME"] == "1"


def test_verify_store_package_passes_on_valid_fake_dir(
    tmp_path: Path, build_store: Any
) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    summary = build_store.verify_store_package(package_dir)
    assert summary["channel"] == "itch"
    assert summary["pdfium_paths"] == ("_internal/pypdfium2_raw/pdfium.dll",)


def test_verify_store_package_fails_on_ffmpeg_dll(tmp_path: Path, build_store: Any) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    ffmpeg_dll = package_dir / "_internal" / "cv2" / "opencv_videoio_ffmpeg510_64.dll"
    ffmpeg_dll.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_dll.write_bytes(b"fake")

    with pytest.raises(build_store.StoreBuildVerificationError, match="ffmpeg"):
        build_store.verify_store_package(package_dir)


def test_verify_store_package_fails_on_mupdf_file(tmp_path: Path, build_store: Any) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    (package_dir / "_internal" / "libmupdf.dll").write_bytes(b"fake")

    with pytest.raises(build_store.StoreBuildVerificationError, match="mupdf"):
        build_store.verify_store_package(package_dir)


def test_verify_store_package_fails_when_notices_missing(
    tmp_path: Path, build_store: Any
) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    (package_dir / "THIRD_PARTY_NOTICES.txt").unlink()

    with pytest.raises(build_store.StoreBuildVerificationError, match="THIRD_PARTY_NOTICES.txt"):
        build_store.verify_store_package(package_dir)


def test_verify_store_package_fails_when_pdfium_missing(
    tmp_path: Path, build_store: Any
) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    (package_dir / "_internal" / "pypdfium2_raw" / "pdfium.dll").unlink()

    with pytest.raises(build_store.StoreBuildVerificationError, match="pdfium.dll"):
        build_store.verify_store_package(package_dir)


def test_verify_store_package_fails_on_wrong_channel(
    tmp_path: Path, build_store: Any
) -> None:
    package_dir = _make_valid_store_dir(tmp_path)
    (package_dir / "_internal" / "handwrite" / "_channel.json").write_text(
        json.dumps({"channel": "github"}), encoding="utf-8"
    )

    with pytest.raises(build_store.StoreBuildVerificationError, match="itch"):
        build_store.verify_store_package(package_dir)


def test_cli_skip_pyinstaller_assembles_and_verifies_in_tmp_path(
    tmp_path: Path, build_store: Any
) -> None:
    build_dir = tmp_path / "build" / "store"
    dist_dir = tmp_path / "dist"
    package_dir = dist_dir / "HandwritePy"
    (package_dir / "_internal" / "pypdfium2_raw").mkdir(parents=True, exist_ok=True)
    (package_dir / "HandwritePy.exe").write_bytes(b"MZfake")
    (package_dir / "_internal" / "pypdfium2_raw" / "pdfium.dll").write_bytes(b"pdfium")
    (package_dir / "_internal" / "_channel.json").write_text(
        json.dumps({"channel": "itch"}), encoding="utf-8"
    )

    exit_code = build_store.main(
        [
            "--build-dir",
            str(build_dir),
            "--dist-dir",
            str(dist_dir),
            "--skip-pyinstaller",
        ]
    )

    assert exit_code == 0
    assert (build_dir / "version_info.txt").is_file()
    assert json.loads((build_dir / "_channel.json").read_text(encoding="utf-8")) == {
        "channel": "itch"
    }
    assert (package_dir / "LICENSE.txt").is_file()
    assert (package_dir / ".itch.toml").is_file()
    assert (package_dir / "THIRD_PARTY_NOTICES.txt").is_file()
    assert not (dist_dir / "SHA256SUMS.txt").exists()
    assert not (package_dir / "SHA256SUMS.txt").exists()


def test_assemble_store_metadata_fails_if_notices_gate_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, build_store: Any
) -> None:
    package_dir = tmp_path / "HandwritePy"

    def fake_run(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="Disallowed GPL/AGPL"
        )

    monkeypatch.setattr(build_store.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Third-party license gate failed"):
        build_store.assemble_store_metadata(package_dir)


def test_spec_static_requirements_and_build_exe_bat() -> None:
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    assert "upx=False" in spec_text
    assert "upx=True" not in spec_text
    assert "console=False" in spec_text
    assert "opencv_videoio_ffmpeg" in spec_text
    assert "HANDWRITE_BUILD_MODE" in spec_text
    assert "COLLECT(" in spec_text
    assert "HANDWRITE_VERSION_FILE" in spec_text

    tree = ast.parse(spec_text, filename=str(SPEC_PATH))
    excludes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "Analysis":
                for kw in node.keywords:
                    if kw.arg == "excludes":
                        value = ast.literal_eval(kw.value)
                        excludes.update(str(item) for item in value)

    for expected_excluded in (
        "PIL._avif",
        "setuptools",
        "pkg_resources",
        "customtkinter",
        "tkinter",
        "darkdetect",
        "pymupdf",
        "fitz",
    ):
        assert expected_excluded in excludes, f"Missing {expected_excluded!r} in spec excludes"

    build_bat_text = BUILD_BAT_PATH.read_text(encoding="utf-8")
    assert "HandwritePy.spec" in build_bat_text


def test_spec_onedir_filters_binaries_and_passes_version_and_collect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = types.ModuleType("PyInstaller.utils.hooks")

    def fake_collect_all(name: str) -> tuple[list[Any], list[Any], list[str]]:
        if name == "webview":
            return (
                [],
                [],
                [
                    "webview.platforms.edgechromium",
                    "webview.platforms.winforms",
                    "webview.platforms.gtk",
                    "webview.platforms.cocoa",
                    "webview.platforms.android.app",
                ],
            )
        return ([], [], [])

    hooks.collect_all = fake_collect_all
    utils = types.ModuleType("PyInstaller.utils")
    pyinstaller = types.ModuleType("PyInstaller")
    monkeypatch.setitem(sys.modules, "PyInstaller", pyinstaller)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", utils)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)

    version_file = tmp_path / "version_info.txt"
    version_file.write_text("# version\n", encoding="utf-8")
    monkeypatch.setenv("HANDWRITE_BUILD_MODE", "onedir")
    monkeypatch.setenv("HANDWRITE_CHANNEL", "itch")
    monkeypatch.delenv("HANDWRITE_BUILD_CHANNEL", raising=False)
    monkeypatch.setenv("HANDWRITE_VERSION_FILE", str(version_file))

    injected_binaries = [
        ("cv2/opencv_videoio_ffmpeg510_64.dll", "src/opencv_videoio_ffmpeg510_64.dll", "BINARY"),
        ("PIL/_avif.cp315-win_amd64.pyd", "src/_avif.cp315-win_amd64.pyd", "BINARY"),
        (
            "webview/lib/runtimes/win-arm64/native/WebView2Loader.dll",
            "src/arm64/WebView2Loader.dll",
            "BINARY",
        ),
        (
            "webview/lib/runtimes/win-x86/native/WebView2Loader.dll",
            "src/x86/WebView2Loader.dll",
            "BINARY",
        ),
        ("webview/lib/WebBrowserInterop.x86.dll", "src/WebBrowserInterop.x86.dll", "BINARY"),
        (
            "webview/lib/runtimes/win-x64/native/WebView2Loader.dll",
            "src/x64/WebView2Loader.dll",
            "BINARY",
        ),
        (
            "webview/lib/Microsoft.Web.WebView2.Core.dll",
            "src/Microsoft.Web.WebView2.Core.dll",
            "BINARY",
        ),
        (
            "webview/lib/Microsoft.Web.WebView2.WinForms.dll",
            "src/Microsoft.Web.WebView2.WinForms.dll",
            "BINARY",
        ),
        ("webview/lib/WebBrowserInterop.x64.dll", "src/WebBrowserInterop.x64.dll", "BINARY"),
        ("pypdfium2_raw/pdfium.dll", "src/pdfium.dll", "BINARY"),
    ]
    injected_datas = [
        ("webview/lib/pywebview-android.jar", "src/pywebview-android.jar", "DATA"),
        ("webview/js/api.js", "src/webview/js/api.js", "DATA"),
    ]

    captured: dict[str, Any] = {}

    def fake_analysis(*_args: Any, **kwargs: Any) -> Any:
        captured["hiddenimports"] = list(kwargs.get("hiddenimports", []))
        return types.SimpleNamespace(
            pure=[],
            scripts=[],
            binaries=list(injected_binaries),
            datas=list(injected_datas),
        )

    def fake_exe(*_args: Any, **kwargs: Any) -> object:
        captured["exe_kwargs"] = kwargs
        return object()

    def fake_collect(*args: Any, **kwargs: Any) -> object:
        captured["collect_args"] = args
        captured["collect_kwargs"] = kwargs
        return object()

    namespace: dict[str, Any] = {
        "SPECPATH": str(tmp_path),
        "Analysis": fake_analysis,
        "PYZ": lambda *_args, **_kwargs: object(),
        "EXE": fake_exe,
        "COLLECT": fake_collect,
    }
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), namespace)

    assert captured["exe_kwargs"]["exclude_binaries"] is True
    assert captured["exe_kwargs"]["version"] == str(version_file)
    assert captured["exe_kwargs"]["upx"] is False
    assert captured["collect_kwargs"]["name"] == "HandwritePy"
    assert captured["collect_kwargs"]["upx"] is False

    kept_binaries = {entry[0] for entry in namespace["a"].binaries}
    assert "cv2/opencv_videoio_ffmpeg510_64.dll" not in kept_binaries
    assert "PIL/_avif.cp315-win_amd64.pyd" not in kept_binaries
    assert "webview/lib/WebBrowserInterop.x86.dll" not in kept_binaries
    assert "webview/lib/runtimes/win-arm64/native/WebView2Loader.dll" in kept_binaries
    assert "webview/lib/runtimes/win-x86/native/WebView2Loader.dll" in kept_binaries
    assert "webview/lib/runtimes/win-x64/native/WebView2Loader.dll" in kept_binaries
    assert "webview/lib/Microsoft.Web.WebView2.Core.dll" in kept_binaries
    assert "webview/lib/Microsoft.Web.WebView2.WinForms.dll" in kept_binaries
    assert "webview/lib/WebBrowserInterop.x64.dll" in kept_binaries
    assert "pypdfium2_raw/pdfium.dll" in kept_binaries

    kept_datas = {entry[0] for entry in namespace["a"].datas}
    assert "webview/lib/pywebview-android.jar" not in kept_datas
    assert "webview/js/api.js" in kept_datas

    channel_path = tmp_path / "build" / "_channel.json"
    assert (str(channel_path), ".") in namespace["datas"]
    assert (str(channel_path), "handwrite") in namespace["datas"]

    assert "webview.platforms.edgechromium" in captured["hiddenimports"]
    assert "webview.platforms.winforms" in captured["hiddenimports"]
    assert "webview.platforms.gtk" not in captured["hiddenimports"]
    assert "webview.platforms.cocoa" not in captured["hiddenimports"]
    assert "webview.platforms.android.app" not in captured["hiddenimports"]
