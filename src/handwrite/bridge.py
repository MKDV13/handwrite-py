"""Ponte Python <-> Frontend (pywebview js_api) para o handwrite-py."""

from __future__ import annotations

import atexit
import base64
import binascii
import contextlib
import ctypes
import hashlib
import io
import json
import math
import os
import platform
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
import webbrowser
import weakref
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from PIL import Image

from handwrite import __version__

from handwrite.extractor import (
    _ler_imagem_bgr,
    detectar_fiduciais,
    extrair_glifos,
    orientar_e_detectar_omr,
    retificar_pagina,
    validar_layout,
)
from handwrite.markup import (
    MAX_PROJECT_FIGURES,
    decode_figure_base64,
    open_validated_figure_bytes,
    validate_figure_id,
)
from handwrite.paper import (
    DOCUMENT_DEFAULT_PREVIEW_DPI,
    DOCUMENT_EXPORT_DPI,
    DOCUMENT_MAX_PAGES,
    DOCUMENT_MAX_PIXELS,
    DOCUMENT_MAX_RASTER_DIM,
    calcular_escala_raster_pdf,
    inspecionar_documento_paginas,
    rasterizar_pagina_documento,
)
from handwrite.profiles import (
    _WINDOWS_RESERVED_NAMES,
    _is_readonly_profile,
    _resolve_demo_dir,
    _resolve_package_root,
    _validate_finite_float,
    _validate_strict_int,
    atomic_write_json,
    build_digital_capture_queue,
    clone_profile,
    create_profile,
    delete_glyph_variation,
    get_profile_lock,
    is_unc_path,
    list_glyphs,
    list_profiles,
    reject_unc_path,
    resolve_writable_base_dir,
    salvar_glifo_digital,
    update_glyph_offset,
)
from handwrite.projects import (
    DEFAULT_PROJECT_STATE,
    MAX_PROJECT_FIGURES_TOTAL_BYTES,
    PDF_DOCUMENT_EMBED_MAX_BYTES,
    PROJECT_SCHEMA_VERSION,
    limpar_texto_ia,
    load_project,
    normalizar_regioes,
    save_project,
)
from handwrite.renderer import (
    MAX_RENDER_PAGES,
    renderizar_lista_pdf_regioes,
    renderizar_paginas,
    renderizar_texto,
)
from handwrite.sheets import build_layout_for_sheet_type, gerar_folha

PREVIEW_MAX_WIDTH_PX = 1100
PREVIEW_JPEG_QUALITY = 88
PREVIEW_DEFAULT_MAX_PAGES = 10

SUPPORTED_UI_LANGUAGES: tuple[str, ...] = ("pt-BR", "en", "es", "ru", "fr")
SUPPORTED_UI_THEMES: tuple[str, ...] = ("system", "light", "dark")

EDITOR_SPLIT_RATIO_DEFAULT = 0.5
EDITOR_SPLIT_RATIO_MIN = 0.28
EDITOR_SPLIT_RATIO_MAX = 0.72

DROP_PROJECT_EXTS: frozenset[str] = frozenset({".hwpy"})
DROP_LAYOUT_EXTS: frozenset[str] = frozenset({".json"})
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
_ASCII_WHITESPACE_CHARS = (" ", "\n", "\r", "\t", "\f", "\v", "\x1c", "\x1d", "\x1e", "\x1f")

GITHUB_REPO = "MKDV13/handwrite-py"
GITHUB_RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_WEB_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
ALLOWED_RELEASE_PATH_PREFIX = f"/{GITHUB_REPO}/releases"
OPEN_IN_OS_SAFE_EXTS: frozenset[str] = frozenset(
    {".pdf", ".png", ".jpg", ".jpeg"}
)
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

_SEMVER_RE = re.compile(
    r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$",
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
    minor = int(match.group(2) or 0)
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
    if not text or "\\" in text or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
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
            f"Tema de interface nao suportado: {theme!r}. "
            "Use: system, light ou dark."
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
                raise ValueError("Proporcao do editor invalida: informe um numero finito.")
            return EDITOR_SPLIT_RATIO_DEFAULT
        try:
            num = float(raw)
        except ValueError as exc:
            if strict:
                raise ValueError("Proporcao do editor invalida: informe um numero finito.") from exc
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


def _decode_dropped_base64(
    content_b64: Any, *, max_bytes: int | None = None
) -> bytes:
    limit = DROP_MAX_FILE_BYTES if max_bytes is None else int(max_bytes)
    if not isinstance(content_b64, str) or not content_b64.strip():
        raise ValueError("Conteudo base64 invalido.")

    b64_str = content_b64.strip()
    if b64_str[:5].lower() == "data:" and "," in b64_str:
        b64_str = b64_str.split(",", 1)[1]
    max_b64_len = limit * 4 // 3 + 16
    if len(b64_str) > max_b64_len:
        raise ValueError(f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB.")
    if not b64_str.isascii() or any(ws in b64_str for ws in _ASCII_WHITESPACE_CHARS):
        b64_str = _WHITESPACE_RE.sub("", b64_str)
    if not b64_str:
        raise ValueError("Arquivo vazio nao pode ser importado.")

    if len(b64_str) > max_b64_len:
        raise ValueError(f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB.")

    try:
        raw = base64.b64decode(b64_str, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Conteudo base64 invalido.") from exc

    if len(raw) == 0:
        raise ValueError("Arquivo vazio nao pode ser importado.")
    if len(raw) > limit:
        raise ValueError(f"Arquivo excede o limite de {max(1, limit // (1024 * 1024))} MB.")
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
    "Pauta Compacta (6 mm)": {"pauta": True, "pauta_mm": 6.0},
    "Pauta Universitária (7 mm)": {"pauta": True, "pauta_mm": 7.0},
    "Pauta Almaço (8 mm)": {"pauta": True, "pauta_mm": 8.0},
    "Pauta Larga (10 mm)": {"pauta": True, "pauta_mm": 10.0},
    "Sem pauta": {"pauta": False, "pauta_mm": 8.0},
    "Folha personalizada (PDF/Img)": {"pauta": False, "pauta_mm": None},
}


def _ok(data: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True, "error": None}
    if data:
        out.update(data)
    return out


def _err(exc: Exception | str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "error": str(exc)}
    if extra:
        out.update(extra)
    return out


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


class HandwriteBridge:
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
        self._window = window
        self._native_drop_enabled: bool = False
        self._figures: dict[str, dict[str, Any]] = {}
        self._drop_temp_dir: Path | None = None
        self._drop_temp_finalizer: weakref.finalize | None = None
        self._drop_temp_atexit_cb: Any | None = None
        self._drop_batches_by_kind: dict[str, list[Path]] = {
            "scan": [],
            "layout": [],
            "pdf_list": [],
            "figure": [],
        }
        self._pdf_region_doc_path: Path | None = None
        self._pdf_region_doc_meta: dict[str, Any] | None = None
        self._pdf_region_doc_allow_auto_embed: bool = False
        self._session_output_dirs: set[Path] = set()
        self._cleanup_orphaned_drop_temp_dirs()

    def _set_window(self, window: Any | None) -> None:
        """Associa a janela pywebview ativa para dialogos nativos de arquivo."""
        self._window = window
        self._native_drop_enabled = False

    def _demo_dir_override(self) -> Path | None:
        cand_base = self._base_dir / "assets" / "demo_profile"
        if (cand_base / "metadados.json").is_file():
            return cand_base
        cand_res = self._resource_dir / "assets" / "demo_profile"
        if (cand_res / "metadados.json").is_file():
            return cand_res
        return None

    def _resolve_icon_ico(self) -> Path | None:
        for root in (self._base_dir, self._resource_dir):
            cand = root / "assets" / "icon.ico"
            if cand.is_file():
                return cand.resolve()
        return None

    def _available_profiles(self) -> list[dict[str, Any]]:
        return list_profiles(
            self._base_dir,
            demo_dir=self._demo_dir_override(),
            include_builtin_demo=True,
        )

    def _is_authorized_profile_dir(self, candidate: Path) -> bool:
        """Garante que o diretorio de perfil esta contido em perfis/, glifos/ ou demo_profile."""
        try:
            resolved = candidate.resolve()
        except OSError:
            return False
        perfis_root = (self._base_dir / "perfis").resolve()
        if resolved != perfis_root and resolved.is_relative_to(perfis_root):
            return True
        glifos_root = (self._base_dir / "glifos").resolve()
        if resolved == glifos_root and resolved.is_relative_to(glifos_root):
            return True
        demo_dir = _resolve_demo_dir(self._base_dir, self._demo_dir_override())
        if demo_dir is not None:
            try:
                demo_root = demo_dir.resolve()
            except OSError:
                demo_root = None
            if (
                demo_root is not None
                and resolved == demo_root
                and resolved.is_relative_to(demo_root)
            ):
                return True
        return False

    def _match_available_profile(self, ref: str | Path | None) -> dict[str, Any] | None:
        """Localiza perfil disponivel apenas contra _available_profiles() (sem tocar caminhos arbitrários)."""
        if ref is None or str(ref).strip() == "":
            return None
        raw = str(ref).strip()
        if is_unc_path(raw):
            return None
        raw_cf = raw.casefold()
        disponiveis = self._available_profiles()

        for item in disponiveis:
            if item["id"].casefold() == raw_cf:
                return item

        raw_norm = os.path.normcase(os.path.normpath(raw))
        rel_base_norm = (
            os.path.normcase(os.path.normpath(os.path.join(str(self._base_dir), raw)))
            if not os.path.isabs(raw)
            else None
        )
        rel_perfis_norm = (
            os.path.normcase(
                os.path.normpath(os.path.join(str(self._base_dir), "perfis", raw))
            )
            if not os.path.isabs(raw)
            else None
        )

        for item in disponiveis:
            item_path_norm = os.path.normcase(os.path.normpath(item["caminho"]))
            if (
                item["caminho"].casefold() == raw_cf
                or item_path_norm == raw_norm
                or (rel_base_norm is not None and item_path_norm == rel_base_norm)
                or (rel_perfis_norm is not None and item_path_norm == rel_perfis_norm)
            ):
                return item

        for item in disponiveis:
            if item["nome"].casefold() == raw_cf:
                return item

        folder_name = Path(raw.replace("\\", "/")).name.casefold()
        if folder_name == "demo_profile":
            for item in disponiveis:
                if item["id"].casefold() == "demo":
                    return item
        elif folder_name == "glifos":
            for item in disponiveis:
                if item["id"].casefold() == "legacy_glifos":
                    return item
        elif folder_name:
            for item in disponiveis:
                if item["id"].casefold() == folder_name:
                    return item

        return None

    def _normalize_profile_id(self, profile_ref: Any) -> str:
        """Converte referencia de perfil em id estavel para persistencia em .hwpy."""
        if profile_ref is None or str(profile_ref).strip() == "":
            return ""
        matched = self._match_available_profile(profile_ref)
        if matched is not None:
            return str(matched["id"])
        raw = str(profile_ref).strip()
        folder_name = Path(raw.replace("\\", "/")).name.casefold()
        if folder_name == "demo_profile":
            return "demo"
        if folder_name == "glifos":
            return "legacy_glifos"
        return raw

    def _resolve_profile_dir(self, profile: str | Path | None) -> Path:
        """Resolve caminho de perfil estritamente dentro das raizes autorizadas."""
        disponiveis = self._available_profiles()
        if profile is None or str(profile).strip() == "":
            if not disponiveis:
                raise FileNotFoundError(
                    "Nenhum perfil de caligrafia disponivel."
                )
            primeiro = Path(disponiveis[0]["caminho"])
            if not self._is_authorized_profile_dir(primeiro):
                raise ValueError("Perfil padrao fora das pastas autorizadas.")
            return primeiro.resolve()

        ref = reject_unc_path(profile, "Perfil")
        cand = Path(ref)

        if cand.is_absolute():
            if not self._is_authorized_profile_dir(cand):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            if cand.is_dir() and (cand / "metadados.json").is_file():
                return cand.resolve()
            raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

        has_sep_or_parent = "/" in ref or "\\" in ref or ".." in cand.parts
        if has_sep_or_parent:
            for rel_cand in (
                self._base_dir / cand,
                self._base_dir / "perfis" / cand,
            ):
                if (
                    self._is_authorized_profile_dir(rel_cand)
                    and rel_cand.is_dir()
                    and (rel_cand / "metadados.json").is_file()
                ):
                    return rel_cand.resolve()
            if not any(
                self._is_authorized_profile_dir(c)
                for c in (self._base_dir / cand, self._base_dir / "perfis" / cand)
            ):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

        for rel_cand in (
            self._base_dir / "perfis" / cand,
            self._base_dir / cand,
        ):
            if (
                self._is_authorized_profile_dir(rel_cand)
                and rel_cand.is_dir()
                and (rel_cand / "metadados.json").is_file()
            ):
                return rel_cand.resolve()

        matched = self._match_available_profile(ref)
        if matched is not None:
            matched_path = Path(matched["caminho"])
            if not self._is_authorized_profile_dir(matched_path):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            return matched_path.resolve()

        raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

    def _get_active_window(self) -> Any | None:
        """Retorna a janela pywebview ativa (injetada ou webview.windows[0])."""
        if self._window is not None:
            return self._window
        try:
            import webview
        except ImportError:
            return None
        windows = getattr(webview, "windows", None)
        if windows:
            return windows[0]
        return None

    def _open_file_dialog(
        self,
        dialog_kind: str,
        *,
        allow_multiple: bool = False,
        file_types: tuple[str, ...] = (),
        save_filename: str = "",
        directory: str = "",
    ) -> list[str] | str | None:
        """Abre dialogo nativo via pywebview somente quando houver janela ativa."""
        win = self._get_active_window()
        if win is None:
            return None
        import webview  # Importacao tardia para manter pywebview opcional

        if dialog_kind == "save":
            mode = _dialog_constant(webview, "SAVE_DIALOG", "SAVE")
        elif dialog_kind == "folder":
            mode = _dialog_constant(webview, "FOLDER_DIALOG", "FOLDER")
        else:
            mode = _dialog_constant(webview, "OPEN_DIALOG", "OPEN")

        kwargs: dict[str, Any] = {}
        if directory and Path(directory).is_dir():
            kwargs["directory"] = str(Path(directory))
        elif self._base_dir.is_dir():
            kwargs["directory"] = str(self._base_dir)
        if dialog_kind == "open":
            kwargs["allow_multiple"] = allow_multiple
        if file_types and dialog_kind != "folder":
            kwargs["file_types"] = file_types
        if save_filename and dialog_kind == "save":
            kwargs["save_filename"] = save_filename

        return win.create_file_dialog(mode, **kwargs)

    def _parse_render_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Normaliza payload de renderizacao vindo do frontend."""
        if not isinstance(payload, dict):
            raise ValueError("Payload de renderizacao deve ser um dicionario.")

        glifos_dir = self._resolve_profile_dir(
            payload.get("profile") or payload.get("glifos_dir")
        )
        cor_padrao = str(
            payload.get("cor_padrao") or payload.get("cor") or DEFAULT_PROJECT_STATE["cor_padrao"]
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
                        (str(item.get("text", "")), str(item.get("color") or cor_padrao))
                    )
                else:
                    raise ValueError("Segmento invalido no payload.")
        else:
            texto = str(payload.get("texto", ""))

        papel_preset = payload.get("papel_preset")
        preset_cfg = PAPER_PRESETS.get(str(papel_preset)) if papel_preset else None

        if "fundo_personalizado" in payload and payload["fundo_personalizado"]:
            fundo_personalizado: str | Path | None = reject_unc_path(
                payload["fundo_personalizado"], "Caminho de fundo personalizado"
            )
            pauta = False
            pauta_mm: float | None = None
        else:
            fundo_personalizado = None
            if "pauta" in payload:
                pauta = bool(payload["pauta"])
            elif preset_cfg is not None:
                pauta = bool(preset_cfg["pauta"])
            else:
                pauta = bool(DEFAULT_PROJECT_STATE["pauta"])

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
                pauta_mm = float(DEFAULT_PROJECT_STATE["pauta_mm"])

        seed = _normalize_seed(payload.get("seed"), strict=True)

        max_pag_raw = payload.get("max_paginas")
        if max_pag_raw is not None:
            max_paginas: int | None = _validate_strict_int(max_pag_raw, "max_paginas")
            if max_paginas <= 0 or max_paginas > MAX_RENDER_PAGES:
                raise ValueError(
                    f"max_paginas deve estar entre 1 e {MAX_RENDER_PAGES}."
                )
        else:
            max_paginas = None

        escala = _validate_finite_float(
            payload.get("escala", DEFAULT_PROJECT_STATE["escala"]),
            "escala",
            positive=True,
        )
        espacamento = _validate_finite_float(
            payload.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"]),
            "espacamento",
            positive=True,
        )

        micro_raw = payload.get(
            "micro_variacao", DEFAULT_PROJECT_STATE["micro_variacao"]
        )
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(DEFAULT_PROJECT_STATE["micro_variacao"])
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
            "latex": bool(payload.get("latex", DEFAULT_PROJECT_STATE["latex"])),
            "ritmo_humano": bool(
                payload.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
            ),
            "micro_variacao": micro_variacao,
            "modo_escaneado": bool(
                payload.get("modo_escaneado", DEFAULT_PROJECT_STATE["modo_escaneado"])
            ),
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    DEFAULT_PROJECT_STATE["centralizar_equacoes"],
                )
            ),
            "pauta_mm": pauta_mm,
            "fundo_personalizado": fundo_personalizado,
            "pular_primeira_linha": bool(
                payload.get(
                    "pular_primeira_linha",
                    DEFAULT_PROJECT_STATE["pular_primeira_linha"],
                )
            ),
            "figuras": self._resolve_render_figures(payload),
        }

    # ------------------------------------------------------------------
    # Figuras anexadas a sessao / projeto .hwpy
    # ------------------------------------------------------------------
    def _next_figure_id(self) -> str:
        with self._state_lock:
            idx = 1
            while f"fig{idx}" in self._figures:
                idx += 1
            return f"fig{idx}"

    @staticmethod
    def _make_figure_thumb(img: Image.Image) -> str:
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            thumb = Image.alpha_composite(bg, rgba).convert("RGB")
            rgba.close()
            bg.close()
        else:
            thumb = img.convert("RGB")
        try:
            thumb.thumbnail((120, 120), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            thumb.save(buf, format="PNG", optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/png;base64,{b64}"
        finally:
            thumb.close()

    @staticmethod
    def _figure_meta(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(entry["id"]),
            "name": str(entry["name"]),
            "mime": str(entry["mime"]),
            "width": int(entry["width"]),
            "height": int(entry["height"]),
            "thumb_data_url": str(entry.get("thumb_data_url") or ""),
        }

    def _list_figures_meta(self) -> list[dict[str, Any]]:
        with self._state_lock:
            return [self._figure_meta(entry) for entry in self._figures.values()]

    def _build_figure_entry(
        self,
        raw_bytes: bytes,
        filename: str,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        safe_name = _sanitize_dropped_filename(filename)
        ext = Path(safe_name).suffix.lower()
        if ext not in DROP_IMAGE_EXTS:
            raise ValueError(
                f"Extensao de figura nao suportada ({ext or 'sem extensao'}): {safe_name}"
            )
        has_explicit_id = figure_id is not None and str(figure_id).strip() != ""
        with self._state_lock:
            fig_id = (
                validate_figure_id(figure_id)
                if has_explicit_id
                else self._next_figure_id()
            )
            if fig_id not in self._figures and len(self._figures) >= MAX_PROJECT_FIGURES:
                raise ValueError(
                    f"Limite maximo de {MAX_PROJECT_FIGURES} figuras por projeto atingido."
                )
        img, mime = open_validated_figure_bytes(raw_bytes, max_bytes=DROP_MAX_FILE_BYTES)
        try:
            width, height = img.size
            thumb_url = self._make_figure_thumb(img)
        finally:
            img.close()
        return {
            "id": fig_id,
            "name": safe_name,
            "mime": mime,
            "width": int(width),
            "height": int(height),
            "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
            "thumb_data_url": thumb_url,
        }

    def _commit_figure_entry(
        self,
        entry: dict[str, Any],
        *,
        explicit_id: bool = False,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with self._state_lock:
            fig_id = str(entry["id"])
            if not explicit_id and fig_id in self._figures:
                fig_id = self._next_figure_id()
                entry["id"] = fig_id
            if fig_id not in self._figures and len(self._figures) >= MAX_PROJECT_FIGURES:
                raise ValueError(
                    f"Limite maximo de {MAX_PROJECT_FIGURES} figuras por projeto atingido."
                )
            self._figures[fig_id] = entry
            return self._figure_meta(entry), [
                self._figure_meta(item) for item in self._figures.values()
            ]

    def _prepare_session_figures(self, raw_figures: Any) -> dict[str, dict[str, Any]]:
        novas: dict[str, dict[str, Any]] = {}
        total_bytes = 0
        if isinstance(raw_figures, list):
            for entry in raw_figures:
                if not isinstance(entry, dict):
                    continue
                fig_id = validate_figure_id(str(entry.get("id") or ""))
                b64 = str(entry.get("data_b64") or entry.get("content_b64") or "")
                raw_bytes = decode_figure_base64(b64, max_bytes=DROP_MAX_FILE_BYTES)
                total_bytes += len(raw_bytes)
                if total_bytes > MAX_PROJECT_FIGURES_TOTAL_BYTES:
                    max_mb = max(1, MAX_PROJECT_FIGURES_TOTAL_BYTES // (1024 * 1024))
                    raise ValueError(
                        f"Tamanho total das figuras embutidas excede o limite de {max_mb} MB."
                    )
                img, mime = open_validated_figure_bytes(
                    raw_bytes, max_bytes=DROP_MAX_FILE_BYTES
                )
                try:
                    width, height = img.size
                    thumb_url = self._make_figure_thumb(img)
                finally:
                    img.close()
                novas[fig_id] = {
                    "id": fig_id,
                    "name": str(entry.get("name") or fig_id),
                    "mime": mime,
                    "width": int(width),
                    "height": int(height),
                    "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
                    "thumb_data_url": thumb_url,
                }
        return novas

    def _set_session_figures(self, raw_figures: Any) -> None:
        novas = self._prepare_session_figures(raw_figures)
        with self._state_lock:
            self._figures = novas

    def _resolve_render_figures(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._state_lock:
            merged: dict[str, Any] = dict(self._figures)
        raw = payload.get("figures")
        if raw is None:
            raw = payload.get("figuras")
        if not raw:
            return merged
        if isinstance(raw, dict):
            for raw_id, value in raw.items():
                safe_id = validate_figure_id(str(raw_id))
                if isinstance(value, dict) and not (
                    value.get("data_b64") or value.get("content_b64")
                ):
                    continue
                merged[safe_id] = value
        elif isinstance(raw, (list, tuple)):
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                safe_id = validate_figure_id(str(entry.get("id") or ""))
                if not (entry.get("data_b64") or entry.get("content_b64")):
                    continue
                merged[safe_id] = entry
        else:
            raise ValueError("'figures' deve ser uma lista ou dicionario.")
        return merged

    def pick_figure_file(self) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar imagem de figura."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=(
                    "Imagens (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                ),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def attach_figure(
        self,
        path: str | None = None,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        """Anexa uma figura via caminho fornecido ou dialogo nativo do pywebview."""
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    pick = self.pick_figure_file()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"figure": None, "figures": self._list_figures_meta()},
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "figure": None,
                            "figures": self._list_figures_meta(),
                        }
                    origem_str = str(pick["path"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "figure": None,
                        "figures": self._list_figures_meta(),
                    }

            origem_str = reject_unc_path(origem_str, "Caminho de figura")
            src = Path(origem_str)
            if not src.is_file():
                raise FileNotFoundError(f"Arquivo de figura nao encontrado: {src}")
            if src.suffix.lower() not in DROP_IMAGE_EXTS:
                raise ValueError(
                    f"Extensao de figura nao suportada ({src.suffix or 'sem extensao'}): {src.name}"
                )
            if src.stat().st_size > DROP_MAX_FILE_BYTES:
                max_mb = max(1, DROP_MAX_FILE_BYTES // (1024 * 1024))
                raise ValueError(f"Figura excede o limite de {max_mb} MB.")

            entry = self._build_figure_entry(
                src.read_bytes(), src.name, figure_id=figure_id
            )
            explicit_id = figure_id is not None and str(figure_id).strip() != ""
            fig_meta, figs_meta = self._commit_figure_entry(
                entry, explicit_id=explicit_id
            )
            return _ok(
                {
                    "figure": fig_meta,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(exc, {"figure": None, "figures": self._list_figures_meta()})

    def attach_figure_base64(
        self,
        filename: str,
        content_b64: str,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        """Anexa figura enviada em base64 (drag-and-drop fallback / integracao)."""
        try:
            raw = _decode_dropped_base64(content_b64, max_bytes=DROP_MAX_FILE_BYTES)
            entry = self._build_figure_entry(raw, filename, figure_id=figure_id)
            explicit_id = figure_id is not None and str(figure_id).strip() != ""
            fig_meta, figs_meta = self._commit_figure_entry(
                entry, explicit_id=explicit_id
            )
            return _ok(
                {
                    "figure": fig_meta,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(exc, {"figure": None, "figures": self._list_figures_meta()})

    def list_figures(self) -> dict[str, Any]:
        """Lista metadados e miniaturas das figuras anexadas na sessao."""
        try:
            return _ok({"figures": self._list_figures_meta()})
        except Exception as exc:
            return _err(exc, {"figures": []})

    def remove_figure(self, figure_id: str) -> dict[str, Any]:
        """Remove uma figura anexada pelo seu ID seguro."""
        try:
            safe_id = validate_figure_id(figure_id)
            with self._state_lock:
                removed = self._figures.pop(safe_id, None) is not None
                figs_meta = [
                    self._figure_meta(entry) for entry in self._figures.values()
                ]
            return _ok(
                {
                    "removed": removed,
                    "id": safe_id,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(exc, {"removed": False, "figures": self._list_figures_meta()})

    # ------------------------------------------------------------------
    # Preferencias de interface e estado inicial
    # ------------------------------------------------------------------
    def _prefs_path(self) -> Path:
        return self._base_dir / "perfis" / "preferencias.json"

    def _load_ui_preferences(self) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        if not prefs_file.is_file():
            return {}
        try:
            data = json.loads(prefs_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_ui_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        with get_profile_lock(prefs_file.parent):
            prefs_file.parent.mkdir(parents=True, exist_ok=True)
            prefs = self._load_ui_preferences()
            prefs.update(updates)
            atomic_write_json(prefs_file, prefs)
            return prefs

    def set_language(self, language: str) -> dict[str, Any]:
        """Persiste a preferencia de idioma da interface (pt-BR, en, es, ru ou fr)."""
        try:
            norm = _normalize_ui_language(language, strict=True)
            self._save_ui_preferences({"language": norm})
            return _ok({"language": norm})
        except Exception as exc:
            return _err(exc)

    def set_theme(self, theme: str) -> dict[str, Any]:
        """Persiste a preferencia de tema da interface (system, light ou dark)."""
        try:
            norm = _normalize_ui_theme(theme, strict=True)
            self._save_ui_preferences({"theme": norm})
            return _ok({"theme": norm})
        except Exception as exc:
            return _err(exc)

    def set_seed(self, seed: int | str | None) -> dict[str, Any]:
        """Persiste a preferencia de seed de aleatoriedade (inteiro ou None)."""
        try:
            norm = _normalize_seed(seed, strict=True)
            self._save_ui_preferences({"seed": norm})
            return _ok({"seed": norm})
        except Exception as exc:
            return _err(exc)

    def set_editor_split_ratio(self, ratio: float | int | str) -> dict[str, Any]:
        """Persiste e valida a proporcao da divisoria entre Editor e Previa."""
        try:
            norm = _normalize_editor_split_ratio(ratio, strict=True)
            self._save_ui_preferences({"editor_split_ratio": norm})
            return _ok({"editor_split_ratio": norm})
        except Exception as exc:
            return _err(exc)

    def get_initial_state(self) -> dict[str, Any]:
        """Retorna estado inicial do app: perfis, idioma/tema/seed padrao e metadados."""
        try:
            perfis = self._available_profiles()
            default_profile = perfis[0]["caminho"] if perfis else ""
            prefs = self._load_ui_preferences()
            language = _normalize_ui_language(prefs.get("language"), strict=False)
            theme = _normalize_ui_theme(prefs.get("theme"), strict=False)
            seed = _normalize_seed(prefs.get("seed"), strict=False)
            editor_split_ratio = _normalize_editor_split_ratio(
                prefs.get("editor_split_ratio"), strict=False
            )
            return _ok(
                {
                    "app_version": __version__,
                    "app": {
                        "name": "HandwritePy",
                        "version": __version__,
                        "schema_version": PROJECT_SCHEMA_VERSION,
                        "base_dir": str(self._base_dir),
                    },
                    "language": language,
                    "language_configured": bool(prefs.get("language")),
                    "languages": list(SUPPORTED_UI_LANGUAGES),
                    "theme": theme,
                    "seed": seed,
                    "editor_split_ratio": editor_split_ratio,
                    "native_drop_enabled": bool(self._native_drop_enabled),
                    "profiles": perfis,
                    "default_profile": default_profile,
                    "paper_presets": [
                        {"label": k, **v} for k, v in PAPER_PRESETS.items()
                    ],
                    "defaults": dict(DEFAULT_PROJECT_STATE),
                }
            )
        except Exception as exc:
            return _err(exc)

    def render_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Renderiza paginas e retorna JPEGs (<= 1100px largura) em data URL."""
        t0 = time.perf_counter()
        try:
            params = self._parse_render_payload(payload)
            if params["max_paginas"] is None:
                params["max_paginas"] = PREVIEW_DEFAULT_MAX_PAGES
            elif int(params["max_paginas"]) <= 0:
                raise ValueError("max_paginas deve ser maior que zero.")

            info_out: dict[str, Any] = {}
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                paginas, ausentes = renderizar_paginas(**params, info_out=info_out)

            pages_urls: list[str] = []
            try:
                for pagina in paginas:
                    rgb = pagina.convert("RGB")
                    try:
                        if rgb.width > PREVIEW_MAX_WIDTH_PX:
                            ratio = PREVIEW_MAX_WIDTH_PX / float(rgb.width)
                            new_h = max(1, int(round(rgb.height * ratio)))
                            resized = rgb.resize(
                                (PREVIEW_MAX_WIDTH_PX, new_h),
                                resample=Image.Resampling.LANCZOS,
                            )
                            rgb.close()
                            rgb = resized
                        buf = io.BytesIO()
                        rgb.save(
                            buf,
                            format="JPEG",
                            quality=PREVIEW_JPEG_QUALITY,
                            optimize=True,
                        )
                        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                        pages_urls.append(f"data:image/jpeg;base64,{b64}")
                    finally:
                        with contextlib.suppress(Exception):
                            rgb.close()
            finally:
                for pagina in paginas:
                    with contextlib.suppress(Exception):
                        pagina.close()

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "pages": pages_urls,
                    "num_pages": len(pages_urls),
                    "truncated": bool(info_out.get("truncated", False)),
                    "max_pages": int(params["max_paginas"]),
                    "ausentes": list(ausentes),
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "pages": [],
                    "num_pages": 0,
                    "truncated": False,
                    "ausentes": [],
                    "elapsed_ms": elapsed_ms,
                },
            )

    # ------------------------------------------------------------------
    # Preenchimento de Listas em PDF por Regioes
    # ------------------------------------------------------------------
    @staticmethod
    def _encode_preview_image(img: Image.Image) -> tuple[str, int, int]:
        """Codifica PIL Image em JPEG data URL com largura maxima PREVIEW_MAX_WIDTH_PX."""
        rgb = img.convert("RGB")
        try:
            if rgb.width > PREVIEW_MAX_WIDTH_PX:
                ratio = PREVIEW_MAX_WIDTH_PX / float(rgb.width)
                new_h = max(1, int(round(rgb.height * ratio)))
                resized = rgb.resize(
                    (PREVIEW_MAX_WIDTH_PX, new_h),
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

    def _reset_pdf_region_session(self, *, clear_temp_batches: bool = True) -> None:
        with self._state_lock:
            self._pdf_region_doc_path = None
            self._pdf_region_doc_meta = None
            self._pdf_region_doc_allow_auto_embed = False
        if clear_temp_batches:
            self.clear_dropped_temp_files("pdf_list")

    def _resolve_pdf_regions_doc_path(self, explicit_path: str | None = None) -> Path:
        if explicit_path is not None and str(explicit_path).strip():
            safe_path = reject_unc_path(explicit_path, "Caminho do documento")
            cand = Path(safe_path)
            if not cand.is_file():
                raise FileNotFoundError(f"Arquivo da lista nao encontrado: {cand}")
            return cand.resolve()
        with self._state_lock:
            current_path = self._pdf_region_doc_path
        if current_path is not None and current_path.is_file():
            return current_path
        raise FileNotFoundError("Nenhum PDF ou imagem de lista carregado.")

    def _build_pdf_document_state_for_save(
        self, raw_doc: Any
    ) -> dict[str, Any] | None:
        with self._state_lock:
            session_doc_path = self._pdf_region_doc_path
            session_doc_meta = (
                dict(self._pdf_region_doc_meta)
                if isinstance(self._pdf_region_doc_meta, dict)
                else None
            )
            session_allow_auto_embed = self._pdf_region_doc_allow_auto_embed

        doc_path: Path | None = None
        base_meta: dict[str, Any] = {}
        if isinstance(raw_doc, dict):
            base_meta = dict(raw_doc)
            if raw_doc.get("path") and str(raw_doc["path"]).strip():
                safe_raw_path = reject_unc_path(
                    raw_doc["path"], "Caminho em pdf_document"
                )
                cand = Path(safe_raw_path)
                if cand.is_file():
                    doc_path = cand.resolve()
        elif isinstance(raw_doc, str) and raw_doc.strip():
            safe_raw_path = reject_unc_path(raw_doc, "Caminho em pdf_document")
            cand = Path(safe_raw_path)
            if cand.is_file():
                doc_path = cand.resolve()

        if doc_path is None and session_doc_path is not None:
            if session_doc_path.is_file():
                doc_path = session_doc_path

        if doc_path is None and not base_meta:
            return None

        if doc_path is not None:
            can_auto_embed = (
                session_doc_path is not None
                and doc_path == session_doc_path
                and session_allow_auto_embed
            )
            info = session_doc_meta
            if not info or info.get("path") != str(doc_path):
                inspected = inspecionar_documento_paginas(doc_path)
                info = {
                    "name": inspected["name"],
                    "path": str(doc_path),
                    "is_pdf": bool(inspected["is_pdf"]),
                    "page_count": int(inspected["page_count"]),
                }
            payload: dict[str, Any] = {
                "name": str(base_meta.get("name") or info["name"]),
                "path": str(doc_path),
                "is_pdf": bool(info["is_pdf"]),
                "page_count": int(info["page_count"]),
            }
            if base_meta.get("data_b64"):
                payload["data_b64"] = str(base_meta["data_b64"])
            elif (
                can_auto_embed
                and doc_path.stat().st_size <= PDF_DOCUMENT_EMBED_MAX_BYTES
            ):
                payload["data_b64"] = base64.b64encode(doc_path.read_bytes()).decode("ascii")
            return payload

        return base_meta

    def _hydrate_pdf_document_from_project(
        self, state: dict[str, Any]
    ) -> dict[str, Any] | None:
        if state.get("mode") != "pdf_regions":
            self._reset_pdf_region_session(clear_temp_batches=True)
            return None
        doc_meta = state.get("pdf_document")
        if not isinstance(doc_meta, dict):
            self._reset_pdf_region_session(clear_temp_batches=True)
            return None

        raw_path = doc_meta.get("path")
        resolved_path: Path | None = None
        allow_auto_embed = False

        # Prioriza sempre data_b64 embutido sobre qualquer path externo vindo do .hwpy
        # (tambem atua como fallback automatico caso raw_path nao exista).
        if doc_meta.get("data_b64"):
            self._reset_pdf_region_session(clear_temp_batches=False)
            safe_name = _sanitize_dropped_filename(doc_meta.get("name") or "lista.pdf")
            staged = self.receive_dropped_files(
                [{"name": safe_name, "data_b64": str(doc_meta["data_b64"])}],
                kind="pdf_list",
                replace_existing=True,
            )
            if staged.get("ok") and staged.get("path"):
                resolved_path = Path(staged["path"]).resolve()
                allow_auto_embed = True
            else:
                self._reset_pdf_region_session(clear_temp_batches=True)
        else:
            self._reset_pdf_region_session(clear_temp_batches=True)
            if raw_path and str(raw_path).strip():
                raw_path_str = str(raw_path).strip()
                if not is_unc_path(raw_path_str):
                    cand = Path(raw_path_str)
                    if cand.is_file():
                        resolved_path = cand.resolve()
                        allow_auto_embed = False

        if resolved_path is None:
            self._reset_pdf_region_session(clear_temp_batches=True)
            return {
                "missing": True,
                "document": {
                    "name": str(doc_meta.get("name") or "documento.pdf"),
                    "path": None if (raw_path and is_unc_path(str(raw_path))) else raw_path,
                    "is_pdf": bool(doc_meta.get("is_pdf", True)),
                    "page_count": doc_meta.get("page_count"),
                },
                "page_image": None,
                "image_width": 0,
                "image_height": 0,
            }

        try:
            loaded = self._load_pdf_regions_document_internal(
                resolved_path, allow_auto_embed=allow_auto_embed
            )
            if not loaded.get("ok"):
                self._reset_pdf_region_session(clear_temp_batches=True)
                return {
                    "missing": True,
                    "document": {
                        "name": str(doc_meta.get("name") or resolved_path.name),
                        "path": str(resolved_path),
                        "is_pdf": bool(doc_meta.get("is_pdf", True)),
                        "page_count": doc_meta.get("page_count"),
                    },
                    "page_image": None,
                    "image_width": 0,
                    "image_height": 0,
                }
            return {
                "missing": False,
                "document": loaded["document"],
                "page_index": 0,
                "page_image": loaded["page_image"],
                "image_width": loaded["image_width"],
                "image_height": loaded["image_height"],
            }
        except Exception:
            self._reset_pdf_region_session(clear_temp_batches=True)
            return {
                "missing": True,
                "document": {
                    "name": str(doc_meta.get("name") or resolved_path.name),
                    "path": str(resolved_path),
                    "is_pdf": bool(doc_meta.get("is_pdf", True)),
                    "page_count": doc_meta.get("page_count"),
                },
                "page_image": None,
                "image_width": 0,
                "image_height": 0,
            }

    def _load_pdf_regions_document_internal(
        self, doc_path: Path, *, allow_auto_embed: bool = True
    ) -> dict[str, Any]:
        info = inspecionar_documento_paginas(doc_path)
        img, _, _ = rasterizar_pagina_documento(
            doc_path,
            page_index=0,
            dpi=DOCUMENT_DEFAULT_PREVIEW_DPI,
        )
        try:
            data_url, out_w, out_h = self._encode_preview_image(img)
        finally:
            img.close()

        doc_meta = {
            "name": str(info["name"]),
            "path": str(doc_path),
            "is_pdf": bool(info["is_pdf"]),
            "page_count": int(info["page_count"]),
            "pages": list(info["pages"]),
        }
        with self._state_lock:
            self._pdf_region_doc_path = doc_path
            self._pdf_region_doc_meta = doc_meta
            self._pdf_region_doc_allow_auto_embed = allow_auto_embed

        return _ok(
            {
                "document": doc_meta,
                "page_index": 0,
                "page_image": data_url,
                "image_width": out_w,
                "image_height": out_h,
            }
        )

    def pick_pdf_regions_document(self) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar PDF multipagina ou imagem de lista."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=(
                    "Lista em PDF ou Imagem (*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                    "Documentos PDF (*.pdf)",
                    "Imagens (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                ),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def load_pdf_regions_document(self, path: str | None = None) -> dict[str, Any]:
        """Carrega PDF/imagem para preenchimento por regioes e retorna previa da pagina 0."""
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    pick = self.pick_pdf_regions_document()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"document": None, "page_image": None},
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "document": None,
                            "page_image": None,
                        }
                    origem_str = str(pick["path"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "document": None,
                        "page_image": None,
                    }

            origem_str = reject_unc_path(origem_str, "Caminho do documento")
            doc_path = Path(origem_str).resolve()
            return self._load_pdf_regions_document_internal(
                doc_path, allow_auto_embed=True
            )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def load_pdf_regions_document_base64(
        self,
        filename: str,
        content_b64: str,
    ) -> dict[str, Any]:
        """Recebe PDF/imagem em base64 (drag-and-drop), valida em temp e substitui lote anterior."""
        new_batch_dir: Path | None = None
        try:
            staged = self.receive_dropped_files(
                [{"name": filename, "data_b64": content_b64}],
                kind="pdf_list",
                replace_existing=False,
            )
            if not staged.get("ok") or not staged.get("path"):
                return _err(
                    staged.get("error") or "Falha ao salvar documento temporario.",
                    {"document": None, "page_image": None},
                )
            new_path = Path(str(staged["path"])).resolve()
            with self._state_lock:
                for cand_dir in self._drop_batches_by_kind.get("pdf_list", []):
                    cand_resolved = cand_dir.resolve()
                    if cand_resolved in new_path.parents:
                        new_batch_dir = cand_dir
                        break
            if new_batch_dir is None:
                new_batch_dir = new_path.parent

            loaded = self.load_pdf_regions_document(str(new_path))
            if not loaded.get("ok"):
                with self._state_lock:
                    tracked = self._drop_batches_by_kind.get("pdf_list", [])
                    self._drop_batches_by_kind["pdf_list"] = [
                        d for d in tracked if d != new_batch_dir
                    ]
                shutil.rmtree(new_batch_dir, ignore_errors=True)
                return loaded

            prev_dirs: list[Path] = []
            with self._state_lock:
                tracked = self._drop_batches_by_kind.get("pdf_list", [])
                prev_dirs = [d for d in tracked if d != new_batch_dir]
                self._drop_batches_by_kind["pdf_list"] = [new_batch_dir]
            for prev_dir in prev_dirs:
                shutil.rmtree(prev_dir, ignore_errors=True)
            return loaded
        except Exception as exc:
            if new_batch_dir is not None:
                with self._state_lock:
                    tracked = self._drop_batches_by_kind.get("pdf_list", [])
                    self._drop_batches_by_kind["pdf_list"] = [
                        d for d in tracked if d != new_batch_dir
                    ]
                shutil.rmtree(new_batch_dir, ignore_errors=True)
            return _err(exc, {"document": None, "page_image": None})

    def get_pdf_regions_page(
        self,
        page_index: int = 0,
        dpi: int = DOCUMENT_DEFAULT_PREVIEW_DPI,
        path: str | None = None,
    ) -> dict[str, Any]:
        """Retorna imagem base (sem texto manuscrito) de uma pagina especifica."""
        try:
            doc_path = self._resolve_pdf_regions_doc_path(path)
            info = inspecionar_documento_paginas(doc_path)
            img, _, _ = rasterizar_pagina_documento(
                doc_path,
                page_index=int(page_index),
                dpi=int(dpi),
            )
            try:
                data_url, out_w, out_h = self._encode_preview_image(img)
            finally:
                img.close()
            return _ok(
                {
                    "page_index": int(page_index),
                    "page_count": int(info["page_count"]),
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                }
            )
        except Exception as exc:
            return _err(exc, {"page_image": None})

    def _parse_pdf_regions_render_payload(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Payload de renderizacao por regioes deve ser um dicionario.")

        glifos_dir = self._resolve_profile_dir(
            payload.get("profile") or payload.get("glifos_dir")
        )
        cor_hex = str(
            payload.get("cor_padrao")
            or payload.get("cor")
            or DEFAULT_PROJECT_STATE["cor_padrao"]
        ).strip()
        regioes = normalizar_regioes(payload.get("regions"))

        raw_doc = payload.get("pdf_document")
        explicit_path: str | None = None
        if isinstance(raw_doc, dict) and raw_doc.get("path"):
            explicit_path = str(raw_doc["path"])
        elif isinstance(raw_doc, str) and raw_doc.strip():
            explicit_path = raw_doc.strip()
        elif payload.get("document_path"):
            explicit_path = str(payload["document_path"])
        doc_path = self._resolve_pdf_regions_doc_path(explicit_path)

        seed = _normalize_seed(payload.get("seed"), strict=True)
        escala = _validate_finite_float(
            payload.get("escala", DEFAULT_PROJECT_STATE["escala"]),
            "escala",
            positive=True,
        )
        espacamento = _validate_finite_float(
            payload.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"]),
            "espacamento",
            positive=True,
        )

        micro_raw = payload.get(
            "micro_variacao", DEFAULT_PROJECT_STATE["micro_variacao"]
        )
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(DEFAULT_PROJECT_STATE["micro_variacao"])
        else:
            micro_num = float(micro_raw)
            if not math.isfinite(micro_num):
                raise ValueError("micro_variacao invalido: informe um numero finito.")
            micro_variacao = max(0.0, min(1.0, micro_num))

        return {
            "documento": doc_path,
            "regioes": regioes,
            "dir_glifos": glifos_dir,
            "cor_hex": cor_hex,
            "escala": escala,
            "espacamento": espacamento,
            "ritmo_humano": bool(
                payload.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
            ),
            "micro_variacao": micro_variacao,
            "usar_latex": bool(payload.get("latex", DEFAULT_PROJECT_STATE["latex"])),
            "modo_escaneado": bool(
                payload.get("modo_escaneado", DEFAULT_PROJECT_STATE["modo_escaneado"])
            ),
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    DEFAULT_PROJECT_STATE["centralizar_equacoes"],
                )
            ),
            "seed": seed,
            "figuras": self._resolve_render_figures(payload),
        }

    def render_pdf_regions_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Renderiza previa de uma unica pagina com as regioes manuscritas compostas."""
        t0 = time.perf_counter()
        try:
            params = self._parse_pdf_regions_render_payload(payload)
            page_index = int(payload.get("page_index", 0))
            dpi = int(payload.get("dpi", DOCUMENT_DEFAULT_PREVIEW_DPI))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_lista_pdf_regioes(
                    **params,
                    dpi=dpi,
                    page_index=page_index,
                    saida_pdf=None,
                )
            img = res["pages"][0]
            try:
                data_url, out_w, out_h = self._encode_preview_image(img)
            finally:
                img.close()

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "page_index": page_index,
                    "page_count": int(res["page_count"]),
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                    "regions_meta": list(res["regions_meta"]),
                    "overflow_ids": list(res["overflow_ids"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "page_image": None,
                    "regions_meta": [],
                    "overflow_ids": [],
                    "ausentes": [],
                    "elapsed_ms": elapsed_ms,
                },
            )

    def export_pdf_regions(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta todas as paginas do PDF preenchido por regioes em 300 DPI."""
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename="lista_preenchida.pdf",
                        directory=str(self._base_dir / "saida"),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "pdf": None,
                            "num_pages": 0,
                            "overflow_ids": [],
                            "regions_meta": [],
                            "ausentes": [],
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            destino_str = reject_unc_path(destino_str, "Caminho de exportacao")
            destino_path = Path(destino_str)
            if destino_path.suffix.lower() != ".pdf":
                destino_path = destino_path.with_name(f"{destino_path.name}.pdf")

            params = self._parse_pdf_regions_render_payload(payload)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_lista_pdf_regioes(
                    **params,
                    dpi=DOCUMENT_EXPORT_DPI,
                    page_index=None,
                    saida_pdf=destino_path,
                    retornar_paginas=False,
                )
            for pg_img in res.get("pages", ()):
                pg_img.close()
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)

            return _ok(
                {
                    "pdf": str(res["pdf"]),
                    "pngs": [],
                    "num_pages": int(res["page_count"]),
                    "overflow_ids": list(res["overflow_ids"]),
                    "regions_meta": list(res["regions_meta"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "pdf": None,
                    "pngs": [],
                    "num_pages": 0,
                    "overflow_ids": [],
                    "regions_meta": [],
                    "ausentes": [],
                },
            )

    def export_pdf(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta PDF 300 DPI via renderizar_texto (ou por regioes quando mode='pdf_regions')."""
        if isinstance(payload, dict) and payload.get("mode") == "pdf_regions":
            return self.export_pdf_regions(payload, output_path=output_path)
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename="documento.pdf",
                        directory=str(self._base_dir / "saida"),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "pdf": None,
                            "pngs": [],
                            "num_pages": 0,
                            "ausentes": [],
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            destino_str = reject_unc_path(destino_str, "Caminho de exportacao")
            destino_path = Path(destino_str)
            if destino_path.suffix.lower() != ".pdf":
                destino_path = destino_path.with_name(f"{destino_path.name}.pdf")

            params = self._parse_render_payload(payload)
            params.pop("max_paginas", None)
            texto_arg = params.pop("texto")
            segmentos_arg = params.pop("segmentos")
            if segmentos_arg is None:
                segmentos_arg = [(texto_arg, params["cor"])]

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_texto(
                    texto_path=None,
                    saida_path=destino_path,
                    segmentos=segmentos_arg,
                    **params,
                )
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)

            return _ok(
                {
                    "pdf": str(res["pdf"]),
                    "pngs": list(res["pngs"]),
                    "num_pages": int(res["num_paginas"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "pdf": None,
                    "pngs": [],
                    "num_pages": 0,
                    "ausentes": [],
                },
            )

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
            return _err(exc, {"profile": None})

    def list_glyphs(self, profile: str) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            return _ok(list_glyphs(pdir))
        except Exception as exc:
            return _err(exc)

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
            return _ok({"variation": updated})
        except Exception as exc:
            return _err(exc)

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
            return _ok(res)
        except Exception as exc:
            return _err(exc)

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
            return _ok({"glyph": saved, "profile_dir": str(pdir)})
        except Exception as exc:
            return _err(exc)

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
            limpo = limpar_texto_ia(
                str(texto),
                preservar_latex=bool(preservar_latex),
                idioma=str(idioma or "pt"),
            )
            return _ok({"texto": limpo, "changed": limpo != str(texto)})
        except Exception as exc:
            return _err(exc)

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
                        save_filename="projeto.hwpy",
                        directory=str(self._base_dir),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {"ok": False, "cancelled": True, "error": None, "path": None}
                else:
                    raise ValueError("Informe o caminho para salvar o projeto .hwpy.")

            if isinstance(state, dict):
                state_to_save: Any = dict(state)
                state_to_save["profile"] = self._normalize_profile_id(
                    state_to_save.get("profile")
                )
                raw_figs = state_to_save.get("figures")
                with self._state_lock:
                    figures_snap = dict(self._figures)
                if raw_figs is None:
                    state_to_save["figures"] = [
                        {
                            k: v
                            for k, v in entry.items()
                            if k != "thumb_data_url"
                        }
                        for entry in figures_snap.values()
                    ]
                elif isinstance(raw_figs, list):
                    hydrated: list[Any] = []
                    for item in raw_figs:
                        if isinstance(item, dict) and (
                            item.get("data_b64") or item.get("content_b64")
                        ):
                            hydrated.append(item)
                        elif isinstance(item, dict) and str(item.get("id") or "") in figures_snap:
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
                if mode_val == "pdf_regions":
                    state_to_save["pdf_document"] = self._build_pdf_document_state_for_save(
                        state_to_save.get("pdf_document")
                    )
                elif mode_val == "continuous":
                    state_to_save["pdf_document"] = None
            else:
                state_to_save = state

            destino_str = reject_unc_path(destino_str, "Caminho de projeto")
            saved_path = save_project(destino_str, state_to_save)
            return _ok({"path": str(saved_path)})
        except Exception as exc:
            return _err(exc, {"path": None})

    def load_project(self, path: str | None = None) -> dict[str, Any]:
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "open",
                        allow_multiple=False,
                        file_types=("Projeto HandwritePy (*.hwpy)", "Todos (*.*)"),
                        directory=str(self._base_dir),
                    )
                    origem_str = _extract_single_path(escolhido)
                    if not origem_str:
                        return {"ok": False, "cancelled": True, "error": None, "state": None}
                else:
                    raise ValueError("Informe o caminho do projeto .hwpy.")

            origem_str = reject_unc_path(origem_str, "Caminho de projeto")
            state = load_project(origem_str)
            prepared_figures = self._prepare_session_figures(state.get("figures", []))
            pdf_doc_info = self._hydrate_pdf_document_from_project(state)
            with self._state_lock:
                self._figures = prepared_figures
            raw_profile = str(state.get("profile") or "").strip()
            matched = self._match_available_profile(raw_profile) if raw_profile else None
            return _ok(
                {
                    "path": str(Path(origem_str)),
                    "state": state,
                    "figures_meta": self._list_figures_meta(),
                    "pdf_document_info": pdf_doc_info,
                    "resolved_profile": matched["caminho"] if matched else None,
                    "resolved_profile_id": matched["id"] if matched else None,
                    "profile_missing": bool(raw_profile and matched is None),
                }
            )
        except Exception as exc:
            return _err(exc, {"state": None})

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

            if tipo_norm in ("matematica", "math"):
                pdf_nome, layout_nome = "folha_guia_matematica.pdf", "layout_matematica.json"
            elif tipo_norm in ("pt", "en", "es", "ru", "fr", "all"):
                pdf_nome, layout_nome = f"folha_guia_{tipo_norm}.pdf", f"layout_{tipo_norm}.json"
            else:
                pdf_nome, layout_nome = "folha_guia_texto.pdf", "layout_texto.json"

            pdf_path = saida_dir / pdf_nome
            layout_path = saida_dir / layout_nome
            var_int = _validate_strict_int(variacoes, "variacoes")
            layout = gerar_folha(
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
                raise PermissionError("Perfil somente-leitura nao aceita importacao.")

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
                    raise ValueError(f"Arquivo vazio nao pode ser importado: {src.name}")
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
                validar_layout(layout_file)

            has_pdfs = any(src.suffix.lower() == ".pdf" for src in origens)
            with contextlib.ExitStack() as stack:
                if has_pdfs:
                    import pymupdf

                    tmp_dir = stack.enter_context(
                        tempfile.TemporaryDirectory(prefix="handwrite_scan_")
                    )
                    tmp_path = Path(tmp_dir)
                    imagens_para_processar: list[Path] = []
                    page_counter = 0
                    for src in origens:
                        if src.suffix.lower() == ".pdf":
                            with pymupdf.open(str(src)) as doc:
                                if getattr(doc, "needs_pass", False):
                                    raise ValueError(
                                        f"O arquivo PDF '{src.name}' esta protegido por senha e nao pode ser importado."
                                    )
                                if len(doc) == 0:
                                    raise ValueError(
                                        f"O arquivo PDF '{src.name}' nao possui paginas."
                                    )
                                if len(doc) > DOCUMENT_MAX_PAGES:
                                    raise ValueError(
                                        f"O arquivo PDF '{src.name}' excede o limite de {DOCUMENT_MAX_PAGES} paginas."
                                    )
                                for page in doc:
                                    page_counter += 1
                                    if page_counter > DOCUMENT_MAX_PAGES:
                                        raise ValueError(
                                            f"Total de paginas excede o limite de {DOCUMENT_MAX_PAGES}."
                                        )
                                    rect = page.rect
                                    scale = calcular_escala_raster_pdf(
                                        rect.width, rect.height, 300
                                    )
                                    pix = page.get_pixmap(
                                        matrix=pymupdf.Matrix(scale, scale),
                                        colorspace=pymupdf.csRGB,
                                        alpha=False,
                                    )
                                    if (
                                        pix.width * pix.height > DOCUMENT_MAX_PIXELS
                                        or max(pix.width, pix.height) > DOCUMENT_MAX_RASTER_DIM
                                    ):
                                        raise ValueError(
                                            f"Pagina {page_counter} de '{src.name}' excede os limites de rasterizacao."
                                        )
                                    img_out = tmp_path / f"pdf_pagina_{page_counter:03d}.png"
                                    pix.save(str(img_out))
                                    imagens_para_processar.append(img_out)
                        else:
                            imagens_para_processar.append(src)
                else:
                    imagens_para_processar = list(origens)

                if not auto_mode:
                    metadados = extrair_glifos(
                        imagens=imagens_para_processar,
                        layout_path=layout_file,
                        saida_dir=pdir,
                        acumular=bool(acumular),
                        exigir_todas_paginas=True,
                    )
                    glifos_dict = metadados.get("glifos", {})
                    return _ok(
                        {
                            "profile_dir": str(pdir),
                            "caracteres_unicos": len(glifos_dict),
                            "total_variacoes": sum(len(v) for v in glifos_dict.values()),
                            "auto_detected": False,
                        }
                    )

                detected: list[dict[str, Any]] = []
                oriented_paths: list[Path] = []
                orient_tmp_path: Path | None = None
                for idx, img_path in enumerate(imagens_para_processar, start=1):
                    omr: dict[str, Any] | None = None
                    oriented_bgr = None
                    try:
                        img_bgr = _ler_imagem_bgr(img_path)
                        orient_res = orientar_e_detectar_omr(img_bgr)
                        if orient_res is not None:
                            oriented_bgr, omr = orient_res
                    except Exception:
                        omr = None
                    if omr is None or oriented_bgr is None:
                        return _err(
                            f"Nao foi possivel identificar a folha-guia automaticamente (pagina {idx}). "
                            "Verifique a qualidade do scan ou, para folhas antigas sem marcador, "
                            "selecione o arquivo layout*.json manualmente.",
                            {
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
                                    tempfile.TemporaryDirectory(prefix="handwrite_orient_")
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

                tipos_detectados = {str(d["sheet_type"]) for d in detected}
                if len(tipos_detectados) > 1:
                    tipos_fmt = ", ".join(sorted(tipos_detectados))
                    return _err(
                        f"Foram detectados tipos de folha diferentes no mesmo envio ({tipos_fmt}). "
                        "Envie paginas de um unico tipo por vez ou selecione o arquivo layout*.json manualmente.",
                        {
                            "auto_detect_failed": True,
                            "omr_error_code": "mixed_types",
                        },
                    )

                sheet_type = str(detected[0]["sheet_type"])
                layout_mem = build_layout_for_sheet_type(sheet_type)
                expected_pages = int(layout_mem["num_pages"])
                page_indices = [int(d["page_index"]) for d in detected]

                if len(set(page_indices)) != len(page_indices):
                    return _err(
                        "Foram detectadas paginas duplicadas no envio automatico. "
                        "Verifique as imagens selecionadas ou selecione o arquivo layout*.json manualmente.",
                        {
                            "auto_detect_failed": True,
                            "omr_error_code": "duplicate_pages",
                        },
                    )

                if set(page_indices) != set(range(1, expected_pages + 1)):
                    return _err(
                        f"As paginas detectadas ({sorted(page_indices)}) nao correspondem ao esperado para '{sheet_type}' (1 a {expected_pages}). "
                        "Envie todas as paginas ou selecione o arquivo layout*.json manualmente.",
                        {
                            "auto_detect_failed": True,
                            "omr_error_code": "incomplete_pages",
                        },
                    )

                imagens_ordenadas = [
                    img_p
                    for _, img_p in sorted(
                        zip(page_indices, oriented_paths),
                        key=lambda item: item[0],
                    )
                ]
                metadados = extrair_glifos(
                    imagens=imagens_ordenadas,
                    layout_path=None,
                    saida_dir=pdir,
                    acumular=bool(acumular),
                    exigir_todas_paginas=True,
                    layout=layout_mem,
                )

                glifos_dict = metadados.get("glifos", {})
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
        except Exception as exc:
            return _err(exc)

    def pick_paper_file(self) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("PDF ou Imagens (*.pdf;*.png;*.jpg;*.jpeg)",),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_scan_files(self, allow_multiple: bool = True) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=bool(allow_multiple),
                file_types=(
                    "Folhas escaneadas (*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff)",
                    "Documentos PDF (*.pdf)",
                    "Imagens (*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff)",
                ),
                directory=str(self._base_dir),
            )
            paths = _extract_multiple_paths(escolhido)
            return _ok({"files": paths, "cancelled": len(paths) == 0})
        except Exception as exc:
            return _err(exc, {"files": []})

    def pick_folder(self, initial_dir: str | None = None) -> dict[str, Any]:
        try:
            start_dir = str(initial_dir) if initial_dir else str(self._base_dir)
            escolhido = self._open_file_dialog(
                "folder",
                directory=start_dir,
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_project_file(self) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("Projeto HandwritePy (*.hwpy)", "Todos (*.*)"),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_layout_file(self) -> dict[str, Any]:
        try:
            saida_dir = self._base_dir / "saida"
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("Layout JSON (*.json)", "Todos (*.*)"),
                directory=str(saida_dir if saida_dir.is_dir() else self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_project_dialog(self, default_name: str = "projeto.hwpy") -> dict[str, Any]:
        try:
            nome = str(default_name or "projeto.hwpy").strip() or "projeto.hwpy"
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Projeto HandwritePy (*.hwpy)",),
                save_filename=nome,
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".hwpy":
                path = f"{path}.hwpy"
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_pdf_dialog(self, default_name: str = "documento.pdf") -> dict[str, Any]:
        try:
            nome = str(default_name or "documento.pdf").strip() or "documento.pdf"
            saida_dir = self._base_dir / "saida"
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Documentos PDF (*.pdf)",),
                save_filename=nome,
                directory=str(saida_dir if saida_dir.is_dir() else self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".pdf":
                path = f"{path}.pdf"
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def open_profiles_folder(self) -> dict[str, Any]:
        try:
            perfis_dir = self._base_dir / "perfis"
            perfis_dir.mkdir(parents=True, exist_ok=True)
            return self.open_in_os(str(perfis_dir))
        except Exception as exc:
            return _err(exc)

    def open_in_os(self, path: str) -> dict[str, Any]:
        try:
            raw_path = reject_unc_path(path, "Caminho")
            if not raw_path:
                raise ValueError("Informe um caminho valido.")
            alvo = Path(raw_path)
            if not alvo.is_absolute():
                rel_base = self._base_dir / alvo
                if rel_base.exists():
                    alvo = rel_base
            alvo_resolved = alvo.resolve()
            if not alvo_resolved.exists():
                raise FileNotFoundError(f"Arquivo nao encontrado: {alvo}")

            if alvo_resolved.is_dir():
                perfis_dir = (self._base_dir / "perfis").resolve()
                with self._state_lock:
                    session_out_dirs = list(self._session_output_dirs)
                is_allowed_dir = (
                    alvo_resolved.is_relative_to(self._base_dir)
                    or alvo_resolved.is_relative_to(perfis_dir)
                    or any(
                        alvo_resolved == out_dir
                        or alvo_resolved.is_relative_to(out_dir)
                        for out_dir in session_out_dirs
                    )
                )
                if not is_allowed_dir:
                    raise PermissionError(
                        f"Abertura de diretorio nao autorizado bloqueada: {alvo_resolved}"
                    )
            else:
                ext_orig = alvo.suffix.lower()
                ext_resolved = alvo_resolved.suffix.lower()
                if (
                    ext_orig not in OPEN_IN_OS_SAFE_EXTS
                    or ext_resolved not in OPEN_IN_OS_SAFE_EXTS
                ):
                    raise PermissionError(
                        f"Extensao de arquivo nao permitida para abertura no SO: {ext_resolved or 'sem extensao'}"
                    )

            if hasattr(os, "startfile"):
                os.startfile(str(alvo_resolved))
            else:
                webbrowser.open(alvo_resolved.as_uri())
            return _ok({"path": str(alvo_resolved)})
        except Exception as exc:
            return _err(exc)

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

    def criar_atalho_desktop(self) -> dict[str, Any]:
        """Cria um atalho HandwritePy.lnk na Area de Trabalho do Windows."""
        return self._criar_atalho_desktop(desktop_dir=None)

    def _criar_atalho_desktop(
        self, desktop_dir: str | Path | None = None
    ) -> dict[str, Any]:
        """Helper interno para criacao de atalho sem interpolacao na linha PowerShell."""
        try:
            if platform.system() != "Windows":
                return _err(
                    "A criação de atalho na Área de Trabalho é suportada apenas no Windows."
                )

            if getattr(sys, "frozen", False):
                target_path = Path(sys.executable).resolve()
                arguments = ""
                working_dir = target_path.parent
                icon_location = f"{target_path},0"
            else:
                base_main = (self._base_dir / "main.py").resolve()
                repo_main = (_resolve_package_root() / "main.py").resolve()
                script_path = base_main if base_main.is_file() else repo_main
                exe_path = Path(sys.executable).resolve()
                pythonw_path = exe_path.with_name("pythonw.exe")
                target_path = pythonw_path if pythonw_path.is_file() else exe_path
                arguments = f'"{script_path}"'
                working_dir = script_path.parent
                icon_ico = self._resolve_icon_ico()
                icon_location = f"{icon_ico},0" if icon_ico else f"{target_path},0"

            if desktop_dir is not None:
                safe_desk = reject_unc_path(desktop_dir, "Diretorio da Area de Trabalho")
                desk_path = Path(safe_desk).resolve()
            else:
                desk_path = self._resolve_desktop_dir()
            desk_path.mkdir(parents=True, exist_ok=True)
            lnk_path = desk_path / "HandwritePy.lnk"

            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "$WshShell = New-Object -ComObject WScript.Shell; "
                "$Shortcut = $WshShell.CreateShortcut($env:HW_LNK_PATH); "
                "$Shortcut.TargetPath = $env:HW_TARGET_PATH; "
                "$Shortcut.WorkingDirectory = $env:HW_WORKING_DIR; "
                "$Shortcut.Description = 'HandwritePy'; "
                "$Shortcut.IconLocation = $env:HW_ICON_LOCATION; "
                "if ($env:HW_ARGUMENTS) { $Shortcut.Arguments = $env:HW_ARGUMENTS }; "
                "$Shortcut.Save()"
            )
            ps_env = {
                **os.environ,
                "HW_LNK_PATH": str(lnk_path),
                "HW_TARGET_PATH": str(target_path),
                "HW_WORKING_DIR": str(working_dir),
                "HW_ICON_LOCATION": icon_location,
                "HW_ARGUMENTS": arguments,
            }

            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    ps_script,
                ],
                env=ps_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not lnk_path.is_file():
                msg = (
                    proc.stderr
                    or proc.stdout
                    or f"Falha ao criar atalho (código {proc.returncode})."
                ).strip()
                return _err(msg)

            return _ok(
                {
                    "path": str(lnk_path),
                    "target": str(target_path),
                    "icon": icon_location,
                    "message": "Atalho criado com sucesso na Área de Trabalho!",
                }
            )
        except Exception as exc:
            return _err(exc)

    # ------------------------------------------------------------------
    # Verificacao de atualizacoes (GitHub Releases)
    # ------------------------------------------------------------------
    def check_for_updates(self, manual: bool = False) -> dict[str, Any]:
        """Consulta a ultima Release no GitHub sem bloquear nem lancar excecoes."""
        current_version = __version__
        try:
            req = urllib.request.Request(
                GITHUB_RELEASES_API_URL,
                headers={
                    "User-Agent": f"HandwritePy/{current_version}",
                    "Accept": "application/vnd.github+json",
                },
            )
            opener = urllib.request.build_opener(_RestrictedUpdateRedirectHandler())
            with opener.open(req, timeout=UPDATE_CHECK_TIMEOUT_S) as resp:
                raw_bytes = resp.read(UPDATE_CHECK_MAX_BYTES + 1)
            if len(raw_bytes) > UPDATE_CHECK_MAX_BYTES:
                raise ValueError("Resposta da API do GitHub excede o limite de tamanho.")
            raw_body = raw_bytes.decode("utf-8", errors="replace")

            data = json.loads(raw_body)
            if not isinstance(data, dict):
                raise ValueError("Resposta invalida da API do GitHub.")

            tag_name = str(data.get("tag_name") or "").strip()
            if not tag_name:
                return {
                    "ok": True,
                    "has_update": False,
                    "current_version": current_version,
                    "latest_version": None,
                    "release_url": GITHUB_RELEASES_WEB_URL,
                    "error": None,
                }

            latest_version = tag_name.lstrip("vV").strip() or tag_name
            html_url = str(data.get("html_url") or "").strip()
            release_url = (
                html_url
                if _is_allowed_release_url(html_url)
                else GITHUB_RELEASES_WEB_URL
            )
            has_update = is_newer_version(tag_name, current_version)
            return {
                "ok": True,
                "has_update": has_update,
                "current_version": current_version,
                "latest_version": latest_version,
                "release_url": release_url,
                "error": None,
            }
        except urllib.error.HTTPError as exc:
            err_msg = f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            err_msg = str(exc.reason or exc)
        except Exception as exc:
            err_msg = str(exc)

        return {
            "ok": False,
            "has_update": False,
            "current_version": current_version,
            "latest_version": None,
            "release_url": GITHUB_RELEASES_WEB_URL,
            "error": err_msg if manual else None,
        }

    def open_release_page(self, url: str | None = None) -> dict[str, Any]:
        """Valida e abre a pagina da Release no navegador padrao."""
        try:
            target_url = str(url or "").strip() or GITHUB_RELEASES_WEB_URL
            if not _is_allowed_release_url(target_url):
                return _err(f"URL de release nao permitida: {target_url}")
            webbrowser.open(target_url)
            return _ok({"url": target_url})
        except Exception as exc:
            return _err(exc)

    # ------------------------------------------------------------------
    # Drag-and-drop nativo e fallback seguro via base64
    # ------------------------------------------------------------------
    def _set_native_drop_enabled(self, enabled: bool) -> None:
        """Define se o hook nativo de pywebviewFullPath esta ativo na janela."""
        self._native_drop_enabled = bool(enabled)

    def _handle_native_drop_event(self, event: dict[str, Any]) -> None:
        """Recebe evento drop do pywebview DOM e encaminha caminhos reais ao frontend."""
        if not isinstance(event, dict):
            return
        dt = event.get("dataTransfer")
        if not isinstance(dt, dict):
            return
        files = dt.get("files")
        if not isinstance(files, list):
            return
        paths = [
            str(item["pywebviewFullPath"])
            for item in files
            if isinstance(item, dict) and item.get("pywebviewFullPath")
        ]
        if not paths:
            return
        win = self._get_active_window()
        if win is None:
            return
        try:
            win.evaluate_js(
                f"window.__handwriteOnNativeDrop && window.__handwriteOnNativeDrop({json.dumps(paths)})"
            )
        except Exception:
            pass

    def _ensure_dropped_papers_dir(self) -> Path:
        papers_dir = (self._base_dir / "dropped_papers").resolve()
        papers_dir.mkdir(parents=True, exist_ok=True)
        return papers_dir

    def _cleanup_orphaned_drop_temp_dirs(
        self,
        *,
        max_age_seconds: float = DROP_ORPHAN_MAX_AGE_S,
        temp_root: Path | None = None,
    ) -> int:
        root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
        if not root.is_dir():
            return 0
        now = time.time()
        with self._state_lock:
            cur_tmp = self._drop_temp_dir
        current_dir = str(cur_tmp.resolve()) if cur_tmp is not None else None
        with _ACTIVE_DROP_TEMP_DIRS_LOCK:
            active_dirs_snap = set(_ACTIVE_DROP_TEMP_DIRS)
        removed = 0
        try:
            entries = list(root.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not entry.name.startswith("handwrite_drop_"):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                resolved_str = str(entry.resolve())
                if resolved_str == current_dir or resolved_str in active_dirs_snap:
                    continue
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if (now - mtime) >= max_age_seconds:
                shutil.rmtree(entry, ignore_errors=True)
                if not entry.exists():
                    removed += 1
        return removed

    def _ensure_drop_temp_dir(self) -> Path:
        with self._state_lock:
            if self._drop_temp_dir is None or not self._drop_temp_dir.is_dir():
                tmp = Path(tempfile.mkdtemp(prefix="handwrite_drop_")).resolve()
                tmp_str = str(tmp)
                with _ACTIVE_DROP_TEMP_DIRS_LOCK:
                    _ACTIVE_DROP_TEMP_DIRS.add(tmp_str)

                def _atexit_cleanup(path_str: str = tmp_str) -> None:
                    _cleanup_temp_dir_path(path_str)

                def _finalize_cleanup(
                    path_str: str = tmp_str, cb: Any = _atexit_cleanup
                ) -> None:
                    atexit.unregister(cb)
                    _cleanup_temp_dir_path(path_str)

                atexit.register(_atexit_cleanup)
                self._drop_temp_dir = tmp
                self._drop_temp_atexit_cb = _atexit_cleanup
                self._drop_temp_finalizer = weakref.finalize(self, _finalize_cleanup)
            return self._drop_temp_dir

    def _cleanup_dropped_temp_files(self, *_args: Any) -> dict[str, Any]:
        """Remove diretorio temporario criado para arquivos recebidos via drag-and-drop."""
        with self._state_lock:
            for kind_batches in self._drop_batches_by_kind.values():
                kind_batches.clear()
            target = self._drop_temp_dir
            self._drop_temp_dir = None
            finalizer = self._drop_temp_finalizer
            self._drop_temp_finalizer = None
            atexit_cb = self._drop_temp_atexit_cb
            self._drop_temp_atexit_cb = None
        if finalizer is not None:
            finalizer.detach()
        if atexit_cb is not None:
            atexit.unregister(atexit_cb)
        if target is not None:
            _cleanup_temp_dir_path(str(target))
        return _ok({"cleaned": True})

    def clear_dropped_temp_files(self, kind: str | None = None) -> dict[str, Any]:
        """Remove subpastas batch_* rastreadas para o tipo informado ('scan', 'layout', 'pdf_list', 'figure' ou todos)."""
        try:
            dirs_to_remove: list[Path] = []
            with self._state_lock:
                if kind is None:
                    kinds_to_clear = list(self._drop_batches_by_kind.keys())
                else:
                    kind_norm, _ = _allowed_exts_for_drop_kind(kind)
                    kinds_to_clear = (
                        [kind_norm] if kind_norm in self._drop_batches_by_kind else []
                    )

                for k in kinds_to_clear:
                    dirs_to_remove.extend(self._drop_batches_by_kind[k])
                    self._drop_batches_by_kind[k].clear()

            for batch_dir in dirs_to_remove:
                shutil.rmtree(batch_dir, ignore_errors=True)
            return _ok({"cleaned": True, "kind": kind})
        except Exception as exc:
            return _err(exc, {"cleaned": False, "kind": kind})

    def receive_dropped_project(self, filename: str, content_b64: str) -> dict[str, Any]:
        """Carrega projeto .hwpy enviado em base64 (fallback WebView2 sem File.path)."""
        try:
            safe_name = _sanitize_dropped_filename(filename)
            if Path(safe_name).suffix.lower() not in DROP_PROJECT_EXTS:
                return _err(
                    f"Extensao nao suportada para projeto: {safe_name}",
                    {"state": None},
                )
            raw = _decode_dropped_base64(content_b64)
            with tempfile.TemporaryDirectory(prefix="handwrite_drop_proj_") as tmp_dir:
                tmp_file = Path(tmp_dir) / safe_name
                tmp_file.write_bytes(raw)
                state = load_project(tmp_file)

            raw_profile = str(state.get("profile") or "").strip()
            prepared_figures = self._prepare_session_figures(state.get("figures", []))
            pdf_doc_info = self._hydrate_pdf_document_from_project(state)
            with self._state_lock:
                self._figures = prepared_figures
            matched = self._match_available_profile(raw_profile) if raw_profile else None
            return _ok(
                {
                    "path": None,
                    "display_name": safe_name,
                    "state": state,
                    "figures_meta": self._list_figures_meta(),
                    "pdf_document_info": pdf_doc_info,
                    "resolved_profile": matched["caminho"] if matched else None,
                    "resolved_profile_id": matched["id"] if matched else None,
                    "profile_missing": bool(raw_profile and matched is None),
                }
            )
        except Exception as exc:
            return _err(exc, {"state": None})

    def receive_dropped_files(
        self,
        files: list[dict[str, Any]],
        kind: str = "scan",
        batch_id: str | None = None,
        replace_existing: bool | None = None,
    ) -> dict[str, Any]:
        """Recebe arquivos em base64 e grava em diretorio gerenciado (persistente para paper)."""
        batch_dir: Path | None = None
        created_batch_dir = False
        created_files: list[Path] = []
        try:
            kind_norm, allowed_exts = _allowed_exts_for_drop_kind(kind)
            if kind_norm == "project":
                raise ValueError("Use receive_dropped_project para arquivos .hwpy.")
            if not isinstance(files, list) or not (1 <= len(files) <= DROP_MAX_FILES):
                raise ValueError(
                    f"Envie entre 1 e {DROP_MAX_FILES} arquivos por operacao."
                )

            if kind_norm != "paper":
                clean_batch_id = _sanitize_batch_id(batch_id)
                batch_name = (
                    f"batch_{clean_batch_id}"
                    if clean_batch_id
                    else f"batch_{uuid.uuid4().hex[:10]}"
                )
                batch_dir = self._ensure_drop_temp_dir() / batch_name
                created_batch_dir = not batch_dir.exists()
                batch_dir.mkdir(parents=True, exist_ok=True)

            staged_paths: list[str] = []
            for idx, item in enumerate(files):
                if not isinstance(item, dict):
                    raise ValueError("Item de arquivo invalido.")
                raw_name = item.get("name")
                b64 = item.get("data_b64") or item.get("content_b64") or item.get("data")
                safe_name = _sanitize_dropped_filename(raw_name)
                ext = Path(safe_name).suffix.lower()
                if ext not in allowed_exts:
                    raise ValueError(
                        f"Extensao nao suportada ({ext or 'sem extensao'}): {safe_name}"
                    )
                raw = _decode_dropped_base64(b64)
                if kind_norm == "layout":
                    try:
                        parsed = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ValueError(f"Arquivo JSON invalido: {safe_name}") from exc
                    if not isinstance(parsed, dict):
                        raise ValueError(
                            f"Arquivo de layout deve conter um objeto JSON: {safe_name}"
                        )

                if kind_norm == "paper":
                    papers_dir = self._ensure_dropped_papers_dir()
                    digest = hashlib.sha256(raw).hexdigest()[:12]
                    dest_dir = papers_dir / digest
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest_path = dest_dir / safe_name
                    if not dest_path.exists():
                        dest_path.write_bytes(raw)
                        created_files.append(dest_path)
                else:
                    assert batch_dir is not None
                    dest_path = batch_dir / safe_name
                    if dest_path.exists():
                        dup_idx = idx
                        while True:
                            dup_dir = batch_dir / f"dup_{dup_idx}"
                            cand = dup_dir / safe_name
                            if not cand.exists():
                                dup_dir.mkdir(parents=True, exist_ok=True)
                                dest_path = cand
                                break
                            dup_idx += 1
                    dest_path.write_bytes(raw)
                    created_files.append(dest_path)

                staged_paths.append(str(dest_path))

            prev_dirs_to_remove: list[Path] = []
            if batch_dir is not None:
                with self._state_lock:
                    if kind_norm in self._drop_batches_by_kind:
                        tracked = self._drop_batches_by_kind[kind_norm]
                        if batch_dir not in tracked:
                            tracked.append(batch_dir)
                        should_replace = (
                            (kind_norm == "layout")
                            if replace_existing is None
                            else bool(replace_existing)
                        )
                        if should_replace:
                            prev_dirs_to_remove = [
                                prev_dir for prev_dir in tracked if prev_dir != batch_dir
                            ]
                            self._drop_batches_by_kind[kind_norm] = [batch_dir]
            for prev_dir in prev_dirs_to_remove:
                shutil.rmtree(prev_dir, ignore_errors=True)

            return _ok(
                {
                    "kind": kind_norm,
                    "files": staged_paths,
                    "path": staged_paths[0] if staged_paths else None,
                }
            )
        except Exception as exc:
            if created_batch_dir and batch_dir is not None:
                shutil.rmtree(batch_dir, ignore_errors=True)
            else:
                for created in created_files:
                    with contextlib.suppress(OSError):
                        created.unlink()
            return _err(exc, {"files": [], "path": None})

    def validate_dropped_paths(self, paths: list[str], kind: str) -> dict[str, Any]:
        """Valida caminhos locais reais recebidos via evento nativo de drop."""
        try:
            kind_norm, allowed_exts = _allowed_exts_for_drop_kind(kind)
            if not isinstance(paths, list) or len(paths) == 0:
                raise ValueError("Nenhum caminho fornecido.")

            valid_paths: list[str] = []
            rejected: list[str] = []
            for raw_p in paths[:DROP_MAX_FILES]:
                raw_str = str(raw_p or "").strip()
                if not raw_str or is_unc_path(raw_str):
                    rejected.append(raw_str)
                    continue
                p = Path(raw_str)
                if not p.is_file() or p.suffix.lower() not in allowed_exts:
                    rejected.append(p.name or raw_str)
                    continue
                try:
                    fsize = p.stat().st_size
                except OSError:
                    rejected.append(p.name or raw_str)
                    continue
                if fsize <= 0 or fsize > DROP_MAX_FILE_BYTES:
                    rejected.append(p.name or raw_str)
                    continue
                if kind_norm == "layout":
                    try:
                        parsed = json.loads(p.read_text(encoding="utf-8"))
                        if not isinstance(parsed, dict):
                            rejected.append(p.name)
                            continue
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        rejected.append(p.name)
                        continue
                valid_paths.append(str(p.resolve()))

            if not valid_paths:
                return _err(
                    "Nenhum arquivo valido encontrado para este formato.",
                    {"kind": kind_norm, "files": [], "path": None, "rejected": rejected},
                )

            return _ok(
                {
                    "kind": kind_norm,
                    "files": valid_paths,
                    "path": valid_paths[0],
                    "rejected": rejected,
                }
            )
        except Exception as exc:
            return _err(exc, {"files": [], "path": None, "rejected": []})
