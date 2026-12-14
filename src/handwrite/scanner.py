"""Acabamento visual de folha escaneada (papel, textura, multiply e micro-rotacao)."""

from __future__ import annotations

import random

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from handwrite.paper import MARGIN_BOTTOM_PX, MARGIN_LEFT_PX, PAGE_H_PX, PAGE_W_PX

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
) -> Image.Image:
    """Compoe papel off-white (ou fundo personalizado), pauta, tinta multiply, textura e micro-rotacao."""
    oversize = can_w >= _OPENCV_MAX_DIM or can_h >= _OPENCV_MAX_DIM
    sx = can_w / float(PAGE_W_PX)
    sy = can_h / float(PAGE_H_PX)
    margin_bottom = float(MARGIN_BOTTOM_PX) * sy
    x_start = int(round(120 * sx))
    x_end = can_w - int(round(120 * sx))
    margin_x = int(round((MARGIN_LEFT_PX - 20) * sx))

    if fundo_base is not None:
        base_rgb = fundo_base.convert("RGB")
        if base_rgb.size != (can_w, can_h):
            base_rgb = base_rgb.resize((can_w, can_h), resample=Image.Resampling.LANCZOS)
        paper = np.asarray(base_rgb, dtype=np.float32)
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
        border_value = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    else:
        gx = np.linspace(1.004, 0.968, can_w, dtype=np.float32)[None, :]
        gy = np.linspace(1.003, 0.962, can_h, dtype=np.float32)[:, None]
        illum = gx * gy
        paper = np.empty((can_h, can_w, 3), dtype=np.float32)
        paper[:, :, 0] = 246.0 * illum
        paper[:, :, 1] = 244.0 * illum
        paper[:, :, 2] = 239.0 * illum

        if pauta:
            paper_u8 = np.clip(paper, 0, 255).astype(np.uint8)
            if oversize:
                paper_pil = Image.fromarray(paper_u8, mode="RGB")
                draw = ImageDraw.Draw(paper_pil)
                y = first_baseline_y
                while y <= can_h - margin_bottom:
                    yi = int(round(y))
                    draw.line(
                        [(x_start, yi), (x_end, yi)],
                        fill=(213, 224, 234),
                        width=2,
                    )
                    y += line_height_px
                draw.line(
                    [(margin_x, 0), (margin_x, can_h)],
                    fill=(234, 194, 198),
                    width=2,
                )
                paper_pil = paper_pil.filter(ImageFilter.GaussianBlur(radius=0.8))
                paper = np.asarray(paper_pil, dtype=np.float32)
            else:
                y = first_baseline_y
                while y <= can_h - margin_bottom:
                    yi = int(round(y))
                    cv2.line(
                        paper_u8,
                        (x_start, yi),
                        (x_end, yi),
                        (213, 224, 234),
                        thickness=2,
                    )
                    y += line_height_px
                cv2.line(
                    paper_u8,
                    (margin_x, 0),
                    (margin_x, can_h),
                    (234, 194, 198),
                    thickness=2,
                )
                paper_u8 = cv2.GaussianBlur(paper_u8, (3, 3), 0.8)
                paper = paper_u8.astype(np.float32)
        border_value = (243, 241, 236)

    paper_f = paper / 255.0

    ink_arr = np.asarray(camada_tinta, dtype=np.float32) / 255.0
    ink_rgb = ink_arr[:, :, :3]
    ink_alpha = ink_arr[:, :, 3:4]
    absorption = ink_alpha * (1.0 - ink_rgb)
    if oversize:
        abs_eff = absorption
    else:
        abs_blur = cv2.GaussianBlur(absorption, (3, 3), 0.45)
        abs_eff = np.clip(0.75 * absorption + 0.25 * abs_blur, 0.0, 1.0)

    comp = paper_f * (1.0 - abs_eff) * 255.0

    np_rng = np.random.default_rng(rng.randrange(0, 2**32))
    coarse_std = 1.0 if fundo_base is not None else 1.4
    coarse = np_rng.normal(
        0.0, coarse_std, size=(max(8, can_h // 4), max(8, can_w // 4))
    ).astype(np.float32)
    if oversize:
        fibra_pil = Image.fromarray(coarse, mode="F").resize(
            (can_w, can_h), resample=Image.Resampling.BILINEAR
        )
        fibra = np.asarray(fibra_pil, dtype=np.float32)
    else:
        fibra = cv2.resize(coarse, (can_w, can_h), interpolation=cv2.INTER_LINEAR)
    if fundo_base is not None:
        grao = np_rng.integers(-1, 2, size=(can_h, can_w), dtype=np.int16).astype(
            np.float32
        )
    else:
        grao = np_rng.integers(-2, 3, size=(can_h, can_w), dtype=np.int16).astype(
            np.float32
        )
    ruido = (fibra + grao)[:, :, None]
    comp_u8 = np.clip(np.rint(comp + ruido), 0, 255).astype(np.uint8)

    angle_deg = rng.uniform(0.08, 0.30) * rng.choice((-1.0, 1.0))
    if oversize:
        rotated_pil = Image.fromarray(comp_u8, mode="RGB").rotate(
            angle_deg,
            resample=Image.Resampling.BILINEAR,
            expand=False,
            fillcolor=border_value,
        )
        return rotated_pil.convert("RGBA")

    matriz = cv2.getRotationMatrix2D((can_w / 2.0, can_h / 2.0), angle_deg, 1.0)
    rotated = cv2.warpAffine(
        comp_u8,
        matriz,
        (can_w, can_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_value,
    )
    return Image.fromarray(rotated, mode="RGB").convert("RGBA")
