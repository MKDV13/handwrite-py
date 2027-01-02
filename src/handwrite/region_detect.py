"""Deteccao offline de regioes editaveis em PDFs, mapa Set-of-Mark e aplicacao em lote."""

from __future__ import annotations

import base64
import json
import math
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader

from handwrite.artbook import normalizar_ajuste_pagina, normalizar_mapa_ajustes_paginas
from handwrite.paper import (
    DOCUMENT_EXPORT_DPI,
    abrir_documento_completo,
    inspecionar_documento_paginas,
    mm_to_px,
    pt_to_mm,
    resolver_dimensoes_pagina_alvo,
)
from handwrite.profiles import (
    list_profiles,
    reject_unc_path,
    resolve_writable_base_dir,
)
from handwrite.projects import (
    DEFAULT_PROJECT_STATE,
    PDF_DOCUMENT_EMBED_MAX_BYTES,
    normalizar_regiao,
    save_project,
)
from handwrite.renderer_pdf_regions import calcular_escalas_auto_ajuste_lote

_KIND_PRIORITY: dict[str, int] = {
    "acroform": 0,
    "table_cell": 1,
    "ruled_lines": 2,
}

_KIND_COLORS: dict[str, tuple[int, int, int]] = {
    "acroform": (147, 51, 234),     # roxo
    "table_cell": (37, 99, 235),    # azul
    "ruled_lines": (22, 163, 74),   # verde
}
_DEFAULT_COLOR: tuple[int, int, int] = (220, 38, 38)  # vermelho


def _validar_indices_paginas(
    pages: Iterable[int] | None,
    page_count: int,
) -> list[int]:
    """Valida e deduplica indices de pagina 0-based em ordem crescente."""
    if pages is None:
        return list(range(page_count))
    seen: set[int] = set()
    result: list[int] = []
    for raw in pages:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError(f"Indice de pagina invalido (esperado int 0-based): {raw!r}")
        if raw < 0 or raw >= page_count:
            raise IndexError(
                f"Indice de pagina {raw} fora do intervalo (0..{page_count - 1})."
            )
        if raw not in seen:
            seen.add(raw)
            result.append(raw)
    result.sort()
    return result


def _resolver_objeto_pdf(obj: Any) -> Any:
    """Resolve IndirectObject do pypdf de forma segura."""
    if obj is None:
        return None
    if hasattr(obj, "get_object"):
        return obj.get_object()
    return obj


def _obter_prop_campo_pdf(annot: dict[str, Any], chave: str) -> Any:
    """Busca propriedade de campo AcroForm no widget ou nos seus pais (/Parent)."""
    cur: Any = annot
    visitados: set[int] = set()
    while isinstance(cur, dict) and id(cur) not in visitados:
        visitados.add(id(cur))
        if chave in cur:
            return _resolver_objeto_pdf(cur[chave])
        parent = cur.get("/Parent")
        cur = _resolver_objeto_pdf(parent) if parent is not None else None
    return None


def _converter_rect_pdf_para_norm(
    rect: tuple[float, float, float, float],
    crop_box: tuple[float, float, float, float],
    rotation_deg: int,
) -> tuple[float, float, float, float]:
    """Converte /Rect PDF (origem inferior-esquerda) para [0, 1] visual (topo-esquerda)."""
    bx0, by0, bx1, by1 = crop_box
    bw = max(1e-6, bx1 - bx0)
    bh = max(1e-6, by1 - by0)
    rx0, ry0, rx1, ry1 = rect
    left, right = min(rx0, rx1), max(rx0, rx1)
    bottom, top = min(ry0, ry1), max(ry0, ry1)

    rot = int(rotation_deg) % 360
    corners_u: list[float] = []
    corners_v: list[float] = []
    for cx, cy in ((left, bottom), (left, top), (right, bottom), (right, top)):
        nx = (cx - bx0) / bw
        ny = (by1 - cy) / bh
        if rot == 90:
            u, v = 1.0 - ny, nx
        elif rot == 180:
            u, v = 1.0 - nx, 1.0 - ny
        elif rot == 270:
            u, v = ny, 1.0 - nx
        else:
            u, v = nx, ny
        corners_u.append(u)
        corners_v.append(v)

    x0 = max(0.0, min(1.0, min(corners_u)))
    y0 = max(0.0, min(1.0, min(corners_v)))
    x1 = max(0.0, min(1.0, max(corners_u)))
    y1 = max(0.0, min(1.0, max(corners_v)))
    return x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0)


def _detectar_acroform_pagina(
    reader: PdfReader,
    page_index: int,
    page_height_mm: float,
) -> list[dict[str, Any]]:
    """Extrai campos de formulario AcroForm (/Widget) de uma pagina PDF."""
    if page_index < 0 or page_index >= len(reader.pages):
        return []
    page = reader.pages[page_index]
    annots_raw = _resolver_objeto_pdf(page.get("/Annots"))
    if not annots_raw:
        return []

    box = page.cropbox if page.cropbox is not None else page.mediabox
    crop_box = (
        float(box.left),
        float(box.bottom),
        float(box.right),
        float(box.top),
    )
    rot_raw = _resolver_objeto_pdf(page.get("/Rotate")) or 0
    try:
        rotation_deg = int(rot_raw) % 360
    except (TypeError, ValueError):
        rotation_deg = 0

    candidates: list[dict[str, Any]] = []
    for annot_ref in annots_raw:
        annot = _resolver_objeto_pdf(annot_ref)
        if not isinstance(annot, dict):
            continue
        subtype = str(_resolver_objeto_pdf(annot.get("/Subtype")) or "")
        if subtype != "/Widget":
            continue

        rect_obj = _resolver_objeto_pdf(annot.get("/Rect"))
        if not rect_obj or len(rect_obj) != 4:
            continue
        try:
            rx0, ry0, rx1, ry1 = (float(v) for v in rect_obj)
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (rx0, ry0, rx1, ry1)):
            continue

        ft_raw = _obter_prop_campo_pdf(annot, "/FT")
        ft = str(ft_raw) if ft_raw is not None else None
        if ft not in (None, "/Tx", "/Ch"):
            continue

        flags_raw = _resolver_objeto_pdf(annot.get("/F")) or 0
        try:
            annot_flags = int(flags_raw)
        except (TypeError, ValueError):
            annot_flags = 0
        # Bit 2 (Hidden) ou bit 6 (NoView)
        if (annot_flags & 2) or (annot_flags & 32):
            continue

        ff_raw = _obter_prop_campo_pdf(annot, "/Ff") or 0
        try:
            field_flags = int(ff_raw)
        except (TypeError, ValueError):
            field_flags = 0
        # Bit 1 (ReadOnly)
        if field_flags & 1:
            continue

        x, y, w, h = _converter_rect_pdf_para_norm(
            (rx0, ry0, rx1, ry1), crop_box, rotation_deg
        )
        if w < 0.015 or h < 0.008:
            continue

        is_multiline = bool(field_flags & 4096) or (h * page_height_mm >= 14.0)
        field_name_raw = _obter_prop_campo_pdf(annot, "/T")
        field_name = str(field_name_raw).strip() if field_name_raw is not None else ""

        entry: dict[str, Any] = {
            "page": page_index,
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "align": "left",
            "valign": "top" if is_multiline else "middle",
            "bg_fill": "transparent",
            "espacamento_linha_mm": None,
            "kind": "acroform",
        }
        if field_name:
            entry["field_name"] = field_name
        candidates.append(entry)
    return candidates


def _extrair_mascaras_grade(
    gray: np.ndarray,
    dpi: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Extrai mascaras morfologicas horizontal, vertical, grade completa e tabelas."""
    block_size = max(15, int(round(dpi * 0.2)) | 1)
    inv_adapt = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        block_size,
        10,
    )
    bin_ink = cv2.bitwise_or(inv_adapt, (gray < 180).astype(np.uint8) * 255)

    # Black-hat direcional recupera tracos finos/cinza-claros com anti-aliasing a 150 DPI
    # sem sofrer queda do limiar adaptativo 2D perto de bordas verticais ou cabecalhos escuros.
    bh_len = max(7, int(round(dpi * 0.06)) | 1)
    bh_thr = 8
    bh_h = cv2.morphologyEx(
        gray,
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, bh_len)),
    )
    bh_v = cv2.morphologyEx(
        gray,
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(cv2.MORPH_RECT, (bh_len, 1)),
    )
    h_source = cv2.bitwise_or(bin_ink, (bh_h >= bh_thr).astype(np.uint8) * 255)
    v_source = cv2.bitwise_or(bin_ink, (bh_v >= bh_thr).astype(np.uint8) * 255)

    h_len = max(20, int(round(dpi * 0.26)))
    v_len = max(18, int(round(dpi * 0.18)))
    horiz_mask = cv2.morphologyEx(
        h_source,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (h_len, 1)),
    )
    vert_mask = cv2.morphologyEx(
        v_source,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_len)),
    )

    k3 = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    grid_mask = cv2.dilate(cv2.bitwise_or(horiz_mask, vert_mask), k3, iterations=1)

    joints = cv2.bitwise_and(
        cv2.dilate(horiz_mask, k3, iterations=1),
        cv2.dilate(vert_mask, k3, iterations=1),
    )

    table_exclusion_mask = np.zeros_like(grid_mask)
    num_labels, labels, _, _ = cv2.connectedComponentsWithStats(
        grid_mask, connectivity=8
    )
    for lbl in range(1, num_labels):
        comp_mask = labels == lbl
        joint_pixels = cv2.bitwise_and(
            joints, np.where(comp_mask, np.uint8(255), np.uint8(0))
        )
        num_joints, _, _, _ = cv2.connectedComponentsWithStats(
            joint_pixels, connectivity=8
        )
        if (num_joints - 1) >= 4:
            table_exclusion_mask[comp_mask] = 255

    return horiz_mask, vert_mask, grid_mask, table_exclusion_mask


def _celula_possui_texto(
    gray: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    arr_rgb: np.ndarray | None = None,
    page_white: float = 255.0,
) -> bool:
    """Verifica se uma celula contem texto, fundo nao-branco ou preenchimento grafico."""
    mx = max(4, int(round(w * 0.12)))
    my = max(4, int(round(h * 0.12)))
    if w - 2 * mx <= 2:
        mx = max(1, (w - 3) // 2)
    if h - 2 * my <= 2:
        my = max(1, (h - 3) // 2)

    ix0 = x + mx
    iy0 = y + my
    ix1 = x + w - mx
    iy1 = y + h - my
    if ix1 <= ix0 + 2 or iy1 <= iy0 + 2:
        return True

    inner = gray[iy0:iy1, ix0:ix1]
    if inner.size == 0:
        return True

    white_thr = min(228.0, float(page_white) - 22.0)
    bg_p85_thr = min(232.0, float(page_white) - 18.0)
    bg_p85 = float(np.percentile(inner, 85))
    bg_p50 = float(np.percentile(inner, 50))
    bg_p20 = float(np.percentile(inner, 20))
    if bg_p50 < white_thr or bg_p85 < bg_p85_thr:
        return True
    if (bg_p85 - bg_p20) >= 20.0:
        return True

    non_white = inner < white_thr
    if arr_rgb is not None:
        inner_rgb = arr_rgb[iy0:iy1, ix0:ix1]
        chroma = inner_rgb.max(axis=2).astype(np.int16) - inner_rgb.min(axis=2).astype(
            np.int16
        )
        is_uniform_light = (bg_p85 - bg_p20) < 8.0 and bg_p50 >= min(
            230.0, float(page_white) - 20.0
        )
        chroma_thr = 26 if is_uniform_light else 20
        non_white = non_white | ((chroma >= chroma_thr) & (inner <= 245))
    if (float(np.count_nonzero(non_white)) / float(inner.size)) >= 0.06:
        return True

    dark_mask = ((bg_p85 - inner.astype(np.float32)) >= 35.0) | (inner < 140)
    dark_count = int(np.count_nonzero(dark_mask))
    dark_density = dark_count / float(inner.size)
    if dark_density >= 0.005:
        return True

    if dark_count >= 18:
        n_cc, _, stats, _ = cv2.connectedComponentsWithStats(
            dark_mask.astype(np.uint8), connectivity=8
        )
        if n_cc > 1:
            max_area = int(stats[1:, cv2.CC_STAT_AREA].max())
            if max_area >= 10:
                return True
    return False


def _bordas_celula_presentes(
    horiz_mask: np.ndarray,
    vert_mask: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    min_ratio: float = 0.65,
) -> bool:
    """Confirma que os 4 lados da celula possuem traco horizontal/vertical real."""
    img_h, img_w = horiz_mask.shape[:2]
    band = 4

    tx0 = max(0, x)
    tx1 = min(img_w, x + w)
    ty0 = max(0, y)
    ty1 = min(img_h, y + h)
    if tx1 <= tx0 or ty1 <= ty0:
        return False

    top_strip = horiz_mask[max(0, y - band) : min(img_h, y + band + 1), tx0:tx1]
    bot_strip = horiz_mask[
        max(0, y + h - band) : min(img_h, y + h + band + 1), tx0:tx1
    ]
    left_strip = vert_mask[ty0:ty1, max(0, x - band) : min(img_w, x + band + 1)]
    right_strip = vert_mask[
        ty0:ty1, max(0, x + w - band) : min(img_w, x + w + band + 1)
    ]

    if top_strip.size == 0 or bot_strip.size == 0 or left_strip.size == 0 or right_strip.size == 0:
        return False

    top_cov = float(np.count_nonzero(top_strip.any(axis=0))) / float(max(1, tx1 - tx0))
    bot_cov = float(np.count_nonzero(bot_strip.any(axis=0))) / float(max(1, tx1 - tx0))
    left_cov = float(np.count_nonzero(left_strip.any(axis=1))) / float(max(1, ty1 - ty0))
    right_cov = float(np.count_nonzero(right_strip.any(axis=1))) / float(max(1, ty1 - ty0))
    return (
        top_cov >= min_ratio
        and bot_cov >= min_ratio
        and left_cov >= min_ratio
        and right_cov >= min_ratio
    )


def _estimar_altura_base_linhas(heights: list[int], px_per_mm: float) -> float:
    """Estima a altura tipica de uma linha simples mesmo com linhas fundidas (2x)."""
    med_h = float(np.median(heights))
    q25_h = float(np.percentile(heights, 25))
    if q25_h >= 4.5 * px_per_mm and med_h > q25_h * 1.25:
        lower = [h for h in heights if float(h) <= q25_h * 1.25]
        return float(np.median(lower)) if lower else q25_h
    return med_h


def _agrupar_coordenadas_1d(values: list[int], tol: float) -> list[int]:
    """Agrupa coordenadas 1D proximas e retorna a mediana arredondada de cada cluster."""
    if not values:
        return []
    ordered = sorted(values)
    clusters: list[list[int]] = [[ordered[0]]]
    for val in ordered[1:]:
        if float(val - clusters[-1][-1]) <= tol:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return [int(round(float(np.median(cluster)))) for cluster in clusters]


def _agrupar_celulas_em_faixas_horizontais(
    cells: list[tuple[int, int, int, int]],
    base_h: float,
) -> list[list[tuple[int, int, int, int]]]:
    """Agrupa celulas que compartilham o mesmo topo e base em faixas horizontais."""
    band_tol = max(4.0, 0.15 * base_h)
    ordered = sorted(cells, key=lambda c: (c[1], c[1] + c[3], c[0]))
    bands: list[list[tuple[int, int, int, int]]] = []
    for cell in ordered:
        _, cy, _, ch = cell
        cy1 = cy + ch
        placed = False
        for band in bands:
            ref_y0 = float(np.median([b[1] for b in band]))
            ref_y1 = float(np.median([b[1] + b[3] for b in band]))
            if abs(float(cy) - ref_y0) <= band_tol and abs(float(cy1) - ref_y1) <= band_tol:
                band.append(cell)
                placed = True
                break
        if not placed:
            bands.append([cell])
    for band in bands:
        band.sort(key=lambda c: c[0])
    return bands


def _celula_faixa_parece_vazia(
    gray: np.ndarray,
    cell: tuple[int, int, int, int],
    band_y0: int,
    band_y1: int,
    page_white: float,
    *,
    max_dark_frac: float = 0.015,
) -> bool:
    """Verifica rapidamente se uma celula na faixa tem fundo claro e pouca tinta."""
    cx, _, cw, _ = cell
    pad_x = max(4, min(12, cw // 10))
    rx0 = cx + pad_x
    rx1 = cx + cw - pad_x
    pad_y = max(3, min(8, (band_y1 - band_y0) // 20))
    ry0 = band_y0 + pad_y
    ry1 = band_y1 - pad_y
    if rx1 <= rx0 + 4 or ry1 <= ry0 + 2:
        return False
    inner_g = gray[ry0:ry1, rx0:rx1]
    if inner_g.size == 0:
        return False
    bg_ref = float(np.percentile(inner_g, 85))
    min_light = min(225.0, float(page_white) - 25.0)
    if bg_ref < min_light:
        return False
    dark_frac = float(
        np.mean(((bg_ref - inner_g.astype(np.float32)) >= 35.0) | (inner_g < 140))
    )
    return dark_frac < max_dark_frac


def _detectar_degraus_fundo_faixa(
    gray: np.ndarray,
    arr_rgb: np.ndarray | None,
    band_cells: list[tuple[int, int, int, int]],
    band_y0: int,
    band_y1: int,
    base_h: float,
    min_sub_h: int,
    page_white: float,
    *,
    min_step: float = 3.0,
    min_horiz_cov: float = 0.75,
) -> list[int]:
    """Detecta transicoes horizontais sustentadas de cor/luminancia (efeito zebra sem borda)."""
    band_h = band_y1 - band_y0
    if band_h < 2 * min_sub_h:
        return []

    slices_gray: list[np.ndarray] = []
    slices_pix: list[np.ndarray] = []

    def _coletar(max_dark_frac: float) -> None:
        for cx, cy, cw, ch in band_cells:
            if not _celula_faixa_parece_vazia(
                gray, (cx, cy, cw, ch), band_y0, band_y1, page_white, max_dark_frac=max_dark_frac
            ):
                continue
            pad_x = max(4, min(12, cw // 10))
            rx0 = cx + pad_x
            rx1 = cx + cw - pad_x
            if rx1 <= rx0 + 4:
                continue
            g_crop = gray[band_y0:band_y1, rx0:rx1].astype(np.float32)
            slices_gray.append(g_crop)
            if arr_rgb is not None:
                slices_pix.append(arr_rgb[band_y0:band_y1, rx0:rx1, :].astype(np.float32))
            else:
                slices_pix.append(g_crop[:, :, None])

    _coletar(0.015)
    if not slices_gray:
        _coletar(0.08)
    if not slices_gray:
        return []

    gray_band = np.concatenate(slices_gray, axis=1)
    pix_band = np.concatenate(slices_pix, axis=1)
    prof = np.median(pix_band, axis=1)
    gray_prof = np.median(gray_band, axis=1)

    win = max(4, min(6, int(round(0.08 * base_h))))
    ext_win = max(win + 2, min(12, int(round(0.20 * base_h))))
    min_light = min(225.0, float(page_white) - 25.0)
    max_run_len = max(5, int(round(0.15 * base_h)))
    k = max(2, int(round(float(band_h) / base_h)))
    expected_rs = [m * (float(band_h) / float(k)) for m in range(1, k)]

    r_start = max(min_sub_h, win + 1)
    r_end = min(band_h - min_sub_h, band_h - win - 1)
    if r_end < r_start:
        return []

    candidates: list[tuple[int, float, float]] = []
    for r in range(r_start, r_end + 1):
        g_above = float(np.median(gray_prof[r - win : r]))
        g_below = float(np.median(gray_prof[r + 1 : r + 1 + win]))
        if g_above < min_light or g_below < min_light:
            continue

        above_slice = prof[r - win : r]
        below_slice = prof[r + 1 : r + 1 + win]
        above_med = np.median(above_slice, axis=0)
        below_med = np.median(below_slice, axis=0)
        diff_vec = below_med - above_med
        ch_dom = int(np.argmax(np.abs(diff_vec)))
        step_mag = float(abs(diff_vec[ch_dom]))
        if step_mag < min_step:
            continue
        sign = 1.0 if diff_vec[ch_dom] > 0.0 else -1.0

        above_dev = float(np.max(np.abs(above_slice - above_med)))
        below_dev = float(np.max(np.abs(below_slice - below_med)))
        dev_thr = max(1.5, 0.30 * step_mag)
        if above_dev > dev_thr or below_dev > dev_thr:
            continue

        ext_above = float(np.median(prof[max(0, r - ext_win) : r, ch_dom]))
        ext_below = float(np.median(prof[r + 1 : min(band_h, r + 1 + ext_win), ch_dom]))
        if sign * (ext_below - ext_above) < 0.70 * step_mag:
            continue

        imm_jump = sign * float(prof[r + 1, ch_dom] - prof[r - 1, ch_dom])
        if imm_jump < 0.65 * step_mag:
            continue

        col_above = np.median(pix_band[r - win : r, :, ch_dom], axis=0)
        col_below = np.median(pix_band[r + 1 : r + 1 + win, :, ch_dom], axis=0)
        col_step = sign * (col_below - col_above)
        horiz_cov = float(np.mean(col_step >= max(2.0, 0.50 * step_mag)))
        if horiz_cov < min_horiz_cov:
            continue

        above_iqr = float(np.percentile(col_above, 85) - np.percentile(col_above, 15))
        below_iqr = float(np.percentile(col_below, 85) - np.percentile(col_below, 15))
        iqr_thr = max(3.0, 0.50 * step_mag)
        if above_iqr > iqr_thr or below_iqr > iqr_thr:
            continue

        score = step_mag * horiz_cov - 0.5 * (above_dev + below_dev)
        candidates.append((r, score, step_mag))

    if not candidates:
        return []

    runs: list[list[tuple[int, float, float]]] = [[candidates[0]]]
    for item in candidates[1:]:
        if item[0] <= runs[-1][-1][0] + 2:
            runs[-1].append(item)
        else:
            runs.append([item])

    peaks: list[tuple[float, int]] = []
    for run in runs:
        if len(run) > max_run_len:
            continue
        best_r, best_score, _ = max(
            run,
            key=lambda entry: (
                entry[1],
                -min(abs(float(entry[0]) - er) for er in expected_rs),
            ),
        )
        peaks.append((best_score, band_y0 + best_r))

    if not peaks:
        return []

    peaks.sort(key=lambda p: p[0], reverse=True)
    selected: list[int] = []
    for _, split_y in peaks:
        if (split_y - band_y0) < min_sub_h or (band_y1 - split_y) < min_sub_h:
            continue
        if all(abs(split_y - prev_y) >= min_sub_h for prev_y in selected):
            selected.append(split_y)
    selected.sort()
    return selected


def _detectar_cortes_rotulos_faixa(
    gray: np.ndarray,
    label_cell: tuple[int, int, int, int],
    band_y0: int,
    band_y1: int,
    k: int,
    base_h: float,
) -> list[tuple[int, int, int]] | None:
    """Detecta k blocos verticais de rotulos separados por faixas limpas em torno de y0 + m*h/k."""
    band_h = band_y1 - band_y0
    if k < 2 or abs(float(band_h) - k * base_h) > 0.25 * base_h:
        return None

    lx, _, lw, _ = label_cell
    pad_x = max(3, min(10, lw // 10))
    pad_y = max(3, min(6, int(round(0.08 * base_h))))
    rx0 = lx + pad_x
    rx1 = lx + lw - pad_x
    y_roi_0 = band_y0 + pad_y
    y_roi_1 = band_y1 - pad_y
    if rx1 <= rx0 + 4 or (y_roi_1 - y_roi_0) < 10:
        return None

    roi = gray[y_roi_0:y_roi_1, rx0:rx1]
    if roi.size == 0 or roi.shape[1] < 4 or roi.shape[0] < 10:
        return None

    row_bg = np.percentile(roi, 90, axis=1, keepdims=True)
    ink_mask = ((row_bg - roi.astype(np.float32)) >= 35.0) | (roi < 140)
    row_ink = np.count_nonzero(ink_mask, axis=1)
    min_row_ink = max(2, int(round(roi.shape[1] * 0.015)))
    row_has_ink = row_ink >= min_row_ink

    n_rows = roi.shape[0]
    slot_h = float(band_h) / float(k)
    clear_half = max(2, int(round(0.08 * slot_h)))
    expected_ys: list[float] = []
    for m in range(1, k):
        y_exp = float(band_y0) + m * slot_h
        expected_ys.append(y_exp)
        loc = int(round(y_exp)) - y_roi_0
        c0 = max(0, loc - clear_half)
        c1 = min(n_rows, loc + clear_half + 1)
        if c1 > c0 and bool(np.any(row_has_ink[c0:c1])):
            return None

    blocks: list[tuple[int, int, float]] = []
    for m in range(k):
        s_y0 = int(round(float(band_y0) + m * slot_h))
        s_y1 = int(round(float(band_y0) + (m + 1) * slot_h))
        l0 = max(0, s_y0 - y_roi_0)
        l1 = min(n_rows, s_y1 - y_roi_0)
        if l1 <= l0:
            return None
        ink_rows = np.flatnonzero(row_has_ink[l0:l1])
        if ink_rows.size == 0:
            return None
        if int(np.count_nonzero(ink_mask[l0:l1, :])) < 8:
            return None
        top_abs = y_roi_0 + l0 + int(ink_rows[0])
        bot_abs = y_roi_0 + l0 + int(ink_rows[-1])
        if (bot_abs - top_abs + 1) < 4:
            return None
        blocks.append((top_abs, bot_abs, 0.5 * float(top_abs + bot_abs)))

    min_gap = max(5, int(round(0.18 * slot_h)))
    splits: list[tuple[int, int, int]] = []
    for m in range(1, k):
        prev_bot = blocks[m - 1][1]
        cur_top = blocks[m][0]
        gap = cur_top - prev_bot
        if gap < min_gap:
            return None
        dy = blocks[m][2] - blocks[m - 1][2]
        if dy < 0.65 * base_h or dy > 1.35 * base_h:
            return None
        y_split = int(round(expected_ys[m - 1]))
        y_split = max(prev_bot + 2, min(cur_top - 2, y_split))
        splits.append((y_split, prev_bot, cur_top))
    return splits


def _refinar_divisorias_horizontais_componente(
    gray: np.ndarray,
    comp_cells: list[tuple[int, int, int, int]],
    px_per_mm: float,
    dpi: int,
    *,
    arr_rgb: np.ndarray | None = None,
    page_white: float = 255.0,
) -> list[tuple[int, int, int, int]]:
    """Divide celulas fundidas verticalmente por traco fino, degrau de fundo ou rotulos."""
    if len(comp_cells) < 2:
        return list(comp_cells)

    base_h = _estimar_altura_base_linhas([c[3] for c in comp_cells], px_per_mm)
    min_sub_h = max(int(round(4.5 * px_per_mm)), int(round(0.60 * base_h)))
    edge_tol = max(3.0, 0.12 * base_h)
    all_y_edges: list[int] = []
    for _, cy, _, ch in comp_cells:
        all_y_edges.append(cy)
        all_y_edges.append(cy + ch)
    known_y_edges = _agrupar_coordenadas_1d(all_y_edges, edge_tol)

    bh_len = max(7, int(round(dpi * 0.06)) | 1)
    bh_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, bh_len))
    max_line_thick = max(5, int(round(px_per_mm * 1.5)))

    after_bh: list[tuple[int, int, int, int]] = []
    for x, y, w, h in comp_cells:
        anomalous_h = float(h) >= 1.65 * base_h
        has_aligned_div = any(
            (y + min_sub_h) <= y_div <= (y + h - min_sub_h) for y_div in known_y_edges
        )
        if not anomalous_h and not has_aligned_div:
            after_bh.append((x, y, w, h))
            continue

        pad_x = max(3, min(10, w // 10))
        rx0 = x + pad_x
        rx1 = x + w - pad_x
        if rx1 <= rx0 + 4 or (y + h) <= y + 2 * min_sub_h:
            after_bh.append((x, y, w, h))
            continue

        roi = gray[y : y + h, rx0:rx1]
        bh_roi = cv2.morphologyEx(roi, cv2.MORPH_BLACKHAT, bh_kernel)

        qualifying: list[tuple[int, float, int]] = []
        for r in range(min_sub_h, h - min_sub_h + 1):
            vals = bh_roi[r, :]
            row_med = float(np.median(vals))
            row_p25 = float(np.percentile(vals, 25))
            row_cov = float(np.mean(vals >= 3.0))
            abs_y = y + r
            is_aligned = any(abs(abs_y - y_div) <= 4 for y_div in known_y_edges)
            if is_aligned:
                if row_med >= 3.0 and row_p25 >= 2.0 and row_cov >= 0.70:
                    qualifying.append((r, row_med, 1))
            elif anomalous_h and row_med >= 4.0 and row_p25 >= 3.0 and row_cov >= 0.78:
                qualifying.append((r, row_med, 0))

        if not qualifying:
            after_bh.append((x, y, w, h))
            continue

        runs: list[list[tuple[int, float, int]]] = [[qualifying[0]]]
        for item in qualifying[1:]:
            if item[0] == runs[-1][-1][0] + 1:
                runs[-1].append(item)
            else:
                runs.append([item])

        peaks: list[tuple[float, int]] = []
        for run in runs:
            if len(run) > max_line_thick:
                continue
            center_r = (run[0][0] + run[-1][0]) / 2.0
            best_r, best_med, best_aligned = max(
                run,
                key=lambda entry, base_y=y, mid_r=center_r: (
                    entry[1],
                    -float(min(abs((base_y + entry[0]) - yd) for yd in known_y_edges))
                    if entry[2] and known_y_edges
                    else -abs(float(entry[0]) - mid_r),
                ),
            )
            score = best_med + (2.0 if best_aligned else 0.0)
            peaks.append((score, y + best_r))

        if not peaks:
            after_bh.append((x, y, w, h))
            continue

        peaks.sort(key=lambda p: p[0], reverse=True)
        selected: list[int] = []
        for _, split_y in peaks:
            if (split_y - y) < min_sub_h or ((y + h) - split_y) < min_sub_h:
                continue
            if all(abs(split_y - prev_y) >= min_sub_h for prev_y in selected):
                selected.append(split_y)

        if not selected:
            after_bh.append((x, y, w, h))
            continue

        selected.sort()
        sub_cells: list[tuple[int, int, int, int]] = []
        cur_y = y
        for split_y in selected:
            sub_h = split_y - cur_y
            if (float(sub_h) / px_per_mm) >= 4.5:
                sub_cells.append((x, cur_y, w, sub_h))
            cur_y = split_y + 1
        tail_h = (y + h) - cur_y
        if (float(tail_h) / px_per_mm) >= 4.5:
            sub_cells.append((x, cur_y, w, tail_h))

        if sub_cells:
            after_bh.extend(sub_cells)
        else:
            after_bh.append((x, y, w, h))

    if len(after_bh) < 2:
        return after_bh

    # Estagio 2: faixas fundidas sem borda horizontal (degrau zebra + rotulos empilhados).
    base_h = _estimar_altura_base_linhas([c[3] for c in after_bh], px_per_mm)
    min_sub_h = max(int(round(4.5 * px_per_mm)), int(round(0.60 * base_h)))
    comp_min_x = min(c[0] for c in after_bh)
    col_tol = max(8.0, 0.25 * float(np.median([c[2] for c in after_bh])))
    bands = _agrupar_celulas_em_faixas_horizontais(after_bh, base_h)

    refined: list[tuple[int, int, int, int]] = []
    for band_cells in bands:
        band_y0 = max(c[1] for c in band_cells)
        band_y1 = min(c[1] + c[3] for c in band_cells)
        band_h = band_y1 - band_y0
        if float(band_h) < 1.65 * base_h or band_h < 2 * min_sub_h:
            refined.extend(band_cells)
            continue

        k = max(2, int(round(float(band_h) / base_h)))
        slot_h = float(band_h) / float(k)

        step_ys = _detectar_degraus_fundo_faixa(
            gray,
            arr_rgb,
            band_cells,
            band_y0,
            band_y1,
            base_h,
            min_sub_h,
            page_white,
        )

        label_splits: list[tuple[int, int, int]] | None = None
        left_cell = band_cells[0]
        is_leftmost = float(left_cell[0]) <= float(comp_min_x) + col_tol
        has_empty_other = any(
            _celula_faixa_parece_vazia(gray, c, band_y0, band_y1, page_white, max_dark_frac=0.08)
            for c in band_cells[1:]
        )
        if is_leftmost and has_empty_other:
            band_set = set(band_cells)
            other_left_has_text = any(
                c not in band_set
                and float(c[0]) <= float(comp_min_x) + col_tol
                and _celula_possui_texto(
                    gray, c[0], c[1], c[2], c[3], arr_rgb=arr_rgb, page_white=page_white
                )
                for c in after_bh
            )
            if step_ys or other_left_has_text:
                label_splits = _detectar_cortes_rotulos_faixa(
                    gray, left_cell, band_y0, band_y1, k, base_h
                )

        band_splits: list[int] = []
        if step_ys:
            band_splits = list(step_ys)
            if label_splits:
                for y_exp, _, _ in label_splits:
                    if (y_exp - band_y0) < min_sub_h or (band_y1 - y_exp) < min_sub_h:
                        continue
                    if all(abs(y_exp - sy) > 0.25 * slot_h for sy in band_splits) and all(
                        abs(y_exp - sy) >= min_sub_h for sy in band_splits
                    ):
                        band_splits.append(y_exp)
        elif label_splits:
            subtle_ys = _detectar_degraus_fundo_faixa(
                gray,
                arr_rgb,
                band_cells,
                band_y0,
                band_y1,
                base_h,
                min_sub_h,
                page_white,
                min_step=2.0,
                min_horiz_cov=0.70,
            )
            for y_exp, gap_top, gap_bot in label_splits:
                chosen = y_exp
                near_subtle = [
                    sy
                    for sy in subtle_ys
                    if gap_top <= sy <= gap_bot and abs(sy - y_exp) <= 0.25 * slot_h
                ]
                if near_subtle:
                    chosen = min(near_subtle, key=lambda sy: abs(sy - y_exp))
                if (chosen - band_y0) < min_sub_h or (band_y1 - chosen) < min_sub_h:
                    continue
                if all(abs(chosen - prev_y) >= min_sub_h for prev_y in band_splits):
                    band_splits.append(chosen)

        band_splits.sort()
        if not band_splits:
            refined.extend(band_cells)
            continue

        valid_split = True
        prev_y = band_y0
        for sy in band_splits:
            sub_h = sy - prev_y
            if sub_h < min_sub_h or (float(sub_h) / px_per_mm) < 4.5:
                valid_split = False
                break
            prev_y = sy
        tail_h = band_y1 - prev_y
        if tail_h < min_sub_h or (float(tail_h) / px_per_mm) < 4.5:
            valid_split = False

        if not valid_split:
            refined.extend(band_cells)
            continue

        for cx, cy, cw, ch in band_cells:
            cur_y = cy
            for sy in band_splits:
                refined.append((cx, cur_y, cw, sy - cur_y))
                cur_y = sy
            refined.append((cx, cur_y, cw, (cy + ch) - cur_y))

    return refined


def _celula_tem_preenchimento_grafico(
    gray: np.ndarray,
    arr_rgb: np.ndarray | None,
    x: int,
    y: int,
    w: int,
    h: int,
    dpi: int,
    page_white: float,
) -> bool:
    """Identifica preenchimento grafico continuo (continente/ilustracao) vs texto fino."""
    mx = max(3, int(round(w * 0.10)))
    my = max(3, int(round(h * 0.10)))
    if w - 2 * mx < 4:
        mx = max(0, (w - 4) // 2)
    if h - 2 * my < 4:
        my = max(0, (h - 4) // 2)

    ix0 = x + mx
    iy0 = y + my
    ix1 = x + w - mx
    iy1 = y + h - my
    if (ix1 - ix0) < 4 or (iy1 - iy0) < 4:
        return False

    inner_gray = gray[iy0:iy1, ix0:ix1]
    if inner_gray.size == 0:
        return False

    white_thr = min(228.0, float(page_white) - 20.0)
    k_mid = max(5, int(round(dpi * 0.033)) | 1)
    k_solid = max(7, int(round(dpi * 0.046)) | 1)
    min_blob_px = max(25, int(round((dpi / 25.4) ** 2 * 1.0)))

    chroma_mask: np.ndarray | None = None
    if arr_rgb is not None:
        inner_rgb = arr_rgb[iy0:iy1, ix0:ix1]
        chroma = inner_rgb.max(axis=2).astype(np.int16) - inner_rgb.min(axis=2).astype(
            np.int16
        )
        chroma_mask = ((chroma >= 20) & (inner_gray <= 230)) | (
            (chroma >= 28) & (inner_gray <= 245)
        )

    mid_mask = (inner_gray >= 70) & (inner_gray <= white_thr)
    if chroma_mask is not None:
        mid_mask = mid_mask | chroma_mask

    mid_open = cv2.morphologyEx(
        mid_mask.astype(np.uint8) * 255,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (k_mid, k_mid)),
    )
    mid_frac = float(np.count_nonzero(mid_open)) / float(inner_gray.size)
    if mid_frac >= 0.08:
        n_cc, _, stats, _ = cv2.connectedComponentsWithStats(mid_open, connectivity=8)
        if n_cc > 1:
            max_area = int(stats[1:, cv2.CC_STAT_AREA].max())
            if max_area >= min(min_blob_px, max(20, int(inner_gray.size * 0.05))):
                return True

    non_white = inner_gray < white_thr
    if chroma_mask is not None:
        non_white = non_white | chroma_mask
    solid_open = cv2.morphologyEx(
        non_white.astype(np.uint8) * 255,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (k_solid, k_solid)),
    )
    solid_frac = float(np.count_nonzero(solid_open)) / float(inner_gray.size)
    if solid_frac >= 0.12:
        n_cc, _, stats, _ = cv2.connectedComponentsWithStats(solid_open, connectivity=8)
        if n_cc > 1:
            max_area = int(stats[1:, cv2.CC_STAT_AREA].max())
            if max_area >= min(min_blob_px, max(25, int(inner_gray.size * 0.08))):
                return True

    return False


def _subdividir_intervalos_grade(
    edges: list[int],
    cell_spans: list[tuple[int, int]],
    base_step: float,
    tol: float,
) -> list[tuple[int, int]]:
    """Converte bordas em intervalos e subdivide lacunas nao cobertas por celulas."""
    min_iv = max(6, int(round(0.35 * base_step)))
    intervals: list[tuple[int, int]] = []
    for i in range(len(edges) - 1):
        a = edges[i]
        b = edges[i + 1]
        span = b - a
        if span < min_iv:
            continue
        covered_by_cell = any(
            abs(cs - a) <= tol and abs(ce - b) <= tol for cs, ce in cell_spans
        )
        split_thr = 2.2 * base_step if i == 0 else 1.85 * base_step
        if not covered_by_cell and float(span) >= split_thr and base_step > 1.0:
            n_parts = max(2, int(round(float(span) / base_step)))
            step = float(span) / float(n_parts)
            for p_idx in range(n_parts):
                pa = int(round(float(a) + p_idx * step))
                pb = int(round(float(a) + (p_idx + 1) * step))
                if pb - pa >= min_iv:
                    intervals.append((pa, pb))
        else:
            intervals.append((a, b))
    return intervals


def _grade_eh_mapa_ou_ilustracao(
    gray: np.ndarray,
    arr_rgb: np.ndarray | None,
    comp_bbox: tuple[int, int, int, int],
    comp_cells: list[tuple[int, int, int, int]],
    dpi: int,
    page_white: float,
) -> bool:
    """Rejeita grades inteiras cujo corpo contenha preenchimento grafico distribuido."""
    if len(comp_cells) < 4:
        return False

    gx, gy, gw, gh = comp_bbox
    base_w = float(np.median([c[2] for c in comp_cells]))
    base_h = float(np.median([c[3] for c in comp_cells]))
    tol_x = max(5.0, min(14.0, 0.25 * base_w))
    tol_y = max(5.0, min(14.0, 0.25 * base_h))

    raw_x = [gx, gx + gw]
    raw_y = [gy, gy + gh]
    x_spans: list[tuple[int, int]] = []
    y_spans: list[tuple[int, int]] = []
    for cx, cy, cw, ch in comp_cells:
        raw_x.extend((cx, cx + cw))
        raw_y.extend((cy, cy + ch))
        x_spans.append((cx, cx + cw))
        y_spans.append((cy, cy + ch))

    col_edges = _agrupar_coordenadas_1d(raw_x, tol_x)
    row_edges = _agrupar_coordenadas_1d(raw_y, tol_y)
    cols = _subdividir_intervalos_grade(col_edges, x_spans, base_w, tol_x)
    rows = _subdividir_intervalos_grade(row_edges, y_spans, base_h, tol_y)

    body_rows = rows[1:]
    body_cols = cols[1:]
    if not body_rows or not body_cols:
        return False

    graphic_count = 0
    graphic_rows: set[int] = set()
    graphic_cols: set[int] = set()
    for r_idx, (ry0, ry1) in enumerate(body_rows):
        for c_idx, (cx0, cx1) in enumerate(body_cols):
            if _celula_tem_preenchimento_grafico(
                gray, arr_rgb, cx0, ry0, cx1 - cx0, ry1 - ry0, dpi, page_white
            ):
                graphic_count += 1
                graphic_rows.add(r_idx)
                graphic_cols.add(c_idx)

    total_body = float(len(body_rows) * len(body_cols))
    min_rows = 2 if len(body_rows) >= 2 else 1
    min_cols = 2 if len(body_cols) >= 2 else 1
    return (
        graphic_count >= 3
        and (graphic_count / total_body) >= 0.18
        and len(graphic_rows) >= min_rows
        and len(graphic_cols) >= min_cols
    )


def _detectar_celulas_tabela_pagina(
    gray: np.ndarray,
    horiz_mask: np.ndarray,
    vert_mask: np.ndarray,
    grid_mask: np.ndarray,
    page_index: int,
    page_height_mm: float,
    *,
    arr_rgb: np.ndarray | None = None,
    dpi: int = 150,
    rejected_bboxes_out: list[tuple[int, int, int, int]] | None = None,
) -> list[dict[str, Any]]:
    """Encontra celulas fechadas e vazias de tabelas a partir das mascaras morfologicas."""
    img_h, img_w = gray.shape[:2]
    px_per_mm = float(img_h) / max(1.0, float(page_height_mm))

    contours, hierarchy = cv2.findContours(
        grid_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None or len(contours) == 0:
        return []

    hier = hierarchy[0]
    cells_by_parent: dict[int, list[tuple[int, int, int, int]]] = {}
    parent_bboxes: dict[int, tuple[int, int, int, int]] = {}
    for idx, cnt in enumerate(contours):
        # Apenas furos internos da grade (contornos filhos).
        parent_id = int(hier[idx][3])
        if parent_id == -1:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        if w <= 4 or h <= 4:
            continue

        rect_area = float(w * h)
        cnt_area = float(cv2.contourArea(cnt))
        if (cnt_area / max(1.0, rect_area)) < 0.85:
            continue

        w_mm = float(w) / px_per_mm
        h_mm = float(h) / px_per_mm
        if w_mm < 8.0 or h_mm < 4.5:
            continue
        if (w / float(img_w)) > 0.92 and (h / float(img_h)) > 0.85:
            continue

        if not _bordas_celula_presentes(horiz_mask, vert_mask, x, y, w, h):
            continue

        cells_by_parent.setdefault(parent_id, []).append((x, y, w, h))
        if parent_id not in parent_bboxes:
            parent_bboxes[parent_id] = cv2.boundingRect(contours[parent_id])

    page_white = max(220.0, float(np.percentile(gray, 90)))
    candidates: list[dict[str, Any]] = []
    for parent_id, comp_cells in cells_by_parent.items():
        refined_cells = _refinar_divisorias_horizontais_componente(
            gray,
            comp_cells,
            px_per_mm,
            dpi,
            arr_rgb=arr_rgb,
            page_white=page_white,
        )
        parent_bbox = parent_bboxes[parent_id]
        if _grade_eh_mapa_ou_ilustracao(
            gray, arr_rgb, parent_bbox, refined_cells, dpi, page_white
        ):
            if rejected_bboxes_out is not None:
                rejected_bboxes_out.append(parent_bbox)
            continue

        for x, y, w, h in refined_cells:
            if _celula_possui_texto(
                gray, x, y, w, h, arr_rgb=arr_rgb, page_white=page_white
            ):
                continue

            inset_x = max(2.0, min(float(w) * 0.04, px_per_mm * 1.0))
            inset_y = max(2.0, min(float(h) * 0.06, px_per_mm * 0.8))
            ix = float(x) + inset_x
            iy = float(y) + inset_y
            iw = float(w) - 2.0 * inset_x
            ih = float(h) - 2.0 * inset_y
            if iw <= 2.0 or ih <= 2.0:
                continue

            candidates.append(
                {
                    "page": page_index,
                    "x": max(0.0, min(1.0, ix / float(img_w))),
                    "y": max(0.0, min(1.0, iy / float(img_h))),
                    "w": max(0.0, min(1.0, iw / float(img_w))),
                    "h": max(0.0, min(1.0, ih / float(img_h))),
                    "align": "center",
                    "valign": "middle",
                    "bg_fill": "transparent",
                    "espacamento_linha_mm": None,
                    "kind": "table_cell",
                }
            )
    return candidates


def _faixa_entre_linhas_limpa(
    gray: np.ndarray,
    x0: float,
    x1: float,
    y_a: float,
    y_b: float,
) -> bool:
    """Verifica se a faixa entre duas linhas horizontais nao contem texto impresso."""
    img_h, img_w = gray.shape[:2]
    dy = y_b - y_a
    if dy <= 4.0:
        return False
    pad_y = max(2.0, dy * 0.20)
    iy0 = max(0, int(round(y_a + pad_y)))
    iy1 = min(img_h, int(round(y_b - pad_y)))
    ix0 = max(0, int(round(x0 + 4.0)))
    ix1 = min(img_w, int(round(x1 - 4.0)))
    if iy1 <= iy0 or ix1 <= ix0:
        return False

    band = gray[iy0:iy1, ix0:ix1]
    if band.size == 0:
        return False
    bg_val = float(np.percentile(band, 85))
    dark = ((bg_val - band.astype(np.float32)) >= 35.0) | (band < 140)
    density = float(np.count_nonzero(dark)) / float(band.size)
    return density < 0.025


def _linhas_mesmo_bloco(
    bloco: list[tuple[float, float, float]],
    nova_linha: tuple[float, float, float],
    img_w: int,
    px_per_mm: float,
    gray: np.ndarray,
) -> bool:
    """Indica se uma linha horizontal consecutiva pertence ao bloco atual."""
    prev = bloco[-1]
    x0_a, x1_a, y_a = prev
    x0_b, x1_b, y_b = nova_linha

    dy = y_b - y_a
    if dy < 4.0 * px_per_mm or dy > 22.0 * px_per_mm:
        return False

    inter = max(0.0, min(x1_a, x1_b) - max(x0_a, x0_b))
    union = max(1e-6, max(x1_a, x1_b) - min(x0_a, x0_b))
    h_iou = inter / union
    aligned_edges = (
        abs(x0_a - x0_b) <= 0.08 * float(img_w)
        and abs(x1_a - x1_b) <= 0.08 * float(img_w)
    )
    if h_iou < 0.70 and not aligned_edges:
        return False

    if len(bloco) >= 2:
        gaps = [bloco[i + 1][2] - bloco[i][2] for i in range(len(bloco) - 1)]
        step = float(np.median(gaps))
        if abs(dy - step) > max(2.0, 0.25 * step):
            return False

    return _faixa_entre_linhas_limpa(
        gray,
        max(x0_a, x0_b),
        min(x1_a, x1_b),
        y_a,
        y_b,
    )


def _detectar_blocos_linhas_pagina(
    gray: np.ndarray,
    vert_mask: np.ndarray,
    table_exclusion_mask: np.ndarray,
    page_index: int,
    page_height_mm: float,
    dpi: int,
) -> list[dict[str, Any]]:
    """Detecta blocos de linhas horizontais livres (pautadas) e calcula passo em mm."""
    img_h, img_w = gray.shape[:2]
    px_per_mm = float(img_h) / max(1.0, float(page_height_mm))

    blur_h = max(7, int(round(dpi * 0.12)) | 1)
    bg = cv2.GaussianBlur(gray, (1, blur_h), 0)
    diff = np.clip(bg.astype(np.float32) - gray.astype(np.float32), 0.0, 255.0)
    thr = max(8.0, float(np.percentile(diff, 75)) * 3.0 + 4.0)
    cand_mask = (diff >= thr).astype(np.uint8) * 255

    min_line_px = max(40, int(round(float(img_w) * 0.15)))
    free_h = cv2.morphologyEx(
        cand_mask,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (min_line_px, 1)),
    )

    k5 = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    excl_dil = cv2.dilate(table_exclusion_mask, k5, iterations=1)
    vert_dil = cv2.dilate(vert_mask, k5, iterations=1)
    free_h = cv2.bitwise_and(free_h, cv2.bitwise_not(excl_dil))

    max_line_h = max(8, int(round(px_per_mm * 2.2)))
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(free_h, connectivity=8)
    segments: list[tuple[float, float, float]] = []
    for lbl in range(1, num_labels):
        sx = int(stats[lbl, cv2.CC_STAT_LEFT])
        sy = int(stats[lbl, cv2.CC_STAT_TOP])
        sw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        sh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if sw < min_line_px or sh > max_line_h:
            continue
        if (area / float(max(1, sw * sh))) < 0.45:
            continue
        # Ignora segmentos que cruzam linhas verticais formando tabela.
        roi_v = vert_dil[max(0, sy - 2) : min(img_h, sy + sh + 2), sx : sx + sw]
        if roi_v.size > 0 and int(np.count_nonzero(roi_v)) > max(12, int(sw * 0.05)):
            continue
        y_center = float(sy) + float(sh - 1) / 2.0
        segments.append((float(sx), float(sx + sw), y_center))

    segments.sort(key=lambda seg: (seg[2], seg[0]))

    # Agrupa em blocos de linhas consecutivas com espacamento regular.
    blocos: list[list[tuple[float, float, float]]] = []
    for seg in segments:
        placed = False
        for bloco in reversed(blocos):
            if _linhas_mesmo_bloco(bloco, seg, img_w, px_per_mm, gray):
                bloco.append(seg)
                placed = True
                break
        if not placed:
            blocos.append([seg])

    candidates: list[dict[str, Any]] = []
    for bloco in blocos:
        if len(bloco) < 2:
            continue
        gaps = [bloco[i + 1][2] - bloco[i][2] for i in range(len(bloco) - 1)]
        step_px = float(np.median(gaps))
        esp_mm = round(max(2.0, min(60.0, step_px / px_per_mm)), 2)

        x0 = float(np.median([seg[0] for seg in bloco]))
        x1 = float(np.median([seg[1] for seg in bloco]))
        y_top = max(0.0, bloco[0][2] - 0.80 * step_px)
        y_bottom = min(float(img_h), bloco[-1][2] + 0.25 * step_px)
        if x1 - x0 <= 4.0 or y_bottom - y_top <= 4.0:
            continue

        candidates.append(
            {
                "page": page_index,
                "x": max(0.0, min(1.0, x0 / float(img_w))),
                "y": max(0.0, min(1.0, y_top / float(img_h))),
                "w": max(0.0, min(1.0, (x1 - x0) / float(img_w))),
                "h": max(0.0, min(1.0, (y_bottom - y_top) / float(img_h))),
                "align": "left",
                "valign": "top",
                "bg_fill": "transparent",
                "espacamento_linha_mm": esp_mm,
                "kind": "ruled_lines",
                "line_count": len(bloco),
            }
        )
    return candidates


def _metricas_sobreposicao(
    a: dict[str, Any],
    b: dict[str, Any],
) -> tuple[float, float]:
    """Retorna (iou, max_containment) entre duas regioes normalizadas."""
    ax0, ay0 = float(a["x"]), float(a["y"])
    ax1, ay1 = ax0 + float(a["w"]), ay0 + float(a["h"])
    bx0, by0 = float(b["x"]), float(b["y"])
    bx1, by1 = bx0 + float(b["w"]), by0 + float(b["h"])

    ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    if inter <= 0.0:
        return 0.0, 0.0

    area_a = max(1e-12, float(a["w"]) * float(a["h"]))
    area_b = max(1e-12, float(b["w"]) * float(b["h"]))
    union = max(1e-12, area_a + area_b - inter)
    iou = inter / union
    containment = max(inter / area_a, inter / area_b)
    return iou, containment


def _deduplicar_candidatos(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Remove duplicatas e sobreposicoes significativas preservando maior prioridade."""
    ordenados = sorted(
        candidates,
        key=lambda c: (
            int(c["page"]),
            _KIND_PRIORITY.get(str(c.get("kind") or ""), 9),
            float(c["w"]) * float(c["h"]),
        ),
    )
    mantidos: list[dict[str, Any]] = []
    for cand in ordenados:
        dup = False
        for prev in mantidos:
            if int(prev["page"]) != int(cand["page"]):
                continue
            iou, containment = _metricas_sobreposicao(prev, cand)
            if iou >= 0.45 or containment >= 0.70:
                dup = True
                break
        if not dup:
            mantidos.append(cand)
    return mantidos


def _ordenar_leitura_natural(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Ordena regioes por (page, y_band, x) em ordem natural de leitura."""
    por_pagina: dict[int, list[dict[str, Any]]] = {}
    for cand in candidates:
        por_pagina.setdefault(int(cand["page"]), []).append(cand)

    resultado: list[dict[str, Any]] = []
    for p_idx in sorted(por_pagina):
        itens = sorted(
            por_pagina[p_idx],
            key=lambda c: (float(c["y"]) + float(c["h"]) / 2.0, float(c["x"])),
        )
        bandas: list[list[dict[str, Any]]] = []
        for item in itens:
            iy0 = float(item["y"])
            ih = float(item["h"])
            iy1 = iy0 + ih
            icy = iy0 + ih / 2.0
            placed = False
            for banda in bandas:
                b_cy = sum(float(b["y"]) + float(b["h"]) / 2.0 for b in banda) / float(
                    len(banda)
                )
                b_min_h = min(float(b["h"]) for b in banda)
                min_h = min(ih, b_min_h)
                b_y0 = sum(float(b["y"]) for b in banda) / float(len(banda))
                b_y1 = sum(float(b["y"]) + float(b["h"]) for b in banda) / float(
                    len(banda)
                )
                v_overlap = max(0.0, min(iy1, b_y1) - max(iy0, b_y0))
                if abs(icy - b_cy) <= max(0.012, 0.45 * min_h) or (
                    v_overlap >= 0.50 * max(1e-9, min_h)
                ):
                    banda.append(item)
                    placed = True
                    break
            if not placed:
                bandas.append([item])

        bandas.sort(
            key=lambda b: sum(float(item["y"]) for item in b) / float(len(b))
        )
        for banda in bandas:
            banda.sort(key=lambda item: float(item["x"]))
            resultado.extend(banda)
    return resultado


def _abrir_pypdf_reader(pdf_path: Path) -> PdfReader:
    reader = PdfReader(str(pdf_path), strict=False)
    if reader.is_encrypted:
        try:
            decrypted = reader.decrypt("")
        except Exception:
            decrypted = 0
        if not decrypted:
            raise ValueError(
                f"O arquivo PDF '{pdf_path.name}' esta protegido por senha."
            )
    return reader


def detect_pdf_regions(
    pdf_path: str | Path,
    pages: Iterable[int] | None = None,
    dpi: int = 150,
    include_acroform: bool = True,
    include_tables: bool = True,
    include_lines: bool = True,
) -> dict[str, Any]:
    """Detecta automaticamente regioes editaveis em PDF (AcroForm, tabelas, linhas)."""
    if isinstance(dpi, bool) or not (36 <= int(dpi) <= 600):
        raise ValueError("dpi deve estar entre 36 e 600.")
    dpi_eff = int(dpi)

    safe_path = reject_unc_path(pdf_path, "Caminho de PDF")
    resolved_pdf = Path(safe_path).resolve()

    raw_candidates: list[dict[str, Any]] = []
    pages_summary: list[dict[str, Any]] = []

    with abrir_documento_completo(resolved_pdf) as handle:
        doc_info = handle.info
        page_count = int(doc_info["page_count"])
        target_pages = _validar_indices_paginas(pages, page_count)

        reader: PdfReader | None = None
        if include_acroform and handle.is_pdf:
            reader = _abrir_pypdf_reader(resolved_pdf)

        for p_idx in target_pages:
            p_meta = doc_info["pages"][p_idx]
            w_mm = round(float(p_meta.get("width_mm", pt_to_mm(p_meta["width_pt"]))), 2)
            h_mm = round(float(p_meta.get("height_mm", pt_to_mm(p_meta["height_pt"]))), 2)
            pages_summary.append(
                {
                    "page": p_idx,
                    "width_pt": float(p_meta["width_pt"]),
                    "height_pt": float(p_meta["height_pt"]),
                    "width_mm": w_mm,
                    "height_mm": h_mm,
                    "page_size_mm": [w_mm, h_mm],
                    "width_px_300": int(p_meta["width_px_300"]),
                    "height_px_300": int(p_meta["height_px_300"]),
                }
            )

            if reader is not None:
                raw_candidates.extend(_detectar_acroform_pagina(reader, p_idx, h_mm))

            if include_tables or include_lines:
                page_rgb, _, _ = handle.rasterizar(p_idx, dpi_eff)
                try:
                    arr_rgb = np.asarray(page_rgb, dtype=np.uint8)
                    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)
                finally:
                    page_rgb.close()

                horiz_mask, vert_mask, grid_mask, table_excl = _extrair_mascaras_grade(
                    gray, dpi_eff
                )
                rejected_grid_bboxes: list[tuple[int, int, int, int]] = []
                if include_tables:
                    raw_candidates.extend(
                        _detectar_celulas_tabela_pagina(
                            gray,
                            horiz_mask,
                            vert_mask,
                            grid_mask,
                            p_idx,
                            h_mm,
                            arr_rgb=arr_rgb,
                            dpi=dpi_eff,
                            rejected_bboxes_out=rejected_grid_bboxes,
                        )
                    )
                if include_lines:
                    lines_excl = table_excl
                    if rejected_grid_bboxes:
                        lines_excl = table_excl.copy()
                        pad = max(4, int(round(dpi_eff * 0.04)))
                        img_h, img_w = lines_excl.shape[:2]
                        for gx, gy, gw, gh in rejected_grid_bboxes:
                            ex0 = max(0, gx - pad)
                            ey0 = max(0, gy - pad)
                            ex1 = min(img_w, gx + gw + pad)
                            ey1 = min(img_h, gy + gh + pad)
                            lines_excl[ey0:ey1, ex0:ex1] = 255
                    raw_candidates.extend(
                        _detectar_blocos_linhas_pagina(
                            gray, vert_mask, lines_excl, p_idx, h_mm, dpi_eff
                        )
                    )

    page_mm_by_idx = {int(p["page"]): p["page_size_mm"] for p in pages_summary}
    deduped = _deduplicar_candidatos(raw_candidates)
    ordered = _ordenar_leitura_natural(deduped)

    regions: list[dict[str, Any]] = []
    regions_meta: dict[str, dict[str, Any]] = {}
    for seq, cand in enumerate(ordered, start=1):
        reg_id = f"Q{seq}"
        p_idx = int(cand["page"])
        norm_reg = normalizar_regiao(
            {
                "id": reg_id,
                "label": reg_id,
                "page": p_idx,
                "x": cand["x"],
                "y": cand["y"],
                "w": cand["w"],
                "h": cand["h"],
                "text": "",
                "align": cand.get("align", "left"),
                "valign": cand.get("valign", "top"),
                "bg_fill": cand.get("bg_fill", "transparent"),
                "espacamento_linha_mm": cand.get("espacamento_linha_mm"),
            }
        )
        regions.append(norm_reg)

        meta_entry: dict[str, Any] = {
            "kind": str(cand.get("kind") or "unknown"),
            "page": p_idx,
            "page_size_mm": list(page_mm_by_idx.get(p_idx, [0.0, 0.0])),
        }
        if "line_count" in cand:
            meta_entry["line_count"] = int(cand["line_count"])
        if "field_name" in cand:
            meta_entry["field_name"] = str(cand["field_name"])
        regions_meta[reg_id] = meta_entry

    return {
        "pdf_path": str(resolved_pdf),
        "name": str(doc_info["name"]),
        "page_count": page_count,
        "detected_pages": list(target_pages),
        "dpi": dpi_eff,
        "pages": pages_summary,
        "regions": regions,
        "regions_meta": regions_meta,
    }


def _carregar_fonte_tag(font_size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=font_size)
    except TypeError:
        return ImageFont.load_default()


def _desenhar_anotacoes_em_pagina(
    page_rgb: Image.Image,
    page_regions: list[dict[str, Any]],
    regions_meta: dict[str, dict[str, Any]],
) -> Image.Image:
    """Desenha contornos e tags Set-of-Mark legiveis sobre uma pagina RGB."""
    base = page_rgb.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    pw, ph = base.size

    font_size = max(12, min(20, int(round(min(pw, ph) * 0.015))))
    font = _carregar_fonte_tag(font_size)
    stroke_w = max(2, int(round(min(pw, ph) / 600.0)))

    for reg in page_regions:
        reg_id = str(reg["id"])
        meta = regions_meta.get(reg_id, {})
        kind = str(meta.get("kind") or "")
        rgb = _KIND_COLORS.get(kind, _DEFAULT_COLOR)

        x0 = max(0, min(pw - 1, int(round(float(reg["x"]) * pw))))
        y0 = max(0, min(ph - 1, int(round(float(reg["y"]) * ph))))
        x1 = max(x0 + 1, min(pw, int(round((float(reg["x"]) + float(reg["w"])) * pw))))
        y1 = max(y0 + 1, min(ph, int(round((float(reg["y"]) + float(reg["h"])) * ph))))
        box_w = x1 - x0
        box_h = y1 - y0

        draw.rectangle(
            [x0, y0, x1 - 1, y1 - 1],
            fill=(rgb[0], rgb[1], rgb[2], 28),
            outline=(rgb[0], rgb[1], rgb[2], 230),
            width=stroke_w,
        )

        tag_text = str(reg.get("label") or reg_id)
        tb = draw.textbbox((0, 0), tag_text, font=font)
        tw = max(1, tb[2] - tb[0])
        th = max(1, tb[3] - tb[1])
        pad_x = 4
        pad_y = 2
        badge_w = tw + 2 * pad_x
        badge_h = th + 2 * pad_y

        if box_w >= badge_w + 6 and box_h >= badge_h + 4:
            bx0 = x0 + 2
            by0 = y0 + 2
        else:
            bx0 = max(0, min(pw - badge_w, x0 + (box_w - badge_w) // 2))
            by0 = max(0, min(ph - badge_h, y0 + (box_h - badge_h) // 2))
        bx1 = min(pw, bx0 + badge_w)
        by1 = min(ph, by0 + badge_h)

        draw.rectangle([bx0, by0, bx1, by1], fill=(rgb[0], rgb[1], rgb[2], 235))
        draw.text(
            (bx0 + pad_x - tb[0], by0 + pad_y - tb[1]),
            tag_text,
            fill=(255, 255, 255, 255),
            font=font,
        )

    composed = Image.alpha_composite(base, overlay)
    try:
        return composed.convert("RGB")
    finally:
        composed.close()
        overlay.close()
        base.close()


def render_annotated_pages(
    pdf_path: str | Path,
    regions: list[dict[str, Any]] | dict[str, Any],
    output_dir: str | Path,
    dpi: int = 150,
    *,
    pages: Iterable[int] | None = None,
    regions_meta: dict[str, dict[str, Any]] | None = None,
) -> list[Path]:
    """Salva page_XX.png anotadas com contorno e ID (Set-of-Mark) de cada regiao."""
    if isinstance(dpi, bool) or not (36 <= int(dpi) <= 600):
        raise ValueError("dpi deve estar entre 36 e 600.")
    dpi_eff = int(dpi)

    if isinstance(regions, dict):
        regions_list = list(regions.get("regions") or [])
        meta_map: dict[str, dict[str, Any]] = dict(
            regions_meta if regions_meta is not None else (regions.get("regions_meta") or {})
        )
    else:
        regions_list = list(regions or [])
        meta_map = dict(regions_meta or {})

    por_pagina: dict[int, list[dict[str, Any]]] = {}
    for reg in regions_list:
        por_pagina.setdefault(int(reg.get("page", 0)), []).append(reg)

    safe_pdf = reject_unc_path(pdf_path, "Caminho de PDF")
    resolved_pdf = Path(safe_pdf).resolve()
    safe_out = reject_unc_path(output_dir, "Diretorio de saida")
    out_dir = Path(safe_out)
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_paths: list[Path] = []
    with abrir_documento_completo(resolved_pdf) as handle:
        page_count = int(handle.info["page_count"])
        target_pages = _validar_indices_paginas(pages, page_count)
        for p_idx in target_pages:
            page_rgb, _, _ = handle.rasterizar(p_idx, dpi_eff)
            try:
                annotated = _desenhar_anotacoes_em_pagina(
                    page_rgb, por_pagina.get(p_idx, []), meta_map
                )
            finally:
                page_rgb.close()
            try:
                out_file = out_dir / f"page_{p_idx + 1:02d}.png"
                annotated.save(out_file, format="PNG")
                saved_paths.append(out_file)
            finally:
                annotated.close()
    return saved_paths


def resolve_profile_dir(
    profile_name: str | Path,
    *,
    base_dir: str | Path | None = None,
) -> tuple[Path, str]:
    """Resolve diretorio de perfil de caligrafia e seu identificador canonico."""
    raw = reject_unc_path(profile_name, "Perfil de caligrafia")
    if not raw:
        raise ValueError("Informe o nome ou caminho do perfil de caligrafia.")

    direct = Path(raw)
    if direct.is_dir() and (direct / "metadados.json").is_file():
        resolved = direct.resolve()
        return resolved, str(profile_name).strip() if not direct.is_absolute() else resolved.name

    root = Path(base_dir).resolve() if base_dir is not None else resolve_writable_base_dir()
    perfis = list_profiles(root, include_builtin_demo=True)
    needle = raw.casefold()
    for item in perfis:
        pid = str(item.get("id") or "")
        pname = str(item.get("nome") or "")
        pdir = Path(str(item["caminho"]))
        if needle in (pid.casefold(), pname.casefold(), pdir.name.casefold()):
            return pdir.resolve(), pid

    raise FileNotFoundError(
        f"Perfil de caligrafia nao encontrado: {profile_name!r} (raiz: {root})."
    )


def _carregar_respostas(answers: dict[str, Any] | str | Path) -> dict[str, str]:
    if isinstance(answers, dict):
        raw_map = answers
    else:
        ans_path = Path(reject_unc_path(answers, "Arquivo de respostas"))
        if not ans_path.is_file():
            raise FileNotFoundError(f"Arquivo de respostas nao encontrado: {ans_path}")
        try:
            raw_map = json.loads(ans_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"JSON de respostas invalido: {exc}") from exc
        if not isinstance(raw_map, dict):
            raise ValueError("O JSON de respostas deve ser um objeto {id: texto}.")
    return {str(k): ("" if v is None else str(v)) for k, v in raw_map.items()}


def _calcular_tamanhos_paginas_300(
    doc_info: dict[str, Any],
    base_state: dict[str, Any],
) -> dict[int, tuple[int, int]]:
    """Calcula (width_px_300, height_px_300) por pagina respeitando ajustes de pagina."""
    target_mm = resolver_dimensoes_pagina_alvo(
        page_size_preset=base_state.get(
            "page_size_preset", DEFAULT_PROJECT_STATE["page_size_preset"]
        ),
        page_width_mm=base_state.get(
            "page_width_mm", DEFAULT_PROJECT_STATE["page_width_mm"]
        ),
        page_height_mm=base_state.get(
            "page_height_mm", DEFAULT_PROJECT_STATE["page_height_mm"]
        ),
        page_orientation=base_state.get(
            "page_orientation", DEFAULT_PROJECT_STATE["page_orientation"]
        ),
    )
    adj_map = normalizar_mapa_ajustes_paginas(base_state.get("page_adjustments"))

    sizes: dict[int, tuple[int, int]] = {}
    for p_meta in doc_info["pages"]:
        p_idx = int(p_meta["page"])
        if target_mm is not None:
            tw_px = mm_to_px(target_mm[0], DOCUMENT_EXPORT_DPI)
            th_px = mm_to_px(target_mm[1], DOCUMENT_EXPORT_DPI)
            sizes[p_idx] = (tw_px, th_px)
            continue

        raw_adj = adj_map.get(str(p_idx))
        adj = normalizar_ajuste_pagina(raw_adj) if raw_adj else None
        bw = float(p_meta["width_px_300"])
        bh = float(p_meta["height_px_300"])
        if adj and int(adj["rotation_deg"]) in (90, 270):
            bw, bh = bh, bw
        if adj:
            fw = max(1e-4, 1.0 - float(adj["crop_left"]) - float(adj["crop_right"]))
            fh = max(1e-4, 1.0 - float(adj["crop_top"]) - float(adj["crop_bottom"]))
            bw *= fw
            bh *= fh
        sizes[p_idx] = (max(1, int(round(bw))), max(1, int(round(bh))))
    return sizes


def apply_answers_to_project(
    pdf_path: str | Path,
    regions: list[dict[str, Any]] | dict[str, Any],
    answers: dict[str, Any] | str | Path,
    profile_name: str | Path,
    output_hwpy: str | Path,
    *,
    auto_fit: bool = True,
    base_state: dict[str, Any] | None = None,
    base_dir: str | Path | None = None,
    embed_pdf: bool = False,
    cor_hex: str | None = None,
    espacamento: float | None = None,
    ritmo_humano: bool = False,
    micro_variacao: float | None = None,
    usar_latex: bool | None = None,
    centralizar_equacoes: bool | None = None,
    seed: int | None = None,
    min_scale: float = 0.15,
    max_scale: float = 2.0,
) -> dict[str, Any]:
    """Injeta respostas JSON nas regioes, executa auto-fit em lote e salva projeto .hwpy."""
    safe_pdf = reject_unc_path(pdf_path, "Caminho de PDF")
    resolved_pdf = Path(safe_pdf).resolve()
    doc_info = inspecionar_documento_paginas(resolved_pdf)

    profile_dir, profile_id = resolve_profile_dir(profile_name, base_dir=base_dir)
    answers_map = _carregar_respostas(answers)

    if isinstance(regions, dict):
        raw_regions = list(regions.get("regions") or [])
    else:
        raw_regions = list(regions or [])

    state: dict[str, Any] = dict(DEFAULT_PROJECT_STATE)
    if base_state:
        state.update(base_state)

    eff_cor = str(cor_hex if cor_hex is not None else state["cor_padrao"])
    eff_esp = float(espacamento if espacamento is not None else state["espacamento"])
    eff_micro = float(
        micro_variacao if micro_variacao is not None else state["micro_variacao"]
    )
    eff_latex = bool(usar_latex if usar_latex is not None else state["latex"])
    eff_cent = bool(
        centralizar_equacoes
        if centralizar_equacoes is not None
        else state["centralizar_equacoes"]
    )
    eff_seed = seed if seed is not None else state.get("seed")

    updated_regions: list[dict[str, Any]] = []
    filled_count = 0
    for idx, raw_reg in enumerate(raw_regions, start=1):
        reg = normalizar_regiao(raw_reg, fallback_id=f"Q{idx}")
        reg_id = reg["id"]
        if reg_id in answers_map:
            reg["text"] = answers_map[reg_id]
        if reg["text"].strip():
            filled_count += 1
        updated_regions.append(reg)

    scales: dict[str, float] = {}
    overflow_ids: list[str] = []
    if auto_fit and filled_count > 0:
        page_sizes_300 = _calcular_tamanhos_paginas_300(doc_info, state)
        scales, overflow_ids = calcular_escalas_auto_ajuste_lote(
            updated_regions,
            page_sizes_300,
            profile_dir,
            cor_hex=eff_cor,
            espacamento=eff_esp,
            ritmo_humano=ritmo_humano,
            micro_variacao=eff_micro,
            usar_latex=eff_latex,
            centralizar_equacoes=eff_cent,
            seed=eff_seed,
            min_scale=min_scale,
            max_scale=max_scale,
        )
        for reg in updated_regions:
            if reg["id"] in scales:
                reg["escala"] = scales[reg["id"]]

    pdf_doc_entry: dict[str, Any] = {
        "name": str(doc_info["name"]),
        "path": str(resolved_pdf),
        "is_pdf": bool(doc_info["is_pdf"]),
        "page_count": int(doc_info["page_count"]),
    }
    if embed_pdf and resolved_pdf.stat().st_size <= PDF_DOCUMENT_EMBED_MAX_BYTES:
        pdf_doc_entry["data_b64"] = base64.b64encode(resolved_pdf.read_bytes()).decode(
            "ascii"
        )

    state.update(
        {
            "mode": "pdf_regions",
            "profile": profile_id,
            "cor_padrao": eff_cor,
            "espacamento": eff_esp,
            "micro_variacao": eff_micro,
            "latex": eff_latex,
            "centralizar_equacoes": eff_cent,
            "seed": eff_seed,
            "pdf_document": pdf_doc_entry,
            "regions": updated_regions,
        }
    )

    saved_hwpy = save_project(output_hwpy, state)
    return {
        "output_hwpy": str(saved_hwpy),
        "pdf_path": str(resolved_pdf),
        "profile": profile_id,
        "profile_dir": str(profile_dir),
        "filled_count": filled_count,
        "total_regions": len(updated_regions),
        "overflow_ids": overflow_ids,
        "scales": scales,
    }
