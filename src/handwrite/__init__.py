"""Pacote principal do motor handwrite-py."""

from __future__ import annotations

__version__ = "1.3.0"

from handwrite.bridge import HandwriteBridge
from handwrite.extractor import extrair_glifos
from handwrite.profiles import (
    clone_profile,
    create_profile,
    delete_glyph_variation,
    list_glyphs,
    list_profiles,
    update_glyph_offset,
)
from handwrite.projects import limpar_texto_ia, load_project, save_project
from handwrite.renderer import parse_hex_color, renderizar_paginas, renderizar_texto
from handwrite.sheets import gerar_folha

__all__ = [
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
