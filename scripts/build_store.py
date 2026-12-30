#!/usr/bin/env python3
"""Build and assemble the commercial Windows onedir package for itch.io."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "HandwritePy"
EXE_NAME = "HandwritePy.exe"
DEFAULT_CHANNEL = "itch"
SUPPORTED_CHANNELS = frozenset({"github", "itch"})
COMPANY_NAME = "MKDV"
LEGAL_COPYRIGHT = "Copyright (c) 2026 Matheus Kennedy Duarte Vieira (MKDV13)"
FORBIDDEN_NAME_TOKENS = ("ffmpeg", "mupdf")
CHANNEL_FILE_NAME = "_channel.json"
VERSION_INFO_NAME = "version_info.txt"
ITCH_TOML_NAME = ".itch.toml"
LICENSE_OUT_NAME = "LICENSE.txt"
NOTICES_OUT_NAME = "THIRD_PARTY_NOTICES.txt"
_VERSION_ASSIGN_RE = re.compile(r'(?m)^__version__\s*=\s*["\']([^"\']+)["\']\s*$')
_VERSION_TRIPLE_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?$")


class StoreBuildVerificationError(ValueError):
    """Raised when the assembled store package fails verification."""


def read_app_version(init_path: Path | None = None) -> str:
    """Read __version__ from src/handwrite/__init__.py."""
    target = init_path if init_path is not None else REPO_ROOT / "src" / "handwrite" / "__init__.py"
    content = target.read_text(encoding="utf-8")
    match = _VERSION_ASSIGN_RE.search(content)
    if match is None:
        raise ValueError(f"Could not find __version__ assignment in {target}.")
    return match.group(1).strip()


def parse_version_tuple(version: str) -> tuple[int, int, int, int]:
    """Convert X.Y.Z (with optional prerelease/build suffix) to a 4-tuple."""
    match = _VERSION_TRIPLE_RE.fullmatch(version.strip())
    if match is None:
        raise ValueError(f"Invalid version format {version!r}; expected MAJOR.MINOR.PATCH.")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)), 0)


def render_version_info(version: str) -> str:
    """Render a PyInstaller VSVersionInfo file for HandwritePy.exe."""
    version_tuple = parse_version_tuple(version)
    return "\n".join(
        [
            "# UTF-8",
            "#",
            "# For more details about fixed file info 'ffi' see:",
            "# http://msdn.microsoft.com/en-us/library/ms646997.aspx",
            "VSVersionInfo(",
            "  ffi=FixedFileInfo(",
            f"    filevers={version_tuple!r},",
            f"    prodvers={version_tuple!r},",
            "    mask=0x3F,",
            "    flags=0x0,",
            "    OS=0x40004,",
            "    fileType=0x1,",
            "    subtype=0x0,",
            "    date=(0, 0),",
            "  ),",
            "  kids=[",
            "    StringFileInfo(",
            "      [",
            "        StringTable(",
            "          '040904B0',",
            "          [",
            f"            StringStruct('CompanyName', {COMPANY_NAME!r}),",
            f"            StringStruct('FileDescription', {APP_NAME!r}),",
            f"            StringStruct('FileVersion', {version!r}),",
            f"            StringStruct('InternalName', {APP_NAME!r}),",
            f"            StringStruct('LegalCopyright', {LEGAL_COPYRIGHT!r}),",
            f"            StringStruct('OriginalFilename', {EXE_NAME!r}),",
            f"            StringStruct('ProductName', {APP_NAME!r}),",
            f"            StringStruct('ProductVersion', {version!r}),",
            "          ],",
            "        )",
            "      ]",
            "    ),",
            "    VarFileInfo([VarStruct('Translation', [1033, 1200])]),",
            "  ],",
            ")",
            "",
        ]
    )


def write_version_info(build_dir: Path, version: str) -> Path:
    """Write version_info.txt inside build_dir and return its path."""
    build_dir.mkdir(parents=True, exist_ok=True)
    output_path = build_dir / VERSION_INFO_NAME
    output_path.write_text(render_version_info(version), encoding="utf-8", newline="\n")
    return output_path


def write_channel_file(build_dir: Path, channel: str = DEFAULT_CHANNEL) -> Path:
    """Write _channel.json inside build_dir and return its path."""
    normalized = channel.strip().lower()
    if normalized not in SUPPORTED_CHANNELS:
        raise ValueError(f"Channel must be one of {sorted(SUPPORTED_CHANNELS)}, got {channel!r}.")
    build_dir.mkdir(parents=True, exist_ok=True)
    output_path = build_dir / CHANNEL_FILE_NAME
    payload = json.dumps({"channel": normalized}, indent=2) + "\n"
    output_path.write_text(payload, encoding="utf-8", newline="\n")
    return output_path


def render_itch_toml() -> str:
    """Render the itch.io launch manifest."""
    return f'[[actions]]\nname = "play"\npath = "{EXE_NAME}"\n'


def write_itch_toml(package_dir: Path) -> Path:
    """Write .itch.toml inside package_dir and return its path."""
    package_dir.mkdir(parents=True, exist_ok=True)
    output_path = package_dir / ITCH_TOML_NAME
    output_path.write_text(render_itch_toml(), encoding="utf-8", newline="\n")
    return output_path


def build_pyinstaller_env(
    *,
    version_file: Path,
    channel: str = DEFAULT_CHANNEL,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct the environment variables used for the store PyInstaller build."""
    normalized = channel.strip().lower()
    if normalized not in SUPPORTED_CHANNELS:
        raise ValueError(f"Channel must be one of {sorted(SUPPORTED_CHANNELS)}, got {channel!r}.")
    env = dict(os.environ if base_env is None else base_env)
    env.pop("HANDWRITE_BUILD_CHANNEL", None)
    env["HANDWRITE_CHANNEL"] = normalized
    env["HANDWRITE_BUILD_MODE"] = "onedir"
    env["HANDWRITE_VERSION_FILE"] = str(version_file.resolve())
    return env


def run_pyinstaller(
    *,
    spec_path: Path,
    build_dir: Path,
    dist_dir: Path,
    version_file: Path,
    channel: str = DEFAULT_CHANNEL,
    python_executable: str | Path = sys.executable,
) -> None:
    """Invoke PyInstaller in onedir mode with HandwritePy.spec."""
    work_dir = build_dir / "pyinstaller"
    work_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)
    command = [
        str(python_executable),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--workpath",
        str(work_dir.resolve()),
        "--distpath",
        str(dist_dir.resolve()),
        str(spec_path.resolve()),
    ]
    env = build_pyinstaller_env(version_file=version_file, channel=channel)
    result = subprocess.run(command, cwd=str(spec_path.resolve().parent), env=env)
    if result.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {result.returncode}.")


def assemble_store_metadata(
    package_dir: Path,
    *,
    repo_root: Path = REPO_ROOT,
    python_executable: str | Path = sys.executable,
) -> None:
    """Copy LICENSE.txt, write .itch.toml, and generate THIRD_PARTY_NOTICES.txt."""
    package_dir.mkdir(parents=True, exist_ok=True)
    license_src = repo_root / "LICENSE"
    if not license_src.is_file():
        raise FileNotFoundError(f"Missing LICENSE file at {license_src}.")
    shutil.copyfile(license_src, package_dir / LICENSE_OUT_NAME)
    write_itch_toml(package_dir)

    notices_script = repo_root / "scripts" / "gen_third_party_notices.py"
    notices_output = package_dir / NOTICES_OUT_NAME
    command = [
        str(python_executable),
        str(notices_script),
        "--output",
        str(notices_output),
    ]
    result = subprocess.run(
        command,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            f"Third-party license gate failed (exit {result.returncode}): {detail}"
        )


def verify_store_package(
    package_dir: Path,
    *,
    expected_channel: str = DEFAULT_CHANNEL,
) -> dict[str, Any]:
    """Validate structure, required files, channel metadata, and banned binaries."""
    if not package_dir.is_dir():
        raise StoreBuildVerificationError(f"Store package directory does not exist: {package_dir}")

    required_files = (EXE_NAME, ITCH_TOML_NAME, LICENSE_OUT_NAME, NOTICES_OUT_NAME)
    missing_files = [name for name in required_files if not (package_dir / name).is_file()]
    if missing_files:
        raise StoreBuildVerificationError(
            f"Missing required store package file(s): {', '.join(missing_files)}"
        )

    internal_dir = package_dir / "_internal"
    if not internal_dir.is_dir():
        raise StoreBuildVerificationError(
            f"Missing required '_internal' directory in {package_dir}."
        )

    forbidden_hits: list[str] = []
    pdfium_paths: list[str] = []
    channel_paths: list[Path] = []
    file_count = 0
    total_bytes = 0

    for entry in sorted(package_dir.rglob("*")):
        if not entry.is_file():
            continue
        file_count += 1
        total_bytes += entry.stat().st_size
        rel = entry.relative_to(package_dir).as_posix()
        name_lower = entry.name.casefold()
        if any(token in name_lower for token in FORBIDDEN_NAME_TOKENS):
            forbidden_hits.append(rel)
        if name_lower == "pdfium.dll":
            pdfium_paths.append(rel)
        if name_lower == CHANNEL_FILE_NAME:
            channel_paths.append(entry)

    if forbidden_hits:
        raise StoreBuildVerificationError(
            f"Forbidden file(s) found in store package: {', '.join(forbidden_hits)}"
        )
    if not pdfium_paths:
        raise StoreBuildVerificationError("pdfium.dll is missing from the store package.")
    if not channel_paths:
        raise StoreBuildVerificationError(
            f"{CHANNEL_FILE_NAME} is missing from the store package."
        )

    for channel_path in channel_paths:
        try:
            payload = json.loads(channel_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise StoreBuildVerificationError(
                f"Invalid {CHANNEL_FILE_NAME} at {channel_path}: {exc}"
            ) from exc
        if payload != {"channel": expected_channel}:
            raise StoreBuildVerificationError(
                f"{channel_path} must contain "
                f'{{"channel": "{expected_channel}"}}, got {payload!r}.'
            )

    return {
        "package_dir": str(package_dir),
        "channel": expected_channel,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "total_mib": total_bytes / (1024 * 1024),
        "pdfium_paths": tuple(pdfium_paths),
        "channel_paths": tuple(path.relative_to(package_dir).as_posix() for path in channel_paths),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-dir",
        type=Path,
        default=Path("build/store"),
        help="Directory for intermediate store build files (default: build/store).",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=Path("dist"),
        help="Output dist directory containing HandwritePy/ (default: dist).",
    )
    parser.add_argument(
        "--skip-pyinstaller",
        action="store_true",
        help="Skip invoking PyInstaller and only assemble/verify metadata.",
    )
    args = parser.parse_args(argv)

    build_dir = args.build_dir.resolve()
    dist_dir = args.dist_dir.resolve()
    package_dir = dist_dir / APP_NAME
    spec_path = REPO_ROOT / "HandwritePy.spec"

    try:
        version = read_app_version()
        version_file = write_version_info(build_dir, version)
        write_channel_file(build_dir, DEFAULT_CHANNEL)
        if not args.skip_pyinstaller:
            run_pyinstaller(
                spec_path=spec_path,
                build_dir=build_dir,
                dist_dir=dist_dir,
                version_file=version_file,
                channel=DEFAULT_CHANNEL,
            )
        assemble_store_metadata(package_dir)
        summary = verify_store_package(package_dir, expected_channel=DEFAULT_CHANNEL)
    except (OSError, RuntimeError, ValueError, StoreBuildVerificationError) as exc:
        print(f"Store build failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Store package ready: {summary['package_dir']} "
        f"(v{version}, channel={summary['channel']}, "
        f"{summary['file_count']} files, {summary['total_mib']:.2f} MiB)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
