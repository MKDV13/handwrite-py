from __future__ import annotations

import re
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
README_PATHS = (
    "README.md",
    "docs/README.en.md",
    "docs/README.es.md",
    "docs/README.fr.md",
    "docs/README.ru.md",
)
ITCH_URL = "https://mkdv.itch.io/handwritepy"
MIT_HEADER = (
    "Historical MIT license: applies exclusively to HandwritePy v1.5.0 and earlier commits."
)
MIT_LICENSE_TEXT = """MIT License

Copyright (c) 2026 Matheus Kennedy Duarte Vieira (MKDV13)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def read_repository_file(relative_path: str) -> str:
    return (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")


def test_source_available_license_has_expected_terms() -> None:
    license_text = read_repository_file("LICENSE")

    assert "Source-Available" in license_text
    assert "redistribute" in license_text
    assert "precompiled executable or binary" in license_text
    assert "LICENSE-MIT-1.5.0.txt" in license_text
    assert ITCH_URL in license_text
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in license_text
    assert "MIT License" not in license_text


def test_historical_mit_license_preserves_standard_terms() -> None:
    historical_license = read_repository_file("LICENSE-MIT-1.5.0.txt")

    assert historical_license == f"{MIT_HEADER}\n\n{MIT_LICENSE_TEXT}"


def test_readmes_link_to_itch_and_do_not_promise_github_binary_downloads() -> None:
    for relative_path in README_PATHS:
        readme = read_repository_file(relative_path)

        assert ITCH_URL in readme, relative_path
        assert not re.search(
            r"(?i)(?:HandwritePy\.exe.{0,100}(?:github\.com/MKDV13/handwrite-py/releases|GitHub Releases)|"
            r"(?:github\.com/MKDV13/handwrite-py/releases/latest|GitHub Releases).{0,100}HandwritePy\.exe)",
            readme,
        ), relative_path
        assert "github.com/MKDV13/handwrite-py/releases/latest" not in readme, relative_path
        assert not re.search(
            r"(?i)badge/[^)\n]*-MIT(?:-|\?)",
            readme,
        ), relative_path
