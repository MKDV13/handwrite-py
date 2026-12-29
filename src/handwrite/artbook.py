"""Ferramentas de artbook/quadrinhos: imposicao de livreto e ajustes nao-destrutivos por pagina."""

from __future__ import annotations

import math
from contextlib import suppress
from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image
from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.pdfgen import canvas

from handwrite.paper import mm_to_pt
from handwrite.profiles import reject_unc_path

BOOKLET_DIRECTIONS: tuple[str, ...] = ("ltr", "rtl")
BOOKLET_BLANK_POSITIONS: tuple[str, ...] = ("before_back_cover", "end")
BOOKLET_SHEET_PRESETS: dict[str, tuple[float, float] | None] = {
    "auto": None,
    "a4_landscape": (297.0, 210.0),
    "a3_landscape": (420.0, 297.0),
    "letter_landscape": (279.4, 215.9),
}
PAGE_ROTATIONS: tuple[int, ...] = (0, 90, 180, 270)
PAGE_FIT_MODES_LOCAL: tuple[str, ...] = ("contain", "cover", "stretch")

DEFAULT_PAGE_ADJUSTMENT: dict[str, Any] = {
    "rotation_deg": 0,
    "fit_mode": None,
    "crop_top": 0.0,
    "crop_bottom": 0.0,
    "crop_left": 0.0,
    "crop_right": 0.0,
    "white_point": 255,
    "black_point": 0,
    "grayscale": False,
    "despeckle": False,
}

DEFAULT_BOOKLET_CONFIG: dict[str, Any] = {
    "booklet_mode": False,
    "booklet_direction": "ltr",
    "booklet_sheet": "auto",
    "booklet_blank_position": "before_back_cover",
    "booklet_fold_guide": True,
}


def _parse_float_clamped(
    value: Any,
    field_name: str,
    min_val: float,
    max_val: float,
    default: float = 0.0,
) -> float:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field_name}' invalido.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Campo '{field_name}' deve ser numerico.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field_name}' deve ser finito.")
    return max(min_val, min(max_val, num))


def _parse_int_clamped(
    value: Any,
    field_name: str,
    min_val: int,
    max_val: int,
    default: int,
) -> int:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field_name}' invalido.")
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Campo '{field_name}' deve ser inteiro.") from exc
    return max(min_val, min(max_val, num))


def normalizar_config_booklet(
    *,
    booklet_mode: Any = False,
    booklet_direction: Any = "ltr",
    booklet_sheet: Any = "auto",
    booklet_blank_position: Any = "before_back_cover",
    booklet_fold_guide: Any = True,
) -> dict[str, Any]:
    """Valida e normaliza opcoes de imposicao em livreto (booklet)."""
    direction = (
        str(booklet_direction).strip().lower()
        if booklet_direction is not None and str(booklet_direction).strip()
        else "ltr"
    )
    if direction not in BOOKLET_DIRECTIONS:
        raise ValueError(
            f"Direcao de livreto invalida: {booklet_direction!r}. "
            f"Use: {', '.join(BOOKLET_DIRECTIONS)}."
        )

    sheet = (
        str(booklet_sheet).strip().lower()
        if booklet_sheet is not None and str(booklet_sheet).strip()
        else "auto"
    )
    if sheet not in BOOKLET_SHEET_PRESETS:
        raise ValueError(
            f"Formato de folha de livreto invalido: {booklet_sheet!r}. "
            f"Use: {', '.join(BOOKLET_SHEET_PRESETS)}."
        )

    blank_pos = (
        str(booklet_blank_position).strip().lower()
        if booklet_blank_position is not None and str(booklet_blank_position).strip()
        else "before_back_cover"
    )
    if blank_pos not in BOOKLET_BLANK_POSITIONS:
        raise ValueError(
            f"Posicao de paginas em branco invalida: {booklet_blank_position!r}. "
            f"Use: {', '.join(BOOKLET_BLANK_POSITIONS)}."
        )

    return {
        "booklet_mode": bool(booklet_mode),
        "booklet_direction": direction,
        "booklet_sheet": sheet,
        "booklet_blank_position": blank_pos,
        "booklet_fold_guide": bool(
            True if booklet_fold_guide is None else booklet_fold_guide
        ),
    }


def normalizar_ajuste_pagina(raw: Any) -> dict[str, Any]:
    """Valida e normaliza ajustes nao-destrutivos de uma pagina."""
    if raw is None:
        return dict(DEFAULT_PAGE_ADJUSTMENT)
    if not isinstance(raw, dict):
        raise ValueError("Ajuste de pagina deve ser um dicionario.")

    rot_raw = raw.get("rotation_deg", 0)
    if isinstance(rot_raw, bool):
        raise ValueError("Campo 'rotation_deg' invalido.")
    try:
        rot_int = int(round(float(rot_raw))) % 360
    except (TypeError, ValueError) as exc:
        raise ValueError("Campo 'rotation_deg' deve ser 0, 90, 180 ou 270.") from exc
    if rot_int not in PAGE_ROTATIONS:
        raise ValueError(
            f"Rotacao de pagina invalida: {rot_raw!r}. Use 0, 90, 180 ou 270."
        )

    fit_raw = raw.get("fit_mode")
    fit_mode: str | None
    if fit_raw is None or str(fit_raw).strip() == "":
        fit_mode = None
    else:
        fit_cand = str(fit_raw).strip().lower()
        if fit_cand not in PAGE_FIT_MODES_LOCAL:
            raise ValueError(
                f"fit_mode de pagina invalido: {fit_raw!r}. "
                f"Use: {', '.join(PAGE_FIT_MODES_LOCAL)}."
            )
        fit_mode = fit_cand

    crop_top = _parse_float_clamped(raw.get("crop_top"), "crop_top", 0.0, 0.45, 0.0)
    crop_bottom = _parse_float_clamped(
        raw.get("crop_bottom"), "crop_bottom", 0.0, 0.45, 0.0
    )
    crop_left = _parse_float_clamped(raw.get("crop_left"), "crop_left", 0.0, 0.45, 0.0)
    crop_right = _parse_float_clamped(
        raw.get("crop_right"), "crop_right", 0.0, 0.45, 0.0
    )

    if crop_top + crop_bottom >= 0.9:
        scale_v = 0.89 / (crop_top + crop_bottom)
        crop_top *= scale_v
        crop_bottom *= scale_v
    if crop_left + crop_right >= 0.9:
        scale_h = 0.89 / (crop_left + crop_right)
        crop_left *= scale_h
        crop_right *= scale_h

    white_point = _parse_int_clamped(
        raw.get("white_point"), "white_point", 180, 255, 255
    )
    black_point = _parse_int_clamped(raw.get("black_point"), "black_point", 0, 120, 0)
    if black_point >= white_point - 20:
        black_point = max(0, white_point - 21)

    return {
        "rotation_deg": rot_int,
        "fit_mode": fit_mode,
        "crop_top": round(crop_top, 4),
        "crop_bottom": round(crop_bottom, 4),
        "crop_left": round(crop_left, 4),
        "crop_right": round(crop_right, 4),
        "white_point": white_point,
        "black_point": black_point,
        "grayscale": bool(raw.get("grayscale", False)),
        "despeckle": bool(raw.get("despeckle", False)),
    }


def ajuste_requer_raster_pixels(adj: dict[str, Any] | None) -> bool:
    """Retorna True se o ajuste exige alteracao de pixels (nao pode ser apenas vetorial)."""
    if not adj:
        return False
    return bool(
        int(adj.get("white_point", 255)) < 255
        or int(adj.get("black_point", 0)) > 0
        or bool(adj.get("grayscale", False))
        or bool(adj.get("despeckle", False))
    )


def ajuste_ativo(adj: dict[str, Any] | None) -> bool:
    """Retorna True se qualquer campo do ajuste difere do padrao."""
    if not adj:
        return False
    norm = normalizar_ajuste_pagina(adj)
    return norm != DEFAULT_PAGE_ADJUSTMENT


def normalizar_mapa_ajustes_paginas(raw: Any) -> dict[str, dict[str, Any]]:
    """Normaliza mapa {'0': {...}, ...} omitindo entradas iguais ao padrao."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("'page_adjustments' deve ser um objeto JSON.")
    out: dict[str, dict[str, Any]] = {}
    for key, val in raw.items():
        if isinstance(key, bool):
            raise ValueError(f"Indice de pagina invalido em page_adjustments: {key!r}")
        try:
            idx = int(str(key).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Indice de pagina invalido em page_adjustments: {key!r}"
            ) from exc
        if idx < 0:
            raise ValueError(
                f"Indice de pagina em page_adjustments deve ser >= 0: {idx}"
            )
        norm = normalizar_ajuste_pagina(val)
        if norm != DEFAULT_PAGE_ADJUSTMENT:
            out[str(idx)] = norm
    return out


def mapear_crop_visual_para_origem(
    crop_left: float,
    crop_top: float,
    crop_right: float,
    crop_bottom: float,
    rotation_deg: int,
) -> tuple[float, float, float, float]:
    """Converte crop visual (apos rotacao CW) para frações (left, top, right, bottom) na origem."""
    rot = int(rotation_deg) % 360
    cl = float(crop_left)
    ct = float(crop_top)
    cr = float(crop_right)
    cb = float(crop_bottom)
    if rot == 90:
        return (ct, cr, cb, cl)
    if rot == 180:
        return (cr, cb, cl, ct)
    if rot == 270:
        return (cb, cl, ct, cr)
    return (cl, ct, cr, cb)


def aplicar_ajustes_imagem_pagina(
    img_rgb: Image.Image,
    adj: dict[str, Any] | None,
    *,
    aplicar_geometria: bool = True,
) -> Image.Image:
    """Aplica rotacao CW, recorte de bordas e limpeza de scan de forma nao-destrutiva."""
    norm = normalizar_ajuste_pagina(adj) if adj else dict(DEFAULT_PAGE_ADJUSTMENT)
    cur = img_rgb if img_rgb.mode == "RGB" else img_rgb.convert("RGB")
    owns_cur = cur is not img_rgb

    if aplicar_geometria:
        rot = norm["rotation_deg"]
        if rot == 90:
            rotated = cur.transpose(Image.Transpose.ROTATE_270)
            if owns_cur:
                cur.close()
            cur = rotated
            owns_cur = True
        elif rot == 180:
            rotated = cur.transpose(Image.Transpose.ROTATE_180)
            if owns_cur:
                cur.close()
            cur = rotated
            owns_cur = True
        elif rot == 270:
            rotated = cur.transpose(Image.Transpose.ROTATE_90)
            if owns_cur:
                cur.close()
            cur = rotated
            owns_cur = True

        cl = norm["crop_left"]
        ct = norm["crop_top"]
        cr = norm["crop_right"]
        cb = norm["crop_bottom"]
        if cl > 0.0 or ct > 0.0 or cr > 0.0 or cb > 0.0:
            w, h = cur.size
            x0 = max(0, min(w - 1, int(round(w * cl))))
            y0 = max(0, min(h - 1, int(round(h * ct))))
            x1 = max(x0 + 1, min(w, int(round(w * (1.0 - cr)))))
            y1 = max(y0 + 1, min(h, int(round(h * (1.0 - cb)))))
            cropped = cur.crop((x0, y0, x1, y1))
            cropped.load()
            if owns_cur:
                cur.close()
            cur = cropped
            owns_cur = True

    if not ajuste_requer_raster_pixels(norm):
        if owns_cur:
            return cur
        copy_img = cur.copy()
        copy_img.load()
        return copy_img

    arr = np.array(cur, dtype=np.uint8, copy=True)
    if owns_cur:
        cur.close()

    if norm["grayscale"]:
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        arr = np.stack([gray, gray, gray], axis=-1)

    if norm["despeckle"]:
        med = cv2.medianBlur(arr, 3)
        light_mask = med >= 205
        diff_mask = (med.astype(np.int16) - arr.astype(np.int16)) > 18
        replace_mask = light_mask & diff_mask
        arr = np.where(replace_mask, med, arr)

    wp = int(norm["white_point"])
    bp = int(norm["black_point"])
    if wp < 255 or bp > 0:
        span = float(max(1, wp - bp))
        lut_x = np.arange(256, dtype=np.float32)
        lut = np.clip((lut_x - float(bp)) * (255.0 / span), 0.0, 255.0)
        lut_u8 = np.rint(lut).astype(np.uint8)
        arr = cv2.LUT(arr, lut_u8)

    return Image.fromarray(arr, mode="RGB")


def calcular_ordem_livreto(
    num_pages: int,
    *,
    direction: str = "ltr",
    blank_position: str = "before_back_cover",
) -> list[tuple[int | None, int | None]]:
    """Calcula pares (esquerda, direita) de indices 0-based para impressao frente e verso em livreto."""
    n = int(num_pages)
    if n < 1:
        raise ValueError("Numero de paginas deve ser >= 1.")
    dir_eff = str(direction or "ltr").strip().lower()
    if dir_eff not in BOOKLET_DIRECTIONS:
        raise ValueError(
            f"Direcao de livreto invalida: {direction!r}. "
            f"Use: {', '.join(BOOKLET_DIRECTIONS)}."
        )
    blank_eff = str(blank_position or "before_back_cover").strip().lower()
    if blank_eff not in BOOKLET_BLANK_POSITIONS:
        raise ValueError(
            f"Posicao de paginas em branco invalida: {blank_position!r}. "
            f"Use: {', '.join(BOOKLET_BLANK_POSITIONS)}."
        )

    padded = ((n + 3) // 4) * 4
    blanks = padded - n

    if blanks == 0:
        seq: list[int | None] = list(range(n))
    elif blank_eff == "before_back_cover" and n >= 2:
        seq = list(range(n - 1)) + ([None] * blanks) + [n - 1]
    else:
        seq = list(range(n)) + ([None] * blanks)

    faces: list[tuple[int | None, int | None]] = []
    num_faces = padded // 2
    for face_idx in range(num_faces):
        if face_idx % 2 == 0:
            # Frente da folha fisica
            p_a = seq[padded - 1 - face_idx]
            p_b = seq[face_idx]
        else:
            # Verso da folha fisica
            p_a = seq[face_idx]
            p_b = seq[padded - 1 - face_idx]

        if dir_eff == "rtl":
            faces.append((p_b, p_a))
        else:
            faces.append((p_a, p_b))
    return faces


def impor_pdf_livreto(
    origem_pdf: str | Path,
    destino_pdf: str | Path,
    *,
    direction: str = "ltr",
    sheet_preset: str = "auto",
    blank_position: str = "before_back_cover",
    fold_guide: bool = True,
) -> dict[str, Any]:
    """Impõe um PDF em folhas paisagem 2-up (frente e verso) preservando vetores."""
    src_path = Path(reject_unc_path(origem_pdf, "Caminho do PDF de origem"))
    dst_path = Path(reject_unc_path(destino_pdf, "Caminho do PDF de destino"))
    if not src_path.is_file():
        raise FileNotFoundError(f"PDF de origem nao encontrado: {src_path}")

    cfg = normalizar_config_booklet(
        booklet_mode=True,
        booklet_direction=direction,
        booklet_sheet=sheet_preset,
        booklet_blank_position=blank_position,
        booklet_fold_guide=fold_guide,
    )

    try:
        src_stream = src_path.open("rb")
    except Exception as exc:
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc
    try:
        src_doc = PdfReader(src_stream)
    except Exception as exc:
        src_stream.close()
        raise ValueError(f"Arquivo PDF invalido: {exc}") from exc

    try:
        if src_doc.is_encrypted:
            raise ValueError("PDF protegido por senha nao pode ser imposto.")
        source_pages = len(src_doc.pages)
        if source_pages == 0:
            raise ValueError("PDF de origem nao possui paginas.")

        writer = PdfWriter(clone_from=src_doc)
        source_page_objects = list(writer.pages)
        faces = calcular_ordem_livreto(
            source_pages,
            direction=cfg["booklet_direction"],
            blank_position=cfg["booklet_blank_position"],
        )
        padded_total = len(faces) * 2
        blank_pages = padded_total - source_pages

        source_page_sizes: list[tuple[float, float]] = []
        for source_page in source_page_objects:
            source_page.transfer_rotation_to_content()
            cropbox = source_page.cropbox
            source_page.trimbox = cropbox
            source_page_sizes.append(
                (float(cropbox.width), float(cropbox.height))
            )
        for page_idx in reversed(range(source_pages)):
            writer.remove_page(page_idx)

        preset_dims = BOOKLET_SHEET_PRESETS[cfg["booklet_sheet"]]
        if preset_dims is not None:
            sheet_w_pt = mm_to_pt(preset_dims[0])
            sheet_h_pt = mm_to_pt(preset_dims[1])
        else:
            max_w = max(max(1.0, width) for width, _ in source_page_sizes)
            max_h = max(max(1.0, height) for _, height in source_page_sizes)
            sheet_w_pt = max_w * 2.0
            sheet_h_pt = max_h

        half_w_pt = sheet_w_pt / 2.0
        writer.add_metadata({"/Title": "handwrite-py - Livreto (Imposicao)"})

        for left_idx, right_idx in faces:
            sheet_page = writer.add_blank_page(width=sheet_w_pt, height=sheet_h_pt)
            for page_idx, target_left in (
                (left_idx, 0.0),
                (right_idx, half_w_pt),
            ):
                if page_idx is None:
                    continue
                source_page = source_page_objects[page_idx]
                cropbox = source_page.cropbox
                source_left = float(cropbox.left)
                source_bottom = float(cropbox.bottom)
                source_width, source_height = source_page_sizes[page_idx]
                target_width = half_w_pt
                scale = min(
                    target_width / source_width,
                    sheet_h_pt / source_height,
                )
                translate_x = (
                    target_left
                    + (target_width - source_width * scale) / 2.0
                    - source_left * scale
                )
                translate_y = (
                    (sheet_h_pt - source_height * scale) / 2.0
                    - source_bottom * scale
                )
                sheet_page.merge_transformed_page(
                    source_page,
                    Transformation(
                        (scale, 0.0, 0.0, scale, translate_x, translate_y)
                    ),
                    over=True,
                    expand=False,
                )

            if cfg["booklet_fold_guide"]:
                tick_len = min(10.0, sheet_h_pt * 0.03)
                overlay_buffer = BytesIO()
                overlay_canvas = canvas.Canvas(
                    overlay_buffer, pagesize=(sheet_w_pt, sheet_h_pt)
                )
                overlay_canvas.setStrokeColorRGB(0.65, 0.65, 0.65)
                overlay_canvas.setLineWidth(0.4)
                overlay_canvas.line(half_w_pt, 0.0, half_w_pt, tick_len)
                overlay_canvas.line(
                    half_w_pt,
                    sheet_h_pt - tick_len,
                    half_w_pt,
                    sheet_h_pt,
                )
                overlay_canvas.save()
                overlay_buffer.seek(0)
                sheet_page.merge_page(PdfReader(overlay_buffer).pages[0])

        dst_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dst_path.with_suffix(f"{dst_path.suffix}.tmp")
        try:
            with tmp_path.open("wb") as output_stream:
                writer.write(output_stream)
            tmp_path.replace(dst_path)
        except Exception:
            with suppress(OSError):
                tmp_path.unlink()
            raise
    finally:
        src_stream.close()

    return {
        "pdf": str(dst_path),
        "source_pages": source_pages,
        "booklet_pages": len(faces),
        "physical_sheets": len(faces) // 2,
        "blank_pages": blank_pages,
        "direction": cfg["booklet_direction"],
        "sheet_preset": cfg["booklet_sheet"],
    }
