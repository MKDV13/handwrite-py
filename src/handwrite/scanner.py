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


def _finalizar_pagina_escaneada(
    camada_tinta: Image.Image,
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
    """Compoe papel off-white (ou fundo personalizado), pauta, tinta multiply, textura e micro-rotacao."""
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
            paper = np.array(base_rgb, dtype=np.float32, copy=True)
        finally:
            base_rgb.close()
        borda = max(4, min(20, can_w // 100, can_h // 100))
        amostras = np.concatenate(
            [
                paper[:borda, :, :].reshape(-1, 3),
                paper[-borda:, :, :].reshape(-1, 3),
                paper[:, :borda, :].reshape(-1, 3),
                paper[:, -borda:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        med = np.median(amostras, axis=0)
        del amostras
        border_value = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    else:
        gx = np.linspace(1.004, 0.968, can_w, dtype=np.float32)[None, :]
        gy = np.linspace(1.003, 0.962, can_h, dtype=np.float32)[:, None]
        illum = gx * gy
        del gx, gy
        paper = np.empty((can_h, can_w, 3), dtype=np.float32)
        paper[:, :, 0] = illum * np.float32(246.0)
        paper[:, :, 1] = illum * np.float32(244.0)
        paper[:, :, 2] = illum * np.float32(239.0)
        del illum

        if pauta:
            np.clip(paper, 0.0, 255.0, out=paper)
            paper_u8 = paper.astype(np.uint8)
            if oversize:
                paper_pil = Image.fromarray(paper_u8, mode="RGB")
                del paper_u8
                try:
                    draw = ImageDraw.Draw(paper_pil)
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
                    blurred_pil = paper_pil.filter(
                        ImageFilter.GaussianBlur(radius=pauta_sigma)
                    )
                    paper_pil.close()
                    paper_pil = blurred_pil
                    paper = np.array(paper_pil, dtype=np.float32, copy=True)
                finally:
                    paper_pil.close()
            else:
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
                paper = paper_u8.astype(np.float32)
                del paper_u8
        border_value = (243, 241, 236)

    paper *= np.float32(1.0 / 255.0)

    ink_u8 = np.asarray(camada_tinta, dtype=np.uint8)
    absorption = np.empty((can_h, can_w, 3), dtype=np.float32)
    np.copyto(absorption, ink_u8[:, :, :3])
    absorption *= np.float32(-1.0 / 255.0)
    absorption += np.float32(1.0)
    ink_alpha = ink_u8[:, :, 3:4].astype(np.float32)
    ink_alpha *= np.float32(1.0 / 255.0)
    absorption *= ink_alpha
    del ink_alpha, ink_u8

    if not oversize:
        abs_blur = cv2.GaussianBlur(absorption, (ink_k, ink_k), ink_sigma)
        absorption *= np.float32(0.75)
        abs_blur *= np.float32(0.25)
        absorption += abs_blur
        del abs_blur
        np.clip(absorption, 0.0, 1.0, out=absorption)

    absorption *= np.float32(-1.0)
    absorption += np.float32(1.0)
    paper *= absorption
    del absorption
    paper *= np.float32(255.0)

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
    coarse_std = (1.0 if fundo_base is not None else 1.4) * dpi_scale
    coarse = np_rng.normal(0.0, coarse_std, size=(coarse_h, coarse_w)).astype(np.float32)
    if oversize:
        fibra_pil = Image.fromarray(coarse, mode="F")
        del coarse
        try:
            resized_fibra = fibra_pil.resize(
                (can_w, can_h), resample=Image.Resampling.BILINEAR
            )
            fibra_pil.close()
            fibra_pil = resized_fibra
            fibra = np.array(fibra_pil, dtype=np.float32, copy=True)
        finally:
            fibra_pil.close()
    else:
        fibra = cv2.resize(coarse, (can_w, can_h), interpolation=cv2.INTER_LINEAR)
        del coarse

    grao_lim = 1 if fundo_base is not None else 2
    grao = np_rng.integers(
        -grao_lim, grao_lim + 1, size=(can_h, can_w), dtype=np.int16
    ).astype(np.float32)
    if dpi_scale != 1.0:
        grao *= np.float32(dpi_scale)
    fibra += grao
    del grao
    paper += fibra[:, :, None]
    del fibra

    np.rint(paper, out=paper)
    np.clip(paper, 0.0, 255.0, out=paper)
    comp_u8 = paper.astype(np.uint8)
    del paper

    angle_deg = rng.uniform(0.08, 0.30) * rng.choice((-1.0, 1.0))
    if oversize:
        comp_pil = Image.fromarray(comp_u8, mode="RGB")
        del comp_u8
        try:
            rotated_pil = comp_pil.rotate(
                angle_deg,
                resample=Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=border_value,
            )
        finally:
            comp_pil.close()
        try:
            return rotated_pil.convert("RGBA")
        finally:
            rotated_pil.close()

    matriz = cv2.getRotationMatrix2D((can_w / 2.0, can_h / 2.0), angle_deg, 1.0)
    rotated = cv2.warpAffine(
        comp_u8,
        matriz,
        (can_w, can_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_value,
    )
    del comp_u8
    rotated_pil = Image.fromarray(rotated, mode="RGB")
    del rotated
    try:
        return rotated_pil.convert("RGBA")
    finally:
        rotated_pil.close()


def _finalizar_tinta_escaneada(
    camada_tinta: Image.Image,
    rng: random.Random,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> Image.Image:
    """Aplica absorcao e micro-textura organica apenas na camada RGBA da tinta."""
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

    alpha_u8 = arr[:, :, 3]
    if not np.any(alpha_u8):
        return Image.fromarray(arr, mode="RGBA")

    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    ink_k = max(3, int(round(3.0 * dpi_scale)) | 1)
    ink_sigma = max(0.10, 0.38 * dpi_scale)

    alpha_f = alpha_u8.astype(np.float32) / np.float32(255.0)
    if not oversize:
        alpha_blur = cv2.GaussianBlur(alpha_f, (ink_k, ink_k), ink_sigma)
        alpha_f = alpha_f * np.float32(0.85) + alpha_blur * np.float32(0.15)
        del alpha_blur

    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
    coarse_h = max(4, int(round(h / max(1.0, 3.0 * dpi_scale))))
    coarse_w = max(4, int(round(w / max(1.0, 3.0 * dpi_scale))))
    coarse = np_rng.normal(1.0, 0.045, size=(coarse_h, coarse_w)).astype(np.float32)
    if oversize:
        tex_pil = Image.fromarray(coarse, mode="F")
        del coarse
        try:
            resized = tex_pil.resize((w, h), resample=Image.Resampling.BILINEAR)
            tex_pil.close()
            tex_pil = resized
            tex = np.array(tex_pil, dtype=np.float32, copy=True)
        finally:
            tex_pil.close()
    else:
        tex = cv2.resize(coarse, (w, h), interpolation=cv2.INTER_LINEAR)
        del coarse
    np.clip(tex, 0.88, 1.06, out=tex)

    # Preserva pixels originalmente transparentes em zero absoluto.
    mask_ink = alpha_u8 > 0
    alpha_out = np.where(mask_ink, np.clip(alpha_f * tex, 0.0, 1.0), 0.0)
    arr[:, :, 3] = np.clip(np.rint(alpha_out * 255.0), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")
