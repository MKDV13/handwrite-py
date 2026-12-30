from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_PACKAGES = frozenset({"pymupdf", "fitz", "pymupdfb", "pymupdf-fonts"})
FORBIDDEN_IMPORTS = frozenset({"pymupdf", "fitz"})
README_PATHS = (
    Path("README.md"),
    Path("docs/README.en.md"),
    Path("docs/README.es.md"),
    Path("docs/README.fr.md"),
    Path("docs/README.ru.md"),
)
_REQ_SPLIT_RE = re.compile(r"(?:===|==|~=|!=|<=|>=|<|>)")
_NORMALIZE_RE = re.compile(r"[-_.]+")
_FORBIDDEN_TEXT_RE = re.compile(r"pymupdf|fitz", re.IGNORECASE)


def _normalize_package_name(name: str) -> str:
    return _NORMALIZE_RE.sub("-", name.strip()).lower()


def _parse_requirement_names(text: str) -> tuple[set[str], list[str]]:
    packages: set[str] = set()
    active_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        active_lines.append(line)
        spec = line.split(";", 1)[0].strip()
        if not spec:
            continue
        name = _REQ_SPLIT_RE.split(spec, 1)[0].strip()
        name = name.split("[", 1)[0].strip()
        if name:
            packages.add(_normalize_package_name(name))
    return packages, active_lines


def _extract_spec_metadata(spec_path: Path) -> tuple[list[str], list[str], list[str]]:
    tree = ast.parse(spec_path.read_text(encoding="utf-8"), filename=str(spec_path))
    excludes: list[str] = []
    hiddenimports: list[str] = []
    collected: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "Analysis":
                for kw in node.keywords:
                    if kw.arg == "excludes":
                        value = ast.literal_eval(kw.value)
                        assert isinstance(value, (list, tuple))
                        excludes.extend(str(item) for item in value)
            elif node.func.id == "collect_all" and node.args:
                first_arg = node.args[0]
                if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                    collected.append(first_arg.value)

    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "hiddenimports" in targets:
                value = ast.literal_eval(node.value)
                assert isinstance(value, (list, tuple))
                hiddenimports.extend(str(item) for item in value)
        elif (
            isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "hiddenimports"
            and isinstance(node.op, ast.Add)
            and isinstance(node.value, (ast.List, ast.Tuple))
        ):
            hiddenimports.extend(str(item) for item in ast.literal_eval(node.value))

    return excludes, hiddenimports, collected


def test_requirements_forbids_agpl_and_declares_pypdf_stack() -> None:
    requirements_path = REPO_ROOT / "requirements.txt"
    text = requirements_path.read_text(encoding="utf-8")
    packages, active_lines = _parse_requirement_names(text)

    forbidden_found = sorted(packages & FORBIDDEN_PACKAGES)
    assert not forbidden_found, (
        f"Forbidden AGPL packages declared in requirements.txt: {forbidden_found}"
    )

    text_hits = [
        line for line in active_lines if _FORBIDDEN_TEXT_RE.search(line) is not None
    ]
    assert not text_hits, (
        f"Forbidden PyMuPDF/fitz reference in requirements.txt: {text_hits}"
    )

    assert "pypdf" in packages, "requirements.txt must declare pypdf"
    assert "pypdfium2" in packages, "requirements.txt must declare pypdfium2"


def test_src_handwrite_has_no_pymupdf_or_fitz_imports() -> None:
    src_dir = REPO_ROOT / "src" / "handwrite"
    py_files = sorted(src_dir.rglob("*.py"))
    assert py_files, f"No Python modules found under {src_dir}"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel_path = py_file.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_name = alias.name.split(".", 1)[0].lower()
                    if root_name in FORBIDDEN_IMPORTS:
                        violations.append(f"{rel_path}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module_name = (node.module or "").split(".", 1)[0].lower()
                if module_name in FORBIDDEN_IMPORTS:
                    violations.append(
                        f"{rel_path}:{node.lineno}: from {node.module} import ..."
                    )
            elif isinstance(node, ast.Call) and node.args:
                first_arg = node.args[0]
                if not (
                    isinstance(first_arg, ast.Constant)
                    and isinstance(first_arg.value, str)
                ):
                    continue
                target_root = first_arg.value.split(".", 1)[0].lower()
                if target_root not in FORBIDDEN_IMPORTS:
                    continue
                is_dunder_import = (
                    isinstance(node.func, ast.Name) and node.func.id == "__import__"
                )
                is_import_module = (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "import_module"
                )
                if is_dunder_import or is_import_module:
                    violations.append(
                        f"{rel_path}:{node.lineno}: dynamic import {first_arg.value!r}"
                    )

    assert not violations, "Forbidden AGPL imports found:\n" + "\n".join(violations)


def test_pyinstaller_spec_excludes_agpl_and_collects_pypdfium2() -> None:
    spec_path = REPO_ROOT / "HandwritePy.spec"
    excludes, hiddenimports, collected = _extract_spec_metadata(spec_path)

    excludes_lower = {item.lower() for item in excludes}
    hiddenimports_lower = {item.lower() for item in hiddenimports}
    collected_lower = {item.lower() for item in collected}

    assert "pymupdf" in excludes_lower, "HandwritePy.spec must exclude 'pymupdf'"
    assert "fitz" in excludes_lower, "HandwritePy.spec must exclude 'fitz'"

    assert not (hiddenimports_lower & FORBIDDEN_IMPORTS), (
        f"HandwritePy.spec hiddenimports must not list AGPL modules: {hiddenimports}"
    )
    assert "pypdf" in hiddenimports_lower, (
        "HandwritePy.spec hiddenimports must include 'pypdf'"
    )

    assert "pypdfium2" in collected_lower, (
        "HandwritePy.spec must call collect_all('pypdfium2')"
    )
    assert "pypdfium2_raw" in collected_lower, (
        "HandwritePy.spec must call collect_all('pypdfium2_raw')"
    )
    assert not (collected_lower & FORBIDDEN_IMPORTS), (
        f"HandwritePy.spec collect_all must not collect AGPL modules: {collected}"
    )


def test_readmes_do_not_mention_pymupdf_or_fitz() -> None:
    violations: list[str] = []
    for rel_path in README_PATHS:
        path = REPO_ROOT / rel_path
        assert path.is_file(), f"Missing README file: {rel_path}"
        content = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(content.splitlines(), start=1):
            if _FORBIDDEN_TEXT_RE.search(line) is not None:
                violations.append(f"{rel_path.as_posix()}:{lineno}: {line.strip()}")

    assert not violations, "Forbidden PyMuPDF/fitz mentions found in READMEs:\n" + "\n".join(
        violations
    )
