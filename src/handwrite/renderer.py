"""Renderizador de texto UTF-8 com glifos extraidos em paginas A4 (PNG e PDF)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib  # noqa: F401
import io  # noqa: F401
import json
import math
import random
import statistics
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2  # noqa: F401
import numpy as np
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader  # noqa: F401
from reportlab.pdfgen.canvas import Canvas

from handwrite.latex import (
    AlignedToken,
    BoxedToken,
    CasesToken,
    FractionToken,
    MatrixToken,
    RenderItem,
    RenderToken,
    SqrtToken,
    TallOpToken,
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
    ImageBlock,
    SpanStyle,  # noqa: F401
    StyledChar,
    apply_style_to_render_item,
    load_figure_image_from_value,
    parse_image_block_stream,  # noqa: F401
    parse_inline_spans,
    resolve_figure_in_dir,
    validate_figure_id,
)
from handwrite.paper import (
    DOCUMENT_EXPORT_DPI,
    ESCALA_PAUTA_REF,
    MARGIN_BOTTOM_PX,
    MARGIN_LEFT_PX,
    MARGIN_RIGHT_PX,
    MARGIN_TOP_PX,
    PAGE_H_PX,
    PAGE_W_PX,
    _carregar_fundo_personalizado,
    _criar_pagina_a4,
    abrir_documento_raster,  # noqa: F401
    detectar_pautas_regiao,  # noqa: F401
)
from handwrite.profiles import (
    _validate_finite_float,
    _validate_strict_int,
    is_unc_path,
)
from handwrite.projects import normalizar_regioes  # noqa: F401
from handwrite.scanner import _finalizar_pagina_escaneada
from handwrite.renderer_items import (
    RenderItemContext,
    _preparar_item,
)

MAX_RENDER_PAGES = 200

ALPHA_GAIN_LUT = [
    0 if v == 0 else min(255, int(round(((v / 255.0) ** 0.78) * 1.15 * 255.0)))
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
            with Image.open(img_path) as im:
                alpha = im.convert("RGBA").getchannel("A")
                alpha.load()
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
    *,
    _box_size: tuple[int, int] | None = None,
    _box_baselines: list[float] | None = None,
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
            _box_size=_box_size,
            _box_baselines=_box_baselines,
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
    _box_size: tuple[int, int] | None,
    _box_baselines: list[float] | None,
    _transparent_canvas: bool,
    _box_meta_out: dict[str, Any] | None,
    _recursos: dict[str, Any],
) -> tuple[list[Image.Image], list[str]]:

    box_mode = _box_size is not None
    blend_transparent = bool(modo_escaneado or _transparent_canvas)

    meta_can_w, meta_can_h = [
        int(v) for v in meta.get("canonical_size_px", [PAGE_W_PX, PAGE_H_PX])
    ]
    cell_height_px = float(meta.get("cell_height_px", 195.0))
    glyph_line_ref_px = max(24.0, cell_height_px * 0.92 * escala)

    fundo_base_img: Image.Image | None = None
    baselines_custom: list[float] | None = None

    if box_mode:
        assert _box_size is not None
        can_w = max(1, int(_box_size[0]))
        can_h = max(1, int(_box_size[1]))
        if pauta_mm is not None:
            if float(pauta_mm) <= 0:
                raise ValueError("pauta_mm deve ser maior que zero.")
            line_height_px = max(18.0, float(pauta_mm) * (PAGE_H_PX / 297.0))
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

        pad_x = min(14.0, can_w * 0.04)
        pad_top = min(8.0, can_h * 0.04)
        pad_bottom = min(6.0, can_h * 0.03)
        margin_left_x = pad_x
        usable_w = max(24.0, float(can_w) - 2.0 * pad_x)
        margin_top_px = pad_top
        margin_bottom_px = pad_bottom
        dpi_scale = 1.0
    else:
        can_w, can_h = meta_can_w, meta_can_h
        if pauta_mm is not None:
            if float(pauta_mm) <= 0:
                raise ValueError("pauta_mm deve ser maior que zero.")
            line_height_px = max(24.0, float(pauta_mm) * (can_h / 297.0))
        else:
            line_height_px = max(24.0, cell_height_px * 0.92 * ESCALA_PAUTA_REF)

        if fundo_personalizado is not None:
            fundo_base_img, baselines_custom, x_esq, x_dir = (
                _carregar_fundo_personalizado(
                    Path(fundo_personalizado),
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
            sx = can_w / float(PAGE_W_PX)
            sy = can_h / float(PAGE_H_PX)
            margin_left_x = float(x_esq)
            usable_w = max(100.0, float(x_dir) - float(x_esq))
        else:
            sx = can_w / float(PAGE_W_PX)
            sy = can_h / float(PAGE_H_PX)
            margin_left_x = float(MARGIN_LEFT_PX) * sx
            usable_w = max(
                100.0, float(can_w) - margin_left_x - float(MARGIN_RIGHT_PX) * sx
            )

        dpi_scale = sx
        margin_top_px = float(MARGIN_TOP_PX) * sy
        margin_bottom_px = float(MARGIN_BOTTOM_PX) * sy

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

    def _desenhar_ops(
        pagina: Image.Image,
        ops: list[tuple[Image.Image, float, float]],
        origin_x: float,
        origin_y: float,
    ) -> None:
        for img_op, rx, ry in ops:
            _compor_glifo(
                pagina,
                img_op,
                int(round(origin_x + rx)),
                int(round(origin_y + ry)),
            )

    def _nova_pagina() -> Image.Image:
        if blend_transparent:
            return Image.new("RGBA", (can_w, can_h), (0, 0, 0, 0))
        if fundo_base_img is not None:
            return fundo_base_img.convert("RGBA")
        return _criar_pagina_a4(pauta, first_baseline_y, line_height_px, can_w, can_h)

    paginas: list[Image.Image] = [_nova_pagina()]
    _recursos["paginas"] = paginas
    baseline_y = start_baseline_y
    linha_idx = start_linha_idx
    margem_drift = rng.uniform(-3.0, 3.0) * dpi_scale if ritmo_humano else 0.0
    box_overflow = False
    box_max_y_ink = 0.0
    box_max_x_ink = 0.0

    def _baseline_em_idx(idx_b: int) -> float:
        assert baselines_custom is not None
        if idx_b < len(baselines_custom):
            return baselines_custom[idx_b]
        extra = idx_b - (len(baselines_custom) - 1)
        return baselines_custom[-1] + extra * line_height_px

    def _registrar_extents_linha(
        linha_meta_ext: list[
            tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
        ],
        ref_y_ext: float,
        line_max_y_ext: float,
        *,
        is_non_empty: bool,
        wave_amp_ext: float = 0.0,
        wave_phase_ext: float = 0.0,
        wave_freq_ext: float = 0.0,
        deco_extents: list[tuple[float, float, float, float]] | None = None,
    ) -> None:
        nonlocal box_overflow, box_max_y_ink, box_max_x_ink
        if not box_mode or not is_non_empty:
            return

        def _onda_em_ext(x_val: float) -> float:
            if wave_amp_ext <= 0.0:
                return 0.0
            return wave_amp_ext * math.sin(
                (x_val - margin_left_x) * wave_freq_ext + wave_phase_ext
            )

        min_x_line: float | None = None
        min_y_line: float | None = None
        max_x_line: float | None = None
        max_y_line: float | None = None

        def _incluir_bbox(bx0: float, by0: float, bx1: float, by1: float) -> None:
            nonlocal min_x_line, min_y_line, max_x_line, max_y_line
            min_x_line = bx0 if min_x_line is None else min(min_x_line, bx0)
            min_y_line = by0 if min_y_line is None else min(min_y_line, by0)
            max_x_line = bx1 if max_x_line is None else max(max_x_line, bx1)
            max_y_line = by1 if max_y_line is None else max(max_y_line, by1)

        for tok_e, gx_e, adv_e, i_ops_e in linha_meta_ext:
            onda_g = _onda_em_ext(gx_e)
            if i_ops_e:
                for im_op_e, rx_e, ry_e in i_ops_e:
                    bx0 = gx_e + rx_e
                    by0 = ref_y_ext + onda_g + ry_e
                    _incluir_bbox(bx0, by0, bx0 + im_op_e.width, by0 + im_op_e.height)
            elif not _item_is_blank_space(tok_e):
                _incluir_bbox(
                    gx_e, ref_y_ext + onda_g, gx_e + adv_e, ref_y_ext + onda_g
                )

        if deco_extents:
            for dx0, dy0, dx1, dy1 in deco_extents:
                _incluir_bbox(dx0, dy0, dx1, dy1)

        if (
            min_x_line is None
            or min_y_line is None
            or max_x_line is None
            or max_y_line is None
        ):
            max_y_line = ref_y_ext + line_max_y_ext
            min_x_line = 0.0
            min_y_line = ref_y_ext
            max_x_line = 0.0

        box_max_y_ink = max(box_max_y_ink, max_y_line)
        box_max_x_ink = max(box_max_x_ink, max_x_line)
        if (
            ref_y_ext > float(can_h)
            or max_y_line > float(can_h) + 1.0
            or max_x_line > float(can_w) + 1.0
            or min_x_line < -1.0
            or min_y_line < -1.0
        ):
            box_overflow = True

    def _iniciar_nova_pagina() -> bool:
        nonlocal baseline_y, linha_idx, margem_drift
        if max_paginas is not None and len(paginas) >= max_paginas:
            if info_out is not None:
                info_out["truncated"] = True
            return False
        paginas.append(_nova_pagina())
        baseline_y = start_baseline_y
        linha_idx = start_linha_idx
        margem_drift = rng.uniform(-3.0, 3.0) * dpi_scale if ritmo_humano else 0.0
        return True

    def _preparar_linha_com_estilos(
        linha_itens: list[RenderItem],
        eh_bloco_flag: bool,
        escala_linha: float,
        *,
        forcar_centralizar: bool = False,
    ) -> tuple[
        list[tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]],
        float,
        float,
        float,
        float,
        float,
        float,
    ]:
        nonlocal margem_drift
        prepared, margem_drift = _preparar_linha_com_estilos_core(
            linha_itens,
            eh_bloco_flag,
            escala_linha,
            forcar_centralizar=forcar_centralizar,
            margin_left_x=margin_left_x,
            usable_w=usable_w,
            centralizar_equacoes=centralizar_equacoes,
            dpi_scale=dpi_scale,
            ritmo_humano=ritmo_humano,
            rng=rng,
            margem_drift=margem_drift,
            _preparar_item=lambda *args, **kwargs: _preparar_item(
                item_ctx, *args, **kwargs
            ),
        )
        return prepared

    def _compor_linha_preparada(
        pagina_alvo: Image.Image,
        linha_meta: list[
            tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
        ],
        wave_amp_local: float,
        wave_phase_local: float,
        wave_freq_local: float,
        ref_origin_y_val: float,
        escala_linha: float,
        *,
        eh_bloco_flag: bool = False,
    ) -> list[tuple[float, float, float, float]]:
        def _onda_em(x_val: float) -> float:
            if wave_amp_local <= 0.0:
                return 0.0
            return wave_amp_local * math.sin(
                (x_val - margin_left_x) * wave_freq_local + wave_phase_local
            )

        rel_baseline_eq = (
            (0.27 * line_height_px * (escala_linha / escala)) if eh_bloco_flag else 0.0
        )
        deco_extents: list[tuple[float, float, float, float]] = []

        # Camada 1: Marca-texto translúcido (atras dos glifos)
        hl_runs = _render_decorations_runs(
            linha_meta,
            lambda tok: getattr(tok, "highlight_rgb", None) is not None,
            lambda tok: getattr(tok, "highlight_rgb", None),
        )
        for hl_rgb, hx0, hx1, h_min_y, h_max_y in hl_runs:
            if hl_rgb is None or hx1 <= hx0:
                continue
            band_top = min(
                h_min_y - 2.0 * dpi_scale,
                rel_baseline_eq - cell_height_px * 0.44 * escala_linha,
            )
            band_bot = max(
                h_max_y + 1.0 * dpi_scale,
                rel_baseline_eq + cell_height_px * 0.08 * escala_linha,
            )
            band_h = max(16.0, band_bot - band_top)
            rgb_u8, alpha_u8, h_ox, h_oy = _criar_patch_marca_texto(
                hx1 - hx0,
                band_h,
                hl_rgb,
                escala_linha,
                rng,
                ritmo_humano=ritmo_humano,
            )
            onda_mid = _onda_em((hx0 + hx1) * 0.5)
            dest_hx = int(round(hx0 + h_ox))
            dest_hy = int(round(ref_origin_y_val + onda_mid + band_top + h_oy))
            if box_mode:
                hb = _ink_bbox_alpha(alpha_u8, dest_hx, dest_hy)
                if hb is not None:
                    deco_extents.append(hb)
            _compor_multiply_patch(
                pagina_alvo,
                rgb_u8,
                alpha_u8,
                dest_hx,
                dest_hy,
                modo_escaneado=blend_transparent,
            )

        # Camada 2: Glifos manuscritos
        for _, gx, _, i_ops in linha_meta:
            if i_ops:
                _desenhar_ops(pagina_alvo, i_ops, gx, ref_origin_y_val + _onda_em(gx))

        # Camada 3: Sublinhado ondulado [u] e rasura manual [s]
        ul_runs = _render_decorations_runs(
            linha_meta,
            lambda tok: bool(getattr(tok, "underline", False)),
            lambda tok: tok.rgb,
        )
        ul_offset_y = rel_baseline_eq + max(
            5.0 * dpi_scale, cell_height_px * 0.09 * escala_linha
        )
        for u_rgb, ux0, ux1, _, u_max_y in ul_runs:
            if ux1 <= ux0:
                continue
            u_y = max(ul_offset_y, u_max_y + 3.0 * dpi_scale)
            u_patch, u_ox, u_oy = _criar_patch_sublinhado(
                ux1 - ux0,
                u_rgb,
                escala_linha,
                rng,
                ritmo_humano=ritmo_humano,
            )
            onda_mid = _onda_em((ux0 + ux1) * 0.5)
            dest_ux = int(round(ux0 + u_ox))
            dest_uy = int(round(ref_origin_y_val + onda_mid + u_y + u_oy))
            if box_mode:
                ub = _ink_bbox_alpha(
                    np.asarray(u_patch.getchannel("A")), dest_ux, dest_uy
                )
                if ub is not None:
                    deco_extents.append(ub)
            _compor_glifo(
                pagina_alvo,
                u_patch,
                dest_ux,
                dest_uy,
            )

        st_runs = _render_decorations_runs(
            linha_meta,
            lambda tok: bool(getattr(tok, "strikethrough", False)),
            lambda tok: tok.rgb,
        )
        for s_rgb, sx0, sx1, s_min_y, s_max_y in st_runs:
            if sx1 <= sx0:
                continue
            run_tokens = [
                tok
                for tok, cx, adv, ops in linha_meta
                if bool(getattr(tok, "strikethrough", False))
                and not _item_is_blank_space(tok)
                and tok.rgb == s_rgb
                and ops
                and (cx + max(adv, 1.0)) >= (sx0 - 1.0)
                and cx <= (sx1 + 1.0)
            ]
            has_tall_token = any(
                isinstance(
                    tok,
                    (
                        FractionToken,
                        TallOpToken,
                        SqrtToken,
                        MatrixToken,
                        CasesToken,
                        AlignedToken,
                        BoxedToken,
                    ),
                )
                or (
                    isinstance(tok, RenderToken)
                    and tok.alinhar_centro
                    and tok.escala_mult > 1.0
                )
                for tok in run_tokens
            )
            is_tall_span = (s_max_y - s_min_y) > cell_height_px * 0.72 * escala_linha
            if (eh_bloco_flag or has_tall_token or is_tall_span) and s_max_y > s_min_y:
                st_offset_y = (s_min_y + s_max_y) * 0.5
            else:
                token_tops = [
                    -min(ry for _, _, ry in ops)
                    for tok, cx, adv, ops in linha_meta
                    if bool(getattr(tok, "strikethrough", False))
                    and not _item_is_blank_space(tok)
                    and tok.rgb == s_rgb
                    and ops
                    and (cx + max(adv, 1.0)) >= (sx0 - 1.0)
                    and cx <= (sx1 + 1.0)
                    and min(ry for _, _, ry in ops) < 0.0
                ]
                if token_tops:
                    ref_h = float(statistics.median(token_tops))
                    st_offset_y = -max(
                        3.0 * dpi_scale,
                        min(ref_h * 0.38, cell_height_px * 0.20 * escala_linha),
                    )
                elif s_min_y < -2.0:
                    st_offset_y = -max(
                        3.0 * dpi_scale,
                        min((-s_min_y) * 0.35, cell_height_px * 0.20 * escala_linha),
                    )
                else:
                    st_offset_y = -cell_height_px * 0.13 * escala_linha
            s_patch, s_ox, s_oy = _criar_patch_rasura(
                sx1 - sx0,
                s_rgb,
                escala_linha,
                rng,
                ritmo_humano=ritmo_humano,
            )
            onda_mid = _onda_em((sx0 + sx1) * 0.5)
            dest_sx = int(round(sx0 + s_ox))
            dest_sy = int(round(ref_origin_y_val + onda_mid + st_offset_y + s_oy))
            if box_mode:
                sb = _ink_bbox_alpha(
                    np.asarray(s_patch.getchannel("A")), dest_sx, dest_sy
                )
                if sb is not None:
                    deco_extents.append(sb)
            _compor_glifo(
                pagina_alvo,
                s_patch,
                dest_sx,
                dest_sy,
            )
        return deco_extents

    def _desenhar_linha_com_estilos(
        pagina_alvo: Image.Image,
        linha_itens: list[RenderItem],
        eh_bloco_flag: bool,
        ref_origin_y_val: float,
        escala_linha: float,
        *,
        forcar_centralizar: bool = False,
    ) -> None:
        (
            linha_meta,
            wave_amp_local,
            wave_phase_local,
            wave_freq_local,
            _,
            _,
            _,
        ) = _preparar_linha_com_estilos(
            linha_itens,
            eh_bloco_flag,
            escala_linha,
            forcar_centralizar=forcar_centralizar,
        )
        _compor_linha_preparada(
            pagina_alvo,
            linha_meta,
            wave_amp_local,
            wave_phase_local,
            wave_freq_local,
            ref_origin_y_val,
            escala_linha,
            eh_bloco_flag=eh_bloco_flag,
        )

    for tipo_linha, conteudo_linha in linhas_render:
        if tipo_linha == "image":
            img_block: ImageBlock = conteudo_linha
            raw_fig = _carregar_imagem_figura(
                img_block.image_id, figuras_map, pasta_imagens_eff
            )
            if raw_fig is None:
                continue
            try:
                prep_fig = _preparar_figura_para_multiply(raw_fig)
            finally:
                raw_fig.close()

            try:
                has_caption = bool(img_block.caption or img_block.caption_styled)
                cap_escala = max(0.10, escala * 0.85)
                cap_lines: list[list[RenderItem]] = []
                if has_caption:
                    if img_block.caption_styled:
                        cap_styled = list(img_block.caption_styled)
                    else:
                        assert img_block.caption is not None
                        cap_stream = [
                            (ch, img_block.caption_rgb) for ch in img_block.caption
                        ]
                        cap_styled = parse_inline_spans(cap_stream, latex=latex)
                    cap_tokens = _tokenizar_styled_chars(
                        cap_styled, bloco=False, latex=latex
                    )
                    if box_mode:
                        cap_scale_rel = cap_escala / escala
                        cap_lines = _quebrar_paragrafo_tokens(
                            cap_tokens,
                            usable_w,
                            cache,
                            cap_escala,
                            space_w * cap_scale_rel,
                            fallback_w * cap_scale_rel,
                            base_tracking * cap_scale_rel,
                            img_block.caption_rgb,
                        )
                    else:
                        cap_lines = [cap_tokens]

                pad_after = max(6.0 * dpi_scale, line_height_px * 0.25)
                page_bottom_limit = can_h - margin_bottom_px + line_height_px * 0.15
                caption_reserve = (
                    (
                        (len(cap_lines) * line_height_px + pad_after)
                        if box_mode
                        else (line_height_px * 1.15)
                    )
                    if cap_lines
                    else 0.0
                )

                if baselines_custom is not None:
                    at_top = linha_idx <= start_linha_idx
                    cur_base = (
                        _baseline_em_idx(linha_idx)
                        if (box_mode and baselines_custom)
                        else (
                            baselines_custom[min(linha_idx, len(baselines_custom) - 1)]
                            if baselines_custom
                            else start_baseline_y
                        )
                    )
                else:
                    at_top = baseline_y <= start_baseline_y + 1e-3
                    cur_base = baseline_y

                if box_mode:
                    fig_top = max(margin_top_px, cur_base - line_height_px * 0.75)
                    box_inner_h = max(
                        24.0, float(can_h) - margin_top_px - margin_bottom_px
                    )
                    max_fig_h = min(
                        box_inner_h,
                        max(
                            24.0,
                            float(can_h) - margin_bottom_px - fig_top - caption_reserve,
                        ),
                    )
                else:
                    top_of_page_y = start_baseline_y - line_height_px * 0.75
                    fig_top = cur_base - line_height_px * 0.75
                    max_fig_h = max(
                        line_height_px * 1.5,
                        page_bottom_limit - top_of_page_y - caption_reserve,
                    )

                max_fig_w = max(40.0, usable_w * img_block.width_ratio)
                scale_fig = min(
                    max_fig_w / float(max(1, prep_fig.width)),
                    max_fig_h / float(max(1, prep_fig.height)),
                )
                fig_w = max(1, int(round(prep_fig.width * scale_fig)))
                fig_h = max(1, int(round(prep_fig.height * scale_fig)))

                available_h = page_bottom_limit - fig_top - caption_reserve
                if not box_mode and not at_top and fig_h > available_h:
                    if not _iniciar_nova_pagina():
                        break
                    cur_base = (
                        baselines_custom[start_linha_idx]
                        if baselines_custom is not None
                        else start_baseline_y
                    )
                    fig_top = cur_base - line_height_px * 0.75

                if prep_fig.size != (fig_w, fig_h):
                    fig_resized = prep_fig.resize(
                        (fig_w, fig_h), resample=Image.Resampling.LANCZOS
                    )
                else:
                    fig_resized = prep_fig

                try:
                    dest_x = int(round(margin_left_x + (usable_w - fig_w) / 2.0))
                    dest_y = int(round(fig_top))
                    _compor_multiply_patch(
                        paginas[-1],
                        np.asarray(fig_resized, dtype=np.uint8),
                        255,
                        dest_x,
                        dest_y,
                        modo_escaneado=blend_transparent,
                    )
                    if box_mode:
                        box_max_y_ink = max(box_max_y_ink, float(dest_y + fig_h))
                        box_max_x_ink = max(box_max_x_ink, float(dest_x + fig_w))
                        if (
                            dest_x < -1
                            or dest_y < -1
                            or float(dest_x + fig_w) > float(can_w) + 1.0
                            or float(dest_y + fig_h) > float(can_h) + 1.0
                        ):
                            box_overflow = True
                finally:
                    if fig_resized is not prep_fig:
                        fig_resized.close()
            finally:
                prep_fig.close()

            fig_bottom = fig_top + fig_h
            target_next_y = fig_bottom + pad_after

            if baselines_custom is not None:
                while (
                    box_mode or linha_idx < len(baselines_custom)
                ) and _baseline_em_idx(
                    linha_idx
                ) - line_height_px * 0.55 < target_next_y:
                    linha_idx += 1
            else:
                while baseline_y - line_height_px * 0.55 < target_next_y:
                    baseline_y += line_height_px

            if cap_lines:
                if box_mode:
                    for cap_i, cap_line in enumerate(cap_lines):
                        (
                            cap_meta,
                            cap_wave_amp,
                            cap_wave_phase,
                            cap_wave_freq,
                            cap_min_y,
                            cap_max_y,
                            _,
                        ) = _preparar_linha_com_estilos(
                            cap_line, False, cap_escala, forcar_centralizar=True
                        )
                        cap_has_content = any(
                            not _item_is_blank_space(t) for t, _, _, _ in cap_meta
                        )
                        if baselines_custom is not None:
                            cap_base_y = _baseline_em_idx(linha_idx)
                        else:
                            cap_base_y = baseline_y
                        if cap_i == 0 and (cap_base_y + cap_min_y) < target_next_y:
                            delta_cap = target_next_y - (cap_base_y + cap_min_y)
                            cap_base_y += delta_cap
                            if baselines_custom is None:
                                baseline_y += delta_cap
                            else:
                                while _baseline_em_idx(linha_idx) < cap_base_y:
                                    linha_idx += 1
                        cap_decos = _compor_linha_preparada(
                            paginas[-1],
                            cap_meta,
                            cap_wave_amp,
                            cap_wave_phase,
                            cap_wave_freq,
                            cap_base_y,
                            cap_escala,
                            eh_bloco_flag=False,
                        )
                        _registrar_extents_linha(
                            cap_meta,
                            cap_base_y,
                            cap_max_y,
                            is_non_empty=cap_has_content,
                            wave_amp_ext=cap_wave_amp,
                            wave_phase_ext=cap_wave_phase,
                            wave_freq_ext=cap_wave_freq,
                            deco_extents=cap_decos,
                        )
                        if baselines_custom is not None:
                            linha_idx += 1
                        else:
                            baseline_y += line_height_px
                else:
                    cap_tokens = cap_lines[0]
                    if baselines_custom is not None:
                        if linha_idx < len(baselines_custom):
                            cap_base_y = baselines_custom[linha_idx]
                            linha_idx += 1
                        else:
                            cap_base_y = min(
                                can_h - margin_bottom_px,
                                fig_bottom + line_height_px * 0.82,
                            )
                    else:
                        cap_base_y = baseline_y
                        baseline_y += line_height_px
                    _desenhar_linha_com_estilos(
                        paginas[-1],
                        cap_tokens,
                        False,
                        cap_base_y,
                        cap_escala,
                        forcar_centralizar=True,
                    )
            continue

        eh_bloco = tipo_linha == "equation"
        linha = conteudo_linha
        if box_mode:
            precisa_quebra = False
        elif baselines_custom is not None:
            precisa_quebra = linha_idx > start_linha_idx and (
                linha_idx >= len(baselines_custom)
                or (eh_bloco and (linha_idx + 1 >= len(baselines_custom)))
            )
        else:
            precisa_quebra = baseline_y > start_baseline_y and (
                baseline_y > can_h - margin_bottom_px
                or (
                    eh_bloco
                    and (baseline_y + line_height_px > can_h - margin_bottom_px)
                )
            )
        if precisa_quebra:
            if not _iniciar_nova_pagina():
                break

        if not _contem_latex_nivel3(linha):
            pagina_atual = paginas[-1]
            if baselines_custom is not None:
                if box_mode:
                    base_atual = _baseline_em_idx(linha_idx)
                    gap_bloco = (
                        (baselines_custom[linha_idx + 1] - base_atual)
                        if (eh_bloco and (linha_idx + 1 < len(baselines_custom)))
                        else line_height_px
                    )
                    ref_origin_y = (
                        base_atual + 0.54 * gap_bloco if eh_bloco else base_atual
                    )
                else:
                    idx_base = min(linha_idx, len(baselines_custom) - 1)
                    base_atual = baselines_custom[idx_base]
                    if eh_bloco:
                        gap_bloco = (
                            baselines_custom[idx_base + 1] - base_atual
                            if (idx_base + 1 < len(baselines_custom))
                            else line_height_px
                        )
                        ref_origin_y = base_atual + 0.54 * gap_bloco
                    else:
                        ref_origin_y = base_atual
            else:
                ref_origin_y = (
                    baseline_y + 0.54 * line_height_px if eh_bloco else baseline_y
                )

            if box_mode:
                (
                    linha_meta_box,
                    wave_amp_box,
                    wave_phase_box,
                    wave_freq_box,
                    l_min_y_box,
                    l_max_y_box,
                    _,
                ) = _preparar_linha_com_estilos(linha, eh_bloco, escala)
                has_content_box = any(
                    not _item_is_blank_space(t) for t, _, _, _ in linha_meta_box
                )
                if (
                    has_content_box
                    and baselines_custom is None
                    and baseline_y <= start_baseline_y + 1e-3
                    and (ref_origin_y + l_min_y_box) < margin_top_px
                ):
                    new_ref_origin_y = max(ref_origin_y, margin_top_px - l_min_y_box)
                    baseline_y += new_ref_origin_y - ref_origin_y
                    ref_origin_y = new_ref_origin_y
                decos_box = _compor_linha_preparada(
                    pagina_atual,
                    linha_meta_box,
                    wave_amp_box,
                    wave_phase_box,
                    wave_freq_box,
                    ref_origin_y,
                    escala,
                    eh_bloco_flag=eh_bloco,
                )
                _registrar_extents_linha(
                    linha_meta_box,
                    ref_origin_y,
                    l_max_y_box,
                    is_non_empty=has_content_box,
                    wave_amp_ext=wave_amp_box,
                    wave_phase_ext=wave_phase_box,
                    wave_freq_ext=wave_freq_box,
                    deco_extents=decos_box,
                )
            else:
                _desenhar_linha_com_estilos(
                    pagina_atual, linha, eh_bloco, ref_origin_y, escala
                )

            if baselines_custom is not None:
                linha_idx += 2 if eh_bloco else 1
            else:
                baseline_y += (2.0 * line_height_px) if eh_bloco else line_height_px
            continue

        # Caminho LaTeX Nivel 3: mede altura real, evita cortar bloco na quebra de pagina
        (
            linha_meta_l3,
            wave_amp_l3,
            wave_phase_l3,
            wave_freq_l3,
            l3_min_y,
            l3_max_y,
            _,
        ) = _preparar_linha_com_estilos(linha, eh_bloco, escala)

        def _calc_ref_y_l3(
            cur_linha_idx: int = linha_idx,
            cur_baseline_y: float = baseline_y,
            is_bloco: bool = eh_bloco,
            min_y_val: float = l3_min_y,
        ) -> tuple[float, float, bool]:
            if baselines_custom is not None:
                at_top_l = cur_linha_idx <= start_linha_idx
                if box_mode:
                    cur_b = (
                        _baseline_em_idx(cur_linha_idx)
                        if baselines_custom
                        else start_baseline_y
                    )
                    gap_b = (
                        (baselines_custom[cur_linha_idx + 1] - cur_b)
                        if (cur_linha_idx + 1 < len(baselines_custom))
                        else line_height_px
                    )
                else:
                    idx_b = min(cur_linha_idx, len(baselines_custom) - 1)
                    cur_b = (
                        baselines_custom[idx_b]
                        if baselines_custom
                        else start_baseline_y
                    )
                    gap_b = (
                        baselines_custom[idx_b + 1] - cur_b
                        if (idx_b + 1 < len(baselines_custom))
                        else line_height_px
                    )
                if is_bloco:
                    def_ref = cur_b + 0.54 * gap_b
                else:
                    def_ref = cur_b
            else:
                at_top_l = cur_baseline_y <= start_baseline_y + 1e-3
                cur_b = cur_baseline_y
                def_ref = (
                    (cur_baseline_y + 0.54 * line_height_px)
                    if is_bloco
                    else cur_baseline_y
                )
            cur_top_limit = (
                margin_top_px
                if (box_mode and at_top_l)
                else (cur_b - 0.72 * line_height_px)
            )
            ref_y_l = max(def_ref, cur_top_limit - min_y_val)
            return ref_y_l, cur_b, at_top_l

        page_bottom_l3 = can_h - margin_bottom_px + line_height_px * 0.15
        ref_origin_y, _cur_b_l3, at_top_l3 = _calc_ref_y_l3()
        block_bottom_y = ref_origin_y + l3_max_y

        if not box_mode and not at_top_l3 and block_bottom_y > page_bottom_l3:
            if not _iniciar_nova_pagina():
                break
            ref_origin_y, _cur_b_l3, _ = _calc_ref_y_l3(linha_idx, baseline_y)
            block_bottom_y = ref_origin_y + l3_max_y

        decos_l3 = _compor_linha_preparada(
            paginas[-1],
            linha_meta_l3,
            wave_amp_l3,
            wave_phase_l3,
            wave_freq_l3,
            ref_origin_y,
            escala,
            eh_bloco_flag=eh_bloco,
        )
        if box_mode:
            has_content_l3 = any(
                not _item_is_blank_space(t) for t, _, _, _ in linha_meta_l3
            )
            _registrar_extents_linha(
                linha_meta_l3,
                ref_origin_y,
                l3_max_y,
                is_non_empty=has_content_l3,
                wave_amp_ext=wave_amp_l3,
                wave_phase_ext=wave_phase_l3,
                wave_freq_ext=wave_freq_l3,
                deco_extents=decos_l3,
            )

        pad_after_l3 = max(6.0 * dpi_scale, line_height_px * 0.25)
        target_next_y_l3 = block_bottom_y + pad_after_l3
        min_step_l3 = 2 if eh_bloco else 1
        if baselines_custom is not None:
            linha_idx += min_step_l3
            while (box_mode or linha_idx < len(baselines_custom)) and _baseline_em_idx(
                linha_idx
            ) - 0.72 * line_height_px < target_next_y_l3:
                linha_idx += 1
        else:
            baseline_y += min_step_l3 * line_height_px
            while baseline_y - 0.72 * line_height_px < target_next_y_l3:
                baseline_y += line_height_px

    if info_out is not None:
        info_out.setdefault("truncated", False)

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
) -> dict[str, Any]:
    """Renderiza arquivo .txt UTF-8 (ou segmentos coloridos) para PNGs e PDF A4."""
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
            micro_variacao=micro_variacao,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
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
            micro_variacao=micro_variacao,
            figuras=figuras,
            pasta_imagens=pasta_imagens,
        )

    pdf_out, png_outs = _resolver_caminhos_saida(saida_path, len(paginas))
    page_sizes_pt: list[tuple[float, float]] = []
    try:
        for pagina_img, png_path in zip(paginas, png_outs, strict=False):
            pw, ph = pagina_img.size
            if (pw, ph) == (PAGE_W_PX, PAGE_H_PX):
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

    pdf = Canvas(str(pdf_out), pagesize=page_sizes_pt[0] if page_sizes_pt else A4)
    pdf.setTitle("handwrite-py - Texto renderizado")
    for png_path, (pg_w_pt, pg_h_pt) in zip(png_outs, page_sizes_pt, strict=False):
        pdf.setPageSize((pg_w_pt, pg_h_pt))
        pdf.drawImage(str(png_path), 0, 0, width=pg_w_pt, height=pg_h_pt)
        pdf.showPage()
    pdf.save()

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
        help="Interpreta comandos LaTeX Niveis 1 e 2 (padrao: ativado).",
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
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
