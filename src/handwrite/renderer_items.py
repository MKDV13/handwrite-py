"""Preparacao de glifos e itens de renderizacao."""

from __future__ import annotations

import contextlib
import math
import random
import warnings
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from PIL import Image

from handwrite.latex import (
    AlignedToken,
    BoxedToken,
    CasesToken,
    FractionToken,
    MatrixToken,
    RenderItem,
    RenderToken,
    SqrtToken,
    TallOpToken,
)

_CONTOUR_BINS = 16
_CONTOUR_Y_TOP_REL = -0.72
_CONTOUR_Y_BOT_REL = 0.28
_CONTOUR_ALPHA_THRESHOLD = 32
_STROKE_SAMPLE_CHARS = "aeiounrstdclmpbghvfoAEIOUNRST0123456789"


def _computar_perfil_contorno_glifo(
    alpha_u8: np.ndarray,
    baseline_offset: float,
    cell_height_px: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Computa perfil de contorno lateral normalizado em K=16 bins verticais."""
    left = np.full(_CONTOUR_BINS, np.inf, dtype=np.float32)
    right = np.full(_CONTOUR_BINS, np.inf, dtype=np.float32)
    if alpha_u8.ndim != 2:
        left.flags.writeable = False
        right.flags.writeable = False
        return left, right
    h, w = int(alpha_u8.shape[0]), int(alpha_u8.shape[1])
    if h <= 0 or w <= 0:
        left.flags.writeable = False
        right.flags.writeable = False
        return left, right
    ch_h = max(16.0, float(cell_height_px))
    y_rel = (np.arange(h, dtype=np.float32) - np.float32(baseline_offset)) / np.float32(ch_h)
    bin_idx = np.clip(
        np.floor((y_rel - np.float32(_CONTOUR_Y_TOP_REL)) * np.float32(_CONTOUR_BINS)).astype(np.int32),
        0,
        _CONTOUR_BINS - 1,
    )
    mask = alpha_u8 > _CONTOUR_ALPHA_THRESHOLD
    row_has_ink = np.any(mask, axis=1)
    if np.any(row_has_ink):
        ink_rows = np.flatnonzero(row_has_ink)
        sub = mask[ink_rows]
        first_x = np.argmax(sub, axis=1)
        last_x = (w - 1) - np.argmax(sub[:, ::-1], axis=1)
        row_bins = bin_idx[ink_rows]
        np.minimum.at(left, row_bins, first_x.astype(np.float32) / np.float32(ch_h))
        np.minimum.at(right, row_bins, (w - 1 - last_x).astype(np.float32) / np.float32(ch_h))
    left.flags.writeable = False
    right.flags.writeable = False
    return left, right


def _obter_contorno_glifo(
    item: dict[str, Any],
    alpha_src: Image.Image | np.ndarray,
    cell_height_px: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Recupera perfil de contorno K=16 cacheado ou calcula com fallback seguro."""
    left = getattr(alpha_src, "_handwrite_contour_left", None)
    right = getattr(alpha_src, "_handwrite_contour_right", None)
    if (
        isinstance(left, np.ndarray)
        and isinstance(right, np.ndarray)
        and left.shape == (_CONTOUR_BINS,)
        and right.shape == (_CONTOUR_BINS,)
    ):
        return left, right
    alpha_u8 = _obter_alpha_u8(alpha_src)
    h = int(alpha_u8.shape[0]) if alpha_u8.ndim == 2 else 0
    bo = float(item.get("baseline_offset", 0.78 * h))
    return _computar_perfil_contorno_glifo(alpha_u8, bo, cell_height_px)


_HOMOG_COORD_MAX = 256
_HOMOG_COORD_GRID_F32: np.ndarray | None = None


def _obter_homog_grid_f32() -> np.ndarray:
    global _HOMOG_COORD_GRID_F32
    if _HOMOG_COORD_GRID_F32 is None:
        yy, xx = np.mgrid[0:_HOMOG_COORD_MAX, 0:_HOMOG_COORD_MAX].astype(np.float32)
        grid = np.stack([xx, yy, np.ones_like(xx)], axis=2)
        grid.flags.writeable = False
        _HOMOG_COORD_GRID_F32 = grid
    return _HOMOG_COORD_GRID_F32


def _calcular_kerning_contorno(
    right_a: np.ndarray,
    left_b: np.ndarray,
    width_a_px: float,
    width_b_px: float,
    cell_h_scaled: float,
    base_tracking_px: float,
) -> float:
    """Calcula ajuste horizontal (<= 0) entre dois glifos pelos contornos K=16."""
    if width_a_px <= 0.0 or width_b_px <= 0.0 or cell_h_scaled <= 0.0:
        return 0.0
    min_same_rel = float((right_a + left_b).min())
    if not math.isfinite(min_same_rel):
        return 0.0
    min_same = min_same_rel * cell_h_scaled
    min_adj1 = float((right_a[:-1] + left_b[1:]).min())
    min_adj2 = float((right_a[1:] + left_b[:-1]).min())
    min_adj_rel = min_adj1 if min_adj1 < min_adj2 else min_adj2
    min_adj = min_adj_rel * cell_h_scaled
    bin_h = cell_h_scaled / float(_CONTOUR_BINS)
    min_w = width_a_px if width_a_px < width_b_px else width_b_px
    target_same = 0.11 * min_w
    if target_same < 0.5:
        target_same = 0.5
    eff_min = min(min_same, min_adj + 0.65 * bin_h) if math.isfinite(min_adj) else min_same
    excess = eff_min - target_same
    if excess <= 0.0:
        return 0.0
    max_pull = min(0.28 * min_w, 0.26 * width_a_px)
    bt = float(base_tracking_px) if base_tracking_px > 0.0 else 0.0
    safe_min_gap = 0.55 * bt
    if safe_min_gap < 0.5:
        safe_min_gap = 0.5
    max_safe_pull = (min_same + bt) - safe_min_gap
    if max_safe_pull <= 0.0:
        return 0.0
    pull = excess * 0.72
    if pull > max_pull:
        pull = max_pull
    if pull > max_safe_pull:
        pull = max_safe_pull
    return -pull


def _calcular_stroke_width_perfil(
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> float | None:
    """Estima espessura mediana de traco (px) via distanceTransform no perfil."""
    chaves_pref = [ch for ch in _STROKE_SAMPLE_CHARS if ch in cache]
    chaves_extra = [ch for ch in cache if ch not in _STROKE_SAMPLE_CHARS]
    candidatos = (chaves_pref + chaves_extra)[:48]
    amostras: list[float] = []
    for ch in candidatos:
        lista = cache.get(ch)
        if not lista:
            continue
        item, alpha_img = lista[0]
        if item.get("alinhamento") == "centro":
            continue
        alpha_u8 = _obter_alpha_u8(alpha_img)
        if alpha_u8.ndim != 2:
            continue
        ink = (alpha_u8 > 64).astype(np.uint8)
        n_ink = int(np.count_nonzero(ink))
        if n_ink < 8 or n_ink >= int(ink.size):
            continue
        dt = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
        vals = dt[ink > 0]
        if vals.size:
            med = float(np.median(vals.astype(np.float64, copy=False)))
            if math.isfinite(med) and med > 0.0:
                amostras.append(2.0 * med)
    if not amostras:
        return None
    return float(np.median(amostras))


def _gerar_tile_porosidade(rng: random.Random, size: int = 128) -> np.ndarray:
    """Gera tile deterministico de porosidade/fibra de tinta (uint8 read-only)."""
    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
    coarse = np_rng.standard_normal(size=(32, 32)).astype(np.float32)
    medium = np_rng.standard_normal(size=(64, 64)).astype(np.float32)
    up_c = cv2.resize(coarse, (size, size), interpolation=cv2.INTER_LINEAR)
    up_m = cv2.resize(medium, (size, size), interpolation=cv2.INTER_LINEAR)
    combined = 0.60 * up_c + 0.40 * up_m
    lo = float(np.percentile(combined, 25))
    hi = float(np.percentile(combined, 98))
    span = max(1e-5, hi - lo)
    norm = np.clip((combined - lo) / span, 0.0, 1.0)
    tile = np.clip(np.rint(norm * 255.0), 0, 255).astype(np.uint8)
    tile.flags.writeable = False
    return tile


def _obter_tile_porosidade_mult(
    tile_u8: np.ndarray,
    depth_val: int,
    mult_cache: dict[int, np.ndarray] | None = None,
) -> np.ndarray:
    if mult_cache is not None:
        cached = mult_cache.get(depth_val)
        if cached is not None:
            return cached
    mult = (
        np.uint16(255) - ((tile_u8.astype(np.uint16) * np.uint16(depth_val)) >> np.uint16(8))
    ).astype(np.uint8)
    mult.flags.writeable = False
    if mult_cache is not None:
        mult_cache[depth_val] = mult
    return mult


def _aplicar_porosidade_alpha_u8(
    alpha_u8: np.ndarray,
    intensidade: float,
    rng: random.Random,
    tile_u8: np.ndarray,
    *,
    mult_cache: dict[int, np.ndarray] | None = None,
) -> np.ndarray:
    """Aplica micro-porosidade deterministica suave ao alfa de um glifo."""
    if intensidade <= 0.0 or alpha_u8.size == 0 or alpha_u8.ndim != 2:
        return alpha_u8
    h, w = int(alpha_u8.shape[0]), int(alpha_u8.shape[1])
    min_dim = h if h < w else w
    if min_dim <= 6:
        return alpha_u8
    size_guard = (min_dim - 6.0) / 10.0
    if size_guard > 1.0:
        size_guard = 1.0
    depth_val = min(40, int(round(36.0 * intensidade * size_guard)))
    if depth_val <= 0:
        return alpha_u8
    mult_tile = _obter_tile_porosidade_mult(tile_u8, depth_val, mult_cache)
    th, tw = int(mult_tile.shape[0]), int(mult_tile.shape[1])
    if h <= th and w <= tw:
        oy = rng.randrange(th - h + 1)
        ox = rng.randrange(tw - w + 1)
        mult_slice = mult_tile[oy : oy + h, ox : ox + w]
    else:
        oy = rng.randrange(th)
        ox = rng.randrange(tw)
        rows = (np.arange(h) + oy) % th
        cols = (np.arange(w) + ox) % tw
        mult_slice = mult_tile[np.ix_(rows, cols)]
    return cv2.multiply(alpha_u8, mult_slice, scale=1.0 / 255.0)


def _gerar_grade_elastica_3x3(
    src_w: int,
    src_h: int,
    intensidade: float,
    rng: random.Random,
) -> np.ndarray:
    """Gera grade de controle 3x3 (dx, dy) de media zero para deformacao elastica."""
    amp_x = max(0.9, min(4.5, float(src_w) * 0.052)) * intensidade
    amp_y = max(0.9, min(4.5, float(src_h) * 0.046)) * intensidade
    u = rng.uniform
    dxs = [u(-amp_x, amp_x) for _ in range(9)]
    dys = [u(-amp_y, amp_y) for _ in range(9)]
    mx = sum(dxs) / 9.0
    my = sum(dys) / 9.0
    grid = np.empty((3, 3, 2), dtype=np.float32)
    idx = 0
    for r in range(3):
        for c in range(3):
            grid[r, c, 0] = dxs[idx] - mx
            grid[r, c, 1] = dys[idx] - my
            idx += 1
    return grid


def _proxima_grade_elastica_ctx(
    ctx: RenderItemContext,
    src_w: int,
    src_h: int,
    intensidade: float,
) -> tuple[np.ndarray, tuple[float, float]]:
    """Retorna (grade 3x3, (max_dx, max_dy)) deterministica a partir de lote vetorizado."""
    if ctx._elastic_np_rng is None:
        ctx._elastic_np_rng = np.random.default_rng(ctx.rng.randrange(0, 2**32))
    if (
        ctx._elastic_batch is None
        or ctx._elastic_batch_max is None
        or ctx._elastic_batch_idx >= len(ctx._elastic_batch)
    ):
        batch = ctx._elastic_np_rng.uniform(-1.0, 1.0, size=(256, 3, 3, 2)).astype(
            np.float32
        )
        batch -= batch.mean(axis=(1, 2), keepdims=True)
        batch_max = np.abs(batch).max(axis=(1, 2))
        ctx._elastic_batch = batch
        ctx._elastic_batch_max = batch_max
        ctx._elastic_batch_idx = 0
    idx = ctx._elastic_batch_idx
    unit_grid = ctx._elastic_batch[idx]
    unit_max = ctx._elastic_batch_max[idx]
    ctx._elastic_batch_idx = idx + 1
    amp_x = max(0.9, min(4.5, float(src_w) * 0.052)) * intensidade
    amp_y = max(0.9, min(4.5, float(src_h) * 0.046)) * intensidade
    scratch = ctx._elastic_scratch
    np.multiply(unit_grid[:, :, 0], np.float32(amp_x), out=scratch[:, :, 0])
    np.multiply(unit_grid[:, :, 1], np.float32(amp_y), out=scratch[:, :, 1])
    return scratch, (float(unit_max[0]) * amp_x, float(unit_max[1]) * amp_y)


class _GlyphAlphaOp:
    """Representa um glifo tingido apenas pelo canal alfa uint8 e cor RGB."""

    __slots__ = ("alpha", "rgb", "width", "height", "contour_left", "contour_right", "scaled_w")

    def __init__(
        self,
        alpha: np.ndarray,
        rgb: tuple[int, int, int],
        *,
        contour_left: np.ndarray | None = None,
        contour_right: np.ndarray | None = None,
        scaled_w: float = 0.0,
    ) -> None:
        self.alpha = alpha
        self.rgb = rgb
        self.height = int(alpha.shape[0])
        self.width = int(alpha.shape[1])
        self.contour_left = contour_left
        self.contour_right = contour_right
        self.scaled_w = float(scaled_w)

    def close(self) -> None:
        pass


def _obter_alpha_u8(alpha_src: Image.Image | np.ndarray) -> np.ndarray:
    """Extrai canal alfa uint8 contiguo, reusando cache read-only quando disponivel."""
    if isinstance(alpha_src, np.ndarray):
        if (
            alpha_src.dtype == np.uint8
            and alpha_src.ndim == 2
            and alpha_src.flags["C_CONTIGUOUS"]
        ):
            return alpha_src
        return np.ascontiguousarray(alpha_src, dtype=np.uint8)
    cached = getattr(alpha_src, "_handwrite_alpha_u8", None)
    if (
        isinstance(cached, np.ndarray)
        and cached.dtype == np.uint8
        and cached.ndim == 2
        and cached.flags["C_CONTIGUOUS"]
    ):
        return cached
    return np.ascontiguousarray(np.asarray(alpha_src, dtype=np.uint8))


def _warp_glifo_alpha_u8(
    alpha_orig_u8: np.ndarray,
    scale_x: float,
    scale_y: float,
    baseline_offset_orig: float,
    angle_deg: float,
    shear: float = 0.0,
    lut_u8: np.ndarray | None = None,
    *,
    alinhar_centro: bool = False,
    elastic_grid: np.ndarray | None = None,
    elastic_max_disp: tuple[float, float] | None = None,
    m_inv_buf: np.ndarray | None = None,
) -> tuple[np.ndarray, int, int, float, float]:
    """Aplica escala, cisalhamento, rotacao e deformacao elastica 3x3 em passada unica."""
    src_h, src_w = int(alpha_orig_u8.shape[0]), int(alpha_orig_u8.shape[1])
    scaled_w = max(1, int(round(src_w * scale_x)))
    scaled_h = max(1, int(round(src_h * scale_y)))
    eff_sx = scaled_w / float(max(1, src_w))
    eff_sy = scaled_h / float(max(1, src_h))

    px = scaled_w / 2.0
    py = (scaled_h / 2.0) if alinhar_centro else (float(baseline_offset_orig) * eff_sy)

    rad = math.radians(angle_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    m00 = c
    m01 = c * shear + s
    m10 = -s
    m11 = c - s * shear

    dx0, dy0 = -px, -py
    dx1 = scaled_w - px
    dy1 = scaled_h - py
    tx0 = m00 * dx0 + m01 * dy0
    tx1 = m00 * dx1 + m01 * dy0
    tx2 = m00 * dx1 + m01 * dy1
    tx3 = m00 * dx0 + m01 * dy1
    ty0 = m10 * dx0 + m11 * dy0
    ty1 = m10 * dx1 + m11 * dy0
    ty2 = m10 * dx1 + m11 * dy1
    ty3 = m10 * dx0 + m11 * dy1
    min_tx = min(tx0, tx1, tx2, tx3)
    max_tx = max(tx0, tx1, tx2, tx3)
    min_ty = min(ty0, ty1, ty2, ty3)
    max_ty = max(ty0, ty1, ty2, ty3)

    span_x = max_tx - min_tx
    span_y = max_ty - min_ty

    extra_pad = 0
    if elastic_grid is not None:
        if elastic_max_disp is not None:
            max_dx = elastic_max_disp[0] * eff_sx
            max_dy = elastic_max_disp[1] * eff_sy
        else:
            max_dx = float(np.abs(elastic_grid[:, :, 0]).max()) * eff_sx
            max_dy = float(np.abs(elastic_grid[:, :, 1]).max()) * eff_sy
        m_pad = max_dx if max_dx > max_dy else max_dy
        extra_pad = int(math.ceil(m_pad * 1.25)) + 1

    out_w = max(1, int(math.ceil(span_x)) + 2 + 2 * extra_pad)
    out_h = max(1, int(math.ceil(span_y)) + 2 + 2 * extra_pad)
    shift_x = (out_w - span_x) / 2.0 - min_tx
    shift_y = (out_h - span_y) / 2.0 - min_ty

    a00 = m00 * eff_sx
    a01 = m01 * eff_sy
    a10 = m10 * eff_sx
    a11 = m11 * eff_sy
    tx = m00 * (0.5 * eff_sx - px) + m01 * (0.5 * eff_sy - py) + shift_x - 0.5
    ty = m10 * (0.5 * eff_sx - px) + m11 * (0.5 * eff_sy - py) + shift_y - 0.5

    if elastic_grid is not None:
        det = a00 * a11 - a01 * a10
        if abs(det) >= 1e-8:
            inv_det = 1.0 / det
            i00 = a11 * inv_det
            i01 = -a01 * inv_det
            i10 = -a10 * inv_det
            i11 = a00 * inv_det
            grid_f32 = (
                elastic_grid
                if (elastic_grid.dtype == np.float32 and elastic_grid.flags["C_CONTIGUOUS"])
                else np.ascontiguousarray(elastic_grid, dtype=np.float32)
            )
            downscale_fast = min(eff_sx, eff_sy) < 0.5
            disp = cv2.resize(
                grid_f32,
                (out_w, out_h),
                interpolation=cv2.INTER_LINEAR if downscale_fast else cv2.INTER_CUBIC,
            )
            if out_w <= _HOMOG_COORD_MAX and out_h <= _HOMOG_COORD_MAX:
                b0 = -(i00 * tx + i01 * ty)
                b1 = -(i10 * tx + i11 * ty)
                if m_inv_buf is not None:
                    m_inv = m_inv_buf
                    m_inv[0, 0] = i00
                    m_inv[0, 1] = i01
                    m_inv[0, 2] = b0
                    m_inv[1, 0] = i10
                    m_inv[1, 1] = i11
                    m_inv[1, 2] = b1
                else:
                    m_inv = np.array([[i00, i01, b0], [i10, i11, b1]], dtype=np.float32)
                map_xy = cv2.transform(_obter_homog_grid_f32()[:out_h, :out_w], m_inv)
                cv2.add(map_xy, disp, dst=map_xy)
            else:
                map_xy = disp
                xd = np.arange(out_w, dtype=np.float32) - np.float32(tx)
                yd = np.arange(out_h, dtype=np.float32) - np.float32(ty)
                map_xy[:, :, 0] += (np.float32(i00) * xd)[None, :] + (np.float32(i01) * yd)[:, None]
                map_xy[:, :, 1] += (np.float32(i10) * xd)[None, :] + (np.float32(i11) * yd)[:, None]
            if downscale_fast:
                warped = cv2.remap(
                    alpha_orig_u8,
                    map_xy,
                    None,
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_CONSTANT,
                    borderValue=0,
                )
                if lut_u8 is not None:
                    warped = lut_u8[warped]
            else:
                src_u8 = lut_u8[alpha_orig_u8] if lut_u8 is not None else alpha_orig_u8
                warped = cv2.remap(
                    src_u8,
                    map_xy,
                    None,
                    interpolation=cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_CONSTANT,
                    borderValue=0,
                )
            return warped, scaled_w, scaled_h, shift_x, shift_y

    m_fwd = np.array([[a00, a01, tx], [a10, a11, ty]], dtype=np.float32)

    if min(eff_sx, eff_sy) < 0.5:
        warped = cv2.warpAffine(
            alpha_orig_u8,
            m_fwd,
            (out_w, out_h),
            flags=cv2.INTER_AREA,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )
        if lut_u8 is not None:
            warped = lut_u8[warped]
    else:
        src_u8 = lut_u8[alpha_orig_u8] if lut_u8 is not None else alpha_orig_u8
        warped = cv2.warpAffine(
            src_u8,
            m_fwd,
            (out_w, out_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )
    return warped, scaled_w, scaled_h, shift_x, shift_y


@dataclass
class RenderItemContext:
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]]
    rng: random.Random
    ultimo_var_por_char: dict[str, int]
    ausentes: set[str]
    ausentes_avisados: set[str]
    luts_pressao: dict[int, list[int]]
    ALPHA_GAIN_LUT: list[int]
    micro_eff: float
    ritmo_humano: bool
    jitter_factor: float
    escala: float
    space_w: float
    fallback_w: float
    base_tracking: float
    recuo_tab_px: float
    cell_height_px: float
    line_height_px: float
    glyph_line_ref_px: float
    dpi_scale: float
    _FATOR_ATENUACAO_LATEX: float
    _CHARS_ESTRUTURAIS_LATEX: frozenset[str]
    _CHARS_RETICENCIAS_SINTETICAS: frozenset[str]
    _ESCALA_FRACAO: float
    _ESCALA_OPERADOR_ALTO: float
    _MICRO_ROT_MAX_DEG: float
    _MICRO_ALPHA_DROP_MAX: float
    _aplicar_micro_variacao_glifo: Callable[..., Any]
    _criar_patch_vinculum_e_gancho: Callable[..., Any]
    _detectar_ponta_superior_direita: Callable[..., Any]
    _criar_patch_radical_fallback: Callable[..., Any]
    _espessura_traco: Callable[..., Any]
    _criar_patch_barra_fracao: Callable[..., Any]
    _criar_patch_delimitador_alto: Callable[..., Any]
    _criar_patch_caixa_boxed: Callable[..., Any]
    _criar_patch_reticencias: Callable[..., Any]
    _criar_patch_marca_texto: Callable[..., Any]
    _criar_patch_sublinhado: Callable[..., Any]
    _criar_patch_rasura: Callable[..., Any]
    _render_decorations_runs: Callable[..., Any]
    _item_is_blank_space: Callable[..., Any]
    _resolver_char_token: Callable[..., Any]
    _contem_elemento_alto: Callable[..., Any]
    luts_pressao_np: dict[int, np.ndarray] = field(default_factory=dict)
    alpha_gain_lut_np: np.ndarray | None = None
    historico_var_por_char: dict[str, deque[int]] = field(default_factory=dict)
    ar1_dy: float = 0.0
    stroke_width_px: float | None = None
    usable_w: float | None = None
    porosity_tile_u8: np.ndarray | None = None
    char_optical_metrics: Any | None = None
    _porosity_mult_cache: dict[int, np.ndarray] = field(default_factory=dict)
    _elastic_np_rng: Any | None = None
    _elastic_batch: np.ndarray | None = None
    _elastic_batch_max: np.ndarray | None = None
    _elastic_batch_idx: int = 0
    _elastic_scratch: np.ndarray = field(
        default_factory=lambda: np.empty((3, 3, 2), dtype=np.float32)
    )
    _m_inv_scratch: np.ndarray = field(
        default_factory=lambda: np.empty((2, 3), dtype=np.float32)
    )
    _compose_kern_cache: dict[tuple[int, int, int, int, int], float] = field(
        default_factory=dict
    )


def _lut_pressao(ctx: RenderItemContext, pressao: float) -> list[int]:
    chave = int(round(max(0.70, min(1.0, pressao)) * 100.0))
    if chave not in ctx.luts_pressao:
        fator = chave / 100.0
        ctx.luts_pressao[chave] = [int(round(v * fator)) for v in ctx.ALPHA_GAIN_LUT]
    return ctx.luts_pressao[chave]


def _lut_pressao_np(ctx: RenderItemContext, pressao: float) -> np.ndarray:
    chave = int(round(max(0.70, min(1.0, pressao)) * 100.0))
    arr = ctx.luts_pressao_np.get(chave)
    if arr is None:
        if chave == 100 and ctx.alpha_gain_lut_np is not None:
            arr = ctx.alpha_gain_lut_np
        else:
            fator = chave / 100.0
            arr = np.array(
                [int(round(v * fator)) for v in ctx.ALPHA_GAIN_LUT], dtype=np.uint8
            )
            arr.flags.writeable = False
        ctx.luts_pressao_np[chave] = arr
    return arr


def _escolher_glifo(
    ctx: RenderItemContext, ch_sel: str
) -> tuple[dict[str, Any], Image.Image]:
    opcoes = ctx.cache[ch_sel]
    n_vars = len(opcoes)
    hist = ctx.historico_var_por_char.setdefault(ch_sel, deque(maxlen=3))
    if not hist and ch_sel in ctx.ultimo_var_por_char:
        hist.append(ctx.ultimo_var_por_char[ch_sel])
    if n_vars <= 1:
        idx_escolhido = 0
    elif n_vars == 2:
        if not hist:
            idx_escolhido = ctx.rng.randrange(2)
        elif len(hist) >= 2 and hist[-1] == hist[-2]:
            idx_escolhido = 1 - hist[-1]
        else:
            p_switch = (
                0.50
                if (len(hist) >= 3 and hist[-1] != hist[-2] and hist[-2] != hist[-3])
                else 0.65
            )
            idx_escolhido = (1 - hist[-1]) if ctx.rng.random() < p_switch else hist[-1]
    else:
        window = min(3, n_vars - 1)
        recent = set(list(hist)[-window:])
        candidatos = [i for i in range(n_vars) if i not in recent]
        if not candidatos:
            last_idx = ctx.ultimo_var_por_char.get(ch_sel)
            candidatos = [i for i in range(n_vars) if i != last_idx] or list(range(n_vars))
        idx_escolhido = ctx.rng.choice(candidatos)
    ctx.ultimo_var_por_char[ch_sel] = idx_escolhido
    hist.append(idx_escolhido)
    return opcoes[idx_escolhido]


def _proximo_dy_ar1(ctx: RenderItemContext, fator_variacao: float) -> float:
    """Atualiza e retorna deriva vertical AR(1) suave ao longo da palavra."""
    if not ctx.ritmo_humano:
        ctx.ar1_dy = 0.0
        return 0.0
    f_eff = max(0.0, min(1.0, float(fator_variacao)))
    scale_f = max(0.35, f_eff)
    max_dy = max(1.6, 3.6 * ctx.dpi_scale) * scale_f
    sigma = max(0.6, 1.35 * ctx.dpi_scale) * scale_f
    ctx.ar1_dy = max(
        -max_dy,
        min(max_dy, 0.78 * ctx.ar1_dy + ctx.rng.uniform(-sigma, sigma)),
    )
    return ctx.ar1_dy


def _reescalar_ops_proporcionalmente(
    ops: list[tuple[Any, float, float]],
    ratio: float,
) -> list[tuple[Any, float, float]]:
    """Redimensiona ops proporcionalmente em fallback extremo para caber na pagina."""
    if ratio >= 0.999 or not ops:
        return ops
    ratio_f = max(0.10, float(ratio))
    scaled_ops: list[tuple[Any, float, float]] = []
    for im_op, rx, ry in ops:
        new_w = max(1, int(round(im_op.width * ratio_f)))
        new_h = max(1, int(round(im_op.height * ratio_f)))
        if isinstance(im_op, _GlyphAlphaOp):
            interp = cv2.INTER_AREA if ratio_f < 0.85 else cv2.INTER_LINEAR
            new_alpha = cv2.resize(im_op.alpha, (new_w, new_h), interpolation=interp)
            scaled_ops.append(
                (
                    _GlyphAlphaOp(new_alpha, im_op.rgb, scaled_w=im_op.scaled_w * ratio_f),
                    rx * ratio_f,
                    ry * ratio_f,
                )
            )
        else:
            resized = im_op.resize((new_w, new_h), resample=Image.Resampling.LANCZOS)
            with contextlib.suppress(Exception):
                im_op.close()
            scaled_ops.append((resized, rx * ratio_f, ry * ratio_f))
    return scaled_ops


def _registrar_ausente(ctx: RenderItemContext, ch_missing: str) -> None:
    ctx.ausentes.add(ch_missing)
    if ch_missing not in ctx.ausentes_avisados:
        ctx.ausentes_avisados.add(ch_missing)
        warnings.warn(
            f"Caractere ausente nos glifos: {ch_missing!r} (U+{ord(ch_missing):04X}). "
            "Inserindo espaco equivalente.",
            UserWarning,
            stacklevel=2,
        )


def _medir_bounds_ops(
    ops_lista: list[tuple[Image.Image, float, float]], fallback_adv: float
) -> tuple[float, float, float]:
    if not ops_lista:
        return fallback_adv, 0.0, 0.0
    min_y = min(ry for _, _, ry in ops_lista)
    max_y = max(ry + im.height for im, _, ry in ops_lista)
    max_x = max(rx + im.width for im, rx, _ in ops_lista)
    return max_x, min_y, max_y


def _preparar_glifo(
    ctx: RenderItemContext,
    ch_sel: str,
    ch_rgb: tuple[int, int, int],
    escala_tok: float,
    tracking_tok: float,
    vetor: bool = False,
    alinhar_centro: bool = False,
    pressao: float = 1.0,
    fator_variacao: float = 1.0,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float]:
    """Prepara imagem(ns) rotacionada(s) relativas a x=0 e y=ref_y=0."""
    item, alpha_orig = _escolher_glifo(ctx, ch_sel)
    alpha_orig_u8 = _obter_alpha_u8(alpha_orig)
    lut_np = _lut_pressao_np(ctx, pressao)
    fator_eff = (
        min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
        if (alinhar_centro or ch_sel in ctx._CHARS_ESTRUTURAIS_LATEX)
        else fator_variacao
    )
    intensidade_glifo = ctx.micro_eff * max(0.0, fator_eff)
    usar_centro = alinhar_centro and item.get("alinhamento") != "centro"
    attach_contour = item.get("alinhamento") != "centro"
    contour_left: np.ndarray | None = None
    contour_right: np.ndarray | None = None
    if attach_contour:
        c_l = getattr(alpha_orig, "_handwrite_contour_left", None)
        c_r = getattr(alpha_orig, "_handwrite_contour_right", None)
        if c_l is not None and c_r is not None:
            contour_left, contour_right = c_l, c_r
        else:
            contour_left, contour_right = _obter_contorno_glifo(
                item, alpha_orig, ctx.cell_height_px
            )

    if intensidade_glifo <= 0.0:
        angle = ctx.rng.uniform(-1.5, 1.5) if ctx.ritmo_humano else 0.0
        alpha_warped_u8, scaled_w, scaled_h, shift_x, shift_y = _warp_glifo_alpha_u8(
            alpha_orig_u8,
            escala_tok,
            escala_tok,
            float(item["baseline_offset"]),
            angle,
            0.0,
            lut_np,
            alinhar_centro=usar_centro,
        )
        rot_op: Any = _GlyphAlphaOp(
            alpha_warped_u8,
            ch_rgb,
            contour_left=contour_left,
            contour_right=contour_right,
            scaled_w=float(scaled_w),
        )
        rot_h = rot_op.height
        dy = _proximo_dy_ar1(ctx, fator_eff) if ctx.ritmo_humano else 0.0
        rel_x = (scaled_w / 2.0) - shift_x
        rel_y = -shift_y + dy
    else:
        base_angle = (
            ctx.rng.uniform(-0.8, 0.8) if alinhar_centro else ctx.rng.uniform(-1.5, 1.5)
        )
        if getattr(ctx._aplicar_micro_variacao_glifo, "_supports_u8_array", False):
            mv_kwargs: dict[str, Any] = {
                "alinhar_centro": usar_centro,
                "base_angle": base_angle,
                "return_array": True,
            }
            if getattr(
                ctx._aplicar_micro_variacao_glifo, "_supports_porosity_tile", False
            ):
                if ctx.porosity_tile_u8 is None:
                    ctx.porosity_tile_u8 = _gerar_tile_porosidade(ctx.rng)
                mv_kwargs["porosity_tile"] = ctx.porosity_tile_u8
                mv_kwargs["porosity_mult_cache"] = ctx._porosity_mult_cache
                e_grid, e_max = _proxima_grade_elastica_ctx(
                    ctx,
                    int(alpha_orig_u8.shape[1]),
                    int(alpha_orig_u8.shape[0]),
                    intensidade_glifo,
                )
                mv_kwargs["elastic_grid"] = e_grid
                mv_kwargs["elastic_max_disp"] = e_max
                mv_kwargs["m_inv_buf"] = ctx._m_inv_scratch
            alpha_warped_u8, scaled_w, scaled_h, shift_x, shift_y = (
                ctx._aplicar_micro_variacao_glifo(
                    alpha_orig_u8,
                    escala_tok,
                    float(item["baseline_offset"]),
                    pressao,
                    intensidade_glifo,
                    ctx.rng,
                    lambda p: _lut_pressao_np(ctx, p),
                    **mv_kwargs,
                )
            )
            rot_op = _GlyphAlphaOp(
                alpha_warped_u8,
                ch_rgb,
                contour_left=contour_left,
                contour_right=contour_right,
                scaled_w=float(scaled_w),
            )
            rot_h = rot_op.height
        else:
            alpha_warped, scaled_w, scaled_h, shift_x, shift_y = (
                ctx._aplicar_micro_variacao_glifo(
                    alpha_orig,
                    escala_tok,
                    float(item["baseline_offset"]),
                    pressao,
                    intensidade_glifo,
                    ctx.rng,
                    lambda p: _lut_pressao(ctx, p),
                    alinhar_centro=usar_centro,
                    base_angle=base_angle,
                )
            )
            rotacionado = Image.new("RGBA", alpha_warped.size, (*ch_rgb, 255))
            rotacionado.putalpha(alpha_warped)
            rot_op = rotacionado
            rot_h = rotacionado.height
        dy = _proximo_dy_ar1(ctx, fator_eff) if ctx.ritmo_humano else 0.0
        rel_x = (scaled_w / 2.0) - shift_x
        rel_y = -shift_y + dy

    ops: list[tuple[Any, float, float]] = [(rot_op, rel_x, rel_y)]
    min_y = rel_y
    max_y = rel_y + rot_h

    if vetor:
        arrow_ch = (
            "\u20d7" if "\u20d7" in ctx.cache else ("→" if "→" in ctx.cache else None)
        )
        if arrow_ch is None:
            _registrar_ausente(ctx, "\u20d7")
        else:
            _arrow_item, arrow_alpha_orig = _escolher_glifo(ctx, arrow_ch)
            arrow_escala = escala_tok * (0.75 if arrow_ch == "\u20d7" else 0.50)
            arrow_warped_u8, _, _, _, _ = _warp_glifo_alpha_u8(
                _obter_alpha_u8(arrow_alpha_orig),
                arrow_escala,
                arrow_escala,
                0.0,
                ctx.rng.uniform(-1.2, 1.2),
                0.0,
                lut_np,
                alinhar_centro=True,
            )
            arrow_op = _GlyphAlphaOp(arrow_warped_u8, ch_rgb)
            ar_w, ar_h = arrow_op.width, arrow_op.height
            arrow_rel_x = (scaled_w / 2.0) - ar_w / 2.0
            gap_y = max(2.0, ctx.cell_height_px * 0.03 * escala_tok)
            arrow_rel_y = rel_y - ar_h - gap_y
            ops.append((arrow_op, arrow_rel_x, arrow_rel_y))
            min_y = min(min_y, arrow_rel_y)

    dx_tracking = (
        tracking_tok
        + ctx.rng.uniform(-1.5, 2.0) * max(0.5, escala_tok) * ctx.jitter_factor
    )
    advance = max(1.0, scaled_w + dx_tracking)
    return ops, advance, min_y, max_y


def _preparar_sqrt(
    ctx: RenderItemContext,
    tok: SqrtToken,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float]:
    """Prepara SqrtToken expansivel com glifo '√', conteudo, vinculum e ganchinho."""
    is_script = tok.modo in ("sup", "sub")
    mult = 0.60 if is_script else 1.0
    escala_eff = escala_base * mult
    fator_eff = escala_eff / ctx.escala
    eh_bloco_inner = eh_bloco_ctx and tok.bloco and not is_script
    fator_math = min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
    p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
    p_ul = tok.underline or parent_underline
    p_st = tok.strikethrough or parent_strikethrough

    inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = _preparar_itens(
        ctx,
        tok.conteudo,
        escala_eff,
        eh_bloco_inner,
        pressao_state,
        fator_variacao=fator_math,
        parent_hl_rgb=p_hl,
        parent_underline=p_ul,
        parent_strikethrough=p_st,
    )
    if not inner_ops:
        inner_min_y = min(inner_min_y, -ctx.cell_height_px * 0.45 * escala_eff)
        inner_max_y = max(inner_max_y, 0.10 * ctx.cell_height_px * escala_eff)

    espessura_vinc = (
        ctx._espessura_traco(escala_eff, stroke_width_px=ctx.stroke_width_px)
        if ctx.stroke_width_px is not None
        else ctx._espessura_traco(escala_eff)
    )
    clearance_top = (
        max(5.0, ctx.cell_height_px * 0.05 * escala_eff)
        + espessura_vinc * 0.5
        + 2.0 * ctx.dpi_scale
    )
    clearance_bot = max(2.0, ctx.cell_height_px * 0.02 * escala_eff)
    target_vinculum_y = inner_min_y - clearance_top
    ref_base_y = (0.27 * ctx.line_height_px * fator_eff) if eh_bloco_inner else 0.0
    target_bottom_y = max(inner_max_y + clearance_bot, ref_base_y)

    pressao_atual = pressao_state[0]

    if "√" in ctx.cache:
        item_rad, alpha_rad_orig = _escolher_glifo(ctx, "√")
        arr_orig = _obter_alpha_u8(alpha_rad_orig)
        mask_orig = arr_orig > 20
        if np.any(mask_orig):
            ys_ink = np.nonzero(mask_orig)[0]
            orig_ink_h = max(1, int(ys_ink.max() - ys_ink.min() + 1))
        else:
            orig_ink_h = max(1, int(arr_orig.shape[0]))

        needed_h = max(orig_ink_h * escala_eff, target_bottom_y - target_vinculum_y)
        scale_y = needed_h / float(orig_ink_h)
        stretch_ratio = max(1.0, scale_y / escala_eff)
        scale_x = escala_eff * min(1.35, stretch_ratio**0.32)

        pressao_rad = pressao_atual
        rad_angle = ctx.rng.uniform(-0.8, 0.8)
        if ctx.micro_eff > 0.0:
            intensidade_rad = ctx.micro_eff * min(fator_variacao, 0.30)
            pressao_rad = max(
                0.70,
                min(
                    1.0,
                    pressao_atual
                    * (
                        1.0
                        - ctx.rng.uniform(0.0, ctx._MICRO_ALPHA_DROP_MAX)
                        * intensidade_rad
                    ),
                ),
            )
            rad_angle += (
                ctx.rng.uniform(-ctx._MICRO_ROT_MAX_DEG, ctx._MICRO_ROT_MAX_DEG)
                * intensidade_rad
            )
        alpha_rad_u8, rad_w, rad_h, _, _ = _warp_glifo_alpha_u8(
            arr_orig,
            scale_x,
            scale_y,
            float(item_rad["baseline_offset"]),
            rad_angle,
            0.0,
            _lut_pressao_np(ctx, pressao_rad),
            alinhar_centro=False,
        )
        rad_rot: Any = _GlyphAlphaOp(alpha_rad_u8, tok.rgb)

        alpha_rad_pil = Image.fromarray(alpha_rad_u8, mode="L")
        try:
            tip_x, tip_y, rad_ink_right, _, _ = ctx._detectar_ponta_superior_direita(
                alpha_rad_pil, espessura_vinc
            )
        finally:
            alpha_rad_pil.close()
        if stretch_ratio <= 1.01:
            rot_bo = (
                float(item_rad["baseline_offset"]) * scale_y
                + (rad_rot.height - rad_h) / 2.0
            )
            default_rel_y = ref_base_y - rot_bo
            if default_rel_y + tip_y <= target_vinculum_y:
                rad_rel_y = default_rel_y
                vinculum_y = rad_rel_y + tip_y
            else:
                vinculum_y = target_vinculum_y
                rad_rel_y = vinculum_y - tip_y
        else:
            vinculum_y = target_vinculum_y
            rad_rel_y = vinculum_y - tip_y
    else:
        _registrar_ausente(ctx, "√")
        rad_fb_w = max(16, int(round(ctx.fallback_w * fator_eff * 1.05)))
        rad_fb_h = max(
            24,
            int(round(target_bottom_y - target_vinculum_y + espessura_vinc + 3.0)),
        )
        sw_kwargs = (
            {"stroke_width_px": ctx.stroke_width_px}
            if ctx.stroke_width_px is not None
            else {}
        )
        rad_rot, tip_x, tip_y = ctx._criar_patch_radical_fallback(
            rad_fb_w, rad_fb_h, tok.rgb, escala_eff, pressao=pressao_atual, **sw_kwargs
        )
        vinculum_y = target_vinculum_y
        rad_rel_y = vinculum_y - tip_y
        rad_ink_right = tip_x

    gap_inner = max(3.0, ctx.fallback_w * 0.12 * fator_eff)
    inner_x0 = max(tip_x, rad_ink_right) + gap_inner
    folga_gancho = 10.0 * ctx.dpi_scale * max(0.8, min(1.2, escala_eff / 0.55))
    pad_right = max(5.0, ctx.fallback_w * 0.18 * fator_eff) + folga_gancho
    vinc_x0 = tip_x - 1.0
    vinc_x1 = inner_x0 + max(inner_vis_w, ctx.fallback_w * 0.6 * fator_eff) + pad_right
    altura_expr = max(16.0, target_bottom_y - vinculum_y)
    sw_vinc_kwargs = (
        {"stroke_width_px": ctx.stroke_width_px}
        if ctx.stroke_width_px is not None
        else {}
    )
    vinc_patch, v_ox, v_oy = ctx._criar_patch_vinculum_e_gancho(
        vinc_x1 - vinc_x0,
        altura_expr,
        tok.rgb,
        escala_eff,
        ctx.rng,
        pressao=pressao_atual,
        **sw_vinc_kwargs,
    )

    sqrt_ops: list[tuple[Image.Image, float, float]] = []
    rad_x0 = 0.0
    idx_ops: list[tuple[Image.Image, float, float]] = []
    idx_vis_w = 0.0
    idx_max_y = 0.0
    if tok.indice:
        idx_ops, _, idx_vis_w, _, idx_max_y = _preparar_itens(
            ctx,
            tok.indice,
            escala_eff * 0.55,
            False,
            pressao_state,
            fator_variacao=fator_math,
            parent_hl_rgb=p_hl,
            parent_underline=p_ul,
            parent_strikethrough=p_st,
        )
        rad_x0 = max(0.0, idx_vis_w - rad_rot.width * 0.28)

    sqrt_ops.append((rad_rot, rad_x0, rad_rel_y))
    if idx_ops:
        idx_x0 = max(0.0, rad_x0 + rad_rot.width * 0.28 - idx_vis_w)
        idx_y0 = vinculum_y + (target_bottom_y - vinculum_y) * 0.38 - idx_max_y
        for im_op, ix, iy in idx_ops:
            sqrt_ops.append((im_op, idx_x0 + ix, idx_y0 + iy))
    for im_op, ix, iy in inner_ops:
        sqrt_ops.append((im_op, rad_x0 + inner_x0 + ix, iy))
    sqrt_ops.append((vinc_patch, rad_x0 + vinc_x0 + v_ox, vinculum_y + v_oy))

    rel_baseline_eq = (
        (0.27 * ctx.line_height_px * (escala_base / ctx.escala))
        if eh_bloco_ctx
        else 0.0
    )
    if tok.modo == "sup":
        script_shift_y = rel_baseline_eq - ctx.cell_height_px * 0.32 * escala_base
        sqrt_ops = [(im_op, sx, sy + script_shift_y) for im_op, sx, sy in sqrt_ops]
    elif tok.modo == "sub":
        script_shift_y = rel_baseline_eq + ctx.cell_height_px * 0.18 * escala_base
        sqrt_ops = [(im_op, sx, sy + script_shift_y) for im_op, sx, sy in sqrt_ops]

    sqrt_vis_w, sqrt_min_y, sqrt_max_y = _medir_bounds_ops(
        sqrt_ops, rad_x0 + inner_x0 + inner_adv
    )
    sqrt_adv = (
        max(
            rad_x0 + vinc_x0 + v_ox + vinc_patch.width,
            rad_x0 + inner_x0 + inner_adv,
        )
        + ctx.base_tracking * fator_eff * 0.6
    )
    return sqrt_ops, sqrt_adv, sqrt_vis_w, sqrt_min_y, sqrt_max_y


def _preparar_item(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    if isinstance(tok, TallOpToken):
        return _preparar_tall_op(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto,
            fator_variacao,
            parent_hl_rgb,
            parent_underline,
            parent_strikethrough,
        )
    if isinstance(tok, FractionToken):
        return _preparar_fraction(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto,
            fator_variacao,
            parent_hl_rgb,
            parent_underline,
            parent_strikethrough,
        )
    if isinstance(tok, SqrtToken):
        return _preparar_sqrt_item(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto,
            fator_variacao,
            parent_hl_rgb,
            parent_underline,
            parent_strikethrough,
        )
    if isinstance(tok, (MatrixToken, CasesToken, AlignedToken)):
        return _preparar_structured(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto,
            fator_variacao,
            parent_hl_rgb,
            parent_underline,
            parent_strikethrough,
        )
    if isinstance(tok, BoxedToken):
        return _preparar_boxed(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto,
            fator_variacao,
            parent_hl_rgb,
            parent_underline,
            parent_strikethrough,
        )
    return _preparar_render_token(
        ctx,
        tok,
        escala_base,
        eh_bloco_ctx,
        pressao_state,
        prev_alto,
        fator_variacao,
        parent_hl_rgb,
        parent_underline,
        parent_strikethrough,
    )


def _preparar_tall_op(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    fator_rel = escala_base / ctx.escala
    fallback_base = ctx.fallback_w * fator_rel
    tracking_base = ctx.base_tracking * fator_rel

    fator_math = min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
    p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
    p_ul = tok.underline or parent_underline
    p_st = tok.strikethrough or parent_strikethrough
    escala_op = escala_base * ctx._ESCALA_OPERADOR_ALTO
    tracking_op = tracking_base * 0.65
    ops: list[tuple[Image.Image, float, float]] = []
    cursor = 0.0
    if tok.char not in ctx.cache:
        _registrar_ausente(ctx, tok.char)
        cursor += fallback_base * ctx._ESCALA_OPERADOR_ALTO + tracking_op
    else:
        g_ops, adv, _, _ = _preparar_glifo(
            ctx,
            tok.char,
            tok.rgb,
            escala_op,
            tracking_op,
            vetor=False,
            alinhar_centro=True,
            pressao=pressao_state[0],
            fator_variacao=fator_math,
        )
        ops.extend(g_ops)
        cursor += adv

    lim_w = 0.0
    if tok.sup:
        sup_ops, sup_adv, _, _, _ = _preparar_itens(
            ctx,
            tok.sup,
            escala_base,
            False,
            pressao_state,
            fator_variacao=fator_math,
            parent_hl_rgb=p_hl,
            parent_underline=p_ul,
            parent_strikethrough=p_st,
        )
        sup_y = -0.14 * ctx.glyph_line_ref_px * fator_rel
        for im_op, rx, ry in sup_ops:
            ops.append((im_op, cursor + rx, sup_y + ry))
        lim_w = max(lim_w, sup_adv)
    if tok.sub:
        sub_ops, sub_adv, _, _, _ = _preparar_itens(
            ctx,
            tok.sub,
            escala_base,
            False,
            pressao_state,
            fator_variacao=fator_math,
            parent_hl_rgb=p_hl,
            parent_underline=p_ul,
            parent_strikethrough=p_st,
        )
        sub_y = 0.44 * ctx.glyph_line_ref_px * fator_rel
        for im_op, rx, ry in sub_ops:
            ops.append((im_op, cursor + rx, sub_y + ry))
        lim_w = max(lim_w, sub_adv)
    cursor += lim_w
    vis_w, min_y, max_y = _medir_bounds_ops(ops, cursor)
    return ops, cursor, vis_w, min_y, max_y, True


def _preparar_fraction(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    fator_rel = escala_base / ctx.escala
    fallback_base = ctx.fallback_w * fator_rel
    tracking_base = ctx.base_tracking * fator_rel

    fator_math = min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
    p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
    p_ul = tok.underline or parent_underline
    p_st = tok.strikethrough or parent_strikethrough
    escala_frac = escala_base * ctx._ESCALA_FRACAO
    num_ops, _, num_vis_w, _, num_max_y = _preparar_itens(
        ctx,
        tok.numerador,
        escala_frac,
        False,
        pressao_state,
        fator_variacao=fator_math,
        parent_hl_rgb=p_hl,
        parent_underline=p_ul,
        parent_strikethrough=p_st,
    )
    den_ops, _, den_vis_w, den_min_y, _ = _preparar_itens(
        ctx,
        tok.denominador,
        escala_frac,
        False,
        pressao_state,
        fator_variacao=fator_math,
        parent_hl_rgb=p_hl,
        parent_underline=p_ul,
        parent_strikethrough=p_st,
    )
    pad_bar = max(6.0, fallback_base * 0.20)
    frac_w = max(num_vis_w, den_vis_w, fallback_base * 0.9) + 2.0 * pad_bar
    gap_frac = max(4.0, ctx.cell_height_px * 0.06 * escala_base)

    ops = []
    num_base_y = -gap_frac - max(0.0, num_max_y)
    num_start_x = (frac_w - num_vis_w) / 2.0
    for im_op, rx, ry in num_ops:
        ops.append((im_op, num_start_x + rx, num_base_y + ry))

    sw_bar_kwargs = (
        {"stroke_width_px": ctx.stroke_width_px}
        if ctx.stroke_width_px is not None
        else {}
    )
    bar_patch, bar_ox, bar_oy = ctx._criar_patch_barra_fracao(
        frac_w, tok.rgb, escala_base, ctx.rng, pressao=pressao_state[0], **sw_bar_kwargs
    )
    ops.append((bar_patch, bar_ox, bar_oy))

    den_base_y = gap_frac - min(den_min_y, -ctx.cell_height_px * 0.45 * escala_frac)
    den_start_x = (frac_w - den_vis_w) / 2.0
    for im_op, rx, ry in den_ops:
        ops.append((im_op, den_start_x + rx, den_base_y + ry))

    adv = frac_w + tracking_base
    vis_w, min_y, max_y = _medir_bounds_ops(ops, frac_w)
    return ops, adv, vis_w, min_y, max_y, True


def _preparar_sqrt_item(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    s_ops, s_adv, s_vis_w, s_min_y, s_max_y = _preparar_sqrt(
        ctx,
        tok,
        escala_base,
        eh_bloco_ctx,
        pressao_state,
        fator_variacao=fator_variacao,
        parent_hl_rgb=parent_hl_rgb,
        parent_underline=parent_underline,
        parent_strikethrough=parent_strikethrough,
    )
    return s_ops, s_adv, s_vis_w, s_min_y, s_max_y, True


def _preparar_structured(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
    *,
    _allow_downscale: bool = True,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    fator_rel = escala_base / ctx.escala
    space_base = ctx.space_w * fator_rel
    fallback_base = ctx.fallback_w * fator_rel
    tracking_base = ctx.base_tracking * fator_rel

    fator_math = min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
    p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
    p_ul = tok.underline or parent_underline
    p_st = tok.strikethrough or parent_strikethrough
    is_matrix = isinstance(tok, MatrixToken)
    is_cases = isinstance(tok, CasesToken)
    is_aligned = isinstance(tok, AlignedToken)

    saved_state: tuple[Any, ...] | None = None
    if is_matrix and _allow_downscale and ctx.usable_w is not None and ctx.usable_w > 0:
        saved_state = (
            ctx.rng.getstate(),
            dict(ctx.ultimo_var_por_char),
            {k: deque(v, maxlen=3) for k, v in ctx.historico_var_por_char.items()},
            pressao_state[0],
            ctx.ar1_dy,
            (
                ctx._elastic_np_rng.bit_generator.state
                if ctx._elastic_np_rng is not None
                else None
            ),
            ctx._elastic_batch,
            ctx._elastic_batch_max,
            ctx._elastic_batch_idx,
        )

    escala_cell = (
        max(0.08, escala_base * 0.90)
        if is_matrix
        else (max(0.08, escala_base * 0.94) if is_cases else escala_base)
    )
    fator_cell = escala_cell / ctx.escala
    fallback_cell = ctx.fallback_w * fator_cell

    prepared_rows: list[
        list[
            tuple[
                list[tuple[Image.Image, float, float]],
                float,
                float,
                float,
                float,
            ]
        ]
    ] = []
    num_cols = max((len(r) for r in tok.linhas), default=0)
    col_widths = [0.0] * num_cols
    row_asc: list[float] = []
    row_desc: list[float] = []
    min_asc = ctx.cell_height_px * 0.34 * escala_cell
    min_desc = ctx.cell_height_px * 0.16 * escala_cell

    for raw_row in tok.linhas:
        p_row: list[
            tuple[
                list[tuple[Image.Image, float, float]],
                float,
                float,
                float,
                float,
            ]
        ] = []
        asc_r = min_asc
        desc_r = min_desc
        for c_idx, cell_toks in enumerate(raw_row):
            if cell_toks:
                c_ops, c_adv, _, c_min_y, c_max_y = _preparar_itens(
                    ctx,
                    cell_toks,
                    escala_cell,
                    True,
                    pressao_state,
                    fator_variacao=fator_math,
                    parent_hl_rgb=p_hl,
                    parent_underline=p_ul,
                    parent_strikethrough=p_st,
                )
            else:
                c_ops, c_adv, c_min_y, c_max_y = [], 0.0, 0.0, 0.0
            if c_ops:
                c_min_x = min(rx for _, rx, _ in c_ops)
                c_max_x = max(rx + im_op.width for im_op, rx, _ in c_ops)
                c_w = max(0.0, c_max_x - c_min_x)
                c_ops = [(im_op, rx - c_min_x, ry) for im_op, rx, ry in c_ops]
                asc_r = max(asc_r, -c_min_y)
                desc_r = max(desc_r, c_max_y)
            else:
                c_w = max(0.0, c_adv)
            if c_idx < num_cols:
                col_widths[c_idx] = max(col_widths[c_idx], c_w)
            p_row.append((c_ops, c_w, c_min_y, c_max_y, c_adv))
        prepared_rows.append(p_row)
        row_asc.append(asc_r)
        row_desc.append(desc_r)

    if not prepared_rows:
        prepared_rows = [[]]
        row_asc = [min_asc]
        row_desc = [min_desc]

    row_gap = (
        max(5.0 * ctx.dpi_scale, ctx.cell_height_px * 0.14 * escala_cell)
        if is_aligned
        else max(6.0 * ctx.dpi_scale, ctx.cell_height_px * 0.16 * escala_cell)
    )
    row_heights = [a + d for a, d in zip(row_asc, row_desc, strict=True)]
    total_h = sum(row_heights) + max(0, len(row_heights) - 1) * row_gap
    center_y = 0.0 if eh_bloco_ctx else (-0.24 * ctx.glyph_line_ref_px * fator_rel)
    top_y = center_y - total_h * 0.5

    row_origin_y: list[float] = []
    y_cur = top_y
    for a_r, d_r in zip(row_asc, row_desc, strict=True):
        row_origin_y.append(y_cur + a_r)
        y_cur += a_r + d_r + row_gap

    # Posicoes horizontais das colunas
    col_x: list[float] = []
    x_cur = 0.0
    if is_aligned:
        pair_gap = max(3.0 * ctx.dpi_scale, space_base * 0.35)
        group_gap = max(12.0 * ctx.dpi_scale, fallback_base * 1.45)
        for c_idx, cw in enumerate(col_widths):
            col_x.append(x_cur)
            x_cur += cw + (pair_gap if (c_idx % 2 == 0) else group_gap)
        body_w = max(
            0.0,
            x_cur
            - (
                (pair_gap if ((num_cols - 1) % 2 == 0) else group_gap)
                if num_cols > 0
                else 0.0
            ),
        )
    elif is_cases:
        col_gap = max(12.0 * ctx.dpi_scale, fallback_cell * 1.45)
        for cw in col_widths:
            col_x.append(x_cur)
            x_cur += cw + col_gap
        body_w = max(0.0, x_cur - (col_gap if num_cols > 0 else 0.0))
    else:
        col_gap = max(6.0 * ctx.dpi_scale, fallback_cell * 0.92)
        for cw in col_widths:
            col_x.append(x_cur)
            x_cur += cw + col_gap
        body_w = max(0.0, x_cur - (col_gap if num_cols > 0 else 0.0))

    ops_lvl3: list[tuple[Image.Image, float, float]] = []
    delim_h = total_h + max(6.0 * ctx.dpi_scale, 14.0 * escala_base)
    gap_delim = max(3.5 * ctx.dpi_scale, 10.0 * escala_base)
    cursor_x = 0.0
    sw_kwargs = (
        {"stroke_width_px": ctx.stroke_width_px}
        if ctx.stroke_width_px is not None
        else {}
    )

    if is_matrix and tok.delimitador_esq is not None:
        d_patch, d_ox, d_oy, d_w = ctx._criar_patch_delimitador_alto(
            tok.delimitador_esq,
            delim_h,
            tok.rgb,
            escala_base,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            pressao=pressao_state[0],
            **sw_kwargs,
        )
        ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
        cursor_x += d_w + gap_delim
    elif is_cases:
        d_patch, d_ox, d_oy, d_w = ctx._criar_patch_delimitador_alto(
            "{",
            delim_h,
            tok.rgb,
            escala_base,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            pressao=pressao_state[0],
            **sw_kwargs,
        )
        ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
        cursor_x += d_w + max(5.0 * ctx.dpi_scale, 12.0 * escala_base)

    body_x0 = cursor_x
    for r_idx, p_row in enumerate(prepared_rows):
        oy_r = row_origin_y[r_idx]
        for c_idx, (c_ops, c_w, _, _, _) in enumerate(p_row):
            if not c_ops:
                continue
            if is_aligned:
                # Convencao LaTeX: colunas 0,2,4... alinhadas a direita; 1,3,5... a esquerda
                if c_idx % 2 == 0:
                    cx_pos = body_x0 + col_x[c_idx] + (col_widths[c_idx] - c_w)
                else:
                    cx_pos = body_x0 + col_x[c_idx]
            elif is_cases:
                cx_pos = body_x0 + col_x[c_idx]
            else:
                cx_pos = body_x0 + col_x[c_idx] + (col_widths[c_idx] - c_w) * 0.5
            for im_op, rx, ry in c_ops:
                ops_lvl3.append((im_op, cx_pos + rx, oy_r + ry))

    cursor_x = body_x0 + body_w
    if is_matrix and tok.delimitador_dir is not None:
        cursor_x += gap_delim
        d_patch, d_ox, d_oy, d_w = ctx._criar_patch_delimitador_alto(
            tok.delimitador_dir,
            delim_h,
            tok.rgb,
            escala_base,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            pressao=pressao_state[0],
            **sw_kwargs,
        )
        ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
        cursor_x += d_w

    vis_w, min_y, max_y = _medir_bounds_ops(ops_lvl3, cursor_x)
    adv = max(cursor_x, vis_w) + tracking_base

    if is_matrix and _allow_downscale and ctx.usable_w is not None and ctx.usable_w > 0:
        max_allowed_w = max(40.0, float(ctx.usable_w) * 0.95)
        total_w = max(cursor_x, vis_w)
        if total_w > max_allowed_w and saved_state is not None:
            for im_op, _, _ in ops_lvl3:
                with contextlib.suppress(Exception):
                    im_op.close()
            s_rng, s_ult, s_hist, s_press, s_ar1, s_el_state, s_el_batch, s_el_max, s_el_idx = saved_state
            ctx.rng.setstate(s_rng)
            ctx.ultimo_var_por_char.clear()
            ctx.ultimo_var_por_char.update(s_ult)
            ctx.historico_var_por_char.clear()
            ctx.historico_var_por_char.update(s_hist)
            pressao_state[0] = s_press
            ctx.ar1_dy = s_ar1
            if s_el_state is None:
                ctx._elastic_np_rng = None
            elif ctx._elastic_np_rng is not None:
                ctx._elastic_np_rng.bit_generator.state = s_el_state
            ctx._elastic_batch = s_el_batch
            ctx._elastic_batch_max = s_el_max
            ctx._elastic_batch_idx = s_el_idx
            ratio = max(0.18, min(0.96, (max_allowed_w / total_w) * 0.97))
            res_ops, res_adv, res_vis_w, res_min_y, res_max_y, res_alto = (
                _preparar_structured(
                    ctx,
                    tok,
                    max(0.08, escala_base * ratio),
                    eh_bloco_ctx,
                    pressao_state,
                    prev_alto=prev_alto,
                    fator_variacao=fator_variacao,
                    parent_hl_rgb=parent_hl_rgb,
                    parent_underline=parent_underline,
                    parent_strikethrough=parent_strikethrough,
                    _allow_downscale=False,
                )
            )
            if res_vis_w > max_allowed_w:
                final_ratio = (max_allowed_w / res_vis_w) * 0.98
                res_ops = _reescalar_ops_proporcionalmente(res_ops, final_ratio)
                res_vis_w, res_min_y, res_max_y = _medir_bounds_ops(
                    res_ops, res_vis_w * final_ratio
                )
                res_adv = res_vis_w + tracking_base * final_ratio
            return res_ops, res_adv, res_vis_w, res_min_y, res_max_y, res_alto

    return ops_lvl3, adv, vis_w, min_y, max_y, True


def _preparar_boxed(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    fator_rel = escala_base / ctx.escala
    fallback_base = ctx.fallback_w * fator_rel
    tracking_base = ctx.base_tracking * fator_rel

    fator_math = min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
    p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
    p_ul = tok.underline or parent_underline
    p_st = tok.strikethrough or parent_strikethrough
    eh_bloco_inner = eh_bloco_ctx or tok.bloco
    if tok.conteudo:
        inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = _preparar_itens(
            ctx,
            tok.conteudo,
            escala_base,
            eh_bloco_inner,
            pressao_state,
            fator_variacao=fator_math,
            parent_hl_rgb=p_hl,
            parent_underline=p_ul,
            parent_strikethrough=p_st,
        )
    else:
        inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = (
            [],
            fallback_base * 0.8,
            fallback_base * 0.8,
            -ctx.cell_height_px * 0.45 * escala_base,
            ctx.cell_height_px * 0.10 * escala_base,
        )
    if inner_ops:
        min_ix = min(rx for _, rx, _ in inner_ops)
        max_ix = max(rx + im_op.width for im_op, rx, _ in inner_ops)
        min_iy = min(ry for _, _, ry in inner_ops)
        max_iy = max(ry + im_op.height for im_op, _, ry in inner_ops)
    else:
        min_ix = 0.0
        max_ix = max(fallback_base * 0.8, inner_vis_w)
        min_iy = inner_min_y
        max_iy = inner_max_y
    cont_w = max(8.0, max_ix - min_ix)
    cont_h = max(12.0, max_iy - min_iy)
    sw_box_kwargs = (
        {"stroke_width_px": ctx.stroke_width_px}
        if ctx.stroke_width_px is not None
        else {}
    )
    box_patch, box_ox, box_oy, pad_x, pad_y, box_w, _box_h = (
        ctx._criar_patch_caixa_boxed(
            cont_w,
            cont_h,
            tok.rgb,
            escala_base,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            pressao=pressao_state[0],
            **sw_box_kwargs,
        )
    )
    box_ops: list[tuple[Image.Image, float, float]] = []
    for im_op, rx, ry in inner_ops:
        box_ops.append((im_op, (rx - min_ix) + pad_x, ry))
    box_ops.append((box_patch, box_ox, min_iy - pad_y + box_oy))
    vis_w, min_y, max_y = _medir_bounds_ops(box_ops, max(box_w, inner_adv))
    adv = max(box_w, vis_w) + tracking_base
    return box_ops, adv, vis_w, min_y, max_y, ctx._contem_elemento_alto(tok)


def _preparar_render_token(
    ctx: RenderItemContext,
    tok: RenderItem,
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    prev_alto: bool = False,
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
    fator_rel = escala_base / ctx.escala
    space_base = ctx.space_w * fator_rel
    fallback_base = ctx.fallback_w * fator_rel
    tracking_base = ctx.base_tracking * fator_rel

    # RenderToken
    assert isinstance(tok, RenderToken)
    is_script = tok.modo in ("sup", "sub")
    mult = tok.escala_mult * (0.60 if is_script else 1.0)
    escala_tok = escala_base * mult
    tracking_tok = tracking_base * (0.65 if is_script else tok.escala_mult)

    if tok.char == "\t":
        ctx.ar1_dy = 0.0
        adv_tab = ctx.recuo_tab_px * fator_rel
        return [], adv_tab, adv_tab, 0.0, 0.0, False

    if tok.char == " ":
        ctx.ar1_dy *= 0.25
        if ctx.ritmo_humano:
            pressao_state[0] = ctx.rng.uniform(0.88, 1.0)
        space_tok = space_base * mult
        adv = space_tok + ctx.rng.uniform(-2.0, 2.0) * max(0.5, escala_base)
        return [], adv, adv, 0.0, 0.0, bool(tok.modo == "sup" and prev_alto)

    if tok.char in ctx._CHARS_RETICENCIAS_SINTETICAS and tok.char not in ctx.cache:
        center_ref_y = (
            0.0
            if (tok.alinhar_centro and eh_bloco_ctx)
            else (
                (0.27 * ctx.line_height_px * fator_rel if eh_bloco_ctx else 0.0)
                - ctx.cell_height_px * 0.24 * escala_base
            )
        )
        r_patch, r_ox, r_oy, r_w = ctx._criar_patch_reticencias(
            tok.char,
            tok.rgb,
            escala_tok,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            pressao=pressao_state[0],
        )
        ops_ret = [(r_patch, r_ox + r_w * 0.5, center_ref_y + r_oy)]
        vis_w, min_y, max_y = _medir_bounds_ops(ops_ret, r_w)
        return ops_ret, max(r_w, vis_w) + tracking_tok, vis_w, min_y, max_y, False

    rel_baseline_eq = (0.27 * ctx.line_height_px * fator_rel) if eh_bloco_ctx else 0.0
    if tok.alinhar_centro and eh_bloco_ctx:
        ref_y = 0.0
    elif tok.modo == "sup":
        if eh_bloco_ctx and prev_alto:
            ref_y = -0.30 * ctx.glyph_line_ref_px * fator_rel
        else:
            ref_y = rel_baseline_eq - ctx.cell_height_px * 0.32 * escala_base
    elif tok.modo == "sub":
        ref_y = rel_baseline_eq + ctx.cell_height_px * 0.18 * escala_base
    else:
        ref_y = rel_baseline_eq

    eh_alto = bool(
        (tok.alinhar_centro and tok.escala_mult > 1.0)
        or (tok.modo == "sup" and prev_alto)
    )
    ch_eff = ctx._resolver_char_token(tok, ctx.cache)
    if ch_eff not in ctx.cache:
        _registrar_ausente(ctx, tok.fallback_char or tok.char)
        adv = fallback_base * mult + tracking_tok
        return [], adv, adv, 0.0, 0.0, eh_alto

    fator_tok = (
        min(fator_variacao, ctx._FATOR_ATENUACAO_LATEX)
        if (eh_bloco_ctx or tok.alinhar_centro or tok.escala_mult > 1.0 or is_script)
        else fator_variacao
    )
    g_ops, adv, g_min_y, g_max_y = _preparar_glifo(
        ctx,
        ch_eff,
        tok.rgb,
        escala_tok,
        tracking_tok,
        vetor=tok.vetor,
        alinhar_centro=(tok.alinhar_centro and eh_bloco_ctx),
        pressao=pressao_state[0],
        fator_variacao=fator_tok,
    )
    ops = [(im_op, rx, ref_y + ry) for im_op, rx, ry in g_ops]
    vis_w, min_y, max_y = _medir_bounds_ops(ops, adv)
    if not ops:
        min_y, max_y = ref_y + g_min_y, ref_y + g_max_y
    return ops, adv, vis_w, min_y, max_y, eh_alto


def _preparar_itens(
    ctx: RenderItemContext,
    tokens_seq: tuple[RenderItem, ...] | list[RenderItem],
    escala_base: float,
    eh_bloco_ctx: bool,
    pressao_state: list[float],
    fator_variacao: float = 1.0,
    parent_hl_rgb: tuple[int, int, int] | None = None,
    parent_underline: bool = False,
    parent_strikethrough: bool = False,
) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float]:
    """Prepara sequencia de RenderItems relativos a x=0, y=0."""
    ops: list[tuple[Image.Image, float, float]] = []
    sub_meta: list[
        tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
    ] = []
    cursor = 0.0
    min_y = 0.0
    max_y = 0.0
    max_ink_x = 0.0
    tem_ink = False
    prev_alto = False
    prev_tok: RenderItem | None = None
    prev_ops: list[tuple[Any, float, float]] = []
    tracking_line = ctx.base_tracking * (escala_base / ctx.escala)

    for tok in tokens_seq:
        i_ops, adv, _, _, _, eh_alto = _preparar_item(
            ctx,
            tok,
            escala_base,
            eh_bloco_ctx,
            pressao_state,
            prev_alto=prev_alto,
            fator_variacao=fator_variacao,
            parent_hl_rgb=parent_hl_rgb,
            parent_underline=parent_underline,
            parent_strikethrough=parent_strikethrough,
        )
        if (
            not eh_bloco_ctx
            and prev_tok is not None
            and type(prev_tok) is RenderToken
            and type(tok) is RenderToken
            and prev_tok.modo == "normal"
            and tok.modo == "normal"
            and not prev_tok.alinhar_centro
            and not tok.alinhar_centro
            and prev_tok.escala_mult == 1.0
            and tok.escala_mult == 1.0
            and prev_tok.char not in (" ", "\t")
            and tok.char not in (" ", "\t")
            and prev_ops
            and i_ops
        ):
            p0 = prev_ops[0][0]
            c0 = i_ops[0][0]
            r_prev = getattr(p0, "contour_right", None)
            l_curr = getattr(c0, "contour_left", None)
            if r_prev is not None and l_curr is not None:
                w_prev = float(getattr(p0, "scaled_w", 0.0) or p0.width)
                w_curr = float(getattr(c0, "scaled_w", 0.0) or c0.width)
                kern = _calcular_kerning_contorno(
                    r_prev,
                    l_curr,
                    w_prev,
                    w_curr,
                    ctx.cell_height_px * escala_base,
                    tracking_line,
                )
                if kern < 0.0:
                    old_tok, old_cx, old_adv, old_ops = sub_meta[-1]
                    new_adv = max(1.0, old_adv + kern)
                    delta = new_adv - old_adv
                    sub_meta[-1] = (old_tok, old_cx, new_adv, old_ops)
                    cursor = max(old_cx + new_adv, cursor + delta)
        sub_meta.append((tok, cursor, adv, i_ops))
        cursor += adv
        prev_alto = eh_alto
        prev_tok = tok
        prev_ops = i_ops

    for _, cx_op, _, i_ops in sub_meta:
        for im_op, rx, ry in i_ops:
            px_x = cx_op + rx
            ops.append((im_op, px_x, ry))
            if not tem_ink:
                min_y = ry
                max_y = ry + im_op.height
                tem_ink = True
            else:
                min_y = min(min_y, ry)
                max_y = max(max_y, ry + im_op.height)
            max_ink_x = max(max_ink_x, px_x + im_op.width)

    visual_w = max_ink_x if tem_ink else cursor

    has_inner_deco = any(
        (
            getattr(t, "highlight_rgb", None) is not None
            and getattr(t, "highlight_rgb", None) != parent_hl_rgb
        )
        or (bool(getattr(t, "underline", False)) and not parent_underline)
        or (bool(getattr(t, "strikethrough", False)) and not parent_strikethrough)
        for t, _, _, _ in sub_meta
    )
    if has_inner_deco:
        fator_rel_d = escala_base / ctx.escala
        base_y_deco = (0.27 * ctx.line_height_px * fator_rel_d) if eh_bloco_ctx else 0.0
        hl_ops_sub: list[tuple[Image.Image, float, float]] = []
        hl_runs_sub = ctx._render_decorations_runs(
            sub_meta,
            lambda t: (
                getattr(t, "highlight_rgb", None) is not None
                and getattr(t, "highlight_rgb", None) != parent_hl_rgb
            ),
            lambda t: getattr(t, "highlight_rgb", None),
        )
        for hl_rgb, hx0, hx1, h_min_y, h_max_y in hl_runs_sub:
            if hl_rgb is None or hx1 <= hx0:
                continue
            band_top = min(
                h_min_y - 2.0 * ctx.dpi_scale,
                base_y_deco - ctx.cell_height_px * 0.44 * escala_base,
            )
            band_bot = max(
                h_max_y + 1.0 * ctx.dpi_scale,
                base_y_deco + ctx.cell_height_px * 0.08 * escala_base,
            )
            band_h = max(14.0, band_bot - band_top)
            rgb_u8, alpha_u8, h_ox, h_oy = ctx._criar_patch_marca_texto(
                hx1 - hx0,
                band_h,
                hl_rgb,
                escala_base,
                ctx.rng,
                ritmo_humano=ctx.ritmo_humano,
            )
            hl_rgba = np.empty((rgb_u8.shape[0], rgb_u8.shape[1], 4), dtype=np.uint8)
            hl_rgba[:, :, :3] = rgb_u8
            hl_rgba[:, :, 3] = alpha_u8
            hl_ops_sub.append(
                (Image.fromarray(hl_rgba, mode="RGBA"), hx0 + h_ox, band_top + h_oy)
            )

        fg_ops_sub: list[tuple[Image.Image, float, float]] = []
        if not parent_underline:
            ul_runs_sub = ctx._render_decorations_runs(
                sub_meta,
                lambda t: bool(getattr(t, "underline", False)),
                lambda t: t.rgb,
            )
            ul_offset_y = base_y_deco + max(
                4.0 * ctx.dpi_scale, ctx.cell_height_px * 0.09 * escala_base
            )
            sw_deco_kwargs = (
                {"stroke_width_px": ctx.stroke_width_px}
                if ctx.stroke_width_px is not None
                else {}
            )
            for u_rgb, ux0, ux1, _, u_max_y in ul_runs_sub:
                if ux1 <= ux0:
                    continue
                u_y = max(ul_offset_y, u_max_y + 3.0 * ctx.dpi_scale)
                u_patch, u_ox, u_oy = ctx._criar_patch_sublinhado(
                    ux1 - ux0,
                    u_rgb,
                    escala_base,
                    ctx.rng,
                    ritmo_humano=ctx.ritmo_humano,
                    **sw_deco_kwargs,
                )
                fg_ops_sub.append((u_patch, ux0 + u_ox, u_y + u_oy))

        if not parent_strikethrough:
            sw_st_kwargs = (
                {"stroke_width_px": ctx.stroke_width_px}
                if ctx.stroke_width_px is not None
                else {}
            )
            st_runs_sub = ctx._render_decorations_runs(
                sub_meta,
                lambda t: bool(getattr(t, "strikethrough", False)),
                lambda t: t.rgb,
            )
            for s_rgb, sx0, sx1, s_min_y, s_max_y in st_runs_sub:
                if sx1 <= sx0:
                    continue
                has_tall_sub = any(
                    (
                        isinstance(
                            tok,
                            (
                                FractionToken,
                                TallOpToken,
                                SqrtToken,
                                MatrixToken,
                                CasesToken,
                                AlignedToken,
                                BoxedToken,
                            ),
                        )
                        or (
                            isinstance(tok, RenderToken)
                            and tok.alinhar_centro
                            and tok.escala_mult > 1.0
                        )
                    )
                    for tok, cx, adv, _ in sub_meta
                    if bool(getattr(tok, "strikethrough", False))
                    and not ctx._item_is_blank_space(tok)
                    and tok.rgb == s_rgb
                    and (cx + max(adv, 1.0)) >= (sx0 - 1.0)
                    and cx <= (sx1 + 1.0)
                )
                is_tall_sub_span = (
                    s_max_y - s_min_y
                ) > ctx.cell_height_px * 0.72 * escala_base
                if (has_tall_sub or is_tall_sub_span) and s_max_y > s_min_y:
                    st_offset_y = (s_min_y + s_max_y) * 0.5
                else:
                    st_offset_y = base_y_deco - max(
                        3.0 * ctx.dpi_scale,
                        min(
                            max(0.0, base_y_deco - s_min_y) * 0.35
                            if s_min_y < base_y_deco - 2.0
                            else ctx.cell_height_px * 0.13 * escala_base,
                            ctx.cell_height_px * 0.20 * escala_base,
                        ),
                    )
                s_patch, s_ox, s_oy = ctx._criar_patch_rasura(
                    sx1 - sx0,
                    s_rgb,
                    escala_base,
                    ctx.rng,
                    ritmo_humano=ctx.ritmo_humano,
                    **sw_st_kwargs,
                )
                fg_ops_sub.append((s_patch, sx0 + s_ox, st_offset_y + s_oy))

        if hl_ops_sub or fg_ops_sub:
            ops = hl_ops_sub + ops + fg_ops_sub

    return ops, cursor, visual_w, min_y, max_y
