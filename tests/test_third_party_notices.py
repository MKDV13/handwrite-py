from __future__ import annotations

import importlib.metadata
from pathlib import Path

import pytest

from scripts.gen_third_party_notices import generate_notices, main


def _make_distribution(
    root: Path,
    name: str,
    license_expression: str,
    license_text: str,
) -> importlib.metadata.Distribution:
    dist_info = root / f"{name.replace('-', '_')}-1.0.dist-info"
    licenses = dist_info / "licenses"
    licenses.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "\n".join(
            (
                "Metadata-Version: 2.1",
                f"Name: {name}",
                "Version: 1.0",
                f"License-Expression: {license_expression}",
                "Classifier: License :: OSI Approved :: MIT License",
                "",
            )
        ),
        encoding="utf-8",
    )
    license_path = licenses / "LICENSE.txt"
    license_path.write_text(license_text, encoding="utf-8")
    (dist_info / "RECORD").write_text(
        f"{dist_info.name}/METADATA,,\n"
        f"{dist_info.name}/licenses/LICENSE.txt,,\n"
        f"{dist_info.name}/RECORD,,\n",
        encoding="utf-8",
    )
    return next(
        distribution
        for distribution in importlib.metadata.distributions(path=[str(root)])
        if distribution.metadata["Name"] == name
    )


def test_generated_notices_are_sorted_and_include_license_text_and_static_notices(
    tmp_path: Path,
) -> None:
    beta = _make_distribution(tmp_path, "zeta-package", "MIT", "Zeta license body.")
    alpha = _make_distribution(tmp_path, "alpha-package", "BSD-3-Clause", "Alpha license body.")

    output, violations = generate_notices(distributions=[beta, alpha])

    assert not violations
    assert output.index("alpha-package 1.0") < output.index("zeta-package 1.0")
    assert "Alpha license body." in output
    assert "Zeta license body." in output
    for component in (
        "CPython",
        "OpenSSL 3",
        "Microsoft WebView2 SDK",
        "Visual Studio / MSVC Runtime",
        "FreeType",
        "PDFium",
        "OpenCV and Pillow",
    ):
        assert component in output


@pytest.mark.parametrize("license_id", ["AGPL-3.0-only", "GPL-3.0-only"])
def test_unexcepted_copyleft_license_fails_gate(tmp_path: Path, license_id: str) -> None:
    distribution = _make_distribution(
        tmp_path, "blocked-package", license_id, "License terms."
    )

    assert (
        main(
            ["--check"],
            distributions=[distribution],
            runtime_packages=["blocked-package"],
        )
        != 0
    )


@pytest.mark.parametrize(
    ("name", "license_id", "license_text"),
    [
        (
            "pyinstaller",
            "GPL-2.0-or-later",
            "GNU General Public License version 2 or later with the PyInstaller "
            "bootloader exception.",
        ),
        (
            "numpy-openblas",
            "GPL-2.0-or-later WITH GCC-exception-3.1",
            "GNU General Public License with the GCC Runtime Library Exception.",
        ),
    ],
)
def test_allowlisted_copyleft_exceptions_pass_gate(
    tmp_path: Path, name: str, license_id: str, license_text: str
) -> None:
    distribution = _make_distribution(tmp_path, name, license_id, license_text)

    assert (
        main(
            ["--check"],
            distributions=[distribution],
            runtime_packages=[name],
        )
        == 0
    )


def test_check_mode_passes_in_current_environment() -> None:
    assert main(["--check"]) == 0
