"""Acabamento visual de folha escaneada (papel, textura, multiply e micro-rotacao)."""

from __future__ import annotations

import random

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from handwrite.paper import (
    DOCUMENT_EXPORT_DPI,
    MARGIN_BOTTOM_PX,
    MARGIN_LEFT_PX,
    PAGE_H_PX,
    PAGE_W_PX,
)

_OPENCV_MAX_DIM = 32767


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
) -> Image.Image:
    """Compoe papel off-white (ou fundo personalizado), pauta, tinta multiply, textura e micro-rotacao em RGB uint8."""
    oversize = can_w >= _OPENCV_MAX_DIM or can_h >= _OPENCV_MAX_DIM
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    line_w = max(1, int(round(2.0 * dpi_scale)))
    pauta_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    pauta_sigma = max(0.15, 0.8 * dpi_scale)
    ink_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    ink_sigma = max(0.10, 0.45 * dpi_scale)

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
    else:
        lo_w = min(64, max(2, can_w))
        lo_h = min(64, max(2, can_h))
        gx_lo = np.linspace(1.004, 0.968, lo_w, dtype=np.float32)[None, :]
        gy_lo = np.linspace(1.003, 0.962, lo_h, dtype=np.float32)[:, None]
        illum_lo = gx_lo * gy_lo
        paper_lo = np.empty((lo_h, lo_w, 3), dtype=np.uint8)
        paper_lo[:, :, 0] = np.clip(np.rint(illum_lo * np.float32(246.0)), 0, 255).astype(np.uint8)
        paper_lo[:, :, 1] = np.clip(np.rint(illum_lo * np.float32(244.0)), 0, 255).astype(np.uint8)
        paper_lo[:, :, 2] = np.clip(np.rint(illum_lo * np.float32(239.0)), 0, 255).astype(np.uint8)
        del gx_lo, gy_lo, illum_lo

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
    ink_margin = (ink_k // 2) + 1
    ink_bbox = _encontrar_bbox_alfa(ink_u8[:, :, 3], ink_margin)
    if ink_bbox is not None:
        ry0, ry1, rx0, rx1 = ink_bbox
        ink_roi = ink_u8[ry0:ry1, rx0:rx1]
        if oversize:
            inv_rgb = (np.uint16(255) - ink_roi[:, :, :3].astype(np.uint16))
            a16 = ink_roi[:, :, 3:4].astype(np.uint16)
            abs_u16 = (inv_rgb * a16 + np.uint16(127)) // np.uint16(255)
            trans_u16 = np.uint16(255) - abs_u16
            paper_roi = paper_u8[ry0:ry1, rx0:rx1].astype(np.uint16)
            paper_u8[ry0:ry1, rx0:rx1] = (
                (paper_roi * trans_u16 + np.uint16(127)) // np.uint16(255)
            ).astype(np.uint8)
        else:
            inv_rgb = cv2.bitwise_not(ink_roi[:, :, :3])
            alpha_3 = cv2.cvtColor(ink_roi[:, :, 3], cv2.COLOR_GRAY2RGB)
            abs_u8 = cv2.multiply(inv_rgb, alpha_3, scale=1.0 / 255.0)
            abs_blur_u8 = cv2.GaussianBlur(abs_u8, (ink_k, ink_k), ink_sigma)
            abs_u8 = cv2.addWeighted(abs_u8, 0.75, abs_blur_u8, 0.25, 0.0)
            trans_u8 = cv2.bitwise_not(abs_u8)
            paper_u8[ry0:ry1, rx0:rx1] = cv2.multiply(
                paper_u8[ry0:ry1, rx0:rx1], trans_u8, scale=1.0 / 255.0
            )
    del ink_u8

    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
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
    grao_lim_eff = int(round((1 if fundo_base is not None else 2) * dpi_scale))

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

    angle_deg = rng.uniform(0.08, 0.30) * rng.choice((-1.0, 1.0))
    if oversize:
        comp_pil = Image.fromarray(paper_u8, mode="RGB")
        del paper_u8
        try:
            return comp_pil.rotate(
                angle_deg,
                resample=Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=border_value,
            )
        finally:
            comp_pil.close()

    matriz = cv2.getRotationMatrix2D((can_w / 2.0, can_h / 2.0), angle_deg, 1.0)
    rotated = cv2.warpAffine(
        paper_u8,
        matriz,
        (can_w, can_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_value,
    )
    del paper_u8
    return Image.fromarray(rotated, mode="RGB")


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
