from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_package_and_bridge_imports_do_not_load_heavy_dependencies(tmp_path: Path) -> None:
    source_dir = Path(__file__).resolve().parents[1] / "src"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source_dir)
    script = """
import sys

heavy = {"cv2", "pypdfium2", "pypdf", "reportlab", "numpy"}

def assert_not_loaded():
    loaded = heavy.intersection(sys.modules)
    assert not loaded, f"heavy modules loaded: {sorted(loaded)}"

import handwrite
import handwrite.profiles
import handwrite.bridge
assert_not_loaded()

from handwrite.bridge import HandwriteBridge
HandwriteBridge(base_dir=sys.argv[1])
assert_not_loaded()

expected_exports = [
    "__version__",
    "HandwriteBridge",
    "clone_profile",
    "create_profile",
    "delete_glyph_variation",
    "extrair_glifos",
    "gerar_folha",
    "limpar_texto_ia",
    "list_glyphs",
    "list_profiles",
    "load_project",
    "parse_hex_color",
    "renderizar_paginas",
    "renderizar_texto",
    "save_project",
    "update_glyph_offset",
]
assert handwrite.__all__ == expected_exports
assert all(getattr(handwrite, name) is not None for name in expected_exports)
assert set(expected_exports).issubset(dir(handwrite))

try:
    getattr(handwrite, "inexistente")
except AttributeError:
    pass
else:
    raise AssertionError("unknown package exports must raise AttributeError")
"""
    subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def test_pyinstaller_spec_collects_lazy_handwrite_modules(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    spec = (root / "HandwritePy.spec").read_text(encoding="utf-8")
    # Modulos carregados via importlib (A2-07) nao sao vistos pela analise estatica.
    assert "os.listdir(_handwrite_src)" in spec
    assert "collect_all('reportlab')" in spec
    assert (root / "src" / "handwrite" / "renderer.py").is_file()
