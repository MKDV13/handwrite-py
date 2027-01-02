"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

import math
import re
import threading
import time

from handwrite.bridge import (
    Any,
    OPEN_IN_OS_SAFE_EXTS,
    PAPER_PRESETS,
    Path,
    SUPPORTED_UI_LANGUAGES,
    __version__,
    _dialog_constant,
    _err,
    _extract_multiple_paths,
    _extract_single_path,
    _normalize_editor_split_ratio,
    _normalize_seed,
    _normalize_ui_language,
    _normalize_ui_theme,
    _ok,
    _resolve_demo_classic_dir,
    _resolve_demo_dir,
    _resolve_package_root,
    atomic_write_json,
    get_profile_lock,
    is_unc_path,
    json,
    list_profiles,
    os,
    platform,
    reject_unc_path,
    subprocess,
    sys,
    webbrowser,
)

import handwrite.bridge as _bridge
from handwrite.errors import get_default_filename, make_error

MAX_RECENT_PROJECTS = 5
MAX_GLOBAL_PRESETS_PER_SCOPE = 50
_PREF_WRITE_MODES: tuple[str, ...] = ("continuous", "pdf_regions")
_PREF_EXPORT_QUALITIES: tuple[str, ...] = (
    "lossless",
    "print_600",
    "standard_300",
    "web",
)
_PREF_PEN_INSTRUMENTS: tuple[str, ...] = (
    "ballpoint",
    "pencil",
    "fountain",
    "gel",
    "marker",
)
_PREF_FOLD_MODES: tuple[str, ...] = ("none", "single_fold", "trifold")
_PREF_FINISH_MODES: tuple[str, ...] = ("clean", "flat_scanner", "desk_photo")
_PREF_PAPER_STYLES: tuple[str, ...] = (
    "ruled",
    "blank",
    "grid_5mm",
    "dot_grid_5mm",
    "millimeter",
    "binder_holes",
    "parchment_aged",
    "kraft_vintage",
)
_PREF_PAGE_SIZES: tuple[str, ...] = (
    "original",
    "a4",
    "a5",
    "b5",
    "comic_us",
    "square_21",
    "a3",
    "letter",
    "legal",
    "custom",
)
_PREF_REGION_ALIGNS: tuple[str, ...] = ("left", "center", "right")
_PREF_REGION_VALIGNS: tuple[str, ...] = ("top", "middle", "bottom")
_PREF_REGION_BG_FILLS: tuple[str, ...] = ("transparent", "white")
_PREF_REGION_BG_SHAPES: tuple[str, ...] = ("rect", "rounded", "ellipse")
_PREF_HEX_RE = re.compile(r"^#?(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
_PREF_DIR_KEYS: frozenset[str] = frozenset(
    {"last_open_dir", "last_export_dir", "last_pdf_dir"}
)

CLOSE_CONFIRM_STRINGS: dict[str, dict[str, str]] = {
    "pt-BR": {
        "title": "Alterações não salvas — HandwritePy",
        "message": (
            "Há alterações não salvas no projeto atual.\n\n"
            "• Sim: Salvar e sair\n"
            "• Não: Descartar alterações e sair\n"
            "• Cancelar: Voltar ao editor"
        ),
    },
    "en": {
        "title": "Unsaved changes — HandwritePy",
        "message": (
            "There are unsaved changes in the current project.\n\n"
            "• Yes: Save and exit\n"
            "• No: Discard changes and exit\n"
            "• Cancel: Return to the editor"
        ),
    },
    "es": {
        "title": "Cambios sin guardar — HandwritePy",
        "message": (
            "Hay cambios sin guardar en el proyecto actual.\n\n"
            "• Sí: Guardar y salir\n"
            "• No: Descartar cambios y salir\n"
            "• Cancelar: Volver al editor"
        ),
    },
    "ru": {
        "title": "Несохранённые изменения — HandwritePy",
        "message": (
            "В текущем проекте есть несохранённые изменения.\n\n"
            "• Да: Сохранить и выйти\n"
            "• Нет: Не сохранять и выйти\n"
            "• Отмена: Вернуться в редактор"
        ),
    },
    "fr": {
        "title": "Modifications non enregistrées — HandwritePy",
        "message": (
            "Des modifications ne sont pas enregistrées dans le projet actuel.\n\n"
            "• Oui : Enregistrer et quitter\n"
            "• Non : Ignorer les modifications et quitter\n"
            "• Annuler : Revenir à l'éditeur"
        ),
    },
}


def _sanitize_pref_float(
    value: Any,
    lo: float,
    hi: float,
    decimals: int = 2,
) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    clamped = min(hi, max(lo, num))
    return round(clamped, decimals)


def _sanitize_pref_dir(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    raw = str(value).strip()
    if not raw or is_unc_path(raw):
        return None
    return raw


def _sanitize_hex_color(value: Any, default: str = "#141414") -> str:
    raw = str(value or "").strip()
    if not _PREF_HEX_RE.match(raw):
        return default
    hex_body = raw[1:] if raw.startswith("#") else raw
    if len(hex_body) == 3:
        hex_body = "".join(ch * 2 for ch in hex_body)
    return f"#{hex_body.upper()}"


def _sanitize_window_geometry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    w_raw = raw.get("width")
    h_raw = raw.get("height")
    x_raw = raw.get("x")
    y_raw = raw.get("y")
    if any(isinstance(v, bool) for v in (w_raw, h_raw, x_raw, y_raw)):
        return None
    try:
        w = float(w_raw)
        h = float(h_raw)
        x = float(x_raw)
        y = float(y_raw)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (w, h, x, y)):
        return None
    if w <= 0 or h <= 0:
        return None
    maximized = raw.get("maximized")
    return {
        "width": int(round(w)),
        "height": int(round(h)),
        "x": int(round(x)),
        "y": int(round(y)),
        "maximized": bool(maximized) if isinstance(maximized, bool) else False,
    }


def _normalize_recent_projects(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            raw_path = item.strip()
            updated_at = ""
        elif isinstance(item, dict):
            raw_path = str(item.get("path") or "").strip()
            updated_at = str(item.get("updated_at") or "").strip()[:32]
        else:
            continue
        if not raw_path or is_unc_path(raw_path):
            continue
        p = Path(raw_path)
        if p.suffix.lower() != ".hwpy":
            continue
        norm_key = os.path.normcase(os.path.normpath(str(p)))
        if norm_key in seen:
            continue
        seen.add(norm_key)
        result.append(
            {
                "path": str(p),
                "name": p.name,
                "updated_at": updated_at,
            }
        )
        if len(result) >= MAX_RECENT_PROJECTS:
            break
    return result


def _slug_preset_id(prefix: str, name: str, fallback_idx: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:32]
    if not slug:
        slug = f"preset_{fallback_idx}"
    return f"{prefix}_{slug}"


def _normalize_continuous_preset(
    raw: Any,
    fallback_idx: int = 1,
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:60]
    if not name:
        return None
    raw_id = str(raw.get("id") or "").strip()[:64]
    preset_id = raw_id or _slug_preset_id("cont", name, fallback_idx)

    papel_preset = str(raw.get("papel_preset") or "").strip()
    if papel_preset not in PAPER_PRESETS:
        papel_preset = "Pauta Universitária (7 mm)"

    raw_paper_style = str(raw.get("paper_style") or "").strip().lower()
    if raw_paper_style not in _PREF_PAPER_STYLES:
        preset_cfg = PAPER_PRESETS.get(papel_preset) or {}
        raw_paper_style = str(preset_cfg.get("paper_style") or "")
    paper_style = raw_paper_style if raw_paper_style in _PREF_PAPER_STYLES else None

    pen = str(raw.get("pen_instrument") or "ballpoint").strip().lower()
    if pen not in _PREF_PEN_INSTRUMENTS:
        pen = "ballpoint"

    fold = str(raw.get("fold_mode") or "none").strip().lower()
    if fold not in _PREF_FOLD_MODES:
        fold = "none"

    finish = str(raw.get("finish_mode") or "clean").strip().lower()
    if finish not in _PREF_FINISH_MODES:
        finish = "clean"

    escala = _sanitize_pref_float(raw.get("escala"), 0.35, 1.10, 2)
    if escala is None:
        escala = 0.68

    espacamento = _sanitize_pref_float(raw.get("espacamento"), 0.60, 1.30, 2)
    if espacamento is None:
        espacamento = 0.85

    raw_var = raw.get("variacao_intensidade")
    if raw_var is None:
        raw_var = raw.get("micro_variacao")
    variacao = _sanitize_pref_float(raw_var, 0.0, 1.0, 2)
    if variacao is None:
        variacao = 0.5

    raw_page_size = raw.get("page_size")
    if raw_page_size is None:
        raw_page_size = raw.get("page_size_preset")
    page_size = str(raw_page_size or "original").strip().lower()
    if page_size not in _PREF_PAGE_SIZES:
        page_size = "original"

    export_q = str(raw.get("export_quality") or "lossless").strip().lower()
    if export_q not in _PREF_EXPORT_QUALITIES:
        export_q = "lossless"

    return {
        "id": preset_id,
        "name": name,
        "papel_preset": papel_preset,
        "paper_style": paper_style,
        "pen_instrument": pen,
        "fold_mode": fold,
        "finish_mode": finish,
        "cor_padrao": _sanitize_hex_color(raw.get("cor_padrao"), "#141414"),
        "escala": escala,
        "espacamento": espacamento,
        "ritmo_humano": bool(raw.get("ritmo_humano", True)),
        "variacao_intensidade": variacao,
        "page_size": page_size,
        "export_quality": export_q,
    }


def _normalize_region_preset_global(
    raw: Any,
    fallback_idx: int = 1,
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:60]
    if not name:
        return None
    raw_id = str(raw.get("id") or "").strip()[:64]
    preset_id = raw_id or _slug_preset_id("reg", name, fallback_idx)

    raw_cor = raw.get("cor_hex")
    cor_hex: str | None = None
    if raw_cor is not None and str(raw_cor).strip():
        cand = _sanitize_hex_color(raw_cor, "")
        cor_hex = cand or None

    escala = _sanitize_pref_float(raw.get("escala"), 0.15, 2.5, 2)
    line_mm = _sanitize_pref_float(raw.get("espacamento_linha_mm"), 2.0, 60.0, 2)

    align = str(raw.get("align") or "left").strip().lower()
    if align not in _PREF_REGION_ALIGNS:
        align = "left"

    valign = str(raw.get("valign") or "top").strip().lower()
    if valign not in _PREF_REGION_VALIGNS:
        valign = "top"

    bg_fill = str(raw.get("bg_fill") or "transparent").strip().lower()
    if bg_fill not in _PREF_REGION_BG_FILLS:
        bg_fill = "transparent"

    bg_shape = str(raw.get("bg_shape") or "rect").strip().lower()
    if bg_shape not in _PREF_REGION_BG_SHAPES:
        bg_shape = "rect"

    padding_pct = _sanitize_pref_float(raw.get("padding_pct"), 0.0, 25.0, 2)
    if padding_pct is None:
        padding_pct = 0.0

    rotation_deg = _sanitize_pref_float(raw.get("rotation_deg"), -180.0, 180.0, 2)
    if rotation_deg is None:
        rotation_deg = 0.0

    outline_raw = _sanitize_pref_float(raw.get("outline_px"), 0.0, 12.0, 0)
    outline_px = int(outline_raw) if outline_raw is not None else 0

    return {
        "id": preset_id,
        "name": name,
        "builtin": False,
        "cor_hex": cor_hex,
        "escala": escala,
        "espacamento_linha_mm": line_mm,
        "align": align,
        "valign": valign,
        "bg_fill": bg_fill,
        "bg_shape": bg_shape,
        "padding_pct": padding_pct,
        "rotation_deg": rotation_deg,
        "outline_px": outline_px,
        "outline_color": _sanitize_hex_color(raw.get("outline_color"), "#FFFFFF"),
    }


def _normalize_global_presets(raw: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw, dict):
        return {"continuous": [], "regions": []}

    out: dict[str, list[dict[str, Any]]] = {"continuous": [], "regions": []}
    for scope, normalizer in (
        ("continuous", _normalize_continuous_preset),
        ("regions", _normalize_region_preset_global),
    ):
        items = raw.get(scope)
        if not isinstance(items, list):
            continue
        seen_names: set[str] = set()
        for idx, item in enumerate(items, start=1):
            norm = normalizer(item, idx)
            if norm is None:
                continue
            name_cf = norm["name"].casefold()
            if name_cf in seen_names:
                continue
            seen_names.add(name_cf)
            out[scope].append(norm)
            if len(out[scope]) >= MAX_GLOBAL_PRESETS_PER_SCOPE:
                break
    return out


def _extract_session_preferences(prefs: dict[str, Any]) -> dict[str, Any]:
    raw_profile = prefs.get("last_profile_id")
    last_profile_id = (
        str(raw_profile).strip()
        if isinstance(raw_profile, str) and str(raw_profile).strip()
        else None
    )

    raw_mode = str(prefs.get("last_write_mode") or "").strip().lower()
    last_write_mode = raw_mode if raw_mode in _PREF_WRITE_MODES else None

    raw_paper = prefs.get("last_paper_preset")
    last_paper_preset = (
        str(raw_paper).strip()
        if isinstance(raw_paper, str) and str(raw_paper).strip() in PAPER_PRESETS
        else None
    )

    raw_quality = str(prefs.get("last_export_quality") or "").strip().lower()
    last_export_quality = (
        raw_quality if raw_quality in _PREF_EXPORT_QUALITIES else None
    )

    raw_pen = str(prefs.get("last_pen_instrument") or "").strip().lower()
    last_pen_instrument = raw_pen if raw_pen in _PREF_PEN_INSTRUMENTS else None

    raw_fold = str(prefs.get("last_fold_mode") or "").strip().lower()
    last_fold_mode = raw_fold if raw_fold in _PREF_FOLD_MODES else None

    raw_finish = str(prefs.get("last_finish_mode") or "").strip().lower()
    last_finish_mode = raw_finish if raw_finish in _PREF_FINISH_MODES else None

    return {
        "last_profile_id": last_profile_id,
        "last_write_mode": last_write_mode,
        "last_paper_preset": last_paper_preset,
        "last_escala": _sanitize_pref_float(prefs.get("last_escala"), 0.35, 1.10, 2),
        "last_espacamento": _sanitize_pref_float(
            prefs.get("last_espacamento"), 0.60, 1.30, 2
        ),
        "last_export_quality": last_export_quality,
        "last_pen_instrument": last_pen_instrument,
        "last_fold_mode": last_fold_mode,
        "last_finish_mode": last_finish_mode,
        "last_open_dir": _sanitize_pref_dir(prefs.get("last_open_dir")),
        "last_export_dir": _sanitize_pref_dir(prefs.get("last_export_dir")),
        "last_pdf_dir": _sanitize_pref_dir(prefs.get("last_pdf_dir")),
        "window_geometry": _sanitize_window_geometry(prefs.get("window_geometry")),
    }


class BridgeUtilsMixin:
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

    def _demo_classic_dir_override(self) -> Path | None:
        cand_base = self._base_dir / "assets" / "demo_classic_profile"
        if (cand_base / "metadados.json").is_file():
            return cand_base
        cand_res = self._resource_dir / "assets" / "demo_classic_profile"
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
            demo_classic_dir=self._demo_classic_dir_override(),
        )

    def _is_authorized_profile_dir(self, candidate: Path) -> bool:
        """Garante que o diretorio de perfil esta contido em perfis/, glifos/, demo_profile ou demo_classic_profile."""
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
        for builtin_dir in (
            _resolve_demo_dir(self._base_dir, self._demo_dir_override()),
            _resolve_demo_classic_dir(
                self._base_dir, self._demo_classic_dir_override()
            ),
        ):
            if builtin_dir is not None:
                try:
                    builtin_root = builtin_dir.resolve()
                except OSError:
                    builtin_root = None
                if (
                    builtin_root is not None
                    and resolved == builtin_root
                    and resolved.is_relative_to(builtin_root)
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
        elif folder_name == "demo_classic_profile":
            for item in disponiveis:
                if item["id"].casefold() == "demo_classic":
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
        if folder_name == "demo_classic_profile":
            return "demo_classic"
        if folder_name == "glifos":
            return "legacy_glifos"
        return raw

    def _resolve_profile_dir(self, profile: str | Path | None) -> Path:
        """Resolve caminho de perfil estritamente dentro das raizes autorizadas."""
        disponiveis = self._available_profiles()
        if profile is None or str(profile).strip() == "":
            if not disponiveis:
                raise FileNotFoundError("Nenhum perfil de caligrafia disponivel.")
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
            if ".." not in cand.parts:
                norm_rel = ref.replace("\\", "/").removeprefix("./").rstrip("/").lower()
                if norm_rel == "assets/demo_profile":
                    return self._resolve_profile_dir("demo")
                if norm_rel == "assets/demo_classic_profile":
                    return self._resolve_profile_dir("demo_classic")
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

    def _get_dialog_dir(
        self,
        pref_key: str,
        fallback_dir: Path | str | None = None,
    ) -> str:
        """Retorna o ultimo diretorio salvo valido ou o fallback padrao."""
        if pref_key in _PREF_DIR_KEYS:
            saved = _sanitize_pref_dir(self._load_ui_preferences().get(pref_key))
            if saved and os.path.isdir(saved):
                return str(Path(saved))
        if fallback_dir is not None:
            fb_str = str(fallback_dir)
            if fb_str and os.path.isdir(fb_str):
                return fb_str
        return str(self._base_dir)

    def _remember_dialog_dir(
        self,
        pref_key: str,
        selected_path: str | Path | None,
    ) -> None:
        """Persiste o diretorio de um arquivo/pasta escolhido pelo usuario."""
        if pref_key not in _PREF_DIR_KEYS or selected_path is None:
            return
        raw = str(selected_path).strip()
        if not raw or is_unc_path(raw):
            return
        try:
            cand = Path(raw)
            target_dir = cand if cand.is_dir() else cand.parent
            resolved = target_dir.resolve()
            if not resolved.is_dir():
                return
            self._save_ui_preferences({pref_key: str(resolved)})
        except OSError:
            return

    def set_dirty_state(self, is_dirty: bool) -> dict[str, Any]:
        """Sincroniza o flag de alteracoes nao salvas do frontend com o backend."""
        with self._state_lock:
            self._dirty_state = bool(is_dirty)
            current = self._dirty_state
        return _ok({"dirty": current})

    def is_dirty(self) -> bool:
        """Retorna True se o frontend sinalizou alteracoes nao salvas."""
        with self._state_lock:
            return bool(self._dirty_state)

    def is_closing_approved(self) -> bool:
        """Retorna True se o fechamento apos salvamento foi aprovado."""
        with self._state_lock:
            return bool(self._closing_approved)

    def _current_ui_language(self) -> str:
        """Retorna o idioma normalizado atual das preferencias de interface."""
        return _normalize_ui_language(
            self._load_ui_preferences().get("language"), strict=False
        )

    def get_close_confirm_strings(self, lang: str | None = None) -> dict[str, str]:
        """Retorna titulo e mensagem localizados para confirmacao nativa de saida."""
        raw_lang = (
            lang
            if lang is not None
            else self._load_ui_preferences().get("language")
        )
        norm = _normalize_ui_language(raw_lang, strict=False)
        entry = CLOSE_CONFIRM_STRINGS.get(norm) or CLOSE_CONFIRM_STRINGS["pt-BR"]
        return {"title": entry["title"], "message": entry["message"]}

    def get_saved_window_geometry(self) -> dict[str, Any] | None:
        """Retorna a geometria sanitizada da janela salva em preferencias.json."""
        prefs = self._load_ui_preferences()
        return _sanitize_window_geometry(prefs.get("window_geometry"))

    def save_window_geometry(
        self, geometry: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Valida e persiste a geometria da janela em preferencias.json."""
        try:
            sanitized = _sanitize_window_geometry(geometry)
            if sanitized is None:
                return _ok({"saved": False, "window_geometry": None})
            self._save_ui_preferences({"window_geometry": sanitized})
            return _ok({"saved": True, "window_geometry": sanitized})
        except Exception as exc:
            return _err(exc, {"saved": False, "window_geometry": None})

    def force_close_window(self) -> dict[str, Any]:
        """Aprova o fechamento da janela apos salvar e agenda window.destroy()."""
        with self._state_lock:
            self._closing_approved = True
            self._dirty_state = False
        win = self._get_active_window()
        if win is not None:
            def _destroy_later() -> None:
                try:
                    win.destroy()
                except Exception:
                    pass

            timer = threading.Timer(0.02, _destroy_later)
            timer.daemon = True
            timer.start()
        return _ok({"closing": True})

    def request_window_close(self) -> dict[str, Any]:
        """Alias seguro para encerrar a janela apos salvamento concluido."""
        return self.force_close_window()

    def set_session_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Persiste chaves sanitizadas de memoria de sessao em preferencias.json."""
        try:
            if not isinstance(updates, dict):
                raise ValueError("Preferencias de sessao devem ser um dicionario.")
            sanitized: dict[str, Any] = {}
            if "last_profile_id" in updates:
                raw_prof = updates.get("last_profile_id")
                sanitized["last_profile_id"] = (
                    str(raw_prof).strip()[:80]
                    if raw_prof is not None and str(raw_prof).strip()
                    else None
                )
            if "last_write_mode" in updates:
                raw_mode = str(updates.get("last_write_mode") or "").strip().lower()
                if raw_mode in _PREF_WRITE_MODES:
                    sanitized["last_write_mode"] = raw_mode
            if "last_paper_preset" in updates:
                raw_paper = str(updates.get("last_paper_preset") or "").strip()
                if raw_paper in PAPER_PRESETS:
                    sanitized["last_paper_preset"] = raw_paper
            if "last_escala" in updates:
                val = _sanitize_pref_float(updates.get("last_escala"), 0.35, 1.10, 2)
                if val is not None:
                    sanitized["last_escala"] = val
            if "last_espacamento" in updates:
                val = _sanitize_pref_float(
                    updates.get("last_espacamento"), 0.60, 1.30, 2
                )
                if val is not None:
                    sanitized["last_espacamento"] = val
            if "last_export_quality" in updates:
                raw_q = str(updates.get("last_export_quality") or "").strip().lower()
                if raw_q in _PREF_EXPORT_QUALITIES:
                    sanitized["last_export_quality"] = raw_q
            if "last_pen_instrument" in updates:
                raw_pen = str(updates.get("last_pen_instrument") or "").strip().lower()
                if raw_pen in _PREF_PEN_INSTRUMENTS:
                    sanitized["last_pen_instrument"] = raw_pen
            if "last_fold_mode" in updates:
                raw_fold = str(updates.get("last_fold_mode") or "").strip().lower()
                if raw_fold in _PREF_FOLD_MODES:
                    sanitized["last_fold_mode"] = raw_fold
            if "last_finish_mode" in updates:
                raw_finish = str(updates.get("last_finish_mode") or "").strip().lower()
                if raw_finish in _PREF_FINISH_MODES:
                    sanitized["last_finish_mode"] = raw_finish
            for dir_key in _PREF_DIR_KEYS:
                if dir_key in updates:
                    dir_val = _sanitize_pref_dir(updates.get(dir_key))
                    if dir_val and os.path.isdir(dir_val):
                        sanitized[dir_key] = str(Path(dir_val).resolve())
            if "window_geometry" in updates:
                geom = _sanitize_window_geometry(updates.get("window_geometry"))
                if geom is not None:
                    sanitized["window_geometry"] = geom
            prefs = (
                self._save_ui_preferences(sanitized)
                if sanitized
                else self._load_ui_preferences()
            )
            return _ok({"session_preferences": _extract_session_preferences(prefs)})
        except Exception as exc:
            return _err(exc)

    def _get_normalized_recent_projects(self) -> list[dict[str, str]]:
        prefs = self._load_ui_preferences()
        return _normalize_recent_projects(prefs.get("recent_projects"))

    def _record_recent_project(self, path: str | Path) -> list[dict[str, str]]:
        raw = str(path or "").strip()
        if not raw or is_unc_path(raw):
            return self._get_normalized_recent_projects()
        p = Path(raw)
        if p.suffix.lower() != ".hwpy":
            return self._get_normalized_recent_projects()
        resolved = p.resolve() if p.exists() else p
        entry = {
            "path": str(resolved),
            "name": resolved.name,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        existing = self._get_normalized_recent_projects()
        merged = _normalize_recent_projects([entry, *existing])
        self._save_ui_preferences({"recent_projects": merged})
        return merged

    def get_recent_projects(self) -> dict[str, Any]:
        """Retorna a lista dos ultimos 5 projetos .hwpy abertos ou salvos."""
        try:
            return _ok({"projects": self._get_normalized_recent_projects()})
        except Exception as exc:
            return _err(exc, {"projects": []})

    def open_recent_project(self, path: str) -> dict[str, Any]:
        """Abre um projeto recente validando extensao .hwpy e existencia no disco."""
        try:
            safe_path = reject_unc_path(path, "Caminho de projeto recente")
            if not safe_path:
                raise ValueError("Informe o caminho do projeto recente.")
            p = Path(safe_path)
            if p.suffix.lower() != ".hwpy":
                raise ValueError(
                    f"Extensao invalida para projeto recente: {p.suffix or 'sem extensao'}."
                )
            if not p.is_file():
                target_key = os.path.normcase(os.path.normpath(str(p)))
                current = self._get_normalized_recent_projects()
                updated = [
                    item
                    for item in current
                    if os.path.normcase(os.path.normpath(item["path"])) != target_key
                ]
                self._save_ui_preferences({"recent_projects": updated})
                return make_error(
                    "file_not_found",
                    fallback_msg=f"Arquivo de projeto nao encontrado: {p.name}",
                    extra={"missing": True, "recent_projects": updated, "state": None},
                    name=p.name,
                )
            return self.load_project(str(p.resolve()))
        except Exception as exc:
            return _err(exc, {"state": None}, context="project")

    def clear_recent_projects(self) -> dict[str, Any]:
        """Limpa o historico de projetos recentes."""
        try:
            self._save_ui_preferences({"recent_projects": []})
            return _ok({"projects": []})
        except Exception as exc:
            return _err(exc, {"projects": []})

    def _get_normalized_global_presets(self) -> dict[str, list[dict[str, Any]]]:
        prefs = self._load_ui_preferences()
        return _normalize_global_presets(prefs.get("global_presets"))

    def get_global_presets(self) -> dict[str, Any]:
        """Retorna os presets globais salvos (continuous e regions)."""
        try:
            return _ok({"global_presets": self._get_normalized_global_presets()})
        except Exception as exc:
            return _err(exc, {"global_presets": {"continuous": [], "regions": []}})

    def save_global_preset(
        self,
        scope: str,
        preset: dict[str, Any],
    ) -> dict[str, Any]:
        """Salva ou atualiza um preset global em preferencias.json (continuous/regions)."""
        try:
            scope_norm = str(scope or "").strip().lower()
            if scope_norm not in ("continuous", "regions"):
                raise ValueError(
                    f"Escopo de preset invalido: {scope!r}. Use 'continuous' ou 'regions'."
                )
            normalizer = (
                _normalize_continuous_preset
                if scope_norm == "continuous"
                else _normalize_region_preset_global
            )
            norm = normalizer(preset)
            if norm is None:
                raise ValueError("Informe um nome valido para o preset.")

            all_presets = self._get_normalized_global_presets()
            scope_list = list(all_presets.get(scope_norm) or [])
            name_cf = norm["name"].casefold()
            replaced = False
            for idx, existing in enumerate(scope_list):
                if str(existing.get("name") or "").casefold() == name_cf:
                    if scope_norm == "regions" and existing.get("id"):
                        norm["id"] = str(existing["id"])
                    scope_list[idx] = norm
                    replaced = True
                    break
            if not replaced:
                scope_list.append(norm)
            if len(scope_list) > MAX_GLOBAL_PRESETS_PER_SCOPE:
                scope_list = scope_list[-MAX_GLOBAL_PRESETS_PER_SCOPE:]

            all_presets[scope_norm] = scope_list
            self._save_ui_preferences({"global_presets": all_presets})
            return _ok(
                {
                    "scope": scope_norm,
                    "preset": norm,
                    "presets": scope_list,
                    "global_presets": all_presets,
                }
            )
        except Exception as exc:
            return _err(exc)

    def delete_global_preset(self, scope: str, name: str) -> dict[str, Any]:
        """Remove um preset global por nome (case-insensitive) ou id."""
        try:
            scope_norm = str(scope or "").strip().lower()
            if scope_norm not in ("continuous", "regions"):
                raise ValueError(
                    f"Escopo de preset invalido: {scope!r}. Use 'continuous' ou 'regions'."
                )
            target_raw = str(name or "").strip()
            if not target_raw:
                raise ValueError("Informe o nome ou id do preset.")
            target_cf = target_raw.casefold()

            all_presets = self._get_normalized_global_presets()
            scope_list = list(all_presets.get(scope_norm) or [])
            filtered = [
                item
                for item in scope_list
                if str(item.get("name") or "").casefold() != target_cf
                and str(item.get("id") or "") != target_raw
            ]
            deleted = len(filtered) != len(scope_list)
            all_presets[scope_norm] = filtered
            self._save_ui_preferences({"global_presets": all_presets})
            return _ok(
                {
                    "scope": scope_norm,
                    "deleted": deleted,
                    "presets": filtered,
                    "global_presets": all_presets,
                }
            )
        except Exception as exc:
            return _err(exc)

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

    def list_templates(self, lang: str | None = None) -> dict[str, Any]:
        """Lista os 6 kits/templates estruturais com metadados localizados."""
        try:
            raw_lang = lang if lang is not None else self._load_ui_preferences().get("language")
            norm_lang = _bridge._resolve_lazy_export("normalizar_idioma_template")(raw_lang)
            items = _bridge._resolve_lazy_export("list_templates")(norm_lang)
            return _ok({"language": norm_lang, "templates": items})
        except Exception as exc:
            return _err(exc, {"templates": []})

    def get_template(
        self,
        template_id: str,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """Retorna metadados e estado inicial normalizado de um template."""
        try:
            tid = str(template_id or "").strip()
            raw_lang = lang if lang is not None else self._load_ui_preferences().get("language")
            norm_lang = _bridge._resolve_lazy_export("normalizar_idioma_template")(raw_lang)
            meta = _bridge._resolve_lazy_export("get_template_metadata")(tid, norm_lang)
            raw_state = _bridge._resolve_lazy_export("get_template_state")(tid, norm_lang)
            normalized_state = _bridge._resolve_lazy_export("_normalizar_estado_projeto")(
                raw_state
            )
            return _ok(
                {
                    "language": norm_lang,
                    "template": meta,
                    "state": normalized_state,
                }
            )
        except KeyError:
            return _err(f"Template desconhecido: {template_id!r}")
        except Exception as exc:
            return _err(exc)

    def get_template_state(
        self,
        template_id: str,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """Alias para get_template(template_id, lang)."""
        return self.get_template(template_id, lang)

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
                        "schema_version": _bridge.PROJECT_SCHEMA_VERSION,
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
                    "pen_instruments": list(_bridge.VALID_PEN_INSTRUMENTS),
                    "paper_styles": list(_bridge.VALID_PAPER_STYLES),
                    "fold_modes": list(_bridge.VALID_FOLD_MODES),
                    "finish_modes": list(_bridge.VALID_FINISH_MODES),
                    "page_size_presets": [
                        {"id": k, **v} for k, v in _bridge.PAGE_SIZE_PRESETS.items()
                    ],
                    "builtin_region_presets": [
                        dict(p) for p in _bridge.BUILTIN_REGION_PRESETS
                    ],
                    "defaults": dict(_bridge.DEFAULT_PROJECT_STATE),
                    "session_preferences": _extract_session_preferences(prefs),
                    "recent_projects": _normalize_recent_projects(
                        prefs.get("recent_projects")
                    ),
                    "global_presets": _normalize_global_presets(
                        prefs.get("global_presets")
                    ),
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
                directory=self._get_dialog_dir("last_pdf_dir", self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path:
                self._remember_dialog_dir("last_pdf_dir", path)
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
                directory=self._get_dialog_dir("last_pdf_dir", self._base_dir),
            )
            paths = _extract_multiple_paths(escolhido)
            if paths:
                self._remember_dialog_dir("last_pdf_dir", paths[0])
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
                directory=self._get_dialog_dir("last_open_dir", self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path:
                self._remember_dialog_dir("last_open_dir", path)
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

    def save_project_dialog(self, default_name: str | None = None) -> dict[str, Any]:
        try:
            nome = (
                str(default_name).strip()
                if default_name is not None and str(default_name).strip()
                else get_default_filename("project", self._current_ui_language())
            )
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Projeto HandwritePy (*.hwpy)",),
                save_filename=nome,
                directory=self._get_dialog_dir("last_open_dir", self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".hwpy":
                path = f"{path}.hwpy"
            if path:
                self._remember_dialog_dir("last_open_dir", path)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_pdf_dialog(self, default_name: str | None = None) -> dict[str, Any]:
        try:
            nome = (
                str(default_name).strip()
                if default_name is not None and str(default_name).strip()
                else get_default_filename("pdf_export", self._current_ui_language())
            )
            saida_dir = self._base_dir / "saida"
            fallback = saida_dir if saida_dir.is_dir() else self._base_dir
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Documentos PDF (*.pdf)",),
                save_filename=nome,
                directory=self._get_dialog_dir("last_export_dir", fallback),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".pdf":
                path = f"{path}.pdf"
            if path:
                self._remember_dialog_dir("last_export_dir", path)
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
                safe_desk = reject_unc_path(
                    desktop_dir, "Diretorio da Area de Trabalho"
                )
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
