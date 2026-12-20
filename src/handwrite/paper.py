"""Constantes de pagina A4, criacao de papel pautado e deteccao de fundo personalizado."""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from handwrite.profiles import reject_unc_path

PAGE_W_PX = 2480
PAGE_H_PX = 3508
MARGIN_LEFT_PX = 295
MARGIN_RIGHT_PX = 236
MARGIN_TOP_PX = 295
MARGIN_BOTTOM_PX = 260
ESCALA_PAUTA_REF = 0.68

DOCUMENT_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB
DOCUMENT_IMAGE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
)
DOCUMENT_ALLOWED_EXTS: frozenset[str] = DOCUMENT_IMAGE_EXTS | frozenset({".pdf"})
DOCUMENT_MAX_PAGES = 200
DOCUMENT_DEFAULT_PREVIEW_DPI = 120
DOCUMENT_EXPORT_DPI = 300
DOCUMENT_MAX_RASTER_DIM = 12000
DOCUMENT_MAX_PIXELS = 100_000_000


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
    is_pdf, caminho_path, _, _ = _validar_documento_origem(caminho)
    assert caminho_path is not None

    if is_pdf:
        fundo_rgb, _, _ = rasterizar_pagina_documento(
            caminho_path,
            page_index=0,
            dpi=DOCUMENT_EXPORT_DPI,
        )
    else:
        fundo_rgb = _abrir_imagem_rgb_plana(caminho_path)

    if fundo_rgb.size != (can_w, can_h):
        orig_w, orig_h = fundo_rgb.size
        scale = min(can_w / float(max(1, orig_w)), can_h / float(max(1, orig_h)))
        eff_w = max(1, int(round(orig_w * scale)))
        eff_h = max(1, int(round(orig_h * scale)))
        resized = fundo_rgb.resize((eff_w, eff_h), resample=Image.Resampling.LANCZOS)
        fundo_rgb.close()
        fundo_rgb = resized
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


def _validar_documento_origem(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> tuple[bool, Path | None, bytes | None, str]:
    """Valida documento PDF ou imagem (caminho ou bytes) e retorna (is_pdf, path, raw_bytes, safe_name)."""
    if isinstance(origem, (bytes, bytearray)):
        raw = bytes(origem)
        if len(raw) == 0:
            raise ValueError("Documento vazio nao pode ser carregado.")
        if len(raw) > int(max_bytes):
            max_mb = max(1, int(max_bytes) // (1024 * 1024))
            raise ValueError(f"Documento excede o limite de {max_mb} MB.")

        if filename is not None and str(filename).strip():
            safe_name = Path(str(filename).replace("\\", "/")).name.strip()
            if not safe_name or safe_name in (".", ".."):
                raise ValueError("Nome de documento invalido.")
            ext = Path(safe_name).suffix.lower()
            if ext not in DOCUMENT_ALLOWED_EXTS:
                raise ValueError(
                    f"Extensao de documento nao suportada ({ext or 'sem extensao'}): {safe_name}"
                )
            is_pdf = ext == ".pdf"
        else:
            is_pdf = raw.startswith(b"%PDF")
            safe_name = "documento.pdf" if is_pdf else "documento.png"
        return is_pdf, None, raw, safe_name

    if isinstance(origem, (str, Path)):
        raw_str = reject_unc_path(origem, "Caminho de documento")
        if not raw_str:
            raise ValueError("Caminho de documento vazio.")
        caminho = Path(raw_str)
        if not caminho.is_file():
            raise FileNotFoundError(f"Arquivo de documento nao encontrado: {caminho}")
        ext = caminho.suffix.lower()
        if ext not in DOCUMENT_ALLOWED_EXTS:
            raise ValueError(
                f"Extensao de documento nao suportada ({ext or 'sem extensao'}): {caminho.name}"
            )
        size = caminho.stat().st_size
        if size <= 0:
            raise ValueError(f"Documento vazio nao pode ser carregado: {caminho.name}")
        if size > int(max_bytes):
            max_mb = max(1, int(max_bytes) // (1024 * 1024))
            raise ValueError(f"Documento excede o limite de {max_mb} MB: {caminho.name}")
        safe_name = caminho.name
        return ext == ".pdf", caminho, None, safe_name

    raise ValueError("Origem de documento invalida: informe caminho (str/Path) ou bytes.")


def _abrir_imagem_rgb_plana(src: Path | bytes) -> Image.Image:
    """Abre imagem via Pillow aplicando EXIF e achatando alfa sobre branco."""
    import io

    fp: Any = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    try:
        with Image.open(fp) as im:
            w0, h0 = im.size
            if w0 <= 0 or h0 <= 0:
                raise ValueError("Imagem com dimensoes invalidas.")
            if w0 * h0 > DOCUMENT_MAX_PIXELS:
                raise ValueError("Imagem excede o limite maximo de pixels permitido.")
            transposed = ImageOps.exif_transpose(im)
            try:
                if transposed.mode in ("RGBA", "LA") or (
                    transposed.mode == "P" and "transparency" in transposed.info
                ):
                    rgba = transposed.convert("RGBA")
                    try:
                        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                        try:
                            flat = Image.alpha_composite(bg, rgba).convert("RGB")
                        finally:
                            bg.close()
                    finally:
                        rgba.close()
                else:
                    flat = transposed.convert("RGB")
                flat.load()
                return flat
            finally:
                if transposed is not im:
                    transposed.close()
    except Image.DecompressionBombError as exc:
        raise ValueError("Imagem excede o limite maximo de pixels permitido.") from exc


def _limitar_dimensao_canonica(w: int, h: int) -> tuple[int, int]:
    """Limita dimensao canonica a DOCUMENT_MAX_RASTER_DIM preservando proporcao."""
    max_dim = max(w, h)
    if max_dim <= DOCUMENT_MAX_RASTER_DIM:
        return max(1, int(w)), max(1, int(h))
    scale = DOCUMENT_MAX_RASTER_DIM / float(max_dim)
    return max(1, int(round(w * scale))), max(1, int(round(h * scale)))


def calcular_escala_raster_pdf(w_pt: float, h_pt: float, target_dpi: int) -> float:
    """Calcula escala de rasterizacao respeitando DOCUMENT_MAX_RASTER_DIM e DOCUMENT_MAX_PIXELS."""
    w_safe = max(1.0, float(w_pt))
    h_safe = max(1.0, float(h_pt))
    max_pt = max(w_safe, h_safe)
    scale = min(
        float(target_dpi) / 72.0,
        DOCUMENT_MAX_RASTER_DIM / max_pt,
        math.sqrt(DOCUMENT_MAX_PIXELS / (w_safe * h_safe)),
    )
    while scale > 1e-6 and (
        math.ceil(w_safe * scale) > DOCUMENT_MAX_RASTER_DIM
        or math.ceil(h_safe * scale) > DOCUMENT_MAX_RASTER_DIM
        or math.ceil(w_safe * scale) * math.ceil(h_safe * scale) > DOCUMENT_MAX_PIXELS
    ):
        scale *= 0.999
    return max(1e-6, scale)


def _inspecionar_pdf_doc(doc: Any, safe_name: str) -> dict[str, Any]:
    """Extrai metadados de paginas de um documento PyMuPDF ja aberto."""
    if getattr(doc, "needs_pass", False):
        raise ValueError(
            f"O arquivo PDF '{safe_name}' esta protegido por senha e nao pode ser aberto."
        )
    page_count = len(doc)
    if page_count == 0:
        raise ValueError(f"O arquivo PDF '{safe_name}' nao possui paginas.")
    if page_count > DOCUMENT_MAX_PAGES:
        raise ValueError(
            f"O arquivo PDF excede o limite de {DOCUMENT_MAX_PAGES} paginas ({page_count})."
        )
    pages: list[dict[str, Any]] = []
    for idx in range(page_count):
        rect = doc[idx].rect
        w_pt = max(1.0, float(rect.width))
        h_pt = max(1.0, float(rect.height))
        w_300, h_300 = _limitar_dimensao_canonica(
            max(1, int(round(w_pt * DOCUMENT_EXPORT_DPI / 72.0))),
            max(1, int(round(h_pt * DOCUMENT_EXPORT_DPI / 72.0))),
        )
        pages.append(
            {
                "page": idx,
                "width_pt": w_pt,
                "height_pt": h_pt,
                "width_px_300": w_300,
                "height_px_300": h_300,
            }
        )
    return {
        "is_pdf": True,
        "name": safe_name,
        "page_count": len(pages),
        "pages": pages,
    }


def _rasterizar_pagina_pdf_doc(
    doc: Any,
    page_index: int,
    target_dpi: int,
    safe_name: str,
) -> tuple[Image.Image, float, float]:
    """Rasteriza uma pagina de um documento PyMuPDF ja aberto em RGB."""
    import pymupdf

    if getattr(doc, "needs_pass", False):
        raise ValueError(
            f"O arquivo PDF '{safe_name}' esta protegido por senha e nao pode ser aberto."
        )
    page_count = len(doc)
    if page_count == 0:
        raise ValueError(f"O arquivo PDF '{safe_name}' nao possui paginas.")
    if page_count > DOCUMENT_MAX_PAGES:
        raise ValueError(
            f"O arquivo PDF excede o limite de {DOCUMENT_MAX_PAGES} paginas ({page_count})."
        )
    if page_index >= page_count:
        raise IndexError(
            f"Pagina {page_index} fora do intervalo (total: {page_count})."
        )
    page = doc[page_index]
    rect = page.rect
    w_pt = max(1.0, float(rect.width))
    h_pt = max(1.0, float(rect.height))
    scale = calcular_escala_raster_pdf(w_pt, h_pt, target_dpi)
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    if (
        pix.width * pix.height > DOCUMENT_MAX_PIXELS
        or max(pix.width, pix.height) > DOCUMENT_MAX_RASTER_DIM
    ):
        raise ValueError("Pagina PDF excede os limites maximos de rasterizacao.")
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    img.load()
    return img, w_pt, h_pt


def _validar_params_raster(page_index: int, dpi: int) -> tuple[int, int]:
    if isinstance(page_index, bool) or int(page_index) < 0:
        raise ValueError("page_index deve ser um inteiro >= 0.")
    if isinstance(dpi, bool) or not (36 <= int(dpi) <= 600):
        raise ValueError("dpi deve estar entre 36 e 600.")
    return int(page_index), int(dpi)


@contextlib.contextmanager
def abrir_documento_raster(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> Iterator[tuple[dict[str, Any], Callable[[int, int], tuple[Image.Image, float, float]]]]:
    """Abre um PDF ou imagem uma unica vez e fornece (doc_info, rasterizar_fn(page_index, dpi))."""
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )

    if is_pdf:
        import pymupdf

        open_kwargs: dict[str, Any] = (
            {"filename": str(caminho)}
            if caminho is not None
            else {"stream": raw_bytes, "filetype": "pdf"}
        )
        try:
            doc_ctx = pymupdf.open(**open_kwargs)
        except Exception as exc:
            raise ValueError(f"Arquivo PDF invalido: {exc}") from exc

        with doc_ctx as doc:
            doc_info = _inspecionar_pdf_doc(doc, safe_name)

            def _raster_pdf(page_index: int, target_dpi: int) -> tuple[Image.Image, float, float]:
                p_idx, dpi_eff = _validar_params_raster(page_index, target_dpi)
                return _rasterizar_pagina_pdf_doc(doc, p_idx, dpi_eff, safe_name)

            yield doc_info, _raster_pdf
        return

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    try:
        base_img = _abrir_imagem_rgb_plana(src_img)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Arquivo de imagem invalido: {exc}") from exc

    try:
        orig_w, orig_h = base_img.size
        w_300, h_300 = _limitar_dimensao_canonica(orig_w, orig_h)
        w_pt = float(w_300 * 72.0 / float(DOCUMENT_EXPORT_DPI))
        h_pt = float(h_300 * 72.0 / float(DOCUMENT_EXPORT_DPI))
        doc_info = {
            "is_pdf": False,
            "name": safe_name,
            "page_count": 1,
            "pages": [
                {
                    "page": 0,
                    "width_pt": w_pt,
                    "height_pt": h_pt,
                    "width_px_300": w_300,
                    "height_px_300": h_300,
                }
            ],
        }

        def _raster_img(page_index: int, target_dpi: int) -> tuple[Image.Image, float, float]:
            p_idx, dpi_eff = _validar_params_raster(page_index, target_dpi)
            if p_idx != 0:
                raise IndexError(f"Imagem unica nao possui pagina {p_idx}.")
            if dpi_eff == DOCUMENT_EXPORT_DPI:
                target_w, target_h = w_300, h_300
            else:
                scale = dpi_eff / float(DOCUMENT_EXPORT_DPI)
                target_w = max(1, int(round(w_300 * scale)))
                target_h = max(1, int(round(h_300 * scale)))
                target_w, target_h = _limitar_dimensao_canonica(target_w, target_h)
            if base_img.size != (target_w, target_h):
                out_img = base_img.resize(
                    (target_w, target_h), resample=Image.Resampling.LANCZOS
                )
            else:
                out_img = base_img.copy()
                out_img.load()
            return out_img, w_pt, h_pt

        yield doc_info, _raster_img
    finally:
        base_img.close()


def inspecionar_documento_paginas(
    origem: str | Path | bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> dict[str, Any]:
    """Retorna metadados de paginas e dimensoes reais de um PDF multipagina ou imagem."""
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )

    if is_pdf:
        import pymupdf

        open_kwargs: dict[str, Any] = (
            {"filename": str(caminho)}
            if caminho is not None
            else {"stream": raw_bytes, "filetype": "pdf"}
        )
        try:
            doc_ctx = pymupdf.open(**open_kwargs)
        except Exception as exc:
            raise ValueError(f"Arquivo PDF invalido: {exc}") from exc

        with doc_ctx as doc:
            return _inspecionar_pdf_doc(doc, safe_name)

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    try:
        img = _abrir_imagem_rgb_plana(src_img)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Arquivo de imagem invalido: {exc}") from exc

    try:
        w_300, h_300 = _limitar_dimensao_canonica(img.width, img.height)
    finally:
        img.close()

    w_pt = w_300 * 72.0 / float(DOCUMENT_EXPORT_DPI)
    h_pt = h_300 * 72.0 / float(DOCUMENT_EXPORT_DPI)
    return {
        "is_pdf": False,
        "name": safe_name,
        "page_count": 1,
        "pages": [
            {
                "page": 0,
                "width_pt": float(w_pt),
                "height_pt": float(h_pt),
                "width_px_300": w_300,
                "height_px_300": h_300,
            }
        ],
    }


def rasterizar_pagina_documento(
    origem: str | Path | bytes,
    page_index: int = 0,
    *,
    dpi: int = DOCUMENT_EXPORT_DPI,
    filename: str | None = None,
    max_bytes: int = DOCUMENT_MAX_BYTES,
) -> tuple[Image.Image, float, float]:
    """Rasteriza uma pagina especifica de PDF ou imagem unica em RGB na resolucao desejada."""
    p_idx, target_dpi = _validar_params_raster(page_index, dpi)
    is_pdf, caminho, raw_bytes, safe_name = _validar_documento_origem(
        origem, filename=filename, max_bytes=max_bytes
    )

    if is_pdf:
        import pymupdf

        open_kwargs: dict[str, Any] = (
            {"filename": str(caminho)}
            if caminho is not None
            else {"stream": raw_bytes, "filetype": "pdf"}
        )
        try:
            doc_ctx = pymupdf.open(**open_kwargs)
        except Exception as exc:
            raise ValueError(f"Arquivo PDF invalido: {exc}") from exc

        with doc_ctx as doc:
            return _rasterizar_pagina_pdf_doc(doc, p_idx, target_dpi, safe_name)

    if p_idx != 0:
        raise IndexError(f"Imagem unica nao possui pagina {p_idx}.")

    src_img: Path | bytes = caminho if caminho is not None else (raw_bytes or b"")
    img = _abrir_imagem_rgb_plana(src_img)
    orig_w, orig_h = img.size
    w_300, h_300 = _limitar_dimensao_canonica(orig_w, orig_h)
    w_pt = w_300 * 72.0 / float(DOCUMENT_EXPORT_DPI)
    h_pt = h_300 * 72.0 / float(DOCUMENT_EXPORT_DPI)

    if target_dpi == DOCUMENT_EXPORT_DPI:
        target_w, target_h = w_300, h_300
    else:
        scale = target_dpi / float(DOCUMENT_EXPORT_DPI)
        target_w = max(1, int(round(w_300 * scale)))
        target_h = max(1, int(round(h_300 * scale)))
        target_w, target_h = _limitar_dimensao_canonica(target_w, target_h)

    if img.size != (target_w, target_h):
        resized = img.resize((target_w, target_h), resample=Image.Resampling.LANCZOS)
        img.close()
        img = resized
    return img, float(w_pt), float(h_pt)


def detectar_pautas_regiao(
    recorte_rgb: Image.Image,
    *,
    line_height_fallback: float,
    dpi: int = DOCUMENT_EXPORT_DPI,
) -> list[float]:
    """Detecta linhas horizontais impressas dentro de um recorte de regiao.

    Retorna lista ordenada de coordenadas Y (em pixels locais do recorte)
    ou [] quando a regiao for em branco/nao pautada.
    """
    dpi_scale = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)
    min_rw = max(12, int(round(30.0 * dpi_scale)))
    min_rh = max(10, int(round(24.0 * dpi_scale)))
    rw, rh = recorte_rgb.size
    if rw < min_rw or rh < min_rh:
        return []

    lh_fb = max(12.0 * dpi_scale, float(line_height_fallback))
    if recorte_rgb.mode == "RGB":
        arr_rgb = np.asarray(recorte_rgb, dtype=np.uint8)
    else:
        rgb_conv = recorte_rgb.convert("RGB")
        try:
            arr_rgb = np.array(rgb_conv, dtype=np.uint8, copy=True)
        finally:
            rgb_conv.close()
    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)

    blur_min = max(5, int(round(9.0 * dpi_scale)) | 1)
    blur_max = max(blur_min, int(round(31.0 * dpi_scale)) | 1)
    k_blur_h = max(blur_min, min(blur_max, (rh // 3) | 1)) | 1
    bg = cv2.GaussianBlur(gray, (1, k_blur_h), 0)
    diff = np.clip(bg.astype(np.float32) - gray.astype(np.float32), 0.0, 255.0)

    cx0 = int(round(rw * 0.08))
    cx1 = max(cx0 + 1, int(round(rw * 0.92)))
    diff_central = diff[:, cx0:cx1]
    p75 = float(np.percentile(diff_central, 75))
    thr_px = max(6.0, p75 * 3.0 + 3.0)

    mask_full = (diff >= thr_px).astype(np.uint8)
    k_close_w = max(3, int(round(7.0 * dpi_scale)) | 1)
    k_open_min = max(6, int(round(15.0 * dpi_scale)))
    k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (k_close_w, 1))
    k_open = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(k_open_min, int(round(rw * 0.18))), 1)
    )
    horiz_lines = cv2.morphologyEx(
        cv2.morphologyEx(mask_full, cv2.MORPH_CLOSE, k_close),
        cv2.MORPH_OPEN,
        k_open,
    )

    central_w = max(1.0, float(cx1 - cx0))
    row_cov = horiz_lines[:, cx0:cx1].sum(axis=1) / central_w
    ys = np.where(row_cov >= 0.55)[0]
    if len(ys) == 0:
        return []

    max_band_h = max(max(5, int(round(12.0 * dpi_scale))), int(round(rh * 0.08)))
    y_min_valid = max(6.0 * dpi_scale, lh_fb * 0.20)
    y_max_valid = float(rh) - max(1.0, 2.0 * dpi_scale)

    raw_centroids: list[float] = []
    split_gap = max(1, int(round(3.0 * dpi_scale)))
    splits = np.where(np.diff(ys) > split_gap)[0] + 1
    for grupo in np.split(ys, splits):
        if int(grupo[-1] - grupo[0] + 1) > max_band_h:
            continue
        y_idx = grupo.astype(np.float32)
        pesos = diff_central[grupo, :].mean(axis=1)
        soma_p = float(pesos.sum())
        cy = float((y_idx * pesos).sum() / soma_p) if soma_p > 0 else float(y_idx.mean())
        if y_min_valid <= cy <= y_max_valid:
            raw_centroids.append(cy)

    if not raw_centroids:
        return []
    if len(raw_centroids) == 1:
        return raw_centroids

    min_step = max(12.0 * dpi_scale, lh_fb * 0.35)
    if len(raw_centroids) == 2:
        gap = raw_centroids[1] - raw_centroids[0]
        if min_step <= gap <= lh_fb * 3.5:
            return raw_centroids
        return []

    diffs = np.diff(raw_centroids)
    step_med = float(np.median(diffs))
    if step_med < min_step:
        return []

    runs: list[list[float]] = [[raw_centroids[0]]]
    for y_cur in raw_centroids[1:]:
        if abs((y_cur - runs[-1][-1]) - step_med) <= 0.30 * step_med:
            runs[-1].append(y_cur)
        else:
            runs.append([y_cur])

    best_lines: list[float] = []
    for run in runs:
        if len(run) >= 2:
            best_lines.extend(run)
    return best_lines
