"""Ponte Python <-> Frontend (pywebview js_api) para o handwrite-py."""

from __future__ import annotations

import atexit  # noqa: F401
import base64
import binascii
import contextlib
import ctypes
import hashlib  # noqa: F401
import importlib
import io
import json
import math
import os
import platform  # noqa: F401
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import warnings
import webbrowser  # noqa: F401
import weakref
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from PIL import Image

from handwrite import __version__  # noqa: F401
from handwrite.errors import (
    OperationCancelledError,
    get_default_filename,
    make_error,
    map_exception_to_error,
)
from handwrite.profiles import (
    _WINDOWS_RESERVED_NAMES,
    _is_readonly_profile,
    _resolve_demo_classic_dir,  # noqa: F401
    _resolve_demo_dir,  # noqa: F401
    _resolve_package_root,
    _validate_finite_float,
    _validate_strict_int,
    atomic_write_json,  # noqa: F401
    build_digital_capture_queue,
    clone_profile,
    create_profile,
    delete_glyph_variation,
    get_profile_lock,  # noqa: F401
    is_unc_path,  # noqa: F401
    list_glyphs,
    list_profiles,  # noqa: F401
    reject_unc_path,
    resolve_writable_base_dir,
    salvar_glifo_digital,
    update_glyph_offset,
)

_LAZY_BRIDGE_EXPORTS: dict[str, tuple[str, str]] = {
    "extrair_campos_acroform_pdf": (
        "handwrite.acroform",
        "extrair_campos_acroform_pdf",
    ),
    **{
        name: ("handwrite.artbook", name)
        for name in (
            "BOOKLET_BLANK_POSITIONS",
            "BOOKLET_DIRECTIONS",
            "BOOKLET_SHEET_PRESETS",
            "DEFAULT_BOOKLET_CONFIG",
            "DEFAULT_PAGE_ADJUSTMENT",
            "PAGE_ROTATIONS",
            "ajuste_ativo",
            "calcular_ordem_livreto",
            "impor_pdf_livreto",
            "normalizar_ajuste_pagina",
            "normalizar_config_booklet",
            "normalizar_mapa_ajustes_paginas",
        )
    },
    **{
        name: ("handwrite.comics", name)
        for name in (
            "BUILTIN_REGION_PRESETS",
            "REGION_BG_SHAPES",
            "exportar_paginas_cbz",
            "exportar_paginas_png",
            "normalizar_presets_regioes",
        )
    },
    **{
        name: ("handwrite.extractor", name)
        for name in ("_ler_imagem_bgr", "extrair_glifos", "orientar_e_detectar_omr", "validar_layout")
    },
    **{
        name: ("handwrite.paper", name)
        for name in (
            "DOCUMENT_DEFAULT_PREVIEW_DPI",
            "DOCUMENT_EXPORT_DPI",
            "DOCUMENT_MAX_PAGES",
            "DOCUMENT_MAX_PIXELS",
            "DOCUMENT_MAX_RASTER_DIM",
            "EXPORT_QUALITY_DPI",
            "EXPORT_QUALITY_PROFILES",
            "PAGE_FIT_MODES",
            "PAGE_ORIENTATIONS",
            "PAGE_SIZE_PRESETS",
            "SCAN_EFFECT_SCOPES",
            "abrir_documento_completo",
            "ajustar_imagem_para_pagina",
            "anexar_arquivos_ao_pdf",
            "calcular_escala_raster_pdf",
            "inspecionar_documento_paginas",
            "mm_to_px",
            "montar_pdf_de_arquivos",
            "normalizar_config_pagina",
            "normalizar_qualidade_exportacao",
            "pt_to_mm",
            "rasterizar_pagina_documento",
            "remover_pagina_pdf",
            "reordenar_pagina_pdf",
            "resolver_dimensoes_pagina_alvo",
        )
    },
    **{
        name: ("handwrite.projects", name)
        for name in (
            "DEFAULT_PROJECT_STATE",
            "MAX_PROJECT_FIGURES_TOTAL_BYTES",
            "PDF_DOCUMENT_EMBED_MAX_BYTES",
            "PROJECT_SCHEMA_VERSION",
            "VALID_FINISH_MODES",
            "VALID_FOLD_MODES",
            "VALID_PAPER_STYLES",
            "VALID_PEN_INSTRUMENTS",
            "limpar_texto_ia",
            "load_project",
            "_normalizar_estado_projeto",
            "normalizar_finish_mode_estado",
            "normalizar_fold_mode_estado",
            "normalizar_pen_instrument_estado",
            "normalizar_regioes",
            "save_project",
        )
    },
    **{
        name: ("handwrite.templates", name)
        for name in (
            "get_template_metadata",
            "get_template_state",
            "list_templates",
            "normalizar_idioma_template",
        )
    },
    **{
        name: ("handwrite.markup", name)
        for name in (
            "MAX_PROJECT_FIGURES",
            "decode_figure_base64",
            "open_validated_figure_bytes",
            "validate_figure_id",
        )
    },
    **{
        name: ("handwrite.renderer", name)
        for name in (
            "MAX_RENDER_PAGES",
            "iter_renderizar_paginas",
            "renderizar_lista_pdf_regioes",
            "renderizar_paginas",
            "renderizar_texto",
        )
    },
    "calcular_escala_auto_ajuste": (
        "handwrite.renderer_pdf_regions",
        "calcular_escala_auto_ajuste",
    ),
    "renderizar_sprites_pdf_regioes": (
        "handwrite.renderer_pdf_regions",
        "renderizar_sprites_pdf_regioes",
    ),
    **{
        name: ("handwrite.importers", name)
        for name in (
            "import_document_file",
            "import_docx",
            "import_markdown",
            "import_pdf_text",
            "import_text",
        )
    },
    **{
        name: ("handwrite.sheets", name)
        for name in ("build_layout_for_sheet_type", "gerar_folha")
    },
}


def _resolve_lazy_export(name: str) -> Any:
    if name in globals():
        return globals()[name]
    module_name, attribute_name = _LAZY_BRIDGE_EXPORTS[name]
    value = getattr(importlib.import_module(module_name), attribute_name)
    globals()[name] = value
    return value


def __getattr__(name: str) -> Any:
    if name not in _LAZY_BRIDGE_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    return _resolve_lazy_export(name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_BRIDGE_EXPORTS))


PREVIEW_MAX_WIDTH_PX = 1100
PDF_REGIONS_PREVIEW_MAX_WIDTH_PX = 1600
PREVIEW_JPEG_QUALITY = 92
PREVIEW_CONTINUOUS_DPI = 135
PREVIEW_CONTINUOUS_JPEG_QUALITY = 78
PDF_REGIONS_PREVIEW_MIN_DPI = 120
PDF_REGIONS_PREVIEW_MAX_DPI = 150
PREVIEW_DEFAULT_MAX_PAGES = 10

SUPPORTED_UI_LANGUAGES: tuple[str, ...] = ("pt-BR", "en", "es", "ru", "fr")
SUPPORTED_UI_THEMES: tuple[str, ...] = ("system", "light", "dark")

EDITOR_SPLIT_RATIO_DEFAULT = 0.5
EDITOR_SPLIT_RATIO_MIN = 0.28
EDITOR_SPLIT_RATIO_MAX = 0.72

DROP_PROJECT_EXTS: frozenset[str] = frozenset({".hwpy"})
DROP_LAYOUT_EXTS: frozenset[str] = frozenset({".json"})
DROP_DOCUMENT_EXTS: frozenset[str] = frozenset({".docx", ".md", ".markdown", ".txt", ".pdf"})
DROP_IMAGE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
)
DROP_SCAN_EXTS: frozenset[str] = DROP_IMAGE_EXTS | frozenset({".pdf"})
DROP_PAPER_EXTS: frozenset[str] = DROP_IMAGE_EXTS | frozenset({".pdf"})
DROP_MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MiB
DROP_MAX_FILES = 64
DROP_ORPHAN_MAX_AGE_S = 3600.0
_ACTIVE_DROP_TEMP_DIRS: set[str] = set()
_ACTIVE_DROP_TEMP_DIRS_LOCK = threading.Lock()
_UNSAFE_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RE = re.compile(r"\s+")
_ASCII_WHITESPACE_CHARS = (
    " ",
    "\n",
    "\r",
    "\t",
    "\f",
    "\v",
    "\x1c",
    "\x1d",
    "\x1e",
    "\x1f",
)

GITHUB_REPO = "MKDV13/handwrite-py"
GITHUB_RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_WEB_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
ALLOWED_RELEASE_PATH_PREFIX = f"/{GITHUB_REPO}/releases"
STORE_PAGE_URL = "https://mkdv.itch.io/handwritepy"
ITCH_API_HOST = "api.itch.io"
ITCH_TARGET = "mkdv/handwritepy"
ITCH_CHANNEL = "windows"
ITCH_LATEST_URL = (
    f"https://{ITCH_API_HOST}/wharf/latest?target={ITCH_TARGET}"
    f"&channel_name={ITCH_CHANNEL}"
)
OPEN_IN_OS_SAFE_EXTS: frozenset[str] = frozenset({".pdf", ".png", ".jpg", ".jpeg"})
UPDATE_CHECK_TIMEOUT_S = 4.0
UPDATE_CHECK_MAX_BYTES = 512 * 1024


class _RestrictedUpdateRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Permite redirecionamentos apenas para https://api.github.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(str(newurl or "").strip())
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() != "api.github.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
        ):
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"Redirecionamento nao permitido para: {newurl}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _RestrictedStoreRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Permite redirects apenas para HTTPS no host da API do itch.io."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(str(newurl or "").strip())
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() != ITCH_API_HOST
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
        ):
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"Redirecionamento nao permitido para: {newurl}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SEMVER_RE = re.compile(
    r"^\s*[vV]?(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$",
    re.IGNORECASE,
)


def parse_semver(
    version: str | None,
) -> tuple[int, int, int, bool, tuple[tuple[int, int | str], ...]] | None:
    """Converte versao semantica (com prefixo 'v' e pre-release opcional) em tupla ordenavel."""
    if not isinstance(version, str) and version is not None:
        version = str(version)
    if not version:
        return None
    match = _SEMVER_RE.match(version)
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)
    prerelease = match.group(4)
    is_final = prerelease is None
    if prerelease:
        pre_parts = tuple(
            (0, int(part)) if part.isdigit() else (1, part.lower())
            for part in prerelease.split(".")
            if part
        )
    else:
        pre_parts = ()
    return (major, minor, patch, is_final, pre_parts)


def is_newer_version(latest: str | None, current: str | None) -> bool:
    """Retorna True se 'latest' for estritamente mais recente que 'current'."""
    parsed_latest = parse_semver(latest)
    parsed_current = parse_semver(current)
    if parsed_latest is None or parsed_current is None:
        return False
    return parsed_latest > parsed_current


def _is_allowed_release_url(url: str | None) -> bool:
    """Valida que a URL pertence estritamente a pagina de releases do repositorio permitido."""
    if not url:
        return False
    text = str(url).strip()
    if (
        not text
        or "\\" in text
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text)
    ):
        return False
    parsed = urlparse(text)
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
    ):
        return False
    if parsed.params:
        return False

    raw_path = parsed.path
    decoded_once = unquote(raw_path)
    decoded_twice = unquote(decoded_once)
    for candidate in (raw_path, decoded_once, decoded_twice):
        if (
            not candidate
            or "\\" in candidate
            or ";" in candidate
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in candidate)
        ):
            return False
        if any(seg in (".", "..") for seg in candidate.split("/")):
            return False

    raw_norm = posixpath.normpath(raw_path)
    decoded_norm = posixpath.normpath(decoded_once)
    for norm in (raw_norm, decoded_norm):
        if norm != ALLOWED_RELEASE_PATH_PREFIX and not norm.startswith(
            f"{ALLOWED_RELEASE_PATH_PREFIX}/"
        ):
            return False
    return True


def _is_allowed_store_url(url: str | None) -> bool:
    """Aceita somente a página pública exata do canal itch.io."""
    if not isinstance(url, str) or not url:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return False
    return url in (STORE_PAGE_URL, f"{STORE_PAGE_URL}/")


def _normalize_ui_language(lang: str | None, *, strict: bool = False) -> str:
    raw = str(lang or "").strip().lower().replace("_", "-")
    if raw in ("pt", "pt-br") or raw.startswith("pt-"):
        return "pt-BR"
    if raw == "en" or raw.startswith("en-"):
        return "en"
    if raw == "es" or raw.startswith("es-"):
        return "es"
    if raw == "ru" or raw.startswith("ru-"):
        return "ru"
    if raw == "fr" or raw.startswith("fr-"):
        return "fr"
    if strict:
        raise ValueError(
            f"Idioma de interface nao suportado: {lang!r}. "
            "Use: pt, pt-BR, en, es, ru ou fr."
        )
    return "pt-BR"


def _normalize_ui_theme(theme: str | None, *, strict: bool = False) -> str:
    raw = str(theme or "").strip().lower()
    if raw in SUPPORTED_UI_THEMES:
        return raw
    if strict:
        raise ValueError(
            f"Tema de interface nao suportado: {theme!r}. Use: system, light ou dark."
        )
    return "system"


def _normalize_seed(seed: Any, *, strict: bool = False) -> int | None:
    if seed is None:
        return None
    if isinstance(seed, (bool, float)):
        if strict:
            raise ValueError("Seed invalida: informe um numero inteiro ou deixe vazio.")
        return None
    if isinstance(seed, int):
        return seed
    raw = str(seed).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except (ValueError, OverflowError) as exc:
        if strict:
            raise ValueError(
                "Seed invalida: informe um numero inteiro ou deixe vazio."
            ) from exc
        return None


def _normalize_editor_split_ratio(value: Any, *, strict: bool = False) -> float:
    if value is None or isinstance(value, bool):
        if strict:
            raise ValueError("Proporcao do editor invalida: informe um numero finito.")
        return EDITOR_SPLIT_RATIO_DEFAULT
    if isinstance(value, (int, float)):
        num = float(value)
    else:
        raw = str(value).strip()
        if not raw:
            if strict:
                raise ValueError(
                    "Proporcao do editor invalida: informe um numero finito."
                )
            return EDITOR_SPLIT_RATIO_DEFAULT
        try:
            num = float(raw)
        except ValueError as exc:
            if strict:
                raise ValueError(
                    "Proporcao do editor invalida: informe um numero finito."
                ) from exc
            return EDITOR_SPLIT_RATIO_DEFAULT

    if not math.isfinite(num):
        if strict:
            raise ValueError("Proporcao do editor invalida: informe um numero finito.")
        return EDITOR_SPLIT_RATIO_DEFAULT

    clamped = min(EDITOR_SPLIT_RATIO_MAX, max(EDITOR_SPLIT_RATIO_MIN, num))
    return round(clamped, 4)


def _sanitize_dropped_filename(raw_name: Any) -> str:
    raw = str(raw_name or "").replace("\\", "/")
    if raw.strip() in (".", ".."):
        raise ValueError("Nome de arquivo invalido.")
    name = Path(raw).name.strip()
    name = _UNSAFE_FILENAME_CHARS_RE.sub("_", name)
    name = name.rstrip(" .")
    if not name or name in (".", ".."):
        raise ValueError("Nome de arquivo invalido.")
    if len(name) > 255:
        p_name = Path(name)
        ext = p_name.suffix
        if ext and len(ext) < 64:
            max_stem = 255 - len(ext)
            stem = p_name.stem[:max_stem].rstrip(" .")
            name = f"{stem}{ext}" if stem else name[:255].rstrip(" .")
        else:
            name = name[:255].rstrip(" .")
    if not name or name in (".", ".."):
        raise ValueError("Nome de arquivo invalido.")
    base_stem = name.split(".", 1)[0].strip().upper()
    if base_stem in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Nome de arquivo reservado nao permitido: {name!r}")
    return name


def _decode_dropped_base64(content_b64: Any, *, max_bytes: int | None = None) -> bytes:
    limit = DROP_MAX_FILE_BYTES if max_bytes is None else int(max_bytes)
    if not isinstance(content_b64, str) or not content_b64.strip():
        raise ValueError("Conteudo base64 invalido.")

    b64_str = content_b64.strip()
    if b64_str[:5].lower() == "data:" and "," in b64_str:
        b64_str = b64_str.split(",", 1)[1]
    max_b64_len = limit * 4 // 3 + 16
    if len(b64_str) > max_b64_len:
        raise ValueError(
            f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB."
        )
    if not b64_str.isascii() or any(ws in b64_str for ws in _ASCII_WHITESPACE_CHARS):
        b64_str = _WHITESPACE_RE.sub("", b64_str)
    if not b64_str:
        raise ValueError("Arquivo vazio nao pode ser importado.")

    if len(b64_str) > max_b64_len:
        raise ValueError(
            f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB."
        )

    try:
        raw = base64.b64decode(b64_str, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Conteudo base64 invalido.") from exc

    if len(raw) == 0:
        raise ValueError("Arquivo vazio nao pode ser importado.")
    if len(raw) > limit:
        raise ValueError(
            f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB."
        )
    return raw


def _allowed_exts_for_drop_kind(kind: str) -> tuple[str, frozenset[str]]:
    kind_norm = str(kind or "").strip().lower()
    mapping: dict[str, frozenset[str]] = {
        "project": DROP_PROJECT_EXTS,
        "scan": DROP_SCAN_EXTS,
        "layout": DROP_LAYOUT_EXTS,
        "paper": DROP_PAPER_EXTS,
        "pdf_list": DROP_PAPER_EXTS,
        "figure": DROP_IMAGE_EXTS,
        "document": DROP_DOCUMENT_EXTS,
    }
    if kind_norm not in mapping:
        raise ValueError(f"Tipo de destino invalido para drag-and-drop: {kind!r}")
    return kind_norm, mapping[kind_norm]


def _cleanup_temp_dir_path(path_str: str) -> None:
    with _ACTIVE_DROP_TEMP_DIRS_LOCK:
        _ACTIVE_DROP_TEMP_DIRS.discard(path_str)
    shutil.rmtree(path_str, ignore_errors=True)


def _sanitize_batch_id(raw_batch_id: Any) -> str | None:
    if raw_batch_id is None:
        return None
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", str(raw_batch_id))[:48]
    return cleaned or None


def _windows_known_desktop_dir() -> Path | None:
    """Consulta FOLDERID_Desktop via SHGetKnownFolderPath no Windows."""
    if sys.platform != "win32":
        return None
    try:

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        folder_uuid = uuid.UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}")
        guid = _GUID.from_buffer_copy(folder_uuid.bytes_le)

        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None

        path_ptr = ctypes.c_void_p()
        hr = shell32.SHGetKnownFolderPath(
            ctypes.byref(guid),
            0,
            None,
            ctypes.byref(path_ptr),
        )
        try:
            if hr == 0 and path_ptr.value:
                detected = ctypes.wstring_at(path_ptr.value).strip()
                if detected:
                    return Path(detected).resolve()
        finally:
            if path_ptr.value:
                ole32.CoTaskMemFree(path_ptr)
    except Exception:
        return None
    return None


PAPER_PRESETS: dict[str, dict[str, Any]] = {
    "Pauta Compacta (6 mm)": {"pauta": True, "pauta_mm": 6.0, "paper_style": "ruled"},
    "Pauta Universitária (7 mm)": {"pauta": True, "pauta_mm": 7.0, "paper_style": "ruled"},
    "Pauta Almaço (8 mm)": {"pauta": True, "pauta_mm": 8.0, "paper_style": "ruled"},
    "Pauta Larga (10 mm)": {"pauta": True, "pauta_mm": 10.0, "paper_style": "ruled"},
    "Sem pauta": {"pauta": False, "pauta_mm": 8.0, "paper_style": "blank"},
    "grid_5mm": {"pauta": True, "pauta_mm": 5.0, "paper_style": "grid_5mm"},
    "dot_grid_5mm": {"pauta": True, "pauta_mm": 5.0, "paper_style": "dot_grid_5mm"},
    "millimeter": {"pauta": True, "pauta_mm": 5.0, "paper_style": "millimeter"},
    "binder_holes": {"pauta": True, "pauta_mm": 7.0, "paper_style": "binder_holes"},
    "parchment_aged": {"pauta": False, "pauta_mm": 8.0, "paper_style": "parchment_aged"},
    "kraft_vintage": {"pauta": False, "pauta_mm": 8.0, "paper_style": "kraft_vintage"},
    "Folha personalizada (PDF/Img)": {"pauta": False, "pauta_mm": None, "paper_style": None},
}


def _ok(data: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True, "error": None}
    if data:
        out.update(data)
    return out


def _normalize_ausentes(raw: Iterable[str] | None) -> tuple[list[str], int]:
    """Retorna lista ordenada e sem duplicatas de caracteres ausentes e sua contagem."""
    if not raw:
        return [], 0
    unique_sorted = sorted({str(ch) for ch in raw if ch})
    return unique_sorted, len(unique_sorted)


def _err(
    exc: BaseException | str,
    extra: dict[str, Any] | None = None,
    *,
    code: str | None = None,
    error_code: str | None = None,
    default_code: str = "unexpected",
    context: str | None = None,
    cancelled: bool = False,
    **params: Any,
) -> dict[str, Any]:
    explicit_code = code or error_code
    if explicit_code is None and isinstance(extra, dict):
        explicit_code = extra.get("error_code")
    if explicit_code is not None:
        return make_error(
            explicit_code,
            fallback_msg=str(exc) if exc is not None else None,
            cancelled=cancelled,
            extra=extra,
            **params,
        )
    if isinstance(exc, BaseException):
        return map_exception_to_error(
            exc,
            default_code=default_code,
            context=context,
            extra=extra,
            **params,
        )
    return map_exception_to_error(
        ValueError(str(exc)),
        default_code=default_code,
        context=context,
        extra=extra,
        **params,
    )


def _dialog_constant(webview_mod: Any, name_old: str, name_new: str) -> Any:
    file_dialog_enum = getattr(webview_mod, "FileDialog", None)
    if file_dialog_enum is not None and hasattr(file_dialog_enum, name_new):
        return getattr(file_dialog_enum, name_new)
    return getattr(webview_mod, name_old)


def _extract_single_path(result: Any) -> str | None:
    """Extrai um unico caminho retornado por create_file_dialog."""
    if result is None:
        return None
    if isinstance(result, (list, tuple)):
        return str(result[0]) if result else None
    text = str(result).strip()
    return text or None


def _extract_multiple_paths(result: Any) -> list[str]:
    """Extrai lista de caminhos retornados por create_file_dialog."""
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return [str(p) for p in result if p]
    text = str(result).strip()
    return [text] if text else []


from handwrite.bridge_utils import BridgeUtilsMixin
from handwrite.bridge_figures import BridgeFiguresMixin
from handwrite.bridge_pdf_regions import BridgePdfRegionsMixin
from handwrite.bridge_drops import BridgeDropsMixin
from handwrite.updater import (
    UPDATE_ASSET_FILENAME,  # noqa: F401
    UPDATE_CHECKSUMS_FILENAME,  # noqa: F401
    UPDATE_LAST_LOG_FILENAME,  # noqa: F401
    UPDATE_MAX_DOWNLOAD_BYTES,  # noqa: F401
    UpdateApplyError,  # noqa: F401
    UpdateDownloadCancelled,  # noqa: F401
    UpdateDownloadError,  # noqa: F401
    UpdateDownloadManager,  # noqa: F401
    _RestrictedAssetRedirectHandler,  # noqa: F401
    build_apply_update_env,  # noqa: F401
    cleanup_orphaned_update_artifacts,  # noqa: F401
    cleanup_post_update_backup,  # noqa: F401
    compute_file_sha256,  # noqa: F401
    create_apply_update_script,  # noqa: F401
    detect_bootloader_pid,  # noqa: F401
    download_and_verify_update,  # noqa: F401
    extract_release_assets,  # noqa: F401
    get_detached_creationflags,  # noqa: F401
    get_update_capabilities,  # noqa: F401
    is_allowed_asset_url,  # noqa: F401
    is_valid_pe_executable,  # noqa: F401
    launch_apply_update_helper,  # noqa: F401
    parse_sha256sums,  # noqa: F401
    render_apply_update_script,  # noqa: F401
    resolve_staged_update,  # noqa: F401
    sanitize_release_tag,  # noqa: F401
    verify_file_sha256,  # noqa: F401
)
from handwrite.bridge_updates import BridgeUpdatesMixin
from handwrite.distribution import (
    CHANNEL_ENV_VAR,  # noqa: F401
    CHANNEL_FILE_NAME,  # noqa: F401
    DEFAULT_CHANNEL,  # noqa: F401
    SUPPORTED_CHANNELS,  # noqa: F401
    get_channel,  # noqa: F401
)


class HandwriteBridge(
    BridgeUtilsMixin,
    BridgeFiguresMixin,
    BridgePdfRegionsMixin,
    BridgeDropsMixin,
    BridgeUpdatesMixin,
):
    """API JS exposta ao frontend via pywebview.create_window(..., js_api=bridge)."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        resource_dir: str | Path | None = None,
        window: Any | None = None,
    ) -> None:
        repo_root = _resolve_package_root()
        if base_dir is not None:
            self._base_dir = Path(base_dir).resolve()
        else:
            self._base_dir = resolve_writable_base_dir(fallback_dir=repo_root)

        if resource_dir is not None:
            self._resource_dir = Path(resource_dir).resolve()
        else:
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                self._resource_dir = Path(meipass).resolve()
            elif getattr(sys, "frozen", False):
                self._resource_dir = Path(sys.executable).resolve().parent
            else:
                self._resource_dir = self._base_dir

        self._state_lock = threading.RLock()
        self._pdf_doc_mutation_lock = threading.RLock()
        self._autosave_lock = threading.Lock()
        self._window = window
        self._native_drop_enabled: bool = False
        self._dirty_state: bool = False
        self._closing_approved: bool = False
        self._figures: dict[str, dict[str, Any]] = {}
        self._drop_temp_dir: Path | None = None
        self._drop_temp_finalizer: weakref.finalize | None = None
        self._drop_temp_atexit_cb: Any | None = None
        self._drop_batches_by_kind: dict[str, list[Path]] = {
            "scan": [],
            "layout": [],
            "pdf_list": [],
            "figure": [],
            "document": [],
        }
        self._pdf_region_doc_path: Path | None = None
        self._pdf_region_doc_meta: dict[str, Any] | None = None
        self._pdf_region_doc_allow_auto_embed: bool = False
        self._session_output_dirs: set[Path] = set()
        self._last_update_release: dict[str, Any] | None = None
        self._update_download_manager: UpdateDownloadManager | None = None
        self._update_apply_in_progress: bool = False
        self._shutdown_timer: threading.Timer | None = None
        self._shutdown_event = threading.Event()
        self._ops_lock = threading.RLock()
        self._ops_cond = threading.Condition(self._ops_lock)
        self._active_operations: int = 0
        self._active_cancel_events: set[threading.Event] = set()
        self._protected_temp_paths: dict[str, int] = {}
        self._preview_gen_lock = threading.Lock()
        self._continuous_preview_gen: int = 0
        self._continuous_preview_cancel: threading.Event | None = None
        self._regions_preview_gen: int = 0
        self._regions_preview_cancel: threading.Event | None = None
        self._op_progress_lock = threading.Lock()
        self._op_cancel_event = threading.Event()
        self._op_progress: dict[str, Any] = {
            "active": False,
            "kind": "",
            "current": 0,
            "total": 0,
            "stage": "",
            "cancellable": True,
            "cancelled": False,
        }
        self._cleanup_orphaned_drop_temp_dirs()

    def _begin_progress(
        self,
        kind: str,
        total: int = 0,
        cancellable: bool = True,
        stage: str = "",
    ) -> threading.Event:
        """Inicia estado thread-safe de progresso para polling leve pelo frontend."""
        with self._op_progress_lock:
            self._op_cancel_event = threading.Event()
            if self._shutdown_event.is_set():
                self._op_cancel_event.set()
            self._op_progress = {
                "active": True,
                "kind": str(kind or ""),
                "current": 0,
                "total": max(0, int(total)),
                "stage": str(stage or ""),
                "cancellable": bool(cancellable),
                "cancelled": bool(self._op_cancel_event.is_set()),
            }
            return self._op_cancel_event

    def _update_progress(
        self,
        current: int,
        total: int | None = None,
        stage: str = "",
    ) -> None:
        """Atualiza contador e estagio da operacao ativa sem bloquear a UI."""
        with self._op_progress_lock:
            if not self._op_progress.get("active"):
                return
            self._op_progress["current"] = max(0, int(current))
            if total is not None:
                self._op_progress["total"] = max(0, int(total))
            if stage:
                self._op_progress["stage"] = str(stage)

    def _end_progress(self) -> None:
        """Finaliza o rastreamento de progresso garantindo active=False."""
        with self._op_progress_lock:
            self._op_progress = {
                "active": False,
                "kind": "",
                "current": 0,
                "total": 0,
                "stage": "",
                "cancellable": True,
                "cancelled": False,
            }

    def get_operation_progress(self) -> dict[str, Any]:
        """Retorna snapshot thread-safe do progresso da operacao longa ativa."""
        with self._op_progress_lock:
            return dict(self._op_progress)

    def cancel_active_operation(self) -> dict[str, Any]:
        """Sinaliza cancelamento cooperativo para a operacao longa em andamento."""
        with self._op_progress_lock:
            active = bool(self._op_progress.get("active"))
            kind = str(self._op_progress.get("kind") or "")
            self._op_cancel_event.set()
            if active:
                self._op_progress["cancelled"] = True
        return _ok({"cancelled": True, "active": active, "kind": kind})

    @contextlib.contextmanager
    def _track_operation(
        self,
        *,
        cancel_event: threading.Event | None = None,
        protected_paths: Iterable[str | Path | None] | None = None,
    ) -> Iterator[threading.Event]:
        """Rastreia operacao ativa e protege caminhos temporarios contra remocao."""
        op_cancel = cancel_event if cancel_event is not None else threading.Event()
        resolved_keys: list[str] = []
        if protected_paths:
            seen_keys: set[str] = set()
            for raw_p in protected_paths:
                if raw_p is None or str(raw_p).strip() == "":
                    continue
                try:
                    key = str(Path(raw_p).resolve())
                except OSError:
                    continue
                if key not in seen_keys:
                    seen_keys.add(key)
                    resolved_keys.append(key)

        with self._ops_cond:
            self._active_operations += 1
            self._active_cancel_events.add(op_cancel)
            for key in resolved_keys:
                self._protected_temp_paths[key] = (
                    self._protected_temp_paths.get(key, 0) + 1
                )
            if self._shutdown_event.is_set():
                op_cancel.set()

        try:
            yield op_cancel
        finally:
            with self._ops_cond:
                self._active_cancel_events.discard(op_cancel)
                for key in resolved_keys:
                    next_count = self._protected_temp_paths.get(key, 0) - 1
                    if next_count <= 0:
                        self._protected_temp_paths.pop(key, None)
                    else:
                        self._protected_temp_paths[key] = next_count
                self._active_operations = max(0, self._active_operations - 1)
                if self._active_operations == 0:
                    self._ops_cond.notify_all()

    def _is_temp_path_protected(self, candidate: Path | str) -> bool:
        """Retorna True se algum worker ativo estiver usando candidate ou descendente/ancestral."""
        try:
            cand = Path(candidate).resolve()
        except OSError:
            return False
        cand_str = str(cand)
        with self._ops_cond:
            if not self._protected_temp_paths:
                return False
            for active_str in self._protected_temp_paths:
                if active_str == cand_str:
                    return True
                active_path = Path(active_str)
                if cand in active_path.parents or active_path in cand.parents:
                    return True
        return False

    def _begin_preview_generation(self, kind: str) -> tuple[int, threading.Event]:
        """Inicia nova geracao de preview e cancela cooperativamente a anterior."""
        with self._preview_gen_lock:
            new_ev = threading.Event()
            if self._shutdown_event.is_set():
                new_ev.set()
            if kind == "regions":
                prev = self._regions_preview_cancel
                self._regions_preview_gen += 1
                gen = self._regions_preview_gen
                self._regions_preview_cancel = new_ev
            else:
                prev = self._continuous_preview_cancel
                self._continuous_preview_gen += 1
                gen = self._continuous_preview_gen
                self._continuous_preview_cancel = new_ev
        if prev is not None:
            prev.set()
        return gen, new_ev

    def _is_preview_generation_stale(
        self, kind: str, gen: int, ev: threading.Event
    ) -> bool:
        if ev.is_set() or self._shutdown_event.is_set():
            return True
        with self._preview_gen_lock:
            cur_gen = (
                self._regions_preview_gen
                if kind == "regions"
                else self._continuous_preview_gen
            )
            return cur_gen != gen

    @staticmethod
    def _invalidate_glyph_cache_if_loaded(perfil_dir: Path | None = None) -> None:
        renderer_mod = sys.modules.get("handwrite.renderer")
        if renderer_mod is not None:
            fn = getattr(renderer_mod, "limpar_cache_glifos", None)
            if callable(fn):
                fn(perfil_dir)

    @classmethod
    def _clear_memory_caches_if_loaded(cls) -> None:
        cls._invalidate_glyph_cache_if_loaded(None)
        paper_mod = sys.modules.get("handwrite.paper")
        if paper_mod is not None:
            fn = getattr(paper_mod, "limpar_caches_papel", None)
            if callable(fn):
                fn()

    def shutdown(self, *_args: Any, timeout: float = 5.0) -> dict[str, Any]:
        """Coordena encerramento cooperativo: cancela operacoes, aguarda e limpa temporarios/caches."""
        self._shutdown_event.set()
        with self._op_progress_lock:
            self._op_cancel_event.set()
            if self._op_progress.get("active"):
                self._op_progress["cancelled"] = True
        with self._state_lock:
            timer = self._shutdown_timer
            self._shutdown_timer = None
            manager = self._update_download_manager
        if timer is not None:
            with contextlib.suppress(Exception):
                timer.cancel()
        if manager is not None:
            with contextlib.suppress(Exception):
                if manager.is_active():
                    manager.cancel()
                    manager.wait(timeout=min(1.0, max(0.0, float(timeout))))

        with self._preview_gen_lock:
            if self._continuous_preview_cancel is not None:
                self._continuous_preview_cancel.set()
            if self._regions_preview_cancel is not None:
                self._regions_preview_cancel.set()

        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._ops_cond:
            for ev in list(self._active_cancel_events):
                ev.set()
            while self._active_operations > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    break
                self._ops_cond.wait(timeout=remaining)
            active_remaining = self._active_operations

        cleanup_res: dict[str, Any] = {"cleaned": False}
        with contextlib.suppress(Exception):
            cleanup_res = self._cleanup_dropped_temp_files()
        with contextlib.suppress(Exception):
            self.clear_autosave_draft()
        with contextlib.suppress(Exception):
            self._clear_memory_caches_if_loaded()
        return _ok(
            {
                "shutdown": True,
                "active_remaining": int(active_remaining),
                "cleaned": bool(cleanup_res.get("cleaned", False)),
            }
        )

    def _cleanup_for_exit(self) -> None:
        """Override cooperativo chamado ao finalizar o loop do pywebview."""
        self.shutdown()

    def _parse_render_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Normaliza payload de renderizacao vindo do frontend."""
        if not isinstance(payload, dict):
            raise ValueError("Payload de renderizacao deve ser um dicionario.")

        default_project_state = _resolve_lazy_export("DEFAULT_PROJECT_STATE")
        glifos_dir = self._resolve_profile_dir(
            payload.get("profile") or payload.get("glifos_dir")
        )
        cor_padrao = str(
            payload.get("cor_padrao")
            or payload.get("cor")
            or default_project_state["cor_padrao"]
        ).strip()

        raw_segments = payload.get("segments")
        if raw_segments is None:
            raw_segments = payload.get("segmentos")

        segmentos: list[tuple[str, str]] | None = None
        texto = ""
        if raw_segments is not None:
            segmentos = []
            for item in raw_segments:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    segmentos.append((str(item[0]), str(item[1] or cor_padrao)))
                elif isinstance(item, dict):
                    segmentos.append(
                        (
                            str(item.get("text", "")),
                            str(item.get("color") or cor_padrao),
                        )
                    )
                else:
                    raise ValueError("Segmento invalido no payload.")
        else:
            texto = str(payload.get("texto", ""))

        papel_preset = payload.get("papel_preset")
        if papel_preset is None or str(papel_preset).strip() == "":
            papel_preset = payload.get("paper_preset")
        preset_cfg = None
        if papel_preset is not None and str(papel_preset).strip() != "":
            preset_key = str(papel_preset).strip()
            preset_cfg = PAPER_PRESETS.get(preset_key) or PAPER_PRESETS.get(
                preset_key.lower()
            )

        valid_paper_styles = _resolve_lazy_export("VALID_PAPER_STYLES")

        if "fundo_personalizado" in payload and payload["fundo_personalizado"]:
            fundo_personalizado: str | Path | None = reject_unc_path(
                payload["fundo_personalizado"], "Caminho de fundo personalizado"
            )
            pauta = False
            pauta_mm: float | None = None
            paper_style: str | None = None
        else:
            fundo_personalizado = None
            if "pauta" in payload:
                pauta = bool(payload["pauta"])
            elif preset_cfg is not None:
                pauta = bool(preset_cfg["pauta"])
            else:
                pauta = bool(default_project_state["pauta"])

            if "pauta_mm" in payload:
                raw_pmm = payload["pauta_mm"]
                pauta_mm = (
                    _validate_finite_float(raw_pmm, "pauta_mm", positive=True)
                    if raw_pmm is not None
                    else None
                )
            elif preset_cfg is not None:
                pauta_mm = preset_cfg["pauta_mm"]
            else:
                pauta_mm = float(default_project_state["pauta_mm"])

            raw_paper_style = payload.get("paper_style")
            if (
                isinstance(raw_paper_style, str)
                and raw_paper_style.strip().lower() in valid_paper_styles
            ):
                paper_style = raw_paper_style.strip().lower()
            elif preset_cfg is not None and preset_cfg.get("paper_style") in valid_paper_styles:
                paper_style = str(preset_cfg["paper_style"])
            else:
                paper_style = None

        pen_instrument = _resolve_lazy_export("normalizar_pen_instrument_estado")(
            payload.get("pen_instrument", default_project_state["pen_instrument"])
        )
        fold_mode = _resolve_lazy_export("normalizar_fold_mode_estado")(
            payload.get("fold_mode", default_project_state["fold_mode"])
        )
        finish_mode, modo_escaneado = _resolve_lazy_export(
            "normalizar_finish_mode_estado"
        )(payload)

        seed = _normalize_seed(payload.get("seed"), strict=True)

        max_pag_raw = payload.get("max_paginas")
        if max_pag_raw is not None:
            max_paginas: int | None = _validate_strict_int(max_pag_raw, "max_paginas")
            max_render_pages = _resolve_lazy_export("MAX_RENDER_PAGES")
            if max_paginas <= 0 or max_paginas > max_render_pages:
                raise ValueError(
                    f"max_paginas deve estar entre 1 e {max_render_pages}."
                )
        else:
            max_paginas = None

        escala = _validate_finite_float(
            payload.get("escala", default_project_state["escala"]),
            "escala",
            positive=True,
        )
        espacamento = _validate_finite_float(
            payload.get("espacamento", default_project_state["espacamento"]),
            "espacamento",
            positive=True,
        )

        micro_raw = payload.get(
            "micro_variacao", default_project_state["micro_variacao"]
        )
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(default_project_state["micro_variacao"])
        else:
            try:
                micro_num = float(micro_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "micro_variacao invalido: informe um numero finito."
                ) from exc
            if not math.isfinite(micro_num):
                raise ValueError("micro_variacao invalido: informe um numero finito.")
            micro_variacao = max(0.0, min(1.0, micro_num))

        page_cfg = _resolve_lazy_export("normalizar_config_pagina")(
            page_size_preset=payload.get(
                "page_size_preset", default_project_state["page_size_preset"]
            ),
            page_width_mm=payload.get(
                "page_width_mm", default_project_state["page_width_mm"]
            ),
            page_height_mm=payload.get(
                "page_height_mm", default_project_state["page_height_mm"]
            ),
            page_orientation=payload.get(
                "page_orientation", default_project_state["page_orientation"]
            ),
            page_fit_mode=payload.get(
                "page_fit_mode", default_project_state["page_fit_mode"]
            ),
        )
        quality_cfg = _resolve_lazy_export("normalizar_qualidade_exportacao")(
            export_quality=payload.get(
                "export_quality", default_project_state["export_quality"]
            ),
            scan_effect_scope=payload.get(
                "scan_effect_scope", default_project_state["scan_effect_scope"]
            ),
        )

        return {
            "texto": texto,
            "segmentos": segmentos,
            "glifos_dir": glifos_dir,
            "pauta": pauta,
            "cor": cor_padrao,
            "escala": escala,
            "espacamento": espacamento,
            "seed": seed,
            "max_paginas": max_paginas,
            "latex": bool(payload.get("latex", default_project_state["latex"])),
            "ritmo_humano": bool(
                payload.get("ritmo_humano", default_project_state["ritmo_humano"])
            ),
            "micro_variacao": micro_variacao,
            "pen_instrument": pen_instrument,
            "paper_style": paper_style,
            "fold_mode": fold_mode,
            "finish_mode": finish_mode,
            "transparent_ink": bool(payload.get("transparent_ink", False)),
            "modo_escaneado": modo_escaneado,
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    default_project_state["centralizar_equacoes"],
                )
            ),
            "pauta_mm": pauta_mm,
            "fundo_personalizado": fundo_personalizado,
            "pular_primeira_linha": bool(
                payload.get(
                    "pular_primeira_linha",
                    default_project_state["pular_primeira_linha"],
                )
            ),
            "figuras": self._resolve_render_figures(payload),
            **page_cfg,
            "export_quality": quality_cfg["export_quality"],
        }

    # ------------------------------------------------------------------
    # Figuras anexadas a sessao / projeto .hwpy
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Preferencias de interface e estado inicial
    # ------------------------------------------------------------------

    def render_preview(
        self,
        payload: dict[str, Any],
        page_index: int | None = None,
    ) -> dict[str, Any]:
        """Renderiza apenas a pagina visivel (~135 DPI) em JPEG compacto com cancelamento por geracao."""
        t0 = time.perf_counter()
        req_page_index = 0
        try:
            raw_page_idx = (
                page_index
                if page_index is not None
                else (payload.get("page_index") if isinstance(payload, dict) else None)
            )
            if raw_page_idx is not None:
                req_page_index = _validate_strict_int(raw_page_idx, "page_index")
                if req_page_index < 0:
                    raise ValueError("page_index deve ser >= 0.")
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "cancelled": False,
                    "pages": [],
                    "image": None,
                    "page_index": 0,
                    "total_pages": 0,
                    "num_pages": 0,
                    "truncated": False,
                    "ausentes": [],
                    "ausentes_count": 0,
                    "elapsed_ms": elapsed_ms,
                },
            )

        gen, cancel_event = self._begin_preview_generation("continuous")

        def _cancelled_response() -> dict[str, Any]:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "cancelled": True,
                    "pages": [],
                    "image": None,
                    "page_index": req_page_index,
                    "total_pages": 0,
                    "num_pages": 0,
                    "truncated": False,
                    "ausentes": [],
                    "ausentes_count": 0,
                    "elapsed_ms": elapsed_ms,
                }
            )

        if self._is_preview_generation_stale("continuous", gen, cancel_event):
            return _cancelled_response()

        try:
            params = self._parse_render_payload(payload)
            params.pop("export_quality", None)
            if params["max_paginas"] is None:
                params["max_paginas"] = PREVIEW_DEFAULT_MAX_PAGES
            elif int(params["max_paginas"]) <= 0:
                raise ValueError("max_paginas deve ser maior que zero.")

            info_out: dict[str, Any] = {}
            pages_urls: list[str] = []
            out_w = 0
            out_h = 0
            with self._track_operation(
                cancel_event=cancel_event,
                protected_paths=[params.get("fundo_personalizado")],
            ):
                if self._is_preview_generation_stale("continuous", gen, cancel_event):
                    return _cancelled_response()

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    patched_render = globals().get("renderizar_paginas")
                    ausentes_fallback: list[str] | None = None
                    remaining_pages: list[Any] = []
                    if (
                        patched_render is not None
                        and patched_render
                        is not importlib.import_module("handwrite.renderer").renderizar_paginas
                    ):
                        raw_pages, ausentes_raw = patched_render(
                            **params, info_out=info_out
                        )
                        ausentes_fallback = list(ausentes_raw)
                        remaining_pages = list(raw_pages)
                        page_iter: Any = iter(remaining_pages)
                    else:
                        page_iter = _resolve_lazy_export("iter_renderizar_paginas")(
                            **params,
                            info_out=info_out,
                            render_dpi=PREVIEW_CONTINUOUS_DPI,
                            target_page_index=req_page_index,
                            cancel_event=cancel_event,
                        )
                    try:
                        for pagina in page_iter:
                            if remaining_pages and remaining_pages[0] is pagina:
                                remaining_pages.pop(0)
                            if self._is_preview_generation_stale(
                                "continuous", gen, cancel_event
                            ):
                                with contextlib.suppress(Exception):
                                    pagina.close()
                                return _cancelled_response()
                            rgb: Image.Image | None = None
                            buf: io.BytesIO | None = None
                            try:
                                rgb = pagina.convert("RGB")
                                if rgb.width > PREVIEW_MAX_WIDTH_PX:
                                    ratio = PREVIEW_MAX_WIDTH_PX / float(rgb.width)
                                    new_h = max(1, int(round(rgb.height * ratio)))
                                    resized = rgb.resize(
                                        (PREVIEW_MAX_WIDTH_PX, new_h),
                                        resample=Image.Resampling.LANCZOS,
                                    )
                                    rgb.close()
                                    rgb = resized
                                out_w, out_h = int(rgb.width), int(rgb.height)
                                buf = io.BytesIO()
                                rgb.save(
                                    buf,
                                    format="JPEG",
                                    quality=PREVIEW_CONTINUOUS_JPEG_QUALITY,
                                    optimize=True,
                                )
                                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                                pages_urls.append(f"data:image/jpeg;base64,{b64}")
                            finally:
                                if buf is not None:
                                    buf.close()
                                if rgb is not None:
                                    with contextlib.suppress(Exception):
                                        rgb.close()
                                with contextlib.suppress(Exception):
                                    pagina.close()
                    finally:
                        close_iter = getattr(page_iter, "close", None)
                        if callable(close_iter):
                            close_iter()
                        for pg_left in remaining_pages:
                            with contextlib.suppress(Exception):
                                pg_left.close()

            if info_out.get("cancelled") or self._is_preview_generation_stale(
                "continuous", gen, cancel_event
            ):
                return _cancelled_response()

            ausentes, ausentes_count = _normalize_ausentes(
                ausentes_fallback
                if ausentes_fallback is not None
                else info_out.get("caracteres_ausentes", [])
            )
            total_pages = int(
                info_out.get("total_pages", info_out.get("num_paginas", len(pages_urls)))
            )
            eff_page_index = int(info_out.get("page_index", req_page_index))

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "cancelled": False,
                    "pages": pages_urls,
                    "image": pages_urls[0] if pages_urls else None,
                    "page_index": eff_page_index,
                    "total_pages": total_pages,
                    "num_pages": total_pages,
                    "truncated": bool(info_out.get("truncated", False)),
                    "max_pages": int(params["max_paginas"]),
                    "ausentes": ausentes,
                    "ausentes_count": ausentes_count,
                    "dpi": PREVIEW_CONTINUOUS_DPI,
                    "image_width": out_w,
                    "image_height": out_h,
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            if self._is_preview_generation_stale("continuous", gen, cancel_event):
                return _cancelled_response()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "cancelled": False,
                    "pages": [],
                    "image": None,
                    "page_index": req_page_index,
                    "total_pages": 0,
                    "num_pages": 0,
                    "truncated": False,
                    "ausentes": [],
                    "ausentes_count": 0,
                    "elapsed_ms": elapsed_ms,
                },
            )

    # ------------------------------------------------------------------
    # Preenchimento de Listas em PDF por Regioes
    # ------------------------------------------------------------------
    @staticmethod
    def _encode_preview_image(
        img: Image.Image, *, max_width: int = PREVIEW_MAX_WIDTH_PX
    ) -> tuple[str, int, int]:
        """Codifica PIL Image em JPEG data URL com largura maxima configuravel."""
        rgb = img.convert("RGB")
        try:
            if rgb.width > max_width:
                ratio = max_width / float(rgb.width)
                new_h = max(1, int(round(rgb.height * ratio)))
                resized = rgb.resize(
                    (max_width, new_h),
                    resample=Image.Resampling.LANCZOS,
                )
                rgb.close()
                rgb = resized
            out_w, out_h = rgb.size
            buf = io.BytesIO()
            rgb.save(
                buf,
                format="JPEG",
                quality=PREVIEW_JPEG_QUALITY,
                optimize=True,
            )
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}", int(out_w), int(out_h)
        finally:
            rgb.close()

    # ------------------------------------------------------------------
    # Perfis e inspetor de glifos
    # ------------------------------------------------------------------
    def list_profiles(self) -> dict[str, Any]:
        try:
            return _ok({"profiles": self._available_profiles()})
        except Exception as exc:
            return _err(exc, {"profiles": []})

    def create_profile(
        self,
        nome: str,
        clone_from: str | None = None,
    ) -> dict[str, Any]:
        try:
            if clone_from:
                src_dir = self._resolve_profile_dir(clone_from)
                perfil = clone_profile(src_dir, self._base_dir, nome)
            else:
                perfil = create_profile(self._base_dir, nome)
            return _ok({"profile": perfil})
        except Exception as exc:
            return _err(exc, {"profile": None}, context="profile")

    def list_glyphs(self, profile: str) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            return _ok(list_glyphs(pdir))
        except Exception as exc:
            return _err(exc, context="profile")

    def update_glyph_offset(
        self,
        profile: str,
        char: str,
        index: int,
        delta_px: float,
    ) -> dict[str, Any]:
        try:
            idx = _validate_strict_int(index, "index")
            delta_val = _validate_finite_float(delta_px, "delta_px")
            pdir = self._resolve_profile_dir(profile)
            updated = update_glyph_offset(pdir, char, idx, delta_val)
            self._invalidate_glyph_cache_if_loaded(pdir)
            return _ok({"variation": updated})
        except Exception as exc:
            return _err(exc, context="glyph")

    def delete_glyph_variation(
        self,
        profile: str,
        char: str,
        index: int,
    ) -> dict[str, Any]:
        try:
            idx = _validate_strict_int(index, "index")
            pdir = self._resolve_profile_dir(profile)
            res = delete_glyph_variation(pdir, char, idx)
            self._invalidate_glyph_cache_if_loaded(pdir)
            return _ok(res)
        except Exception as exc:
            return _err(exc, context="glyph")

    def list_digital_charset(
        self,
        charset: str = "pt",
        profile: str | None = None,
    ) -> dict[str, Any]:
        try:
            pdir: Path | None = None
            if profile is not None and str(profile).strip() != "":
                pdir = self._resolve_profile_dir(profile)
            data = build_digital_capture_queue(charset=charset, profile_dir=pdir)
            return _ok(data)
        except Exception as exc:
            return _err(exc)

    def save_digital_glyph(
        self,
        profile: str,
        char: str,
        image_data_url: str,
        baseline_ratio: float | None = None,
    ) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            png_bytes = _decode_dropped_base64(
                image_data_url,
                max_bytes=10 * 1024 * 1024,
            )
            saved = salvar_glifo_digital(
                pdir,
                char,
                png_bytes,
                baseline_ratio=baseline_ratio,
            )
            self._invalidate_glyph_cache_if_loaded(pdir)
            return _ok({"glyph": saved, "profile_dir": str(pdir)})
        except Exception as exc:
            return _err(exc, context="glyph")

    # ------------------------------------------------------------------
    # Texto de IA e projetos .hwpy
    # ------------------------------------------------------------------
    def clean_ai_text(
        self,
        texto: str,
        preservar_latex: bool = False,
        idioma: str = "pt",
    ) -> dict[str, Any]:
        try:
            limpo = _resolve_lazy_export("limpar_texto_ia")(
                str(texto),
                preservar_latex=bool(preservar_latex),
                idioma=str(idioma or "pt"),
            )
            return _ok({"texto": limpo, "changed": limpo != str(texto)})
        except Exception as exc:
            return _err(exc)

    def import_document(
        self,
        file_path: str,
        replace_existing: bool = True,
        page_range: Any = None,
    ) -> dict[str, Any]:
        """Importa documento (.docx, .md, .txt, .pdf) e registra figuras extraidas."""
        try:
            safe_path = reject_unc_path(file_path, "Caminho de documento")
            with self._track_operation(protected_paths=[safe_path]):
                imported = _resolve_lazy_export("import_document_file")(
                    safe_path,
                    page_range=page_range,
                )

            raw_segments = list(imported.get("segments") or [])
            warnings_list = list(imported.get("warnings") or [])
            warning_codes = list(imported.get("warning_codes") or [])
            imported_figures_meta: list[dict[str, Any]] = []
            id_map: dict[str, str] = {}

            for fig in imported.get("figures") or []:
                placeholder_id = str(fig.get("id") or "").strip()
                raw_bytes = fig.get("data")
                fig_name = str(fig.get("name") or f"{placeholder_id or 'figure'}.png")
                mime_hint = fig.get("mime")
                if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
                    continue
                try:
                    fig_meta, _ = self._register_imported_figure_bytes(
                        bytes(raw_bytes),
                        fig_name,
                        mime_hint=mime_hint,
                    )
                except Exception as exc:
                    warnings_list.append(
                        f"Imagem '{fig_name}' nao pode ser registrada: {exc}"
                    )
                    if "docx_image_skipped" not in warning_codes:
                        warning_codes.append("docx_image_skipped")
                    continue
                imported_figures_meta.append(fig_meta)
                if placeholder_id:
                    id_map[placeholder_id] = str(fig_meta["id"])

            if id_map:
                updated_segments: list[dict[str, Any]] = []
                for seg in raw_segments:
                    text = str(seg.get("text") or "")
                    for old_id, new_id in id_map.items():
                        pattern = re.compile(
                            rf"(\[img:){re.escape(old_id)}(?=[|\]])",
                            re.IGNORECASE,
                        )
                        text = pattern.sub(rf"\g<1>{new_id}", text)
                    updated_segments.append(
                        {"text": text, "color": seg.get("color")}
                    )
                raw_segments = updated_segments

            # Remove tags de figuras que eventualmente falharam ao registrar
            skipped_placeholders = {
                str(fig.get("id") or "").strip()
                for fig in (imported.get("figures") or [])
                if str(fig.get("id") or "").strip()
                and str(fig.get("id") or "").strip() not in id_map
            }
            if skipped_placeholders:
                cleaned_segments: list[dict[str, Any]] = []
                for seg in raw_segments:
                    text = str(seg.get("text") or "")
                    for old_id in skipped_placeholders:
                        text = re.sub(
                            rf"(?im)^[ \t]*\[img:{re.escape(old_id)}(?:\|[^\n\]]*)?\][ \t]*\n?",
                            "",
                            text,
                        )
                    if text:
                        cleaned_segments.append(
                            {"text": text, "color": seg.get("color")}
                        )
                raw_segments = cleaned_segments

            payload: dict[str, Any] = {
                "segments": raw_segments,
                "figures": self._list_figures_meta(),
                "imported_figures": imported_figures_meta,
                "warnings": warnings_list,
                "warning_codes": warning_codes,
                "source_type": imported.get("source_type"),
                "filename": imported.get("filename") or Path(safe_path).name,
                "replace_existing": bool(replace_existing),
            }
            if "page_count" in imported:
                payload["page_count"] = int(imported["page_count"])
            return _ok(payload)
        except Exception as exc:
            return _err(
                exc,
                {
                    "segments": [],
                    "figures": self._list_figures_meta(),
                    "imported_figures": [],
                    "warnings": [],
                    "warning_codes": [],
                    "source_type": None,
                    "filename": None,
                },
                context="doc",
            )

    def import_document_dialog(
        self,
        replace_existing: bool = True,
    ) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar e importar .docx, .md, .txt ou .pdf."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=(
                    "Documentos (*.docx;*.md;*.markdown;*.txt;*.pdf)",
                    "Word (*.docx)",
                    "Markdown (*.md;*.markdown)",
                    "Texto (*.txt)",
                    "PDF (*.pdf)",
                ),
                directory=self._get_dialog_dir("last_open_dir", self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if not path:
                return {
                    "ok": False,
                    "cancelled": True,
                    "error": None,
                    "segments": [],
                    "figures": self._list_figures_meta(),
                    "imported_figures": [],
                    "warnings": [],
                    "warning_codes": [],
                    "source_type": None,
                    "filename": None,
                }
            self._remember_dialog_dir("last_open_dir", path)
            return self.import_document(path, replace_existing=replace_existing)
        except Exception as exc:
            return _err(
                exc,
                {
                    "segments": [],
                    "figures": self._list_figures_meta(),
                    "imported_figures": [],
                    "warnings": [],
                    "warning_codes": [],
                    "source_type": None,
                    "filename": None,
                },
            )

    def _autosave_dir(self) -> Path:
        return self._base_dir / "autosave"

    def _autosave_paths(self) -> tuple[Path, Path]:
        autosave_dir = self._autosave_dir()
        return autosave_dir / "recovery.hwpy", autosave_dir / "recovery_meta.json"

    @staticmethod
    def _count_project_chars(state: dict[str, Any]) -> int:
        mode = str(state.get("mode") or "continuous").strip().lower()
        if mode == "pdf_regions":
            regions = state.get("regions")
            if not isinstance(regions, (list, tuple)):
                return 0
            return sum(
                len(str(item.get("text") or ""))
                for item in regions
                if isinstance(item, dict)
            )
        segments = state.get("segments")
        if isinstance(segments, (list, tuple)):
            total = 0
            for seg in segments:
                if isinstance(seg, (list, tuple)) and seg:
                    total += len(str(seg[0]))
                elif isinstance(seg, dict):
                    total += len(str(seg.get("text") or ""))
            return total
        return len(str(state.get("texto") or ""))

    def _clear_autosave_files_locked(self) -> int:
        autosave_dir = self._autosave_dir()
        removed = 0
        targets: list[Path] = list(self._autosave_paths())
        if autosave_dir.is_dir():
            with contextlib.suppress(OSError):
                for entry in autosave_dir.iterdir():
                    if entry.is_file() and entry.suffix.lower() == ".tmp":
                        targets.append(entry)
        seen: set[str] = set()
        for target in targets:
            key = str(target)
            if key in seen:
                continue
            seen.add(key)
            try:
                if target.is_file():
                    target.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def _sanitize_autosave_meta(
        self,
        raw_meta: Any,
        project_state: dict[str, Any],
    ) -> dict[str, Any]:
        meta_dict = raw_meta if isinstance(raw_meta, dict) else {}
        saved_at_raw = meta_dict.get("saved_at")
        saved_at = (
            str(saved_at_raw).strip()
            if saved_at_raw is not None and str(saved_at_raw).strip()
            else datetime.now().astimezone().isoformat(timespec="seconds")
        )
        src_path_raw = meta_dict.get("source_project_path")
        src_path: str | None = None
        if src_path_raw is not None and str(src_path_raw).strip():
            cand = str(src_path_raw).strip()
            if not is_unc_path(cand):
                src_path = cand
        src_name_raw = meta_dict.get("source_project_name")
        if src_name_raw is not None and str(src_name_raw).strip():
            src_name: str | None = str(src_name_raw).strip()
        elif src_path is not None:
            src_name = Path(src_path).name
        else:
            src_name = None
        mode = (
            "pdf_regions"
            if str(project_state.get("mode") or "continuous").strip().lower()
            == "pdf_regions"
            else "continuous"
        )
        regions = project_state.get("regions")
        region_count = len(regions) if isinstance(regions, (list, tuple)) else 0
        return {
            "saved_at": saved_at,
            "source_project_path": src_path,
            "source_project_name": src_name,
            "mode": mode,
            "region_count": region_count,
            "char_count": self._count_project_chars(project_state),
        }

    def _prepare_project_state_for_save(self, state: Any) -> Any:
        if not isinstance(state, dict):
            return state
        state_to_save: dict[str, Any] = dict(state)
        state_to_save["profile"] = self._normalize_profile_id(
            state_to_save.get("profile")
        )
        raw_figs = state_to_save.get("figures")
        with self._state_lock:
            figures_snap = dict(self._figures)
        if raw_figs is None:
            state_to_save["figures"] = [
                {k: v for k, v in entry.items() if k != "thumb_data_url"}
                for entry in figures_snap.values()
            ]
        elif isinstance(raw_figs, list):
            hydrated: list[Any] = []
            for item in raw_figs:
                if isinstance(item, dict) and (
                    item.get("data_b64") or item.get("content_b64")
                ):
                    hydrated.append(item)
                elif (
                    isinstance(item, dict)
                    and str(item.get("id") or "") in figures_snap
                ):
                    hydrated.append(
                        {
                            k: v
                            for k, v in figures_snap[str(item["id"])].items()
                            if k != "thumb_data_url"
                        }
                    )
                elif isinstance(item, str) and item in figures_snap:
                    hydrated.append(
                        {
                            k: v
                            for k, v in figures_snap[item].items()
                            if k != "thumb_data_url"
                        }
                    )
                else:
                    hydrated.append(item)
            state_to_save["figures"] = hydrated
        mode_val = str(state_to_save.get("mode") or "continuous").strip().lower()
        clear_pdf_doc = bool(state_to_save.pop("clear_pdf_document", False))
        if clear_pdf_doc:
            state_to_save["pdf_document"] = None
        elif (
            "pdf_document" in state_to_save
            and state_to_save.get("pdf_document") is None
            and mode_val != "pdf_regions"
        ):
            state_to_save["pdf_document"] = None
        else:
            pdf_document = self._build_pdf_document_state_for_save(
                state_to_save.get("pdf_document")
            )
            if (
                mode_val == "continuous"
                and not state_to_save.get("regions")
                and isinstance(pdf_document, dict)
                and pdf_document.get("path")
            ):
                with self._state_lock:
                    drop_temp_dir = self._drop_temp_dir
                if drop_temp_dir is not None:
                    pdf_path = Path(str(pdf_document["path"])).resolve()
                    drop_root = drop_temp_dir.resolve()
                    if pdf_path.is_relative_to(drop_root):
                        pdf_document = None
            state_to_save["pdf_document"] = pdf_document
        return state_to_save

    def save_autosave_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Grava rascunho de recuperacao atomicamente em autosave/ sem tocar no .hwpy real."""
        if self._shutdown_event.is_set():
            return _ok({"saved": False, "skipped": True, "meta": None})
        if not self._autosave_lock.acquire(blocking=False):
            return _ok({"saved": False, "skipped": True, "meta": None})
        try:
            if not isinstance(payload, dict):
                raise ValueError("Payload de auto-save deve ser um dicionario.")
            if isinstance(payload.get("state"), dict):
                raw_state = dict(payload["state"])
                raw_src_path = payload.get("source_project_path")
                raw_src_name = payload.get("source_project_name")
            else:
                raw_state = dict(payload)
                raw_src_path = raw_state.pop("source_project_path", None)
                raw_src_name = raw_state.pop("source_project_name", None)

            source_project_path: str | None = None
            if raw_src_path is not None and str(raw_src_path).strip():
                source_project_path = reject_unc_path(
                    str(raw_src_path).strip(), "Caminho de projeto de origem"
                )
            source_project_name = (
                str(raw_src_name).strip()
                if raw_src_name is not None and str(raw_src_name).strip()
                else (Path(source_project_path).name if source_project_path else None)
            )

            state_to_save = self._prepare_project_state_for_save(raw_state)
            draft_path, meta_path = self._autosave_paths()
            draft_path.parent.mkdir(parents=True, exist_ok=True)
            _resolve_lazy_export("save_project")(draft_path, state_to_save)
            normalized = _resolve_lazy_export("_normalizar_estado_projeto")(
                state_to_save
            )
            meta = self._sanitize_autosave_meta(
                {
                    "saved_at": datetime.now().astimezone().isoformat(
                        timespec="seconds"
                    ),
                    "source_project_path": source_project_path,
                    "source_project_name": source_project_name,
                },
                normalized,
            )
            atomic_write_json(meta_path, meta, allow_nan=False)
            return _ok({"saved": True, "skipped": False, "meta": meta})
        except Exception as exc:
            return _err(
                exc,
                {"saved": False, "skipped": False, "meta": None},
                context="project",
            )
        finally:
            self._autosave_lock.release()

    def get_autosave_draft_info(self) -> dict[str, Any]:
        """Verifica se ha rascunho integro em autosave/; limpa residuos se corrompido."""
        with self._autosave_lock:
            draft_path, meta_path = self._autosave_paths()
            autosave_dir = self._autosave_dir()
            if not draft_path.is_file() or not meta_path.is_file():
                if autosave_dir.is_dir():
                    self._clear_autosave_files_locked()
                return _ok({"has_draft": False, "meta": None})
            try:
                raw_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(raw_meta, dict):
                    raise ValueError("Metadados de auto-save invalidos.")
                saved_at_raw = raw_meta.get("saved_at")
                if not isinstance(saved_at_raw, str) or not saved_at_raw.strip():
                    raise ValueError("Campo 'saved_at' ausente nos metadados de auto-save.")
                mode_raw = raw_meta.get("mode")
                if not isinstance(mode_raw, str) or mode_raw.strip().lower() not in (
                    "continuous",
                    "pdf_regions",
                ):
                    raise ValueError("Campo 'mode' invalido nos metadados de auto-save.")
                state = _resolve_lazy_export("load_project")(draft_path)
                meta = self._sanitize_autosave_meta(raw_meta, state)
                return _ok({"has_draft": True, "meta": meta})
            except (
                OSError,
                ValueError,
                TypeError,
                json.JSONDecodeError,
                RecursionError,
            ):
                self._clear_autosave_files_locked()
                return _ok({"has_draft": False, "meta": None})

    def restore_autosave_draft(self) -> dict[str, Any]:
        """Carrega e hidrata o estado completo de autosave/recovery.hwpy sem alterar o .hwpy real."""
        with self._autosave_lock:
            try:
                draft_path, meta_path = self._autosave_paths()
                if not draft_path.is_file():
                    raise FileNotFoundError(
                        f"Rascunho de auto-save nao encontrado: {draft_path}"
                    )
                state = _resolve_lazy_export("load_project")(draft_path)
                raw_meta: dict[str, Any] = {}
                if meta_path.is_file():
                    try:
                        parsed_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if isinstance(parsed_meta, dict):
                            raw_meta = parsed_meta
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        raw_meta = {}
                meta = self._sanitize_autosave_meta(raw_meta, state)
                prepared_figures = self._prepare_session_figures(
                    state.get("figures", [])
                )
                pdf_doc_info = self._hydrate_pdf_document_from_project(state)
                with self._state_lock:
                    self._figures = prepared_figures
                    self._dirty_state = True
                raw_profile = str(state.get("profile") or "").strip()
                matched = (
                    self._match_available_profile(raw_profile) if raw_profile else None
                )
                return _ok(
                    {
                        "state": state,
                        "figures_meta": self._list_figures_meta(),
                        "pdf_document_info": pdf_doc_info,
                        "source_project_path": meta["source_project_path"],
                        "source_project_name": meta["source_project_name"],
                        "meta": meta,
                        "resolved_profile": matched["caminho"] if matched else None,
                        "resolved_profile_id": matched["id"] if matched else None,
                        "profile_missing": bool(raw_profile and matched is None),
                    }
                )
            except Exception as exc:
                self._clear_autosave_files_locked()
                return _err(exc, {"state": None}, context="project")

    def clear_autosave_draft(self) -> dict[str, Any]:
        """Remove rascunho de auto-save e arquivos .tmp residuais de forma idempotente."""
        with self._autosave_lock:
            removed = self._clear_autosave_files_locked()
            return _ok({"cleared": True, "removed": removed})

    def save_project(
        self,
        state: dict[str, Any],
        path: str | None = None,
    ) -> dict[str, Any]:
        try:
            destino_str = path
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Projeto HandwritePy (*.hwpy)",),
                        save_filename=get_default_filename(
                            "project", self._current_ui_language()
                        ),
                        directory=self._get_dialog_dir("last_open_dir", self._base_dir),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "path": None,
                        }
                else:
                    raise ValueError("Informe o caminho para salvar o projeto .hwpy.")

            state_to_save = self._prepare_project_state_for_save(state)

            destino_str = reject_unc_path(destino_str, "Caminho de projeto")
            saved_path = _resolve_lazy_export("save_project")(destino_str, state_to_save)
            self._remember_dialog_dir("last_open_dir", saved_path)
            recent = self._record_recent_project(saved_path)
            with self._state_lock:
                self._dirty_state = False
            with contextlib.suppress(Exception):
                self.clear_autosave_draft()
            return _ok({"path": str(saved_path), "recent_projects": recent})
        except Exception as exc:
            return _err(exc, {"path": None}, context="project")

    def load_project(self, path: str | None = None) -> dict[str, Any]:
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "open",
                        allow_multiple=False,
                        file_types=("Projeto HandwritePy (*.hwpy)", "Todos (*.*)"),
                        directory=self._get_dialog_dir("last_open_dir", self._base_dir),
                    )
                    origem_str = _extract_single_path(escolhido)
                    if not origem_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "state": None,
                        }
                else:
                    raise ValueError("Informe o caminho do projeto .hwpy.")

            origem_str = reject_unc_path(origem_str, "Caminho de projeto")
            state = _resolve_lazy_export("load_project")(origem_str)
            prepared_figures = self._prepare_session_figures(state.get("figures", []))
            pdf_doc_info = self._hydrate_pdf_document_from_project(state)
            with self._state_lock:
                self._figures = prepared_figures
                self._dirty_state = False
            self._remember_dialog_dir("last_open_dir", origem_str)
            recent = self._record_recent_project(origem_str)
            raw_profile = str(state.get("profile") or "").strip()
            matched = (
                self._match_available_profile(raw_profile) if raw_profile else None
            )
            return _ok(
                {
                    "path": str(Path(origem_str)),
                    "state": state,
                    "figures_meta": self._list_figures_meta(),
                    "pdf_document_info": pdf_doc_info,
                    "resolved_profile": matched["caminho"] if matched else None,
                    "resolved_profile_id": matched["id"] if matched else None,
                    "profile_missing": bool(raw_profile and matched is None),
                    "recent_projects": recent,
                }
            )
        except Exception as exc:
            return _err(exc, {"state": None}, context="project")

    # ------------------------------------------------------------------
    # Folha-guia, extracao e dialogos de sistema
    # ------------------------------------------------------------------
    def generate_guide(
        self,
        tipo: str = "texto",
        variacoes: int = 3,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        try:
            if output_dir:
                output_dir = reject_unc_path(output_dir, "Diretorio de saida")
            saida_dir = Path(output_dir) if output_dir else (self._base_dir / "saida")
            tipo_norm = str(tipo or "texto").strip().lower()
            if tipo_norm in ("pt-br", "pt_br"):
                tipo_norm = "pt"
            elif tipo_norm.startswith(("fr-", "fr_")):
                tipo_norm = "fr"

            guide_stem = Path(
                get_default_filename("guide_sheet", self._current_ui_language())
            ).stem
            if tipo_norm in ("matematica", "math"):
                pdf_nome, layout_nome = (
                    f"{guide_stem}_matematica.pdf",
                    "layout_matematica.json",
                )
            elif tipo_norm in ("pt", "en", "es", "ru", "fr", "all"):
                pdf_nome, layout_nome = (
                    f"{guide_stem}_{tipo_norm}.pdf",
                    f"layout_{tipo_norm}.json",
                )
            else:
                pdf_nome, layout_nome = f"{guide_stem}_texto.pdf", "layout_texto.json"

            pdf_path = saida_dir / pdf_nome
            layout_path = saida_dir / layout_nome
            var_int = _validate_strict_int(variacoes, "variacoes")
            layout = _resolve_lazy_export("gerar_folha")(
                pdf_path=pdf_path,
                layout_path=layout_path,
                variacoes=var_int,
                tipo=tipo,
            )
            with self._state_lock:
                self._session_output_dirs.add(saida_dir.resolve())
            return _ok(
                {
                    "pdf_path": str(pdf_path),
                    "layout_path": str(layout_path),
                    "num_pages": int(layout["num_pages"]),
                    "num_cells": len(layout["cells"]),
                    "tipo": layout["tipo"],
                    "has_omr": bool(var_int == 3),
                }
            )
        except Exception as exc:
            return _err(exc)

    def import_scan(
        self,
        files: list[str] | str,
        layout_path: str | None = None,
        profile: str | None = None,
        acumular: bool = True,
    ) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            meta_antes: dict[str, Any] = {}
            meta_file = pdir / "metadados.json"
            if meta_file.is_file():
                try:
                    loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        meta_antes = loaded
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    meta_antes = {}
            if _is_readonly_profile(pdir, meta_antes):
                return make_error(
                    "profile_readonly",
                    fallback_msg="Perfil somente-leitura nao aceita importacao.",
                )

            origens_raw = [files] if isinstance(files, str) else list(files)
            if not origens_raw:
                raise ValueError("Nenhum arquivo selecionado para importacao.")
            if len(origens_raw) > DROP_MAX_FILES:
                raise ValueError(
                    f"Quantidade de arquivos excede o limite de {DROP_MAX_FILES}."
                )

            origens: list[Path] = []
            max_mb = max(1, DROP_MAX_FILE_BYTES // (1024 * 1024))
            for raw_f in origens_raw:
                safe_f = reject_unc_path(raw_f, "Caminho de scan")
                src = Path(safe_f)
                if not src.is_file():
                    raise FileNotFoundError(f"Arquivo nao encontrado: {src}")
                if src.suffix.lower() not in DROP_SCAN_EXTS:
                    raise ValueError(
                        f"Extensao de scan nao suportada ({src.suffix or 'sem extensao'}): {src.name}"
                    )
                fsize = src.stat().st_size
                if fsize <= 0:
                    raise ValueError(
                        f"Arquivo vazio nao pode ser importado: {src.name}"
                    )
                if fsize > DROP_MAX_FILE_BYTES:
                    raise ValueError(
                        f"Arquivo excede o limite de {max_mb} MB: {src.name}"
                    )
                origens.append(src)

            layout_str = str(layout_path).strip() if layout_path is not None else ""
            auto_mode = layout_str == ""
            layout_file: Path | None = None
            if not auto_mode:
                layout_str = reject_unc_path(layout_str, "Caminho de layout")
                layout_file = Path(layout_str)
                if not layout_file.is_file():
                    raise FileNotFoundError(
                        f"Arquivo de layout nao encontrado: {layout_file}"
                    )
                if layout_file.suffix.lower() not in DROP_LAYOUT_EXTS:
                    raise ValueError(
                        f"Extensao de layout invalida ({layout_file.suffix or 'sem extensao'}): {layout_file.name}"
                    )
                lsize = layout_file.stat().st_size
                if lsize <= 0:
                    raise ValueError(f"Arquivo de layout vazio: {layout_file.name}")
                if lsize > DROP_MAX_FILE_BYTES:
                    raise ValueError(
                        f"Arquivo de layout excede o limite de {max_mb} MB: {layout_file.name}"
                    )
                _resolve_lazy_export("validar_layout")(layout_file)

            has_pdfs = any(src.suffix.lower() == ".pdf" for src in origens)
            op_cancel = self._begin_progress(
                "import_scan",
                total=len(origens),
                cancellable=True,
                stage="preparing",
            )
            try:
                with contextlib.ExitStack() as stack:
                    stack.enter_context(
                        self._track_operation(
                            cancel_event=op_cancel,
                            protected_paths=origens_raw,
                        )
                    )
                    if has_pdfs:
                        tmp_dir = stack.enter_context(
                            tempfile.TemporaryDirectory(prefix="handwrite_scan_")
                        )
                        tmp_path = Path(tmp_dir)
                        imagens_para_processar: list[Path] = []
                        page_counter = 0
                        for src in origens:
                            if op_cancel.is_set():
                                raise OperationCancelledError("Importacao cancelada.")
                            if src.suffix.lower() == ".pdf":
                                import pypdfium2
                                from handwrite.paper import pdfium_lock

                                with pdfium_lock():
                                    try:
                                        doc = pypdfium2.PdfDocument(str(src))
                                    except Exception as exc:
                                        if "password" in str(exc).lower():
                                            raise ValueError(
                                                f"O arquivo PDF '{src.name}' esta protegido por senha e nao pode ser importado."
                                            ) from exc
                                        raise ValueError(
                                            f"Arquivo PDF invalido: {exc}"
                                        ) from exc
                                    try:
                                        if len(doc) == 0:
                                            raise ValueError(
                                                f"O arquivo PDF '{src.name}' nao possui paginas."
                                            )
                                        if len(doc) > _resolve_lazy_export("DOCUMENT_MAX_PAGES"):
                                            raise ValueError(
                                                f"O arquivo PDF '{src.name}' excede o limite de "
                                                f"{_resolve_lazy_export('DOCUMENT_MAX_PAGES')} paginas."
                                            )
                                        for page_idx in range(len(doc)):
                                            if op_cancel.is_set():
                                                raise OperationCancelledError(
                                                    "Importacao cancelada."
                                                )
                                            page_counter += 1
                                            if page_counter > _resolve_lazy_export("DOCUMENT_MAX_PAGES"):
                                                raise ValueError(
                                                    "Total de paginas excede o limite de "
                                                    f"{_resolve_lazy_export('DOCUMENT_MAX_PAGES')}."
                                                )
                                            page = doc[page_idx]
                                            try:
                                                page_w, page_h = page.get_size()
                                                scale = _resolve_lazy_export("calcular_escala_raster_pdf")(
                                                    page_w, page_h, 300
                                                )
                                                bitmap = page.render(
                                                    scale=scale,
                                                    rev_byteorder=True,
                                                    fill_color=(255, 255, 255, 255),
                                                )
                                                try:
                                                    if (
                                                        bitmap.width * bitmap.height
                                                        > _resolve_lazy_export("DOCUMENT_MAX_PIXELS")
                                                        or max(bitmap.width, bitmap.height)
                                                        > _resolve_lazy_export("DOCUMENT_MAX_RASTER_DIM")
                                                    ):
                                                        raise ValueError(
                                                            f"Pagina {page_counter} de '{src.name}' excede os limites de rasterizacao."
                                                        )
                                                    pil_image = bitmap.to_pil()
                                                    try:
                                                        rgb_image = pil_image.convert("RGB")
                                                        try:
                                                            img_out = (
                                                                tmp_path
                                                                / f"pdf_pagina_{page_counter:03d}.png"
                                                            )
                                                            rgb_image.save(str(img_out))
                                                            imagens_para_processar.append(
                                                                img_out
                                                            )
                                                        finally:
                                                            rgb_image.close()
                                                    finally:
                                                        pil_image.close()
                                                finally:
                                                    bitmap.close()
                                            finally:
                                                page.close()
                                            self._update_progress(
                                                page_counter,
                                                max(page_counter, len(doc)),
                                                "preparing",
                                            )
                                    finally:
                                        doc.close()
                            else:
                                imagens_para_processar.append(src)
                    else:
                        imagens_para_processar = list(origens)

                    self._update_progress(0, len(imagens_para_processar), "extracting")
                    progress_fn = lambda cur, tot, stg="extracting": self._update_progress(cur, tot, stg)  # noqa: E731

                    if not auto_mode:
                        metadados = _resolve_lazy_export("extrair_glifos")(
                            imagens=imagens_para_processar,
                            layout_path=layout_file,
                            saida_dir=pdir,
                            acumular=bool(acumular),
                            exigir_todas_paginas=True,
                            progress_cb=progress_fn,
                            cancel_event=op_cancel,
                        )
                        glifos_dict = metadados.get("glifos", {})
                        self._invalidate_glyph_cache_if_loaded(pdir)
                        return _ok(
                            {
                                "profile_dir": str(pdir),
                                "caracteres_unicos": len(glifos_dict),
                                "total_variacoes": sum(
                                    len(v) for v in glifos_dict.values()
                                ),
                                "auto_detected": False,
                            }
                        )

                    detected: list[dict[str, Any]] = []
                    oriented_paths: list[Path] = []
                    orient_tmp_path: Path | None = None
                    for idx, img_path in enumerate(imagens_para_processar, start=1):
                        if op_cancel.is_set():
                            raise OperationCancelledError("Importacao cancelada.")
                        omr: dict[str, Any] | None = None
                        oriented_bgr = None
                        try:
                            img_bgr = _resolve_lazy_export("_ler_imagem_bgr")(img_path)
                            orient_res = _resolve_lazy_export("orientar_e_detectar_omr")(
                                img_bgr
                            )
                            if orient_res is not None:
                                oriented_bgr, omr = orient_res
                        except Exception:
                            omr = None
                        if omr is None or oriented_bgr is None:
                            return make_error(
                                "scan_no_markers",
                                fallback_msg=(
                                    f"Nao foi possivel identificar a folha-guia automaticamente (pagina {idx}). "
                                    "Verifique a qualidade do scan ou, para folhas antigas sem marcador, "
                                    "selecione o arquivo layout*.json manualmente."
                                ),
                                extra={
                                    "auto_detect_failed": True,
                                    "omr_error_code": "detection_failed",
                                },
                            )
                        rot_deg = int(omr.get("rotation_deg", 0))
                        if rot_deg != 0:
                            import cv2

                            if orient_tmp_path is None:
                                orient_tmp_path = Path(
                                    stack.enter_context(
                                        tempfile.TemporaryDirectory(
                                            prefix="handwrite_orient_"
                                        )
                                    )
                                )
                            rot_out = orient_tmp_path / f"oriented_{idx:03d}.png"
                            ok_enc, enc_buf = cv2.imencode(".png", oriented_bgr)
                            if not ok_enc:
                                raise ValueError(
                                    f"Falha ao codificar imagem orientada (pagina {idx})."
                                )
                            enc_buf.tofile(str(rot_out))
                            oriented_paths.append(rot_out)
                        else:
                            oriented_paths.append(img_path)
                        detected.append(omr)
                        self._update_progress(idx, len(imagens_para_processar), "preparing")

                    tipos_detectados = {str(d["sheet_type"]) for d in detected}
                    if len(tipos_detectados) > 1:
                        tipos_fmt = ", ".join(sorted(tipos_detectados))
                        return make_error(
                            "scan_no_markers",
                            fallback_msg=(
                                f"Foram detectados tipos de folha diferentes no mesmo envio ({tipos_fmt}). "
                                "Envie paginas de um unico tipo por vez ou selecione o arquivo layout*.json manualmente."
                            ),
                            extra={
                                "auto_detect_failed": True,
                                "omr_error_code": "mixed_types",
                            },
                        )

                    sheet_type = str(detected[0]["sheet_type"])
                    layout_mem = _resolve_lazy_export("build_layout_for_sheet_type")(
                        sheet_type
                    )
                    expected_pages = int(layout_mem["num_pages"])
                    page_indices = [int(d["page_index"]) for d in detected]

                    if len(set(page_indices)) != len(page_indices):
                        return make_error(
                            "scan_no_markers",
                            fallback_msg=(
                                "Foram detectadas paginas duplicadas no envio automatico. "
                                "Verifique as imagens selecionadas ou selecione o arquivo layout*.json manualmente."
                            ),
                            extra={
                                "auto_detect_failed": True,
                                "omr_error_code": "duplicate_pages",
                            },
                        )

                    if set(page_indices) != set(range(1, expected_pages + 1)):
                        return make_error(
                            "scan_no_markers",
                            fallback_msg=(
                                f"As paginas detectadas ({sorted(page_indices)}) nao correspondem ao esperado para '{sheet_type}' (1 a {expected_pages}). "
                                "Envie todas as paginas ou selecione o arquivo layout*.json manualmente."
                            ),
                            extra={
                                "auto_detect_failed": True,
                                "omr_error_code": "incomplete_pages",
                            },
                        )

                    imagens_ordenadas = [
                        img_p
                        for _, img_p in sorted(
                            zip(page_indices, oriented_paths, strict=False),
                            key=lambda item: item[0],
                        )
                    ]
                    self._update_progress(0, len(imagens_ordenadas), "extracting")
                    metadados = _resolve_lazy_export("extrair_glifos")(
                        imagens=imagens_ordenadas,
                        layout_path=None,
                        saida_dir=pdir,
                        acumular=bool(acumular),
                        exigir_todas_paginas=True,
                        layout=layout_mem,
                        progress_cb=progress_fn,
                        cancel_event=op_cancel,
                    )

                    glifos_dict = metadados.get("glifos", {})
                    self._invalidate_glyph_cache_if_loaded(pdir)
                    return _ok(
                        {
                            "profile_dir": str(pdir),
                            "caracteres_unicos": len(glifos_dict),
                            "total_variacoes": sum(len(v) for v in glifos_dict.values()),
                            "auto_detected": True,
                            "detected_sheet_type": sheet_type,
                            "detected_pages": sorted(page_indices),
                        }
                    )
            finally:
                self._end_progress()
        except OperationCancelledError:
            return make_error("operation_cancelled", cancelled=True)
        except Exception as exc:
            return _err(exc, default_code="scan_failed", context="scan")

    def _resolve_desktop_dir(self) -> Path:
        known_desktop = _windows_known_desktop_dir()
        if known_desktop is not None:
            return known_desktop

        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; [Environment]::GetFolderPath('Desktop')",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            detected = proc.stdout.strip()
            if proc.returncode == 0 and detected:
                return Path(detected).resolve()
        except Exception:
            pass

        userprofile = os.environ.get("USERPROFILE")
        base_home = Path(userprofile) if userprofile else Path.home()
        cand_onedrive = base_home / "OneDrive" / "Desktop"
        if cand_onedrive.is_dir():
            return cand_onedrive.resolve()
        return (base_home / "Desktop").resolve()

    # ------------------------------------------------------------------
    # Verificacao de atualizacoes (GitHub Releases)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Drag-and-drop nativo e fallback seguro via base64
    # ------------------------------------------------------------------
