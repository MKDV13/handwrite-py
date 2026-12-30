"""Verify the contents and optional checksum of a packaged release executable."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from PyInstaller.archive.readers import ArchiveReadError, CArchiveReader

FORBIDDEN_ARCHIVE_NAMES = ("pymupdf", "fitz", "mupdf")
CHANNEL_FILE_NAME = "_channel.json"
PYZ_FILE_NAME = "PYZ.pyz"


class ReleaseVerificationError(ValueError):
    """Raised when a built executable does not meet release requirements."""


def _read_channel(archive: CArchiveReader, expected_channel: str) -> None:
    if CHANNEL_FILE_NAME not in archive.toc:
        raise ReleaseVerificationError(
            f"{CHANNEL_FILE_NAME} is missing from the root of the CArchive."
        )
    try:
        payload = json.loads(archive.extract(CHANNEL_FILE_NAME).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseVerificationError(
            f"{CHANNEL_FILE_NAME} is not valid UTF-8 JSON."
        ) from exc
    if payload != {"channel": expected_channel}:
        raise ReleaseVerificationError(
            f"{CHANNEL_FILE_NAME} must contain exactly "
            f'{{"channel": "{expected_channel}"}}.'
        )


def _verify_checksums(exe_path: Path, checksums_path: Path) -> str:
    digest = hashlib.sha256(exe_path.read_bytes()).hexdigest()
    manifest = checksums_path.read_text(encoding="utf-8")
    match = re.fullmatch(r"([0-9a-fA-F]{64})  HandwritePy\.exe\r?\n?", manifest)
    if match is None or match.group(1).lower() != digest:
        raise ReleaseVerificationError(
            "Checksum manifest must contain the exact SHA-256 and filename "
            "'HandwritePy.exe'."
        )
    return digest


def verify_exe(
    exe: str | Path,
    expected_channel: str,
    checksums: str | Path | None = None,
) -> dict[str, Any]:
    """Validate a PyInstaller executable and return its verification summary."""
    if expected_channel not in {"github", "itch"}:
        raise ReleaseVerificationError(
            "Expected channel must be either 'github' or 'itch'."
        )

    exe_path = Path(exe)
    if not exe_path.is_file():
        raise ReleaseVerificationError(f"Executable does not exist: {exe_path}")
    try:
        with exe_path.open("rb") as executable:
            if executable.read(2) != b"MZ":
                raise ReleaseVerificationError(
                    f"Executable does not have a valid PE MZ header: {exe_path}"
                )
    except OSError as exc:
        raise ReleaseVerificationError(f"Unable to read executable: {exe_path}") from exc

    try:
        archive = CArchiveReader(str(exe_path))
    except (ArchiveReadError, OSError) as exc:
        raise ReleaseVerificationError(
            f"Unable to read PyInstaller CArchive from {exe_path}: {exc}"
        ) from exc

    _read_channel(archive, expected_channel)

    carchive_names = tuple(str(name) for name in archive.toc)
    forbidden_carchive = [
        name
        for name in carchive_names
        if any(term in name.casefold() for term in FORBIDDEN_ARCHIVE_NAMES)
    ]
    if forbidden_carchive:
        raise ReleaseVerificationError(
            f"Forbidden archive entries found in CArchive: {forbidden_carchive}"
        )

    has_pdfium = any(
        "pypdfium2_raw" in name.replace("\\", "/").casefold()
        and Path(name.replace("\\", "/")).name.casefold() == "pdfium.dll"
        for name in carchive_names
    )
    if not has_pdfium:
        raise ReleaseVerificationError(
            "pypdfium2_raw/pdfium.dll is missing from the CArchive."
        )

    if PYZ_FILE_NAME not in archive.toc:
        raise ReleaseVerificationError(f"{PYZ_FILE_NAME} is missing from the CArchive.")
    try:
        pyz_archive = archive.open_embedded_archive(PYZ_FILE_NAME)
    except (ArchiveReadError, KeyError, OSError) as exc:
        raise ReleaseVerificationError(
            f"Unable to read embedded {PYZ_FILE_NAME}: {exc}"
        ) from exc

    pyz_names = tuple(str(name) for name in pyz_archive.toc)
    forbidden_pyz = [
        name
        for name in pyz_names
        if any(term in name.casefold() for term in FORBIDDEN_ARCHIVE_NAMES)
    ]
    if forbidden_pyz:
        raise ReleaseVerificationError(
            f"Forbidden archive entries found in {PYZ_FILE_NAME}: {forbidden_pyz}"
        )

    summary: dict[str, Any] = {
        "exe": str(exe_path),
        "channel": expected_channel,
        "pdfium_dll": True,
        "carchive_entries": len(carchive_names),
        "pyz_entries": len(pyz_names),
    }
    if checksums is not None:
        summary["sha256"] = _verify_checksums(exe_path, Path(checksums))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path, help="Path to the executable.")
    parser.add_argument(
        "--expected-channel",
        required=True,
        choices=("github", "itch"),
        help="Expected release channel embedded in the executable.",
    )
    parser.add_argument(
        "--checksums",
        type=Path,
        help="Optional SHA256SUMS.txt manifest to verify.",
    )
    args = parser.parse_args(argv)

    try:
        summary = verify_exe(args.exe, args.expected_channel, args.checksums)
    except (ReleaseVerificationError, OSError) as exc:
        print(f"Release executable verification failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Verified {summary['exe']} for channel {summary['channel']} "
        f"({summary['carchive_entries']} CArchive and "
        f"{summary['pyz_entries']} PYZ entries)."
    )
    if "sha256" in summary:
        print(f"SHA-256: {summary['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
