"""Extrator de glifos RGBA a partir de fotografias da folha-guia."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from handwrite.errors import OperationCancelledError
from handwrite.profiles import (
    _is_readonly_profile,
    atomic_write_json,
    get_profile_lock,
)
from handwrite.sheets import (
    CANONICAL_SIZE_PX,
    FIDUCIALS_MM,
    OMR_CELL_GAP_MM,
    OMR_CELL_SIZE_MM,
    OMR_LEFT_MM,
    OMR_TOP_MM,
    OMR_TOTAL_CELLS,
    PAGE_H_MM,
    PAGE_W_MM,
    decode_omr_bits,
)

INNER_MARGIN_RATIO = 0.07
INK_LOW_THRESH = 45.0
INK_HIGH_MIN = 115.0
INK_HIGH_MAX = 160.0
INK_GAMMA = 0.80
OMR_MIN_CONTRAST = 45.0
_UNICODE_CODE_RE = re.compile(r"^U\+[0-9A-Fa-f]{4,6}$")

DEFAULT_CANONICAL_LAYOUT: dict[str, Any] = {
    "page_size_mm": [PAGE_W_MM, PAGE_H_MM],
    "canonical_size_px": list(CANONICAL_SIZE_PX),
    "fiducials_mm": FIDUCIALS_MM,
}


def _ler_imagem_bgr(path: Path) -> np.ndarray:
    """Le imagem BGR suportando caminhos com caracteres Unicode no Windows."""
    dados = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(dados, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Nao foi possivel decodificar a imagem: {path}")
    return img


def normalizar_iluminacao(img_bgr: np.ndarray) -> np.ndarray:
    """Remove sombras e iluminacao irregular dividindo pelo fundo local estimado."""
    h, w = img_bgr.shape[:2]
    ws = max(1, w // 4)
    hs = max(1, h // 4)
    small = cv2.resize(img_bgr, (ws, hs), interpolation=cv2.INTER_AREA)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    dilated = cv2.dilate(small, kernel)
    bg_small = cv2.GaussianBlur(dilated, (75, 75), 0)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    norm = img_bgr.astype(np.float32) / np.maximum(bg, 1.0) * 255.0
    return np.clip(norm, 0.0, 255.0).astype(np.uint8)


def _centro_projetivo(cnt: np.ndarray) -> tuple[float, float]:
    """Calcula o centro projetivo exato pela intersecao das diagonais do quadrilatero."""
    peri = cv2.arcLength(cnt, True)
    approx = cv2.approxPolyDP(cnt, 0.04 * peri, True)
    if len(approx) == 4:
        pts = approx.reshape(4, 2).astype(np.float64)
        cx, cy = pts.mean(axis=0)
        angles = np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)
        pts = pts[np.argsort(angles)]
        p0, p1, p2, p3 = pts[0], pts[1], pts[2], pts[3]
        denom = (p0[0] - p2[0]) * (p1[1] - p3[1]) - (p0[1] - p2[1]) * (p1[0] - p3[0])
        if abs(denom) > 1e-6:
            det1 = p0[0] * p2[1] - p0[1] * p2[0]
            det2 = p1[0] * p3[1] - p1[1] * p3[0]
            ix = (det1 * (p1[0] - p3[0]) - (p0[0] - p2[0]) * det2) / denom
            iy = (det1 * (p1[1] - p3[1]) - (p0[1] - p2[1]) * det2) / denom
            return float(ix), float(iy)

    m = cv2.moments(cnt)
    if m["m00"] > 0:
        return float(m["m10"] / m["m00"]), float(m["m01"] / m["m00"])
    pts = cnt.reshape(-1, 2)
    return float(pts[:, 0].mean()), float(pts[:, 1].mean())


def detectar_fiduciais(img_bgr: np.ndarray) -> np.ndarray:
    """Detecta os 4 marcadores fiduciais e retorna [TL, TR, BR, BL] em float32."""
    h, w = img_bgr.shape[:2]
    raw_gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    ws = max(1, w // 4)
    hs = max(1, h // 4)
    small_gray = cv2.resize(raw_gray, (ws, hs), interpolation=cv2.INTER_AREA)
    k = max(31, (min(hs, ws) // 5) | 1)
    bg_small = cv2.GaussianBlur(small_gray, (k, k), 0)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    norm_gray = np.clip(
        raw_gray.astype(np.float32) / np.maximum(bg, 1.0) * 255.0, 0.0, 255.0
    ).astype(np.uint8)

    mask = ((norm_gray < 125) & (raw_gray < 160)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    img_area = float(h * w)
    min_area = max(100.0, 0.0002 * img_area)
    max_area = 0.04 * img_area

    candidatos: list[dict[str, Any]] = []
    for cnt in contours:
        bx, by, bw, bh = cv2.boundingRect(cnt)
        if bx <= 0 or by <= 0 or (bx + bw) >= (w - 1) or (by + bh) >= (h - 1):
            continue

        area = float(cv2.contourArea(cnt))
        if not (min_area <= area <= max_area):
            continue

        hull = cv2.convexHull(cnt)
        hull_area = float(cv2.contourArea(hull))
        if hull_area <= 0 or (area / hull_area) < 0.85:
            continue

        rect = cv2.minAreaRect(cnt)
        rw, rh = rect[1]
        rect_area = float(rw * rh)
        if rect_area <= 0:
            continue
        rectangularity = area / rect_area
        aspect = min(rw, rh) / max(rw, rh)
        if rectangularity < 0.78 or aspect < 0.60:
            continue

        roi_mask = np.zeros((bh, bw), dtype=np.uint8)
        cv2.drawContours(roi_mask, [cnt], -1, 255, thickness=-1, offset=(-bx, -by))
        mean_val = cv2.mean(norm_gray[by : by + bh, bx : bx + bw], mask=roi_mask)[0]
        if mean_val >= 115.0:
            continue

        cx, cy = _centro_projetivo(cnt)
        candidatos.append(
            {
                "center": (cx, cy),
                "area": area,
                "score": rectangularity * aspect,
            }
        )

    if len(candidatos) < 4:
        raise ValueError(
            f"Esperados 4 marcadores fiduciais, encontrados apenas {len(candidatos)}."
        )

    if len(candidatos) > 4:
        grupo_valido: list[dict[str, Any]] | None = None
        for ref in sorted(candidatos, key=lambda c: c["area"], reverse=True):
            grupo = [
                c
                for c in candidatos
                if 0.35 * ref["area"] <= c["area"] <= 2.8 * ref["area"]
            ]
            if len(grupo) >= 4:
                xs = [c["center"][0] for c in grupo]
                ys = [c["center"][1] for c in grupo]
                if (max(xs) - min(xs)) >= 0.20 * w and (max(ys) - min(ys)) >= 0.20 * h:
                    grupo_valido = grupo
                    break
        if grupo_valido is not None:
            candidatos = grupo_valido
        else:
            top_ordenados = sorted(candidatos, key=lambda c: c["score"], reverse=True)[:8]
            med_area = float(np.median([c["area"] for c in top_ordenados]))
            filtrados = [
                c for c in candidatos if 0.35 * med_area <= c["area"] <= 2.8 * med_area
            ]
            if len(filtrados) >= 4:
                fxs = [c["center"][0] for c in filtrados]
                fys = [c["center"][1] for c in filtrados]
                if (max(fxs) - min(fxs)) >= 0.20 * w and (max(fys) - min(fys)) >= 0.20 * h:
                    candidatos = filtrados
                else:
                    raise ValueError(
                        "Marcadores fiduciais sem dispersao 2D valida."
                    )
            else:
                cxs = [c["center"][0] for c in candidatos]
                cys = [c["center"][1] for c in candidatos]
                if (max(cxs) - min(cxs)) < 0.20 * w or (max(cys) - min(cys)) < 0.20 * h:
                    raise ValueError(
                        "Marcadores fiduciais sem dispersao 2D valida."
                    )

    pts = np.array([c["center"] for c in candidatos], dtype=np.float32)
    s = pts[:, 0] + pts[:, 1]
    d = pts[:, 0] - pts[:, 1]

    idx_tl = int(np.argmin(s))
    idx_tr = int(np.argmax(d))
    idx_br = int(np.argmax(s))
    idx_bl = int(np.argmin(d))

    indices = [idx_tl, idx_tr, idx_br, idx_bl]
    if len(set(indices)) < 4:
        raise ValueError(
            "Nao foi possivel identificar 4 marcadores fiduciais distintos nos cantos da pagina."
        )

    quad = np.array(
        [pts[idx_tl], pts[idx_tr], pts[idx_br], pts[idx_bl]], dtype=np.float32
    )
    span_x = float(quad[:, 0].max() - quad[:, 0].min())
    span_y = float(quad[:, 1].max() - quad[:, 1].min())
    if span_x < 0.20 * w or span_y < 0.20 * h:
        raise ValueError(
            "Marcadores fiduciais sem dispersao 2D valida."
        )

    quad_area = float(cv2.contourArea(quad))
    if quad_area < 0.05 * img_area:
        raise ValueError(
            "Area do quadrilatero fiducial insuficiente."
        )

    pts64 = quad.astype(np.float64)
    crosses: list[float] = []
    for i in range(4):
        v1 = pts64[(i + 1) % 4] - pts64[i]
        v2 = pts64[(i + 2) % 4] - pts64[(i + 1) % 4]
        crosses.append(float(v1[0] * v2[1] - v1[1] * v2[0]))
    estritamente_convexo = all(c > 0.0 for c in crosses) or all(c < 0.0 for c in crosses)
    if not estritamente_convexo or not cv2.isContourConvex(quad.reshape(-1, 1, 2)):
        raise ValueError(
            "Marcadores fiduciais nao formam um quadrilatero convexo valido."
        )

    return quad


def _fiduciais_canonicos_px(layout: dict[str, Any]) -> np.ndarray:
    """Converte as coordenadas dos 4 fiduciais de mm para pixels do plano canonico."""
    page_w_mm, page_h_mm = layout["page_size_mm"]
    can_w, can_h = layout["canonical_size_px"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)
    fid = layout["fiducials_mm"]
    return np.array(
        [
            [fid["top_left"][0] * sx, fid["top_left"][1] * sy],
            [fid["top_right"][0] * sx, fid["top_right"][1] * sy],
            [fid["bottom_right"][0] * sx, fid["bottom_right"][1] * sy],
            [fid["bottom_left"][0] * sx, fid["bottom_left"][1] * sy],
        ],
        dtype=np.float32,
    )


def retificar_pagina(
    img_bgr: np.ndarray,
    fiduciais_src: np.ndarray,
    layout: dict[str, Any] | None = None,
) -> np.ndarray:
    """Aplica transformacao de perspectiva para o plano A4 canonico."""
    layout_ref = DEFAULT_CANONICAL_LAYOUT if layout is None else layout
    can_w, can_h = [int(v) for v in layout_ref["canonical_size_px"]]
    dst_pts = _fiduciais_canonicos_px(layout_ref)
    matriz = cv2.getPerspectiveTransform(
        fiduciais_src.astype(np.float32), dst_pts.astype(np.float32)
    )
    return cv2.warpPerspective(
        img_bgr,
        matriz,
        (can_w, can_h),
        flags=cv2.INTER_CUBIC,
        borderValue=(255, 255, 255),
    )


def _detect_sheet_omr_single(
    warped_img: np.ndarray,
    *,
    norm_img: np.ndarray | None = None,
) -> dict[str, Any] | None:
    """Le e valida a barra OMR de 14 celulas na orientacao atual da pagina retificada."""
    if not isinstance(warped_img, np.ndarray) or warped_img.size == 0:
        return None
    if warped_img.ndim == 2:
        raw_gray = warped_img.astype(np.float32)
        bgr = cv2.cvtColor(warped_img, cv2.COLOR_GRAY2BGR)
    elif warped_img.ndim == 3 and warped_img.shape[2] == 3:
        bgr = warped_img
        raw_gray = cv2.cvtColor(warped_img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    elif warped_img.ndim == 3 and warped_img.shape[2] == 4:
        bgr = cv2.cvtColor(warped_img, cv2.COLOR_BGRA2BGR)
        raw_gray = cv2.cvtColor(warped_img, cv2.COLOR_BGRA2GRAY).astype(np.float32)
    else:
        return None

    h, w = raw_gray.shape[:2]
    if h < 100 or w < 100:
        return None

    norm_bgr = norm_img if norm_img is not None else normalizar_iluminacao(bgr)
    if norm_bgr.ndim == 2:
        norm_gray = norm_bgr.astype(np.float32)
    elif norm_bgr.ndim == 3 and norm_bgr.shape[2] == 3:
        norm_gray = cv2.cvtColor(norm_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    elif norm_bgr.ndim == 3 and norm_bgr.shape[2] == 4:
        norm_gray = cv2.cvtColor(norm_bgr, cv2.COLOR_BGRA2GRAY).astype(np.float32)
    else:
        return None

    sx = w / float(PAGE_W_MM)
    sy = h / float(PAGE_H_MM)
    raw_vals: list[float] = []
    vals: list[float] = []
    for idx in range(OMR_TOTAL_CELLS):
        x0_mm = OMR_LEFT_MM + idx * (OMR_CELL_SIZE_MM + OMR_CELL_GAP_MM)
        px0 = max(0, int(round((x0_mm + 0.25 * OMR_CELL_SIZE_MM) * sx)))
        px1 = min(w, int(round((x0_mm + 0.75 * OMR_CELL_SIZE_MM) * sx)))
        py0 = max(0, int(round((OMR_TOP_MM + 0.25 * OMR_CELL_SIZE_MM) * sy)))
        py1 = min(h, int(round((OMR_TOP_MM + 0.75 * OMR_CELL_SIZE_MM) * sy)))
        if px1 <= px0 or py1 <= py0:
            return None
        raw_vals.append(float(np.median(raw_gray[py0:py1, px0:px1])))
        vals.append(float(np.median(norm_gray[py0:py1, px0:px1])))

    # Evita que normalizar_iluminacao amplifique ruido em imagens de baixo contraste real
    if (max(raw_vals) - min(raw_vals)) < OMR_MIN_CONTRAST:
        return None

    black_ref = vals[0]
    white_ref = vals[-1]
    contrast = white_ref - black_ref
    if contrast < OMR_MIN_CONTRAST:
        return None

    threshold = 0.5 * (black_ref + white_ref)
    if any(abs(v - threshold) < 0.10 * contrast for v in vals):
        return None

    bits = [1 if v < threshold else 0 for v in vals]
    return decode_omr_bits(bits)


def detect_sheet_omr(
    warped_img: np.ndarray,
    *,
    include_rotation: bool = False,
) -> dict[str, Any] | None:
    """Le e valida a barra OMR de 14 celulas (suporta 0, 180 e 90/270 em paisagem)."""
    if not isinstance(warped_img, np.ndarray) or warped_img.size == 0:
        return None

    tentativas: list[tuple[int, int | None]] = [
        (0, None),
        (180, cv2.ROTATE_180),
    ]
    if warped_img.shape[1] > warped_img.shape[0]:
        tentativas.extend(
            [
                (90, cv2.ROTATE_90_CLOCKWISE),
                (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
            ]
        )

    for rot_deg, rot_code in tentativas:
        cand = warped_img if rot_code is None else cv2.rotate(warped_img, rot_code)
        res = _detect_sheet_omr_single(cand)
        if res is not None:
            if include_rotation:
                return {**res, "rotation_deg": rot_deg}
            return res
    return None


def orientar_e_detectar_omr(
    img_bgr: np.ndarray,
    layout: dict[str, Any] | None = None,
) -> tuple[np.ndarray, dict[str, Any]] | None:
    """Detecta fiduciais + OMR testando 0/180 (e 90/270 se paisagem), retornando imagem orientada."""
    if not isinstance(img_bgr, np.ndarray) or img_bgr.size == 0:
        return None

    try:
        fiduciais = detectar_fiduciais(img_bgr)
        warped = retificar_pagina(img_bgr, fiduciais, layout)
    except Exception:
        warped = None

    if warped is not None:
        omr = _detect_sheet_omr_single(warped)
        if omr is not None:
            return img_bgr, {**omr, "rotation_deg": 0}
        omr_180 = _detect_sheet_omr_single(cv2.rotate(warped, cv2.ROTATE_180))
        if omr_180 is not None:
            return cv2.rotate(img_bgr, cv2.ROTATE_180), {**omr_180, "rotation_deg": 180}

    if img_bgr.shape[1] > img_bgr.shape[0]:
        for rot_deg, rot_code in (
            (90, cv2.ROTATE_90_CLOCKWISE),
            (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
        ):
            cand = cv2.rotate(img_bgr, rot_code)
            try:
                fid_rot = detectar_fiduciais(cand)
                warped_rot = retificar_pagina(cand, fid_rot, layout)
            except Exception:
                continue
            omr_rot = _detect_sheet_omr_single(warped_rot)
            if omr_rot is not None:
                return cand, {**omr_rot, "rotation_deg": rot_deg}

    return None


def _bbox_gap(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> tuple[float, float]:
    """Calcula a distancia horizontal e vertical entre duas bounding boxes."""
    dx = max(0.0, float(max(a[0] - b[2], b[0] - a[2])))
    dy = max(0.0, float(max(a[1] - b[3], b[1] - a[3])))
    return dx, dy


def _filtrar_componentes_ruido(alpha_u8: np.ndarray, bin_mask: np.ndarray) -> bool:
    """Remove sujeira isolada preservando o corpo do glifo, pontos e acentos."""
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        bin_mask, connectivity=8
    )
    if num_labels <= 1:
        return False

    comps: list[dict[str, Any]] = []
    for label_id in range(1, num_labels):
        area = int(stats[label_id, cv2.CC_STAT_AREA])
        cx0 = int(stats[label_id, cv2.CC_STAT_LEFT])
        cy0 = int(stats[label_id, cv2.CC_STAT_TOP])
        cw = int(stats[label_id, cv2.CC_STAT_WIDTH])
        ch = int(stats[label_id, cv2.CC_STAT_HEIGHT])
        cx1, cy1 = cx0 + cw, cy0 + ch
        sub_mask = labels[cy0:cy1, cx0:cx1] == label_id
        ink_mass = int(alpha_u8[cy0:cy1, cx0:cx1][sub_mask].sum())
        comps.append(
            {
                "label": label_id,
                "area": area,
                "bbox": (cx0, cy0, cx1, cy1),
                "ink_mass": ink_mass,
            }
        )

    main_comp = max(comps, key=lambda c: (c["ink_mass"], c["area"]))
    todos_pequenos = all(c["area"] <= 35 for c in comps)
    major_comps = [main_comp]
    for c in comps:
        if c["label"] == main_comp["label"]:
            continue
        if c["area"] >= max(25, 0.30 * main_comp["area"]):
            dx, dy = _bbox_gap(c["bbox"], main_comp["bbox"])
            if dx <= 55.0 and dy <= 65.0:
                major_comps.append(c)

    mx0 = min(c["bbox"][0] for c in major_comps)
    my0 = min(c["bbox"][1] for c in major_comps)
    mx1 = max(c["bbox"][2] for c in major_comps)
    my1 = max(c["bbox"][3] for c in major_comps)
    major_bbox = (mx0, my0, mx1, my1)
    major_labels = {c["label"] for c in major_comps}
    main_w = mx1 - mx0
    main_h = my1 - my0
    roi_h, roi_w = alpha_u8.shape

    for c in comps:
        if c["label"] in major_labels:
            continue
        dx, dy = _bbox_gap(c["bbox"], major_bbox)
        dist = math.hypot(dx, dy)
        cx0, cy0, cx1, cy1 = c["bbox"]
        touches_border = cx0 == 0 or cy0 == 0 or cx1 == roi_w or cy1 == roi_h

        if todos_pequenos:
            remover = c["area"] <= 2 or (
                c["area"] < 0.25 * main_comp["area"] and dist > 6.0
            )
        else:
            remover = (
                c["area"] <= 2
                or (c["area"] <= 6 and dist > 4.0)
                or (
                    c["area"] <= 35
                    and c["area"] < 0.25 * main_comp["area"]
                    and (dx > max(16.0, 0.40 * main_w) or dy > max(45.0, 0.75 * main_h))
                )
                or (
                    c["area"] <= 40
                    and c["area"] < 0.20 * main_comp["area"]
                    and touches_border
                    and dist > 6.0
                )
            )
        if remover:
            sub_sel = labels[cy0:cy1, cx0:cx1] == c["label"]
            alpha_u8[cy0:cy1, cx0:cx1][sub_sel] = 0
            bin_mask[cy0:cy1, cx0:cx1][sub_sel] = 0

    return bool(np.any(bin_mask))


def _extrair_tinta_celula(
    roi_norm_bgr: np.ndarray,
    y_baseline_roi: float,
) -> tuple[np.ndarray, float] | None:
    """Extrai canal alfa da tinta sem fundo claro/linha de base e calcula baseline_offset."""
    if roi_norm_bgr.size == 0:
        return None

    b = roi_norm_bgr[:, :, 0].astype(np.float32)
    g = roi_norm_bgr[:, :, 1].astype(np.float32)
    r = roi_norm_bgr[:, :, 2].astype(np.float32)
    gray = 0.114 * b + 0.587 * g + 0.299 * r

    # Suprime a linha de base ciano palida sem afetar tinta escura sobreposta
    cyan_mask = (b > 200.0) & (g > 190.0) & ((b - r) > 18.0) & (gray > 185.0)
    gray_clean = np.where(cyan_mask, 255.0, gray)

    darkness = 255.0 - gray_clean
    raw_ink = darkness[darkness > 55.0]
    if raw_ink.size < 4 or (raw_ink.size < 12 and float(raw_ink.max()) < 95.0):
        return None

    p90 = float(np.percentile(raw_ink, 90))
    high_thresh = float(np.clip(p90, INK_HIGH_MIN, INK_HIGH_MAX))
    norm_alpha = np.clip(
        (darkness - INK_LOW_THRESH) / (high_thresh - INK_LOW_THRESH), 0.0, 1.0
    )
    alpha_u8 = np.clip(np.power(norm_alpha, INK_GAMMA) * 255.0, 0.0, 255.0).astype(
        np.uint8
    )

    bin_mask = (alpha_u8 >= 25).astype(np.uint8)
    if not _filtrar_componentes_ruido(alpha_u8, bin_mask):
        return None

    ink_pixels = int(np.count_nonzero(bin_mask))
    if ink_pixels == 0:
        return None
    max_dark = float(darkness[bin_mask > 0].max())
    max_alpha = int(alpha_u8.max())
    glifo_pequeno_valido = ink_pixels >= 4 and max_dark >= 95.0 and max_alpha >= 120
    if not glifo_pequeno_valido and (
        ink_pixels < 12 or max_dark < 75.0 or max_alpha < 80
    ):
        return None

    ys, xs = np.nonzero(bin_mask)
    pad = 4
    bx0 = max(0, int(xs.min()) - pad)
    by0 = max(0, int(ys.min()) - pad)
    bx1 = min(roi_norm_bgr.shape[1], int(xs.max()) + 1 + pad)
    by1 = min(roi_norm_bgr.shape[0], int(ys.max()) + 1 + pad)

    glyph_alpha = alpha_u8[by0:by1, bx0:bx1]
    gh, gw = glyph_alpha.shape
    rgba = np.zeros((gh, gw, 4), dtype=np.uint8)
    rgba[:, :, 3] = glyph_alpha

    baseline_offset = round(float(y_baseline_roi - by0), 2)
    return rgba, baseline_offset


def _proximo_indice_variacao(
    out_root: Path,
    unicode_code: str,
    itens_existentes: list[dict[str, Any]],
) -> int:
    """Descobre o proximo indice livre para nao sobrescrever variacoes existentes."""
    maior = -1
    for item in itens_existentes:
        var_val = item.get("variacao")
        if isinstance(var_val, int):
            maior = max(maior, var_val)
        arq = item.get("arquivo")
        if isinstance(arq, str):
            stem = Path(arq).stem
            if stem.isdigit():
                maior = max(maior, int(stem))

    out_root_resolved = out_root.resolve()
    char_dir = (out_root_resolved / unicode_code).resolve()
    if char_dir == out_root_resolved or not char_dir.is_relative_to(out_root_resolved):
        raise ValueError(f"Codigo unicode fora do diretorio do perfil: {unicode_code!r}")
    if char_dir.is_dir():
        for png_file in char_dir.glob("*.png"):
            if png_file.stem.isdigit():
                maior = max(maior, int(png_file.stem))

    return maior + 1


def _is_finite_number(value: Any) -> bool:
    """Retorna True se value for int/float finito (excluindo bool)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_strict_int(value: Any) -> bool:
    """Retorna True se value for int (excluindo bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validar_par_numerico(
    raw: Any, nome: str, *, positivo: bool = False
) -> tuple[float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f"Schema invalido no layout: '{nome}' deve ter 2 numeros.")
    x, y = raw[0], raw[1]
    if not (_is_finite_number(x) and _is_finite_number(y)):
        raise ValueError(f"Schema invalido no layout: '{nome}' deve conter numeros finitos.")
    fx, fy = float(x), float(y)
    if positivo and (fx <= 0.0 or fy <= 0.0):
        raise ValueError(f"Schema invalido no layout: '{nome}' deve conter valores positivos.")
    return fx, fy


def validar_layout_dict(layout: Any) -> dict[str, Any]:
    """Valida o schema completo de um dicionario de layout em memoria."""
    if not isinstance(layout, dict):
        raise ValueError("Schema invalido no layout: objeto JSON raiz esperado.")

    _validar_par_numerico(layout.get("page_size_mm"), "page_size_mm", positivo=True)
    raw_can_size = layout.get("canonical_size_px")
    if not isinstance(raw_can_size, (list, tuple)) or len(raw_can_size) != 2:
        raise ValueError(
            "Schema invalido no layout: 'canonical_size_px' deve ter 2 inteiros >= 100."
        )
    if not (
        _is_strict_int(raw_can_size[0])
        and _is_strict_int(raw_can_size[1])
        and raw_can_size[0] >= 100
        and raw_can_size[1] >= 100
    ):
        raise ValueError(
            "Schema invalido no layout: 'canonical_size_px' deve conter inteiros >= 100."
        )

    fiducials = layout.get("fiducials_mm")
    if not isinstance(fiducials, dict):
        raise ValueError("Schema invalido no layout: 'fiducials_mm' deve ser um objeto.")

    fid_coords: dict[str, tuple[float, float]] = {}
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        if key not in fiducials:
            raise ValueError(f"Schema invalido no layout: fiducial ausente '{key}'.")
        fid_coords[key] = _validar_par_numerico(fiducials[key], f"fiducials_mm.{key}")

    if fid_coords["top_right"][0] <= fid_coords["top_left"][0]:
        raise ValueError(
            "Schema invalido no layout: 'fiducials_mm.top_right[0]' deve ser maior que 'top_left[0]'."
        )
    if fid_coords["bottom_left"][1] <= fid_coords["top_left"][1]:
        raise ValueError(
            "Schema invalido no layout: 'fiducials_mm.bottom_left[1]' deve ser maior que 'top_left[1]'."
        )

    cells = layout.get("cells")
    if not isinstance(cells, list) or len(cells) == 0:
        raise ValueError("Schema invalido no layout: 'cells' deve ser uma lista nao vazia.")

    max_page_seen = -1
    for idx, cell in enumerate(cells):
        if not isinstance(cell, dict):
            raise ValueError(f"Schema invalido no layout: cells[{idx}] deve ser um objeto.")
        page = cell.get("page")
        if not _is_strict_int(page) or page < 0:
            raise ValueError(
                f"Schema invalido no layout: cells[{idx}].page deve ser inteiro >= 0."
            )
        max_page_seen = max(max_page_seen, page)

        ch = cell.get("char")
        if not isinstance(ch, str) or not ch:
            raise ValueError(
                f"Schema invalido no layout: cells[{idx}].char deve ser string nao vazia."
            )

        unicode_code = cell.get("unicode")
        if not isinstance(unicode_code, str) or not _UNICODE_CODE_RE.fullmatch(
            unicode_code
        ):
            raise ValueError(
                f"Schema invalido no layout: cells[{idx}].unicode invalido."
            )

        variation = cell.get("variation")
        if not _is_strict_int(variation) or variation < 0:
            raise ValueError(
                f"Schema invalido no layout: cells[{idx}].variation deve ser inteiro >= 0."
            )

        for coord_name in ("x", "y"):
            if not _is_finite_number(cell.get(coord_name)):
                raise ValueError(
                    f"Schema invalido no layout: cells[{idx}].{coord_name} deve ser numero finito."
                )
        for dim_name in ("w", "h"):
            val = cell.get(dim_name)
            if not _is_finite_number(val) or float(val) <= 0.0:
                raise ValueError(
                    f"Schema invalido no layout: cells[{idx}].{dim_name} deve ser numero > 0."
                )

        for bkey in ("baseline_rel", "baseline_ratio"):
            if bkey in cell:
                bval = cell[bkey]
                if not _is_finite_number(bval) or not (0.0 < float(bval) < 1.0):
                    raise ValueError(
                        f"Schema invalido no layout: cells[{idx}].{bkey} deve ser numero finito entre 0 e 1."
                    )

    if "num_pages" in layout and layout["num_pages"] is not None:
        num_pages = layout["num_pages"]
        if not _is_strict_int(num_pages) or num_pages < 1:
            raise ValueError("Schema invalido no layout: 'num_pages' deve ser inteiro >= 1.")
    else:
        num_pages = max_page_seen + 1

    if max_page_seen >= num_pages:
        raise ValueError(
            f"Schema invalido no layout: celula referencia pagina {max_page_seen}, mas num_pages={num_pages}."
        )

    return layout


def validar_layout(layout_path: str | Path) -> dict[str, Any]:
    """Valida existencia e schema completo de layout*.json antes de processar imagens."""
    lpath = Path(layout_path)
    if not lpath.is_file():
        raise FileNotFoundError(f"Arquivo de layout nao encontrado: {lpath}")

    try:
        layout = json.loads(lpath.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Arquivo de layout JSON invalido ({lpath}): {exc}") from exc

    return validar_layout_dict(layout)


def extrair_glifos(
    imagens: list[str | Path],
    layout_path: str | Path | None = "saida/layout.json",
    saida_dir: str | Path = "glifos",
    acumular: bool = False,
    exigir_todas_paginas: bool = False,
    layout: dict[str, Any] | None = None,
    *,
    progress_cb: Callable[[int, int, str], Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Extrai glifos RGBA das paginas fotografadas e gera glifos/metadados.json."""
    if layout is not None:
        layout_dict = validar_layout_dict(layout)
    elif layout_path is not None:
        layout_dict = validar_layout(layout_path)
    else:
        raise ValueError("Informe 'layout_path' ou 'layout' para extracao.")
    layout = layout_dict
    imagens_paths = [Path(p) for p in imagens]
    if len(imagens_paths) == 0:
        raise ValueError("Nenhuma imagem fornecida para extracao.")

    num_pages = int(
        layout.get("num_pages")
        or (max(int(c["page"]) for c in layout["cells"]) + 1)
    )
    if exigir_todas_paginas and len(imagens_paths) != num_pages:
        raise ValueError(
            f"Numero de paginas fornecidas ({len(imagens_paths)}) diverge do esperado pelo layout ({num_pages})."
        )
    if len(imagens_paths) > num_pages:
        raise ValueError(
            f"Numero de imagens fornecidas ({len(imagens_paths)}) excede o numero de paginas do layout ({num_pages})."
        )

    for img_p in imagens_paths:
        if not img_p.is_file():
            raise FileNotFoundError(f"Imagem nao encontrada: {img_p}")

    out_root = Path(saida_dir)
    out_root.parent.mkdir(parents=True, exist_ok=True)

    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    dst_pts = _fiduciais_canonicos_px(layout)
    tl_px_x, tl_px_y = float(dst_pts[0, 0]), float(dst_pts[0, 1])
    span_x_px = float(dst_pts[1, 0] - dst_pts[0, 0])
    span_y_px = float(dst_pts[3, 1] - dst_pts[0, 1])

    cells_by_page: dict[int, list[dict[str, Any]]] = {}
    for cell in layout["cells"]:
        cells_by_page.setdefault(int(cell["page"]), []).append(cell)

    with get_profile_lock(out_root):
        meta_existente: dict[str, Any] | None = None
        meta_existente_path = out_root / "metadados.json"
        if meta_existente_path.is_file():
            try:
                loaded_meta = json.loads(meta_existente_path.read_text(encoding="utf-8"))
                if isinstance(loaded_meta, dict):
                    meta_existente = loaded_meta
                elif acumular:
                    raise ValueError(
                        f"metadados.json invalido em {out_root}: objeto JSON esperado."
                    )
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                if acumular:
                    raise ValueError(
                        f"metadados.json invalido em {out_root}: {exc}"
                    ) from exc

        if _is_readonly_profile(out_root, meta_existente):
            raise PermissionError("Perfil somente-leitura nao pode ser modificado.")

        extras_meta: dict[str, Any] = {
            k: v
            for k, v in (meta_existente or {}).items()
            if k not in {"version", "canonical_size_px", "cell_height_px", "glifos"}
        }

        cell_heights: list[float] = []
        glifos_meta: dict[str, list[dict[str, Any]]] = {}
        cell_height_existente: float | None = None

        if acumular and meta_existente is not None:
            raw_glifos = meta_existente.get("glifos", {})
            if isinstance(raw_glifos, dict):
                for ch_key, itens in raw_glifos.items():
                    if isinstance(itens, list):
                        glifos_meta[ch_key] = list(itens)
            if "cell_height_px" in meta_existente:
                cell_height_existente = float(meta_existente["cell_height_px"])

        prox_var_por_char: dict[str, int] = {}
        stage_dir = Path(
            tempfile.mkdtemp(
                prefix=f".{out_root.name}_stage_",
                dir=str(out_root.parent),
            )
        )
        out_root_resolved = out_root.resolve()
        stage_root_resolved = stage_dir.resolve()
        staged_rel_files: list[str] = []

        try:
            total_imgs = len(imagens_paths)
            for page_idx, img_path in enumerate(imagens_paths):
                if cancel_event is not None and cancel_event.is_set():
                    raise OperationCancelledError("Extracao de glifos cancelada.")
                if page_idx not in cells_by_page:
                    if progress_cb is not None:
                        progress_cb(page_idx + 1, total_imgs, "extracting")
                    continue

                img_bgr = _ler_imagem_bgr(img_path)
                fiduciais = detectar_fiduciais(img_bgr)
                warped = retificar_pagina(img_bgr, fiduciais, layout)
                norm_warped = normalizar_iluminacao(warped)
                if _detect_sheet_omr_single(warped, norm_img=norm_warped) is None:
                    warped_180 = cv2.rotate(warped, cv2.ROTATE_180)
                    norm_180 = cv2.rotate(norm_warped, cv2.ROTATE_180)
                    if _detect_sheet_omr_single(warped_180, norm_img=norm_180) is not None:
                        warped = warped_180
                        norm_warped = norm_180
                    elif img_bgr.shape[1] > img_bgr.shape[0]:
                        orientado = orientar_e_detectar_omr(img_bgr, layout)
                        if orientado is not None and orientado[1].get("rotation_deg", 0) != 0:
                            img_orientada = orientado[0]
                            fid_rot = detectar_fiduciais(img_orientada)
                            warped = retificar_pagina(img_orientada, fid_rot, layout)
                            norm_warped = normalizar_iluminacao(warped)

                for cell in cells_by_page[page_idx]:
                    if cancel_event is not None and cancel_event.is_set():
                        raise OperationCancelledError("Extracao de glifos cancelada.")
                    x0 = tl_px_x + float(cell["x"]) * span_x_px
                    y0 = tl_px_y + float(cell["y"]) * span_y_px
                    cw = float(cell["w"]) * span_x_px
                    ch = float(cell["h"]) * span_y_px
                    cell_heights.append(ch)

                    baseline_ratio = float(
                        cell.get("baseline_rel", cell.get("baseline_ratio", 0.72))
                    )
                    alinhamento = str(cell.get("alinhamento", "base"))
                    y_baseline_can = y0 + baseline_ratio * ch
                    margin_x = max(4, int(round(cw * INNER_MARGIN_RATIO)))
                    margin_y = max(4, int(round(ch * INNER_MARGIN_RATIO)))

                    ix0 = max(0, int(round(x0)) + margin_x)
                    iy0 = max(0, int(round(y0)) + margin_y)
                    ix1 = min(can_w, int(round(x0 + cw)) - margin_x)
                    iy1 = min(can_h, int(round(y0 + ch)) - margin_y)

                    roi = norm_warped[iy0:iy1, ix0:ix1]
                    resultado = _extrair_tinta_celula(roi, y_baseline_can - iy0)
                    if resultado is None:
                        continue

                    rgba, baseline_offset = resultado
                    ch_char = cell["char"]
                    unicode_code = cell["unicode"]
                    if acumular:
                        if ch_char not in prox_var_por_char:
                            prox_var_por_char[ch_char] = _proximo_indice_variacao(
                                out_root,
                                unicode_code,
                                glifos_meta.get(ch_char, []),
                            )
                        var_idx = prox_var_por_char[ch_char]
                        prox_var_por_char[ch_char] = var_idx + 1
                    else:
                        var_idx = int(cell["variation"])

                    char_stage_dir = (stage_root_resolved / unicode_code).resolve()
                    if (
                        char_stage_dir == stage_root_resolved
                        or not char_stage_dir.is_relative_to(stage_root_resolved)
                    ):
                        raise ValueError(
                            f"Diretorio de glifo invalido no staging: {unicode_code!r}"
                        )
                    char_stage_dir.mkdir(parents=True, exist_ok=True)
                    rel_file = f"{unicode_code}/{var_idx}.png"
                    stage_file = (stage_root_resolved / rel_file).resolve()
                    if (
                        stage_file == stage_root_resolved
                        or not stage_file.is_relative_to(stage_root_resolved)
                    ):
                        raise ValueError(
                            f"Arquivo de glifo invalido no staging: {rel_file!r}"
                        )
                    Image.fromarray(rgba, mode="RGBA").save(stage_file)
                    staged_rel_files.append(rel_file)

                    glifos_meta.setdefault(ch_char, []).append(
                        {
                            "variacao": var_idx,
                            "unicode": unicode_code,
                            "arquivo": rel_file,
                            "largura": int(rgba.shape[1]),
                            "altura": int(rgba.shape[0]),
                            "baseline_offset": baseline_offset,
                            "alinhamento": alinhamento,
                        }
                    )

                if progress_cb is not None:
                    progress_cb(page_idx + 1, total_imgs, "extracting")

            if cancel_event is not None and cancel_event.is_set():
                raise OperationCancelledError("Extracao de glifos cancelada.")

            for variacoes_lista in glifos_meta.values():
                variacoes_lista.sort(key=lambda item: int(item.get("variacao", 0)))

            if acumular and cell_height_existente is not None:
                cell_height_px = cell_height_existente
            elif cell_heights:
                cell_height_px = round(float(np.median(cell_heights)), 2)
            else:
                cell_height_px = 195.0

            metadados: dict[str, Any] = {
                **extras_meta,
                "version": 1,
                "canonical_size_px": [can_w, can_h],
                "cell_height_px": cell_height_px,
                "glifos": glifos_meta,
            }

            if not acumular:
                atomic_write_json(stage_dir / "metadados.json", metadados)
                if not out_root.exists():
                    os.replace(stage_dir, out_root)
                else:
                    backup_dir = (
                        out_root.parent
                        / f".{out_root.name}_bak_{uuid.uuid4().hex[:8]}"
                    )
                    replaced_whole = False
                    try:
                        os.replace(out_root, backup_dir)
                        replaced_whole = True
                    except OSError:
                        replaced_whole = False

                    if replaced_whole:
                        try:
                            os.replace(stage_dir, out_root)
                        except Exception:
                            os.replace(backup_dir, out_root)
                            raise
                        finally:
                            if backup_dir.exists() and out_root.exists():
                                shutil.rmtree(backup_dir, ignore_errors=True)
                    else:
                        out_root.mkdir(parents=True, exist_ok=True)
                        for rel_file in staged_rel_files:
                            dest_file = (out_root_resolved / rel_file).resolve()
                            if (
                                dest_file == out_root_resolved
                                or not dest_file.is_relative_to(out_root_resolved)
                            ):
                                raise ValueError(
                                    f"Destino de glifo fora do diretorio de saida: {rel_file!r}"
                                )
                            dest_file.parent.mkdir(parents=True, exist_ok=True)
                            os.replace(stage_root_resolved / rel_file, dest_file)
                        atomic_write_json(out_root / "metadados.json", metadados)
                        ativos = {
                            (out_root_resolved / item["arquivo"]).resolve()
                            for itens in glifos_meta.values()
                            for item in itens
                            if isinstance(item, dict) and item.get("arquivo")
                        }
                        for child in list(out_root.iterdir()):
                            if child.name == "metadados.json":
                                continue
                            if child.is_dir():
                                for png_old in list(child.glob("*.png")):
                                    if png_old.resolve() not in ativos:
                                        try:
                                            png_old.unlink()
                                        except OSError:
                                            pass
                                try:
                                    next(child.iterdir())
                                except StopIteration:
                                    try:
                                        child.rmdir()
                                    except OSError:
                                        pass
            else:
                out_root.mkdir(parents=True, exist_ok=True)
                committed_files: list[Path] = []
                try:
                    for rel_file in staged_rel_files:
                        dest_file = (out_root_resolved / rel_file).resolve()
                        if (
                            dest_file == out_root_resolved
                            or not dest_file.is_relative_to(out_root_resolved)
                        ):
                            raise ValueError(
                                f"Destino de glifo fora do diretorio de saida: {rel_file!r}"
                            )
                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(stage_root_resolved / rel_file, dest_file)
                        committed_files.append(dest_file)
                    atomic_write_json(out_root / "metadados.json", metadados)
                except Exception:
                    for cfile in committed_files:
                        try:
                            if cfile.is_file():
                                cfile.unlink()
                        except OSError:
                            pass
                    raise
        finally:
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    return metadados


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extrai glifos RGBA das imagens da folha-guia preenchida."
    )
    parser.add_argument(
        "--imagens",
        nargs="+",
        required=True,
        help="Lista ordenada de imagens (JPG/PNG) das paginas fotografadas.",
    )
    parser.add_argument(
        "--layout",
        default="saida/layout.json",
        help="Caminho para o layout.json gerado (padrao: saida/layout.json).",
    )
    parser.add_argument(
        "--saida",
        default="glifos",
        help="Pasta de saida para os glifos e metadados.json (padrao: glifos).",
    )
    parser.add_argument(
        "--acumular",
        action="store_true",
        default=False,
        help="Acumula novas variacoes preservando os glifos e metadados ja existentes.",
    )
    args = parser.parse_args(argv)
    extrair_glifos(
        imagens=args.imagens,
        layout_path=args.layout,
        saida_dir=args.saida,
        acumular=args.acumular,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
