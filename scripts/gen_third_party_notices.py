#!/usr/bin/env python3
"""Generate third-party notices and reject unexcepted copyleft dependencies."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_REQUIREMENTS = REPO_ROOT / "requirements.txt"
EXCLUDED_PACKAGES = frozenset(
    {
        "altgraph",
        "colorama",
        "customtkinter",
        "darkdetect",
        "iniconfig",
        "pefile",
        "pygments",
        "pyinstaller",
        "pluggy",
        "pytest",
        "ruff",
        "setuptools",
    }
)
BOOTLOADER_EXCEPTION_RE = re.compile(
    r"(?:pyinstaller\s+)?bootloader\s+exception", re.IGNORECASE
)
GCC_EXCEPTION_RE = re.compile(
    r"(?:gcc(?:\s+runtime\s+library)?[- ]exception|"
    r"runtime\s+library\s+exception\s+of\s+gcc)",
    re.IGNORECASE,
)
COPYLEFT_RE = re.compile(
    r"\b(?:AGPL|GNU\s+Affero\s+General\s+Public\s+License|"
    r"GPL|GNU\s+General\s+Public\s+License)\b",
    re.IGNORECASE,
)
LICENSE_FILE_RE = re.compile(r"^(?:LICENSE|LICENCE|NOTICE)(?:[-_.].*)?$", re.I)

STATIC_NOTICES = """\
Static and bundled components
=============================

The following components may be present in native binaries, wheels, or the
packaged application. Their exact presence depends on the platform and build.
Retain and review the upstream notices accompanying each redistributable:

* CPython — Python Software Foundation License 2.0 (PSF-2.0).
* OpenSSL 3 — Apache License 2.0 (Apache-2.0).
* Microsoft WebView2 SDK — Microsoft WebView2 redistribution and SDK terms.
* Visual Studio / MSVC Runtime — Microsoft runtime redistribution terms.
* FreeType — FreeType License (FTL).
* PDFium, distributed through pypdfium2 — PDFium BSD-style license and
  accompanying third-party notices.
* OpenCV and Pillow may bundle or link image and compression components,
  including codecs and libraries such as libjpeg, libpng, zlib, libtiff,
  libwebp, and OpenJPEG. Their included licenses vary by wheel/build; retain
  the notices shipped with the corresponding binaries.
"""


@dataclass(frozen=True)
class DistributionNotice:
    name: str
    version: str
    license_fields: tuple[str, ...]
    license_texts: tuple[tuple[str, str], ...]


def _normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _distribution_name(distribution: Any) -> str:
    return str(distribution.metadata.get("Name") or "unknown")


def _license_files(distribution: Any) -> tuple[tuple[str, str], ...]:
    files = distribution.files or ()
    selected = []
    seen: set[str] = set()
    for package_path in files:
        path = Path(str(package_path))
        in_license_dir = "licenses" in (part.lower() for part in path.parts)
        if not in_license_dir and LICENSE_FILE_RE.match(path.name) is None:
            continue
        key = str(package_path)
        if key in seen:
            continue
        seen.add(key)
        try:
            content = distribution.locate_file(package_path).read_text(
                encoding="utf-8", errors="replace"
            ).strip()
        except OSError:
            continue
        if content:
            selected.append((key, content))
    return tuple(sorted(selected, key=lambda item: item[0].casefold()))


def inspect_distribution(distribution: Any) -> DistributionNotice:
    """Extract license declarations and license/notice files from a distribution."""
    package_name = _distribution_name(distribution)
    fields = []
    for field in ("License-Expression", "License"):
        value = distribution.metadata.get(field)
        if value and str(value).strip():
            fields.append(f"{field}: {str(value).strip()}")
    fields.extend(
        str(value).strip()
        for value in distribution.metadata.get_all("Classifier", [])
        if str(value).strip().lower().startswith("license ::")
    )
    return DistributionNotice(
        name=package_name,
        version=str(distribution.version),
        license_fields=tuple(fields),
        license_texts=_license_files(distribution),
    )


def _license_violation(notice: DistributionNotice) -> bool:
    declarations = list(notice.license_fields)
    declarations.extend(
        "\n".join(text.splitlines()[:20]) for _, text in notice.license_texts
    )
    if COPYLEFT_RE.search("\n".join(declarations)) is None:
        return False
    all_license_content = "\n".join(
        (*notice.license_fields, *(text for _, text in notice.license_texts))
    )
    if BOOTLOADER_EXCEPTION_RE.search(all_license_content):
        return False
    if GCC_EXCEPTION_RE.search(all_license_content):
        return False
    return True


def _runtime_package_names(
    distributions: Iterable[Any], requirements_text: str
) -> set[str]:
    by_name = {
        _normalize_name(_distribution_name(dist)): dist for dist in distributions
    }
    pending = []
    for raw_line in requirements_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            requirement = Requirement(line)
        except InvalidRequirement as exc:
            raise ValueError(f"Invalid runtime requirement {line!r}: {exc}") from exc
        if requirement.marker is None or requirement.marker.evaluate():
            pending.append(_normalize_name(requirement.name))

    included: set[str] = set()
    while pending:
        name = pending.pop()
        if name in included or name in EXCLUDED_PACKAGES:
            continue
        included.add(name)
        distribution = by_name.get(name)
        if distribution is None:
            continue
        for raw_requirement in distribution.requires or ():
            try:
                requirement = Requirement(raw_requirement)
            except InvalidRequirement:
                continue
            if requirement.marker is None or requirement.marker.evaluate():
                pending.append(_normalize_name(requirement.name))
    return included


def render_notices(
    distributions: Iterable[Any],
    runtime_packages: Iterable[str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Return generated notice text and sorted packages that violate the gate."""
    included = (
        {_normalize_name(name) for name in runtime_packages}
        if runtime_packages is not None
        else None
    )
    notices = []
    for distribution in distributions:
        normalized = _normalize_name(_distribution_name(distribution))
        if included is None and normalized in EXCLUDED_PACKAGES:
            continue
        if included is not None and normalized not in included:
            continue
        notices.append(inspect_distribution(distribution))
    notices.sort(key=lambda notice: _normalize_name(notice.name))
    violations = tuple(
        f"{notice.name} {notice.version}"
        for notice in notices
        if _license_violation(notice)
    )

    sections = ["THIRD-PARTY NOTICES", "====================", ""]
    for notice in notices:
        sections.extend((f"{notice.name} {notice.version}", "-" * (len(notice.name) + len(notice.version) + 1)))
        if notice.license_fields:
            sections.extend(notice.license_fields)
        else:
            sections.append("License metadata: not declared")
        for filename, text in notice.license_texts:
            sections.extend(("", f"License file: {filename}", text))
        sections.append("")
    sections.extend((STATIC_NOTICES.rstrip(), ""))
    return "\n".join(sections), violations


def generate_notices(
    *,
    metadata_path: str | Path | None = None,
    distributions: Iterable[Any] | None = None,
    runtime_packages: Iterable[str] | None = None,
    requirements_text: str | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Build notices using installed metadata or an injected distribution set."""
    supplied_distributions = distributions is not None
    if distributions is None:
        if metadata_path is None:
            distributions = tuple(metadata.distributions())
        else:
            distributions = tuple(metadata.distributions(path=[str(metadata_path)]))
    else:
        distributions = tuple(distributions)
    if requirements_text is None and metadata_path is None and not supplied_distributions:
        requirements_text = RUNTIME_REQUIREMENTS.read_text(encoding="utf-8")
    runtime_names = runtime_packages
    if runtime_names is None and requirements_text is not None:
        runtime_names = _runtime_package_names(distributions, requirements_text)
    return render_notices(distributions, runtime_names)


def main(
    argv: list[str] | None = None,
    *,
    distributions: Iterable[Any] | None = None,
    runtime_packages: Iterable[str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="write the generated notices here")
    mode.add_argument(
        "--check",
        action="store_true",
        help="run the license gate and generate notices in memory only",
    )
    args = parser.parse_args(argv)
    try:
        content, violations = generate_notices(
            distributions=distributions, runtime_packages=runtime_packages
        )
    except (OSError, ValueError) as exc:
        print(f"Unable to generate third-party notices: {exc}", file=sys.stderr)
        return 1
    if violations:
        print(
            "Disallowed GPL/AGPL runtime licenses found: " + ", ".join(violations),
            file=sys.stderr,
        )
        return 1
    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(content, encoding="utf-8", newline="\n")
        except OSError as exc:
            print(f"Unable to write {args.output}: {exc}", file=sys.stderr)
            return 1
        print(f"Third-party notices written to {args.output}")
    else:
        print("Third-party license gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
