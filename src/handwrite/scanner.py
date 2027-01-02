"""Acabamento visual de folha escaneada (papel, textura, multiply e micro-rotacao)."""

from __future__ import annotations

import hashlib
import math
import random
import statistics
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from handwrite.paper import (
    DOCUMENT_EXPORT_DPI,
    MARGIN_BOTTOM_PX,
    MARGIN_LEFT_PX,
    MM_PER_INCH,
    PAGE_H_PX,
    PAGE_W_PX,
)

VALID_FINISH_MODES: tuple[str, ...] = (
    "clean",
    "flat_scanner",
    "desk_photo",
)


def resolver_finish_mode(finish_mode: str | None, modo_escaneado: bool) -> str:
    """Resolve o modo de acabamento mantendo retrocompatibilidade com modo_escaneado."""
    if isinstance(finish_mode, str):
        norm = finish_mode.strip().lower()
        if norm in VALID_FINISH_MODES:
            return norm
    return "flat_scanner" if bool(modo_escaneado) else "clean"

_OPENCV_MAX_DIM = 32767
_IMMERKAER_K = np.array(
    [[1.0, -2.0, 1.0], [-2.0, 4.0, -2.0], [1.0, -2.0, 1.0]],
    dtype=np.float32,
)
_OPTICS_K3 = np.ones((3, 3), dtype=np.uint8)
_OPTICS_K5 = np.ones((5, 5), dtype=np.uint8)
_STD_NORM_QUANTILES_F32: np.ndarray = np.array(
    [statistics.NormalDist(0.0, 1.0).inv_cdf((i + 0.5) / 256.0) for i in range(256)],
    dtype=np.float32,
)
_STD_NORM_QUANTILES_F32.flags.writeable = False


@dataclass(frozen=True)
class OpticaPaginaBase:
    """Metricas opticas estimadas uma unica vez para a pagina base de um documento."""

    laplacian_var: float
    blur_sigma: float
    black_point: int
    noise_sigma: float
    source_dpi: int = DOCUMENT_EXPORT_DPI

    def __getitem__(self, key: str) -> Any:
        try:
            return getattr(self, key)
        except AttributeError as exc:
            raise KeyError(key) from exc

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


def _u8_percentile(arr_u8: np.ndarray, q: float) -> float:
    """Calcula percentil exato rapido para arrays uint8 via bincount."""
    flat = arr_u8.ravel()
    total = int(flat.size)
    if total == 0:
        return 0.0
    hist = np.bincount(flat, minlength=256)
    cdf = np.cumsum(hist)
    target = max(1.0, min(float(total), (float(q) / 100.0) * float(total)))
    return float(np.searchsorted(cdf, target, side="left"))


def _subamostrar_1d(arr: np.ndarray, max_samples: int = 32768) -> np.ndarray:
    size = int(arr.size)
    if size <= max_samples:
        return arr
    step = max(1, size // max_samples)
    return arr[::step]


def analisar_optica_pagina_base(
    page_rgb_or_img: Image.Image | np.ndarray,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> OpticaPaginaBase:
    """Estima nitidez/PSF, ponto de preto real e piso de ruido da pagina base."""
    src_dpi = max(36, int(dpi))
    if isinstance(page_rgb_or_img, np.ndarray):
        arr = page_rgb_or_img
    elif isinstance(page_rgb_or_img, Image.Image):
        if page_rgb_or_img.mode in ("RGB", "RGBA", "L"):
            arr = np.asarray(page_rgb_or_img, dtype=np.uint8)
        else:
            conv = page_rgb_or_img.convert("RGB")
            try:
                arr = np.array(conv, dtype=np.uint8, copy=True)
            finally:
                conv.close()
    else:
        raise TypeError("page_rgb_or_img deve ser PIL.Image ou numpy.ndarray.")

    if arr.ndim < 2:
        return OpticaPaginaBase(0.0, 0.0, 0, 0.0, src_dpi)
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h < 8 or w < 8:
        return OpticaPaginaBase(0.0, 0.0, 0, 0.0, src_dpi)

    is_color = arr.ndim == 3 and arr.shape[2] >= 3
    if h * w <= 900_000:
        content_tiles: list[tuple[int, int, int, int]] = [(0, h, 0, w)]
        bg_tiles: list[tuple[int, int, int, int]] = [(0, h, 0, w)]
    else:
        stride = max(2, int(round(max(h, w) / 700.0)))
        small = np.ascontiguousarray(
            arr[::stride, ::stride, 1] if is_color else arr[::stride, ::stride]
        )
        gh, gw = 8, 4
        sh, sw = int(small.shape[0]), int(small.shape[1])
        sch = max(1, sh // gh)
        scw = max(1, sw // gw)
        ch = max(1, h // gh)
        cw = max(1, w // gw)
        t_scores: list[tuple[float, int, int, int, int]] = []
        b_scores: list[tuple[int, float, int, int, int, int]] = []
        for r in range(gh):
            sy0 = r * sch
            sy1 = sh if r == gh - 1 else (r + 1) * sch
            ry0_cell = r * ch
            ry1_cell = h if r == gh - 1 else (r + 1) * ch
            for col in range(gw):
                sx0 = col * scw
                sx1 = sw if col == gw - 1 else (col + 1) * scw
                rx0_cell = col * cw
                rx1_cell = w if col == gw - 1 else (col + 1) * cw
                blk = small[sy0:sy1, sx0:sx1]
                if blk.size == 0:
                    continue
                lo = int(blk.min())
                hi = int(blk.max())
                mean = float(blk.mean())
                ctr = hi - lo
                if ctr >= 25:
                    idx_min = int(np.argmin(blk))
                    by, bx = divmod(idx_min, int(blk.shape[1]))
                    cy = min(h - 1, (sy0 + by) * stride)
                    cx = min(w - 1, (sx0 + bx) * stride)
                    ty0 = max(0, min(h - 384, cy - 192)) if h > 384 else 0
                    ty1 = min(h, ty0 + 384)
                    tx0 = max(0, min(w - 384, cx - 192)) if w > 384 else 0
                    tx1 = min(w, tx0 + 384)
                    t_scores.append((float(ctr) * (255.0 - float(lo)), ty0, ty1, tx0, tx1))
                if mean >= 165.0:
                    my = (ry0_cell + ry1_cell) // 2
                    mx = (rx0_cell + rx1_cell) // 2
                    half_b = 128
                    by0 = max(0, min(h - 2 * half_b, my - half_b)) if h > 2 * half_b else 0
                    by1 = min(h, by0 + 2 * half_b)
                    bx0 = max(0, min(w - 2 * half_b, mx - half_b)) if w > 2 * half_b else 0
                    bx1 = min(w, bx0 + 2 * half_b)
                    b_scores.append((ctr, -mean, by0, by1, bx0, bx1))
        t_scores.sort(reverse=True)
        b_scores.sort()
        content_tiles = [(y0, y1, x0, x1) for _, y0, y1, x0, x1 in t_scores[:4]]
        bg_tiles = [(y0, y1, x0, x1) for _, _, y0, y1, x0, x1 in b_scores[:4]]
        if not content_tiles:
            content_tiles = [(0, min(h, 384), 0, min(w, 384))]
        if not bg_tiles:
            bg_tiles = content_tiles[:2]

    def _tile_to_gray_and_green(tile: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if tile.ndim == 2:
            return tile, tile
        if tile.shape[2] >= 3:
            g_tile = cv2.cvtColor(tile[:, :, :3], cv2.COLOR_RGB2GRAY)
            return g_tile, tile[:, :, 1]
        return tile[:, :, 0], tile[:, :, 0]

    bg_vals: list[np.ndarray] = []
    imm_gr_vals: list[np.ndarray] = []
    imm_gy_vals: list[np.ndarray] = []
    for y0, y1, x0, x1 in bg_tiles:
        tile = arr[y0:y1, x0:x1]
        if tile.shape[0] < 8 or tile.shape[1] < 8:
            continue
        g_tile, gr_tile = _tile_to_gray_and_green(tile)
        bg_vals.append(g_tile[::2, ::2].ravel())
        mgrad = cv2.dilate(g_tile, _OPTICS_K3) - cv2.erode(g_tile, _OPTICS_K3)
        wref_t = _u8_percentile(g_tile[::2, ::2], 90.0)
        bmask = (g_tile >= max(150.0, wref_t - 25.0)) & (mgrad <= 28)
        bmask[:2, :] = False
        bmask[-2:, :] = False
        bmask[:, :2] = False
        bmask[:, -2:] = False
        if int(np.count_nonzero(bmask)) >= 64:
            imm_gr = cv2.filter2D(gr_tile.astype(np.float32), cv2.CV_32F, _IMMERKAER_K)
            imm_gy = (
                imm_gr
                if gr_tile is g_tile
                else cv2.filter2D(g_tile.astype(np.float32), cv2.CV_32F, _IMMERKAER_K)
            )
            imm_gr_vals.append(_subamostrar_1d(np.abs(imm_gr[bmask]), 8192))
            imm_gy_vals.append(_subamostrar_1d(np.abs(imm_gy[bmask]), 8192))

    white_ref = _u8_percentile(np.concatenate(bg_vals), 90.0) if bg_vals else 255.0
    if imm_gr_vals:
        noise_ch = float(
            1.4826 * float(np.median(_subamostrar_1d(np.concatenate(imm_gr_vals)))) / 6.0
        )
        noise_gray = float(
            1.4826 * float(np.median(_subamostrar_1d(np.concatenate(imm_gy_vals)))) / 6.0
        )
    else:
        noise_ch = 0.0
        noise_gray = 0.0
    noise_sigma = 0.0 if noise_ch < 1.5 else round(min(12.0, noise_ch), 3)

    if white_ref < 150.0:
        return OpticaPaginaBase(0.0, 0.0, 0, noise_sigma, src_dpi)

    dark_thr = min(185.0, white_ref - max(35.0, 4.0 * noise_gray))
    dark_vals: list[np.ndarray] = []
    lap_vals: list[np.ndarray] = []
    for y0, y1, x0, x1 in content_tiles:
        tile = arr[y0:y1, x0:x1]
        if tile.shape[0] < 8 or tile.shape[1] < 8:
            continue
        g_tile, _ = _tile_to_gray_and_green(tile)
        dmask = g_tile < dark_thr
        if int(np.count_nonzero(dmask)) < 16:
            continue
        dark_vals.append(g_tile[dmask])
        dm_u8 = dmask.astype(np.uint8)
        emask = (cv2.dilate(dm_u8, _OPTICS_K5) > 0) & (
            cv2.erode(dm_u8, _OPTICS_K3) == 0
        )
        emask[:2, :] = False
        emask[-2:, :] = False
        emask[:, :2] = False
        emask[:, -2:] = False
        if int(np.count_nonzero(emask)) >= 32:
            lap1 = cv2.Laplacian(g_tile.astype(np.float32), cv2.CV_32F, ksize=1)
            lap_vals.append(lap1[emask])

    if dark_vals:
        all_dark = np.concatenate(dark_vals)
        bp_raw = _u8_percentile(all_dark, 3.0) if all_dark.size >= 30 else 0.0
        black_point = 0 if bp_raw <= 10.0 else int(min(65, round(bp_raw)))
    else:
        black_point = 0

    lv_clean = 0.0
    blur_sigma = 0.0
    if lap_vals:
        all_lap = np.concatenate(lap_vals)
        if all_lap.size >= 32:
            lv = float(np.var(all_lap))
            lv_clean = max(lv * 0.10, lv - 20.0 * noise_gray * noise_gray) if lv > 0.0 else 0.0
            if noise_gray > 0.5 and lv <= 22.0 * noise_gray * noise_gray:
                lv_clean = max(1.0, lv - 18.0 * noise_gray * noise_gray)
            contrast = max(30.0, white_ref - float(black_point))
            lv_norm = lv_clean / (contrast * contrast)
            ref_ln = 0.20
            if lv_norm < ref_ln:
                blur_sigma = min(
                    1.8,
                    max(0.0, 0.42 * math.log(ref_ln / max(lv_norm, 1e-4))),
                )
                if blur_sigma < 0.08:
                    blur_sigma = 0.0
            if (
                white_ref >= 253.0
                and noise_sigma == 0.0
                and blur_sigma == 0.0
                and black_point <= 22
            ):
                black_point = 0

    return OpticaPaginaBase(
        laplacian_var=round(lv_clean, 2),
        blur_sigma=round(blur_sigma, 4),
        black_point=black_point,
        noise_sigma=noise_sigma,
        source_dpi=src_dpi,
    )


def _derivar_page_rng_scanner(rng: random.Random, page_index: int) -> random.Random:
    """Deriva RNG deterministico por (estado do rng, page_index)."""
    base_token = rng.randrange(0, 2**64)
    h = hashlib.blake2b(digest_size=8)
    h.update(base_token.to_bytes(8, "big"))
    h.update(b"|scan_page_opt|")
    h.update(int(page_index).to_bytes(8, "big", signed=True))
    return random.Random(int.from_bytes(h.digest(), "big"))


def _derivar_page_rng_desk(rng: random.Random, page_index: int) -> random.Random:
    """Deriva RNG deterministico para o acabamento foto na mesa."""
    base_token = rng.randrange(0, 2**64)
    h = hashlib.blake2b(digest_size=8)
    h.update(base_token.to_bytes(8, "big"))
    h.update(b"|desk_photo_opt|")
    h.update(int(page_index).to_bytes(8, "big", signed=True))
    return random.Random(int.from_bytes(h.digest(), "big"))


def _compor_tinta_rgba_em_papel_rgb(
    paper_rgb: np.ndarray,
    ink_rgba: np.ndarray,
    *,
    absorb_blur: bool = False,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> np.ndarray:
    """Compoe camada RGBA de tinta sobre papel RGB (multiply com fallback source_over para tinta clara)."""
    h, w = int(paper_rgb.shape[0]), int(paper_rgb.shape[1])
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    ink_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    ink_sigma = max(0.10, 0.45 * dpi_scale)
    ink_margin = (ink_k // 2) + 1 if absorb_blur else 1

    ink_bbox = _encontrar_bbox_alfa(ink_rgba[:, :, 3], ink_margin)
    if ink_bbox is None:
        return paper_rgb

    ry0, ry1, rx0, rx1 = ink_bbox
    ink_roi = ink_rgba[ry0:ry1, rx0:rx1]
    paper_roi = paper_rgb[ry0:ry1, rx0:rx1]
    a_roi = ink_roi[:, :, 3]
    nz = a_roi > 0
    if not np.any(nz):
        return paper_rgb

    # Detecta pixels de tinta clara (ou tinta clara sobre papel escuro) para preservar via source_over.
    rgb_ink_u16 = ink_roi[:, :, :3].astype(np.uint16)
    ink_lum = (
        rgb_ink_u16[:, :, 0] * np.uint16(54)
        + rgb_ink_u16[:, :, 1] * np.uint16(183)
        + rgb_ink_u16[:, :, 2] * np.uint16(19)
    ) >> np.uint16(8)
    has_light_ink = bool(np.any((ink_lum >= np.uint16(215)) & nz))
    if not has_light_ink and bool(np.any((ink_lum > np.uint16(140)) & nz)):
        paper_roi_u16 = paper_roi.astype(np.uint16)
        paper_lum = (
            paper_roi_u16[:, :, 0] * np.uint16(54)
            + paper_roi_u16[:, :, 1] * np.uint16(183)
            + paper_roi_u16[:, :, 2] * np.uint16(19)
        ) >> np.uint16(8)
        has_light_ink = bool(
            np.any((ink_lum > np.uint16(140)) & (paper_lum < np.uint16(128)) & nz)
        )

    if not has_light_ink:
        if oversize:
            inv_rgb = np.uint16(255) - rgb_ink_u16
            a16 = a_roi[:, :, None].astype(np.uint16)
            abs_u16 = (inv_rgb * a16 + np.uint16(127)) // np.uint16(255)
            trans_u16 = np.uint16(255) - abs_u16
            paper_rgb[ry0:ry1, rx0:rx1] = (
                (paper_roi.astype(np.uint16) * trans_u16 + np.uint16(127)) // np.uint16(255)
            ).astype(np.uint8)
        else:
            inv_rgb = cv2.bitwise_not(ink_roi[:, :, :3])
            alpha_3 = cv2.cvtColor(a_roi, cv2.COLOR_GRAY2RGB)
            abs_u8 = cv2.multiply(inv_rgb, alpha_3, scale=1.0 / 255.0)
            if absorb_blur:
                abs_blur_u8 = cv2.GaussianBlur(abs_u8, (ink_k, ink_k), ink_sigma)
                abs_u8 = cv2.addWeighted(abs_u8, 0.75, abs_blur_u8, 0.25, 0.0)
            trans_u8 = cv2.bitwise_not(abs_u8)
            paper_rgb[ry0:ry1, rx0:rx1] = cv2.multiply(
                paper_roi, trans_u8, scale=1.0 / 255.0
            )
        return paper_rgb

    # Caminho misto: multiply para tintas escuras e source_over para tintas claras/brancas.
    a16 = a_roi[:, :, None].astype(np.uint16)
    p16 = paper_roi.astype(np.uint16)
    abs_u16 = ((np.uint16(255) - rgb_ink_u16) * a16 + np.uint16(127)) // np.uint16(255)
    mul_rgb = (p16 * (np.uint16(255) - abs_u16) + np.uint16(127)) // np.uint16(255)
    so_rgb = (
        rgb_ink_u16 * a16 + p16 * (np.uint16(255) - a16) + np.uint16(127)
    ) // np.uint16(255)
    p_lum = (
        p16[:, :, 0] * np.uint16(54)
        + p16[:, :, 1] * np.uint16(183)
        + p16[:, :, 2] * np.uint16(19)
    ) >> np.uint16(8)
    use_so = (ink_lum >= np.uint16(215)) | (
        (ink_lum > np.uint16(140)) & (p_lum < np.uint16(128))
    )
    paper_rgb[ry0:ry1, rx0:rx1] = np.where(use_so[:, :, None], so_rgb, mul_rgb).astype(
        np.uint8
    )
    return paper_rgb


def _gerar_campo_iluminacao_scanner(
    lo_w: int,
    lo_h: int,
    page_index: int,
    page_rng: random.Random,
    *,
    attenuation: float = 1.0,
) -> tuple[np.ndarray, tuple[float, float, float]]:
    """Gera campo multiplicativo (gradiente + vinheta + lombada alternada) em baixa resolucao."""
    u = np.linspace(-1.0, 1.0, lo_w, dtype=np.float32)[None, :]
    v = np.linspace(-1.0, 1.0, lo_h, dtype=np.float32)[:, None]

    angle = page_rng.uniform(0.0, math.tau)
    g_str = np.float32(page_rng.uniform(0.010, 0.020) * attenuation)
    dir_f = np.float32(1.0) + g_str * (
        u * np.float32(math.cos(angle)) + v * np.float32(math.sin(angle))
    )

    r2 = np.float32(0.5) * (u * u + v * v)
    v_str = np.float32(page_rng.uniform(0.016, 0.034) * attenuation)
    vig_f = np.float32(1.0) - v_str * r2

    if int(page_index) % 2 == 1:
        x_edge = np.linspace(0.0, 1.0, lo_w, dtype=np.float32)[None, :]
    else:
        x_edge = np.linspace(1.0, 0.0, lo_w, dtype=np.float32)[None, :]
    spine_w = np.float32(page_rng.uniform(0.065, 0.105))
    spine_str = np.float32(page_rng.uniform(0.022, 0.038) * attenuation)
    spine_f = np.float32(1.0) - spine_str * np.exp(-x_edge / spine_w)

    illum_lo = np.clip(dir_f * vig_f * spine_f, np.float32(0.85), np.float32(1.03))
    dt = (
        page_rng.uniform(-2.0, 2.0),
        page_rng.uniform(-2.0, 2.0),
        page_rng.uniform(-2.0, 2.0),
    )
    return illum_lo, dt


def _encontrar_bbox_alfa(
    alpha_u8: np.ndarray,
    margin: int,
) -> tuple[int, int, int, int] | None:
    """Retorna (y0, y1, x0, x1) da regiao nao-zero expandida por margin, ou None."""
    h, w = int(alpha_u8.shape[0]), int(alpha_u8.shape[1])
    row_any = np.any(alpha_u8, axis=1)
    if not np.any(row_any):
        return None
    rows_nz = np.flatnonzero(row_any)
    ry0 = max(0, int(rows_nz[0]) - margin)
    ry1 = min(h, int(rows_nz[-1]) + margin + 1)
    col_any = np.any(alpha_u8[ry0:ry1], axis=0)
    cols_nz = np.flatnonzero(col_any)
    rx0 = max(0, int(cols_nz[0]) - margin)
    rx1 = min(w, int(cols_nz[-1]) + margin + 1)
    return ry0, ry1, rx0, rx1


def _finalizar_pagina_escaneada(
    camada_tinta: Image.Image | np.ndarray,
    pauta: bool,
    first_baseline_y: float,
    line_height_px: float,
    can_w: int,
    can_h: int,
    rng: random.Random,
    fundo_base: Image.Image | None = None,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
    margin_left_px: float | None = None,
    margin_bottom_px: float | None = None,
    page_index: int = 0,
    paper_style: str | None = None,
    fold_mode: str = "none",
    paper_seed: int | None = None,
) -> Image.Image:
    """Compoe papel off-white (ou procedural/personalizado), pauta, tinta multiply, dobras, iluminacao e textura."""
    page_rng = _derivar_page_rng_scanner(rng, int(page_index))
    oversize = can_w >= _OPENCV_MAX_DIM or can_h >= _OPENCV_MAX_DIM
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    line_w = max(1, int(round(2.0 * dpi_scale)))
    pauta_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    pauta_sigma = max(0.15, 0.8 * dpi_scale)

    sx = can_w / float(PAGE_W_PX)
    sy = can_h / float(PAGE_H_PX)
    margin_bottom = (
        float(margin_bottom_px)
        if margin_bottom_px is not None
        else float(MARGIN_BOTTOM_PX) * sy
    )
    if margin_left_px is not None:
        x_start = max(12, int(round(float(margin_left_px) * 0.4)))
        x_end = max(x_start + 1, can_w - x_start)
        margin_x = max(12, int(round(float(margin_left_px) - 20.0)))
    else:
        x_start = int(round(120 * sx))
        x_end = can_w - int(round(120 * sx))
        margin_x = int(round((MARGIN_LEFT_PX - 20) * sx))

    lo_w = min(96, max(2, can_w))
    lo_h = min(96, max(2, can_h))

    proc_paper_u8: np.ndarray | None = None
    if fundo_base is None and paper_style is not None and str(paper_style).strip():
        from handwrite.paper_styles import gerar_papel_procedural, normalizar_paper_style

        resolved_style = normalizar_paper_style(paper_style, pauta=pauta)
        if resolved_style in ("ruled", "blank"):
            pauta = resolved_style == "ruled"
        else:
            dpi_eff = max(36, int(dpi))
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
            proc_paper_u8 = gerar_papel_procedural(
                resolved_style,
                can_w,
                can_h,
                dpi=dpi_eff,
                seed=paper_seed,
                page_index=int(page_index),
                first_baseline_y=float(first_baseline_y),
                line_height_px=float(line_height_px),
                margem_esq_mm=m_esq_mm,
                margem_inf_mm=m_inf_mm,
                rgba=False,
            )

    if fundo_base is not None or proc_paper_u8 is not None:
        if fundo_base is not None:
            base_rgb = fundo_base.convert("RGB")
            try:
                if base_rgb.size != (can_w, can_h):
                    resized_base = base_rgb.resize(
                        (can_w, can_h), resample=Image.Resampling.LANCZOS
                    )
                    base_rgb.close()
                    base_rgb = resized_base
                paper_u8 = np.array(base_rgb, dtype=np.uint8, copy=True)
            finally:
                base_rgb.close()
        else:
            assert proc_paper_u8 is not None
            paper_u8 = proc_paper_u8
        borda = max(4, min(20, can_w // 100, can_h // 100))
        amostras = np.concatenate(
            [
                paper_u8[:borda, :, :].reshape(-1, 3),
                paper_u8[-borda:, :, :].reshape(-1, 3),
                paper_u8[:, :borda, :].reshape(-1, 3),
                paper_u8[:, -borda:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        med = np.median(amostras, axis=0)
        del amostras
        border_value = (int(round(med[0])), int(round(med[1])), int(round(med[2])))

        illum_lo, dt = _gerar_campo_iluminacao_scanner(
            lo_w, lo_h, page_index, page_rng, attenuation=0.75
        )
        illum_rgb_lo = np.empty((lo_h, lo_w, 3), dtype=np.uint8)
        for ch_idx, dt_c in enumerate(dt):
            scale_c = np.float32(240.0 * (1.0 + dt_c / 245.0))
            illum_rgb_lo[:, :, ch_idx] = np.clip(
                np.rint(illum_lo * scale_c), 170, 255
            ).astype(np.uint8)
        del illum_lo

        if oversize:
            ilo_pil = Image.fromarray(illum_rgb_lo, mode="RGB")
            del illum_rgb_lo
            try:
                i_up_pil = ilo_pil.resize(
                    (can_w, can_h), resample=Image.Resampling.BILINEAR
                )
                try:
                    illum_rgb_u8 = np.asarray(i_up_pil, dtype=np.uint8)
                    paper_u8 = np.clip(
                        (
                            paper_u8.astype(np.uint16)
                            * illum_rgb_u8.astype(np.uint16)
                            + np.uint16(120)
                        )
                        // np.uint16(240),
                        0,
                        255,
                    ).astype(np.uint8)
                finally:
                    i_up_pil.close()
            finally:
                ilo_pil.close()
        else:
            illum_rgb_u8 = cv2.resize(
                illum_rgb_lo, (can_w, can_h), interpolation=cv2.INTER_LINEAR
            )
            del illum_rgb_lo
            cv2.multiply(paper_u8, illum_rgb_u8, dst=paper_u8, scale=1.0 / 240.0)
            del illum_rgb_u8
    else:
        illum_lo, dt = _gerar_campo_iluminacao_scanner(
            lo_w, lo_h, page_index, page_rng, attenuation=1.0
        )
        paper_lo = np.empty((lo_h, lo_w, 3), dtype=np.uint8)
        paper_lo[:, :, 0] = np.clip(
            np.rint(illum_lo * np.float32(246.0 + dt[0])), 0, 255
        ).astype(np.uint8)
        paper_lo[:, :, 1] = np.clip(
            np.rint(illum_lo * np.float32(244.0 + dt[1])), 0, 255
        ).astype(np.uint8)
        paper_lo[:, :, 2] = np.clip(
            np.rint(illum_lo * np.float32(239.0 + dt[2])), 0, 255
        ).astype(np.uint8)
        del illum_lo

        if oversize:
            plo_pil = Image.fromarray(paper_lo, mode="RGB")
            del paper_lo
            try:
                p_up_pil = plo_pil.resize((can_w, can_h), resample=Image.Resampling.BILINEAR)
            finally:
                plo_pil.close()
            try:
                if pauta:
                    draw = ImageDraw.Draw(p_up_pil)
                    y = first_baseline_y
                    while y <= can_h - margin_bottom:
                        yi = int(round(y))
                        draw.line(
                            [(x_start, yi), (x_end, yi)],
                            fill=(213, 224, 234),
                            width=line_w,
                        )
                        y += line_height_px
                    draw.line(
                        [(margin_x, 0), (margin_x, can_h)],
                        fill=(234, 194, 198),
                        width=line_w,
                    )
                    blurred_pil = p_up_pil.filter(
                        ImageFilter.GaussianBlur(radius=pauta_sigma)
                    )
                    p_up_pil.close()
                    p_up_pil = blurred_pil
                paper_u8 = np.array(p_up_pil, dtype=np.uint8, copy=True)
            finally:
                p_up_pil.close()
        else:
            paper_u8 = cv2.resize(
                paper_lo, (can_w, can_h), interpolation=cv2.INTER_LINEAR
            )
            del paper_lo
            if pauta:
                y = first_baseline_y
                while y <= can_h - margin_bottom:
                    yi = int(round(y))
                    cv2.line(
                        paper_u8,
                        (x_start, yi),
                        (x_end, yi),
                        (213, 224, 234),
                        thickness=line_w,
                    )
                    y += line_height_px
                cv2.line(
                    paper_u8,
                    (margin_x, 0),
                    (margin_x, can_h),
                    (234, 194, 198),
                    thickness=line_w,
                )
                paper_u8 = cv2.GaussianBlur(paper_u8, (pauta_k, pauta_k), pauta_sigma)
        border_value = (243, 241, 236)

    ink_u8 = (
        camada_tinta
        if isinstance(camada_tinta, np.ndarray)
        else np.asarray(camada_tinta, dtype=np.uint8)
    )
    _compor_tinta_rgba_em_papel_rgb(paper_u8, ink_u8, absorb_blur=True, dpi=dpi)
    del ink_u8

    if fold_mode and str(fold_mode).strip().lower() != "none":
        from handwrite.paper_styles import aplicar_dobras_papel

        paper_u8 = aplicar_dobras_papel(paper_u8, fold_mode, page_rng, dpi=dpi)

    # Micro-rotacao ANTES do grao de fibra/sensor para eliminar cunha solida nos cantos.
    angle_deg = page_rng.uniform(0.08, 0.30) * page_rng.choice((-1.0, 1.0))
    if oversize:
        comp_pil = Image.fromarray(paper_u8, mode="RGB")
        del paper_u8
        try:
            rot_pil = comp_pil.rotate(
                angle_deg,
                resample=Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=border_value,
            )
            try:
                paper_u8 = np.array(rot_pil, dtype=np.uint8, copy=True)
            finally:
                rot_pil.close()
        finally:
            comp_pil.close()
    else:
        matriz = cv2.getRotationMatrix2D((can_w / 2.0, can_h / 2.0), angle_deg, 1.0)
        rotated = cv2.warpAffine(
            paper_u8,
            matriz,
            (can_w, can_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT_101,
        )
        del paper_u8
        paper_u8 = rotated

    np_rng = np.random.default_rng(page_rng.randrange(0, 2**32))
    coarse_div = max(1.0, 4.0 * dpi_scale)
    coarse_h = max(
        8,
        (can_h // 4)
        if int(dpi) == DOCUMENT_EXPORT_DPI
        else int(round(can_h / coarse_div)),
    )
    coarse_w = max(
        8,
        (can_w // 4)
        if int(dpi) == DOCUMENT_EXPORT_DPI
        else int(round(can_w / coarse_div)),
    )
    coarse_std = np.float32((1.0 if fundo_base is not None else 1.4) * dpi_scale)
    coarse_u8 = np.clip(
        np.rint(
            np.float32(128.0)
            + np_rng.standard_normal(size=(coarse_h, coarse_w), dtype=np.float32)
            * coarse_std
        ),
        0,
        255,
    ).astype(np.uint8)
    grao_lim_eff = max(1, int(round((1 if fundo_base is not None else 2) * dpi_scale)))

    if oversize:
        fibra_pil = Image.fromarray(coarse_u8, mode="L")
        del coarse_u8
        try:
            resized_fibra = fibra_pil.resize(
                (can_w, can_h), resample=Image.Resampling.BILINEAR
            )
            fibra_pil.close()
            fibra_pil = resized_fibra
            fibra_u8 = np.array(fibra_pil, dtype=np.uint8, copy=True)
        finally:
            fibra_pil.close()
        delta = fibra_u8.astype(np.int16) - np.int16(128)
        del fibra_u8
        if grao_lim_eff > 0:
            grao = np_rng.integers(
                -grao_lim_eff, grao_lim_eff + 1, size=(can_h, can_w), dtype=np.int16
            )
            delta += grao
            del grao
        paper_u8 = np.clip(
            paper_u8.astype(np.int16) + delta[:, :, None], 0, 255
        ).astype(np.uint8)
        del delta
    else:
        if can_w >= 64 and can_h >= 64:
            half_w = max(8, can_w // 2)
            half_h = max(8, can_h // 2)
            noise_half = cv2.resize(
                coarse_u8, (half_w, half_h), interpolation=cv2.INTER_LINEAR
            )
            del coarse_u8
            if grao_lim_eff > 0:
                grao_u8 = np_rng.integers(
                    0, 2 * grao_lim_eff + 1, size=(half_h, half_w), dtype=np.uint8
                )
                cv2.add(noise_half, grao_u8, dst=noise_half)
                del grao_u8
            fibra_u8 = (
                cv2.resize(noise_half, (can_w, can_h), interpolation=cv2.INTER_LINEAR)
                if (half_w, half_h) != (can_w, can_h)
                else noise_half
            )
            if fibra_u8 is not noise_half:
                del noise_half
        else:
            fibra_u8 = cv2.resize(
                coarse_u8, (can_w, can_h), interpolation=cv2.INTER_LINEAR
            )
            del coarse_u8
            if grao_lim_eff > 0:
                grao_u8 = np_rng.integers(
                    0, 2 * grao_lim_eff + 1, size=(can_h, can_w), dtype=np.uint8
                )
                cv2.add(fibra_u8, grao_u8, dst=fibra_u8)
                del grao_u8
        center = 128 + grao_lim_eff
        pos_u8 = cv2.subtract(fibra_u8, center)
        neg_u8 = cv2.subtract(center, fibra_u8)
        del fibra_u8
        cv2.add(paper_u8, cv2.cvtColor(pos_u8, cv2.COLOR_GRAY2RGB), dst=paper_u8)
        del pos_u8
        cv2.subtract(paper_u8, cv2.cvtColor(neg_u8, cv2.COLOR_GRAY2RGB), dst=paper_u8)
        del neg_u8

    return Image.fromarray(paper_u8, mode="RGB")


def _finalizar_tinta_escaneada(
    camada_tinta: Image.Image,
    rng: random.Random,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> Image.Image:
    """Aplica absorcao e micro-textura organica em uint8 SIMD apenas no bbox de tinta."""
    w, h = camada_tinta.size
    if w <= 0 or h <= 0:
        return camada_tinta.copy()

    src_rgba = camada_tinta if camada_tinta.mode == "RGBA" else camada_tinta.convert("RGBA")
    owns_src = src_rgba is not camada_tinta
    try:
        arr = np.array(src_rgba, dtype=np.uint8, copy=True)
    finally:
        if owns_src:
            src_rgba.close()

    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    ink_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    ink_sigma = max(0.10, 0.38 * dpi_scale)

    ink_bbox = _encontrar_bbox_alfa(arr[:, :, 3], (ink_k // 2) + 1)
    if ink_bbox is None:
        return Image.fromarray(arr, mode="RGBA")

    ry0, ry1, rx0, rx1 = ink_bbox
    alpha_roi = arr[ry0:ry1, rx0:rx1, 3]
    roi_h, roi_w = int(alpha_roi.shape[0]), int(alpha_roi.shape[1])

    if not oversize:
        alpha_blur = cv2.GaussianBlur(alpha_roi, (ink_k, ink_k), ink_sigma)
        alpha_blend = cv2.addWeighted(alpha_roi, 0.85, alpha_blur, 0.15, 0.0)
        del alpha_blur
    else:
        alpha_blend = alpha_roi

    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
    coarse_h = max(4, int(round(roi_h / max(1.0, 3.0 * dpi_scale))))
    coarse_w = max(4, int(round(roi_w / max(1.0, 3.0 * dpi_scale))))
    # Escala uint8 centrada em 128 (~1.0), intervalo [113, 136] ~ [0.88, 1.06]
    tex_lo = np.clip(
        np.rint(
            np.float32(128.0)
            + np_rng.standard_normal(size=(coarse_h, coarse_w), dtype=np.float32)
            * np.float32(128.0 * 0.045)
        ),
        113,
        136,
    ).astype(np.uint8)
    if oversize:
        tex_pil = Image.fromarray(tex_lo, mode="L")
        del tex_lo
        try:
            resized = tex_pil.resize(
                (roi_w, roi_h), resample=Image.Resampling.BILINEAR
            )
            tex_pil.close()
            tex_pil = resized
            tex_u8 = np.array(tex_pil, dtype=np.uint8, copy=True)
        finally:
            tex_pil.close()
        alpha_tex = np.clip(
            (alpha_blend.astype(np.uint16) * tex_u8.astype(np.uint16) + np.uint16(64))
            >> np.uint16(7),
            0,
            255,
        ).astype(np.uint8)
    else:
        tex_u8 = cv2.resize(tex_lo, (roi_w, roi_h), interpolation=cv2.INTER_LINEAR)
        del tex_lo
        alpha_tex = cv2.multiply(alpha_blend, tex_u8, scale=1.0 / 128.0)
    del tex_u8

    # Preserva pixels originalmente transparentes em zero absoluto.
    arr[ry0:ry1, rx0:rx1, 3] = np.where(alpha_roi > 0, alpha_tex, np.uint8(0))
    return Image.fromarray(arr, mode="RGBA")


def _gerar_fundo_mesa_procedural(
    w: int,
    h: int,
    page_rng: random.Random,
    *,
    desk_style: str = "dark_wood",
    light_dir: tuple[float, float] | None = None,
) -> np.ndarray:
    """Gera fundo procedural de mesa (madeira nogueira fBM ou fosco neutro) em baixa resolucao."""
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM
    lo_w = min(496, max(48, w // 5))
    lo_h = min(680, max(48, h // 5))
    np_rng = np.random.default_rng(page_rng.randrange(0, 2**32))

    def _norm_f32(arr: np.ndarray) -> np.ndarray:
        std = float(np.std(arr))
        if std < 1e-6:
            return np.zeros_like(arr, dtype=np.float32)
        return (arr - np.float32(np.mean(arr))) * np.float32(1.0 / std)

    jr = float(page_rng.uniform(-3.0, 3.0))
    jg = float(page_rng.uniform(-3.0, 3.0))
    jb = float(page_rng.uniform(-3.0, 3.0))
    desk_f = np.empty((lo_h, lo_w, 3), dtype=np.float32)

    if str(desk_style or "dark_wood").strip().lower() == "matte_neutral":
        # Superficie fosca estocastica multi-escala (sem ondas periodicas).
        n_broad = np_rng.standard_normal(
            size=(max(6, lo_h // 20), max(6, lo_w // 16)), dtype=np.float32
        )
        n_med = np_rng.standard_normal(
            size=(max(12, lo_h // 6), max(12, lo_w // 6)), dtype=np.float32
        )
        n_fine = np_rng.standard_normal(
            size=(max(24, lo_h // 2), max(24, lo_w // 2)), dtype=np.float32
        )
        broad_up = _norm_f32(
            cv2.resize(n_broad, (lo_w, lo_h), interpolation=cv2.INTER_CUBIC)
        )
        med_up = _norm_f32(
            cv2.resize(n_med, (lo_w, lo_h), interpolation=cv2.INTER_LINEAR)
        )
        fine_up = _norm_f32(
            cv2.resize(n_fine, (lo_w, lo_h), interpolation=cv2.INTER_LINEAR)
        )
        mottle = np.clip(
            np.float32(0.55) * broad_up
            + np.float32(0.30) * med_up
            + np.float32(0.15) * fine_up,
            np.float32(-2.2),
            np.float32(2.2),
        ) * np.float32(1.0 / 2.2)
        desk_f[:, :, 0] = np.float32(50.0 + jr) + mottle * np.float32(7.0)
        desk_f[:, :, 1] = np.float32(53.0 + jg) + mottle * np.float32(7.2)
        desk_f[:, :, 2] = np.float32(58.0 + jb) + mottle * np.float32(7.5)
    else:
        # Madeira nogueira escura fosca por fBM anisotropo multi-escala (zero sin()).
        wx_raw = np_rng.standard_normal(size=(5, 4), dtype=np.float32)
        wy_raw = np_rng.standard_normal(size=(5, 4), dtype=np.float32)
        wx = _norm_f32(cv2.resize(wx_raw, (lo_w, lo_h), interpolation=cv2.INTER_CUBIC))
        wy = _norm_f32(cv2.resize(wy_raw, (lo_w, lo_h), interpolation=cv2.INTER_CUBIC))
        xg = np.arange(lo_w, dtype=np.float32)[None, :]
        yg = np.arange(lo_h, dtype=np.float32)[:, None]
        map_x = xg + wx * np.float32(lo_w * 0.018)
        map_y = yg + wy * np.float32(lo_h * 0.022)

        # Escala 1: variacao tonal macro + tabuas organicas nao-periodicas.
        macro_raw = np_rng.standard_normal(
            size=(max(5, lo_h // 48), max(4, lo_w // 64)), dtype=np.float32
        )
        macro = _norm_f32(
            cv2.resize(macro_raw, (lo_w, lo_h), interpolation=cv2.INTER_CUBIC)
        )

        n_splits = page_rng.choice((2, 3))
        splits = sorted(
            int(round(page_rng.uniform(0.18, 0.84) * lo_h)) for _ in range(n_splits)
        )
        # Mantem espacamento minimo entre juncoes de tabua.
        filtered_splits: list[int] = []
        min_gap = max(16, int(round(lo_h * 0.14)))
        for s_y in splits:
            if not filtered_splits or (s_y - filtered_splits[-1]) >= min_gap:
                filtered_splits.append(s_y)
        plank_1d = np.empty((lo_h, 1), dtype=np.float32)
        prev_y = 0
        for s_y in filtered_splits:
            plank_1d[prev_y:s_y, 0] = np.float32(page_rng.uniform(-0.07, 0.07))
            prev_y = s_y
        plank_1d[prev_y:, 0] = np.float32(page_rng.uniform(-0.07, 0.07))
        for s_y in filtered_splits:
            y0_s = max(0, s_y - 1)
            y1_s = min(lo_h, s_y + 1)
            plank_1d[y0_s:y1_s, 0] -= np.float32(0.06)
        plank_1d = cv2.GaussianBlur(plank_1d, (1, 9), sigmaX=0.0, sigmaY=2.2)
        plank_shift = np.broadcast_to(plank_1d, (lo_h, lo_w))

        # Escala 2: fibras anisotropas medias com distorcao de dominio suave.
        oct_a_raw = np_rng.standard_normal(
            size=(max(28, lo_h // 5), max(5, lo_w // 52)), dtype=np.float32
        )
        oct_b_raw = np_rng.standard_normal(
            size=(max(64, lo_h // 2), max(8, lo_w // 28)), dtype=np.float32
        )
        oct_a = _norm_f32(
            cv2.resize(oct_a_raw, (lo_w, lo_h), interpolation=cv2.INTER_CUBIC)
        )
        oct_b = _norm_f32(
            cv2.resize(oct_b_raw, (lo_w, lo_h), interpolation=cv2.INTER_LINEAR)
        )
        med_base = np.float32(0.62) * oct_a + np.float32(0.38) * oct_b
        med_blur = cv2.GaussianBlur(med_base, (31, 3), sigmaX=9.5, sigmaY=0.7)
        med_fibers = _norm_f32(
            cv2.remap(
                med_blur,
                map_x,
                map_y,
                interpolation=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT_101,
            )
        )

        # Escala 3: fibras finas e micro-poros sutis.
        fine_raw = np_rng.standard_normal(
            size=(lo_h, max(16, lo_w // 12)), dtype=np.float32
        )
        fine_up = cv2.resize(fine_raw, (lo_w, lo_h), interpolation=cv2.INTER_LINEAR)
        fine = _norm_f32(cv2.GaussianBlur(fine_up, (9, 1), sigmaX=2.2, sigmaY=0.0))
        pores = np.clip((-fine - np.float32(1.25)) * np.float32(0.45), 0.0, 1.0)

        tone = np.clip(
            np.float32(0.50)
            + np.float32(0.16) * macro
            + np.float32(0.18) * med_fibers
            + np.float32(0.08) * fine
            - np.float32(0.08) * pores
            + plank_shift,
            np.float32(0.0),
            np.float32(1.0),
        )
        # Paleta nogueira escura fosca (baixa saturacao, contraste contido).
        desk_f[:, :, 0] = np.float32(36.0 + jr) + tone * np.float32(40.0)
        desk_f[:, :, 1] = np.float32(29.0 + jg) + tone * np.float32(32.0)
        desk_f[:, :, 2] = np.float32(24.0 + jb) + tone * np.float32(25.0)

    # Gradiente direcional suave da mesa coerente com a luz da cena.
    if light_dir is not None:
        lx_d, ly_d = float(light_dir[0]), float(light_dir[1])
        u_d = np.linspace(-1.0, 1.0, lo_w, dtype=np.float32)[None, :]
        v_d = np.linspace(-1.0, 1.0, lo_h, dtype=np.float32)[:, None]
        grad_d = np.clip(
            np.float32(1.0)
            + np.float32(0.075) * (u_d * np.float32(lx_d) + v_d * np.float32(ly_d)),
            np.float32(0.88),
            np.float32(1.10),
        )
        desk_f *= grad_d[:, :, None]

    desk_lo = np.clip(np.rint(desk_f), 0, 255).astype(np.uint8)
    # Desfoque optico sutil apenas no tampo da mesa (profundidade de campo natural).
    desk_lo = cv2.GaussianBlur(desk_lo, (5, 5), sigmaX=1.15, sigmaY=1.15)

    if oversize:
        d_pil = Image.fromarray(desk_lo, mode="RGB")
        try:
            d_up = d_pil.resize((w, h), resample=Image.Resampling.BILINEAR)
            try:
                return np.array(d_up, dtype=np.uint8, copy=True)
            finally:
                d_up.close()
        finally:
            d_pil.close()
    return cv2.resize(desk_lo, (w, h), interpolation=cv2.INTER_LINEAR)


def _finalizar_pagina_foto_mesa(
    pagina_rgb: Image.Image | np.ndarray,
    rng: random.Random,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
    page_index: int = 0,
    desk_style: str = "dark_wood",
) -> Image.Image:
    """Compoe acabamento 'Foto de Celular na Mesa' com homografia sutil, sombra em 2 camadas e luz coerente."""
    if isinstance(pagina_rgb, np.ndarray):
        arr_in = np.asarray(pagina_rgb, dtype=np.uint8)
        if arr_in.ndim == 2:
            sheet_u8 = np.repeat(arr_in[:, :, None], 3, axis=2)
        elif arr_in.shape[2] >= 3:
            sheet_u8 = np.ascontiguousarray(arr_in[:, :, :3])
        else:
            raise ValueError("pagina_rgb invalida.")
    elif isinstance(pagina_rgb, Image.Image):
        rgb_pil = pagina_rgb if pagina_rgb.mode == "RGB" else pagina_rgb.convert("RGB")
        owns_pil = rgb_pil is not pagina_rgb
        try:
            sheet_u8 = np.array(rgb_pil, dtype=np.uint8, copy=True)
        finally:
            if owns_pil:
                rgb_pil.close()
    else:
        raise TypeError("pagina_rgb deve ser PIL.Image ou numpy.ndarray.")

    h, w = int(sheet_u8.shape[0]), int(sheet_u8.shape[1])
    if h < 16 or w < 16:
        return Image.fromarray(sheet_u8, mode="RGB")

    page_rng = _derivar_page_rng_desk(rng, int(page_index))
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM
    dpi_eff = max(36.0, float(dpi))
    dpi_scale = dpi_eff / float(DOCUMENT_EXPORT_DPI)
    px_per_mm = dpi_eff / float(MM_PER_INCH)

    # Vetor unico de luz direcional (superior-esquerda ou superior-direita).
    if page_rng.random() < 0.5:
        light_az = math.radians(page_rng.uniform(-148.0, -112.0))
    else:
        light_az = math.radians(page_rng.uniform(-68.0, -32.0))
    lx = math.cos(light_az)
    ly = math.sin(light_az)

    # 1. Fundo procedural de mesa com desfoque optico sutil e gradiente coerente.
    desk_u8 = _gerar_fundo_mesa_procedural(
        w, h, page_rng, desk_style=desk_style, light_dir=(lx, ly)
    )

    # 2. Homografia sutil (inclinacao 1.2°-2.6° + trapezio realista com margens 5.8%-7.4%).
    mx = float(w) * page_rng.uniform(0.058, 0.074)
    my = float(h) * page_rng.uniform(0.058, 0.074)
    base_corners = np.array(
        [
            [mx, my],
            [float(w) - mx, my],
            [float(w) - mx, float(h) - my],
            [mx, float(h) - my],
        ],
        dtype=np.float32,
    )
    keystone_x = float(w) * page_rng.uniform(0.014, 0.028)
    skew_x = float(w) * page_rng.uniform(-0.010, 0.010)
    tilt_y = float(h) * page_rng.uniform(-0.008, 0.008)
    base_corners[0, 0] += keystone_x + skew_x * 0.5
    base_corners[1, 0] -= keystone_x - skew_x * 0.5
    base_corners[0, 1] += tilt_y
    base_corners[1, 1] -= tilt_y
    base_corners[2, 0] += skew_x * 0.35
    base_corners[3, 0] += skew_x * 0.35

    rot_deg = page_rng.uniform(1.2, 2.6) * page_rng.choice((-1.0, 1.0))
    theta = math.radians(rot_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    cx, cy = float(w) * 0.5, float(h) * 0.5
    dx_c = base_corners[:, 0] - cx
    dy_c = base_corners[:, 1] - cy
    dst_pts = np.empty_like(base_corners)
    dst_pts[:, 0] = cx + dx_c * cos_t - dy_c * sin_t
    dst_pts[:, 1] = cy + dx_c * sin_t + dy_c * cos_t

    min_bx, max_bx = float(w) * 0.03, float(w) * 0.97
    min_by, max_by = float(h) * 0.03, float(h) * 0.97
    dst_pts[:, 0] = np.clip(dst_pts[:, 0], min_bx, max_bx)
    dst_pts[:, 1] = np.clip(dst_pts[:, 1], min_by, max_by)

    if not oversize:
        src_pts = np.array(
            [
                [0.0, 0.0],
                [float(w - 1), 0.0],
                [float(w - 1), float(h - 1)],
                [0.0, float(h - 1)],
            ],
            dtype=np.float32,
        )
        homog = cv2.getPerspectiveTransform(src_pts, dst_pts)
        sheet_warped = cv2.warpPerspective(
            sheet_u8,
            homog,
            (w, h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

        # Mascara anti-aliased exata da folha projetada.
        sheet_mask = np.zeros((h, w), dtype=np.uint8)
        poly_hi = np.rint(dst_pts * 16.0).astype(np.int32)
        cv2.fillConvexPoly(sheet_mask, poly_hi, 255, lineType=cv2.LINE_AA, shift=4)

        # 3. Sombra em 2 camadas em 1/4 da resolucao aplicada em Multiply sobre a mesa.
        sw = max(32, w // 4)
        sh = max(32, h // 4)
        sx_sh = float(sw) / float(w)
        sy_sh = float(sh) / float(h)
        px_per_mm_lo = px_per_mm * (0.5 * (sx_sh + sy_sh))

        # Camada 1: Oclusao de contato estreita e escura (~1.5-3.5 mm) colada ao perimetro.
        centroid = dst_pts.mean(axis=0)
        dirs_out = dst_pts - centroid
        norms_out = np.hypot(dirs_out[:, 0], dirs_out[:, 1])[:, None]
        norms_out = np.maximum(norms_out, np.float32(1e-3))
        ao_expand_px = page_rng.uniform(0.55, 0.85) * px_per_mm
        ao_off_px = page_rng.uniform(0.30, 0.55) * px_per_mm
        ao_pts = dst_pts + (dirs_out / norms_out) * np.float32(ao_expand_px)
        ao_pts[:, 0] = (ao_pts[:, 0] - np.float32(lx * ao_off_px)) * np.float32(sx_sh)
        ao_pts[:, 1] = (ao_pts[:, 1] - np.float32(ly * ao_off_px)) * np.float32(sy_sh)
        ao_lo = np.zeros((sh, sw), dtype=np.uint8)
        cv2.fillConvexPoly(
            ao_lo,
            np.rint(ao_pts * 16.0).astype(np.int32),
            255,
            lineType=cv2.LINE_AA,
            shift=4,
        )
        ao_sigma_mm = page_rng.uniform(0.95, 1.45)
        sigma_ao = max(0.75, ao_sigma_mm * px_per_mm_lo)
        k_ao = max(3, int(round(sigma_ao * 4.5)) | 1)
        ao_blur = cv2.GaussianBlur(ao_lo, (k_ao, k_ao), sigma_ao).astype(
            np.float32
        ) * np.float32(1.0 / 255.0)

        # Camada 2: Sombra projetada difusa coerente com a direcao da luz.
        cast_off_mm = page_rng.uniform(2.8, 4.4)
        cast_mag = min(float(min(w, h)) * 0.022, cast_off_mm * px_per_mm)
        cast_pts = np.empty_like(dst_pts)
        cast_pts[:, 0] = (dst_pts[:, 0] - np.float32(lx * cast_mag)) * np.float32(sx_sh)
        cast_pts[:, 1] = (dst_pts[:, 1] - np.float32(ly * cast_mag)) * np.float32(sy_sh)
        cast_lo = np.zeros((sh, sw), dtype=np.uint8)
        cv2.fillConvexPoly(
            cast_lo,
            np.rint(cast_pts * 16.0).astype(np.int32),
            255,
            lineType=cv2.LINE_AA,
            shift=4,
        )
        cast_sigma_mm = page_rng.uniform(3.4, 5.2)
        sigma_cast = max(2.0, cast_sigma_mm * px_per_mm_lo)
        k_cast = max(9, int(round(sigma_cast * 4.5)) | 1)
        cast_blur = cv2.GaussianBlur(cast_lo, (k_cast, k_cast), sigma_cast).astype(
            np.float32
        ) * np.float32(1.0 / 255.0)

        # Combina camadas em mapa Multiply de 3 canais (leve tom frio ambiente na sombra).
        ao_str = np.float32(page_rng.uniform(0.58, 0.68))
        cast_str = np.float32(page_rng.uniform(0.32, 0.42))
        trans = np.clip(
            (np.float32(1.0) - ao_str * ao_blur)
            * (np.float32(1.0) - cast_str * cast_blur),
            np.float32(0.18),
            np.float32(1.0),
        )
        sh_mult_lo = np.empty((sh, sw, 3), dtype=np.uint8)
        sh_mult_lo[:, :, 0] = np.clip(
            np.rint(trans * np.float32(255.0 * 0.99)), 0, 255
        ).astype(np.uint8)
        sh_mult_lo[:, :, 1] = np.clip(np.rint(trans * np.float32(255.0)), 0, 255).astype(
            np.uint8
        )
        sh_mult_lo[:, :, 2] = np.clip(
            np.rint(np.minimum(np.float32(1.0), trans * np.float32(1.015)) * np.float32(255.0)),
            0,
            255,
        ).astype(np.uint8)
        sh_mult_full = cv2.resize(sh_mult_lo, (w, h), interpolation=cv2.INTER_LINEAR)
        cv2.multiply(desk_u8, sh_mult_full, dst=desk_u8, scale=1.0 / 255.0)
        del sh_mult_full

        # Composicao rapida SIMD da folha + blending AA exato apenas na borda.
        solid_mask = cv2.compare(sheet_mask, 255, cv2.CMP_EQ)
        cv2.copyTo(sheet_warped, solid_mask, desk_u8)
        del solid_mask
        edge_u8 = cv2.inRange(sheet_mask, 1, 254)
        edge_pts = cv2.findNonZero(edge_u8)
        del edge_u8
        if edge_pts is not None:
            edge_xy = edge_pts.reshape(-1, 2)
            ex = edge_xy[:, 0]
            ey = edge_xy[:, 1]
            a_e = sheet_mask[ey, ex].astype(np.uint16)[:, None]
            inv_e = np.uint16(255) - a_e
            desk_u8[ey, ex] = (
                (
                    sheet_warped[ey, ex].astype(np.uint16) * a_e
                    + desk_u8[ey, ex].astype(np.uint16) * inv_e
                    + np.uint16(127)
                )
                // np.uint16(255)
            ).astype(np.uint8)
        del sheet_warped

        # Micro-sombra de espessura (1-2 px) nas bordas voltadas contra a luz.
        rim_mask = np.zeros((h, w), dtype=np.uint8)
        rim_thick = max(1, int(round(1.5 * dpi_scale)))
        has_rim = False
        for i in range(4):
            p0 = dst_pts[i]
            p1 = dst_pts[(i + 1) % 4]
            ex_d = float(p1[0] - p0[0])
            ey_d = float(p1[1] - p0[1])
            elen = math.hypot(ex_d, ey_d)
            if elen < 1e-3:
                continue
            # Vertices em sentido horario: normal externa = (ey, -ex).
            nx = ey_d / elen
            ny = -ex_d / elen
            if nx * lx + ny * ly < -0.10:
                cv2.line(
                    rim_mask,
                    (int(round(p0[0])), int(round(p0[1]))),
                    (int(round(p1[0])), int(round(p1[1]))),
                    255,
                    thickness=rim_thick,
                    lineType=cv2.LINE_AA,
                )
                has_rim = True
        if has_rim:
            cv2.bitwise_and(rim_mask, sheet_mask, dst=rim_mask)
            rim_pts = cv2.findNonZero(rim_mask)
            if rim_pts is not None:
                rim_xy = rim_pts.reshape(-1, 2)
                rx = rim_xy[:, 0]
                ry = rim_xy[:, 1]
                w_r = (
                    rim_mask[ry, rx].astype(np.float32) * np.float32(0.14 / 255.0)
                )[:, None]
                desk_u8[ry, rx] = np.clip(
                    np.rint(desk_u8[ry, rx].astype(np.float32) * (np.float32(1.0) - w_r)),
                    0,
                    255,
                ).astype(np.uint8)
        del rim_mask
        del sheet_mask
    else:
        # Fallback simplificado para dimensoes acima do limite OpenCV.
        iw = max(1, int(round(float(w) - 2.0 * mx)))
        ih = max(1, int(round(float(h) - 2.0 * my)))
        ix0 = (w - iw) // 2
        iy0 = (h - ih) // 2
        s_pil = Image.fromarray(sheet_u8, mode="RGB")
        try:
            s_res = s_pil.resize((iw, ih), resample=Image.Resampling.BILINEAR)
            try:
                desk_u8[iy0 : iy0 + ih, ix0 : ix0 + iw] = np.asarray(
                    s_res, dtype=np.uint8
                )
            finally:
                s_res.close()
        finally:
            s_pil.close()

    # 4. Luz direcional coerente + atenuacao nos cantos opostos + vinheta discreta unificada.
    lo_l = min(96, max(16, min(w, h) // 8))
    u = np.linspace(-1.0, 1.0, lo_l, dtype=np.float32)[None, :]
    v = np.linspace(-1.0, 1.0, lo_l, dtype=np.float32)[:, None]
    proj = u * np.float32(lx) + v * np.float32(ly)
    dir_str = np.float32(page_rng.uniform(0.045, 0.078))
    opp_att = (np.maximum(np.float32(0.0), -proj) ** 2) * np.float32(
        page_rng.uniform(0.014, 0.028)
    )
    vig_str = np.float32(page_rng.uniform(0.040, 0.072))
    r2 = np.float32(0.5) * (u * u + v * v)
    light_f = np.clip(
        np.float32(0.995) + dir_str * proj - opp_att - vig_str * r2,
        np.float32(0.76),
        np.float32(1.05),
    )
    warm_shift = proj * np.float32(0.014)
    light_lo = np.empty((lo_l, lo_l, 3), dtype=np.uint8)
    light_lo[:, :, 0] = np.clip(
        np.rint(light_f * (np.float32(1.0) + warm_shift) * np.float32(240.0)), 140, 255
    ).astype(np.uint8)
    light_lo[:, :, 1] = np.clip(
        np.rint(light_f * np.float32(240.0)), 140, 255
    ).astype(np.uint8)
    light_lo[:, :, 2] = np.clip(
        np.rint(light_f * (np.float32(1.0) - warm_shift) * np.float32(240.0)), 140, 255
    ).astype(np.uint8)

    if not oversize:
        light_full = cv2.resize(light_lo, (w, h), interpolation=cv2.INTER_LINEAR)
        cv2.multiply(desk_u8, light_full, dst=desk_u8, scale=1.0 / 240.0)
        del light_full
    else:
        l_pil = Image.fromarray(light_lo, mode="RGB")
        try:
            l_up = l_pil.resize((w, h), resample=Image.Resampling.BILINEAR)
            try:
                l_arr = np.asarray(l_up, dtype=np.uint16)
                desk_u8 = np.clip(
                    (desk_u8.astype(np.uint16) * l_arr + np.uint16(120)) // np.uint16(240),
                    0,
                    255,
                ).astype(np.uint8)
            finally:
                l_up.close()
        finally:
            l_pil.close()

    # 5. Micro-grao unificado de sensor fotografico via LUT gaussiana rapida (folha + mesa).
    np_rng = np.random.default_rng(page_rng.randrange(0, 2**32))
    nh = max(8, h // 3)
    nw = max(8, w // 3)
    sigma_s = np.float32(max(1.1, 1.75 * dpi_scale))
    grain_lut = np.clip(
        np.rint(np.float32(128.0) + _STD_NORM_QUANTILES_F32 * sigma_s),
        0,
        255,
    ).astype(np.uint8)
    raw_n = np.frombuffer(np_rng.bytes(nh * nw), dtype=np.uint8).reshape(nh, nw)
    n_lo = cv2.LUT(raw_n, grain_lut)
    if not oversize:
        n_full = cv2.resize(n_lo, (w, h), interpolation=cv2.INTER_LINEAR)
        pos_n = cv2.subtract(n_full, 128)
        neg_n = cv2.subtract(128, n_full)
        del n_full
        buf_rgb = cv2.cvtColor(pos_n, cv2.COLOR_GRAY2RGB)
        del pos_n
        cv2.add(desk_u8, buf_rgb, dst=desk_u8)
        cv2.cvtColor(neg_n, cv2.COLOR_GRAY2RGB, dst=buf_rgb)
        del neg_n
        cv2.subtract(desk_u8, buf_rgb, dst=desk_u8)
        del buf_rgb
    else:
        n_pil = Image.fromarray(n_lo, mode="L")
        try:
            n_up = n_pil.resize((w, h), resample=Image.Resampling.BILINEAR)
            try:
                delta = np.asarray(n_up, dtype=np.int16) - np.int16(128)
                desk_u8 = np.clip(
                    desk_u8.astype(np.int16) + delta[:, :, None], 0, 255
                ).astype(np.uint8)
            finally:
                n_up.close()
        finally:
            n_pil.close()

    return Image.fromarray(desk_u8, mode="RGB")
