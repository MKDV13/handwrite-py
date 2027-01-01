"""Pacote principal do motor handwrite-py."""

from __future__ import annotations

__version__ = "1.5.2"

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

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "HandwriteBridge": ("handwrite.bridge", "HandwriteBridge"),
    "clone_profile": ("handwrite.profiles", "clone_profile"),
    "create_profile": ("handwrite.profiles", "create_profile"),
    "delete_glyph_variation": ("handwrite.profiles", "delete_glyph_variation"),
    "extrair_glifos": ("handwrite.extractor", "extrair_glifos"),
    "gerar_folha": ("handwrite.sheets", "gerar_folha"),
    "limpar_texto_ia": ("handwrite.projects", "limpar_texto_ia"),
    "list_glyphs": ("handwrite.profiles", "list_glyphs"),
    "list_profiles": ("handwrite.profiles", "list_profiles"),
    "load_project": ("handwrite.projects", "load_project"),
    "parse_hex_color": ("handwrite.renderer", "parse_hex_color"),
    "renderizar_paginas": ("handwrite.renderer", "renderizar_paginas"),
    "renderizar_texto": ("handwrite.renderer", "renderizar_texto"),
    "save_project": ("handwrite.projects", "save_project"),
    "update_glyph_offset": ("handwrite.profiles", "update_glyph_offset"),
}


def __getattr__(name: str):
    try:
        module_name, attribute_name = _LAZY_EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None

    from importlib import import_module

    value = getattr(import_module(module_name), attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
