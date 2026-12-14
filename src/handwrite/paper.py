"""Constantes de pagina A4, criacao de papel pautado e deteccao de fundo personalizado."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

PAGE_W_PX = 2480
PAGE_H_PX = 3508
MARGIN_LEFT_PX = 295
MARGIN_RIGHT_PX = 236
MARGIN_TOP_PX = 295
MARGIN_BOTTOM_PX = 260
ESCALA_PAUTA_REF = 0.68


def _criar_pagina_a4(
    pauta: bool,
    first_baseline_y: float,
    line_height_px: float,
    page_w: int = PAGE_W_PX,
    page_h: int = PAGE_H_PX,
) -> Image.Image:
    """Cria pagina A4 em branco ou com pauta alinhada as linhas de base."""
    bg = (253, 253, 251, 255) if pauta else (255, 255, 255, 255)
    canvas_img = Image.new("RGBA", (page_w, page_h), bg)
    if not pauta:
        return canvas_img

    draw = ImageDraw.Draw(canvas_img)
    sx = page_w / float(PAGE_W_PX)
    sy = page_h / float(PAGE_H_PX)
    y = first_baseline_y
    x_start = int(round(120 * sx))
    x_end = page_w - int(round(120 * sx))
    margin_bottom = float(MARGIN_BOTTOM_PX) * sy
    while y <= page_h - margin_bottom:
        yi = int(round(y))
        draw.line([(x_start, yi), (x_end, yi)], fill=(203, 217, 230, 255), width=2)
        y += line_height_px

    margin_x = int(round((MARGIN_LEFT_PX - 20) * sx))
    draw.line(
        [(margin_x, 0), (margin_x, page_h)],
        fill=(232, 180, 184, 255),
        width=2,
    )
    return canvas_img


def _carregar_fundo_personalizado(
    caminho: str | Path,
    can_w: int,
    can_h: int,
    line_height_fallback: float | None = None,
) -> tuple[Image.Image, list[float], float, float]:
    """Carrega PDF/imagem de folha pautada e detecta linhas e margens uteis."""
    caminho_path = Path(caminho)
    if not caminho_path.is_file():
        raise FileNotFoundError(
            f"Arquivo de folha personalizada nao encontrado: {caminho_path}"
        )

    if caminho_path.suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(str(caminho_path)) as doc:
            if len(doc) == 0:
                raise ValueError(f"PDF de folha personalizada vazio: {caminho_path}")
            pix = doc[0].get_pixmap(dpi=300, colorspace=pymupdf.csRGB, alpha=False)
            fundo_rgb = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    else:
        with Image.open(caminho_path) as im:
            transposed = ImageOps.exif_transpose(im)
            try:
                fundo_rgb = transposed.convert("RGB")
                fundo_rgb.load()
            finally:
                if transposed is not im:
                    transposed.close()

    if fundo_rgb.size != (can_w, can_h):
        orig_w, orig_h = fundo_rgb.size
        scale = min(can_w / float(max(1, orig_w)), can_h / float(max(1, orig_h)))
        eff_w = max(1, int(round(orig_w * scale)))
        eff_h = max(1, int(round(orig_h * scale)))
        fundo_rgb = fundo_rgb.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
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
    return fundo_rgb, baselines_fb, x_esq_fb, x_dir_fb
