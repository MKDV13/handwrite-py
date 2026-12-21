#!/usr/bin/env python3
"""Check or update the repository's user-facing version references."""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

VERSION_PATTERN = (
    r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
)
VERSION_RE = re.compile(VERSION_PATTERN)
VERSION_ANCHORS = (
    (
        Path("src/handwrite/__init__.py"),
        re.compile(
            rf'(?m)^(?P<prefix>__version__\s*=\s*["\'])'
            rf"(?P<version>{VERSION_PATTERN})(?P<suffix>[\"'])\s*$"
        ),
    ),
    (
        Path("ui/index.html"),
        re.compile(
            rf'(?P<prefix><span id="settings-app-version">v)'
            rf"(?P<version>{VERSION_PATTERN})(?P<suffix></span>)"
        ),
    ),
    (
        Path("ui/js/app.js"),
        re.compile(
            rf'(?P<prefix>appVersion:\s*initRes\.app_version\s*\|\|\s*'
            rf'initRes\.app\?\.version\s*\|\|\s*")'
            rf'(?P<version>{VERSION_PATTERN})(?P<suffix>")'
        ),
    ),
    (
        Path("ui/js/settings.js"),
        re.compile(
            rf'(?P<prefix>if\s*\(!cleaned\)\s*return\s*"v)'
            rf'(?P<version>{VERSION_PATTERN})(?P<suffix>")'
        ),
    ),
)
DOC_PATTERNS = (
    re.compile(
        rf"(?m)^(?P<prefix>\[!\[[^\]]+\]\(https://img\.shields\.io/badge/"
        rf"[^\n)]*-v)(?P<version>{VERSION_PATTERN})"
        rf"(?P<suffix>-[0-9A-Fa-f]{{6}}\?style=flat-square\)\])"
    ),
    re.compile(
        rf"(?m)^(?P<prefix>\| \[main\.py\]\([^)\n]+\).*?\(`v)"
        rf"(?P<version>{VERSION_PATTERN})(?P<suffix>`\).*)$"
    ),
    re.compile(
        rf"(?m)^(?P<prefix>.*├── __init__\.py\s+# [^(]*\()"
        rf"(?P<version>{VERSION_PATTERN})(?P<suffix>\).*)$"
    ),
    re.compile(
        rf"(?m)^(?P<prefix>.*\[MKDV13/handwrite-py\]"
        rf"\(https://github\.com/MKDV13/handwrite-py\) \(`v)"
        rf"(?P<version>{VERSION_PATTERN})(?P<suffix>`\)\.)(?=\r?$)"
    ),
)
DOC_PATHS = (
    Path("README.md"),
    Path("docs/README.en.md"),
    Path("docs/README.es.md"),
    Path("docs/README.fr.md"),
    Path("docs/README.ru.md"),
)


def _anchor_specs() -> tuple[tuple[Path, re.Pattern[str]], ...]:
    specs = list(VERSION_ANCHORS)
    for path in DOC_PATHS:
        specs.extend((path, pattern) for pattern in DOC_PATTERNS)
    return tuple(specs)


def _read_anchors(root: Path) -> list[tuple[Path, re.Pattern[str], str]]:
    anchors = []
    for relative_path, pattern in _anchor_specs():
        path = root / relative_path
        try:
            content = path.read_bytes().decode("utf-8")
        except OSError as exc:
            raise RuntimeError(f"Cannot read {relative_path}: {exc}") from exc
        matches = list(pattern.finditer(content))
        if len(matches) != 1:
            raise RuntimeError(
                f"Expected exactly one version reference in {relative_path}, "
                f"found {len(matches)}."
            )
        version = matches[0].group("version")
        if VERSION_RE.fullmatch(version) is None:
            raise RuntimeError(f"Invalid version {version!r} in {relative_path}.")
        anchors.append((relative_path, pattern, content))
    return anchors


def check_versions(root: Path) -> bool:
    anchors = _read_anchors(root)
    values: dict[str, list[str]] = {}
    for relative_path, pattern, content in anchors:
        version = pattern.search(content).group("version")
        values.setdefault(version, []).append(relative_path.as_posix())
    if len(values) == 1:
        print(f"Version references are consistent: {next(iter(values))}")
        return True

    print("Version references differ:", file=sys.stderr)
    for version, paths in sorted(values.items()):
        print(f"  {version}: {', '.join(paths)}", file=sys.stderr)
    return False


def _atomic_replace(path: Path, content: bytes) -> None:
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        os.chmod(temporary_path, stat.S_IMODE(path.stat().st_mode))
        with os.fdopen(file_descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except Exception:
        try:
            os.close(file_descriptor)
        except OSError:
            pass
        temporary_path.unlink(missing_ok=True)
        raise


def update_versions(version: str, root: Path) -> None:
    if VERSION_RE.fullmatch(version) is None:
        raise ValueError(f"Invalid version {version!r}; expected X.Y.Z or X.Y.Z-prerelease.")

    anchors = _read_anchors(root)
    original_texts: dict[Path, tuple[Path, str]] = {}
    updated_texts: dict[Path, str] = {}
    for relative_path, pattern, original_text in anchors:
        path = root / relative_path
        current_text = updated_texts.get(path, original_text)
        updated_text, replacements = pattern.subn(
            lambda match: (
                f"{match.group('prefix')}{version}{match.group('suffix')}"
            ),
            current_text,
            count=1,
        )
        if replacements != 1:
            raise RuntimeError(f"Could not update version reference in {relative_path}.")
        original_texts.setdefault(path, (relative_path, original_text))
        updated_texts[path] = updated_text

    staged: list[tuple[Path, Path, bytes]] = []
    replaced: list[tuple[Path, bytes]] = []
    try:
        for path, (_, original) in original_texts.items():
            updated = updated_texts[path]
            file_descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
            )
            temporary_path = Path(temporary_name)
            os.chmod(temporary_path, stat.S_IMODE(path.stat().st_mode))
            with os.fdopen(file_descriptor, "wb") as stream:
                stream.write(updated.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            staged.append((temporary_path, path, original.encode("utf-8")))

        for temporary_path, path, original in staged:
            os.replace(temporary_path, path)
            replaced.append((path, original))
    except Exception as exc:
        rollback_errors = []
        for path, original in reversed(replaced):
            try:
                _atomic_replace(path, original)
            except OSError as rollback_exc:
                rollback_errors.append(f"{path}: {rollback_exc}")
        for temporary_path, _, _ in staged:
            temporary_path.unlink(missing_ok=True)
        if rollback_errors:
            raise RuntimeError(
                f"Version update failed ({exc}); rollback also failed: "
                + "; ".join(rollback_errors)
            ) from exc
        raise

    print(f"Updated version references to {version}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check version consistency")
    mode.add_argument("version", nargs="?", help="new version (X.Y.Z or X.Y.Z-prerelease)")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]

    try:
        if args.check:
            return 0 if check_versions(root) else 1
        update_versions(args.version, root)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
