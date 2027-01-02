"""Funcoes de pdf regions do renderer (exportacao vetorial/lossless)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import math
import random
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import reportlab.rl_config as _rl_config
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import RectangleObject
from PIL import Image
from reportlab.lib.utils import ImageReader

_rl_config.useA85 = 0

from handwrite.artbook import (
    ajuste_ativo,
    ajuste_requer_raster_pixels,
    aplicar_ajustes_imagem_pagina,
    mapear_crop_visual_para_origem,
    normalizar_ajuste_pagina,
    normalizar_mapa_ajustes_paginas,
)
from handwrite.comics import (
    DEFAULT_OUTLINE_COLOR,
    aplicar_contorno_halo_rgba,
    desenhar_fundo_balao_rgba,
    rotacionar_regiao_rgba,
)
from handwrite.instruments import (
    aplicar_instrumento_tinta,
    normalizar_pen_instrument,
)
from handwrite.scanner import (
    OpticaPaginaBase,
    _encontrar_bbox_alfa,
    _finalizar_pagina_foto_mesa,
    analisar_optica_pagina_base,
    resolver_finish_mode,
)


def _optica_requer_casamento(
    optica: OpticaPaginaBase | dict[str, Any] | None,
) -> bool:
    if optica is None:
        return False
    return (
        float(optica["blur_sigma"]) > 0.05
        or int(round(float(optica["black_point"]))) > 0
        or float(optica["noise_sigma"]) > 0.0
    )


def _regiao_elegivel_casamento_optico(
    reg: dict[str, Any],
    cor_padrao: str,
) -> bool:
    if not str(reg.get("text") or "").strip():
        return False
    if str(reg.get("bg_fill") or "transparent") == "white":
        return False
    if int(reg.get("outline_px") or 0) > 0:
        return False
    r, g, b = parse_hex_color(str(reg.get("cor_hex") or cor_padrao))
    lum = 0.2126 * float(r) + 0.7152 * float(g) + 0.0722 * float(b)
    return lum < 170.0


def aplicar_casamento_optico_tinta(
    region_rgba: Image.Image,
    optica: OpticaPaginaBase | dict[str, Any] | None,
    rng: random.Random,
    *,
    dpi: int = 300,
) -> Image.Image:
    """Ajusta blur/PSF, ponto de preto e micro-ruido da tinta ao documento base."""
    src_rgba = (
        region_rgba if region_rgba.mode == "RGBA" else region_rgba.convert("RGBA")
    )
    owns_src = src_rgba is not region_rgba
    try:
        arr = np.array(src_rgba, dtype=np.uint8, copy=True)
    finally:
        if owns_src:
            src_rgba.close()

    if not _optica_requer_casamento(optica):
        return Image.fromarray(arr, mode="RGBA")

    assert optica is not None
    dpi_eff = max(36, int(dpi))
    src_dpi = max(36, int(optica.get("source_dpi", dpi_eff) or dpi_eff))
    dpi_scale_300 = float(dpi_eff) / 300.0

    raw_sigma = max(0.0, float(optica["blur_sigma"]))
    sigma_eff = min(
        1.85 * dpi_scale_300,
        raw_sigma * (float(dpi_eff) / float(src_dpi)),
    )
    apply_blur = sigma_eff > 0.05
    k_blur = min(15, max(3, int(round(sigma_eff * 6.0)) | 1)) if apply_blur else 1
    bp = max(0, min(65, int(round(float(optica["black_point"])))))
    noise_raw = max(0.0, float(optica["noise_sigma"]))
    noise_eff = min(10.0, noise_raw * (1.25 if dpi_eff > src_dpi else 1.0))

    h, w = int(arr.shape[0]), int(arr.shape[1])
    oversize = w >= 32767 or h >= 32767
    margin = (k_blur // 2) + 1 if apply_blur else 1
    bbox = _encontrar_bbox_alfa(arr[:, :, 3], margin)
    if bbox is None:
        return Image.fromarray(arr, mode="RGBA")

    ry0, ry1, rx0, rx1 = bbox
    roi = arr[ry0:ry1, rx0:rx1]
    rh, rw = int(roi.shape[0]), int(roi.shape[1])
    rgb_roi = roi[:, :, :3].astype(np.uint16)
    a_u8 = roi[:, :, 3]

    if bp > 0:
        nz = a_u8 > 0
        if np.any(nz):
            lum = (
                rgb_roi[:, :, 0] * np.uint16(77)
                + rgb_roi[:, :, 1] * np.uint16(150)
                + rgb_roi[:, :, 2] * np.uint16(29)
            ) >> np.uint16(8)
            weight = np.where(
                lum <= np.uint16(160),
                np.uint16(255),
                np.where(
                    lum >= np.uint16(215),
                    np.uint16(0),
                    ((np.uint16(215) - lum) * np.uint16(255)) // np.uint16(55),
                ),
            )[:, :, None]
            c_lift = np.uint16(bp) + (
                rgb_roi * np.uint16(255 - bp) + np.uint16(127)
            ) // np.uint16(255)
            blended = (
                c_lift * weight
                + rgb_roi * (np.uint16(255) - weight)
                + np.uint16(127)
            ) // np.uint16(255)
            rgb_roi = np.where(nz[:, :, None], blended, rgb_roi)

    if apply_blur and not oversize:
        a16 = a_u8.astype(np.uint16)
        pm_u16 = rgb_roi * a16[:, :, None]
        a_scaled_u16 = a16 * np.uint16(255)
        pm_blur = cv2.GaussianBlur(
            pm_u16, (k_blur, k_blur), sigma_eff, borderType=cv2.BORDER_CONSTANT
        )
        a_blur = cv2.GaussianBlur(
            a_scaled_u16, (k_blur, k_blur), sigma_eff, borderType=cv2.BORDER_CONSTANT
        )
        a_out_u16 = (a_blur + np.uint16(127)) // np.uint16(255)
        a_out_u8 = np.clip(a_out_u16, 0, 255).astype(np.uint8)
        nz_out = a_out_u16 > 0
        safe_denom = np.where(nz_out, a_out_u16, np.uint16(1))[:, :, None]
        rgb_unpm = (pm_blur + (safe_denom >> np.uint16(1))) // safe_denom
        rgb_out_u8 = np.where(
            nz_out[:, :, None],
            np.clip(rgb_unpm, 0, 255),
            0,
        ).astype(np.uint8)
    else:
        a_out_u8 = a_u8.copy()
        rgb_out_u8 = np.clip(rgb_roi, 0, 255).astype(np.uint8)

    if noise_eff > 0.0:
        nz_final = a_out_u8 > 0
        if np.any(nz_final):
            np_rng = np.random.default_rng(rng.randrange(0, 2**32))
            sigma_n = np.float32(min(8.0, noise_eff * 0.85))
            delta = np.rint(
                np_rng.standard_normal(size=(rh, rw), dtype=np.float32) * sigma_n
            ).astype(np.int16)
            noisy = np.clip(
                rgb_out_u8.astype(np.int16) + delta[:, :, None], 0, 255
            ).astype(np.uint8)
            rgb_out_u8 = np.where(nz_final[:, :, None], noisy, rgb_out_u8)

    arr[ry0:ry1, rx0:rx1, :3] = rgb_out_u8
    arr[ry0:ry1, rx0:rx1, 3] = a_out_u8
    return Image.fromarray(arr, mode="RGBA")
def _derivar_subseed(seed: int, *parts: Any) -> int:
    """Deriva sub-seed deterministica estavel entre processos e plataformas."""
    hasher = hashlib.blake2b(digest_size=8)
    hasher.update(str(int(seed)).encode("utf-8"))
    for part in parts:
        hasher.update(b"|")
        hasher.update(str(part).encode("utf-8"))
    return int.from_bytes(hasher.digest(), byteorder="big", signed=False)


def _compor_regiao_rgba_em_pagina(
    destino: Image.Image,
    regiao_rgba: Image.Image,
    x0: int,
    y0: int,
    *,
    modo_escaneado: bool = False,
    source_over: bool = False,
) -> None:
    """Compoe camada RGBA de regiao em destino com clip, bbox util e uint16."""
    dw, dh = destino.size
    rw, rh = regiao_rgba.size
    if rw <= 0 or rh <= 0:
        return
    dst_x0 = max(0, int(x0))
    dst_y0 = max(0, int(y0))
    dst_x1 = min(dw, int(x0) + rw)
    dst_y1 = min(dh, int(y0) + rh)
    if dst_x1 <= dst_x0 or dst_y1 <= dst_y0:
        return

    src_x0 = max(0, -int(x0))
    src_y0 = max(0, -int(y0))
    src_x1 = src_x0 + (dst_x1 - dst_x0)
    src_y1 = src_y0 + (dst_y1 - dst_y0)

    src_pil = regiao_rgba if regiao_rgba.mode == "RGBA" else regiao_rgba.convert("RGBA")
    owns_src_pil = src_pil is not regiao_rgba
    try:
        src_full = np.asarray(src_pil, dtype=np.uint8)
        src_roi = src_full[src_y0:src_y1, src_x0:src_x1]
        alpha_roi = src_roi[:, :, 3]
        row_any = np.any(alpha_roi, axis=1)
        if not np.any(row_any):
            return
        rows_nz = np.flatnonzero(row_any)
        ry0 = int(rows_nz[0])
        ry1 = int(rows_nz[-1]) + 1
        col_any = np.any(alpha_roi[ry0:ry1], axis=0)
        cols_nz = np.flatnonzero(col_any)
        rx0 = int(cols_nz[0])
        rx1 = int(cols_nz[-1]) + 1

        src_tight = np.ascontiguousarray(src_roi[ry0:ry1, rx0:rx1])
    finally:
        if owns_src_pil:
            src_pil.close()

    dst_x0 += rx0
    dst_y0 += ry0
    dst_x1 = dst_x0 + (rx1 - rx0)
    dst_y1 = dst_y0 + (ry1 - ry0)

    roi_h, roi_w = int(src_tight.shape[0]), int(src_tight.shape[1])
    use_cv_u8 = roi_h < 32767 and roi_w < 32767

    bg_crop = destino.crop((dst_x0, dst_y0, dst_x1, dst_y1))
    try:
        if source_over:
            bg_pil = bg_crop if bg_crop.mode == "RGB" else bg_crop.convert("RGB")
            owns_bg = bg_pil is not bg_crop
            try:
                bg_u8 = np.asarray(bg_pil, dtype=np.uint8)
                if use_cv_u8:
                    a3 = cv2.cvtColor(src_tight[:, :, 3], cv2.COLOR_GRAY2RGB)
                    inv_a3 = cv2.bitwise_not(a3)
                    fg = cv2.multiply(src_tight[:, :, :3], a3, scale=1.0 / 255.0)
                    bg = cv2.multiply(bg_u8, inv_a3, scale=1.0 / 255.0)
                    out_rgb_u8 = cv2.add(fg, bg)
                else:
                    src_rgb16 = src_tight[:, :, :3].astype(np.uint16)
                    src_a16 = src_tight[:, :, 3:4].astype(np.uint16)
                    bg_rgb16 = bg_u8.astype(np.uint16)
                    out_rgb_u8 = (
                        (
                            src_rgb16 * src_a16
                            + bg_rgb16 * (np.uint16(255) - src_a16)
                            + np.uint16(127)
                        )
                        // np.uint16(255)
                    ).astype(np.uint8)
            finally:
                if owns_bg:
                    bg_pil.close()
            out_img = Image.fromarray(out_rgb_u8, mode="RGB")
            try:
                destino.paste(out_img, (dst_x0, dst_y0))
            finally:
                out_img.close()
        elif modo_escaneado:
            src_rgb16 = src_tight[:, :, :3].astype(np.uint16)
            src_a16 = src_tight[:, :, 3:4].astype(np.uint16)
            bg_pil = bg_crop if bg_crop.mode == "RGBA" else bg_crop.convert("RGBA")
            owns_bg = bg_pil is not bg_crop
            try:
                bg_u8 = np.asarray(bg_pil, dtype=np.uint8)
                bg_rgb16 = bg_u8[:, :, :3].astype(np.uint16)
                bg_a16 = bg_u8[:, :, 3:4].astype(np.uint16)
            finally:
                if owns_bg:
                    bg_pil.close()
            abs_bg = ((np.uint16(255) - bg_rgb16) * bg_a16 + np.uint16(127)) // np.uint16(255)
            abs_src = ((np.uint16(255) - src_rgb16) * src_a16 + np.uint16(127)) // np.uint16(255)
            trans = (
                (np.uint16(255) - abs_bg) * (np.uint16(255) - abs_src) + np.uint16(127)
            ) // np.uint16(255)
            abs_out = np.uint16(255) - trans
            out_a = abs_out.max(axis=2, keepdims=True)
            safe_a = np.where(out_a > 0, out_a, np.uint16(1))
            out_rgb = np.where(
                out_a > 0,
                np.uint16(255)
                - (abs_out * np.uint16(255) + (safe_a >> np.uint16(1))) // safe_a,
                np.uint16(255),
            )
            out_u8 = np.empty((dst_y1 - dst_y0, dst_x1 - dst_x0, 4), dtype=np.uint8)
            out_u8[:, :, :3] = out_rgb.astype(np.uint8)
            out_u8[:, :, 3] = out_a[:, :, 0].astype(np.uint8)
            out_img = Image.fromarray(out_u8, mode="RGBA")
            try:
                destino.paste(out_img, (dst_x0, dst_y0))
            finally:
                out_img.close()
        else:
            bg_pil = bg_crop if bg_crop.mode == "RGB" else bg_crop.convert("RGB")
            owns_bg = bg_pil is not bg_crop
            try:
                bg_u8 = np.asarray(bg_pil, dtype=np.uint8)
                if use_cv_u8:
                    inv_src = cv2.bitwise_not(src_tight[:, :, :3])
                    a3 = cv2.cvtColor(src_tight[:, :, 3], cv2.COLOR_GRAY2RGB)
                    abs_src = cv2.multiply(inv_src, a3, scale=1.0 / 255.0)
                    trans = cv2.bitwise_not(abs_src)
                    out_rgb_u8 = cv2.multiply(bg_u8, trans, scale=1.0 / 255.0)
                else:
                    src_rgb16 = src_tight[:, :, :3].astype(np.uint16)
                    src_a16 = src_tight[:, :, 3:4].astype(np.uint16)
                    bg_rgb16 = bg_u8.astype(np.uint16)
                    abs_src = (
                        (np.uint16(255) - src_rgb16) * src_a16 + np.uint16(127)
                    ) // np.uint16(255)
                    trans = np.uint16(255) - abs_src
                    out_rgb_u8 = (
                        (bg_rgb16 * trans + np.uint16(127)) // np.uint16(255)
                    ).astype(np.uint8)
            finally:
                if owns_bg:
                    bg_pil.close()
            out_img = Image.fromarray(out_rgb_u8, mode="RGB")
            try:
                destino.paste(out_img, (dst_x0, dst_y0))
            finally:
                out_img.close()
    finally:
        bg_crop.close()


def _aplicar_valign_regiao(
    region_rgba: Image.Image,
    reg_valign: str,
    is_overflow: bool,
    box_w_300: int,
    box_h_300: int,
) -> Image.Image:
    """Desloca tinta verticalmente para alinhamento middle/bottom quando nao ha overflow."""
    if reg_valign not in ("middle", "bottom") or is_overflow:
        return region_rgba
    bbox_ink = region_rgba.getbbox()
    if bbox_ink is None:
        return region_rgba
    ink_h = bbox_ink[3] - bbox_ink[1]
    if not (0 < ink_h < box_h_300):
        return region_rgba
    if reg_valign == "middle":
        target_top = (box_h_300 - ink_h) // 2
    else:
        target_top = max(
            0, box_h_300 - ink_h - int(round(min(8.0, box_h_300 * 0.03)))
        )
    if target_top == bbox_ink[1]:
        return region_rgba

    shifted = Image.new("RGBA", (box_w_300, box_h_300), (0, 0, 0, 0))
    strip = region_rgba.crop((0, bbox_ink[1], box_w_300, bbox_ink[3]))
    try:
        shifted.paste(strip, (0, target_top))
    finally:
        strip.close()
    region_rgba.close()
    return shifted


def _calcular_dims_visuais_pagina(
    orig_w: float,
    orig_h: float,
    adj: dict[str, Any] | None,
) -> tuple[float, float]:
    """Retorna (w_visual, h_visual) apos rotacao CW e recorte visual."""
    if not adj:
        return max(1.0, float(orig_w)), max(1.0, float(orig_h))
    rot = int(adj["rotation_deg"]) % 360
    swapped = rot in (90, 270)
    bw = float(orig_h) if swapped else float(orig_w)
    bh = float(orig_w) if swapped else float(orig_h)
    fw = max(1e-4, 1.0 - float(adj["crop_left"]) - float(adj["crop_right"]))
    fh = max(1e-4, 1.0 - float(adj["crop_top"]) - float(adj["crop_bottom"]))
    return max(1.0, bw * fw), max(1.0, bh * fh)


def _draw_pil_image(
    canvas: Canvas,
    image: Image.Image,
    rect: tuple[float, float, float, float],
    buffers: list[io.BytesIO],
) -> None:
    _rl_config.useA85 = 0
    x, y, width, height = rect
    safe_img = image if image.mode in ("RGB", "RGBA") else image.convert("RGBA")
    owns_safe = safe_img is not image
    try:
        canvas.drawImage(
            ImageReader(safe_img),
            x,
            y,
            width=width,
            height=height,
            preserveAspectRatio=False,
            mask="auto",
        )
    finally:
        if owns_safe:
            safe_img.close()


def _merge_reportlab_layer(
    out_page: Any,
    canvas: Canvas,
    buffer: io.BytesIO,
) -> None:
    canvas.showPage()
    canvas.save()
    buffer.seek(0)
    layer_reader = PdfReader(buffer)
    out_page.merge_page(layer_reader.pages[0])


def _inserir_fundo_lossless_pdf(
    out_page: Any,
    source_page: Any | None,
    handle: Any,
    p_idx: int,
    pg_w_pt: float,
    pg_h_pt: float,
    target_mm: tuple[float, float] | None,
    fit_mode_eff: str,
    underlay_canvas: Canvas,
    underlay_buffer: io.BytesIO,
    underlay_images: list[io.BytesIO],
    *,
    page_adj: dict[str, Any] | None = None,
    export_dpi: int = 300,
) -> None:
    """Insere o fundo lossless usando imagem PNG ou conteudo PDF vetorial."""
    adj_norm = normalizar_ajuste_pagina(page_adj) if page_adj else None
    has_adj = bool(adj_norm and ajuste_ativo(adj_norm))
    needs_px = bool(adj_norm and ajuste_requer_raster_pixels(adj_norm))
    rot = int(adj_norm["rotation_deg"]) % 360 if adj_norm else 0
    swapped = rot in (90, 270)
    crop_vis = (
        (
            float(adj_norm["crop_left"]),
            float(adj_norm["crop_top"]),
            float(adj_norm["crop_right"]),
            float(adj_norm["crop_bottom"]),
        )
        if adj_norm
        else (0.0, 0.0, 0.0, 0.0)
    )

    if handle.is_pdf and needs_px and adj_norm is not None:
        clean_dpi = max(int(export_dpi), DOCUMENT_EXPORT_DPI)
        tw_clean = max(1, int(round(pg_w_pt * float(clean_dpi) / 72.0)))
        th_clean = max(1, int(round(pg_h_pt * float(clean_dpi) / 72.0)))
        cleaned = handle.rasterizar_ajustado(
            p_idx,
            tw_clean,
            th_clean,
            fit_mode=fit_mode_eff,
            adjustment=adj_norm,
        )
        try:
            _draw_pil_image(
                underlay_canvas,
                cleaned,
                (0.0, 0.0, pg_w_pt, pg_h_pt),
                underlay_images,
            )
        finally:
            cleaned.close()
        _merge_reportlab_layer(out_page, underlay_canvas, underlay_buffer)
        return

    if handle.is_pdf:
        if source_page is None:
            raise ValueError("PdfReader nao foi inicializado para o fundo vetorial.")
        source_page.transfer_rotation_to_content()
        source_box = source_page.cropbox
        src_x0 = float(source_box.left)
        src_y0 = float(source_box.bottom)
        src_x1 = float(source_box.right)
        src_y1 = float(source_box.top)
        src_w = max(1e-3, src_x1 - src_x0)
        src_h = max(1e-3, src_y1 - src_y0)
        if has_adj and any(c > 0.0 for c in crop_vis):
            ol, ot, or_, ob = mapear_crop_visual_para_origem(*crop_vis, rot)
            sx0 = src_x0 + src_w * ol
            sy0 = src_y0 + src_h * ob
            sx1 = src_x0 + src_w * (1.0 - or_)
            sy1 = src_y0 + src_h * (1.0 - ot)
            base_rect = (sx0, sy0, max(sx0 + 1e-3, sx1), max(sy0 + 1e-3, sy1))
        else:
            base_rect = (src_x0, src_y0, src_x1, src_y1)

        base_w = base_rect[2] - base_rect[0]
        base_h = base_rect[3] - base_rect[1]
        vis_src_w = base_h if swapped else base_w
        vis_src_h = base_w if swapped else base_h

        if target_mm is None:
            geom = {
                "dest_rect": (0.0, 0.0, pg_w_pt, pg_h_pt),
                "src_clip": (0.0, 0.0, vis_src_w, vis_src_h),
                "keep_proportion": False,
            }
        else:
            geom = calcular_geometria_encaixe(
                vis_src_w, vis_src_h, pg_w_pt, pg_h_pt, fit_mode_eff
            )
            dx0, dy0, dx1, dy1 = geom["dest_rect"]
            if fit_mode_eff == "contain" and (
                dx0 > 0.5 or dy0 > 0.5 or dx1 < pg_w_pt - 0.5 or dy1 < pg_h_pt - 0.5
            ):
                b_rgb = handle.amostrar_cor_borda(p_idx)
                if b_rgb != (255, 255, 255):
                    underlay_canvas.setFillColorRGB(
                        b_rgb[0] / 255.0, b_rgb[1] / 255.0, b_rgb[2] / 255.0
                    )
                    underlay_canvas.rect(0, 0, pg_w_pt, pg_h_pt, stroke=0, fill=1)

        clip_rect = base_rect
        if fit_mode_eff == "cover" and target_mm is not None:
            vx0, vy0, vx1, vy1 = geom["src_clip"]
            vcl = max(0.0, vx0 / max(1e-6, vis_src_w))
            vct = max(0.0, vy0 / max(1e-6, vis_src_h))
            vcr = max(0.0, (vis_src_w - vx1) / max(1e-6, vis_src_w))
            vcb = max(0.0, (vis_src_h - vy1) / max(1e-6, vis_src_h))
            col, cot, cor, cob = mapear_crop_visual_para_origem(
                vcl, vct, vcr, vcb, rot
            )
            bx0, by0, bx1, by1 = base_rect
            bw = bx1 - bx0
            bh = by1 - by0
            clip_rect = (
                bx0 + bw * col,
                by0 + bh * cob,
                bx0 + bw * (1.0 - cor),
                by0 + bh * (1.0 - cot),
            )

        source_page.cropbox = RectangleObject(clip_rect)
        _merge_reportlab_layer(out_page, underlay_canvas, underlay_buffer)
        dx0, dy0, dx1, dy1 = geom["dest_rect"]
        dest_x = float(dx0)
        dest_y = float(pg_h_pt - dy1)
        dest_w = float(dx1 - dx0)
        dest_h = float(dy1 - dy0)
        clip_x0, clip_y0, clip_x1, clip_y1 = clip_rect
        theta = math.radians(-rot)
        a = math.cos(theta)
        b = math.sin(theta)
        c = -math.sin(theta)
        d = math.cos(theta)
        corners = (
            (clip_x0, clip_y0),
            (clip_x0, clip_y1),
            (clip_x1, clip_y0),
            (clip_x1, clip_y1),
        )
        rotated = [(a * x + c * y, b * x + d * y) for x, y in corners]
        min_x = min(x for x, _ in rotated)
        max_x = max(x for x, _ in rotated)
        min_y = min(y for _, y in rotated)
        max_y = max(y for _, y in rotated)
        scale_x = dest_w / max(1e-6, max_x - min_x)
        scale_y = dest_h / max(1e-6, max_y - min_y)
        transform = Transformation(
            (
                a * scale_x,
                b * scale_y,
                c * scale_x,
                d * scale_y,
                dest_x - min_x * scale_x,
                dest_y - min_y * scale_y,
            )
        )
        out_page.merge_transformed_page(source_page, transform, over=True)
        return

    raw_img = handle.base_img
    assert raw_img is not None
    owns_img = False
    if has_adj and adj_norm is not None:
        base_img = aplicar_ajustes_imagem_pagina(
            raw_img, adj_norm, aplicar_geometria=True
        )
        owns_img = True
    else:
        base_img = raw_img

    try:
        orig_w, orig_h = base_img.size
        if target_mm is None:
            _draw_pil_image(
                underlay_canvas,
                base_img,
                (0.0, 0.0, pg_w_pt, pg_h_pt),
                underlay_images,
            )
            _merge_reportlab_layer(out_page, underlay_canvas, underlay_buffer)
            return

        geom = calcular_geometria_encaixe(
            float(orig_w), float(orig_h), pg_w_pt, pg_h_pt, fit_mode_eff
        )
        if fit_mode_eff == "cover":
            cx0, cy0, cx1, cy1 = geom["src_clip"]
            ix0 = max(0, min(orig_w - 1, int(round(cx0))))
            iy0 = max(0, min(orig_h - 1, int(round(cy0))))
            ix1 = max(ix0 + 1, min(orig_w, int(round(cx1))))
            iy1 = max(iy0 + 1, min(orig_h, int(round(cy1))))
            cropped = base_img.crop((ix0, iy0, ix1, iy1))
            try:
                _draw_pil_image(
                    underlay_canvas,
                    cropped,
                    (0.0, 0.0, pg_w_pt, pg_h_pt),
                    underlay_images,
                )
            finally:
                cropped.close()
            _merge_reportlab_layer(out_page, underlay_canvas, underlay_buffer)
            return

        if fit_mode_eff == "contain":
            dx0, dy0, dx1, dy1 = geom["dest_rect"]
            if dx0 > 0.5 or dy0 > 0.5 or dx1 < pg_w_pt - 0.5 or dy1 < pg_h_pt - 0.5:
                b_rgb = _amostrar_cor_borda_papel(base_img)
                if b_rgb != (255, 255, 255):
                    underlay_canvas.setFillColorRGB(
                        b_rgb[0] / 255.0, b_rgb[1] / 255.0, b_rgb[2] / 255.0
                    )
                    underlay_canvas.rect(0, 0, pg_w_pt, pg_h_pt, stroke=0, fill=1)

        dx0, dy0, dx1, dy1 = geom["dest_rect"]
        dest_rect = (
            float(dx0),
            float(pg_h_pt - dy1),
            float(dx1 - dx0),
            float(dy1 - dy0),
        )
        _draw_pil_image(underlay_canvas, base_img, dest_rect, underlay_images)
        _merge_reportlab_layer(out_page, underlay_canvas, underlay_buffer)
    finally:
        if owns_img:
            base_img.close()


def _renderizar_regiao_lossless_em_pagina(
    out_page: Canvas,
    image_buffers: list[io.BytesIO],
    reg: dict[str, Any],
    p_idx: int,
    r_idx: int,
    pg_w_pt: float,
    pg_h_pt: float,
    page_w_300: int,
    page_h_300: int,
    ref_rgb: Image.Image | None,
    *,
    dir_glifos: str | Path,
    cor_hex: str,
    escala: float,
    espacamento: float,
    ritmo_humano: bool,
    micro_norm: float,
    usar_latex: bool,
    modo_escaneado: bool,
    centralizar_equacoes: bool,
    seed: int | None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None,
    pasta_imagens: str | Path | None,
    preloaded_glyphs: Any,
    cell_height_px: float,
    cancel_event: threading.Event | None = None,
    page_optica: OpticaPaginaBase | None = None,
    pen_instrument: str = "ballpoint",
) -> tuple[dict[str, Any], list[str], bool]:
    """Renderiza uma regiao vetorialmente sobre o canvas PDF lossless."""
    reg_rect_pt = (
        reg["x"] * pg_w_pt,
        pg_h_pt - (reg["y"] + reg["h"]) * pg_h_pt,
        reg["w"] * pg_w_pt,
        reg["h"] * pg_h_pt,
    )
    box_w_300 = max(1, int(round(reg["w"] * page_w_300)))
    box_h_300 = max(1, int(round(reg["h"] * page_h_300)))
    x0_300 = max(0, min(page_w_300 - 1, int(round(reg["x"] * page_w_300))))
    y0_300 = max(0, min(page_h_300 - 1, int(round(reg["y"] * page_h_300))))
    x1_300 = max(
        x0_300 + 1, min(page_w_300, int(round((reg["x"] + reg["w"]) * page_w_300)))
    )
    y1_300 = max(
        y0_300 + 1, min(page_h_300, int(round((reg["y"] + reg["h"]) * page_h_300)))
    )

    reg_cor = reg["cor_hex"] or cor_hex
    reg_escala = float(reg["escala"]) if reg["escala"] is not None else float(escala)
    reg_pauta_mm = reg["espacamento_linha_mm"]
    reg_align = str(reg.get("align") or "left")
    reg_valign = str(reg.get("valign") or "top")
    reg_bg_fill = str(reg.get("bg_fill") or "transparent")
    reg_bg_shape = str(reg.get("bg_shape") or "rect")
    reg_padding_pct = float(reg.get("padding_pct") or 0.0)
    reg_rotation_deg = float(reg.get("rotation_deg") or 0.0)
    reg_outline_px = int(reg.get("outline_px") or 0)
    reg_outline_color = str(reg.get("outline_color") or DEFAULT_OUTLINE_COLOR)
    is_rotated = abs(reg_rotation_deg) >= 1e-3

    if reg_bg_fill == "white" and not is_rotated:
        rx, ry, rw, rh = reg_rect_pt
        out_page.setFillColorRGB(1.0, 1.0, 1.0)
        if reg_bg_shape == "ellipse":
            out_page.ellipse(rx, ry, rx + rw, ry + rh, stroke=0, fill=1)
        elif reg_bg_shape == "rounded":
            radius = min(rw, rh) * 0.18
            out_page.roundRect(
                rx, ry, rw, rh, radius, stroke=0, fill=1
            )
        else:
            out_page.rect(rx, ry, rw, rh, stroke=0, fill=1)

    if not reg["text"].strip():
        if reg_bg_fill == "white" and is_rotated:
            empty_bg = desenhar_fundo_balao_rgba(box_w_300, box_h_300, reg_bg_shape)
            rot_bg = rotacionar_regiao_rgba(empty_bg, reg_rotation_deg)
            empty_bg.close()
            try:
                rx, ry, rw, rh = reg_rect_pt
                rotated_w_pt = float(rot_bg.width) * rw / float(max(1, box_w_300))
                rotated_h_pt = float(rot_bg.height) * rh / float(max(1, box_h_300))
                cx_pt = rx + rw / 2.0
                cy_pt = ry + rh / 2.0
                rot_rect_pt = (
                    cx_pt - rotated_w_pt / 2.0,
                    cy_pt - rotated_h_pt / 2.0,
                    rotated_w_pt,
                    rotated_h_pt,
                )
                _draw_pil_image(out_page, rot_bg, rot_rect_pt, image_buffers)
            finally:
                rot_bg.close()
        return (
            {
                "id": reg["id"],
                "label": reg["label"],
                "page": p_idx,
                "overflow": False,
                "detected_lines": 0,
                "ausentes": [],
                "bbox_px": [x0_300, y0_300, x1_300, y1_300],
            },
            [],
            False,
        )

    baselines_300: list[float] | None = None
    detected_lines = 0
    if (
        reg_pauta_mm is None
        and reg_bg_fill != "white"
        and not is_rotated
        and ref_rgb is not None
    ):
        rw_ref, rh_ref = ref_rgb.size
        rx0 = max(0, min(rw_ref - 1, int(round(reg["x"] * rw_ref))))
        ry0 = max(0, min(rh_ref - 1, int(round(reg["y"] * rh_ref))))
        rx1 = max(rx0 + 1, min(rw_ref, int(round((reg["x"] + reg["w"]) * rw_ref))))
        ry1 = max(ry0 + 1, min(rh_ref, int(round((reg["y"] + reg["h"]) * rh_ref))))
        crop_ref = ref_rgb.crop((rx0, ry0, rx1, ry1))
        try:
            ref_dpi = 150
            lh_fb_local = max(
                12.0 * (ref_dpi / float(DOCUMENT_EXPORT_DPI)),
                cell_height_px * 0.92 * reg_escala * ((ry1 - ry0) / float(box_h_300)),
            )
            linhas_locais = detectar_pautas_regiao(
                crop_ref,
                line_height_fallback=lh_fb_local,
                dpi=ref_dpi,
            )
        finally:
            crop_ref.close()
        if linhas_locais:
            scale_y_300 = box_h_300 / float(max(1, ry1 - ry0))
            baselines_300 = [float(ly) * scale_y_300 for ly in linhas_locais]
            detected_lines = len(baselines_300)

    reg_seed = (
        _derivar_subseed(seed, "region", p_idx, r_idx, reg["id"])
        if seed is not None
        else None
    )
    box_meta: dict[str, Any] = {}
    reg_pages, reg_ausentes = _renderizar_paginas_core(
        texto=reg["text"],
        glifos_dir=dir_glifos,
        pauta=False,
        cor=reg_cor,
        escala=reg_escala,
        espacamento=espacamento,
        seed=reg_seed,
        latex=usar_latex,
        ritmo_humano=ritmo_humano,
        modo_escaneado=False,
        centralizar_equacoes=centralizar_equacoes,
        pauta_mm=reg_pauta_mm,
        micro_variacao=micro_norm,
        figuras=figuras,
        pasta_imagens=pasta_imagens,
        _box_size=(box_w_300, box_h_300),
        _box_baselines=baselines_300,
        _box_align=reg_align,
        _box_shape=reg_bg_shape,
        _box_padding_pct=reg_padding_pct,
        _box_extra_pad_px=reg_outline_px,
        _preloaded_glyphs=preloaded_glyphs,
        _transparent_canvas=True,
        _box_meta_out=box_meta,
        cancel_event=cancel_event,
    )

    if not reg_pages or (cancel_event is not None and cancel_event.is_set()):
        for pg in reg_pages:
            with contextlib.suppress(Exception):
                pg.close()
        return (
            {
                "id": reg["id"],
                "label": reg["label"],
                "page": p_idx,
                "overflow": False,
                "detected_lines": detected_lines,
                "ausentes": [],
                "bbox_px": [x0_300, y0_300, x1_300, y1_300],
                "cancelled": True,
            },
            [],
            False,
        )

    region_rgba = reg_pages[0]
    is_overflow = bool(box_meta.get("overflow", False))
    try:
        region_rgba = _aplicar_valign_regiao(
            region_rgba, reg_valign, is_overflow, box_w_300, box_h_300
        )
        reg_pen_inst = normalizar_pen_instrument(
            reg.get("pen_instrument") or pen_instrument
        )
        if reg_pen_inst != "ballpoint":
            inst_seed = (
                _derivar_subseed(
                    seed, "pen_instrument", reg_pen_inst, p_idx, r_idx, reg["id"]
                )
                if seed is not None
                else None
            )
            inst_arr = aplicar_instrumento_tinta(
                np.asarray(region_rgba, dtype=np.uint8),
                reg_pen_inst,
                random.Random(inst_seed),
                dpi=DOCUMENT_EXPORT_DPI,
            )
            region_rgba.close()
            region_rgba = Image.fromarray(inst_arr, mode="RGBA")
        if modo_escaneado:
            ink_seed = (
                _derivar_subseed(seed, "scan_ink", p_idx, r_idx, reg["id"])
                if seed is not None
                else None
            )
            fin_rgba = _finalizar_tinta_escaneada(
                region_rgba, random.Random(ink_seed), dpi=DOCUMENT_EXPORT_DPI
            )
            region_rgba.close()
            region_rgba = fin_rgba

        if _optica_requer_casamento(page_optica) and _regiao_elegivel_casamento_optico(
            reg, cor_hex
        ):
            opt_seed = (
                _derivar_subseed(seed, "opt_match", p_idx, r_idx, reg["id"])
                if seed is not None
                else None
            )
            opt_rgba = aplicar_casamento_optico_tinta(
                region_rgba,
                page_optica,
                random.Random(opt_seed),
                dpi=DOCUMENT_EXPORT_DPI,
            )
            region_rgba.close()
            region_rgba = opt_rgba

        if reg_outline_px > 0:
            halo_rgba = aplicar_contorno_halo_rgba(
                region_rgba, reg_outline_px, reg_outline_color
            )
            region_rgba.close()
            region_rgba = halo_rgba

        if is_rotated:
            if reg_bg_fill == "white":
                bg_rgba = desenhar_fundo_balao_rgba(
                    box_w_300, box_h_300, reg_bg_shape
                )
                try:
                    merged = Image.alpha_composite(bg_rgba, region_rgba)
                finally:
                    bg_rgba.close()
                region_rgba.close()
                region_rgba = merged
            rot_rgba = rotacionar_regiao_rgba(region_rgba, reg_rotation_deg)
            region_rgba.close()
            region_rgba = rot_rgba
            rx, ry, rw, rh = reg_rect_pt
            rotated_w_pt = (
                float(region_rgba.width) * rw / float(max(1, box_w_300))
            )
            rotated_h_pt = (
                float(region_rgba.height) * rh / float(max(1, box_h_300))
            )
            cx_pt = rx + rw / 2.0
            cy_pt = ry + rh / 2.0
            insert_rect = (
                cx_pt - rotated_w_pt / 2.0,
                cy_pt - rotated_h_pt / 2.0,
                rotated_w_pt,
                rotated_h_pt,
            )
        else:
            insert_rect = reg_rect_pt

        _draw_pil_image(out_page, region_rgba, insert_rect, image_buffers)
    finally:
        region_rgba.close()

    return (
        {
            "id": reg["id"],
            "label": reg["label"],
            "page": p_idx,
            "overflow": is_overflow,
            "detected_lines": detected_lines,
            "ausentes": list(reg_ausentes),
            "bbox_px": [x0_300, y0_300, x1_300, y1_300],
        },
        list(reg_ausentes),
        is_overflow,
    )


def _cancelled_regions_result(page_count: int = 0) -> dict[str, Any]:
    return {
        "pages": [],
        "page_indices": [],
        "page_count": int(page_count),
        "page_sizes_pt": [],
        "page_sizes_mm": [],
        "regions_meta": [],
        "overflow_ids": [],
        "caracteres_ausentes": [],
        "pdf": None,
        "cancelled": True,
    }


def renderizar_lista_pdf_regioes(
    documento: str | Path | bytes,
    regioes: list[dict[str, Any]],
    dir_glifos: str | Path = "glifos",
    *,
    cor_hex: str = "#141414",
    escala: float = 0.68,
    espacamento: float = 0.85,
    ritmo_humano: bool = True,
    micro_variacao: float = 0.5,
    usar_latex: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    dpi: int = 300,
    page_index: int | None = None,
    saida_pdf: str | Path | None = None,
    filename: str | None = None,
    retornar_paginas: bool = True,
    page_size_preset: str = "original",
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
    export_quality: str = "lossless",
    scan_effect_scope: str = "ink_only",
    page_adjustments: dict[str, dict[str, Any]] | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], Any] | None = None,
    pen_instrument: str = "ballpoint",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> dict[str, Any]:
    """Renderiza regioes manuscritas sobre todas (ou uma) pagina de um PDF ou imagem."""
    escala = _validate_finite_float(escala, "escala", positive=True)
    espacamento = _validate_finite_float(espacamento, "espacamento", positive=True)
    if seed is not None:
        seed = _validate_strict_int(seed, "seed")
    parse_hex_color(cor_hex)
    micro_norm = _normalizar_micro_variacao(micro_variacao)
    global_pen_inst = normalizar_pen_instrument(pen_instrument)
    raw_reg_instruments = [
        entry.get("pen_instrument") if isinstance(entry, dict) else None
        for entry in (regioes or [])
    ]
    regioes_norm = normalizar_regioes(regioes)
    for idx_r, reg_n in enumerate(regioes_norm):
        raw_inst = (
            raw_reg_instruments[idx_r] if idx_r < len(raw_reg_instruments) else None
        )
        if raw_inst is not None and str(raw_inst).strip():
            reg_n["pen_instrument"] = normalizar_pen_instrument(raw_inst)
        else:
            reg_n["pen_instrument"] = global_pen_inst
    adj_map = normalizar_mapa_ajustes_paginas(page_adjustments)
    finish_eff = resolver_finish_mode(finish_mode, modo_escaneado)
    is_desk_photo = finish_eff == "desk_photo" and not transparent_ink
    modo_scan_eff = finish_eff == "flat_scanner"
    transparent_scan = transparent_ink and (
        modo_escaneado or finish_eff == "flat_scanner"
    )

    fit_mode_eff = str(page_fit_mode or "contain").strip().lower()
    if fit_mode_eff not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {page_fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )
    target_mm = resolver_dimensoes_pagina_alvo(
        page_size_preset=page_size_preset,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        page_orientation=page_orientation,
    )
    quality_cfg = normalizar_qualidade_exportacao(
        export_quality=export_quality,
        scan_effect_scope=scan_effect_scope,
    )
    quality_eff = quality_cfg["export_quality"]
    scan_scope_eff = quality_cfg["scan_effect_scope"]

    if cancel_event is not None and cancel_event.is_set():
        return _cancelled_regions_result(0)

    regioes_por_pagina: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for r_idx, reg in enumerate(regioes_norm):
        regioes_por_pagina.setdefault(int(reg["page"]), []).append((r_idx, reg))

    rendered_pages: list[Image.Image] = []
    page_sizes_pt: list[tuple[float, float]] = []
    regions_meta: list[dict[str, Any]] = []
    overflow_ids: list[str] = []
    ausentes_total: set[str] = set()
    pdf_out_str: str | None = None
    out_pdf_writer: PdfWriter | None = None
    pdf_out: Path | None = None
    source_stream: Any | None = None
    source_reader: PdfReader | None = None
    source_pdf_writer: PdfWriter | None = None
    keep_pages_in_memory = bool(retornar_paginas or saida_pdf is None)
    use_lossless_pdf = (
        saida_pdf is not None
        and quality_eff == "lossless"
        and not is_desk_photo
        and not (modo_scan_eff and scan_scope_eff == "full_page")
    )

    if saida_pdf is not None:
        pdf_out = Path(saida_pdf)
        if pdf_out.suffix.lower() != ".pdf":
            pdf_out = pdf_out.with_name(f"{pdf_out.name}.pdf")
        pdf_out.parent.mkdir(parents=True, exist_ok=True)
        out_pdf_writer = PdfWriter()
        out_pdf_writer.add_metadata(
            {"/Title": "handwrite-py - Lista preenchida por regioes"}
        )

    preloaded_glyphs = _carregar_glifos(Path(dir_glifos))
    meta_glyphs = preloaded_glyphs[0]
    cell_height_px = float(meta_glyphs.get("cell_height_px", 195.0))
    dpi_scale_local = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)

    page_count = 0
    cancelled = False
    try:
        with abrir_documento_completo(documento, filename=filename) as handle:
            if handle.is_pdf and use_lossless_pdf:
                source_stream = (
                    io.BytesIO(documento)
                    if isinstance(documento, bytes)
                    else Path(documento).open("rb")
                )
                source_reader = PdfReader(source_stream, strict=False)
                if source_reader.is_encrypted:
                    try:
                        decrypted = source_reader.decrypt("")
                    except Exception:
                        decrypted = 0
                    if not decrypted:
                        safe_name = (
                            str(filename or "documento.pdf")
                            if isinstance(documento, bytes)
                            else Path(documento).name
                        )
                        raise ValueError(
                            f"O arquivo PDF '{safe_name}' esta protegido por senha e nao pode ser aberto."
                        )
                source_pdf_writer = PdfWriter(clone_from=source_reader)
            page_count = int(handle.info["page_count"])
            pages_info = handle.info["pages"]

            if page_index is not None:
                if (
                    isinstance(page_index, bool)
                    or int(page_index) < 0
                    or int(page_index) >= page_count
                ):
                    raise IndexError(
                        f"page_index {page_index} fora do intervalo (total: {page_count})."
                    )
                target_pages = [int(page_index)]
            else:
                target_pages = list(range(page_count))

            total_target_pages = len(target_pages)
            for step_idx, p_idx in enumerate(target_pages, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                p_meta = pages_info[p_idx]
                page_regions = regioes_por_pagina.get(p_idx, [])
                raw_p_adj = adj_map.get(str(p_idx))
                p_adj = normalizar_ajuste_pagina(raw_p_adj) if raw_p_adj else None
                eff_fit_mode = str((p_adj and p_adj["fit_mode"]) or fit_mode_eff)
                if target_mm is not None:
                    tw_mm, th_mm = target_mm
                    w_pt = mm_to_pt(tw_mm)
                    h_pt = mm_to_pt(th_mm)
                    page_w_300 = mm_to_px(tw_mm, DOCUMENT_EXPORT_DPI)
                    page_h_300 = mm_to_px(th_mm, DOCUMENT_EXPORT_DPI)
                else:
                    w_pt, h_pt = _calcular_dims_visuais_pagina(
                        float(p_meta["width_pt"]),
                        float(p_meta["height_pt"]),
                        p_adj,
                    )
                    w_300_f, h_300_f = _calcular_dims_visuais_pagina(
                        float(p_meta["width_px_300"]),
                        float(p_meta["height_px_300"]),
                        p_adj,
                    )
                    page_w_300 = max(1, int(round(w_300_f)))
                    page_h_300 = max(1, int(round(h_300_f)))
                pg_size = (float(w_pt), float(h_pt))

                # Caminho A: composicao vetorial/lossless com pypdf e reportlab.
                if use_lossless_pdf and out_pdf_writer is not None:
                    out_page = out_pdf_writer.add_blank_page(
                        width=pg_size[0], height=pg_size[1]
                    )
                    underlay_buffer = io.BytesIO()
                    underlay_canvas = Canvas(
                        underlay_buffer, pagesize=pg_size, pageCompression=1
                    )
                    underlay_images: list[io.BytesIO] = []
                    try:
                        _inserir_fundo_lossless_pdf(
                            out_page,
                            source_pdf_writer.pages[p_idx]
                            if source_pdf_writer is not None
                            else None,
                            handle,
                            p_idx,
                            pg_size[0],
                            pg_size[1],
                            target_mm,
                            eff_fit_mode,
                            underlay_canvas,
                            underlay_buffer,
                            underlay_images,
                            page_adj=p_adj,
                            export_dpi=dpi,
                        )
                    finally:
                        underlay_buffer.close()
                        for image_buffer in underlay_images:
                            image_buffer.close()
                    overlay_buffer = io.BytesIO()
                    overlay_canvas = Canvas(
                        overlay_buffer, pagesize=pg_size, pageCompression=1
                    )
                    overlay_images: list[io.BytesIO] = []
                    needs_line_detect = any(
                        reg["text"].strip()
                        and reg["espacamento_linha_mm"] is None
                        and str(reg.get("bg_fill") or "transparent") != "white"
                        for _, reg in page_regions
                    )
                    needs_optics_a = any(
                        _regiao_elegivel_casamento_optico(reg, cor_hex)
                        for _, reg in page_regions
                    )
                    ref_rgb: Image.Image | None = None
                    page_optica_a: OpticaPaginaBase | None = None
                    try:
                        if needs_line_detect or needs_optics_a:
                            if target_mm is not None:
                                ref_w_px = mm_to_px(target_mm[0], 150)
                                ref_h_px = mm_to_px(target_mm[1], 150)
                                ref_rgb = handle.rasterizar_ajustado(
                                    p_idx,
                                    ref_w_px,
                                    ref_h_px,
                                    eff_fit_mode,
                                    adjustment=p_adj,
                                )
                            else:
                                ref_rgb, _, _ = handle.rasterizar(
                                    p_idx, 150, adjustment=p_adj
                                )
                            if needs_optics_a and ref_rgb is not None:
                                page_optica_a = analisar_optica_pagina_base(
                                    ref_rgb, dpi=150
                                )
                        for r_idx, reg in page_regions:
                            if cancel_event is not None and cancel_event.is_set():
                                cancelled = True
                                break
                            r_meta, r_aus, r_ov = _renderizar_regiao_lossless_em_pagina(
                                overlay_canvas,
                                overlay_images,
                                reg,
                                p_idx,
                                r_idx,
                                pg_size[0],
                                pg_size[1],
                                page_w_300,
                                page_h_300,
                                ref_rgb,
                                dir_glifos=dir_glifos,
                                cor_hex=cor_hex,
                                escala=escala,
                                espacamento=espacamento,
                                ritmo_humano=ritmo_humano,
                                micro_norm=micro_norm,
                                usar_latex=usar_latex,
                                modo_escaneado=modo_scan_eff,
                                centralizar_equacoes=centralizar_equacoes,
                                seed=seed,
                                figuras=figuras,
                                pasta_imagens=pasta_imagens,
                                preloaded_glyphs=preloaded_glyphs,
                                cell_height_px=cell_height_px,
                                cancel_event=cancel_event,
                                page_optica=page_optica_a,
                                pen_instrument=global_pen_inst,
                            )
                            if r_meta.get("cancelled") or (
                                cancel_event is not None and cancel_event.is_set()
                            ):
                                cancelled = True
                                break
                            regions_meta.append(r_meta)
                            ausentes_total.update(r_aus)
                            if r_ov:
                                overflow_ids.append(reg["id"])
                        if cancelled:
                            break
                        _merge_reportlab_layer(
                            out_page, overlay_canvas, overlay_buffer
                        )
                    finally:
                        if ref_rgb is not None:
                            ref_rgb.close()
                        overlay_buffer.close()
                        for image_buffer in overlay_images:
                            image_buffer.close()
                    if cancelled:
                        break
                    page_sizes_pt.append(pg_size)
                    if not keep_pages_in_memory:
                        if progress_cb is not None:
                            progress_cb(step_idx, total_target_pages, "rendering")
                        continue

                # Caminho B: Rasterizacao em 1 passagem (previa, print_600, standard_300, web, full_page).
                if target_mm is not None:
                    tw_px = mm_to_px(target_mm[0], dpi)
                    th_px = mm_to_px(target_mm[1], dpi)
                    page_rgb = handle.rasterizar_ajustado(
                        p_idx, tw_px, th_px, eff_fit_mode, adjustment=p_adj
                    )
                else:
                    page_rgb, _, _ = handle.rasterizar(
                        p_idx, dpi, adjustment=p_adj
                    )

                if transparent_ink:
                    page_size = page_rgb.size
                    page_rgb.close()
                    page_rgb = Image.new("RGBA", page_size, (0, 0, 0, 0))

                camada_tinta_page: Image.Image | None = None
                final_page_img: Image.Image | None = None
                appended_page = False
                collect_meta_now = not (
                    use_lossless_pdf and out_pdf_writer is not None
                )
                try:
                    page_w, page_h = page_rgb.size
                    has_active_regions = any(
                        reg["text"].strip() for _, reg in page_regions
                    )
                    apply_scan_full = (
                        not transparent_ink
                        and modo_scan_eff
                        and scan_scope_eff == "full_page"
                    )
                    apply_scan_ink = (
                        (modo_scan_eff and scan_scope_eff == "ink_only")
                        or transparent_scan
                    ) and has_active_regions
                    camada_tinta_page = (
                        Image.new("RGBA", (page_w, page_h), (0, 0, 0, 0))
                        if (apply_scan_full or apply_scan_ink)
                        else None
                    )
                    needs_optics_b = not transparent_ink and any(
                        _regiao_elegivel_casamento_optico(reg, cor_hex)
                        for _, reg in page_regions
                    )
                    page_optica_b: OpticaPaginaBase | None = (
                        analisar_optica_pagina_base(page_rgb, dpi=dpi)
                        if needs_optics_b
                        else None
                    )

                    for r_idx, reg in page_regions:
                        if cancel_event is not None and cancel_event.is_set():
                            cancelled = True
                            break
                        x0 = max(0, min(page_w - 1, int(round(reg["x"] * page_w))))
                        y0 = max(0, min(page_h - 1, int(round(reg["y"] * page_h))))
                        x1 = max(
                            x0 + 1,
                            min(page_w, int(round((reg["x"] + reg["w"]) * page_w))),
                        )
                        y1 = max(
                            y0 + 1,
                            min(page_h, int(round((reg["y"] + reg["h"]) * page_h))),
                        )
                        box_w = x1 - x0
                        box_h = y1 - y0
                        box_w_300 = max(1, int(round(reg["w"] * page_w_300)))
                        box_h_300 = max(1, int(round(reg["h"] * page_h_300)))

                        reg_cor = reg["cor_hex"] or cor_hex
                        reg_escala = (
                            float(reg["escala"])
                            if reg["escala"] is not None
                            else float(escala)
                        )
                        reg_pauta_mm = reg["espacamento_linha_mm"]
                        reg_align = str(reg.get("align") or "left")
                        reg_valign = str(reg.get("valign") or "top")
                        reg_bg_fill = str(reg.get("bg_fill") or "transparent")
                        reg_bg_shape = str(reg.get("bg_shape") or "rect")
                        reg_padding_pct = float(reg.get("padding_pct") or 0.0)
                        reg_rotation_deg = float(reg.get("rotation_deg") or 0.0)
                        reg_outline_px = int(reg.get("outline_px") or 0)
                        reg_outline_color = str(
                            reg.get("outline_color") or DEFAULT_OUTLINE_COLOR
                        )
                        is_rotated = abs(reg_rotation_deg) >= 1e-3

                        if (
                            not transparent_ink
                            and reg_bg_fill == "white"
                            and not is_rotated
                        ):
                            bg_shape_img = desenhar_fundo_balao_rgba(
                                box_w, box_h, reg_bg_shape
                            )
                            try:
                                _renderer._compor_regiao_rgba_em_pagina(
                                    page_rgb,
                                    bg_shape_img,
                                    x0,
                                    y0,
                                    source_over=True,
                                )
                            finally:
                                bg_shape_img.close()

                        if not reg["text"].strip():
                            if (
                                not transparent_ink
                                and reg_bg_fill == "white"
                                and is_rotated
                            ):
                                empty_bg = desenhar_fundo_balao_rgba(
                                    box_w, box_h, reg_bg_shape
                                )
                                rot_bg = rotacionar_regiao_rgba(
                                    empty_bg, reg_rotation_deg
                                )
                                empty_bg.close()
                                try:
                                    cx_px = x0 + box_w / 2.0
                                    cy_px = y0 + box_h / 2.0
                                    rx_px = int(round(cx_px - rot_bg.width / 2.0))
                                    ry_px = int(round(cy_px - rot_bg.height / 2.0))
                                    _renderer._compor_regiao_rgba_em_pagina(
                                        page_rgb,
                                        rot_bg,
                                        rx_px,
                                        ry_px,
                                        source_over=True,
                                    )
                                finally:
                                    rot_bg.close()
                            if collect_meta_now:
                                regions_meta.append(
                                    {
                                        "id": reg["id"],
                                        "label": reg["label"],
                                        "page": p_idx,
                                        "overflow": False,
                                        "detected_lines": 0,
                                        "ausentes": [],
                                        "bbox_px": [x0, y0, x1, y1],
                                    }
                                )
                            continue

                        baselines_300: list[float] | None = None
                        detected_lines = 0
                        if (
                            not transparent_ink
                            and
                            reg_pauta_mm is None
                            and reg_bg_fill != "white"
                            and not is_rotated
                        ):
                            crop_rgb = page_rgb.crop((x0, y0, x1, y1))
                            try:
                                lh_fb_local = max(
                                    12.0 * dpi_scale_local,
                                    cell_height_px
                                    * 0.92
                                    * reg_escala
                                    * (box_h / float(box_h_300)),
                                )
                                linhas_locais = detectar_pautas_regiao(
                                    crop_rgb,
                                    line_height_fallback=lh_fb_local,
                                    dpi=dpi,
                                )
                            finally:
                                crop_rgb.close()
                            if linhas_locais:
                                scale_y_300 = box_h_300 / float(max(1, box_h))
                                baselines_300 = [
                                    float(ly) * scale_y_300 for ly in linhas_locais
                                ]
                                detected_lines = len(baselines_300)

                        reg_seed = (
                            _derivar_subseed(seed, "region", p_idx, r_idx, reg["id"])
                            if seed is not None
                            else None
                        )
                        box_meta: dict[str, Any] = {}
                        reg_pages, reg_ausentes = _renderizar_paginas_core(
                            texto=reg["text"],
                            glifos_dir=dir_glifos,
                            pauta=False,
                            cor=reg_cor,
                            escala=reg_escala,
                            espacamento=espacamento,
                            seed=reg_seed,
                            latex=usar_latex,
                            ritmo_humano=ritmo_humano,
                            modo_escaneado=False,
                            centralizar_equacoes=centralizar_equacoes,
                            pauta_mm=reg_pauta_mm,
                            micro_variacao=micro_norm,
                            figuras=figuras,
                            pasta_imagens=pasta_imagens,
                            _box_size=(box_w_300, box_h_300),
                            _box_baselines=baselines_300,
                            _box_align=reg_align,
                            _box_shape=reg_bg_shape,
                            _box_padding_pct=reg_padding_pct,
                            _box_extra_pad_px=reg_outline_px,
                            _preloaded_glyphs=preloaded_glyphs,
                            _transparent_canvas=True,
                            _box_meta_out=box_meta,
                            cancel_event=cancel_event,
                        )

                        if not reg_pages or (
                            cancel_event is not None and cancel_event.is_set()
                        ):
                            for pg_part in reg_pages:
                                with contextlib.suppress(Exception):
                                    pg_part.close()
                            cancelled = True
                            break

                        region_rgba = reg_pages[0]
                        is_overflow = bool(box_meta.get("overflow", False))
                        try:
                            region_rgba = _aplicar_valign_regiao(
                                region_rgba,
                                reg_valign,
                                is_overflow,
                                box_w_300,
                                box_h_300,
                            )
                            if region_rgba.size != (box_w, box_h):
                                if (
                                    region_rgba.width < 32767
                                    and region_rgba.height < 32767
                                    and box_w < 32767
                                    and box_h < 32767
                                ):
                                    resized_u8 = cv2.resize(
                                        np.asarray(region_rgba, dtype=np.uint8),
                                        (box_w, box_h),
                                        interpolation=cv2.INTER_CUBIC,
                                    )
                                    resized_rgba = Image.fromarray(
                                        resized_u8, mode="RGBA"
                                    )
                                else:
                                    resized_rgba = region_rgba.resize(
                                        (box_w, box_h),
                                        resample=Image.Resampling.LANCZOS,
                                    )
                            else:
                                resized_rgba = region_rgba

                            needs_source_over = not transparent_ink and (
                                reg_outline_px > 0
                                or (reg_bg_fill == "white" and is_rotated)
                            )
                            work_rgba = resized_rgba
                            owns_work = resized_rgba is not region_rgba
                            try:
                                reg_pen_inst = normalizar_pen_instrument(
                                    reg.get("pen_instrument") or global_pen_inst
                                )
                                if reg_pen_inst != "ballpoint":
                                    inst_seed = (
                                        _derivar_subseed(
                                            seed,
                                            "pen_instrument",
                                            reg_pen_inst,
                                            p_idx,
                                            r_idx,
                                            reg["id"],
                                        )
                                        if seed is not None
                                        else None
                                    )
                                    inst_arr = aplicar_instrumento_tinta(
                                        np.asarray(work_rgba, dtype=np.uint8),
                                        reg_pen_inst,
                                        random.Random(inst_seed),
                                        dpi=dpi,
                                    )
                                    inst_img = Image.fromarray(inst_arr, mode="RGBA")
                                    if owns_work:
                                        work_rgba.close()
                                    work_rgba = inst_img
                                    owns_work = True
                                if not transparent_ink and _optica_requer_casamento(
                                    page_optica_b
                                ) and _regiao_elegivel_casamento_optico(reg, cor_hex):
                                    opt_seed = (
                                        _derivar_subseed(
                                            seed, "opt_match", p_idx, r_idx, reg["id"]
                                        )
                                        if seed is not None
                                        else None
                                    )
                                    opt_img = aplicar_casamento_optico_tinta(
                                        work_rgba,
                                        page_optica_b,
                                        random.Random(opt_seed),
                                        dpi=dpi,
                                    )
                                    if owns_work:
                                        work_rgba.close()
                                    work_rgba = opt_img
                                    owns_work = True
                                if needs_source_over:
                                    if apply_scan_ink or apply_scan_full:
                                        ink_seed = (
                                            _derivar_subseed(
                                                seed, "scan_ink", p_idx, r_idx, reg["id"]
                                            )
                                            if seed is not None
                                            else None
                                        )
                                        fin_ink = _finalizar_tinta_escaneada(
                                            work_rgba, random.Random(ink_seed), dpi=dpi
                                        )
                                        if owns_work:
                                            work_rgba.close()
                                        work_rgba = fin_ink
                                        owns_work = True
                                    if reg_outline_px > 0:
                                        eff_outline = max(
                                            1,
                                            int(
                                                round(
                                                    reg_outline_px
                                                    * box_w
                                                    / float(max(1, box_w_300))
                                                )
                                            ),
                                        )
                                        halo_img = aplicar_contorno_halo_rgba(
                                            work_rgba, eff_outline, reg_outline_color
                                        )
                                        if owns_work:
                                            work_rgba.close()
                                        work_rgba = halo_img
                                        owns_work = True
                                    if (
                                        not transparent_ink
                                        and reg_bg_fill == "white"
                                        and is_rotated
                                    ):
                                        bg_rot = desenhar_fundo_balao_rgba(
                                            box_w, box_h, reg_bg_shape
                                        )
                                        try:
                                            merged = Image.alpha_composite(
                                                bg_rot, work_rgba
                                            )
                                        finally:
                                            bg_rot.close()
                                        if owns_work:
                                            work_rgba.close()
                                        work_rgba = merged
                                        owns_work = True
                                    if is_rotated:
                                        rot_img = rotacionar_regiao_rgba(
                                            work_rgba, reg_rotation_deg
                                        )
                                        if owns_work:
                                            work_rgba.close()
                                        work_rgba = rot_img
                                        owns_work = True
                                        cx_px = x0 + box_w / 2.0
                                        cy_px = y0 + box_h / 2.0
                                        px0 = int(round(cx_px - work_rgba.width / 2.0))
                                        py0 = int(round(cy_px - work_rgba.height / 2.0))
                                    else:
                                        px0, py0 = x0, y0
                                    _renderer._compor_regiao_rgba_em_pagina(
                                        page_rgb,
                                        work_rgba,
                                        px0,
                                        py0,
                                        source_over=not transparent_ink,
                                        modo_escaneado=transparent_ink,
                                    )
                                else:
                                    if is_rotated:
                                        rot_img = rotacionar_regiao_rgba(
                                            work_rgba, reg_rotation_deg
                                        )
                                        if owns_work:
                                            work_rgba.close()
                                        work_rgba = rot_img
                                        owns_work = True
                                        cx_px = x0 + box_w / 2.0
                                        cy_px = y0 + box_h / 2.0
                                        px0 = int(round(cx_px - work_rgba.width / 2.0))
                                        py0 = int(round(cy_px - work_rgba.height / 2.0))
                                    else:
                                        px0, py0 = x0, y0
                                    if camada_tinta_page is not None:
                                        _renderer._compor_regiao_rgba_em_pagina(
                                            camada_tinta_page,
                                            work_rgba,
                                            px0,
                                            py0,
                                            modo_escaneado=True,
                                        )
                                    else:
                                        _renderer._compor_regiao_rgba_em_pagina(
                                            page_rgb,
                                            work_rgba,
                                            px0,
                                            py0,
                                            modo_escaneado=transparent_ink,
                                        )
                            finally:
                                if owns_work:
                                    work_rgba.close()
                        finally:
                            region_rgba.close()

                        if collect_meta_now:
                            if is_overflow:
                                overflow_ids.append(reg["id"])
                            ausentes_total.update(reg_ausentes)
                            regions_meta.append(
                                {
                                    "id": reg["id"],
                                    "label": reg["label"],
                                    "page": p_idx,
                                    "overflow": is_overflow,
                                    "detected_lines": detected_lines,
                                    "ausentes": list(reg_ausentes),
                                    "bbox_px": [x0, y0, x1, y1],
                                }
                            )

                    if cancelled or (
                        cancel_event is not None and cancel_event.is_set()
                    ):
                        cancelled = True
                        break

                    if transparent_ink:
                        if apply_scan_ink and camada_tinta_page is not None:
                            scan_seed = (
                                _derivar_subseed(seed, "scan_ink_page", p_idx)
                                if seed is not None
                                else None
                            )
                            final_page_img = _finalizar_tinta_escaneada(
                                camada_tinta_page,
                                random.Random(scan_seed),
                                dpi=dpi,
                            )
                            page_rgb.close()
                            camada_tinta_page.close()
                            camada_tinta_page = None
                        else:
                            final_page_img = page_rgb
                    elif apply_scan_full and camada_tinta_page is not None:
                        scan_seed = (
                            _derivar_subseed(seed, "scan_page", p_idx)
                            if seed is not None
                            else None
                        )
                        scanned_img = _finalizar_pagina_escaneada(
                            camada_tinta_page,
                            False,
                            0.0,
                            80.0,
                            page_w,
                            page_h,
                            random.Random(scan_seed),
                            fundo_base=page_rgb,
                            dpi=dpi,
                            page_index=p_idx,
                        )
                        if scanned_img.mode == "RGB":
                            final_page_img = scanned_img
                        else:
                            try:
                                final_page_img = scanned_img.convert("RGB")
                            finally:
                                scanned_img.close()
                        camada_tinta_page.close()
                        camada_tinta_page = None
                        page_rgb.close()
                    elif apply_scan_ink and camada_tinta_page is not None:
                        ink_seed = (
                            _derivar_subseed(seed, "scan_ink_page", p_idx)
                            if seed is not None
                            else None
                        )
                        tinta_fin = _finalizar_tinta_escaneada(
                            camada_tinta_page, random.Random(ink_seed), dpi=dpi
                        )
                        try:
                            _renderer._compor_regiao_rgba_em_pagina(
                                page_rgb,
                                tinta_fin,
                                0,
                                0,
                                modo_escaneado=False,
                            )
                        finally:
                            tinta_fin.close()
                        camada_tinta_page.close()
                        camada_tinta_page = None
                        final_page_img = page_rgb
                    else:
                        final_page_img = page_rgb

                    if is_desk_photo:
                        desk_seed = (
                            _derivar_subseed(seed, "desk_photo", p_idx)
                            if seed is not None
                            else None
                        )
                        desk_img = _finalizar_pagina_foto_mesa(
                            final_page_img,
                            random.Random(desk_seed),
                            dpi=dpi,
                            page_index=p_idx,
                        )
                        if final_page_img is not page_rgb:
                            final_page_img.close()
                        else:
                            page_rgb.close()
                        final_page_img = desk_img

                    if collect_meta_now:
                        page_sizes_pt.append(pg_size)

                    if out_pdf_writer is not None and not use_lossless_pdf:
                        if quality_eff == "web":
                            encoding, jpeg_quality = "dct", 88
                        elif (
                            quality_eff == "standard_300"
                            or is_desk_photo
                            or (modo_scan_eff and scan_scope_eff == "full_page")
                        ):
                            encoding, jpeg_quality = "dct", 92
                        else:
                            encoding, jpeg_quality = "flate", 0
                        _adicionar_pagina_imagem_pdf(
                            out_pdf_writer,
                            final_page_img,
                            pg_size[0],
                            pg_size[1],
                            encoding=encoding,
                            jpeg_quality=jpeg_quality,
                        )

                    if keep_pages_in_memory:
                        rendered_pages.append(final_page_img)
                        appended_page = True
                finally:
                    if camada_tinta_page is not None:
                        with contextlib.suppress(Exception):
                            camada_tinta_page.close()
                    if not appended_page:
                        if final_page_img is not None:
                            with contextlib.suppress(Exception):
                                final_page_img.close()
                        if page_rgb is not final_page_img:
                            with contextlib.suppress(Exception):
                                page_rgb.close()
                if cancelled:
                    break
                if progress_cb is not None:
                    progress_cb(step_idx, total_target_pages, "rendering")

            if cancelled or (cancel_event is not None and cancel_event.is_set()):
                for pg in rendered_pages:
                    with contextlib.suppress(Exception):
                        pg.close()
                rendered_pages.clear()
                return _cancelled_regions_result(page_count)

            if out_pdf_writer is not None and pdf_out is not None:
                if cancel_event is not None and cancel_event.is_set():
                    for pg in rendered_pages:
                        with contextlib.suppress(Exception):
                            pg.close()
                    rendered_pages.clear()
                    return _cancelled_regions_result(page_count)
                _salvar_pdf_pypdf_atomico(out_pdf_writer, pdf_out)
                pdf_out_str = str(pdf_out)
    except Exception:
        for pg in rendered_pages:
            with contextlib.suppress(Exception):
                pg.close()
        rendered_pages.clear()
        raise
    finally:
        if source_stream is not None:
            source_stream.close()
        _fechar_cache_glifos(preloaded_glyphs[1])

    return {
        "pages": rendered_pages,
        "page_indices": target_pages,
        "page_count": page_count,
        "page_sizes_pt": page_sizes_pt,
        "page_sizes_mm": [
            (round(pt_to_mm(w), 2), round(pt_to_mm(h), 2)) for w, h in page_sizes_pt
        ],
        "regions_meta": regions_meta,
        "overflow_ids": overflow_ids,
        "caracteres_ausentes": sorted(ausentes_total),
        "pdf": pdf_out_str,
        "cancelled": False,
    }


def _nome_sprite_seguro(label: Any, idx: int) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "_", str(label or ""))
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = f"regiao_{idx}"
    stem = name.split(".", 1)[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(
        r"(?:COM|LPT)[1-9]", stem
    ):
        name = f"_{name}"
    return name


def renderizar_sprites_pdf_regioes(
    documento: str | Path | bytes,
    regioes: list[dict[str, Any]],
    dir_glifos: str | Path = "glifos",
    *,
    cor_hex: str = "#141414",
    escala: float = 0.68,
    espacamento: float = 0.85,
    ritmo_humano: bool = True,
    micro_variacao: float = 0.5,
    usar_latex: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    dpi: int = 300,
    pad_px: int = 4,
    filename: str | None = None,
    page_size_preset: str = "original",
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
    page_adjustments: dict[str, dict[str, Any]] | None = None,
    pen_instrument: str = "ballpoint",
    finish_mode: str | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], Any] | None = None,
) -> dict[str, Any]:
    """Renderiza regioes preenchidas como sprites RGBA recortados e deterministas."""
    dpi_eff = _validate_strict_int(dpi, "dpi")
    if dpi_eff < 36:
        raise ValueError("dpi deve ser maior ou igual a 36.")
    pad_eff = max(0, _validate_strict_int(pad_px, "pad_px"))
    raw_instruments = [
        entry.get("pen_instrument") if isinstance(entry, dict) else None
        for entry in (regioes or [])
    ]
    regions = normalizar_regioes(regioes)
    for idx, region in enumerate(regions):
        raw_instrument = (
            raw_instruments[idx] if idx < len(raw_instruments) else None
        )
        if raw_instrument is not None and str(raw_instrument).strip():
            region["pen_instrument"] = normalizar_pen_instrument(raw_instrument)
    used_filenames: set[str] = set()
    sprites: list[dict[str, Any]] = []
    ausentes_total: set[str] = set()
    skipped_empty = 0
    active_total = sum(1 for reg in regions if str(reg.get("text") or "").strip())
    done_sprites = 0
    try:
        for idx, reg in enumerate(regions):
            if cancel_event is not None and cancel_event.is_set():
                for sprite in sprites:
                    sprite["image"].close()
                return {
                    "sprites": [],
                    "skipped_empty": skipped_empty,
                    "caracteres_ausentes": [],
                    "cancelled": True,
                }
            if not str(reg.get("text") or "").strip():
                skipped_empty += 1
                continue
            page_idx = int(reg["page"])
            rendered = renderizar_lista_pdf_regioes(
                documento=documento,
                regioes=[reg],
                dir_glifos=dir_glifos,
                cor_hex=cor_hex,
                escala=escala,
                espacamento=espacamento,
                ritmo_humano=ritmo_humano,
                micro_variacao=micro_variacao,
                usar_latex=usar_latex,
                modo_escaneado=modo_escaneado,
                centralizar_equacoes=centralizar_equacoes,
                seed=seed,
                figuras=figuras,
                pasta_imagens=pasta_imagens,
                dpi=dpi_eff,
                page_index=page_idx,
                retornar_paginas=True,
                page_size_preset=page_size_preset,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
                page_orientation=page_orientation,
                page_fit_mode=page_fit_mode,
                page_adjustments=page_adjustments,
                pen_instrument=pen_instrument,
                finish_mode=finish_mode,
                cancel_event=cancel_event,
                transparent_ink=True,
            )
            pages = rendered.get("pages", [])
            try:
                if rendered.get("cancelled") or (
                    cancel_event is not None and cancel_event.is_set()
                ):
                    for sprite in sprites:
                        sprite["image"].close()
                    sprites.clear()
                    return {
                        "sprites": [],
                        "skipped_empty": skipped_empty,
                        "caracteres_ausentes": [],
                        "cancelled": True,
                    }
                ausentes_total.update(rendered.get("caracteres_ausentes") or [])
                if not pages:
                    skipped_empty += 1
                    done_sprites += 1
                    if progress_cb is not None:
                        progress_cb(done_sprites, active_total, "rendering")
                    continue
                page_image = pages[0]
                alpha = page_image.getchannel("A")
                try:
                    bbox = alpha.getbbox()
                finally:
                    alpha.close()
                if bbox is None:
                    skipped_empty += 1
                    continue
                left = max(0, bbox[0] - pad_eff)
                top = max(0, bbox[1] - pad_eff)
                right = min(page_image.width, bbox[2] + pad_eff)
                bottom = min(page_image.height, bbox[3] + pad_eff)
                crop = page_image.crop((left, top, right, bottom)).convert("RGBA")
                label = str(reg.get("label") or "")
                safe_base = _nome_sprite_seguro(label, idx + 1)
                candidate = safe_base
                suffix = 2
                while f"{candidate}.png".casefold() in used_filenames:
                    candidate = f"{safe_base}_{suffix}"
                    suffix += 1
                safe_base = candidate
                used_filenames.add(f"{safe_base}.png".casefold())
                sprites.append(
                    {
                        "image": crop,
                        "id": str(reg["id"]),
                        "page_index": page_idx,
                        "label": label,
                        "filename": f"{safe_base}.png",
                        "region_norm": {
                            "x": float(reg["x"]),
                            "y": float(reg["y"]),
                            "w": float(reg["w"]),
                            "h": float(reg["h"]),
                        },
                        "bbox_page_px": {
                            "x": left,
                            "y": top,
                            "w": right - left,
                            "h": bottom - top,
                        },
                        "size_px": {"w": crop.width, "h": crop.height},
                        "rotation_deg": float(reg.get("rotation_deg") or 0.0),
                        "pen_instrument": normalizar_pen_instrument(
                            reg.get("pen_instrument") or pen_instrument
                        ),
                    }
                )
            finally:
                for page in pages:
                    page.close()
            done_sprites += 1
            if progress_cb is not None:
                progress_cb(done_sprites, active_total, "rendering")
        return {
            "sprites": sprites,
            "skipped_empty": skipped_empty,
            "caracteres_ausentes": sorted(ausentes_total),
            "source_pdf": (
                Path(filename).name
                if filename
                else Path(documento).name
                if isinstance(documento, (str, Path))
                else "documento.pdf"
            ),
            "cancelled": False,
        }
    except Exception:
        for sprite in sprites:
            sprite["image"].close()
        raise


def _truncar_escala_2casas(
    value: float,
    lo_bound: float,
    hi_bound: float,
) -> float:
    """Trunca escala para baixo em 2 casas decimais dentro de [lo_bound, hi_bound]."""
    truncated = math.floor(float(value) * 100.0 + 1e-12) / 100.0
    return max(lo_bound, min(hi_bound, truncated))


def _calcular_escala_auto_ajuste_com_glifos(
    reg: dict[str, Any],
    box_w_300: int,
    box_h_300: int,
    dir_glifos: str | Path,
    preloaded: Any,
    *,
    cor_hex: str = "#141414",
    espacamento: float = 1.0,
    ritmo_humano: bool = False,
    micro_variacao: float = 0.5,
    usar_latex: bool = True,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    min_scale: float = 0.15,
    max_scale: float = 2.0,
) -> tuple[float, bool]:
    """Executa busca binaria de escala reutilizando cache de glifos ja carregado."""
    texto = str(reg.get("text") or "")
    bw = max(1, int(box_w_300))
    bh = max(1, int(box_h_300))
    if not texto.strip():
        return (round(float(reg.get("escala") or 0.68), 2), True)

    lo_bound = max(0.15, float(min_scale))
    hi_bound = max(lo_bound, min(2.5, float(max_scale)))
    reg_cor = str(reg.get("cor_hex") or cor_hex)
    reg_pauta_mm = reg.get("espacamento_linha_mm")
    reg_align = str(reg.get("align") or "left")
    reg_bg_shape = str(reg.get("bg_shape") or "rect")
    reg_padding_pct = float(reg.get("padding_pct") or 0.0)
    reg_outline_px = int(reg.get("outline_px") or 0)
    micro_norm = _normalizar_micro_variacao(micro_variacao)

    def _cabe(cand_scale: float) -> bool:
        box_meta: dict[str, Any] = {}
        pages, _ = _renderizar_paginas_core(
            texto=texto,
            glifos_dir=dir_glifos,
            pauta=False,
            cor=reg_cor,
            escala=cand_scale,
            espacamento=espacamento,
            seed=seed,
            latex=usar_latex,
            ritmo_humano=ritmo_humano,
            modo_escaneado=False,
            centralizar_equacoes=centralizar_equacoes,
            pauta_mm=reg_pauta_mm,
            micro_variacao=micro_norm,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
            _box_size=(bw, bh),
            _box_baselines=None,
            _box_align=reg_align,
            _box_shape=reg_bg_shape,
            _box_padding_pct=reg_padding_pct,
            _box_extra_pad_px=reg_outline_px,
            _preloaded_glyphs=preloaded,
            _transparent_canvas=True,
            _box_meta_out=box_meta,
        )
        for pg in pages:
            with contextlib.suppress(Exception):
                pg.close()
        return not bool(box_meta.get("overflow", False))

    def _finalizar(cand_scale: float) -> tuple[float, bool]:
        final_scale = cand_scale
        while True:
            if _cabe(final_scale):
                return final_scale, True
            if final_scale <= lo_bound:
                return final_scale, False
            final_scale = max(lo_bound, round(final_scale - 0.01, 2))

    if not _cabe(lo_bound):
        return (_truncar_escala_2casas(lo_bound, lo_bound, hi_bound), False)
    if _cabe(hi_bound):
        final_hi = _truncar_escala_2casas(hi_bound, lo_bound, hi_bound)
        return _finalizar(final_hi)

    lo = lo_bound
    hi = hi_bound
    best = lo_bound
    for _ in range(10):
        mid = (lo + hi) / 2.0
        if _cabe(mid):
            best = mid
            lo = mid
        else:
            hi = mid

    final_scale = _truncar_escala_2casas(best, lo_bound, hi_bound)
    return _finalizar(final_scale)


def calcular_escala_auto_ajuste(
    reg: dict[str, Any],
    box_w_300: int,
    box_h_300: int,
    dir_glifos: str | Path,
    *,
    cor_hex: str = "#141414",
    espacamento: float = 1.0,
    ritmo_humano: bool = False,
    micro_variacao: float = 0.5,
    usar_latex: bool = True,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    min_scale: float = 0.15,
    max_scale: float = 2.0,
) -> tuple[float, bool]:
    """Encontra via busca binaria a maior escala em [min_scale, max_scale] sem overflow."""
    texto = str(reg.get("text") or "")
    if not texto.strip():
        return (round(float(reg.get("escala") or 0.68), 2), True)

    preloaded = _carregar_glifos(Path(dir_glifos))
    try:
        return _calcular_escala_auto_ajuste_com_glifos(
            reg,
            box_w_300,
            box_h_300,
            dir_glifos,
            preloaded,
            cor_hex=cor_hex,
            espacamento=espacamento,
            ritmo_humano=ritmo_humano,
            micro_variacao=micro_variacao,
            usar_latex=usar_latex,
            centralizar_equacoes=centralizar_equacoes,
            seed=seed,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
            min_scale=min_scale,
            max_scale=max_scale,
        )
    finally:
        _fechar_cache_glifos(preloaded[1])


def calcular_escalas_auto_ajuste_lote(
    regioes: list[dict[str, Any]],
    page_sizes_300: dict[int, tuple[int, int]] | list[tuple[int, int]],
    dir_glifos: str | Path,
    *,
    cor_hex: str = "#141414",
    espacamento: float = 1.0,
    ritmo_humano: bool = False,
    micro_variacao: float = 0.5,
    usar_latex: bool = True,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    min_scale: float = 0.15,
    max_scale: float = 2.0,
) -> tuple[dict[str, float], list[str]]:
    """Executa auto-fit de escala em lote reaproveitando um unico carregamento de glifos."""
    scales: dict[str, float] = {}
    overflow_ids: list[str] = []
    ativas = [reg for reg in regioes if str(reg.get("text") or "").strip()]
    if not ativas:
        return scales, overflow_ids

    preloaded = _carregar_glifos(Path(dir_glifos))
    try:
        for reg in ativas:
            reg_id = str(reg["id"])
            p_idx = int(reg.get("page", 0))
            if isinstance(page_sizes_300, dict):
                if p_idx not in page_sizes_300:
                    raise IndexError(
                        f"Dimensoes 300 DPI ausentes para a pagina {p_idx} (regiao {reg_id!r})."
                    )
                page_w_300, page_h_300 = page_sizes_300[p_idx]
            else:
                if p_idx < 0 or p_idx >= len(page_sizes_300):
                    raise IndexError(
                        f"Pagina {p_idx} fora do intervalo (regiao {reg_id!r})."
                    )
                page_w_300, page_h_300 = page_sizes_300[p_idx]

            box_w_300 = max(1, int(round(float(reg["w"]) * float(page_w_300))))
            box_h_300 = max(1, int(round(float(reg["h"]) * float(page_h_300))))
            best_scale, fits = _calcular_escala_auto_ajuste_com_glifos(
                reg,
                box_w_300,
                box_h_300,
                dir_glifos,
                preloaded,
                cor_hex=cor_hex,
                espacamento=espacamento,
                ritmo_humano=ritmo_humano,
                micro_variacao=micro_variacao,
                usar_latex=usar_latex,
                centralizar_equacoes=centralizar_equacoes,
                seed=seed,
                figuras=figuras,
                pasta_imagens=pasta_imagens,
                min_scale=min_scale,
                max_scale=max_scale,
            )
            scales[reg_id] = best_scale
            if not fits:
                overflow_ids.append(reg_id)
    finally:
        _fechar_cache_glifos(preloaded[1])

    return scales, overflow_ids


import handwrite.renderer as _renderer  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    Canvas,
    DOCUMENT_EXPORT_DPI,
    PAGE_FIT_MODES,
    _adicionar_pagina_imagem_pdf,
    _amostrar_cor_borda_papel,
    _carregar_glifos,
    _fechar_cache_glifos,
    _finalizar_pagina_escaneada,
    _finalizar_tinta_escaneada,
    _normalizar_micro_variacao,
    _renderizar_paginas_core,
    _salvar_pdf_pypdf_atomico,
    _validate_finite_float,
    _validate_strict_int,
    abrir_documento_completo,
    calcular_geometria_encaixe,
    detectar_pautas_regiao,
    mm_to_pt,
    mm_to_px,
    normalizar_qualidade_exportacao,
    normalizar_regioes,
    np,
    parse_hex_color,
    pt_to_mm,
    resolver_dimensoes_pagina_alvo,
)
