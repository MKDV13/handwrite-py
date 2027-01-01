"""Renderizador de texto UTF-8 com glifos extraidos em paginas A4 (PNG e PDF)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib  # noqa: F401
import io  # noqa: F401
import json
import logging
import math
import random
import statistics
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2  # noqa: F401
import numpy as np
from pypdf import PdfReader, PdfWriter
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader  # noqa: F401
from reportlab.pdfgen.canvas import Canvas  # noqa: F401

from handwrite.latex import (
    AlignedToken,  # noqa: F401
    BoxedToken,  # noqa: F401
    CasesToken,  # noqa: F401
    FractionToken,  # noqa: F401
    MatrixToken,  # noqa: F401
    RenderItem,
    RenderToken,
    SqrtToken,  # noqa: F401
    TallOpToken,  # noqa: F401
    _DELIMITADOR_PARA_2L,
    _ESCALA_FRACAO,
    _ESCALA_OPERADOR_ALTO,
    _LATEX_LEVEL3_ENVS,  # noqa: F401
    _OPERADORES_ALTOS,
    _contem_elemento_alto,
    _eh_escapado_stream,  # noqa: F401
    _encontrar_fechamento_delimitador,  # noqa: F401
    _encontrar_fechamento_dolar_simples,  # noqa: F401
    _encontrar_fim_ambiente,  # noqa: F401
    _ler_colchetes_opcional,  # noqa: F401
    _ler_comando_ambiente,  # noqa: F401
    tokenizar_latex_paragrafo,  # noqa: F401
)
from handwrite.markup import (
    DEFAULT_SPAN_STYLE,  # noqa: F401
    ImageBlock,  # noqa: F401
    SpanStyle,  # noqa: F401
    StyledChar,
    apply_style_to_render_item,
    load_figure_image_from_value,
    parse_image_block_stream,  # noqa: F401
    parse_inline_spans,  # noqa: F401
    resolve_figure_in_dir,
    validate_figure_id,
)
from handwrite.paper import (
    DOCUMENT_EXPORT_DPI,
    ESCALA_PAUTA_REF,
    EXPORT_QUALITY_DPI,  # noqa: F401
    EXPORT_QUALITY_PROFILES,
    MARGIN_BOTTOM_PX,
    MARGIN_LEFT_PX,
    MARGIN_RIGHT_PX,
    MARGIN_TOP_PX,
    MM_PER_INCH,
    PAGE_FIT_MODES,
    PAGE_H_PX,
    PAGE_ORIENTATIONS,
    PAGE_SIZE_PRESETS,
    PAGE_W_PX,
    SCAN_EFFECT_SCOPES,  # noqa: F401
    _amostrar_cor_borda_papel,  # noqa: F401
    _carregar_fundo_personalizado,
    _criar_pagina_a4,
    abrir_documento_completo,  # noqa: F401
    abrir_documento_raster,  # noqa: F401
    ajustar_imagem_para_pagina,  # noqa: F401
    calcular_geometria_encaixe,  # noqa: F401
    detectar_pautas_regiao,  # noqa: F401
    inspecionar_documento_paginas,
    mm_to_pt,
    mm_to_px,
    normalizar_qualidade_exportacao,
    pt_to_mm,  # noqa: F401
    resolver_dimensoes_pagina_alvo,
)
from handwrite.profiles import (
    _validate_finite_float,
    _validate_strict_int,
    is_unc_path,
)
from handwrite.projects import normalizar_regioes  # noqa: F401
from handwrite.scanner import (
    _finalizar_pagina_escaneada,
    _finalizar_tinta_escaneada,  # noqa: F401
)
from handwrite.renderer_items import (
    RenderItemContext,
    _preparar_item,
)
from handwrite.renderer_compose import RenderPageContext, compose_render_lines

logger = logging.getLogger(__name__)

MAX_RENDER_PAGES = 200

ALPHA_GAIN_LUT = [
    0 if v == 0 else min(255, int(round(((v / 255.0) ** 0.92) * 1.04 * 255.0)))
    for v in range(256)
]

MICRO_VARIACAO_DEFAULT = 0.5
_MICRO_ROT_MAX_DEG = 1.8
_MICRO_SCALE_MAX = 0.035
_MICRO_SHEAR_MAX = 0.045
_MICRO_ALPHA_DROP_MAX = 0.14
_FATOR_ATENUACAO_LATEX = 0.35
_CHARS_ESTRUTURAIS_LATEX: frozenset[str] = (
    _OPERADORES_ALTOS
    | frozenset(_DELIMITADOR_PARA_2L.values())
    | frozenset(
        {"(", ")", "[", "]", "{", "}", "|", "√", "\u20d7", "=", "≤", "≥", "≠", "≈", "≡"}
    )
)
_CHARS_RETICENCIAS_SINTETICAS: frozenset[str] = frozenset({"⋯", "⋮", "⋱"})


def _normalizar_micro_variacao(valor: float) -> float:
    """Valida e clampa micro_variacao para o intervalo [0.0, 1.0]."""
    if isinstance(valor, bool):
        raise ValueError("micro_variacao deve ser um numero finito.")
    try:
        num = float(valor)
    except (TypeError, ValueError) as exc:
        raise ValueError("micro_variacao deve ser um numero finito.") from exc
    if not math.isfinite(num):
        raise ValueError("micro_variacao deve ser um numero finito.")
    return max(0.0, min(1.0, num))


def _aplicar_micro_variacao_glifo(
    alpha_orig: Image.Image,
    escala_tok: float,
    baseline_offset_orig: float,
    pressao: float,
    intensidade: float,
    rng: random.Random,
    lut_fn: Callable[[float], list[int]],
    *,
    alinhar_centro: bool = False,
    base_angle: float = 0.0,
) -> tuple[Image.Image, int, int, float, float]:
    """Aplica micro-escala, pressao, shear horizontal e micro-rotacao no canal alfa."""
    scale_x_mult = 1.0 + rng.uniform(-_MICRO_SCALE_MAX, _MICRO_SCALE_MAX) * intensidade
    scale_y_mult = 1.0 + rng.uniform(-_MICRO_SCALE_MAX, _MICRO_SCALE_MAX) * intensidade
    scaled_w = max(1, int(round(alpha_orig.width * escala_tok * scale_x_mult)))
    scaled_h = max(1, int(round(alpha_orig.height * escala_tok * scale_y_mult)))
    scaled_bo = float(baseline_offset_orig) * (
        scaled_h / float(max(1, alpha_orig.height))
    )

    pressao_micro = 1.0 - rng.uniform(0.0, _MICRO_ALPHA_DROP_MAX) * intensidade
    pressao_eff = max(0.70, min(1.0, pressao * pressao_micro))
    lut = lut_fn(pressao_eff)
    alpha_scaled = alpha_orig.resize(
        (scaled_w, scaled_h), resample=Image.Resampling.LANCZOS
    ).point(lut)

    micro_angle = rng.uniform(-_MICRO_ROT_MAX_DEG, _MICRO_ROT_MAX_DEG) * intensidade
    angle = base_angle + micro_angle
    shear = rng.uniform(-_MICRO_SHEAR_MAX, _MICRO_SHEAR_MAX) * intensidade

    px = scaled_w / 2.0
    py = (scaled_h / 2.0) if alinhar_centro else scaled_bo

    rad = math.radians(angle)
    c = math.cos(rad)
    s = math.sin(rad)
    m00 = c
    m01 = c * shear + s
    m10 = -s
    m11 = c - s * shear

    corners = (
        (-px, -py),
        (scaled_w - px, -py),
        (scaled_w - px, scaled_h - py),
        (-px, scaled_h - py),
    )
    txs = [m00 * dx + m01 * dy for dx, dy in corners]
    tys = [m10 * dx + m11 * dy for dx, dy in corners]
    min_tx, max_tx = min(txs), max(txs)
    min_ty, max_ty = min(tys), max(tys)

    span_x = max_tx - min_tx
    span_y = max_ty - min_ty
    out_w = max(1, int(math.ceil(span_x)) + 2)
    out_h = max(1, int(math.ceil(span_y)) + 2)
    shift_x = (out_w - span_x) / 2.0 - min_tx
    shift_y = (out_h - span_y) / 2.0 - min_ty

    # det(M) = c*(c - s*shear) + s*(c*shear + s) = c^2 + s^2 = 1.0
    inv00 = m11
    inv01 = -m01
    inv10 = -m10
    inv11 = m00
    tx_inv = px - inv00 * shift_x - inv01 * shift_y
    ty_inv = py - inv10 * shift_x - inv11 * shift_y

    alpha_warped = alpha_scaled.transform(
        (out_w, out_h),
        Image.Transform.AFFINE,
        (inv00, inv01, tx_inv, inv10, inv11, ty_inv),
        resample=Image.Resampling.BICUBIC,
        fillcolor=0,
    )
    return alpha_warped, scaled_w, scaled_h, shift_x, shift_y


def parse_hex_color(cor_hex: str) -> tuple[int, int, int]:
    """Converte cor hexadecimal (#RGB ou #RRGGBB) para tupla RGB."""
    s = cor_hex.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError(f"Cor hexadecimal invalida: {cor_hex!r}")
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError as exc:
        raise ValueError(f"Cor hexadecimal invalida: {cor_hex!r}") from exc


def _carregar_glifos(
    glifos_dir: Path,
) -> tuple[dict[str, Any], dict[str, list[tuple[dict[str, Any], Image.Image]]]]:
    """Carrega metadados.json e canais alfa dos glifos em memoria."""
    glifos_root = glifos_dir.resolve()
    meta_path = glifos_root / "metadados.json"
    if not meta_path.is_file():
        raise FileNotFoundError(
            f"Arquivo metadados.json nao encontrado em: {glifos_dir}"
        )

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("metadados.json invalido")
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]] = {}
    for ch, variacoes in meta.get("glifos", {}).items():
        lista: list[tuple[dict[str, Any], Image.Image]] = []
        for item in variacoes:
            arquivo = item.get("arquivo")
            if not isinstance(arquivo, str) or not arquivo.strip():
                continue
            if is_unc_path(arquivo):
                raise ValueError(f"Caminho de glifo UNC bloqueado: {arquivo!r}")
            img_path = (glifos_root / arquivo).resolve()
            if img_path == glifos_root or not img_path.is_relative_to(glifos_root):
                raise ValueError(
                    f"Caminho de glifo fora do perfil bloqueado: {arquivo!r}"
                )
            if not img_path.is_file():
                continue
            try:
                with Image.open(img_path) as im:
                    alpha = im.convert("RGBA").getchannel("A")
                    alpha.load()
            except (OSError, Image.DecompressionBombError) as exc:
                logger.warning(
                    "Ignorando variacao PNG corrompida em %s: %s", img_path, exc
                )
                continue
            lista.append((item, alpha))
        if lista:
            cache[ch] = lista
    return meta, cache


def _normalizar_mapa_figuras(
    figuras: dict[str, Any] | list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Normaliza mapa/lista de figuras validando IDs seguros."""
    if not figuras:
        return {}
    out: dict[str, Any] = {}
    if isinstance(figuras, dict):
        for raw_id, value in figuras.items():
            safe_id = validate_figure_id(str(raw_id))
            out[safe_id] = value
    elif isinstance(figuras, (list, tuple)):
        for entry in figuras:
            if not isinstance(entry, dict):
                raise ValueError("Cada figura em 'figuras' deve ser um dicionario.")
            safe_id = validate_figure_id(str(entry.get("id") or ""))
            out[safe_id] = entry
    else:
        raise ValueError("'figuras' deve ser um dicionario ou lista de figuras.")
    return out


def _carregar_imagem_figura(
    image_id: str,
    figuras_map: dict[str, Any],
    pasta_imagens: str | Path | None,
) -> Image.Image | None:
    """Resolve e carrega figura com seguranca estrita (zero path traversal)."""
    safe_id = validate_figure_id(image_id)
    if safe_id in figuras_map:
        return load_figure_image_from_value(figuras_map[safe_id])
    if pasta_imagens is not None:
        img_path = resolve_figure_in_dir(safe_id, pasta_imagens)
        with Image.open(img_path) as im:
            transposed = ImageOps.exif_transpose(im)
            try:
                copied = transposed.copy()
                copied.load()
            finally:
                if transposed is not im:
                    transposed.close()
        return copied
    warnings.warn(
        f"Figura ausente: {safe_id!r}. Verifique se ela foi anexada ao projeto ou pasta_imagens.",
        UserWarning,
        stacklevel=3,
    )
    return None


def _renderizar_tracos_organicos(
    strokes: list[tuple[np.ndarray, np.ndarray]],
    espessura: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
    pad: int = 4,
) -> tuple[Image.Image, float, float]:
    """Rasteriza polilinhas suaves com micro-imperfeicao manual e pressao organica."""
    perturbed: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    amp_max = min(1.5, 1.7 * escala)
    for raw_x, raw_y in strokes:
        xs = np.asarray(raw_x, dtype=np.float32)
        ys = np.asarray(raw_y, dtype=np.float32)
        m = len(xs)
        if m == 0:
            continue
        if m == 1:
            perturbed.append((xs, ys, np.ones(1, dtype=np.float32)))
            continue
        t = np.linspace(0.0, 1.0, m, dtype=np.float32)
        if ritmo_humano:
            amp_x = rng.uniform(0.35, 1.0) * amp_max
            amp_y = rng.uniform(0.35, 1.0) * amp_max
            fase1 = rng.uniform(0.0, math.tau)
            fase2 = rng.uniform(0.0, math.tau)
            freq1 = rng.uniform(1.0, 2.2) * math.pi
            freq2 = rng.uniform(2.5, 4.2) * math.pi
            envelope = np.maximum(0.0, np.sin(t * math.pi)) ** 0.5
            dx = np.diff(xs)
            dy = np.diff(ys)
            seg_len = np.hypot(dx, dy)
            total_len = float(seg_len.sum())
            wob_scale = min(1.0, total_len / max(12.0, 28.0 * escala))
            xs = (
                xs
                + (
                    amp_x * 0.65 * np.sin(t * freq1 + fase1)
                    + amp_x * 0.35 * np.sin(t * freq2 + fase2)
                )
                * envelope
                * wob_scale
            )
            ys = (
                ys
                + (
                    amp_y * 0.65 * np.sin(t * freq1 + fase2)
                    + amp_y * 0.35 * np.sin(t * freq2 + fase1)
                )
                * envelope
                * wob_scale
            )
            p_wave = 0.90 + 0.10 * np.sin(t * rng.uniform(1.5, 3.0) * math.pi + fase1)
        else:
            p_wave = np.ones(m, dtype=np.float32)
        perturbed.append((xs, ys, p_wave.astype(np.float32)))

    if not perturbed:
        empty = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
        return empty, 0.0, 0.0

    min_x = min(float(xs.min()) for xs, _, _ in perturbed)
    max_x = max(float(xs.max()) for xs, _, _ in perturbed)
    min_y = min(float(ys.min()) for _, ys, _ in perturbed)
    max_y = max(float(ys.max()) for _, ys, _ in perturbed)
    pad_eff = max(pad, int(math.ceil(espessura + 2.0)))
    ox = math.floor(min_x) - pad_eff
    oy = math.floor(min_y) - pad_eff
    w = max(2, int(math.ceil(max_x - ox)) + pad_eff)
    h = max(2, int(math.ceil(max_y - oy)) + pad_eff)

    alpha_total = np.zeros((h, w), dtype=np.float32)
    half_w_base = float(espessura) * 0.5
    base_alpha = 242.0 * max(0.86, min(1.0, pressao))

    for xs, ys, p_wave in perturbed:
        lx = xs - ox
        ly = ys - oy
        m = len(lx)
        t_pts = np.linspace(0.0, 1.0, m, dtype=np.float32)
        taper_pts = np.minimum(1.0, np.minimum(t_pts / 0.06, (1.0 - t_pts) / 0.06))
        if m == 1:
            taper_pts = np.ones(1, dtype=np.float32)
        for s_idx in range(m - 1):
            x0, y0 = float(lx[s_idx]), float(ly[s_idx])
            x1, y1 = float(lx[s_idx + 1]), float(ly[s_idx + 1])
            seg_taper = 0.78 + 0.22 * float(
                0.5 * (taper_pts[s_idx] + taper_pts[s_idx + 1])
            )
            seg_press = float(0.5 * (p_wave[s_idx] + p_wave[s_idx + 1]))
            hw = half_w_base * (0.86 + 0.14 * seg_taper)
            margin = hw + 1.5
            bx0 = max(0, int(math.floor(min(x0, x1) - margin)))
            bx1 = min(w, int(math.ceil(max(x0, x1) + margin)))
            by0 = max(0, int(math.floor(min(y0, y1) - margin)))
            by1 = min(h, int(math.ceil(max(y0, y1) + margin)))
            if bx1 <= bx0 or by1 <= by0:
                continue
            vx = x1 - x0
            vy = y1 - y0
            len2 = vx * vx + vy * vy
            xg = np.arange(bx0, bx1, dtype=np.float32)[None, :]
            yg = np.arange(by0, by1, dtype=np.float32)[:, None]
            if len2 <= 1e-6:
                dist = np.hypot(xg - x0, yg - y0)
            else:
                proj = np.clip(((xg - x0) * vx + (yg - y0) * vy) / len2, 0.0, 1.0)
                dist = np.hypot(xg - (x0 + proj * vx), yg - (y0 + proj * vy))
            cov = np.clip(hw + 0.65 - dist, 0.0, 1.0)
            val = base_alpha * seg_press * seg_taper * cov
            alpha_total[by0:by1, bx0:bx1] = np.maximum(
                alpha_total[by0:by1, bx0:bx1], val
            )

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = np.clip(np.rint(alpha_total), 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA"), float(ox), float(oy)


def _resolver_caminhos_saida(
    saida: str | Path,
    num_paginas: int,
) -> tuple[Path, list[Path]]:
    """Resolve os caminhos finais do PDF e dos PNGs a partir de --saida."""
    raw_str = str(saida)
    destino = Path(saida)
    if raw_str.endswith(("/", "\\")) or destino.is_dir():
        destino.mkdir(parents=True, exist_ok=True)
        pdf_path = destino / "documento.pdf"
        pngs = [destino / f"pagina_{i + 1:03d}.png" for i in range(num_paginas)]
        return pdf_path, pngs

    sufixo = destino.suffix.lower()

    if sufixo == ".pdf":
        destino.parent.mkdir(parents=True, exist_ok=True)
        pngs = [
            destino.parent / f"{destino.stem}_pagina_{i + 1:03d}.png"
            for i in range(num_paginas)
        ]
        return destino, pngs

    if sufixo == ".png":
        destino.parent.mkdir(parents=True, exist_ok=True)
        pdf_path = destino.with_suffix(".pdf")
        if num_paginas == 1:
            pngs = [destino]
        else:
            pngs = [
                destino.parent / f"{destino.stem}_pagina_{i + 1:03d}.png"
                for i in range(num_paginas)
            ]
        return pdf_path, pngs

    if sufixo != "":
        pdf_path = destino.with_name(f"{destino.name}.pdf")
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        pngs = [
            pdf_path.parent / f"{pdf_path.stem}_pagina_{i + 1:03d}.png"
            for i in range(num_paginas)
        ]
        return pdf_path, pngs

    destino.mkdir(parents=True, exist_ok=True)
    pdf_path = destino / "documento.pdf"
    pngs = [destino / f"pagina_{i + 1:03d}.png" for i in range(num_paginas)]
    return pdf_path, pngs


def _salvar_pdf_pypdf_atomico(writer: PdfWriter, destino_pdf: Path) -> Path:
    destino_pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino_pdf.with_suffix(f"{destino_pdf.suffix}.tmp")
    try:
        with tmp_path.open("wb") as stream:
            writer.write(stream)
        tmp_path.replace(destino_pdf)
    except Exception:
        with contextlib.suppress(FileNotFoundError):
            tmp_path.unlink()
        raise
    return destino_pdf


def renderizar_paginas(
    texto: str | list[tuple[str, str]] = "",
    glifos_dir: str | Path = "glifos",
    pauta: bool = False,
    cor: str = "#1A1A1A",
    escala: float = 0.5,
    espacamento: float = 1.0,
    seed: int | None = None,
    max_paginas: int | None = None,
    segmentos: list[tuple[str, str]] | None = None,
    latex: bool = True,
    ritmo_humano: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    pauta_mm: float | None = None,
    fundo_personalizado: str | Path | None = None,
    pular_primeira_linha: bool = False,
    info_out: dict[str, Any] | None = None,
    micro_variacao: float = MICRO_VARIACAO_DEFAULT,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    page_size_preset: str | None = None,
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
) -> tuple[list[Image.Image], list[str]]:
    """Renderiza texto em memoria para uma lista de paginas PIL RGBA."""
    return _renderizar_paginas_core(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=pauta,
        cor=cor,
        escala=escala,
        espacamento=espacamento,
        seed=seed,
        max_paginas=max_paginas,
        segmentos=segmentos,
        latex=latex,
        ritmo_humano=ritmo_humano,
        modo_escaneado=modo_escaneado,
        centralizar_equacoes=centralizar_equacoes,
        pauta_mm=pauta_mm,
        fundo_personalizado=fundo_personalizado,
        pular_primeira_linha=pular_primeira_linha,
        info_out=info_out,
        micro_variacao=micro_variacao,
        figuras=figuras,
        pasta_imagens=pasta_imagens,
        page_size_preset=page_size_preset,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        page_orientation=page_orientation,
        page_fit_mode=page_fit_mode,
    )


def _fechar_cache_glifos(
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> None:
    """Fecha com seguranca todas as imagens alfa carregadas no cache de glifos."""
    for lista in cache.values():
        for _, alpha_img in lista:
            with contextlib.suppress(Exception):
                alpha_img.close()


def _renderizar_paginas_core(
    texto: str | list[tuple[str, str]] = "",
    glifos_dir: str | Path = "glifos",
    pauta: bool = False,
    cor: str = "#1A1A1A",
    escala: float = 0.5,
    espacamento: float = 1.0,
    seed: int | None = None,
    max_paginas: int | None = None,
    segmentos: list[tuple[str, str]] | None = None,
    latex: bool = True,
    ritmo_humano: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    pauta_mm: float | None = None,
    fundo_personalizado: str | Path | None = None,
    pular_primeira_linha: bool = False,
    info_out: dict[str, Any] | None = None,
    micro_variacao: float = MICRO_VARIACAO_DEFAULT,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    page_size_preset: str | None = None,
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
    *,
    _box_size: tuple[int, int] | None = None,
    _box_baselines: list[float] | None = None,
    _box_align: str = "left",
    _box_shape: str = "rect",
    _box_padding_pct: float = 0.0,
    _box_extra_pad_px: int = 0,
    _preloaded_glyphs: tuple[
        dict[str, Any], dict[str, list[tuple[dict[str, Any], Image.Image]]]
    ]
    | None = None,
    _transparent_canvas: bool = False,
    _box_meta_out: dict[str, Any] | None = None,
) -> tuple[list[Image.Image], list[str]]:
    """Nucleo de renderizacao compartilhado entre modo continuo e caixas de regiao."""
    escala = _validate_finite_float(escala, "escala", positive=True)
    espacamento = _validate_finite_float(espacamento, "espacamento", positive=True)
    if pauta_mm is not None:
        pauta_mm = _validate_finite_float(pauta_mm, "pauta_mm", positive=True)
    if seed is not None:
        seed = _validate_strict_int(seed, "seed")
    if max_paginas is not None:
        max_paginas = _validate_strict_int(max_paginas, "max_paginas")
        if max_paginas <= 0 or max_paginas > MAX_RENDER_PAGES:
            raise ValueError(f"max_paginas deve estar entre 1 e {MAX_RENDER_PAGES}.")

    micro_variacao_norm = _normalizar_micro_variacao(micro_variacao)
    micro_eff = micro_variacao_norm if ritmo_humano else 0.0

    default_rgb = parse_hex_color(cor)
    owns_cache = _preloaded_glyphs is None
    if _preloaded_glyphs is not None:
        meta, cache = _preloaded_glyphs
    else:
        meta, cache = _carregar_glifos(Path(glifos_dir))

    recursos: dict[str, Any] = {"paginas": [], "fundo": None}
    try:
        return _renderizar_paginas_core_impl(
            texto=texto,
            pauta=pauta,
            cor=cor,
            escala=escala,
            espacamento=espacamento,
            seed=seed,
            max_paginas=max_paginas,
            segmentos=segmentos,
            latex=latex,
            ritmo_humano=ritmo_humano,
            modo_escaneado=modo_escaneado,
            centralizar_equacoes=centralizar_equacoes,
            pauta_mm=pauta_mm,
            fundo_personalizado=fundo_personalizado,
            pular_primeira_linha=pular_primeira_linha,
            info_out=info_out,
            micro_eff=micro_eff,
            default_rgb=default_rgb,
            meta=meta,
            cache=cache,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
            page_size_preset=page_size_preset,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            page_orientation=page_orientation,
            page_fit_mode=page_fit_mode,
            _box_size=_box_size,
            _box_baselines=_box_baselines,
            _box_align=_box_align,
            _box_shape=_box_shape,
            _box_padding_pct=_box_padding_pct,
            _box_extra_pad_px=_box_extra_pad_px,
            _transparent_canvas=_transparent_canvas,
            _box_meta_out=_box_meta_out,
            _recursos=recursos,
        )
    except Exception:
        for pg in recursos["paginas"]:
            with contextlib.suppress(Exception):
                pg.close()
        raise
    finally:
        fundo_res = recursos.get("fundo")
        if fundo_res is not None:
            with contextlib.suppress(Exception):
                fundo_res.close()
        if owns_cache:
            _fechar_cache_glifos(cache)


def _renderizar_paginas_core_impl(
    *,
    texto: str | list[tuple[str, str]],
    pauta: bool,
    cor: str,
    escala: float,
    espacamento: float,
    seed: int | None,
    max_paginas: int | None,
    segmentos: list[tuple[str, str]] | None,
    latex: bool,
    ritmo_humano: bool,
    modo_escaneado: bool,
    centralizar_equacoes: bool,
    pauta_mm: float | None,
    fundo_personalizado: str | Path | None,
    pular_primeira_linha: bool,
    info_out: dict[str, Any] | None,
    micro_eff: float,
    default_rgb: tuple[int, int, int],
    meta: dict[str, Any],
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    figuras: dict[str, Any] | list[dict[str, Any]] | None,
    pasta_imagens: str | Path | None,
    page_size_preset: str | None,
    page_width_mm: float | None,
    page_height_mm: float | None,
    page_orientation: str,
    page_fit_mode: str,
    _box_size: tuple[int, int] | None,
    _box_baselines: list[float] | None,
    _box_align: str,
    _box_shape: str,
    _box_padding_pct: float,
    _box_extra_pad_px: int,
    _transparent_canvas: bool,
    _box_meta_out: dict[str, Any] | None,
    _recursos: dict[str, Any],
) -> tuple[list[Image.Image], list[str]]:

    box_mode = _box_size is not None
    blend_transparent = bool(modo_escaneado or _transparent_canvas)
    px_per_mm_300 = float(DOCUMENT_EXPORT_DPI) / MM_PER_INCH

    meta_can_w, meta_can_h = [
        int(v) for v in meta.get("canonical_size_px", [PAGE_W_PX, PAGE_H_PX])
    ]
    cell_height_px = float(meta.get("cell_height_px", 195.0))
    glyph_line_ref_px = max(24.0, cell_height_px * 0.92 * escala)

    fundo_base_img: Image.Image | None = None
    baselines_custom: list[float] | None = None
    page_size_pt: tuple[float, float] | None = None
    custom_page_margins = False

    if box_mode:
        assert _box_size is not None
        can_w = max(1, int(_box_size[0]))
        can_h = max(1, int(_box_size[1]))
        if pauta_mm is not None:
            if float(pauta_mm) <= 0:
                raise ValueError("pauta_mm deve ser maior que zero.")
            line_height_px = max(18.0, float(pauta_mm) * px_per_mm_300)
        else:
            line_height_px = max(20.0, cell_height_px * 0.92 * escala)

        if _box_baselines:
            baselines_custom = [float(y) for y in _box_baselines]
            if len(baselines_custom) >= 2:
                step_med_box = float(
                    statistics.median(
                        baselines_custom[i + 1] - baselines_custom[i]
                        for i in range(len(baselines_custom) - 1)
                    )
                )
                if step_med_box >= 16.0:
                    line_height_px = step_med_box

        pad_pct = max(0.0, min(25.0, float(_box_padding_pct or 0.0)))
        extra_pad = max(0, int(_box_extra_pad_px or 0))
        base_pad_x = max(min(14.0, can_w * 0.04), can_w * (pad_pct / 100.0)) + float(extra_pad)
        base_pad_top = max(min(8.0, can_h * 0.04), can_h * (pad_pct / 100.0)) + float(extra_pad)
        base_pad_bottom = max(min(6.0, can_h * 0.03), can_h * (pad_pct / 100.0)) + float(extra_pad)
        max_pad_x = max(0.0, (float(can_w) - 24.0) / 2.0)
        pad_x = min(base_pad_x, max_pad_x)
        max_pad_v = max(0.0, float(can_h) - 18.0)
        if base_pad_top + base_pad_bottom > max_pad_v:
            scale_v = max_pad_v / max(1e-6, base_pad_top + base_pad_bottom)
            pad_top = base_pad_top * scale_v
            pad_bottom = base_pad_bottom * scale_v
        else:
            pad_top = base_pad_top
            pad_bottom = base_pad_bottom
        margin_left_x = pad_x
        usable_w = max(24.0, float(can_w) - 2.0 * pad_x)
        margin_top_px = pad_top
        margin_bottom_px = pad_bottom
        dpi_scale = 1.0
    else:
        target_mm = resolver_dimensoes_pagina_alvo(
            page_size_preset=page_size_preset,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            page_orientation=page_orientation,
        )
        fit_mode_eff = str(page_fit_mode or "contain").strip().lower()
        if fit_mode_eff not in PAGE_FIT_MODES:
            raise ValueError(
                f"Modo de ajuste de pagina invalido: {page_fit_mode!r}. "
                f"Use: {', '.join(PAGE_FIT_MODES)}."
            )

        if target_mm is not None:
            target_w_mm, target_h_mm = target_mm
            can_w = mm_to_px(target_w_mm, DOCUMENT_EXPORT_DPI)
            can_h = mm_to_px(target_h_mm, DOCUMENT_EXPORT_DPI)
            page_size_pt = (mm_to_pt(target_w_mm), mm_to_pt(target_h_mm))
            custom_page_margins = True
            dpi_scale = float(meta_can_w) / float(PAGE_W_PX)
        else:
            can_w, can_h = meta_can_w, meta_can_h
            dpi_scale = can_w / float(PAGE_W_PX)

        if pauta_mm is not None:
            if float(pauta_mm) <= 0:
                raise ValueError("pauta_mm deve ser maior que zero.")
            line_height_px = max(24.0, float(pauta_mm) * px_per_mm_300)
        else:
            line_height_px = max(24.0, cell_height_px * 0.92 * ESCALA_PAUTA_REF)

        if fundo_personalizado is not None:
            fundo_path = Path(fundo_personalizado)
            if target_mm is not None:
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        can_w,
                        can_h,
                        line_height_fallback=line_height_px,
                        fit_mode=fit_mode_eff,
                    )
                )
            elif fundo_path.suffix.lower() == ".pdf":
                pdf_info = inspecionar_documento_paginas(fundo_path)
                p0 = pdf_info["pages"][0]
                pdf_w_300 = max(1, int(p0["width_px_300"]))
                pdf_h_300 = max(1, int(p0["height_px_300"]))
                page_size_pt = (float(p0["width_pt"]), float(p0["height_pt"]))
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        pdf_w_300,
                        pdf_h_300,
                        line_height_fallback=line_height_px,
                        fit_mode=None,
                    )
                )
                dpi_scale = float(meta_can_w) / float(PAGE_W_PX)
            else:
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        can_w,
                        can_h,
                        line_height_fallback=line_height_px,
                    )
                )
            _recursos["fundo"] = fundo_base_img
            can_w, can_h = fundo_base_img.size
            if len(baselines_custom) >= 2:
                step_med_custom = float(
                    statistics.median(
                        baselines_custom[i + 1] - baselines_custom[i]
                        for i in range(len(baselines_custom) - 1)
                    )
                )
                if step_med_custom >= 24.0:
                    line_height_px = step_med_custom
            sy = can_h / float(PAGE_H_PX)
            margin_left_x = float(x_esq)
            usable_w = max(100.0, float(x_dir) - float(x_esq))
            margin_top_px = float(MARGIN_TOP_PX) * sy
            margin_bottom_px = float(MARGIN_BOTTOM_PX) * sy
        else:
            if target_mm is not None:
                m_scale_x = min(1.0, can_w / float(PAGE_W_PX))
                m_scale_y = min(1.0, can_h / float(PAGE_H_PX))
                margin_left_x = float(MARGIN_LEFT_PX) * m_scale_x
                margin_right_px = float(MARGIN_RIGHT_PX) * m_scale_x
                margin_top_px = float(MARGIN_TOP_PX) * m_scale_y
                margin_bottom_px = float(MARGIN_BOTTOM_PX) * m_scale_y
            else:
                sx = can_w / float(PAGE_W_PX)
                sy = can_h / float(PAGE_H_PX)
                margin_left_x = float(MARGIN_LEFT_PX) * sx
                margin_right_px = float(MARGIN_RIGHT_PX) * sx
                margin_top_px = float(MARGIN_TOP_PX) * sy
                margin_bottom_px = float(MARGIN_BOTTOM_PX) * sy
            usable_w = max(100.0, float(can_w) - margin_left_x - margin_right_px)

        if target_mm is None and page_size_pt is None and (can_w, can_h) == (PAGE_W_PX, PAGE_H_PX):
            page_size_pt = A4

    larguras_todas = [item["largura"] for lista in cache.values() for item, _ in lista]
    ref_char_w = (
        float(statistics.median(larguras_todas))
        if larguras_todas
        else cell_height_px * 0.42
    )
    space_w = ref_char_w * escala * 0.72
    fallback_w = ref_char_w * escala * 0.75
    base_tracking = ref_char_w * escala * 0.14 * espacamento
    jitter_factor = max(0.25, min(1.5, abs(espacamento)))
    recuo_tab_px = max(142.0 * dpi_scale, min(177.0 * dpi_scale, 4.5 * space_w))

    first_baseline_y = (
        baselines_custom[0]
        if baselines_custom
        else margin_top_px + line_height_px * (0.78 if box_mode else 0.72)
    )
    start_linha_idx = (
        1
        if (
            not box_mode
            and pular_primeira_linha
            and baselines_custom is not None
            and len(baselines_custom) > 1
        )
        else 0
    )
    start_baseline_y = (
        first_baseline_y + line_height_px
        if (
            not box_mode
            and pular_primeira_linha
            and (first_baseline_y + line_height_px) <= (can_h - margin_bottom_px)
        )
        else first_baseline_y
    )

    figuras_map = _normalizar_mapa_figuras(figuras)
    pasta_imagens_eff = Path(pasta_imagens) if pasta_imagens is not None else None

    ellipse_line_width_fn: Any | None = None
    if box_mode and str(_box_shape or "rect").strip().lower() == "ellipse":
        from handwrite.comics import calcular_largura_linha_elipse

        total_lines_cap = max(
            1,
            int(
                math.floor(
                    max(line_height_px, float(can_h) - margin_top_px - margin_bottom_px)
                    / max(1.0, line_height_px)
                )
            ),
        )

        def _ellipse_w_fn(idx_line: int) -> float:
            return calcular_largura_linha_elipse(
                idx_line,
                total_lines_cap,
                usable_w,
                can_h,
                line_height_px,
                margin_top_px,
                margin_bottom_px,
            )

        ellipse_line_width_fn = _ellipse_w_fn

    blocos_doc = _preparar_blocos_documento(texto, cor, segmentos, latex=latex)
    linhas_render: list[tuple[str, Any]] = []
    for kind_bloco, payload_bloco in blocos_doc:
        if kind_bloco == "image":
            linhas_render.append(("image", payload_bloco))
            continue

        eh_bloco = kind_bloco == "equation"
        styled_bloco: list[StyledChar] = payload_bloco
        recuo_tokens: list[RenderItem] = []
        if not eh_bloco:
            idx_inicio = 0
            while idx_inicio < len(styled_bloco) and styled_bloco[idx_inicio].char in (
                " ",
                "\t",
            ):
                sc_rec = styled_bloco[idx_inicio]
                recuo_tokens.append(
                    apply_style_to_render_item(
                        RenderToken(sc_rec.char, sc_rec.rgb), sc_rec.style
                    )
                )
                idx_inicio += 1
            styled_corpo = styled_bloco[idx_inicio:]
        else:
            styled_corpo = styled_bloco

        tokens_p = _tokenizar_styled_chars(styled_corpo, bloco=eh_bloco, latex=latex)
        for linha_quebrada in _quebrar_paragrafo_tokens(
            tokens_p,
            usable_w,
            cache,
            escala,
            space_w,
            fallback_w,
            base_tracking,
            default_rgb,
            recuo=recuo_tokens,
            tab_w=recuo_tab_px,
            line_width_fn=ellipse_line_width_fn,
            line_index_offset=len(linhas_render),
        ):
            linhas_render.append(("equation" if eh_bloco else "text", linha_quebrada))

    rng = random.Random(seed)
    ultimo_var_por_char: dict[str, int] = {}
    ausentes: set[str] = set()
    ausentes_avisados: set[str] = set()
    luts_pressao: dict[int, list[int]] = {}
    item_ctx = RenderItemContext(
        cache=cache,
        rng=rng,
        ultimo_var_por_char=ultimo_var_por_char,
        ausentes=ausentes,
        ausentes_avisados=ausentes_avisados,
        luts_pressao=luts_pressao,
        ALPHA_GAIN_LUT=ALPHA_GAIN_LUT,
        micro_eff=micro_eff,
        ritmo_humano=ritmo_humano,
        jitter_factor=jitter_factor,
        escala=escala,
        space_w=space_w,
        fallback_w=fallback_w,
        base_tracking=base_tracking,
        recuo_tab_px=recuo_tab_px,
        cell_height_px=cell_height_px,
        line_height_px=line_height_px,
        glyph_line_ref_px=glyph_line_ref_px,
        dpi_scale=dpi_scale,
        _FATOR_ATENUACAO_LATEX=_FATOR_ATENUACAO_LATEX,
        _CHARS_ESTRUTURAIS_LATEX=_CHARS_ESTRUTURAIS_LATEX,
        _CHARS_RETICENCIAS_SINTETICAS=_CHARS_RETICENCIAS_SINTETICAS,
        _ESCALA_FRACAO=_ESCALA_FRACAO,
        _ESCALA_OPERADOR_ALTO=_ESCALA_OPERADOR_ALTO,
        _MICRO_ROT_MAX_DEG=_MICRO_ROT_MAX_DEG,
        _MICRO_ALPHA_DROP_MAX=_MICRO_ALPHA_DROP_MAX,
        _aplicar_micro_variacao_glifo=_aplicar_micro_variacao_glifo,
        _criar_patch_vinculum_e_gancho=_criar_patch_vinculum_e_gancho,
        _detectar_ponta_superior_direita=_detectar_ponta_superior_direita,
        _criar_patch_radical_fallback=_criar_patch_radical_fallback,
        _espessura_traco=_espessura_traco,
        _criar_patch_barra_fracao=_criar_patch_barra_fracao,
        _criar_patch_delimitador_alto=_criar_patch_delimitador_alto,
        _criar_patch_caixa_boxed=_criar_patch_caixa_boxed,
        _criar_patch_reticencias=_criar_patch_reticencias,
        _criar_patch_marca_texto=_criar_patch_marca_texto,
        _criar_patch_sublinhado=_criar_patch_sublinhado,
        _criar_patch_rasura=_criar_patch_rasura,
        _render_decorations_runs=_render_decorations_runs,
        _item_is_blank_space=_item_is_blank_space,
        _resolver_char_token=_resolver_char_token,
        _contem_elemento_alto=_contem_elemento_alto,
    )

    compose_ctx = RenderPageContext(
        box_mode=box_mode,
        blend_transparent=blend_transparent,
        can_w=can_w,
        can_h=can_h,
        pauta=pauta,
        fundo_base_img=fundo_base_img,
        first_baseline_y=first_baseline_y,
        start_baseline_y=start_baseline_y,
        start_linha_idx=start_linha_idx,
        line_height_px=line_height_px,
        margin_left_x=margin_left_x,
        margin_top_px=margin_top_px,
        margin_bottom_px=margin_bottom_px,
        usable_w=usable_w,
        dpi_scale=dpi_scale,
        cell_height_px=cell_height_px,
        escala=escala,
        ritmo_humano=ritmo_humano,
        centralizar_equacoes=centralizar_equacoes,
        max_paginas=max_paginas,
        baselines_custom=baselines_custom,
        baseline_y=start_baseline_y,
        linha_idx=start_linha_idx,
        margem_drift=0.0,
        box_overflow=False,
        box_max_y_ink=0.0,
        box_max_x_ink=0.0,
        paginas=[],
        info_out=info_out,
        recursos=_recursos,
        rng=rng,
        item_ctx=item_ctx,
        cache=cache,
        figuras_map=figuras_map,
        pasta_imagens=pasta_imagens_eff,
        latex=latex,
        space_w=space_w,
        fallback_w=fallback_w,
        base_tracking=base_tracking,
        _preparar_linha_com_estilos_core=_preparar_linha_com_estilos_core,
        _preparar_item=_preparar_item,
        _compor_glifo=_compor_glifo,
        _criar_pagina_a4=_criar_pagina_a4,
        _criar_patch_marca_texto=_criar_patch_marca_texto,
        _criar_patch_sublinhado=_criar_patch_sublinhado,
        _criar_patch_rasura=_criar_patch_rasura,
        _render_decorations_runs=_render_decorations_runs,
        _compor_multiply_patch=_compor_multiply_patch,
        _ink_bbox_alpha=_ink_bbox_alpha,
        _item_is_blank_space=_item_is_blank_space,
        _contem_latex_nivel3=_contem_latex_nivel3,
        _carregar_imagem_figura=_carregar_imagem_figura,
        _preparar_figura_para_multiply=_preparar_figura_para_multiply,
        _tokenizar_styled_chars=_tokenizar_styled_chars,
        _quebrar_paragrafo_tokens=_quebrar_paragrafo_tokens,
        text_align=_box_align if box_mode else "left",
        custom_page_margins=custom_page_margins,
    )
    compose_render_lines(compose_ctx, linhas_render)
    paginas = compose_ctx.paginas
    box_overflow = compose_ctx.box_overflow
    box_max_y_ink = compose_ctx.box_max_y_ink
    box_max_x_ink = compose_ctx.box_max_x_ink

    if info_out is not None and page_size_pt is not None:
        info_out["page_size_pt"] = page_size_pt

    if _box_meta_out is not None:
        _box_meta_out["overflow"] = bool(box_overflow)
        _box_meta_out["max_y_px"] = float(box_max_y_ink)
        _box_meta_out["max_x_px"] = float(box_max_x_ink)

    if modo_escaneado and not box_mode:
        for i in range(len(paginas)):
            camada_tinta = paginas[i]
            scan_rng = (
                random.Random(_derivar_subseed(seed, "scan_page", i))
                if seed is not None
                else rng
            )
            try:
                paginas[i] = _finalizar_pagina_escaneada(
                    camada_tinta,
                    pauta,
                    first_baseline_y,
                    line_height_px,
                    can_w,
                    can_h,
                    scan_rng,
                    fundo_base=fundo_base_img,
                    dpi=DOCUMENT_EXPORT_DPI,
                    margin_left_px=margin_left_x if custom_page_margins else None,
                    margin_bottom_px=margin_bottom_px if custom_page_margins else None,
                )
            finally:
                camada_tinta.close()

    return paginas, sorted(ausentes)


def renderizar_texto(
    texto_path: str | Path | None = None,
    glifos_dir: str | Path = "glifos",
    saida_path: str | Path = "saida/documento.pdf",
    pauta: bool = False,
    cor: str = "#1A1A1A",
    escala: float = 0.5,
    espacamento: float = 1.0,
    seed: int | None = None,
    segmentos: list[tuple[str, str]] | None = None,
    latex: bool = True,
    ritmo_humano: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    pauta_mm: float | None = None,
    fundo_personalizado: str | Path | None = None,
    pular_primeira_linha: bool = False,
    micro_variacao: float = MICRO_VARIACAO_DEFAULT,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    page_size_preset: str | None = None,
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
    export_quality: str = "lossless",
) -> dict[str, Any]:
    """Renderiza arquivo .txt UTF-8 (ou segmentos coloridos) para PNGs e PDF."""
    quality_cfg = normalizar_qualidade_exportacao(export_quality=export_quality)
    quality_eff = quality_cfg["export_quality"]
    render_info: dict[str, Any] = {}
    if segmentos is not None:
        paginas, ausentes = renderizar_paginas(
            texto="",
            glifos_dir=glifos_dir,
            pauta=pauta,
            cor=cor,
            escala=escala,
            espacamento=espacamento,
            seed=seed,
            segmentos=segmentos,
            latex=latex,
            ritmo_humano=ritmo_humano,
            modo_escaneado=modo_escaneado,
            centralizar_equacoes=centralizar_equacoes,
            pauta_mm=pauta_mm,
            fundo_personalizado=fundo_personalizado,
            pular_primeira_linha=pular_primeira_linha,
            info_out=render_info,
            micro_variacao=micro_variacao,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
            page_size_preset=page_size_preset,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            page_orientation=page_orientation,
            page_fit_mode=page_fit_mode,
        )
    else:
        if texto_path is None:
            raise ValueError("Informe texto_path ou segmentos.")
        texto = Path(texto_path).read_text(encoding="utf-8")
        paginas, ausentes = renderizar_paginas(
            texto=texto,
            glifos_dir=glifos_dir,
            pauta=pauta,
            cor=cor,
            escala=escala,
            espacamento=espacamento,
            seed=seed,
            latex=latex,
            ritmo_humano=ritmo_humano,
            modo_escaneado=modo_escaneado,
            centralizar_equacoes=centralizar_equacoes,
            pauta_mm=pauta_mm,
            fundo_personalizado=fundo_personalizado,
            pular_primeira_linha=pular_primeira_linha,
            info_out=render_info,
            micro_variacao=micro_variacao,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
            page_size_preset=page_size_preset,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            page_orientation=page_orientation,
            page_fit_mode=page_fit_mode,
        )

    explicit_page_pt = render_info.get("page_size_pt")
    pdf_out, png_outs = _resolver_caminhos_saida(saida_path, len(paginas))
    page_sizes_pt: list[tuple[float, float]] = []
    try:
        for pagina_img, png_path in zip(paginas, png_outs, strict=False):
            pw, ph = pagina_img.size
            if explicit_page_pt is not None:
                page_sizes_pt.append(
                    (float(explicit_page_pt[0]), float(explicit_page_pt[1]))
                )
            elif (pw, ph) == (PAGE_W_PX, PAGE_H_PX):
                page_sizes_pt.append(A4)
            else:
                page_sizes_pt.append((pw * 72.0 / 300.0, ph * 72.0 / 300.0))
            rgb_img = pagina_img.convert("RGB")
            try:
                rgb_img.save(png_path, format="PNG", dpi=(300, 300))
            finally:
                rgb_img.close()
    finally:
        for pagina_img in paginas:
            with contextlib.suppress(Exception):
                pagina_img.close()

    report_pdf = io.BytesIO()
    report_canvas: Canvas | None = None
    out_pdf_writer = PdfWriter()
    out_pdf_writer.add_metadata({"/Title": "handwrite-py - Texto renderizado"})
    try:
        if page_sizes_pt:
            report_canvas = Canvas(report_pdf, pagesize=page_sizes_pt[0])
        for png_path, (pg_w_pt, pg_h_pt) in zip(
            png_outs, page_sizes_pt, strict=False
        ):
            assert report_canvas is not None
            report_canvas.setPageSize((pg_w_pt, pg_h_pt))
            if quality_eff == "web":
                with Image.open(png_path) as src_im:
                    rgb_web = src_im.convert("RGB")
                    try:
                        scale_web = 200.0 / float(DOCUMENT_EXPORT_DPI)
                        tw_web = max(1, int(round(rgb_web.width * scale_web)))
                        th_web = max(1, int(round(rgb_web.height * scale_web)))
                        resized_web = rgb_web.resize(
                            (tw_web, th_web), resample=Image.Resampling.LANCZOS
                        )
                        buf_web = io.BytesIO()
                        try:
                            resized_web.save(
                                buf_web,
                                format="JPEG",
                                quality=88,
                                optimize=True,
                                subsampling=0,
                            )
                            buf_web.seek(0)
                            report_canvas.drawImage(
                                ImageReader(buf_web),
                                0,
                                0,
                                width=pg_w_pt,
                                height=pg_h_pt,
                                preserveAspectRatio=False,
                            )
                        finally:
                            buf_web.close()
                            resized_web.close()
                    finally:
                        rgb_web.close()
            else:
                report_canvas.drawImage(
                    str(png_path),
                    0,
                    0,
                    width=pg_w_pt,
                    height=pg_h_pt,
                    preserveAspectRatio=False,
                )
            report_canvas.showPage()
        if report_canvas is not None:
            report_canvas.save()
            report_pdf.seek(0)
            report_reader = PdfReader(report_pdf)
            out_pdf_writer.append_pages_from_reader(report_reader)
            _salvar_pdf_pypdf_atomico(out_pdf_writer, pdf_out)
    finally:
        report_pdf.close()

    return {
        "pdf": str(pdf_out),
        "pngs": [str(p) for p in png_outs],
        "num_paginas": len(png_outs),
        "caracteres_ausentes": ausentes,
    }


from handwrite.renderer_patches import (
    _bezier_cubica,  # noqa: F401
    _compor_multiply_patch,
    _criar_patch_barra_fracao,
    _criar_patch_caixa_boxed,
    _criar_patch_delimitador_alto,
    _criar_patch_marca_texto,
    _criar_patch_radical_fallback,
    _criar_patch_rasura,
    _criar_patch_reticencias,
    _criar_patch_sublinhado,
    _criar_patch_vinculum_e_gancho,
    _detectar_ponta_superior_direita,
    _espessura_traco,
    _preparar_figura_para_multiply,
)
from handwrite.renderer_layout import (
    _compor_glifo,
    _contem_latex_nivel3,
    _estimar_largura_char,  # noqa: F401
    _estimar_largura_token,  # noqa: F401
    _ink_bbox_alpha,
    _item_is_blank_space,
    _merge_span_style,  # noqa: F401
    _normalizar_segmentos_em_blocos,  # noqa: F401
    _normalizar_segmentos_em_paragrafos,  # noqa: F401
    _preparar_linha_com_estilos_core,
    _parse_inner_styled_math,  # noqa: F401
    _preparar_blocos_documento,
    _quebrar_paragrafo,  # noqa: F401
    _quebrar_paragrafo_colorido,  # noqa: F401
    _quebrar_paragrafo_tokens,
    _render_decorations_runs,
    _resolver_char_token,
    _segmentar_stream_em_blocos,  # noqa: F401
    _tokenizar_styled_chars,
)
from handwrite.renderer_pdf_regions import (
    _compor_regiao_rgba_em_pagina,  # noqa: F401
    _derivar_subseed,
    renderizar_lista_pdf_regioes,  # noqa: F401
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Renderiza um texto UTF-8 usando os glifos manuscritos extraidos."
    )
    parser.add_argument(
        "--texto",
        required=True,
        help="Caminho para o arquivo .txt (UTF-8) de entrada.",
    )
    parser.add_argument(
        "--glifos",
        default="glifos",
        help="Pasta com os glifos extraidos e metadados.json (padrao: glifos).",
    )
    parser.add_argument(
        "--pauta",
        action="store_true",
        help="Gera fundo de folha pautada A4.",
    )
    parser.add_argument(
        "--pauta-mm",
        dest="pauta_mm",
        type=float,
        default=None,
        help="Espacamento da pauta A4 em milimetros reais (ex.: 6, 7, 8, 10).",
    )
    parser.add_argument(
        "--fundo",
        dest="fundo_personalizado",
        default=None,
        help="Caminho opcional para PDF ou imagem (PNG/JPG) de folha pautada.",
    )
    parser.add_argument(
        "--cor",
        default="#1A1A1A",
        help="Cor da tinta em hexadecimal (padrao: #1A1A1A).",
    )
    parser.add_argument(
        "--escala",
        type=float,
        default=0.5,
        help="Fator de escala dos glifos (padrao: 0.5).",
    )
    parser.add_argument(
        "--espacamento",
        type=float,
        default=1.0,
        help="Multiplicador de espacamento entre letras (padrao: 1.0).",
    )
    parser.add_argument(
        "--saida",
        default="saida/documento.pdf",
        help="Caminho de saida para PDF e/ou PNGs (padrao: saida/documento.pdf).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Semente opcional para reproducibilidade.",
    )
    parser.add_argument(
        "--latex",
        dest="latex",
        action="store_true",
        default=True,
        help="Interpreta comandos LaTeX ate o Nivel 3 (padrao: ativado).",
    )
    parser.add_argument(
        "--sem-latex",
        dest="latex",
        action="store_false",
        help="Desativa a interpretacao de comandos LaTeX.",
    )
    parser.add_argument(
        "--ritmo-humano",
        dest="ritmo_humano",
        action="store_true",
        default=True,
        help="Aplica variacao organica de margem, linha de base e pressao (padrao: ativado).",
    )
    parser.add_argument(
        "--sem-ritmo",
        dest="ritmo_humano",
        action="store_false",
        help="Desativa variacao organica de ritmo humano.",
    )
    parser.add_argument(
        "--escaneado",
        dest="modo_escaneado",
        action="store_true",
        default=False,
        help="Aplica acabamento visual de folha escaneada (papel off-white, textura e micro-rotacao).",
    )
    parser.add_argument(
        "--centralizar-equacoes",
        dest="centralizar_equacoes",
        action="store_true",
        default=True,
        help="Centraliza equacoes em bloco na largura util da pagina (padrao: ativado).",
    )
    parser.add_argument(
        "--sem-centralizar-equacoes",
        dest="centralizar_equacoes",
        action="store_false",
        help="Mantem equacoes em bloco alinhadas a esquerda.",
    )
    parser.add_argument(
        "--pular-primeira-linha",
        dest="pular_primeira_linha",
        action="store_true",
        default=False,
        help="Pula a primeira linha util em todas as paginas renderizadas.",
    )
    parser.add_argument(
        "--micro-variacao",
        dest="micro_variacao",
        type=float,
        default=MICRO_VARIACAO_DEFAULT,
        help="Intensidade da micro-variacao procedural nos glifos entre 0.0 e 1.0 (padrao: 0.5).",
    )
    parser.add_argument(
        "--pasta-imagens",
        dest="pasta_imagens",
        default=None,
        help="Diretorio permitido para resolver tags de bloco [img:nome_arquivo].",
    )
    parser.add_argument(
        "--pagina",
        dest="page_size_preset",
        default="original",
        choices=list(PAGE_SIZE_PRESETS.keys()),
        help="Preset de tamanho fisico da pagina (padrao: original).",
    )
    parser.add_argument(
        "--largura-mm",
        dest="page_width_mm",
        type=float,
        default=None,
        help="Largura personalizada da pagina em mm (usado com --pagina custom).",
    )
    parser.add_argument(
        "--altura-mm",
        dest="page_height_mm",
        type=float,
        default=None,
        help="Altura personalizada da pagina em mm (usado com --pagina custom).",
    )
    parser.add_argument(
        "--orientacao",
        dest="page_orientation",
        default="portrait",
        choices=list(PAGE_ORIENTATIONS),
        help="Orientacao da pagina: portrait ou landscape.",
    )
    parser.add_argument(
        "--ajuste-fundo",
        dest="page_fit_mode",
        default="contain",
        choices=list(PAGE_FIT_MODES),
        help="Modo de ajuste da folha de fundo: contain, cover ou stretch.",
    )
    parser.add_argument(
        "--qualidade",
        dest="export_quality",
        default="lossless",
        choices=list(EXPORT_QUALITY_PROFILES),
        help="Perfil de qualidade do PDF exportado: lossless, print_600, standard_300 ou web.",
    )
    args = parser.parse_args(argv)
    renderizar_texto(
        texto_path=args.texto,
        glifos_dir=args.glifos,
        saida_path=args.saida,
        pauta=args.pauta,
        cor=args.cor,
        escala=args.escala,
        espacamento=args.espacamento,
        seed=args.seed,
        latex=args.latex,
        ritmo_humano=args.ritmo_humano,
        modo_escaneado=args.modo_escaneado,
        centralizar_equacoes=args.centralizar_equacoes,
        pauta_mm=args.pauta_mm,
        fundo_personalizado=args.fundo_personalizado,
        pular_primeira_linha=args.pular_primeira_linha,
        micro_variacao=args.micro_variacao,
        pasta_imagens=args.pasta_imagens,
        page_size_preset=args.page_size_preset,
        page_width_mm=args.page_width_mm,
        page_height_mm=args.page_height_mm,
        page_orientation=args.page_orientation,
        page_fit_mode=args.page_fit_mode,
        export_quality=args.export_quality,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
