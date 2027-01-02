"""Constantes de pagina A4, criacao de papel pautado e deteccao de fundo personalizado."""

from __future__ import annotations

import contextlib
import io
import math
import random
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageOps

from handwrite.profiles import reject_unc_path

PAGE_W_PX = 2480
PAGE_H_PX = 3508
MARGIN_LEFT_PX = 295
MARGIN_RIGHT_PX = 236
MARGIN_TOP_PX = 295
MARGIN_BOTTOM_PX = 260
ESCALA_PAUTA_REF = 0.68

DOCUMENT_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB
DOCUMENT_IMAGE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
)
DOCUMENT_ALLOWED_EXTS: frozenset[str] = DOCUMENT_IMAGE_EXTS | frozenset({".pdf"})
DOCUMENT_MAX_PAGES = 200
DOCUMENT_DEFAULT_PREVIEW_DPI = 120
DOCUMENT_EXPORT_DPI = 300
DOCUMENT_MAX_RASTER_DIM = 12000

_PDFIUM_LOCK = threading.RLock()


class _ImageLRUCache:
    """Cache LRU thread-safe com limite de entradas e bytes estimados."""

    def __init__(self, max_entries: int, max_bytes: int) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(1, int(max_bytes))
        self._lock = threading.RLock()
        self._entries: OrderedDict[Any, tuple[int, Any]] = OrderedDict()
        self._total_bytes = 0

    def get(self, key: Any, clone_fn: Callable[[Any], Any]) -> Any | None:
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            self._entries.move_to_end(key)
            return clone_fn(item[1])

    def put(
        self,
        key: Any,
        value: Any,
        byte_size: int,
        close_fn: Callable[[Any], None],
    ) -> None:
        size = max(1, int(byte_size))
        if size > max(1, self._max_bytes // 2):
            close_fn(value)
            return
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._total_bytes -= old[0]
                close_fn(old[1])
            self._entries[key] = (size, value)
            self._entries.move_to_end(key)
            self._total_bytes += size
            while (
                len(self._entries) > self._max_entries
                or self._total_bytes > self._max_bytes
            ):
                _, (evicted_size, evicted_val) = self._entries.popitem(last=False)
                self._total_bytes -= evicted_size
                close_fn(evicted_val)

    def clear(self, close_fn: Callable[[Any], None]) -> None:
        with self._lock:
            while self._entries:
                _, (_, val) = self._entries.popitem(last=False)
                close_fn(val)
            self._total_bytes = 0


def _pil_image_bytes(img: Image.Image) -> int:
    return max(1, int(img.width) * int(img.height) * max(1, len(img.getbands())))


def _close_image_quietly(img: Any) -> None:
    if img is None:
        return
    with contextlib.suppress(Exception):
        img.close()


def _close_custom_bg_entry(entry: Any) -> None:
    if isinstance(entry, tuple) and entry:
        _close_image_quietly(entry[0])


def _file_cache_sig(path: Path | None) -> tuple[str, int, int] | None:
    if path is None:
        return None
    try:
        resolved = path.resolve()
        st = resolved.stat()
        return (str(resolved), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _adjustment_cache_key(
    adj_norm: dict[str, Any] | None,
) -> tuple[tuple[str, Any], ...] | None:
    if adj_norm is None:
        return None
    return tuple((k, adj_norm[k]) for k in sorted(adj_norm.keys()))


_A4_PAGE_CACHE = _ImageLRUCache(max_entries=8, max_bytes=160 * 1024 * 1024)
_CUSTOM_BG_CACHE = _ImageLRUCache(max_entries=6, max_bytes=180 * 1024 * 1024)
_PDF_PAGE_CACHE = _ImageLRUCache(max_entries=16, max_bytes=180 * 1024 * 1024)


def limpar_caches_papel() -> None:
    """Limpa caches LRU em memoria de folhas pautadas, fundos e paginas PDF."""
    _A4_PAGE_CACHE.clear(_close_image_quietly)
    _CUSTOM_BG_CACHE.clear(_close_custom_bg_entry)
    _PDF_PAGE_CACHE.clear(_close_custom_bg_entry)


@contextlib.contextmanager
def pdfium_lock() -> Iterator[None]:
    """Serializa o uso de PDFium no processo, incluindo abertura e fechamento."""
    with _PDFIUM_LOCK:
        yield
DOCUMENT_MAX_PIXELS = 100_000_000

MM_PER_INCH = 25.4
PT_PER_INCH = 72.0
PX_PER_MM_300 = float(DOCUMENT_EXPORT_DPI) / MM_PER_INCH
PAGE_SIZE_MIN_MM = 50.0
PAGE_SIZE_MAX_MM = 600.0
PAGE_ORIENTATIONS: tuple[str, ...] = ("portrait", "landscape")
PAGE_FIT_MODES: tuple[str, ...] = ("contain", "cover", "stretch")
EXPORT_QUALITY_PROFILES: tuple[str, ...] = (
    "lossless",
    "print_600",
    "standard_300",
    "web",
)
SCAN_EFFECT_SCOPES: tuple[str, ...] = ("ink_only", "full_page")
EXPORT_QUALITY_DPI: dict[str, int] = {
    "lossless": 300,
    "print_600": 600,
    "standard_300": 300,
    "web": 200,
}
PAGE_SIZE_PRESETS: dict[str, dict[str, Any]] = {
    "original": {"width_mm": None, "height_mm": None},
    "a4": {"width_mm": 210.0, "height_mm": 297.0},
    "a5": {"width_mm": 148.0, "height_mm": 210.0},
    "b5": {"width_mm": 176.0, "height_mm": 250.0},
    "comic_us": {"width_mm": 170.0, "height_mm": 260.0},
    "square_21": {"width_mm": 210.0, "height_mm": 210.0},
    "a3": {"width_mm": 297.0, "height_mm": 420.0},
    "letter": {"width_mm": 215.9, "height_mm": 279.4},
    "legal": {"width_mm": 215.9, "height_mm": 355.6},
    "custom": {"width_mm": None, "height_mm": None},
}


def mm_to_px(mm: float, dpi: int = DOCUMENT_EXPORT_DPI) -> int:
    """Converte milimetros fisicos para pixels na resolucao desejada."""
    val = float(mm)
    if int(dpi) == DOCUMENT_EXPORT_DPI:
        if abs(val - 210.0) < 1e-6:
            return PAGE_W_PX
        if abs(val - 297.0) < 1e-6:
            return PAGE_H_PX
    return max(1, int(round(val * float(dpi) / MM_PER_INCH)))


def mm_to_pt(mm: float) -> float:
    """Converte milimetros fisicos para pontos PDF (72 pt/in)."""
    return float(mm) * PT_PER_INCH / MM_PER_INCH


def pt_to_mm(pt: float) -> float:
    """Converte pontos PDF (72 pt/in) para milimetros fisicos."""
    return float(pt) * MM_PER_INCH / PT_PER_INCH


def _validar_dimensao_mm(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito em mm.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Campo '{field_name}' deve ser um numero finito em mm."
        ) from exc
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito em mm.")
    if num < PAGE_SIZE_MIN_MM or num > PAGE_SIZE_MAX_MM:
        raise ValueError(
            f"Campo '{field_name}' deve estar entre {PAGE_SIZE_MIN_MM:g} e {PAGE_SIZE_MAX_MM:g} mm."
        )
    return num


def normalizar_config_pagina(
    page_size_preset: Any = None,
    page_width_mm: Any = None,
    page_height_mm: Any = None,
    page_orientation: Any = None,
    page_fit_mode: Any = None,
) -> dict[str, Any]:
    """Valida e normaliza configuracoes de tamanho fisico, orientacao e ajuste de pagina."""
    preset = (
        str(page_size_preset).strip().lower()
        if page_size_preset is not None and str(page_size_preset).strip()
        else "original"
    )
    if preset not in PAGE_SIZE_PRESETS:
        raise ValueError(
            f"Preset de tamanho de pagina invalido: {page_size_preset!r}. "
            f"Use: {', '.join(PAGE_SIZE_PRESETS)}."
        )

    orientation = (
        str(page_orientation).strip().lower()
        if page_orientation is not None and str(page_orientation).strip()
        else "portrait"
    )
    if orientation not in PAGE_ORIENTATIONS:
        raise ValueError(
            f"Orientacao de pagina invalida: {page_orientation!r}. "
            f"Use: {', '.join(PAGE_ORIENTATIONS)}."
        )

    fit_mode = (
        str(page_fit_mode).strip().lower()
        if page_fit_mode is not None and str(page_fit_mode).strip()
        else "contain"
    )
    if fit_mode not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {page_fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )

    preset_cfg = PAGE_SIZE_PRESETS[preset]
    if preset_cfg["width_mm"] is not None and preset_cfg["height_mm"] is not None:
        w_mm = float(preset_cfg["width_mm"])
        h_mm = float(preset_cfg["height_mm"])
        if orientation == "landscape" and w_mm < h_mm:
            w_mm, h_mm = h_mm, w_mm
        elif orientation == "portrait" and w_mm > h_mm:
            w_mm, h_mm = h_mm, w_mm
    else:
        w_mm = (
            _validar_dimensao_mm(page_width_mm, "page_width_mm")
            if page_width_mm is not None and str(page_width_mm).strip() != ""
            else 210.0
        )
        h_mm = (
            _validar_dimensao_mm(page_height_mm, "page_height_mm")
            if page_height_mm is not None and str(page_height_mm).strip() != ""
            else 297.0
        )

    return {
        "page_size_preset": preset,
        "page_width_mm": round(w_mm, 2),
        "page_height_mm": round(h_mm, 2),
        "page_orientation": orientation,
        "page_fit_mode": fit_mode,
    }


def resolver_dimensoes_pagina_alvo(
    page_size_preset: Any = None,
    page_width_mm: Any = None,
    page_height_mm: Any = None,
    page_orientation: Any = "portrait",
) -> tuple[float, float] | None:
    """Retorna (width_mm, height_mm) alvo ou None quando o modo for 'original'."""
    cfg = normalizar_config_pagina(
        page_size_preset=page_size_preset,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        page_orientation=page_orientation,
        page_fit_mode="contain",
    )
    if cfg["page_size_preset"] == "original":
        return None
    return float(cfg["page_width_mm"]), float(cfg["page_height_mm"])


def normalizar_qualidade_exportacao(
    export_quality: Any = None,
    scan_effect_scope: Any = None,
) -> dict[str, str]:
    """Valida e normaliza o perfil de qualidade de exportacao e escopo do efeito escaneado."""
    quality = (
        str(export_quality).strip().lower()
        if export_quality is not None and str(export_quality).strip()
        else "lossless"
    )
    if quality not in EXPORT_QUALITY_PROFILES:
        raise ValueError(
            f"Perfil de qualidade de exportacao invalido: {export_quality!r}. "
            f"Use: {', '.join(EXPORT_QUALITY_PROFILES)}."
        )

    scope = (
        str(scan_effect_scope).strip().lower()
        if scan_effect_scope is not None and str(scan_effect_scope).strip()
        else "ink_only"
    )
    if scope not in SCAN_EFFECT_SCOPES:
        raise ValueError(
            f"Escopo do efeito escaneado invalido: {scan_effect_scope!r}. "
            f"Use: {', '.join(SCAN_EFFECT_SCOPES)}."
        )

    return {
        "export_quality": quality,
        "scan_effect_scope": scope,
    }


def calcular_geometria_encaixe(
    orig_w: float,
    orig_h: float,
    target_w: float,
    target_h: float,
    fit_mode: str = "contain",
) -> dict[str, Any]:
    """Calcula retangulo de destino e recorte de origem para contain, cover ou stretch."""
    mode = str(fit_mode or "contain").strip().lower()
    if mode not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )
    ow = max(1e-6, float(orig_w))
    oh = max(1e-6, float(orig_h))
    tw = max(1e-6, float(target_w))
    th = max(1e-6, float(target_h))

    if mode == "stretch":
        return {
            "dest_rect": (0.0, 0.0, tw, th),
            "src_clip": (0.0, 0.0, ow, oh),
            "keep_proportion": False,
            "scale_x": tw / ow,
            "scale_y": th / oh,
        }

    if mode == "cover":
        scale = max(tw / ow, th / oh)
        crop_w = min(ow, tw / scale)
        crop_h = min(oh, th / scale)
        cx = max(0.0, (ow - crop_w) / 2.0)
        cy = max(0.0, (oh - crop_h) / 2.0)
        return {
            "dest_rect": (0.0, 0.0, tw, th),
            "src_clip": (cx, cy, cx + crop_w, cy + crop_h),
            "keep_proportion": True,
            "scale_x": scale,
            "scale_y": scale,
        }

    # mode == "contain"
    scale = min(tw / ow, th / oh)
    eff_w = min(tw, ow * scale)
    eff_h = min(th, oh * scale)
    dx = (tw - eff_w) / 2.0
    dy = (th - eff_h) / 2.0
    return {
        "dest_rect": (dx, dy, dx + eff_w, dy + eff_h),
        "src_clip": (0.0, 0.0, ow, oh),
        "keep_proportion": True,
        "scale_x": scale,
        "scale_y": scale,
    }


def _amostrar_cor_borda_papel(img_rgb: Image.Image) -> tuple[int, int, int]:
    """Amostra as bordas externas para preencher margens de contain com a cor natural do papel."""
    arr = np.asarray(img_rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    borda = max(4, min(16, w // 40 if w >= 40 else w, h // 40 if h >= 40 else h))
    borda = max(1, min(borda, h, w))
    amostras = np.concatenate(
        [
            arr[:borda, :, :].reshape(-1, 3),
            arr[-borda:, :, :].reshape(-1, 3),
            arr[:, :borda, :].reshape(-1, 3),
            arr[:, -borda:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    med = np.median(amostras, axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if lum >= 210.0:
        return (int(round(r)), int(round(g)), int(round(b)))
    return (255, 255, 255)


def ajustar_imagem_para_pagina(
    img_rgb: Image.Image,
    target_w: int,
    target_h: int,
    fit_mode: str = "contain",
    *,
    border_color: tuple[int, int, int] | None = None,
) -> Image.Image:
    """Ajusta uma imagem RGB para (target_w, target_h) usando contain, cover ou stretch."""
    mode = str(fit_mode or "contain").strip().lower()
    if mode not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    src_rgb = img_rgb if img_rgb.mode == "RGB" else img_rgb.convert("RGB")
    owns_src = src_rgb is not img_rgb
    try:
        orig_w, orig_h = src_rgb.size
        if (orig_w, orig_h) == (tw, th):
            out = src_rgb.copy()
            out.load()
            return out

        if mode == "stretch":
            return src_rgb.resize((tw, th), resample=Image.Resampling.LANCZOS)

        if mode == "cover":
            scale = max(tw / float(max(1, orig_w)), th / float(max(1, orig_h)))
            eff_w = max(tw, int(round(orig_w * scale)))
            eff_h = max(th, int(round(orig_h * scale)))
            resized = src_rgb.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
            try:
                left = max(0, (eff_w - tw) // 2)
                top = max(0, (eff_h - th) // 2)
                cropped = resized.crop((left, top, left + tw, top + th))
                cropped.load()
                return cropped
            finally:
                resized.close()

        # mode == "contain"
        scale = min(tw / float(max(1, orig_w)), th / float(max(1, orig_h)))
        eff_w = max(1, min(tw, int(round(orig_w * scale))))
        eff_h = max(1, min(th, int(round(orig_h * scale))))
        fill_rgb = (
            border_color
            if border_color is not None
            else _amostrar_cor_borda_papel(src_rgb)
        )
        canvas = Image.new("RGB", (tw, th), fill_rgb)
        resized = src_rgb.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
        try:
            paste_x = (tw - eff_w) // 2
            paste_y = (th - eff_h) // 2
            canvas.paste(resized, (paste_x, paste_y))
            return canvas
        finally:
            resized.close()
    finally:
        if owns_src:
            src_rgb.close()


def aplicar_variacao_optica_pagina_normal(
    page_rgba: np.ndarray,
    page_index: int,
    rng: random.Random,
    *,
    is_custom_bg: bool = False,
    pauta: bool = False,
    dpi_scale: float = 1.0,
) -> np.ndarray:
    """Aplica micro-variacao optica deterministica por pagina no modo normal (page_index > 0)."""
    if int(page_index) <= 0 or page_rgba.size == 0:
        return page_rgba

    h, w = int(page_rgba.shape[0]), int(page_rgba.shape[1])
    if h <= 0 or w <= 0:
        return page_rgba

    oversize = w >= 32767 or h >= 32767
    rgb = page_rgba[:, :, :3]

    if is_custom_bg:
        dt = [rng.choice((-2, -1, 0, 1, 2)) for _ in range(3)]
        if not any(v < 0 for v in dt):
            dt[rng.randrange(3)] = rng.choice((-2, -1))
        if not oversize:
            angle_deg = rng.uniform(0.08, 0.18) * rng.choice((-1.0, 1.0))
            shift_mag = rng.uniform(1.0, 2.0) * max(0.5, float(dpi_scale))
            tx = shift_mag * rng.choice((-1.0, 1.0))
            ty = rng.uniform(1.0, 2.0) * max(0.5, float(dpi_scale)) * rng.choice((-1.0, 1.0))
            mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
            mat[0, 2] += tx
            mat[1, 2] += ty
            rgb[:] = cv2.warpAffine(
                rgb,
                mat,
                (w, h),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT_101,
            )
        pos_s = tuple(max(0, dv) for dv in dt) + (0,)
        neg_s = tuple(max(0, -dv) for dv in dt) + (0,)
        if any(pos_s):
            cv2.add(page_rgba, pos_s, dst=page_rgba)
        if any(neg_s):
            cv2.subtract(page_rgba, neg_s, dst=page_rgba)
        return page_rgba

    if pauta:
        dt = [rng.choice((-2, -1, 0, 1)) for _ in range(3)]
    else:
        dt = [rng.choice((-2, -1, 0)) for _ in range(3)]
    if not any(v < 0 for v in dt):
        dt[rng.randrange(3)] = rng.choice((-2, -1))

    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
    lo_w = min(64, max(2, w))
    lo_h = min(64, max(2, h))
    tex_lo = np_rng.integers(127, 130, size=(lo_h, lo_w), dtype=np.uint8)
    if oversize:
        tex_pil = Image.fromarray(tex_lo, mode="L")
        try:
            tex_up = tex_pil.resize((w, h), resample=Image.Resampling.BILINEAR)
            try:
                tex_u8 = np.array(tex_up, dtype=np.uint8, copy=True)
            finally:
                tex_up.close()
        finally:
            tex_pil.close()
    else:
        tex_u8 = cv2.resize(tex_lo, (w, h), interpolation=cv2.INTER_LINEAR)

    paper_mask = (rgb[:, :, 0] >= 245) if pauta else None
    pos_tex = cv2.subtract(tex_u8, 128)
    neg_tex = cv2.subtract(128, tex_u8)
    del tex_u8

    pos_s = tuple(max(0, dv) for dv in dt) + (0,)
    neg_s = tuple(max(0, -dv) for dv in dt) + (0,)
    pos_rgba = cv2.cvtColor(pos_tex, cv2.COLOR_GRAY2RGBA)
    neg_rgba = cv2.cvtColor(neg_tex, cv2.COLOR_GRAY2RGBA)
    pos_rgba[:, :, 3] = 0
    neg_rgba[:, :, 3] = 0
    del pos_tex, neg_tex

    if paper_mask is not None:
        if not np.any(paper_mask):
            return page_rgba
        mod_rgba = cv2.add(page_rgba, pos_rgba)
        cv2.subtract(mod_rgba, neg_rgba, dst=mod_rgba)
        if any(pos_s):
            cv2.add(mod_rgba, pos_s, dst=mod_rgba)
        if any(neg_s):
            cv2.subtract(mod_rgba, neg_s, dst=mod_rgba)
        page_rgba[paper_mask] = mod_rgba[paper_mask]
    else:
        cv2.add(page_rgba, pos_rgba, dst=page_rgba)
        cv2.subtract(page_rgba, neg_rgba, dst=page_rgba)
        if any(pos_s):
            cv2.add(page_rgba, pos_s, dst=page_rgba)
        if any(neg_s):
            cv2.subtract(page_rgba, neg_s, dst=page_rgba)
    return page_rgba


def _criar_pagina_a4(
    pauta: bool,
    first_baseline_y: float,
    line_height_px: float,
    page_w: int = PAGE_W_PX,
    page_h: int = PAGE_H_PX,
    *,
    margin_left_px: float | None = None,
    margin_bottom_px: float | None = None,
    paper_style: str | None = None,
    dpi: int = DOCUMENT_EXPORT_DPI,
    seed: int | None = None,
    page_index: int = 0,
) -> Image.Image:
    """Cria pagina em branco, pautada ou procedural alinhada as linhas de base (com cache LRU)."""
    if paper_style is not None and str(paper_style).strip():
        from handwrite.paper_styles import (
            _TEXTURED_PAPER_STYLES,
            gerar_papel_procedural,
            normalizar_paper_style,
        )

        resolved_style = normalizar_paper_style(paper_style, pauta=pauta)
        if resolved_style in ("ruled", "blank"):
            pauta = resolved_style == "ruled"
        else:
            is_textured = resolved_style in _TEXTURED_PAPER_STYLES
            dpi_eff = max(36, int(dpi))
            cache_key_proc: tuple[Any, ...] = (
                "proc",
                resolved_style,
                round(float(first_baseline_y), 4),
                round(float(line_height_px), 4),
                int(page_w),
                int(page_h),
                round(float(margin_left_px), 4) if margin_left_px is not None else None,
                round(float(margin_bottom_px), 4) if margin_bottom_px is not None else None,
                dpi_eff,
                (int(seed) if seed is not None else None) if is_textured else None,
                int(page_index) if is_textured else 0,
            )
            cached_proc = _A4_PAGE_CACHE.get(cache_key_proc, lambda im: im.copy())
            if cached_proc is not None:
                return cached_proc

            px_to_mm = MM_PER_INCH / float(dpi_eff)
            m_esq_mm = (
                float(margin_left_px) * px_to_mm
                if margin_left_px is not None
                else 25.0
            )
            m_inf_mm = (
                float(margin_bottom_px) * px_to_mm
                if margin_bottom_px is not None
                else 22.0
            )
            arr_rgba = gerar_papel_procedural(
                resolved_style,
                page_w,
                page_h,
                dpi=dpi_eff,
                seed=seed,
                page_index=int(page_index),
                first_baseline_y=float(first_baseline_y),
                line_height_px=float(line_height_px),
                margem_esq_mm=m_esq_mm,
                margem_inf_mm=m_inf_mm,
                rgba=True,
            )
            proc_img = Image.fromarray(arr_rgba, mode="RGBA")
            _A4_PAGE_CACHE.put(
                cache_key_proc,
                proc_img.copy(),
                _pil_image_bytes(proc_img),
                _close_image_quietly,
            )
            return proc_img

    cache_key = (
        bool(pauta),
        round(float(first_baseline_y), 4),
        round(float(line_height_px), 4),
        int(page_w),
        int(page_h),
        round(float(margin_left_px), 4) if margin_left_px is not None else None,
        round(float(margin_bottom_px), 4) if margin_bottom_px is not None else None,
    )
    cached = _A4_PAGE_CACHE.get(cache_key, lambda im: im.copy())
    if cached is not None:
        return cached

    bg = (253, 253, 251, 255) if pauta else (255, 255, 255, 255)
    canvas_img = Image.new("RGBA", (page_w, page_h), bg)
    if not pauta:
        _A4_PAGE_CACHE.put(
            cache_key,
            canvas_img.copy(),
            _pil_image_bytes(canvas_img),
            _close_image_quietly,
        )
        return canvas_img

    draw = ImageDraw.Draw(canvas_img)
    sx = page_w / float(PAGE_W_PX)
    sy = page_h / float(PAGE_H_PX)
    line_w = max(1, int(round(2.0 * min(sx, sy))))
    if margin_left_px is not None:
        x_start = max(12, int(round(float(margin_left_px) * 0.4)))
        x_end = max(x_start + 1, page_w - x_start)
        margin_x = max(12, int(round(float(margin_left_px) - 20.0)))
    else:
        x_start = int(round(120 * sx))
        x_end = page_w - int(round(120 * sx))
        margin_x = int(round((MARGIN_LEFT_PX - 20) * sx))
    margin_bottom = (
        float(margin_bottom_px)
        if margin_bottom_px is not None
        else float(MARGIN_BOTTOM_PX) * sy
    )
    y = first_baseline_y
    while y <= page_h - margin_bottom:
        yi = int(round(y))
        draw.line([(x_start, yi), (x_end, yi)], fill=(203, 217, 230, 255), width=line_w)
        y += line_height_px

    draw.line(
        [(margin_x, 0), (margin_x, page_h)],
        fill=(232, 180, 184, 255),
        width=line_w,
    )
    _A4_PAGE_CACHE.put(
        cache_key,
        canvas_img.copy(),
        _pil_image_bytes(canvas_img),
        _close_image_quietly,
    )
    return canvas_img


def _carregar_fundo_personalizado(
    caminho: str | Path,
    can_w: int,
    can_h: int,
    line_height_fallback: float | None = None,
    *,
    fit_mode: str | None = None,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> tuple[Image.Image, list[float], float, float]:
    """Carrega PDF/imagem de folha pautada e detecta linhas e margens uteis."""
    is_pdf, caminho_path, _, safe_name = _validar_documento_origem(caminho)
    assert caminho_path is not None

    sig = _file_cache_sig(caminho_path)
    cache_key = (
        sig,
        int(can_w),
        int(can_h),
        int(dpi),
        round(float(line_height_fallback), 4)
        if line_height_fallback is not None
        else None,
        fit_mode,
    )
    if sig is not None:
        cached = _CUSTOM_BG_CACHE.get(
            cache_key,
            lambda entry: (entry[0].copy(), list(entry[1]), entry[2], entry[3]),
        )
        if cached is not None:
            return cached

    if is_pdf:
        if fit_mode is not None:
            with abrir_documento_completo(caminho_path) as doc:
                fundo_rgb = doc.rasterizar_ajustado(
                    0, can_w, can_h, fit_mode=fit_mode
                )
            eff_w, eff_h = fundo_rgb.size
        else:
            fundo_rgb, _, _ = rasterizar_pagina_documento(
                caminho_path,
                page_index=0,
                dpi=int(dpi),
            )
            if fundo_rgb.size != (can_w, can_h):
                orig_w, orig_h = fundo_rgb.size
                scale = min(
                    can_w / float(max(1, orig_w)), can_h / float(max(1, orig_h))
                )
                eff_w = max(1, int(round(orig_w * scale)))
                eff_h = max(1, int(round(orig_h * scale)))
                resized = fundo_rgb.resize(
                    (eff_w, eff_h), resample=Image.Resampling.LANCZOS
                )
                fundo_rgb.close()
                fundo_rgb = resized
            else:
                eff_w, eff_h = can_w, can_h
    else:
        fundo_rgb = _abrir_imagem_rgb_plana(caminho_path)
        if fit_mode is not None:
            if fundo_rgb.size != (can_w, can_h):
                adjusted = ajustar_imagem_para_pagina(
                    fundo_rgb, can_w, can_h, fit_mode=fit_mode
                )
                fundo_rgb.close()
                fundo_rgb = adjusted
            eff_w, eff_h = fundo_rgb.size
        elif fundo_rgb.size != (can_w, can_h):
            orig_w, orig_h = fundo_rgb.size
            scale = min(can_w / float(max(1, orig_w)), can_h / float(max(1, orig_h)))
            eff_w = max(1, int(round(orig_w * scale)))
            eff_h = max(1, int(round(orig_h * scale)))
            resized = fundo_rgb.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
            fundo_rgb.close()
            fundo_rgb = resized
        else:
            eff_w, eff_h = can_w, can_h

    arr_rgb = np.asarray(fundo_rgb, dtype=np.uint8)
    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)
    bg = cv2.GaussianBlur(gray, (1, 31), 0)
    diff = np.clip(bg.astype(np.float32) - gray.astype(np.float32), 0.0, 255.0)

    cx0 = int(round(eff_w * 0.15))
    cx1 = int(round(eff_w * 0.85))
    diff_central = diff[:, cx0:cx1]
    p75 = float(np.percentile(diff_central, 75))
    thr_px = max(6.0, p75 * 3.0 + 3.0)

    mask_full = (diff >= thr_px).astype(np.uint8)
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 1))
    k_open = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(15, int(round(eff_w * 0.012))), 1)
    )
    horiz_lines = cv2.morphologyEx(
        cv2.morphologyEx(mask_full, cv2.MORPH_CLOSE, k_close),
        cv2.MORPH_OPEN,
        k_open,
    )

    row_cov = horiz_lines[:, cx0:cx1].sum(axis=1) / float(eff_w)
    ys = np.where(row_cov >= 0.55)[0]

    raw_centroids: list[float] = []
    if len(ys) > 0:
        max_band_h = max(15, int(round(eff_h * 0.008)))
        splits = np.where(np.diff(ys) > 3)[0] + 1
        for grupo in np.split(ys, splits):
            if int(grupo[-1] - grupo[0] + 1) > max_band_h:
                continue
            y_idx = grupo.astype(np.float32)
            pesos = diff_central[grupo, :].mean(axis=1)
            soma_p = float(pesos.sum())
            cy = float((y_idx * pesos).sum() / soma_p) if soma_p > 0 else float(y_idx.mean())
            raw_centroids.append(cy)

    baselines_y: list[float] = []
    if len(raw_centroids) >= 5:
        step_med = float(np.median(np.diff(raw_centroids)))
        if step_med >= 20.0:
            runs: list[list[float]] = [[raw_centroids[0]]]
            for y_cur in raw_centroids[1:]:
                if abs((y_cur - runs[-1][-1]) - step_med) <= 0.25 * step_med:
                    runs[-1].append(y_cur)
                else:
                    runs.append([y_cur])
            for run in runs:
                if len(run) >= 3:
                    baselines_y.extend(run)

    sx = eff_w / float(PAGE_W_PX)
    sy = eff_h / float(PAGE_H_PX)

    if len(baselines_y) >= 5:
        x_starts: list[float] = []
        x_ends: list[float] = []
        for cy in baselines_y:
            yi = int(round(cy))
            y_lo = max(0, yi - 1)
            y_hi = min(eff_h, yi + 2)
            xs = np.where(horiz_lines[y_lo:y_hi, :].any(axis=0))[0]
            if len(xs) > 0:
                x_starts.append(float(xs.min()))
                x_ends.append(float(xs.max()))

        pad_inner = max(16.0, eff_w * 0.01)
        min_border = max(90.0, eff_w * 0.045)
        x_esq = (
            max(min_border, float(np.median(x_starts)) + pad_inner)
            if x_starts
            else float(MARGIN_LEFT_PX) * sx
        )
        x_dir = (
            min(float(eff_w) - min_border, float(np.median(x_ends)) - pad_inner)
            if x_ends
            else float(eff_w) - float(MARGIN_RIGHT_PX) * sx
        )

        vx0 = int(round(eff_w * 0.05))
        vx1 = int(round(eff_w * 0.33))
        vy0 = max(0, int(round(min(baselines_y[0], eff_h * 0.15))))
        vy1 = min(eff_h, int(round(max(baselines_y[-1], eff_h * 0.85))))
        if vx1 > vx0 and vy1 > vy0:
            bg_h = cv2.GaussianBlur(gray, (31, 1), 0)
            diff_v = np.clip(bg_h.astype(np.float32) - gray.astype(np.float32), 0.0, 255.0)
            diff_v_roi = diff_v[vy0:vy1, vx0:vx1]
            thr_v = max(6.0, float(np.percentile(diff_v_roi, 75)) * 3.0 + 3.0)
            mask_v = (diff_v_roi >= thr_v).astype(np.uint8)
            kv_close = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 7))
            kv_open = cv2.getStructuringElement(
                cv2.MORPH_RECT, (1, max(20, int(round(eff_h * 0.015))))
            )
            vert_lines = cv2.morphologyEx(
                cv2.morphologyEx(mask_v, cv2.MORPH_CLOSE, kv_close),
                cv2.MORPH_OPEN,
                kv_open,
            )
            min_span_v = 0.55 * max(1.0, baselines_y[-1] - baselines_y[0])
            col_cov = vert_lines.sum(axis=0)
            xs_v = np.where(col_cov >= min_span_v)[0]
            if len(xs_v) > 0:
                max_col_w = max(15, int(round(eff_w * 0.01)))
                v_splits = np.where(np.diff(xs_v) > 3)[0] + 1
                candidatos_m: list[float] = []
                for grupo in np.split(xs_v, v_splits):
                    if int(grupo[-1] - grupo[0] + 1) <= max_col_w:
                        candidatos_m.append(float(vx0) + float(grupo.mean()))
                if candidatos_m:
                    x_margem = max(candidatos_m)
                    x_esq = max(x_esq, x_margem + max(18.0, eff_w * 0.008))

        if x_dir - x_esq < max(200.0, eff_w * 0.35):
            x_esq = float(MARGIN_LEFT_PX) * sx
            x_dir = float(eff_w) - float(MARGIN_RIGHT_PX) * sx
        if sig is not None:
            _CUSTOM_BG_CACHE.put(
                cache_key,
                (fundo_rgb.copy(), tuple(baselines_y), float(x_esq), float(x_dir)),
                _pil_image_bytes(fundo_rgb),
                _close_custom_bg_entry,
            )
        return fundo_rgb, baselines_y, x_esq, x_dir

    lh_fb = (
        float(line_height_fallback)
        if line_height_fallback is not None
        else max(24.0, 195.0 * 0.92 * ESCALA_PAUTA_REF)
    )
    baselines_fb: list[float] = []
    y_fb = float(MARGIN_TOP_PX) * sy + lh_fb * 0.72
    y_limit = float(eff_h) - float(MARGIN_BOTTOM_PX) * sy
    while y_fb <= y_limit:
        baselines_fb.append(y_fb)
        y_fb += lh_fb
    if not baselines_fb:
        baselines_fb.append(min(float(eff_h) * 0.5, float(MARGIN_TOP_PX) * sy + lh_fb * 0.72))
    x_esq_fb = float(MARGIN_LEFT_PX) * sx
    x_dir_fb = float(eff_w) - float(MARGIN_RIGHT_PX) * sx
    if sig is not None:
        _CUSTOM_BG_CACHE.put(
            cache_key,
            (fundo_rgb.copy(), tuple(baselines_fb), float(x_esq_fb), float(x_dir_fb)),
            _pil_image_bytes(fundo_rgb),
            _close_custom_bg_entry,
        )
    return fundo_rgb, baselines_fb, x_esq_fb, x_dir_fb


def _validar_documento_origem(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> tuple[bool, Path | None, bytes | None, str]:
    """Valida documento PDF ou imagem (caminho ou bytes) e retorna (is_pdf, path, raw_bytes, safe_name)."""
    if isinstance(origem, (bytes, bytearray)):
        raw = bytes(origem)
        if len(raw) == 0:
            raise ValueError("Documento vazio nao pode ser carregado.")
        if len(raw) > int(max_bytes):
            max_mb = max(1, int(max_bytes) // (1024 * 1024))
            raise ValueError(f"Documento excede o limite de {max_mb} MB.")

        if filename is not None and str(filename).strip():
            safe_name = Path(str(filename).replace("\\", "/")).name.strip()
            if not safe_name or safe_name in (".", ".."):
                raise ValueError("Nome de documento invalido.")
            ext = Path(safe_name).suffix.lower()
            if ext not in DOCUMENT_ALLOWED_EXTS:
                raise ValueError(
                    f"Extensao de documento nao suportada ({ext or 'sem extensao'}): {safe_name}"
                )
            is_pdf = ext == ".pdf"
        else:
            is_pdf = raw.startswith(b"%PDF")
            safe_name = "documento.pdf" if is_pdf else "documento.png"
        return is_pdf, None, raw, safe_name

    if isinstance(origem, (str, Path)):
        raw_str = reject_unc_path(origem, "Caminho de documento")
        if not raw_str:
            raise ValueError("Caminho de documento vazio.")
        caminho = Path(raw_str)
        if not caminho.is_file():
            raise FileNotFoundError(f"Arquivo de documento nao encontrado: {caminho}")
        ext = caminho.suffix.lower()
        if ext not in DOCUMENT_ALLOWED_EXTS:
            raise ValueError(
                f"Extensao de documento nao suportada ({ext or 'sem extensao'}): {caminho.name}"
            )
        size = caminho.stat().st_size
        if size <= 0:
            raise ValueError(f"Documento vazio nao pode ser carregado: {caminho.name}")
        if size > int(max_bytes):
            max_mb = max(1, int(max_bytes) // (1024 * 1024))
            raise ValueError(f"Documento excede o limite de {max_mb} MB: {caminho.name}")
        safe_name = caminho.name
        return ext == ".pdf", caminho, None, safe_name

    raise ValueError("Origem de documento invalida: informe caminho (str/Path) ou bytes.")


def _extrair_dpi_imagem(im: Image.Image) -> tuple[float, float] | None:
    """Extrai DPI valido (36..2400) dos metadados Pillow da imagem, se houver."""
    raw_dpi = im.info.get("dpi")
    if not isinstance(raw_dpi, (tuple, list)) or len(raw_dpi) < 2:
        return None
    try:
        dx = float(raw_dpi[0])
        dy = float(raw_dpi[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(dx) and math.isfinite(dy)):
        return None
    if not (36.0 <= dx <= 2400.0 and 36.0 <= dy <= 2400.0):
        return None
    return (dx, dy)


def _abrir_imagem_rgb_plana_com_dpi(
    src: Path | bytes,
) -> tuple[Image.Image, tuple[float, float] | None]:
    """Abre imagem via Pillow aplicando EXIF, achatando alfa sobre branco e retornando DPI."""
    fp: Any = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    try:
        with Image.open(fp) as im:
            w0, h0 = im.size
            if w0 <= 0 or h0 <= 0:
                raise ValueError("Imagem com dimensoes invalidas.")
            if w0 * h0 > DOCUMENT_MAX_PIXELS:
                raise ValueError("Imagem excede o limite maximo de pixels permitido.")
            dpi_meta = _extrair_dpi_imagem(im)
            transposed = ImageOps.exif_transpose(im)
            try:
                if transposed.mode in ("RGBA", "LA") or (
                    transposed.mode == "P" and "transparency" in transposed.info
                ):
                    rgba = transposed.convert("RGBA")
                    try:
                        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                        try:
                            flat = Image.alpha_composite(bg, rgba).convert("RGB")
                        finally:
                            bg.close()
                    finally:
                        rgba.close()
                else:
                    flat = transposed.convert("RGB")
                flat.load()
                return flat, dpi_meta
            finally:
                if transposed is not im:
                    transposed.close()
    except Image.DecompressionBombError as exc:
        raise ValueError("Imagem excede o limite maximo de pixels permitido.") from exc


def _abrir_imagem_rgb_plana(src: Path | bytes) -> Image.Image:
    """Abre imagem via Pillow aplicando EXIF e achatando alfa sobre branco."""
    flat, _ = _abrir_imagem_rgb_plana_com_dpi(src)
    return flat


def _calcular_dimensoes_imagem_canonicas(
    orig_w: int,
    orig_h: int,
    dpi_meta: tuple[float, float] | None,
) -> tuple[int, int, float, float]:
    """Calcula (w_300, h_300, w_pt, h_pt) respeitando DPI embutido quando valido."""
    if dpi_meta is not None:
        dx, dy = dpi_meta
        w_raw = max(1, int(round(float(orig_w) * float(DOCUMENT_EXPORT_DPI) / dx)))
        h_raw = max(1, int(round(float(orig_h) * float(DOCUMENT_EXPORT_DPI) / dy)))
        w_300, h_300 = _limitar_dimensao_canonica(w_raw, h_raw)
        if w_raw > DOCUMENT_MAX_RASTER_DIM or h_raw > DOCUMENT_MAX_RASTER_DIM:
            w_pt = float(w_300) * PT_PER_INCH / float(DOCUMENT_EXPORT_DPI)
            h_pt = float(h_300) * PT_PER_INCH / float(DOCUMENT_EXPORT_DPI)
        else:
            w_pt = float(orig_w) * PT_PER_INCH / dx
            h_pt = float(orig_h) * PT_PER_INCH / dy
        return w_300, h_300, float(w_pt), float(h_pt)

    w_300, h_300 = _limitar_dimensao_canonica(orig_w, orig_h)
    w_pt = float(w_300) * PT_PER_INCH / float(DOCUMENT_EXPORT_DPI)
    h_pt = float(h_300) * PT_PER_INCH / float(DOCUMENT_EXPORT_DPI)
    return w_300, h_300, float(w_pt), float(h_pt)


def _detectar_tamanhos_mistos(pages: list[dict[str, Any]], tol_mm: float = 1.5) -> bool:
    if len(pages) < 2:
        return False
    widths = [float(p.get("width_mm", pt_to_mm(float(p["width_pt"])))) for p in pages]
    heights = [float(p.get("height_mm", pt_to_mm(float(p["height_pt"])))) for p in pages]
    return (max(widths) - min(widths) > tol_mm) or (max(heights) - min(heights) > tol_mm)


def _limitar_dimensao_canonica(w: int, h: int) -> tuple[int, int]:
    """Limita dimensao canonica a DOCUMENT_MAX_RASTER_DIM preservando proporcao."""
    max_dim = max(w, h)
    if max_dim <= DOCUMENT_MAX_RASTER_DIM:
        return max(1, int(w)), max(1, int(h))
    scale = DOCUMENT_MAX_RASTER_DIM / float(max_dim)
    return max(1, int(round(w * scale))), max(1, int(round(h * scale)))


def calcular_escala_raster_pdf(w_pt: float, h_pt: float, target_dpi: int) -> float:
    """Calcula escala de rasterizacao respeitando DOCUMENT_MAX_RASTER_DIM e DOCUMENT_MAX_PIXELS."""
    w_safe = max(1.0, float(w_pt))
    h_safe = max(1.0, float(h_pt))
    max_pt = max(w_safe, h_safe)
    scale = min(
        float(target_dpi) / 72.0,
        DOCUMENT_MAX_RASTER_DIM / max_pt,
        math.sqrt(DOCUMENT_MAX_PIXELS / (w_safe * h_safe)),
    )
    while scale > 1e-6 and (
        math.ceil(w_safe * scale) > DOCUMENT_MAX_RASTER_DIM
        or math.ceil(h_safe * scale) > DOCUMENT_MAX_RASTER_DIM
        or math.ceil(w_safe * scale) * math.ceil(h_safe * scale) > DOCUMENT_MAX_PIXELS
    ):
        scale *= 0.999
    return max(1e-6, scale)


def _inspecionar_pdf_doc(doc: Any, safe_name: str) -> dict[str, Any]:
    """Extrai metadados de paginas de um documento PDFium ja aberto."""
    page_count = len(doc)
    if page_count == 0:
        raise ValueError(f"O arquivo PDF '{safe_name}' nao possui paginas.")
    if page_count > DOCUMENT_MAX_PAGES:
        raise ValueError(
            f"O arquivo PDF excede o limite de {DOCUMENT_MAX_PAGES} paginas ({page_count})."
        )
    pages: list[dict[str, Any]] = []
    for idx in range(page_count):
        page = doc[idx]
        try:
            w_pt, h_pt = _pdfium_page_size(page)
        finally:
            page.close()
        w_300, h_300 = _limitar_dimensao_canonica(
            max(1, int(round(w_pt * DOCUMENT_EXPORT_DPI / 72.0))),
            max(1, int(round(h_pt * DOCUMENT_EXPORT_DPI / 72.0))),
        )
        pages.append(
            {
                "page": idx,
                "width_pt": w_pt,
                "height_pt": h_pt,
                "width_mm": round(pt_to_mm(w_pt), 2),
                "height_mm": round(pt_to_mm(h_pt), 2),
                "width_px_300": w_300,
                "height_px_300": h_300,
            }
        )
    return {
        "is_pdf": True,
        "name": safe_name,
        "page_count": len(pages),
        "has_mixed_sizes": _detectar_tamanhos_mistos(pages),
        "pages": pages,
    }


def _rasterizar_pagina_pdf_doc(
    doc: Any,
    page_index: int,
    target_dpi: int,
    safe_name: str,
    *,
    cache_source: tuple[str, int, int] | None = None,
) -> tuple[Image.Image, float, float]:
    """Rasteriza uma pagina de um documento PDFium ja aberto em RGB (com cache LRU)."""
    page_count = len(doc)
    if page_count == 0:
        raise ValueError(f"O arquivo PDF '{safe_name}' nao possui paginas.")
    if page_count > DOCUMENT_MAX_PAGES:
        raise ValueError(
            f"O arquivo PDF excede o limite de {DOCUMENT_MAX_PAGES} paginas ({page_count})."
        )
    if page_index >= page_count:
        raise IndexError(
            f"Pagina {page_index} fora do intervalo (total: {page_count})."
        )
    cache_key = (
        ("pdf_dpi", *cache_source, int(page_index), int(target_dpi), None)
        if cache_source is not None
        else None
    )
    if cache_key is not None:
        cached = _PDF_PAGE_CACHE.get(
            cache_key,
            lambda entry: (entry[0].copy(), entry[1], entry[2]),
        )
        if cached is not None:
            return cached
    page = doc[page_index]
    try:
        w_pt, h_pt = _pdfium_page_size(page)
        scale = calcular_escala_raster_pdf(w_pt, h_pt, target_dpi)
        img = _render_pdfium_page_rgb(page, scale)
        if (
            img.width * img.height > DOCUMENT_MAX_PIXELS
            or max(img.size) > DOCUMENT_MAX_RASTER_DIM
        ):
            img.close()
            raise ValueError("Pagina PDF excede os limites maximos de rasterizacao.")
        if cache_key is not None:
            _PDF_PAGE_CACHE.put(
                cache_key,
                (img.copy(), w_pt, h_pt),
                _pil_image_bytes(img),
                _close_custom_bg_entry,
            )
        return img, w_pt, h_pt
    finally:
        page.close()


def _pdfium_page_size(page: Any) -> tuple[float, float]:
    with pdfium_lock():
        width, height = page.get_size()
    return max(1.0, float(width)), max(1.0, float(height))


def _render_pdfium_page_rgb(
    page: Any,
    scale: float,
    *,
    rotation: int = 0,
    crop: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
) -> Image.Image:
    with pdfium_lock():
        bitmap = page.render(
            scale=scale,
            rotation=rotation,
            crop=crop,
            rev_byteorder=True,
            fill_color=(255, 255, 255, 255),
        )
        try:
            pil_image = bitmap.to_pil()
            try:
                img = pil_image.convert("RGB")
                img.load()
                return img
            finally:
                pil_image.close()
        finally:
            bitmap.close()


def _abrir_pdfium_doc(origem: str | bytes, safe_name: str) -> Any:
    try:
        return pdfium.PdfDocument(origem)
    except Exception as exc:
        error_text = str(exc).lower()
        if "password" in error_text or "senha" in error_text:
            raise ValueError(
                f"O arquivo PDF '{safe_name}' esta protegido por senha e nao pode ser aberto."
            ) from exc
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc


def _ler_paginas_pdf(stream: Any, safe_name: str) -> tuple[Any, Any]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception:
                decrypted = 0
            if not decrypted:
                raise ValueError(
                    f"O arquivo PDF '{safe_name}' esta protegido por senha e nao pode ser aberto."
                )
        return reader, reader.pages
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc


def _validar_params_raster(page_index: int, dpi: int) -> tuple[int, int]:
    if isinstance(page_index, bool) or int(page_index) < 0:
        raise ValueError("page_index deve ser um inteiro >= 0.")
    if isinstance(dpi, bool) or not (36 <= int(dpi) <= 600):
        raise ValueError("dpi deve estar entre 36 e 600.")
    return int(page_index), int(dpi)


def _limitar_alvo_raster(w: int, h: int) -> tuple[int, int]:
    """Limita (w, h) de destino aos limites seguros de rasterizacao preservando proporcao."""
    tw = max(1, int(w))
    th = max(1, int(h))
    scale = min(
        1.0,
        DOCUMENT_MAX_RASTER_DIM / float(max(tw, th)),
        math.sqrt(DOCUMENT_MAX_PIXELS / float(max(1, tw * th))),
    )
    if scale >= 1.0:
        return tw, th
    return max(1, int(round(tw * scale))), max(1, int(round(th * scale)))


def _transpose_cw(img: Image.Image, rotation_deg: int) -> Image.Image:
    """Rotaciona imagem RGB no sentido horario usando transpose lossless do Pillow."""
    rot = int(rotation_deg) % 360
    if rot == 90:
        out = img.transpose(Image.Transpose.ROTATE_270)
        img.close()
        return out
    if rot == 180:
        out = img.transpose(Image.Transpose.ROTATE_180)
        img.close()
        return out
    if rot == 270:
        out = img.transpose(Image.Transpose.ROTATE_90)
        img.close()
        return out
    return img


def _rasterizar_pagina_pdf_exata(
    page: Any,
    target_w_px: int,
    target_h_px: int,
    fit_mode: str = "contain",
    *,
    rotation_deg: int = 0,
    crop_visual: tuple[float, float, float, float] | None = None,
) -> Image.Image:
    """Rasteriza uma pagina PDFium diretamente nas dimensoes alvo em RGB."""
    tw, th = _limitar_alvo_raster(target_w_px, target_h_px)
    rot = int(rotation_deg) % 360
    src_w, src_h = _pdfium_page_size(page)
    swapped = rot in (90, 270)
    vis_w = src_h if swapped else src_w
    vis_h = src_w if swapped else src_h
    mode = str(fit_mode or "contain").strip().lower()
    if mode not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )

    left, top, right, bottom = (
        tuple(float(v) for v in crop_visual)
        if crop_visual is not None
        else (0.0, 0.0, 0.0, 0.0)
    )
    crop_w = max(1e-6, vis_w * (1.0 - left - right))
    crop_h = max(1e-6, vis_h * (1.0 - top - bottom))
    if mode == "cover":
        geom = calcular_geometria_encaixe(crop_w, crop_h, float(tw), float(th), mode)
        x0, y0, x1, y1 = geom["src_clip"]
        extra_l = x0 / crop_w
        extra_t = y0 / crop_h
        extra_r = (crop_w - x1) / crop_w
        extra_b = (crop_h - y1) / crop_h
        remaining_w = 1.0 - left - right
        remaining_h = 1.0 - top - bottom
        left += extra_l * remaining_w
        right += extra_r * remaining_w
        top += extra_t * remaining_h
        bottom += extra_b * remaining_h
        crop_w = max(1e-6, vis_w * (1.0 - left - right))
        crop_h = max(1e-6, vis_h * (1.0 - top - bottom))
        scale = max(tw / crop_w, th / crop_h)
        img = _render_pdfium_page_rgb(
            page,
            scale,
            rotation=rot,
            crop=(left * vis_w, bottom * vis_h, right * vis_w, top * vis_h),
        )
        try:
            return img.resize((tw, th), resample=Image.Resampling.LANCZOS)
        finally:
            img.close()

    if mode == "stretch":
        scale = max(tw / crop_w, th / crop_h)
        img = _render_pdfium_page_rgb(
            page,
            scale,
            rotation=rot,
            crop=(left * vis_w, bottom * vis_h, right * vis_w, top * vis_h),
        )
        try:
            return img.resize((tw, th), resample=Image.Resampling.LANCZOS)
        finally:
            img.close()

    scale = min(tw / crop_w, th / crop_h)
    eff_w = max(1, min(tw, int(round(crop_w * scale))))
    eff_h = max(1, min(th, int(round(crop_h * scale))))
    content = _render_pdfium_page_rgb(
        page,
        scale,
        rotation=rot,
        crop=(left * vis_w, bottom * vis_h, right * vis_w, top * vis_h),
    )
    if content.size != (eff_w, eff_h):
        fixed = content.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
        content.close()
        content = fixed
    if (eff_w, eff_h) == (tw, th):
        return content

    border_rgb = _amostrar_cor_borda_papel(content)
    canvas = Image.new("RGB", (tw, th), border_rgb)
    try:
        canvas.paste(content, ((tw - eff_w) // 2, (th - eff_h) // 2))
        return canvas
    finally:
        content.close()


class DocumentoAberto:
    """Handle unificado para PDF vetorial ou imagem nativa aberta uma unica vez."""

    def __init__(
        self,
        *,
        info: dict[str, Any],
        is_pdf: bool,
        safe_name: str,
        pdf_doc: Any | None = None,
        base_img: Image.Image | None = None,
        w_300: int = 1,
        h_300: int = 1,
        w_pt: float = 1.0,
        h_pt: float = 1.0,
        source_sig: tuple[str, int, int] | None = None,
    ) -> None:
        self.info = info
        self.is_pdf = is_pdf
        self._safe_name = safe_name
        self.pdf_doc = pdf_doc
        self.base_img = base_img
        self._w_300 = w_300
        self._h_300 = h_300
        self._w_pt = w_pt
        self._h_pt = h_pt
        self._source_sig = source_sig

    def rasterizar(
        self,
        page_index: int,
        target_dpi: int,
        *,
        adjustment: dict[str, Any] | None = None,
    ) -> tuple[Image.Image, float, float]:
        p_idx, dpi_eff = _validar_params_raster(page_index, target_dpi)
        adj_norm = None
        has_adj = False
        if adjustment is not None:
            from handwrite.artbook import ajuste_ativo, normalizar_ajuste_pagina

            adj_norm = normalizar_ajuste_pagina(adjustment)
            has_adj = ajuste_ativo(adj_norm)
        adj_key = _adjustment_cache_key(adj_norm) if (has_adj and adj_norm is not None) else None

        if self.is_pdf:
            assert self.pdf_doc is not None
            if not has_adj or adj_norm is None:
                return _rasterizar_pagina_pdf_doc(
                    self.pdf_doc,
                    p_idx,
                    dpi_eff,
                    self._safe_name,
                    cache_source=self._source_sig,
                )
            from handwrite.artbook import (
                aplicar_ajustes_imagem_pagina,
                mapear_crop_visual_para_origem,
            )

            n_pages = len(self.pdf_doc)
            if p_idx >= n_pages:
                raise IndexError(
                    f"Pagina {p_idx} fora do intervalo (total: {n_pages})."
                )
            cache_key = (
                ("pdf_dpi", *self._source_sig, p_idx, dpi_eff, adj_key)
                if self._source_sig is not None
                else None
            )
            if cache_key is not None:
                cached = _PDF_PAGE_CACHE.get(
                    cache_key,
                    lambda entry: (entry[0].copy(), entry[1], entry[2]),
                )
                if cached is not None:
                    return cached
            page = self.pdf_doc[p_idx]
            try:
                page_w, page_h = _pdfium_page_size(page)
            finally:
                page.close()
            rot = int(adj_norm["rotation_deg"]) % 360
            crop_vis = (
                float(adj_norm["crop_left"]),
                float(adj_norm["crop_top"]),
                float(adj_norm["crop_right"]),
                float(adj_norm["crop_bottom"]),
            )
            ol, ot, or_, ob = mapear_crop_visual_para_origem(*crop_vis, rot)
            src_w = max(1.0, page_w * (1.0 - ol - or_))
            src_h = max(1.0, page_h * (1.0 - ot - ob))
            vis_w_pt = src_h if rot in (90, 270) else src_w
            vis_h_pt = src_w if rot in (90, 270) else src_h
            scale = calcular_escala_raster_pdf(vis_w_pt, vis_h_pt, dpi_eff)
            tw_px = max(1, int(round(vis_w_pt * scale)))
            th_px = max(1, int(round(vis_h_pt * scale)))
            page = self.pdf_doc[p_idx]
            try:
                img = _rasterizar_pagina_pdf_exata(
                    page,
                    tw_px,
                    th_px,
                    fit_mode="stretch",
                    rotation_deg=rot,
                    crop_visual=crop_vis,
                )
            finally:
                page.close()
            try:
                cleaned = aplicar_ajustes_imagem_pagina(
                    img, adj_norm, aplicar_geometria=False
                )
                if cache_key is not None:
                    _PDF_PAGE_CACHE.put(
                        cache_key,
                        (cleaned.copy(), vis_w_pt, vis_h_pt),
                        _pil_image_bytes(cleaned),
                        _close_custom_bg_entry,
                    )
                return cleaned, vis_w_pt, vis_h_pt
            finally:
                img.close()

        if p_idx != 0:
            raise IndexError(f"Imagem unica nao possui pagina {p_idx}.")
        assert self.base_img is not None
        img_cache_key = (
            ("img_dpi", *self._source_sig, p_idx, dpi_eff, adj_key)
            if self._source_sig is not None
            else None
        )
        if img_cache_key is not None:
            cached = _PDF_PAGE_CACHE.get(
                img_cache_key,
                lambda entry: (entry[0].copy(), entry[1], entry[2]),
            )
            if cached is not None:
                return cached
        if has_adj and adj_norm is not None:
            from handwrite.artbook import aplicar_ajustes_imagem_pagina

            adj_img = aplicar_ajustes_imagem_pagina(
                self.base_img, adj_norm, aplicar_geometria=True
            )
            rot = int(adj_norm["rotation_deg"]) % 360
            base_w_pt = self._h_pt if rot in (90, 270) else self._w_pt
            base_h_pt = self._w_pt if rot in (90, 270) else self._h_pt
            base_w_300 = self._h_300 if rot in (90, 270) else self._w_300
            base_h_300 = self._w_300 if rot in (90, 270) else self._h_300
            fw = max(1e-4, 1.0 - float(adj_norm["crop_left"]) - float(adj_norm["crop_right"]))
            fh = max(1e-4, 1.0 - float(adj_norm["crop_top"]) - float(adj_norm["crop_bottom"]))
            w_pt = base_w_pt * fw
            h_pt = base_h_pt * fh
            scale = dpi_eff / float(DOCUMENT_EXPORT_DPI)
            target_w, target_h = _limitar_dimensao_canonica(
                max(1, int(round(base_w_300 * fw * scale))),
                max(1, int(round(base_h_300 * fh * scale))),
            )
            if adj_img.size != (target_w, target_h):
                out_img = adj_img.resize(
                    (target_w, target_h), resample=Image.Resampling.LANCZOS
                )
                adj_img.close()
            else:
                out_img = adj_img
            if img_cache_key is not None:
                _PDF_PAGE_CACHE.put(
                    img_cache_key,
                    (out_img.copy(), w_pt, h_pt),
                    _pil_image_bytes(out_img),
                    _close_custom_bg_entry,
                )
            return out_img, w_pt, h_pt

        if dpi_eff == DOCUMENT_EXPORT_DPI:
            target_w, target_h = self._w_300, self._h_300
        else:
            scale = dpi_eff / float(DOCUMENT_EXPORT_DPI)
            target_w, target_h = _limitar_dimensao_canonica(
                max(1, int(round(self._w_300 * scale))),
                max(1, int(round(self._h_300 * scale))),
            )
        if self.base_img.size != (target_w, target_h):
            out_img = self.base_img.resize(
                (target_w, target_h), resample=Image.Resampling.LANCZOS
            )
        else:
            out_img = self.base_img.copy()
            out_img.load()
        if img_cache_key is not None:
            _PDF_PAGE_CACHE.put(
                img_cache_key,
                (out_img.copy(), self._w_pt, self._h_pt),
                _pil_image_bytes(out_img),
                _close_custom_bg_entry,
            )
        return out_img, self._w_pt, self._h_pt

    def rasterizar_ajustado(
        self,
        page_index: int,
        target_w_px: int,
        target_h_px: int,
        fit_mode: str = "contain",
        *,
        adjustment: dict[str, Any] | None = None,
    ) -> Image.Image:
        p_idx = int(page_index)
        if isinstance(page_index, bool) or p_idx < 0:
            raise ValueError("page_index deve ser um inteiro >= 0.")
        adj_norm = None
        has_adj = False
        if adjustment is not None:
            from handwrite.artbook import ajuste_ativo, normalizar_ajuste_pagina

            adj_norm = normalizar_ajuste_pagina(adjustment)
            has_adj = ajuste_ativo(adj_norm)
        tw, th = _limitar_alvo_raster(target_w_px, target_h_px)
        eff_fit = str(
            (adj_norm["fit_mode"] if (has_adj and adj_norm is not None) else None)
            or fit_mode
        )
        adj_key = _adjustment_cache_key(adj_norm) if (has_adj and adj_norm is not None) else None

        if self.is_pdf:
            assert self.pdf_doc is not None
            n_pages = len(self.pdf_doc)
            if p_idx >= n_pages:
                raise IndexError(
                    f"Pagina {p_idx} fora do intervalo (total: {n_pages})."
                )
            fit_cache_key = (
                ("pdf_fit", *self._source_sig, p_idx, tw, th, eff_fit, adj_key)
                if self._source_sig is not None
                else None
            )
            if fit_cache_key is not None:
                cached = _PDF_PAGE_CACHE.get(
                    fit_cache_key,
                    lambda entry: entry[0].copy(),
                )
                if cached is not None:
                    return cached
            if not has_adj or adj_norm is None:
                page = self.pdf_doc[p_idx]
                try:
                    out_pdf = _rasterizar_pagina_pdf_exata(
                        page, target_w_px, target_h_px, fit_mode=fit_mode
                    )
                finally:
                    page.close()
                if fit_cache_key is not None:
                    _PDF_PAGE_CACHE.put(
                        fit_cache_key,
                        (out_pdf.copy(),),
                        _pil_image_bytes(out_pdf),
                        _close_custom_bg_entry,
                    )
                return out_pdf
            from handwrite.artbook import aplicar_ajustes_imagem_pagina

            rot = int(adj_norm["rotation_deg"]) % 360
            crop_vis = (
                float(adj_norm["crop_left"]),
                float(adj_norm["crop_top"]),
                float(adj_norm["crop_right"]),
                float(adj_norm["crop_bottom"]),
            )
            page = self.pdf_doc[p_idx]
            try:
                img = _rasterizar_pagina_pdf_exata(
                    page,
                    target_w_px,
                    target_h_px,
                    fit_mode=eff_fit,
                    rotation_deg=rot,
                    crop_visual=crop_vis,
                )
            finally:
                page.close()
            try:
                out_pdf_adj = aplicar_ajustes_imagem_pagina(
                    img, adj_norm, aplicar_geometria=False
                )
                if fit_cache_key is not None:
                    _PDF_PAGE_CACHE.put(
                        fit_cache_key,
                        (out_pdf_adj.copy(),),
                        _pil_image_bytes(out_pdf_adj),
                        _close_custom_bg_entry,
                    )
                return out_pdf_adj
            finally:
                img.close()

        if p_idx != 0:
            raise IndexError(f"Imagem unica nao possui pagina {p_idx}.")
        assert self.base_img is not None
        img_fit_key = (
            ("img_fit", *self._source_sig, p_idx, tw, th, eff_fit, adj_key)
            if self._source_sig is not None
            else None
        )
        if img_fit_key is not None:
            cached = _PDF_PAGE_CACHE.get(
                img_fit_key,
                lambda entry: entry[0].copy(),
            )
            if cached is not None:
                return cached
        if has_adj and adj_norm is not None:
            from handwrite.artbook import aplicar_ajustes_imagem_pagina

            adj_img = aplicar_ajustes_imagem_pagina(
                self.base_img, adj_norm, aplicar_geometria=True
            )
            try:
                out_img_adj = ajustar_imagem_para_pagina(adj_img, tw, th, fit_mode=eff_fit)
            finally:
                adj_img.close()
            if img_fit_key is not None:
                _PDF_PAGE_CACHE.put(
                    img_fit_key,
                    (out_img_adj.copy(),),
                    _pil_image_bytes(out_img_adj),
                    _close_custom_bg_entry,
                )
            return out_img_adj
        out_img = ajustar_imagem_para_pagina(self.base_img, tw, th, fit_mode=fit_mode)
        if img_fit_key is not None:
            _PDF_PAGE_CACHE.put(
                img_fit_key,
                (out_img.copy(),),
                _pil_image_bytes(out_img),
                _close_custom_bg_entry,
            )
        return out_img

    def amostrar_cor_borda(self, page_index: int) -> tuple[int, int, int]:
        if not self.is_pdf:
            assert self.base_img is not None
            return _amostrar_cor_borda_papel(self.base_img)
        assert self.pdf_doc is not None
        page = self.pdf_doc[int(page_index)]
        try:
            w_pt, h_pt = _pdfium_page_size(page)
            scale = min(1.0, 240.0 / max(w_pt, h_pt))
            thumb = _render_pdfium_page_rgb(page, scale)
            try:
                return _amostrar_cor_borda_papel(thumb)
            finally:
                thumb.close()
        finally:
            page.close()


@contextlib.contextmanager
def abrir_documento_completo(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Iterator[DocumentoAberto]:
    """Abre um PDF ou imagem uma unica vez expondo acesso vetorial e raster em 1 passo."""
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )

    source_sig = _file_cache_sig(caminho)
    if is_pdf:
        with pdfium_lock():
            doc = _abrir_pdfium_doc(
                str(caminho) if caminho is not None else (raw_bytes or b""), safe_name
            )
            try:
                doc_info = _inspecionar_pdf_doc(doc, safe_name)
                yield DocumentoAberto(
                    info=doc_info,
                    is_pdf=True,
                    safe_name=safe_name,
                    pdf_doc=doc,
                    source_sig=source_sig,
                )
            finally:
                doc.close()
        return

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    try:
        base_img, dpi_meta = _abrir_imagem_rgb_plana_com_dpi(src_img)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Arquivo de imagem invalido: {exc}") from exc

    try:
        orig_w, orig_h = base_img.size
        w_300, h_300, w_pt, h_pt = _calcular_dimensoes_imagem_canonicas(
            orig_w, orig_h, dpi_meta
        )
        doc_info = {
            "is_pdf": False,
            "name": safe_name,
            "page_count": 1,
            "has_mixed_sizes": False,
            "pages": [
                {
                    "page": 0,
                    "width_pt": w_pt,
                    "height_pt": h_pt,
                    "width_mm": round(pt_to_mm(w_pt), 2),
                    "height_mm": round(pt_to_mm(h_pt), 2),
                    "width_px_300": w_300,
                    "height_px_300": h_300,
                }
            ],
        }
        yield DocumentoAberto(
            info=doc_info,
            is_pdf=False,
            safe_name=safe_name,
            base_img=base_img,
            w_300=w_300,
            h_300=h_300,
            w_pt=w_pt,
            h_pt=h_pt,
            source_sig=source_sig,
        )
    finally:
        base_img.close()


@contextlib.contextmanager
def abrir_documento_raster(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Iterator[tuple[dict[str, Any], Callable[[int, int], tuple[Image.Image, float, float]]]]:
    """Abre um PDF ou imagem uma unica vez e fornece (doc_info, rasterizar_fn(page_index, dpi))."""
    with abrir_documento_completo(
        origem, filename=filename, max_bytes=max_bytes
    ) as handle:
        yield handle.info, handle.rasterizar


def inspecionar_documento_paginas(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> dict[str, Any]:
    """Retorna metadados de paginas e dimensoes reais de um PDF multipagina ou imagem."""
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )

    if is_pdf:
        with pdfium_lock():
            doc = _abrir_pdfium_doc(
                str(caminho) if caminho is not None else (raw_bytes or b""), safe_name
            )
            try:
                return _inspecionar_pdf_doc(doc, safe_name)
            finally:
                doc.close()

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    try:
        img, dpi_meta = _abrir_imagem_rgb_plana_com_dpi(src_img)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Arquivo de imagem invalido: {exc}") from exc

    try:
        w_300, h_300, w_pt, h_pt = _calcular_dimensoes_imagem_canonicas(
            img.width, img.height, dpi_meta
        )
    finally:
        img.close()

    return {
        "is_pdf": False,
        "name": safe_name,
        "page_count": 1,
        "has_mixed_sizes": False,
        "pages": [
            {
                "page": 0,
                "width_pt": float(w_pt),
                "height_pt": float(h_pt),
                "width_mm": round(pt_to_mm(w_pt), 2),
                "height_mm": round(pt_to_mm(h_pt), 2),
                "width_px_300": w_300,
                "height_px_300": h_300,
            }
        ],
    }


def rasterizar_pagina_documento(
    origem: str | Path | bytes,
    page_index: int = 0,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> tuple[Image.Image, float, float]:
    """Rasteriza uma pagina especifica de PDF ou imagem unica em RGB na resolucao desejada."""
    p_idx, target_dpi = _validar_params_raster(page_index, dpi)
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )
    source_sig = _file_cache_sig(caminho)

    if is_pdf:
        with pdfium_lock():
            doc = _abrir_pdfium_doc(
                str(caminho) if caminho is not None else (raw_bytes or b""), safe_name
            )
            try:
                return _rasterizar_pagina_pdf_doc(
                    doc,
                    p_idx,
                    target_dpi,
                    safe_name,
                    cache_source=source_sig,
                )
            finally:
                doc.close()

    if p_idx != 0:
        raise IndexError(f"Imagem unica nao possui pagina {p_idx}.")

    img_cache_key = (
        ("img_dpi", *source_sig, p_idx, target_dpi, None)
        if source_sig is not None
        else None
    )
    if img_cache_key is not None:
        cached = _PDF_PAGE_CACHE.get(
            img_cache_key,
            lambda entry: (entry[0].copy(), entry[1], entry[2]),
        )
        if cached is not None:
            return cached

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    img, dpi_meta = _abrir_imagem_rgb_plana_com_dpi(src_img)
    orig_w, orig_h = img.size
    w_300, h_300, w_pt, h_pt = _calcular_dimensoes_imagem_canonicas(
        orig_w, orig_h, dpi_meta
    )

    if target_dpi == DOCUMENT_EXPORT_DPI:
        target_w, target_h = w_300, h_300
    else:
        scale = target_dpi / float(DOCUMENT_EXPORT_DPI)
        target_w = max(1, int(round(w_300 * scale)))
        target_h = max(1, int(round(h_300 * scale)))
        target_w, target_h = _limitar_dimensao_canonica(target_w, target_h)

    if img.size != (target_w, target_h):
        resized = img.resize((target_w, target_h), resample=Image.Resampling.LANCZOS)
        img.close()
        img = resized
    if img_cache_key is not None:
        _PDF_PAGE_CACHE.put(
            img_cache_key,
            (img.copy(), float(w_pt), float(h_pt)),
            _pil_image_bytes(img),
            _close_custom_bg_entry,
        )
    return img, float(w_pt), float(h_pt)


def detectar_pautas_regiao(
    recorte_rgb: Image.Image,
    *,
    line_height_fallback: float,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> list[float]:
    """Detecta linhas horizontais impressas dentro de um recorte de regiao.

    Retorna lista ordenada de coordenadas Y (em pixels locais do recorte)
    ou [] quando a regiao for em branco/nao pautada.
    """
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    min_rw = max(12, int(round(30.0 * dpi_scale)))
    min_rh = max(10, int(round(24.0 * dpi_scale)))
    rw, rh = recorte_rgb.size
    if rw < min_rw or rh < min_rh:
        return []

    lh_fb = max(12.0 * dpi_scale, float(line_height_fallback))
    if recorte_rgb.mode == "RGB":
        arr_rgb = np.asarray(recorte_rgb, dtype=np.uint8)
    else:
        rgb_conv = recorte_rgb.convert("RGB")
        try:
            arr_rgb = np.array(rgb_conv, dtype=np.uint8, copy=True)
        finally:
            rgb_conv.close()
    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)

    blur_min = max(5, int(round(9.0 * dpi_scale)) | 1)
    blur_max = max(blur_min, int(round(31.0 * dpi_scale)) | 1)
    k_blur_h = max(blur_min, min(blur_max, (rh // 3) | 1)) | 1
    bg = cv2.GaussianBlur(gray, (1, k_blur_h), 0)
    diff = np.clip(bg.astype(np.float32) - gray.astype(np.float32), 0.0, 255.0)

    cx0 = int(round(rw * 0.08))
    cx1 = max(cx0 + 1, int(round(rw * 0.92)))
    diff_central = diff[:, cx0:cx1]
    p75 = float(np.percentile(diff_central, 75))
    thr_px = max(6.0, p75 * 3.0 + 3.0)

    mask_full = (diff >= thr_px).astype(np.uint8)
    k_close_w = max(3, int(round(7.0 * dpi_scale)) | 1)
    k_open_min = max(6, int(round(15.0 * dpi_scale)))
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (k_close_w, 1))
    k_open = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(k_open_min, int(round(rw * 0.18))), 1)
    )
    horiz_lines = cv2.morphologyEx(
        cv2.morphologyEx(mask_full, cv2.MORPH_CLOSE, k_close),
        cv2.MORPH_OPEN,
        k_open,
    )

    central_w = max(1.0, float(cx1 - cx0))
    row_cov = horiz_lines[:, cx0:cx1].sum(axis=1) / central_w
    ys = np.where(row_cov >= 0.55)[0]
    if len(ys) == 0:
        return []

    max_band_h = max(max(5, int(round(12.0 * dpi_scale))), int(round(rh * 0.08)))
    y_min_valid = max(6.0 * dpi_scale, lh_fb * 0.20)
    y_max_valid = float(rh) - max(1.0, 2.0 * dpi_scale)

    raw_centroids: list[float] = []
    split_gap = max(1, int(round(3.0 * dpi_scale)))
    splits = np.where(np.diff(ys) > split_gap)[0] + 1
    for grupo in np.split(ys, splits):
        if int(grupo[-1] - grupo[0] + 1) > max_band_h:
            continue
        y_idx = grupo.astype(np.float32)
        pesos = diff_central[grupo, :].mean(axis=1)
        soma_p = float(pesos.sum())
        cy = float((y_idx * pesos).sum() / soma_p) if soma_p > 0 else float(y_idx.mean())
        if y_min_valid <= cy <= y_max_valid:
            raw_centroids.append(cy)

    if not raw_centroids:
        return []
    if len(raw_centroids) == 1:
        return raw_centroids

    min_step = max(12.0 * dpi_scale, lh_fb * 0.35)
    if len(raw_centroids) == 2:
        gap = raw_centroids[1] - raw_centroids[0]
        if min_step <= gap <= lh_fb * 3.5:
            return raw_centroids
        return []

    diffs = np.diff(raw_centroids)
    step_med = float(np.median(diffs))
    if step_med < min_step:
        return []

    runs: list[list[float]] = [[raw_centroids[0]]]
    for y_cur in raw_centroids[1:]:
        if abs((y_cur - runs[-1][-1]) - step_med) <= 0.30 * step_med:
            runs[-1].append(y_cur)
        else:
            runs.append([y_cur])

    best_lines: list[float] = []
    for run in runs:
        if len(run) >= 2:
            best_lines.extend(run)
    return best_lines


def _salvar_pdf_atomico(doc: Any, destino_pdf: Path) -> Path:
    destino_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino_pdf.with_suffix(f"{destino_pdf.suffix}.tmp")
    try:
        with tmp_path.open("wb") as stream:
            doc.write(stream)
        tmp_path.replace(destino_pdf)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    return destino_pdf


def montar_pdf_de_arquivos(
    origens: list[str | Path],
    destino_pdf: str | Path,
    *,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Path:
    """Combina PDFs e/ou imagens em um unico PDF preservando dimensoes fisicas reais."""
    import io
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    from pypdf import PdfReader, PdfWriter

    if not origens:
        raise ValueError("Informe ao menos um arquivo para montar o PDF.")
    destino = Path(destino_pdf)
    out_doc = PdfWriter()
    total_pages = 0
    with contextlib.ExitStack() as stack:
        for origem in origens:
            is_pdf, caminho, _, safe_name = _validar_documento_origem(
                origem, max_bytes=max_bytes
            )
            assert caminho is not None
            if is_pdf:
                try:
                    src_stream = stack.enter_context(caminho.open("rb"))
                    src_doc, src_pages = _ler_paginas_pdf(src_stream, safe_name)
                except Exception as exc:
                    if isinstance(exc, ValueError):
                        raise
                    raise ValueError(f"Arquivo PDF invalido: {exc}") from exc
                try:
                    n_pages = len(src_pages)
                    if n_pages == 0:
                        raise ValueError(
                            f"O arquivo PDF '{safe_name}' nao possui paginas."
                        )
                    if total_pages + n_pages > DOCUMENT_MAX_PAGES:
                        raise ValueError(
                            f"O documento excede o limite de {DOCUMENT_MAX_PAGES} paginas."
                        )
                    for page in src_pages:
                        out_doc.add_page(page)
                    total_pages += n_pages
                except ValueError:
                    raise
                except Exception as exc:
                    raise ValueError(f"Arquivo PDF invalido: {exc}") from exc
            else:
                if total_pages + 1 > DOCUMENT_MAX_PAGES:
                    raise ValueError(
                        f"O documento excede o limite de {DOCUMENT_MAX_PAGES} paginas."
                    )
                img, dpi_meta = _abrir_imagem_rgb_plana_com_dpi(caminho)
                try:
                    _, _, w_pt, h_pt = _calcular_dimensoes_imagem_canonicas(
                        img.width, img.height, dpi_meta
                    )
                    page_buf = io.BytesIO()
                    page_canvas = canvas.Canvas(
                        page_buf, pagesize=(w_pt, h_pt), pageCompression=1
                    )
                    page_canvas.drawImage(
                        ImageReader(img),
                        0,
                        0,
                        width=w_pt,
                        height=h_pt,
                        preserveAspectRatio=False,
                        mask="auto",
                    )
                    page_canvas.showPage()
                    page_canvas.save()
                    page_buf.seek(0)
                    stack.callback(page_buf.close)
                    page_doc = PdfReader(page_buf, strict=False)
                    out_doc.add_page(page_doc.pages[0])
                finally:
                    img.close()
                total_pages += 1

        if total_pages == 0:
            raise ValueError("Nenhuma pagina valida foi adicionada ao PDF.")
        return _salvar_pdf_atomico(out_doc, destino)


def anexar_arquivos_ao_pdf(
    base_origem: str | Path,
    novos_arquivos: list[str | Path],
    destino_pdf: str | Path,
    *,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Path:
    """Anexa novos PDFs/imagens ao final do documento base e salva em destino_pdf."""
    if not novos_arquivos:
        raise ValueError("Informe ao menos um arquivo para anexar.")
    return montar_pdf_de_arquivos(
        [base_origem, *novos_arquivos], destino_pdf, max_bytes=max_bytes
    )


def reordenar_pagina_pdf(
    origem_pdf: str | Path,
    from_index: int,
    to_index: int,
    destino_pdf: str | Path,
    *,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Path:
    """Move a pagina de from_index para to_index e salva o PDF resultante."""
    from pypdf import PdfWriter

    is_pdf, caminho, _, safe_name = _validar_documento_origem(
        origem_pdf, max_bytes=max_bytes
    )
    assert caminho is not None
    if isinstance(from_index, bool) or isinstance(to_index, bool):
        raise ValueError("Indices de pagina devem ser inteiros.")
    f_idx = int(from_index)
    t_idx = int(to_index)

    destino = Path(destino_pdf)
    if not is_pdf:
        if f_idx != 0 or t_idx != 0:
            raise IndexError("Imagem unica possui apenas a pagina 0.")
        return montar_pdf_de_arquivos([caminho], destino, max_bytes=max_bytes)

    try:
        src_stream = caminho.open("rb")
    except Exception as exc:
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc
    with src_stream:
        doc, pages = _ler_paginas_pdf(src_stream, safe_name)
        n_pages = len(pages)
        if not (0 <= f_idx < n_pages) or not (0 <= t_idx < n_pages):
            raise IndexError(
                f"Indices de pagina invalidos ({f_idx} -> {t_idx}) para total {n_pages}."
            )
        order = list(range(n_pages))
        item = order.pop(f_idx)
        order.insert(t_idx, item)
        writer = PdfWriter()
        for idx in order:
            writer.add_page(pages[idx])
        return _salvar_pdf_atomico(writer, destino)


def remover_pagina_pdf(
    origem_pdf: str | Path,
    page_index: int,
    destino_pdf: str | Path,
    *,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Path:
    """Remove uma pagina do PDF (exigindo ao menos 2 paginas) e salva o resultado."""
    from pypdf import PdfWriter

    is_pdf, caminho, _, safe_name = _validar_documento_origem(
        origem_pdf, max_bytes=max_bytes
    )
    assert caminho is not None
    if isinstance(page_index, bool):
        raise ValueError("Indice de pagina deve ser um inteiro.")
    p_idx = int(page_index)
    if not is_pdf:
        raise ValueError("Nao e possivel remover a unica pagina do documento.")

    destino = Path(destino_pdf)
    try:
        src_stream = caminho.open("rb")
    except Exception as exc:
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc
    with src_stream:
        doc, pages = _ler_paginas_pdf(src_stream, safe_name)
        n_pages = len(pages)
        if n_pages < 2:
            raise ValueError("Nao e possivel remover a unica pagina do documento.")
        if not (0 <= p_idx < n_pages):
            raise IndexError(
                f"Indice de pagina invalido ({p_idx}) para total {n_pages}."
            )
        writer = PdfWriter()
        for idx, page in enumerate(pages):
            if idx != p_idx:
                writer.add_page(page)
        return _salvar_pdf_atomico(writer, destino)
