"""Renderizador de texto UTF-8 com glifos extraidos em paginas A4 (PNG e PDF)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import random
import statistics
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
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
    _LATEX_LEVEL3_ENVS,
    _OPERADORES_ALTOS,
    _contem_elemento_alto,
    _eh_escapado_stream,
    _encontrar_fechamento_delimitador,
    _encontrar_fechamento_dolar_simples,
    _encontrar_fim_ambiente,
    _ler_colchetes_opcional,
    _ler_comando_ambiente,
    tokenizar_latex_paragrafo,
)
from handwrite.markup import (
    DEFAULT_SPAN_STYLE,
    ImageBlock,
    SpanStyle,
    StyledChar,
    apply_style_to_render_item,
    load_figure_image_from_value,
    parse_image_block_line,
    parse_image_block_stream,
    parse_inline_spans,
    resolve_figure_in_dir,
    split_styled_runs,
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
    abrir_documento_raster,
    detectar_pautas_regiao,
    inspecionar_documento_paginas,
    rasterizar_pagina_documento,
)
from handwrite.profiles import (
    _validate_finite_float,
    _validate_strict_int,
    is_unc_path,
)
from handwrite.projects import normalizar_regioes
from handwrite.scanner import _finalizar_pagina_escaneada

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
        raise FileNotFoundError(f"Arquivo metadados.json nao encontrado em: {glifos_dir}")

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


def _compor_multiply_patch(
    pagina: Image.Image,
    patch_rgb_u8: np.ndarray,
    patch_alpha_u8: np.ndarray | int,
    dest_x: int,
    dest_y: int,
    *,
    modo_escaneado: bool = False,
) -> None:
    """Compoe patch RGB em modo multiply respeitando os limites da pagina."""
    pw, ph = pagina.size
    gh, gw = patch_rgb_u8.shape[:2]

    x0 = max(0, dest_x)
    y0 = max(0, dest_y)
    x1 = min(pw, dest_x + gw)
    y1 = min(ph, dest_y + gh)
    if x0 >= x1 or y0 >= y1:
        return

    sx0 = x0 - dest_x
    sy0 = y0 - dest_y
    sx1 = x1 - dest_x
    sy1 = y1 - dest_y

    src_rgb = patch_rgb_u8[sy0:sy1, sx0:sx1, :3].astype(np.float32) / 255.0
    if isinstance(patch_alpha_u8, np.ndarray):
        src_a = patch_alpha_u8[sy0:sy1, sx0:sx1].astype(np.float32) / 255.0
        if src_a.ndim == 2:
            src_a = src_a[:, :, None]
    else:
        src_a = np.full(
            (y1 - y0, x1 - x0, 1),
            max(0.0, min(255.0, float(patch_alpha_u8))) / 255.0,
            dtype=np.float32,
        )

    bg_crop = pagina.crop((x0, y0, x1, y1))
    bg_arr = np.asarray(bg_crop, dtype=np.float32) / 255.0
    bg_rgb = bg_arr[:, :, :3]
    bg_a = bg_arr[:, :, 3:4]

    if modo_escaneado:
        abs_bg = bg_a * (1.0 - bg_rgb)
        abs_src = src_a * (1.0 - src_rgb)
        transmittance = (1.0 - abs_bg) * (1.0 - abs_src)
        abs_out = np.clip(1.0 - transmittance, 0.0, 1.0)
        out_a = abs_out.max(axis=2, keepdims=True)
        safe_a = np.where(out_a > 1e-6, out_a, 1.0)
        out_rgb = np.where(out_a > 1e-6, 1.0 - (abs_out / safe_a), 1.0)
        out_rgba = np.concatenate(
            [np.clip(out_rgb, 0.0, 1.0), np.clip(out_a, 0.0, 1.0)], axis=2
        )
    else:
        out_rgb = bg_rgb * (1.0 - src_a * (1.0 - src_rgb))
        out_a = np.ones((y1 - y0, x1 - x0, 1), dtype=np.float32)
        out_rgba = np.concatenate([np.clip(out_rgb, 0.0, 1.0), out_a], axis=2)

    out_u8 = np.clip(np.rint(out_rgba * 255.0), 0, 255).astype(np.uint8)
    pagina.paste(Image.fromarray(out_u8, mode="RGBA"), (x0, y0))


def _preparar_figura_para_multiply(im: Image.Image) -> Image.Image:
    """Achata alfa sobre branco e clareia suavemente fundos quase-brancos."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        fundo_branco = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        flat = Image.alpha_composite(fundo_branco, rgba).convert("RGB")
        rgba.close()
        fundo_branco.close()
    else:
        flat = im.convert("RGB")

    arr = np.asarray(flat, dtype=np.float32)
    flat.close()
    min_ch = arr.min(axis=2)
    max_ch = arr.max(axis=2)
    chroma = max_ch - min_ch
    # Clareamento suave somente para pixels quase-brancos e neutros (fundo de grafico/scan)
    t_lum = np.clip((min_ch - 226.0) / 24.0, 0.0, 1.0)
    t_neutral = np.clip((22.0 - chroma) / 14.0, 0.0, 1.0)
    whiten = (t_lum * t_neutral)[:, :, None]
    out = arr + (255.0 - arr) * whiten
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), mode="RGB")


def _criar_patch_marca_texto(
    largura_util: float,
    altura_banda: float,
    hl_rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Cria patch RGB/alfa organico de marca-texto com pontas chanfradas."""
    pad_x = max(8, int(round(14.0 * escala)))
    pad_y = max(4, int(round(5.0 * escala)))
    body_w = max(8, int(math.ceil(largura_util)))
    body_h = max(14, int(math.ceil(altura_banda)))
    total_w = body_w + 2 * pad_x
    total_h = body_h + 2 * pad_y

    xs = np.arange(total_w, dtype=np.float32)
    ys = np.arange(total_h, dtype=np.float32)[:, None]

    if ritmo_humano:
        fase_top = rng.uniform(0.0, math.tau)
        fase_bot = rng.uniform(0.0, math.tau)
        freq = rng.uniform(0.025, 0.055)
        amp_edge = min(2.2, 2.6 * escala)
        inclinacao = rng.uniform(-1.0, 1.0) * min(1.8, 2.0 * escala)
        t_norm = xs / max(1.0, float(total_w - 1))
        wave_top = amp_edge * np.sin(xs * freq + fase_top) + (t_norm - 0.5) * inclinacao
        wave_bot = amp_edge * np.sin(xs * (freq * 1.15) + fase_bot) + (t_norm - 0.5) * inclinacao
        dens_wave = 0.94 + 0.06 * np.sin(xs * rng.uniform(0.03, 0.07) + fase_top)
        slant = rng.uniform(0.11, 0.19) * body_h
    else:
        wave_top = np.zeros_like(xs)
        wave_bot = np.zeros_like(xs)
        dens_wave = np.ones_like(xs)
        slant = 0.15 * body_h

    slant = min(slant, pad_x * 1.1, body_w * 0.20)
    y_top = float(pad_y) + wave_top
    y_bot = float(pad_y + body_h) + wave_bot
    v_frac = np.clip((ys - float(pad_y)) / max(1.0, float(body_h)), 0.0, 1.0)

    # Pontas levemente chanfradas (tipica ponta biselada de marca-texto)
    x_left = (pad_x * 0.45) + (1.0 - v_frac) * slant
    x_right = (total_w - pad_x * 0.45) - v_frac * slant

    cov_y = np.clip(np.minimum(ys - y_top[None, :], y_bot[None, :] - ys) + 0.8, 0.0, 1.0)
    cov_x = np.clip(np.minimum(xs[None, :] - x_left, x_right - xs[None, :]) + 0.8, 0.0, 1.0)
    base_alpha = 215.0  # translúcido o suficiente para manter pautas visíveis
    alpha_u8 = np.clip(
        np.rint(base_alpha * cov_x * cov_y * dens_wave[None, :]),
        0,
        255,
    ).astype(np.uint8)

    rgb_u8 = np.empty((total_h, total_w, 3), dtype=np.uint8)
    rgb_u8[:, :, 0] = hl_rgb[0]
    rgb_u8[:, :, 1] = hl_rgb[1]
    rgb_u8[:, :, 2] = hl_rgb[2]
    return rgb_u8, alpha_u8, float(-pad_x), float(-pad_y)


def _criar_patch_sublinhado(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA de sublinhado ondulado desenhado a mao na cor ativa."""
    span = max(8, int(math.ceil(largura_util)))
    pad_x = 3
    largura = span + 2 * pad_x
    espessura = max(2.2, 0.82 * _espessura_traco(escala))
    amp = min(2.4, max(1.1, 2.2 * escala))
    altura_patch = max(14, int(math.ceil((amp + espessura) * 3.0)))
    cy = altura_patch / 2.0

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    periodo = max(95.0, 175.0 * escala)
    freq1 = math.tau / periodo

    if ritmo_humano:
        fase1 = rng.uniform(0.0, math.tau)
        fase2 = rng.uniform(0.0, math.tau)
        amp_var = amp * rng.uniform(0.85, 1.15)
        freq1 *= rng.uniform(0.88, 1.15)
        inclinacao = rng.uniform(-0.9, 0.9) * min(1.4, escala * 1.8)
        y_center = (
            cy
            + (t - 0.5) * inclinacao
            + amp_var * np.sin(xs * freq1 + fase1)
            + (amp * 0.16) * np.sin(xs * (freq1 * 1.65) + fase2)
        )
        pressure_curve = 0.88 + 0.12 * np.sin(xs * rng.uniform(0.07, 0.13) + fase2)
    else:
        y_center = cy + amp * np.sin(xs * freq1)
        pressure_curve = np.ones_like(xs)

    taper = (
        np.minimum(1.0, np.minimum(t / 0.05, (1.0 - t) / 0.05))
        if span > 18
        else np.ones_like(t)
    )
    half_w = (espessura * 0.5) * (0.85 + 0.15 * taper)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    alpha_span = np.clip(
        np.rint(235.0 * cov * pressure_curve[None, :] * (0.82 + 0.18 * taper[None, :])),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, pad_x : pad_x + span, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


def _criar_patch_rasura(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA de rasura horizontal discreta na altura media da palavra."""
    pad_x = max(4, int(round(8.0 * escala)))
    span = max(8, int(math.ceil(largura_util)) + 2 * pad_x)
    espessura = max(2.4, 0.90 * _espessura_traco(escala))
    altura_patch = max(16, int(math.ceil(espessura * 5.0)))
    cy = altura_patch / 2.0

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))

    if ritmo_humano:
        inclinacao = rng.uniform(-2.4, 2.4) * min(1.4, max(0.7, escala * 1.6))
        fase1 = rng.uniform(0.0, math.tau)
        amp1 = min(1.8, 2.2 * escala)
        y_center = (
            cy
            + (t - 0.5) * inclinacao
            + amp1 * np.sin(xs * rng.uniform(0.025, 0.055) + fase1)
        )
        pressure_curve = 0.88 + 0.12 * np.sin(xs * 0.09 + fase1)
    else:
        y_center = np.full_like(xs, cy)
        pressure_curve = np.ones_like(xs)

    taper = (
        np.minimum(1.0, np.minimum(t / 0.07, (1.0 - t) / 0.07))
        if span > 20
        else np.ones_like(t)
    )
    half_w = (espessura * 0.5) * (0.80 + 0.20 * taper)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    alpha_span = np.clip(
        np.rint(238.0 * cov * pressure_curve[None, :] * (0.76 + 0.24 * taper[None, :])),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, span, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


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


def _tokenizar_styled_chars(
    styled_line: list[StyledChar],
    *,
    bloco: bool,
    latex: bool,
) -> list[RenderItem]:
    """Converte uma linha de StyledChars em RenderItems preservando estilo e LaTeX."""
    if not styled_line:
        return []
    if latex:
        return tokenizar_latex_paragrafo(
            [(sc.char, sc.rgb, sc.style) for sc in styled_line],
            bloco=bloco,
        )
    return [
        apply_style_to_render_item(RenderToken(sc.char, sc.rgb), sc.style)
        for sc in styled_line
    ]


def _contem_latex_nivel3(itens: list[RenderItem] | tuple[RenderItem, ...]) -> bool:
    """Retorna True se a sequencia contiver qualquer token LaTeX Nivel 3."""
    for tok in itens:
        if isinstance(tok, (MatrixToken, CasesToken, AlignedToken, BoxedToken)):
            return True
        if isinstance(tok, SqrtToken) and _contem_latex_nivel3(tok.conteudo):
            return True
        if isinstance(tok, FractionToken) and (
            _contem_latex_nivel3(tok.numerador) or _contem_latex_nivel3(tok.denominador)
        ):
            return True
        if isinstance(tok, TallOpToken) and (
            _contem_latex_nivel3(tok.sub) or _contem_latex_nivel3(tok.sup)
        ):
            return True
    return False


def _merge_span_style(outer: SpanStyle, inner: SpanStyle) -> SpanStyle:
    if outer == DEFAULT_SPAN_STYLE:
        return inner
    if inner == DEFAULT_SPAN_STYLE:
        return outer
    return SpanStyle(
        highlight_rgb=inner.highlight_rgb
        if inner.highlight_rgb is not None
        else outer.highlight_rgb,
        underline=outer.underline or inner.underline,
        strikethrough=outer.strikethrough or inner.strikethrough,
    )


def _parse_inner_styled_math(inner_items: list[StyledChar]) -> list[StyledChar]:
    """Aplica parse_inline_spans(..., latex=False) preservando o SpanStyle externo."""
    if not inner_items:
        return []
    inner_plain = [(sc.char, sc.rgb) for sc in inner_items]
    inner_parsed = parse_inline_spans(inner_plain, latex=False)
    if len(inner_parsed) == len(inner_items) and all(
        a.char == b.char for a, b in zip(inner_parsed, inner_items, strict=True)
    ):
        return [
            StyledChar(a.char, a.rgb, _merge_span_style(b.style, a.style))
            for a, b in zip(inner_parsed, inner_items, strict=True)
        ]
    outer_style = inner_items[0].style
    return [
        StyledChar(sc.char, sc.rgb, _merge_span_style(outer_style, sc.style))
        for sc in inner_parsed
    ]


def _preparar_blocos_documento(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
    *,
    latex: bool = True,
) -> list[tuple[str, Any]]:
    """Converte texto/segmentos em itens ('paragraph'|'equation'|'image', payload)."""
    default_rgb = parse_hex_color(cor_padrao)
    if not latex:
        raw_blocks = _normalizar_segmentos_em_blocos(
            texto, cor_padrao, segmentos, latex=False
        )
        out: list[tuple[str, Any]] = []
        inline_buf: list[tuple[str, tuple[int, int, int]]] = []
        chunk_lines = 0

        def _flush_plain() -> None:
            nonlocal inline_buf, chunk_lines
            if chunk_lines == 0:
                return
            styled_stream = parse_inline_spans(inline_buf, latex=False)
            linhas_styled: list[list[StyledChar]] = [[]]
            for sc in styled_stream:
                if sc.char == "\n":
                    linhas_styled.append([])
                else:
                    linhas_styled[-1].append(sc)
            for s_line in linhas_styled:
                out.append(("paragraph", s_line))
            inline_buf = []
            chunk_lines = 0

        for idx_blk, (_eh_bloco, itens_bloco) in enumerate(raw_blocks):
            img_block = parse_image_block_stream(
                itens_bloco, latex=False, default_rgb=default_rgb
            )
            if img_block is not None:
                _flush_plain()
                out.append(("image", img_block))
                continue
            if chunk_lines > 0 and idx_blk > 0:
                inline_buf.append(("\n", default_rgb))
            inline_buf.extend(itens_bloco)
            chunk_lines += 1
        _flush_plain()
        return out

    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]

    cores_cache: dict[str, tuple[int, int, int]] = {}
    raw_stream: list[tuple[str, tuple[int, int, int]]] = []
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                raw_stream.append(("\n", seg_rgb))
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                raw_stream.append(("\n", seg_rgb))
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    raw_stream.append(("\t", seg_rgb))
                else:
                    raw_stream.extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                raw_stream.append((ch, seg_rgb))

    # Localiza linhas [img:...] de topo (fora de blocos LaTeX multilinhas) ANTES do
    # parse_inline_spans externo para permitir ']' na legenda e preservar estilos nela.
    n_raw = len(raw_stream)
    img_ranges: list[tuple[int, int, ImageBlock]] = []
    scan_i = 0
    while scan_i < n_raw:
        line_start = scan_i
        while scan_i < n_raw and raw_stream[scan_i][0] != "\n":
            ch_s = raw_stream[scan_i][0]
            if not _eh_escapado_stream(raw_stream, scan_i):
                if ch_s == "$" and scan_i + 1 < n_raw and raw_stream[scan_i + 1][0] == "$":
                    close_dd = _encontrar_fechamento_delimitador(
                        raw_stream, scan_i + 2, ("$", "$")
                    )
                    if close_dd is not None:
                        scan_i = close_dd + 2
                        continue
                    scan_i += 2
                    continue
                if ch_s == "\\" and scan_i + 1 < n_raw and raw_stream[scan_i + 1][0] == "[":
                    close_br = _encontrar_fechamento_delimitador(
                        raw_stream, scan_i + 2, ("\\", "]")
                    )
                    if close_br is not None:
                        scan_i = close_br + 2
                        continue
                    scan_i += 2
                    continue
                if ch_s == "\\":
                    env_name, after_begin = _ler_comando_ambiente(
                        raw_stream, scan_i, "begin"
                    )
                    if env_name in _LATEX_LEVEL3_ENVS:
                        env_body, after_end = _encontrar_fim_ambiente(
                            raw_stream, after_begin, env_name
                        )
                        if env_body is not None:
                            scan_i = after_end
                            continue
            scan_i += 1
        line_end = scan_i
        img_block = parse_image_block_stream(
            raw_stream[line_start:line_end], latex=True, default_rgb=default_rgb
        )
        if img_block is not None:
            img_ranges.append((line_start, line_end, img_block))
        if scan_i < n_raw and raw_stream[scan_i][0] == "\n":
            scan_i += 1

    out_blocos: list[tuple[str, Any]] = []
    if not img_ranges:
        styled_all = parse_inline_spans(raw_stream, latex=True)
        for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_all):
            out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
        return out_blocos

    chunk_start = 0
    for img_start, img_end, img_block in img_ranges:
        chunk_end = img_start - 1 if (img_start > chunk_start and raw_stream[img_start - 1][0] == "\n") else img_start
        if img_start > chunk_start:
            chunk = raw_stream[chunk_start:chunk_end]
            styled_chunk = parse_inline_spans(chunk, latex=True)
            for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_chunk):
                out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
        out_blocos.append(("image", img_block))
        chunk_start = img_end + 1 if (img_end < n_raw and raw_stream[img_end][0] == "\n") else img_end

    if chunk_start < n_raw or (n_raw > 0 and raw_stream[-1][0] == "\n"):
        if chunk_start < n_raw:
            chunk = raw_stream[chunk_start:n_raw]
            styled_chunk = parse_inline_spans(chunk, latex=True)
            for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_chunk):
                out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
    return out_blocos


def _item_is_blank_space(tok: RenderItem) -> bool:
    return isinstance(tok, RenderToken) and tok.char in (" ", "\t")


def _ink_bbox_alpha(
    alpha_arr: np.ndarray, dest_x: int, dest_y: int
) -> tuple[float, float, float, float] | None:
    """Retorna bounding box (x0, y0, x1, y1) dos pixels com alfa > 0."""
    ys, xs = np.nonzero(alpha_arr > 0)
    if len(xs) == 0:
        return None
    return (
        float(dest_x + int(xs.min())),
        float(dest_y + int(ys.min())),
        float(dest_x + int(xs.max()) + 1),
        float(dest_y + int(ys.max()) + 1),
    )


def _render_decorations_runs(
    linha_meta: list[tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]],
    predicate,
    key_fn,
) -> list[tuple[Any, float, float, float, float]]:
    """Agrupa corridas contiguas na linha para desenho de marca-texto/sublinhado/rasura.

    Retorna lista de (key, x0, x1, min_y, max_y) em coordenadas relativas a pagina.
    """
    runs: list[tuple[Any, float, float, float, float]] = []
    cur_group: list[tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]] = []
    cur_key: Any = None

    def _flush() -> None:
        nonlocal cur_group, cur_key
        if not cur_group:
            return
        start = 0
        end = len(cur_group)
        while start < end and _item_is_blank_space(cur_group[start][0]):
            start += 1
        while end > start and _item_is_blank_space(cur_group[end - 1][0]):
            end -= 1
        if start < end:
            trimmed = cur_group[start:end]
            x0 = trimmed[0][1]
            x1 = trimmed[-1][1] + trimmed[-1][2]
            min_y_vals: list[float] = []
            max_y_vals: list[float] = []
            for _, cx, _, ops in trimmed:
                for im_op, rx, ry in ops:
                    x0 = min(x0, cx + rx)
                    x1 = max(x1, cx + rx + im_op.width)
                    min_y_vals.append(ry)
                    max_y_vals.append(ry + im_op.height)
            min_y = min(min_y_vals) if min_y_vals else 0.0
            max_y = max(max_y_vals) if max_y_vals else 0.0
            runs.append((cur_key, x0, x1, min_y, max_y))
        cur_group = []
        cur_key = None

    for entry in linha_meta:
        tok = entry[0]
        if predicate(tok):
            k = key_fn(tok)
            if cur_group and k == cur_key:
                cur_group.append(entry)
            else:
                _flush()
                cur_key = k
                cur_group = [entry]
        else:
            _flush()
    _flush()
    return runs


def _compor_glifo(
    pagina: Image.Image,
    glifo_rgba: Image.Image,
    dest_x: int,
    dest_y: int,
) -> None:
    """Compoe um glifo RGBA na pagina respeitando os limites da imagem."""
    pw, ph = pagina.size
    gw, gh = glifo_rgba.size

    x0 = max(0, dest_x)
    y0 = max(0, dest_y)
    x1 = min(pw, dest_x + gw)
    y1 = min(ph, dest_y + gh)
    if x0 >= x1 or y0 >= y1:
        return

    crop_box = (x0 - dest_x, y0 - dest_y, x1 - dest_x, y1 - dest_y)
    patch = glifo_rgba.crop(crop_box)
    bg_patch = pagina.crop((x0, y0, x1, y1))
    composited = Image.alpha_composite(bg_patch, patch)
    pagina.paste(composited, (x0, y0))


def _estimar_largura_char(
    ch: str,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
) -> float:
    """Estima avanco horizontal medio de um caractere para quebra de linha."""
    if ch == " ":
        return space_w
    if ch in cache:
        larguras = [item["largura"] for item, _ in cache[ch]]
        return statistics.median(larguras) * escala + base_tracking
    return fallback_w + base_tracking


def _quebrar_paragrafo(
    paragrafo: str,
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
) -> list[str]:
    """Quebra um paragrafo em linhas respeitando a largura maxima disponivel."""
    paragrafo = paragrafo.replace("\t", "    ")
    if not paragrafo:
        return [""]

    tokens = paragrafo.split(" ")
    linhas: list[str] = []
    linha_atual = ""
    largura_atual = 0.0

    for idx, palavra in enumerate(tokens):
        largura_palavra = sum(
            _estimar_largura_char(c, cache, escala, space_w, fallback_w, base_tracking)
            for c in palavra
        )
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (largura_atual + prefixo_espaco + largura_palavra <= max_width):
            linha_atual += " " + palavra
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = ""
            largura_atual = 0.0

        if largura_palavra <= max_width:
            linha_atual = palavra
            largura_atual = largura_palavra
        else:
            # Palavra maior que a largura util: quebra caractere a caractere
            for c in palavra:
                cw = _estimar_largura_char(
                    c, cache, escala, space_w, fallback_w, base_tracking
                )
                if linha_atual and (largura_atual + cw > max_width):
                    linhas.append(linha_atual)
                    linha_atual = c
                    largura_atual = cw
                else:
                    linha_atual += c
                    largura_atual += cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    return linhas


def _normalizar_segmentos_em_paragrafos(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """Converte texto simples ou segmentos coloridos em paragrafos de (char, rgb)."""
    default_rgb = parse_hex_color(cor_padrao)

    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]

    cores_cache: dict[str, tuple[int, int, int]] = {}
    paragrafos: list[list[tuple[str, tuple[int, int, int]]]] = [[]]
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                paragrafos.append([])
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                paragrafos.append([])
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    paragrafos[-1].append(("\t", seg_rgb))
                else:
                    paragrafos[-1].extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                paragrafos[-1].append((ch, seg_rgb))

    return paragrafos


def _quebrar_paragrafo_colorido(
    paragrafo: list[tuple[str, tuple[int, int, int]]],
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
    default_rgb: tuple[int, int, int],
) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """Quebra um paragrafo colorido em linhas preservando cor por caractere."""
    if not paragrafo:
        return [[]]

    tokens: list[list[tuple[str, tuple[int, int, int]]]] = []
    atual: list[tuple[str, tuple[int, int, int]]] = []
    for item in paragrafo:
        if item[0] == " ":
            tokens.append(atual)
            atual = []
        else:
            atual.append(item)
    tokens.append(atual)

    linhas: list[list[tuple[str, tuple[int, int, int]]]] = []
    linha_atual: list[tuple[str, tuple[int, int, int]]] = []
    largura_atual = 0.0

    for idx, palavra in enumerate(tokens):
        largura_palavra = sum(
            _estimar_largura_char(c, cache, escala, space_w, fallback_w, base_tracking)
            for c, _ in palavra
        )
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (largura_atual + prefixo_espaco + largura_palavra <= max_width):
            linha_atual.append((" ", default_rgb))
            linha_atual.extend(palavra)
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = []
            largura_atual = 0.0

        if largura_palavra <= max_width:
            linha_atual = list(palavra)
            largura_atual = largura_palavra
        else:
            # Palavra maior que a largura util: quebra caractere a caractere
            for item in palavra:
                cw = _estimar_largura_char(
                    item[0], cache, escala, space_w, fallback_w, base_tracking
                )
                if linha_atual and (largura_atual + cw > max_width):
                    linhas.append(linha_atual)
                    linha_atual = [item]
                    largura_atual = cw
                else:
                    linha_atual.append(item)
                    largura_atual += cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    return linhas


def _segmentar_stream_em_blocos(
    stream: list[Any],
) -> list[tuple[bool, list[Any]]]:
    """Segmenta stream de (char, rgb) ou StyledChar em (eh_bloco_equacao, itens).

    Preserva blocos multilinhas $$...$$, \\[...\\] e ambientes LaTeX Nivel 3
    (\\begin{pmatrix}, cases, aligned, align, align*, etc.) sem quebrar '\\\\'
    interno como paragrafo separado.
    """
    is_styled = bool(stream and isinstance(stream[0], StyledChar))

    def _char_at(seq: list[Any], idx: int) -> str:
        item = seq[idx]
        return item.char if is_styled else item[0]

    def _as_space(item: Any) -> Any:
        if is_styled:
            return StyledChar(" ", item.rgb, item.style)
        return (" ", item[1])

    def _pair_stream(seq: list[Any]) -> list[tuple[str, tuple[int, int, int]]]:
        if is_styled:
            return [(it.char, it.rgb) for it in seq]
        return seq

    pairs = _pair_stream(stream)
    blocos: list[tuple[bool, list[Any]]] = []
    inline_buf: list[Any] = []

    def _flush_inline(antes_de_bloco: bool = False) -> None:
        nonlocal inline_buf
        if antes_de_bloco:
            while inline_buf and _char_at(inline_buf, -1) in (" ", "\t"):
                inline_buf.pop()
            if inline_buf and _char_at(inline_buf, -1) == "\n":
                inline_buf.pop()
            if not inline_buf:
                return
        linha_atual: list[Any] = []
        for item in inline_buf:
            ch_it = item.char if is_styled else item[0]
            if ch_it == "\n":
                blocos.append((False, linha_atual))
                linha_atual = []
            else:
                linha_atual.append(item)
        blocos.append((False, linha_atual))
        inline_buf = []

    def _dividir_conteudo_bloco(inner_items: list[Any]) -> list[list[Any]]:
        inner_pairs = _pair_stream(inner_items)
        sub_blocos: list[list[Any]] = []
        cur_sub: list[Any] = []
        depth_cb = 0
        env_depth = 0
        k_in = 0
        n_in = len(inner_items)
        while k_in < n_in:
            item_in = inner_items[k_in]
            c_in = item_in.char if is_styled else item_in[0]
            if c_in == "\\" and k_in + 1 < n_in:
                nxt_in = inner_pairs[k_in + 1][0]
                if nxt_in in ("{", "}", "&"):
                    cur_sub.append(item_in)
                    cur_sub.append(inner_items[k_in + 1])
                    k_in += 2
                    continue
                if nxt_in == "\\":
                    if depth_cb == 0 and env_depth == 0:
                        sub_blocos.append(cur_sub)
                        cur_sub = []
                        k_in += 2
                        if k_in < n_in and inner_pairs[k_in][0] == "*":
                            k_in += 1
                        _, k_in = _ler_colchetes_opcional(inner_pairs, k_in)
                        continue
                    cur_sub.append(item_in)
                    cur_sub.append(inner_items[k_in + 1])
                    k_in += 2
                    continue
                begin_name, after_begin = _ler_comando_ambiente(
                    inner_pairs, k_in, "begin"
                )
                if begin_name is not None:
                    env_depth += 1
                    cur_sub.extend(inner_items[k_in:after_begin])
                    k_in = after_begin
                    continue
                end_name, after_end = _ler_comando_ambiente(inner_pairs, k_in, "end")
                if end_name is not None:
                    if env_depth > 0:
                        env_depth -= 1
                    cur_sub.extend(inner_items[k_in:after_end])
                    k_in = after_end
                    continue
            if c_in == "{":
                depth_cb += 1
            elif c_in == "}" and depth_cb > 0:
                depth_cb -= 1
            cur_sub.append(_as_space(item_in) if c_in in ("\n", "\t") else item_in)
            k_in += 1
        sub_blocos.append(cur_sub)
        return sub_blocos

    def _eh_linha_isolada(ini_idx: int, fim_idx: int) -> bool:
        k_l = ini_idx - 1
        while k_l >= 0 and pairs[k_l][0] in (" ", "\t"):
            k_l -= 1
        antes_ok = k_l < 0 or pairs[k_l][0] == "\n"
        k_r = fim_idx
        while k_r < len(pairs) and pairs[k_r][0] in (" ", "\t"):
            k_r += 1
        depois_ok = k_r >= len(pairs) or pairs[k_r][0] == "\n"
        return antes_ok and depois_ok

    n = len(stream)
    i = 0
    while i < n:
        ch = pairs[i][0]
        if not _eh_escapado_stream(pairs, i):
            close_pos: int | None = None
            is_unclosed_dd = False
            if ch == "$" and i + 1 < n and pairs[i + 1][0] == "$":
                j = i + 2
                while j + 1 < n:
                    if (
                        pairs[j][0] == "$"
                        and pairs[j + 1][0] == "$"
                        and not _eh_escapado_stream(pairs, j)
                    ):
                        close_pos = j
                        break
                    j += 1
                if close_pos is None:
                    is_unclosed_dd = True
            elif ch == "\\" and i + 1 < n and pairs[i + 1][0] == "[":
                j = i + 2
                while j + 1 < n:
                    if (
                        pairs[j][0] == "\\"
                        and pairs[j + 1][0] == "]"
                        and not _eh_escapado_stream(pairs, j)
                    ):
                        close_pos = j
                        break
                    j += 1

            if close_pos is not None:
                _flush_inline(antes_de_bloco=True)
                inner_raw = stream[i + 2 : close_pos]
                if is_styled:
                    inner_raw = _parse_inner_styled_math(inner_raw)
                for sub_b in _dividir_conteudo_bloco(inner_raw):
                    while sub_b and _char_at(sub_b, 0) == " ":
                        sub_b.pop(0)
                    while sub_b and _char_at(sub_b, -1) == " ":
                        sub_b.pop()
                    if sub_b:
                        blocos.append((True, sub_b))

                i = close_pos + 2
                while i < n and pairs[i][0] == " ":
                    i += 1
                if i < n and pairs[i][0] == "\n":
                    i += 1
                continue

            if is_unclosed_dd:
                inline_buf.append(stream[i])
                inline_buf.append(stream[i + 1])
                i += 2
                continue

            if ch == "$":
                inline_close = _encontrar_fechamento_dolar_simples(pairs, i)
                if inline_close is not None:
                    inline_buf.extend(stream[i : inline_close + 1])
                    i = inline_close + 1
                    continue

            if ch == "\\" and i + 1 < n and pairs[i + 1][0] == "(":
                inline_close = _encontrar_fechamento_delimitador(
                    pairs, i + 2, ("\\", ")")
                )
                if inline_close is not None:
                    inline_buf.extend(
                        _as_space(it)
                        if (it.char if is_styled else it[0]) in ("\n", "\t")
                        else it
                        for it in stream[i : inline_close + 2]
                    )
                    i = inline_close + 2
                    continue

            if ch == "\\":
                env_name, after_begin = _ler_comando_ambiente(pairs, i, "begin")
                if env_name in _LATEX_LEVEL3_ENVS:
                    env_body, after_end = _encontrar_fim_ambiente(
                        pairs, after_begin, env_name
                    )
                    if env_body is not None:
                        env_slice = [
                            _as_space(it)
                            if (it.char if is_styled else it[0]) in ("\n", "\t")
                            else it
                            for it in stream[i:after_end]
                        ]
                        if is_styled:
                            env_slice = _parse_inner_styled_math(env_slice)
                        if env_name in ("align", "align*") or _eh_linha_isolada(
                            i, after_end
                        ):
                            _flush_inline(antes_de_bloco=True)
                            blocos.append((True, env_slice))
                            i = after_end
                            while i < n and pairs[i][0] == " ":
                                i += 1
                            if i < n and pairs[i][0] == "\n":
                                i += 1
                            continue
                        inline_buf.extend(env_slice)
                        i = after_end
                        continue

        inline_buf.append(stream[i])
        i += 1

    if inline_buf or not blocos:
        _flush_inline(antes_de_bloco=False)

    return blocos


def _normalizar_segmentos_em_blocos(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
    latex: bool = True,
) -> list[tuple[bool, list[tuple[str, tuple[int, int, int]]]]]:
    """Converte texto/segmentos em lista de (eh_bloco_equacao, itens[(char, rgb)])."""
    if not latex:
        return [
            (False, p)
            for p in _normalizar_segmentos_em_paragrafos(texto, cor_padrao, segmentos)
        ]

    default_rgb = parse_hex_color(cor_padrao)
    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]

    cores_cache: dict[str, tuple[int, int, int]] = {}
    stream: list[tuple[str, tuple[int, int, int]]] = []
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                stream.append(("\n", seg_rgb))
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                stream.append(("\n", seg_rgb))
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    stream.append(("\t", seg_rgb))
                else:
                    stream.extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                stream.append((ch, seg_rgb))

    return _segmentar_stream_em_blocos(stream)


def _resolver_char_token(
    token: RenderToken,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> str:
    """Retorna o caractere do glifo (usando fallback_char se necessario)."""
    if token.char in cache:
        return token.char
    if token.fallback_char is not None and token.fallback_char in cache:
        return token.fallback_char
    return token.char


def _estimar_largura_token(
    token: RenderItem,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
) -> float:
    """Estima avanco horizontal medio de um RenderItem para quebra de linha."""
    if isinstance(token, TallOpToken):
        op_escala = escala * _ESCALA_OPERADOR_ALTO
        if token.char in cache:
            larguras = [item["largura"] for item, _ in cache[token.char]]
            op_w = statistics.median(larguras) * op_escala
        else:
            op_w = fallback_w * _ESCALA_OPERADOR_ALTO
        sub_w = sum(
            _estimar_largura_token(t, cache, escala, space_w, fallback_w, base_tracking)
            for t in token.sub
        )
        sup_w = sum(
            _estimar_largura_token(t, cache, escala, space_w, fallback_w, base_tracking)
            for t in token.sup
        )
        return op_w + max(sub_w, sup_w) + base_tracking

    if isinstance(token, FractionToken):
        escala_frac = escala * _ESCALA_FRACAO
        space_frac = space_w * _ESCALA_FRACAO
        fallback_frac = fallback_w * _ESCALA_FRACAO
        tracking_frac = base_tracking * _ESCALA_FRACAO
        num_w = sum(
            _estimar_largura_token(
                t, cache, escala_frac, space_frac, fallback_frac, tracking_frac
            )
            for t in token.numerador
        )
        den_w = sum(
            _estimar_largura_token(
                t, cache, escala_frac, space_frac, fallback_frac, tracking_frac
            )
            for t in token.denominador
        )
        pad_bar = max(6.0, fallback_w * 0.20)
        return max(num_w, den_w, fallback_w * 0.9) + 2.0 * pad_bar + base_tracking

    if isinstance(token, SqrtToken):
        is_script = token.modo in ("sup", "sub")
        mult = 0.60 if is_script else 1.0
        escala_s = escala * mult
        space_s = space_w * mult
        fallback_s = fallback_w * mult
        tracking_s = base_tracking * (0.65 if is_script else 1.0)
        if "√" in cache:
            larguras = [item["largura"] for item, _ in cache["√"]]
            rad_w = statistics.median(larguras) * escala_s
        else:
            rad_w = fallback_s
        inner_w = sum(
            _estimar_largura_token(
                t, cache, escala_s, space_s, fallback_s, tracking_s
            )
            for t in token.conteudo
        )
        idx_extra_w = 0.0
        if token.indice:
            escala_idx = escala_s * 0.55
            idx_w = sum(
                _estimar_largura_token(
                    t, cache, escala_idx, space_s * 0.55, fallback_s * 0.55, tracking_s * 0.55
                )
                for t in token.indice
            )
            idx_extra_w = max(0.0, idx_w - rad_w * 0.35)
        return idx_extra_w + rad_w + inner_w + max(8.0, fallback_s * 0.35) + tracking_s + 10.0 * (0.6 if is_script else 1.0)

    if isinstance(token, MatrixToken):
        escala_cell = max(0.10, escala * 0.90)
        space_c = space_w * (escala_cell / escala)
        fallback_c = fallback_w * (escala_cell / escala)
        tracking_c = base_tracking * (escala_cell / escala)
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala_cell, space_c, fallback_c, tracking_c
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        col_gap = max(16.0, fallback_c * 0.95)
        body_w = sum(col_ws) + max(0, num_cols - 1) * col_gap
        delim_w = (
            (max(14.0 * escala, fallback_w * 0.55) if token.delimitador_esq else 0.0)
            + (max(14.0 * escala, fallback_w * 0.55) if token.delimitador_dir else 0.0)
        )
        return body_w + delim_w + max(10.0, fallback_w * 0.4) + base_tracking

    if isinstance(token, CasesToken):
        escala_cell = max(0.10, escala * 0.94)
        space_c = space_w * (escala_cell / escala)
        fallback_c = fallback_w * (escala_cell / escala)
        tracking_c = base_tracking * (escala_cell / escala)
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala_cell, space_c, fallback_c, tracking_c
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        col_gap = max(24.0, fallback_c * 1.45)
        body_w = sum(col_ws) + max(0, num_cols - 1) * col_gap
        brace_w = max(18.0 * escala, fallback_w * 0.72)
        return brace_w + body_w + max(10.0, fallback_w * 0.3) + base_tracking

    if isinstance(token, AlignedToken):
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala, space_w, fallback_w, base_tracking
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        pair_gap = max(4.0, space_w * 0.35)
        group_gap = max(24.0, fallback_w * 1.45)
        gaps = sum(
            pair_gap if (c_idx % 2 == 0) else group_gap
            for c_idx in range(max(0, num_cols - 1))
        )
        return sum(col_ws) + gaps + base_tracking

    if isinstance(token, BoxedToken):
        inner_w = sum(
            _estimar_largura_token(
                t, cache, escala, space_w, fallback_w, base_tracking
            )
            for t in token.conteudo
        )
        pad_x = max(10.0, 18.0 * escala)
        return inner_w + 2.0 * pad_x + base_tracking

    is_script = token.modo in ("sup", "sub")
    mult = token.escala_mult * (0.60 if is_script else 1.0)
    escala_tok = escala * mult
    tracking_tok = base_tracking * (0.65 if is_script else token.escala_mult)
    if token.char == "\t":
        return space_w * 4.5 * mult
    if token.char == " ":
        return space_w * mult
    if token.char in _CHARS_RETICENCIAS_SINTETICAS and token.char not in cache:
        return max(18.0 * escala_tok, fallback_w * 0.9 * mult) + tracking_tok
    ch_eff = _resolver_char_token(token, cache)
    if ch_eff in cache:
        larguras = [item["largura"] for item, _ in cache[ch_eff]]
        return statistics.median(larguras) * escala_tok + tracking_tok
    fallback_tok = fallback_w * mult
    return fallback_tok + tracking_tok


def _quebrar_paragrafo_tokens(
    paragrafo: list[RenderItem],
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
    default_rgb: tuple[int, int, int],
    recuo: list[RenderItem] | tuple[RenderItem, ...] = (),
    tab_w: float | None = None,
) -> list[list[RenderItem]]:
    """Quebra um paragrafo de RenderItems em linhas preservando cor, modo e blocos."""
    if not paragrafo:
        return [[]]

    tab_eff = (4.0 * space_w) if tab_w is None else tab_w
    recuo_limitado: list[RenderItem] = []
    recuo_w = 0.0
    max_recuo_w = max_width * 0.5
    for t in recuo:
        tw = tab_eff if isinstance(t, RenderToken) and t.char == "\t" else space_w
        if recuo_w + tw <= max_recuo_w:
            recuo_limitado.append(t)
            recuo_w += tw
        else:
            break

    palavras: list[list[RenderItem]] = []
    separadores: list[RenderToken] = []
    atual: list[RenderItem] = []
    for tok in paragrafo:
        if isinstance(tok, RenderToken) and tok.char == " " and tok.modo == "normal":
            palavras.append(atual)
            separadores.append(tok)
            atual = []
        else:
            atual.append(tok)
    palavras.append(atual)

    linhas: list[list[RenderItem]] = []
    linha_atual: list[RenderItem] = []
    largura_atual = 0.0

    for idx, palavra in enumerate(palavras):
        limite = max_width - (recuo_w if not linhas else 0.0)
        largura_palavra = sum(
            _estimar_largura_token(
                tok, cache, escala, space_w, fallback_w, base_tracking
            )
            for tok in palavra
        )
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (largura_atual + prefixo_espaco + largura_palavra <= limite):
            sep_tok = (
                separadores[idx - 1]
                if idx > 0 and (idx - 1) < len(separadores)
                else RenderToken(" ", default_rgb)
            )
            linha_atual.append(sep_tok)
            linha_atual.extend(palavra)
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = []
            largura_atual = 0.0
            limite = max_width

        if largura_palavra <= limite:
            linha_atual = list(palavra)
            largura_atual = largura_palavra
        else:
            for tok in palavra:
                cw = _estimar_largura_token(
                    tok, cache, escala, space_w, fallback_w, base_tracking
                )
                limite_char = max_width - (recuo_w if not linhas else 0.0)
                if linha_atual and (largura_atual + cw > limite_char):
                    linhas.append(linha_atual)
                    linha_atual = [tok]
                    largura_atual = cw
                else:
                    linha_atual.append(tok)
                    largura_atual += cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    if recuo_limitado:
        linhas[0] = list(recuo_limitado) + linhas[0]
    return linhas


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
            xs = xs + (
                amp_x * 0.65 * np.sin(t * freq1 + fase1)
                + amp_x * 0.35 * np.sin(t * freq2 + fase2)
            ) * envelope * wob_scale
            ys = ys + (
                amp_y * 0.65 * np.sin(t * freq1 + fase2)
                + amp_y * 0.35 * np.sin(t * freq2 + fase1)
            ) * envelope * wob_scale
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


def _bezier_cubica(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    passos: int = 18,
) -> tuple[np.ndarray, np.ndarray]:
    t = np.linspace(0.0, 1.0, max(4, passos), dtype=np.float32)
    u = 1.0 - t
    xs = (
        (u**3) * p0[0]
        + 3.0 * (u**2) * t * p1[0]
        + 3.0 * u * (t**2) * p2[0]
        + (t**3) * p3[0]
    )
    ys = (
        (u**3) * p0[1]
        + 3.0 * (u**2) * t * p1[1]
        + 3.0 * u * (t**2) * p2[1]
        + (t**3) * p3[1]
    )
    return xs, ys


def _criar_patch_delimitador_alto(
    kind: str,
    altura: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float, float]:
    """Desenha delimitador alto a mao: '(', ')', '[', ']', '|', '{', '}'."""
    h_eff = max(36.0 * escala, float(altura))
    half_h = h_eff * 0.5
    espessura = max(2.6, 0.96 * _espessura_traco(escala))
    n_pts = max(20, min(64, int(round(h_eff / 4.5))))
    tilt = rng.uniform(-1.6, 1.6) * escala if ritmo_humano else 0.0
    strokes: list[tuple[np.ndarray, np.ndarray]] = []

    if kind in ("(", ")"):
        w_eff = max(14.0 * escala, min(42.0 * escala, h_eff * 0.14 + 8.0 * escala))
        curve_mult = rng.uniform(0.90, 1.12) if ritmo_humano else 1.0
        s = np.linspace(-1.0, 1.0, n_pts, dtype=np.float32)
        bend = w_eff * (0.65 * (s**2) + 0.35 * (s**4)) * curve_mult
        if kind == "(":
            xs = bend + tilt * s
        else:
            xs = (w_eff - bend) + tilt * s
        ys = s * half_h
        strokes.append((xs, ys))
        largura_visual = w_eff
    elif kind in ("[", "]"):
        w_eff = max(12.0 * escala, min(32.0 * escala, h_eff * 0.10 + 7.0 * escala))
        serif = w_eff * (rng.uniform(0.88, 1.08) if ritmo_humano else 1.0)
        ys_stem = np.linspace(-half_h, half_h, n_pts, dtype=np.float32)
        if kind == "[":
            xs_top = np.linspace(serif, 0.0, 8, dtype=np.float32)
            ys_top = np.full(8, -half_h, dtype=np.float32)
            xs_stem = tilt * (ys_stem / max(1.0, half_h))
            xs_bot = np.linspace(0.0, serif, 8, dtype=np.float32)
            ys_bot = np.full(8, half_h, dtype=np.float32)
        else:
            xs_top = np.linspace(w_eff - serif, w_eff, 8, dtype=np.float32)
            ys_top = np.full(8, -half_h, dtype=np.float32)
            xs_stem = w_eff + tilt * (ys_stem / max(1.0, half_h))
            xs_bot = np.linspace(w_eff, w_eff - serif, 8, dtype=np.float32)
            ys_bot = np.full(8, half_h, dtype=np.float32)
        strokes.append(
            (
                np.concatenate([xs_top, xs_stem[1:-1], xs_bot]),
                np.concatenate([ys_top, ys_stem[1:-1], ys_bot]),
            )
        )
        largura_visual = w_eff
    elif kind == "|":
        w_eff = max(6.0 * escala, espessura * 2.4)
        s = np.linspace(-1.0, 1.0, n_pts, dtype=np.float32)
        xs = (w_eff * 0.5) + tilt * s
        ys = s * half_h
        strokes.append((xs, ys))
        largura_visual = w_eff
    else:
        # '{' ou '}' via 4 segmentos de Bezier cubica suaves
        w_eff = max(18.0 * escala, min(46.0 * escala, h_eff * 0.14 + 11.0 * escala))
        cusp_y = rng.uniform(-0.04, 0.04) * half_h if ritmo_humano else 0.0
        curl = rng.uniform(0.90, 1.12) if ritmo_humano else 1.0
        seg_pts = max(12, n_pts // 3)
        mid_x = w_eff * 0.50
        tip_x = (w_eff * (0.50 + 0.44 * curl)) if kind == "{" else (w_eff * (0.50 - 0.44 * curl))
        cusp_x = (w_eff * (0.50 - 0.46 * curl)) if kind == "{" else (w_eff * (0.50 + 0.46 * curl))
        mid_y_top = -half_h * 0.80
        mid_y_bot = half_h * 0.80
        s1x, s1y = _bezier_cubica(
            (tip_x, -half_h),
            (mid_x, -half_h),
            (mid_x, mid_y_top),
            (mid_x, -half_h * 0.52),
            passos=seg_pts,
        )
        s2x, s2y = _bezier_cubica(
            (mid_x, -half_h * 0.52),
            (mid_x, cusp_y - half_h * 0.18),
            (mid_x, cusp_y),
            (cusp_x, cusp_y),
            passos=seg_pts,
        )
        s3x, s3y = _bezier_cubica(
            (cusp_x, cusp_y),
            (mid_x, cusp_y),
            (mid_x, cusp_y + half_h * 0.18),
            (mid_x, half_h * 0.52),
            passos=seg_pts,
        )
        s4x, s4y = _bezier_cubica(
            (mid_x, half_h * 0.52),
            (mid_x, mid_y_bot),
            (mid_x, half_h),
            (tip_x, half_h),
            passos=seg_pts,
        )
        xs = np.concatenate([s1x, s2x[1:], s3x[1:], s4x[1:]])
        ys = np.concatenate([s1y, s2y[1:], s3y[1:], s4y[1:]])
        if tilt != 0.0:
            xs = xs + tilt * (ys / max(1.0, half_h))
        strokes.append((xs, ys))
        largura_visual = w_eff

    patch, ox, oy = _renderizar_tracos_organicos(
        strokes,
        espessura,
        rgb,
        escala,
        rng,
        ritmo_humano=ritmo_humano,
        pressao=pressao,
        pad=3,
    )
    return patch, ox, oy, largura_visual


def _criar_patch_caixa_boxed(
    largura_conteudo: float,
    altura_conteudo: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float, float, float, float, float]:
    """Desenha contorno retangular organico a mao para \\boxed{...}."""
    pad_x = max(10.0, 18.0 * escala)
    pad_y = max(7.0, 12.0 * escala)
    box_w = max(18.0, float(largura_conteudo) + 2.0 * pad_x)
    box_h = max(18.0, float(altura_conteudo) + 2.0 * pad_y)
    espessura = max(2.6, 0.92 * _espessura_traco(escala))

    def _jitter() -> float:
        return rng.uniform(-1.1, 1.1) * escala if ritmo_humano else 0.0

    over = rng.uniform(0.6, 1.8) * escala if ritmo_humano else 0.0

    c_tl = (_jitter(), _jitter())
    c_tr = (box_w + _jitter(), _jitter())
    c_br = (box_w + _jitter(), box_h + _jitter())
    c_bl = (_jitter(), box_h + _jitter())

    def _lado(
        p0: tuple[float, float], p1: tuple[float, float], extend: float
    ) -> tuple[np.ndarray, np.ndarray]:
        dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        ux = (p1[0] - p0[0]) / max(1e-5, dist)
        uy = (p1[1] - p0[1]) / max(1e-5, dist)
        sx0, sy0 = p0[0] - ux * extend, p0[1] - uy * extend
        sx1, sy1 = p1[0] + ux * extend, p1[1] + uy * extend
        pts = max(14, min(48, int(round(dist / 8.0))))
        return (
            np.linspace(sx0, sx1, pts, dtype=np.float32),
            np.linspace(sy0, sy1, pts, dtype=np.float32),
        )

    strokes = [
        _lado(c_tl, c_tr, over),
        _lado(c_tr, c_br, over),
        _lado(c_br, c_bl, over),
        _lado(c_bl, c_tl, over),
    ]
    patch, ox, oy = _renderizar_tracos_organicos(
        strokes,
        espessura,
        rgb,
        escala,
        rng,
        ritmo_humano=ritmo_humano,
        pressao=pressao,
        pad=4,
    )
    return patch, ox, oy, pad_x, pad_y, box_w, box_h


def _criar_patch_reticencias(
    ch: str,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float, float]:
    """Desenha reticencias de matriz ('⋯', '⋮', '⋱') com 3 pontos organicos."""
    r = max(2.2, 3.6 * escala)
    step = max(8.0, 14.0 * escala)
    if ch == "⋯":
        centros = [(-step, 0.0), (0.0, 0.0), (step, 0.0)]
        adv_w = step * 2.0 + r * 3.0
    elif ch == "⋮":
        centros = [(0.0, -step), (0.0, 0.0), (0.0, step)]
        adv_w = r * 4.0 + 4.0 * escala
    else:  # '⋱'
        d = step * 0.85
        centros = [(-d, -d), (0.0, 0.0), (d, d)]
        adv_w = d * 2.0 + r * 3.0

    jit = 0.8 * escala if ritmo_humano else 0.0
    pts_eff = [
        (
            cx + (rng.uniform(-jit, jit) if ritmo_humano else 0.0),
            cy + (rng.uniform(-jit, jit) if ritmo_humano else 0.0),
        )
        for cx, cy in centros
    ]
    min_x = min(cx for cx, _ in pts_eff) - r - 3.0
    max_x = max(cx for cx, _ in pts_eff) + r + 3.0
    min_y = min(cy for _, cy in pts_eff) - r - 3.0
    max_y = max(cy for _, cy in pts_eff) + r + 3.0
    ox = math.floor(min_x)
    oy = math.floor(min_y)
    w = max(4, int(math.ceil(max_x - ox)))
    h = max(4, int(math.ceil(max_y - oy)))
    alpha = np.zeros((h, w), dtype=np.float32)
    xg = np.arange(w, dtype=np.float32)[None, :]
    yg = np.arange(h, dtype=np.float32)[:, None]
    base_alpha = 242.0 * max(0.86, min(1.0, pressao))
    for cx, cy in pts_eff:
        rr = r * (rng.uniform(0.92, 1.08) if ritmo_humano else 1.0)
        dist = np.hypot(xg - (cx - ox), yg - (cy - oy))
        cov = np.clip(rr + 0.65 - dist, 0.0, 1.0)
        alpha = np.maximum(alpha, base_alpha * cov)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = np.clip(np.rint(alpha), 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA"), float(ox), float(oy), adv_w


def _espessura_traco(escala: float) -> float:
    """Espessura base de traco de caneta esferografica proporcional a escala."""
    return max(2.6, 4.8 * escala)


def _criar_patch_barra_fracao(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA vetorizado da barra de fracao relativo a (x0, eixo_y)."""
    span = max(8, int(math.ceil(largura_util)))
    pad_x = 2
    largura = span + 2 * pad_x
    espessura = _espessura_traco(escala)
    altura_patch = max(14, int(math.ceil(espessura * 4.5)))
    cy = altura_patch / 2.0

    inclinacao = rng.uniform(-0.7, 0.7)
    fase1 = rng.uniform(0.0, math.tau)
    fase2 = rng.uniform(0.0, math.tau)
    freq1 = rng.uniform(0.05, 0.09)
    freq2 = rng.uniform(0.14, 0.22)
    amp1 = min(1.0, 1.15 * escala)
    amp2 = min(0.45, 0.55 * escala)

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    y_center = (
        cy
        + (t - 0.5) * inclinacao
        + amp1 * np.sin(xs * freq1 + fase1)
        + amp2 * np.sin(xs * freq2 + fase2)
    )
    if span > 16:
        taper = np.minimum(1.0, np.minimum(t / 0.06, (1.0 - t) / 0.06))
    else:
        taper = np.ones_like(t)

    half_w = (espessura * 0.5) * (0.88 + 0.12 * taper)
    pressure_curve = 0.94 + 0.06 * np.sin(xs * 0.27 + fase1)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    base_alpha = 244.0 * max(0.92, min(1.0, pressao))
    alpha_span = np.clip(
        np.rint(
            base_alpha * cov * pressure_curve[None, :] * (0.78 + 0.22 * taper[None, :])
        ),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, pad_x : pad_x + span, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


def _criar_patch_vinculum_e_gancho(
    comprimento: float,
    altura_expr: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA vetorizado de barra superior da raiz + ganchinho final."""
    span = max(8, int(math.ceil(comprimento)))
    espessura = _espessura_traco(escala)
    hook_len = max(6.0, espessura * 2.5, altura_expr * rng.uniform(0.22, 0.28))
    dx_hook = rng.uniform(-0.06, 0.12) * hook_len

    pad_x = 2
    extra_right = max(4, int(math.ceil(abs(dx_hook) + espessura + 4.0)))
    largura = span + pad_x + extra_right

    inclinacao = rng.uniform(-0.6, 0.6)
    fase1 = rng.uniform(0.0, math.tau)
    fase2 = rng.uniform(0.0, math.tau)
    freq1 = rng.uniform(0.04, 0.08)
    freq2 = rng.uniform(0.13, 0.21)
    amp1 = min(0.9, 1.05 * escala)
    amp2 = min(0.4, 0.50 * escala)

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    wave = amp1 * np.sin(xs * freq1 + fase1) + amp2 * np.sin(xs * freq2 + fase2)
    y_rel_bar = t * inclinacao + (wave - float(wave[0]))

    y_min_bar = float(y_rel_bar.min())
    y_end_rel = float(y_rel_bar[-1])
    top_pad = int(math.ceil(espessura + abs(min(0.0, y_min_bar)) + 4.0))
    y_start = float(top_pad)
    y_bar = y_start + y_rel_bar
    altura_patch = max(
        16,
        int(math.ceil(y_start + max(0.0, y_end_rel) + hook_len + espessura + 4.0)),
    )

    half_w_bar = (espessura * 0.5) * (0.94 + 0.06 * np.sin(xs * 0.21 + fase2))
    pressure_bar = 0.94 + 0.06 * np.sin(xs * 0.27 + fase1)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist_bar = np.abs(ys - y_bar[None, :])
    cov_bar = np.clip(half_w_bar[None, :] + 0.65 - dist_bar, 0.0, 1.0)
    base_alpha = 244.0 * max(0.92, min(1.0, pressao))
    alpha_bar_span = np.clip(
        np.rint(base_alpha * cov_bar * pressure_bar[None, :]), 0, 255
    ).astype(np.uint8)

    alpha_total = np.zeros((altura_patch, largura), dtype=np.uint8)
    alpha_total[:, pad_x : pad_x + span] = alpha_bar_span

    hx0 = float(pad_x + span - 1)
    hy0 = float(y_bar[-1])
    y_h0 = max(0, int(math.floor(hy0 - espessura - 1.0)))
    y_h1 = min(altura_patch, int(math.ceil(hy0 + hook_len + espessura + 2.0)))
    x_h0 = max(0, int(math.floor(min(hx0, hx0 + dx_hook) - espessura - 2.0)))
    x_h1 = min(largura, int(math.ceil(max(hx0, hx0 + dx_hook) + espessura + 3.0)))

    if x_h1 > x_h0 and y_h1 > y_h0:
        s_pts = np.linspace(
            0.0, 1.0, max(16, int(math.ceil(hook_len * 2.0))), dtype=np.float32
        )
        px_pts = hx0 + s_pts * dx_hook + min(0.55, 0.6 * escala) * np.sin(s_pts * math.pi)
        py_pts = hy0 + s_pts * hook_len
        half_w_pts = (espessura * 0.5) * np.where(
            s_pts > 0.75, 1.0 - 0.35 * ((s_pts - 0.75) / 0.25), 1.0
        )
        taper_pts = np.where(
            s_pts > 0.75, 1.0 - 0.30 * ((s_pts - 0.75) / 0.25), 1.0
        )
        xg = np.arange(x_h0, x_h1, dtype=np.float32)[None, :, None]
        yg = np.arange(y_h0, y_h1, dtype=np.float32)[:, None, None]
        d = np.sqrt(
            (xg - px_pts[None, None, :]) ** 2 + (yg - py_pts[None, None, :]) ** 2
        )
        cov_pts = (
            np.clip(half_w_pts[None, None, :] + 0.65 - d, 0.0, 1.0)
            * taper_pts[None, None, :]
        )
        alpha_hook = np.clip(
            np.rint(base_alpha * cov_pts.max(axis=2)), 0, 255
        ).astype(np.uint8)
        alpha_total[y_h0:y_h1, x_h0:x_h1] = np.maximum(
            alpha_total[y_h0:y_h1, x_h0:x_h1], alpha_hook
        )

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha_total
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-y_start)


def _criar_patch_radical_fallback(
    largura: int,
    altura: int,
    rgb: tuple[int, int, int],
    escala: float,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float]:
    """Desenha radical sintetico seguro quando o glifo '√' nao existe em glifos/."""
    espessura = _espessura_traco(escala)
    w = max(14, int(largura))
    h = max(20, int(altura))
    alpha = np.zeros((h, w), dtype=np.uint8)
    tip_x = float(w - 2)
    tip_y = espessura * 0.5 + 1.5
    pts = np.array(
        [
            [2, int(round(h * 0.56))],
            [int(round(w * 0.22)), int(round(h * 0.50))],
            [int(round(w * 0.44)), int(round(max(2.0, h - espessura - 1.0)))],
            [int(round(tip_x)), int(round(tip_y))],
        ],
        dtype=np.int32,
    )
    ink_alpha = int(round(240 * max(0.88, min(1.0, pressao))))
    cv2.polylines(
        alpha,
        [pts],
        False,
        ink_alpha,
        max(2, int(round(espessura))),
        lineType=cv2.LINE_AA,
    )
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA"), tip_x, tip_y


def _detectar_ponta_superior_direita(
    alpha_img: Image.Image, espessura: float
) -> tuple[float, float, float, float, float]:
    """Localiza a ponta superior direita real do glifo '√' para ancorar o vinculum."""
    arr = np.asarray(alpha_img)
    mask = arr > 40
    if not np.any(mask):
        mask = arr > 0
    if not np.any(mask):
        w, h = alpha_img.size
        return float(w - 1), 0.0, float(w - 1), 0.0, float(h - 1)

    ys, xs = np.nonzero(mask)
    y_top = int(ys.min())
    y_bot = int(ys.max())
    ink_h = max(1, y_bot - y_top)
    upper = ys <= (y_top + 0.45 * ink_h)
    x_max_upper = int(xs[upper].max())
    tol_x = max(2, int(round(0.06 * arr.shape[1])))
    near_right = upper & (xs >= x_max_upper - tol_x)
    ys_tip = ys[near_right]
    tip_x = float(x_max_upper) - 0.5
    tip_y = float(ys_tip.min()) + min(
        0.5 * float(ys_tip.max() - ys_tip.min()), espessura * 0.45
    )
    return tip_x, tip_y, float(xs.max()), float(y_top), float(y_bot)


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
) -> None:
    """Compoe camada RGBA de regiao estritamente dentro de [x0:x1, y0:y1]."""
    dw, dh = destino.size
    rw, rh = regiao_rgba.size
    if x0 >= dw or y0 >= dh or rw <= 0 or rh <= 0:
        return
    x1 = min(dw, x0 + rw)
    y1 = min(dh, y0 + rh)
    if x1 <= x0 or y1 <= y0:
        return

    src_crop = regiao_rgba.crop((0, 0, x1 - x0, y1 - y0))
    src_arr = np.asarray(src_crop, dtype=np.float32) / 255.0
    if src_crop is not regiao_rgba:
        src_crop.close()
    src_rgb = src_arr[:, :, :3]
    src_a = src_arr[:, :, 3:4]

    bg_crop = destino.crop((x0, y0, x1, y1))
    if modo_escaneado:
        bg_arr = np.asarray(bg_crop.convert("RGBA"), dtype=np.float32) / 255.0
        bg_rgb = bg_arr[:, :, :3]
        bg_a = bg_arr[:, :, 3:4]
        abs_bg = bg_a * (1.0 - bg_rgb)
        abs_src = src_a * (1.0 - src_rgb)
        transmittance = (1.0 - abs_bg) * (1.0 - abs_src)
        abs_out = np.clip(1.0 - transmittance, 0.0, 1.0)
        out_a = abs_out.max(axis=2, keepdims=True)
        safe_a = np.where(out_a > 1e-6, out_a, 1.0)
        out_rgb = np.where(out_a > 1e-6, 1.0 - (abs_out / safe_a), 1.0)
        out_rgba = np.concatenate(
            [np.clip(out_rgb, 0.0, 1.0), np.clip(out_a, 0.0, 1.0)], axis=2
        )
        out_u8 = np.clip(np.rint(out_rgba * 255.0), 0, 255).astype(np.uint8)
        destino.paste(Image.fromarray(out_u8, mode="RGBA"), (x0, y0))
    else:
        bg_rgb = np.asarray(bg_crop.convert("RGB"), dtype=np.float32) / 255.0
        out_rgb = bg_rgb * (1.0 - src_a * (1.0 - src_rgb))
        out_u8 = np.clip(np.rint(out_rgb * 255.0), 0, 255).astype(np.uint8)
        destino.paste(Image.fromarray(out_u8, mode="RGB"), (x0, y0))
    bg_crop.close()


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
            raise ValueError(
                f"max_paginas deve estar entre 1 e {MAX_RENDER_PAGES}."
            )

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
            fundo_base_img, baselines_custom, x_esq, x_dir = _carregar_fundo_personalizado(
                Path(fundo_personalizado),
                can_w,
                can_h,
                line_height_fallback=line_height_px,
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
            usable_w = max(100.0, float(can_w) - margin_left_x - float(MARGIN_RIGHT_PX) * sx)

        dpi_scale = sx
        margin_top_px = float(MARGIN_TOP_PX) * sy
        margin_bottom_px = float(MARGIN_BOTTOM_PX) * sy

    larguras_todas = [
        item["largura"]
        for lista in cache.values()
        for item, _ in lista
    ]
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
            while idx_inicio < len(styled_bloco) and styled_bloco[idx_inicio].char in (" ", "\t"):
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

        tokens_p = _tokenizar_styled_chars(
            styled_corpo, bloco=eh_bloco, latex=latex
        )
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

    def _lut_pressao(pressao: float) -> list[int]:
        chave = int(round(max(0.70, min(1.0, pressao)) * 100.0))
        if chave not in luts_pressao:
            fator = chave / 100.0
            luts_pressao[chave] = [int(round(v * fator)) for v in ALPHA_GAIN_LUT]
        return luts_pressao[chave]

    def _escolher_glifo(ch_sel: str) -> tuple[dict[str, Any], Image.Image]:
        opcoes = cache[ch_sel]
        if len(opcoes) > 1 and ch_sel in ultimo_var_por_char:
            candidatos = [
                i for i in range(len(opcoes)) if i != ultimo_var_por_char[ch_sel]
            ]
            idx_escolhido = rng.choice(candidatos)
        else:
            idx_escolhido = rng.randrange(len(opcoes))
        ultimo_var_por_char[ch_sel] = idx_escolhido
        return opcoes[idx_escolhido]

    def _registrar_ausente(ch_missing: str) -> None:
        ausentes.add(ch_missing)
        if ch_missing not in ausentes_avisados:
            ausentes_avisados.add(ch_missing)
            warnings.warn(
                f"Caractere ausente nos glifos: {ch_missing!r} (U+{ord(ch_missing):04X}). "
                "Inserindo espaco equivalente.",
                UserWarning,
                stacklevel=2,
            )

    def _medir_bounds_ops(
        ops_lista: list[tuple[Image.Image, float, float]], fallback_adv: float
    ) -> tuple[float, float, float]:
        if not ops_lista:
            return fallback_adv, 0.0, 0.0
        min_y = min(ry for _, _, ry in ops_lista)
        max_y = max(ry + im.height for im, _, ry in ops_lista)
        max_x = max(rx + im.width for im, rx, _ in ops_lista)
        return max_x, min_y, max_y

    def _preparar_glifo(
        ch_sel: str,
        ch_rgb: tuple[int, int, int],
        escala_tok: float,
        tracking_tok: float,
        vetor: bool = False,
        alinhar_centro: bool = False,
        pressao: float = 1.0,
        fator_variacao: float = 1.0,
    ) -> tuple[list[tuple[Image.Image, float, float]], float, float, float]:
        """Prepara imagem(ns) rotacionada(s) relativas a x=0 e y=ref_y=0."""
        item, alpha_orig = _escolher_glifo(ch_sel)
        lut = _lut_pressao(pressao)
        fator_eff = (
            min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            if (alinhar_centro or ch_sel in _CHARS_ESTRUTURAIS_LATEX)
            else fator_variacao
        )
        intensidade_glifo = micro_eff * max(0.0, fator_eff)

        if intensidade_glifo <= 0.0:
            scaled_w = max(1, int(round(alpha_orig.width * escala_tok)))
            scaled_h = max(1, int(round(alpha_orig.height * escala_tok)))
            alpha_scaled = alpha_orig.resize(
                (scaled_w, scaled_h), resample=Image.Resampling.LANCZOS
            ).point(lut)

            tintado = Image.new("RGBA", (scaled_w, scaled_h), (*ch_rgb, 255))
            tintado.putalpha(alpha_scaled)

            angle = rng.uniform(-1.5, 1.5)
            rotacionado = tintado.rotate(
                angle, resample=Image.Resampling.BICUBIC, expand=True
            )
            rot_w, rot_h = rotacionado.size
            dy = rng.uniform(-1.0, 1.0) if ritmo_humano else rng.uniform(-1.5, 1.5)

            rel_x = -(rot_w - scaled_w) / 2.0
            if alinhar_centro and item.get("alinhamento") != "centro":
                rel_y = -(rot_h / 2.0) + dy
            else:
                rot_bo = float(item["baseline_offset"]) * escala_tok + (rot_h - scaled_h) / 2.0
                rel_y = -rot_bo + dy
        else:
            usar_centro = alinhar_centro and item.get("alinhamento") != "centro"
            base_angle = (
                rng.uniform(-0.8, 0.8) if alinhar_centro else rng.uniform(-1.5, 1.5)
            )
            alpha_warped, scaled_w, scaled_h, shift_x, shift_y = (
                _aplicar_micro_variacao_glifo(
                    alpha_orig,
                    escala_tok,
                    float(item["baseline_offset"]),
                    pressao,
                    intensidade_glifo,
                    rng,
                    _lut_pressao,
                    alinhar_centro=usar_centro,
                    base_angle=base_angle,
                )
            )
            rotacionado = Image.new("RGBA", alpha_warped.size, (*ch_rgb, 255))
            rotacionado.putalpha(alpha_warped)
            rot_w, rot_h = rotacionado.size
            dy = rng.uniform(-1.0, 1.0)
            rel_x = (scaled_w / 2.0) - shift_x
            rel_y = -shift_y + dy

        ops: list[tuple[Image.Image, float, float]] = [(rotacionado, rel_x, rel_y)]
        min_y = rel_y
        max_y = rel_y + rot_h

        if vetor:
            arrow_ch = (
                "\u20d7"
                if "\u20d7" in cache
                else ("→" if "→" in cache else None)
            )
            if arrow_ch is None:
                _registrar_ausente("\u20d7")
            else:
                _arrow_item, arrow_alpha_orig = _escolher_glifo(arrow_ch)
                arrow_escala = escala_tok * (0.75 if arrow_ch == "\u20d7" else 0.50)
                arrow_w = max(1, int(round(arrow_alpha_orig.width * arrow_escala)))
                arrow_h = max(1, int(round(arrow_alpha_orig.height * arrow_escala)))
                arrow_alpha = arrow_alpha_orig.resize(
                    (arrow_w, arrow_h), resample=Image.Resampling.LANCZOS
                ).point(lut)
                arrow_tint = Image.new("RGBA", (arrow_w, arrow_h), (*ch_rgb, 255))
                arrow_tint.putalpha(arrow_alpha)
                arrow_rot = arrow_tint.rotate(
                    rng.uniform(-1.2, 1.2),
                    resample=Image.Resampling.BICUBIC,
                    expand=True,
                )
                ar_w, ar_h = arrow_rot.size
                arrow_rel_x = (scaled_w / 2.0) - ar_w / 2.0
                gap_y = max(2.0, cell_height_px * 0.03 * escala_tok)
                arrow_rel_y = rel_y - ar_h - gap_y
                ops.append((arrow_rot, arrow_rel_x, arrow_rel_y))
                min_y = min(min_y, arrow_rel_y)

        dx_tracking = (
            tracking_tok
            + rng.uniform(-1.5, 2.0) * max(0.5, escala_tok) * jitter_factor
        )
        advance = max(1.0, scaled_w + dx_tracking)
        return ops, advance, min_y, max_y

    def _preparar_sqrt(
        tok: SqrtToken,
        escala_base: float,
        eh_bloco_ctx: bool,
        pressao_state: list[float],
        fator_variacao: float = 1.0,
        parent_hl_rgb: tuple[int, int, int] | None = None,
        parent_underline: bool = False,
        parent_strikethrough: bool = False,
    ) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float]:
        """Prepara SqrtToken expansivel com glifo '√', conteudo, vinculum e ganchinho."""
        is_script = tok.modo in ("sup", "sub")
        mult = 0.60 if is_script else 1.0
        escala_eff = escala_base * mult
        fator_eff = escala_eff / escala
        eh_bloco_inner = eh_bloco_ctx and tok.bloco and not is_script
        fator_math = min(fator_variacao, _FATOR_ATENUACAO_LATEX)
        p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
        p_ul = tok.underline or parent_underline
        p_st = tok.strikethrough or parent_strikethrough

        inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = _preparar_itens(
            tok.conteudo,
            escala_eff,
            eh_bloco_inner,
            pressao_state,
            fator_variacao=fator_math,
            parent_hl_rgb=p_hl,
            parent_underline=p_ul,
            parent_strikethrough=p_st,
        )
        if not inner_ops:
            inner_min_y = min(inner_min_y, -cell_height_px * 0.45 * escala_eff)
            inner_max_y = max(inner_max_y, 0.10 * cell_height_px * escala_eff)

        espessura_vinc = _espessura_traco(escala_eff)
        clearance_top = (
            max(5.0, cell_height_px * 0.05 * escala_eff)
            + espessura_vinc * 0.5
            + 2.0 * dpi_scale
        )
        clearance_bot = max(2.0, cell_height_px * 0.02 * escala_eff)
        target_vinculum_y = inner_min_y - clearance_top
        ref_base_y = (0.27 * line_height_px * fator_eff) if eh_bloco_inner else 0.0
        target_bottom_y = max(inner_max_y + clearance_bot, ref_base_y)

        pressao_atual = pressao_state[0]

        if "√" in cache:
            item_rad, alpha_rad_orig = _escolher_glifo("√")
            arr_orig = np.asarray(alpha_rad_orig)
            mask_orig = arr_orig > 20
            if np.any(mask_orig):
                ys_ink = np.nonzero(mask_orig)[0]
                orig_ink_h = max(1, int(ys_ink.max() - ys_ink.min() + 1))
            else:
                orig_ink_h = max(1, alpha_rad_orig.height)

            needed_h = max(orig_ink_h * escala_eff, target_bottom_y - target_vinculum_y)
            scale_y = needed_h / float(orig_ink_h)
            stretch_ratio = max(1.0, scale_y / escala_eff)
            scale_x = escala_eff * min(1.35, stretch_ratio ** 0.32)

            rad_w = max(1, int(round(alpha_rad_orig.width * scale_x)))
            rad_h = max(1, int(round(alpha_rad_orig.height * scale_y)))
            pressao_rad = pressao_atual
            rad_angle = rng.uniform(-0.8, 0.8)
            if micro_eff > 0.0:
                intensidade_rad = micro_eff * min(fator_variacao, 0.30)
                pressao_rad = max(
                    0.70,
                    min(
                        1.0,
                        pressao_atual
                        * (1.0 - rng.uniform(0.0, _MICRO_ALPHA_DROP_MAX) * intensidade_rad),
                    ),
                )
                rad_angle += rng.uniform(-_MICRO_ROT_MAX_DEG, _MICRO_ROT_MAX_DEG) * intensidade_rad
            alpha_rad = alpha_rad_orig.resize(
                (rad_w, rad_h), resample=Image.Resampling.LANCZOS
            ).point(_lut_pressao(pressao_rad))
            rad_tint = Image.new("RGBA", (rad_w, rad_h), (*tok.rgb, 255))
            rad_tint.putalpha(alpha_rad)
            rad_rot = rad_tint.rotate(
                rad_angle, resample=Image.Resampling.BICUBIC, expand=True
            )

            tip_x, tip_y, rad_ink_right, _, _ = _detectar_ponta_superior_direita(
                rad_rot.getchannel("A"), espessura_vinc
            )
            if stretch_ratio <= 1.01:
                rot_bo = (
                    float(item_rad["baseline_offset"]) * scale_y
                    + (rad_rot.height - rad_h) / 2.0
                )
                default_rel_y = ref_base_y - rot_bo
                if default_rel_y + tip_y <= target_vinculum_y:
                    rad_rel_y = default_rel_y
                    vinculum_y = rad_rel_y + tip_y
                else:
                    vinculum_y = target_vinculum_y
                    rad_rel_y = vinculum_y - tip_y
            else:
                vinculum_y = target_vinculum_y
                rad_rel_y = vinculum_y - tip_y
        else:
            _registrar_ausente("√")
            rad_fb_w = max(16, int(round(fallback_w * fator_eff * 1.05)))
            rad_fb_h = max(
                24,
                int(round(target_bottom_y - target_vinculum_y + espessura_vinc + 3.0)),
            )
            rad_rot, tip_x, tip_y = _criar_patch_radical_fallback(
                rad_fb_w, rad_fb_h, tok.rgb, escala_eff, pressao=pressao_atual
            )
            vinculum_y = target_vinculum_y
            rad_rel_y = vinculum_y - tip_y
            rad_ink_right = tip_x

        gap_inner = max(3.0, fallback_w * 0.12 * fator_eff)
        inner_x0 = max(tip_x, rad_ink_right) + gap_inner
        folga_gancho = 10.0 * dpi_scale * max(0.8, min(1.2, escala_eff / 0.55))
        pad_right = max(5.0, fallback_w * 0.18 * fator_eff) + folga_gancho
        vinc_x0 = tip_x - 1.0
        vinc_x1 = (
            inner_x0
            + max(inner_vis_w, fallback_w * 0.6 * fator_eff)
            + pad_right
        )
        altura_expr = max(16.0, target_bottom_y - vinculum_y)
        vinc_patch, v_ox, v_oy = _criar_patch_vinculum_e_gancho(
            vinc_x1 - vinc_x0,
            altura_expr,
            tok.rgb,
            escala_eff,
            rng,
            pressao=pressao_atual,
        )

        sqrt_ops: list[tuple[Image.Image, float, float]] = []
        rad_x0 = 0.0
        idx_ops: list[tuple[Image.Image, float, float]] = []
        idx_vis_w = 0.0
        idx_max_y = 0.0
        if tok.indice:
            idx_ops, _, idx_vis_w, _, idx_max_y = _preparar_itens(
                tok.indice,
                escala_eff * 0.55,
                False,
                pressao_state,
                fator_variacao=fator_math,
                parent_hl_rgb=p_hl,
                parent_underline=p_ul,
                parent_strikethrough=p_st,
            )
            rad_x0 = max(0.0, idx_vis_w - rad_rot.width * 0.28)

        sqrt_ops.append((rad_rot, rad_x0, rad_rel_y))
        if idx_ops:
            idx_x0 = max(0.0, rad_x0 + rad_rot.width * 0.28 - idx_vis_w)
            idx_y0 = vinculum_y + (target_bottom_y - vinculum_y) * 0.38 - idx_max_y
            for im_op, ix, iy in idx_ops:
                sqrt_ops.append((im_op, idx_x0 + ix, idx_y0 + iy))
        for im_op, ix, iy in inner_ops:
            sqrt_ops.append((im_op, rad_x0 + inner_x0 + ix, iy))
        sqrt_ops.append((vinc_patch, rad_x0 + vinc_x0 + v_ox, vinculum_y + v_oy))

        rel_baseline_eq = (
            (0.27 * line_height_px * (escala_base / escala)) if eh_bloco_ctx else 0.0
        )
        if tok.modo == "sup":
            script_shift_y = rel_baseline_eq - cell_height_px * 0.32 * escala_base
            sqrt_ops = [(im_op, sx, sy + script_shift_y) for im_op, sx, sy in sqrt_ops]
        elif tok.modo == "sub":
            script_shift_y = rel_baseline_eq + cell_height_px * 0.18 * escala_base
            sqrt_ops = [(im_op, sx, sy + script_shift_y) for im_op, sx, sy in sqrt_ops]

        sqrt_vis_w, sqrt_min_y, sqrt_max_y = _medir_bounds_ops(
            sqrt_ops, rad_x0 + inner_x0 + inner_adv
        )
        sqrt_adv = (
            max(rad_x0 + vinc_x0 + v_ox + vinc_patch.width, rad_x0 + inner_x0 + inner_adv)
            + base_tracking * fator_eff * 0.6
        )
        return sqrt_ops, sqrt_adv, sqrt_vis_w, sqrt_min_y, sqrt_max_y

    def _preparar_item(
        tok: RenderItem,
        escala_base: float,
        eh_bloco_ctx: bool,
        pressao_state: list[float],
        prev_alto: bool = False,
        fator_variacao: float = 1.0,
        parent_hl_rgb: tuple[int, int, int] | None = None,
        parent_underline: bool = False,
        parent_strikethrough: bool = False,
    ) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float, bool]:
        """Prepara um RenderItem (RenderToken, FractionToken, TallOpToken ou SqrtToken)."""
        fator_rel = escala_base / escala
        space_base = space_w * fator_rel
        fallback_base = fallback_w * fator_rel
        tracking_base = base_tracking * fator_rel

        if isinstance(tok, TallOpToken):
            fator_math = min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
            p_ul = tok.underline or parent_underline
            p_st = tok.strikethrough or parent_strikethrough
            escala_op = escala_base * _ESCALA_OPERADOR_ALTO
            tracking_op = tracking_base * 0.65
            ops: list[tuple[Image.Image, float, float]] = []
            cursor = 0.0
            if tok.char not in cache:
                _registrar_ausente(tok.char)
                cursor += fallback_base * _ESCALA_OPERADOR_ALTO + tracking_op
            else:
                g_ops, adv, _, _ = _preparar_glifo(
                    tok.char,
                    tok.rgb,
                    escala_op,
                    tracking_op,
                    vetor=False,
                    alinhar_centro=True,
                    pressao=pressao_state[0],
                    fator_variacao=fator_math,
                )
                ops.extend(g_ops)
                cursor += adv

            lim_w = 0.0
            if tok.sup:
                sup_ops, sup_adv, _, _, _ = _preparar_itens(
                    tok.sup,
                    escala_base,
                    False,
                    pressao_state,
                    fator_variacao=fator_math,
                    parent_hl_rgb=p_hl,
                    parent_underline=p_ul,
                    parent_strikethrough=p_st,
                )
                sup_y = -0.14 * glyph_line_ref_px * fator_rel
                for im_op, rx, ry in sup_ops:
                    ops.append((im_op, cursor + rx, sup_y + ry))
                lim_w = max(lim_w, sup_adv)
            if tok.sub:
                sub_ops, sub_adv, _, _, _ = _preparar_itens(
                    tok.sub,
                    escala_base,
                    False,
                    pressao_state,
                    fator_variacao=fator_math,
                    parent_hl_rgb=p_hl,
                    parent_underline=p_ul,
                    parent_strikethrough=p_st,
                )
                sub_y = 0.44 * glyph_line_ref_px * fator_rel
                for im_op, rx, ry in sub_ops:
                    ops.append((im_op, cursor + rx, sub_y + ry))
                lim_w = max(lim_w, sub_adv)
            cursor += lim_w
            vis_w, min_y, max_y = _medir_bounds_ops(ops, cursor)
            return ops, cursor, vis_w, min_y, max_y, True

        if isinstance(tok, FractionToken):
            fator_math = min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
            p_ul = tok.underline or parent_underline
            p_st = tok.strikethrough or parent_strikethrough
            escala_frac = escala_base * _ESCALA_FRACAO
            num_ops, _, num_vis_w, _, num_max_y = _preparar_itens(
                tok.numerador,
                escala_frac,
                False,
                pressao_state,
                fator_variacao=fator_math,
                parent_hl_rgb=p_hl,
                parent_underline=p_ul,
                parent_strikethrough=p_st,
            )
            den_ops, _, den_vis_w, den_min_y, _ = _preparar_itens(
                tok.denominador,
                escala_frac,
                False,
                pressao_state,
                fator_variacao=fator_math,
                parent_hl_rgb=p_hl,
                parent_underline=p_ul,
                parent_strikethrough=p_st,
            )
            pad_bar = max(6.0, fallback_base * 0.20)
            frac_w = max(num_vis_w, den_vis_w, fallback_base * 0.9) + 2.0 * pad_bar
            gap_frac = max(4.0, cell_height_px * 0.06 * escala_base)

            ops = []
            num_base_y = -gap_frac - max(0.0, num_max_y)
            num_start_x = (frac_w - num_vis_w) / 2.0
            for im_op, rx, ry in num_ops:
                ops.append((im_op, num_start_x + rx, num_base_y + ry))

            bar_patch, bar_ox, bar_oy = _criar_patch_barra_fracao(
                frac_w, tok.rgb, escala_base, rng, pressao=pressao_state[0]
            )
            ops.append((bar_patch, bar_ox, bar_oy))

            den_base_y = gap_frac - min(
                den_min_y, -cell_height_px * 0.45 * escala_frac
            )
            den_start_x = (frac_w - den_vis_w) / 2.0
            for im_op, rx, ry in den_ops:
                ops.append((im_op, den_start_x + rx, den_base_y + ry))

            adv = frac_w + tracking_base
            vis_w, min_y, max_y = _medir_bounds_ops(ops, frac_w)
            return ops, adv, vis_w, min_y, max_y, True

        if isinstance(tok, SqrtToken):
            s_ops, s_adv, s_vis_w, s_min_y, s_max_y = _preparar_sqrt(
                tok,
                escala_base,
                eh_bloco_ctx,
                pressao_state,
                fator_variacao=fator_variacao,
                parent_hl_rgb=parent_hl_rgb,
                parent_underline=parent_underline,
                parent_strikethrough=parent_strikethrough,
            )
            return s_ops, s_adv, s_vis_w, s_min_y, s_max_y, True

        if isinstance(tok, (MatrixToken, CasesToken, AlignedToken)):
            fator_math = min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
            p_ul = tok.underline or parent_underline
            p_st = tok.strikethrough or parent_strikethrough
            is_matrix = isinstance(tok, MatrixToken)
            is_cases = isinstance(tok, CasesToken)
            is_aligned = isinstance(tok, AlignedToken)

            escala_cell = (
                max(0.10, escala_base * 0.90)
                if is_matrix
                else (max(0.10, escala_base * 0.94) if is_cases else escala_base)
            )
            fator_cell = escala_cell / escala
            fallback_cell = fallback_w * fator_cell

            prepared_rows: list[
                list[tuple[list[tuple[Image.Image, float, float]], float, float, float, float]]
            ] = []
            num_cols = max((len(r) for r in tok.linhas), default=0)
            col_widths = [0.0] * num_cols
            row_asc: list[float] = []
            row_desc: list[float] = []
            min_asc = cell_height_px * 0.34 * escala_cell
            min_desc = cell_height_px * 0.16 * escala_cell

            for raw_row in tok.linhas:
                p_row: list[
                    tuple[list[tuple[Image.Image, float, float]], float, float, float, float]
                ] = []
                asc_r = min_asc
                desc_r = min_desc
                for c_idx, cell_toks in enumerate(raw_row):
                    if cell_toks:
                        c_ops, c_adv, _, c_min_y, c_max_y = _preparar_itens(
                            cell_toks,
                            escala_cell,
                            True,
                            pressao_state,
                            fator_variacao=fator_math,
                            parent_hl_rgb=p_hl,
                            parent_underline=p_ul,
                            parent_strikethrough=p_st,
                        )
                    else:
                        c_ops, c_adv, c_min_y, c_max_y = [], 0.0, 0.0, 0.0
                    if c_ops:
                        c_min_x = min(rx for _, rx, _ in c_ops)
                        c_max_x = max(rx + im_op.width for im_op, rx, _ in c_ops)
                        c_w = max(0.0, c_max_x - c_min_x)
                        c_ops = [(im_op, rx - c_min_x, ry) for im_op, rx, ry in c_ops]
                        asc_r = max(asc_r, -c_min_y)
                        desc_r = max(desc_r, c_max_y)
                    else:
                        c_w = max(0.0, c_adv)
                    if c_idx < num_cols:
                        col_widths[c_idx] = max(col_widths[c_idx], c_w)
                    p_row.append((c_ops, c_w, c_min_y, c_max_y, c_adv))
                prepared_rows.append(p_row)
                row_asc.append(asc_r)
                row_desc.append(desc_r)

            if not prepared_rows:
                prepared_rows = [[]]
                row_asc = [min_asc]
                row_desc = [min_desc]

            row_gap = (
                max(10.0, cell_height_px * 0.14 * escala_cell)
                if is_aligned
                else max(12.0, cell_height_px * 0.16 * escala_cell)
            )
            row_heights = [a + d for a, d in zip(row_asc, row_desc, strict=True)]
            total_h = sum(row_heights) + max(0, len(row_heights) - 1) * row_gap
            center_y = 0.0 if eh_bloco_ctx else (-0.24 * glyph_line_ref_px * fator_rel)
            top_y = center_y - total_h * 0.5

            row_origin_y: list[float] = []
            y_cur = top_y
            for a_r, d_r in zip(row_asc, row_desc, strict=True):
                row_origin_y.append(y_cur + a_r)
                y_cur += a_r + d_r + row_gap

            # Posicoes horizontais das colunas
            col_x: list[float] = []
            x_cur = 0.0
            if is_aligned:
                pair_gap = max(4.0, space_base * 0.35)
                group_gap = max(24.0, fallback_base * 1.45)
                for c_idx, cw in enumerate(col_widths):
                    col_x.append(x_cur)
                    x_cur += cw + (pair_gap if (c_idx % 2 == 0) else group_gap)
                body_w = max(
                    0.0,
                    x_cur
                    - (
                        (pair_gap if ((num_cols - 1) % 2 == 0) else group_gap)
                        if num_cols > 0
                        else 0.0
                    ),
                )
            elif is_cases:
                col_gap = max(24.0, fallback_cell * 1.45)
                for cw in col_widths:
                    col_x.append(x_cur)
                    x_cur += cw + col_gap
                body_w = max(0.0, x_cur - (col_gap if num_cols > 0 else 0.0))
            else:
                col_gap = max(16.0, fallback_cell * 0.95)
                for cw in col_widths:
                    col_x.append(x_cur)
                    x_cur += cw + col_gap
                body_w = max(0.0, x_cur - (col_gap if num_cols > 0 else 0.0))

            ops_lvl3: list[tuple[Image.Image, float, float]] = []
            delim_h = total_h + max(10.0, 14.0 * escala_base)
            gap_delim = max(6.0, 10.0 * escala_base)
            cursor_x = 0.0

            if is_matrix and tok.delimitador_esq is not None:
                d_patch, d_ox, d_oy, d_w = _criar_patch_delimitador_alto(
                    tok.delimitador_esq,
                    delim_h,
                    tok.rgb,
                    escala_base,
                    rng,
                    ritmo_humano=ritmo_humano,
                    pressao=pressao_state[0],
                )
                ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
                cursor_x += d_w + gap_delim
            elif is_cases:
                d_patch, d_ox, d_oy, d_w = _criar_patch_delimitador_alto(
                    "{",
                    delim_h,
                    tok.rgb,
                    escala_base,
                    rng,
                    ritmo_humano=ritmo_humano,
                    pressao=pressao_state[0],
                )
                ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
                cursor_x += d_w + max(8.0, 12.0 * escala_base)

            body_x0 = cursor_x
            for r_idx, p_row in enumerate(prepared_rows):
                oy_r = row_origin_y[r_idx]
                for c_idx, (c_ops, c_w, _, _, _) in enumerate(p_row):
                    if not c_ops:
                        continue
                    if is_aligned:
                        # Convencao LaTeX: colunas 0,2,4... alinhadas a direita; 1,3,5... a esquerda
                        if c_idx % 2 == 0:
                            cx_pos = body_x0 + col_x[c_idx] + (col_widths[c_idx] - c_w)
                        else:
                            cx_pos = body_x0 + col_x[c_idx]
                    elif is_cases:
                        cx_pos = body_x0 + col_x[c_idx]
                    else:
                        cx_pos = (
                            body_x0
                            + col_x[c_idx]
                            + (col_widths[c_idx] - c_w) * 0.5
                        )
                    for im_op, rx, ry in c_ops:
                        ops_lvl3.append((im_op, cx_pos + rx, oy_r + ry))

            cursor_x = body_x0 + body_w
            if is_matrix and tok.delimitador_dir is not None:
                cursor_x += gap_delim
                d_patch, d_ox, d_oy, d_w = _criar_patch_delimitador_alto(
                    tok.delimitador_dir,
                    delim_h,
                    tok.rgb,
                    escala_base,
                    rng,
                    ritmo_humano=ritmo_humano,
                    pressao=pressao_state[0],
                )
                ops_lvl3.append((d_patch, cursor_x + d_ox, center_y + d_oy))
                cursor_x += d_w

            vis_w, min_y, max_y = _medir_bounds_ops(ops_lvl3, cursor_x)
            adv = max(cursor_x, vis_w) + tracking_base
            return ops_lvl3, adv, vis_w, min_y, max_y, True

        if isinstance(tok, BoxedToken):
            fator_math = min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            p_hl = tok.highlight_rgb if tok.highlight_rgb is not None else parent_hl_rgb
            p_ul = tok.underline or parent_underline
            p_st = tok.strikethrough or parent_strikethrough
            eh_bloco_inner = eh_bloco_ctx or tok.bloco
            if tok.conteudo:
                inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = (
                    _preparar_itens(
                        tok.conteudo,
                        escala_base,
                        eh_bloco_inner,
                        pressao_state,
                        fator_variacao=fator_math,
                        parent_hl_rgb=p_hl,
                        parent_underline=p_ul,
                        parent_strikethrough=p_st,
                    )
                )
            else:
                inner_ops, inner_adv, inner_vis_w, inner_min_y, inner_max_y = (
                    [],
                    fallback_base * 0.8,
                    fallback_base * 0.8,
                    -cell_height_px * 0.45 * escala_base,
                    cell_height_px * 0.10 * escala_base,
                )
            if inner_ops:
                min_ix = min(rx for _, rx, _ in inner_ops)
                max_ix = max(rx + im_op.width for im_op, rx, _ in inner_ops)
                min_iy = min(ry for _, _, ry in inner_ops)
                max_iy = max(ry + im_op.height for im_op, _, ry in inner_ops)
            else:
                min_ix = 0.0
                max_ix = max(fallback_base * 0.8, inner_vis_w)
                min_iy = inner_min_y
                max_iy = inner_max_y
            cont_w = max(8.0, max_ix - min_ix)
            cont_h = max(12.0, max_iy - min_iy)
            box_patch, box_ox, box_oy, pad_x, pad_y, box_w, _box_h = (
                _criar_patch_caixa_boxed(
                    cont_w,
                    cont_h,
                    tok.rgb,
                    escala_base,
                    rng,
                    ritmo_humano=ritmo_humano,
                    pressao=pressao_state[0],
                )
            )
            box_ops: list[tuple[Image.Image, float, float]] = []
            for im_op, rx, ry in inner_ops:
                box_ops.append((im_op, (rx - min_ix) + pad_x, ry))
            box_ops.append((box_patch, box_ox, min_iy - pad_y + box_oy))
            vis_w, min_y, max_y = _medir_bounds_ops(box_ops, max(box_w, inner_adv))
            adv = max(box_w, vis_w) + tracking_base
            return box_ops, adv, vis_w, min_y, max_y, _contem_elemento_alto(tok)

        # RenderToken
        assert isinstance(tok, RenderToken)
        is_script = tok.modo in ("sup", "sub")
        mult = tok.escala_mult * (0.60 if is_script else 1.0)
        escala_tok = escala_base * mult
        tracking_tok = tracking_base * (0.65 if is_script else tok.escala_mult)

        if tok.char == "\t":
            adv_tab = recuo_tab_px * fator_rel
            return [], adv_tab, adv_tab, 0.0, 0.0, False

        if tok.char == " ":
            if ritmo_humano:
                pressao_state[0] = rng.uniform(0.88, 1.0)
            space_tok = space_base * mult
            adv = space_tok + rng.uniform(-2.0, 2.0) * max(0.5, escala_base)
            return [], adv, adv, 0.0, 0.0, bool(tok.modo == "sup" and prev_alto)

        if tok.char in _CHARS_RETICENCIAS_SINTETICAS and tok.char not in cache:
            center_ref_y = 0.0 if (tok.alinhar_centro and eh_bloco_ctx) else (
                (0.27 * line_height_px * fator_rel if eh_bloco_ctx else 0.0)
                - cell_height_px * 0.24 * escala_base
            )
            r_patch, r_ox, r_oy, r_w = _criar_patch_reticencias(
                tok.char,
                tok.rgb,
                escala_tok,
                rng,
                ritmo_humano=ritmo_humano,
                pressao=pressao_state[0],
            )
            ops_ret = [(r_patch, r_ox + r_w * 0.5, center_ref_y + r_oy)]
            vis_w, min_y, max_y = _medir_bounds_ops(ops_ret, r_w)
            return ops_ret, max(r_w, vis_w) + tracking_tok, vis_w, min_y, max_y, False

        rel_baseline_eq = (0.27 * line_height_px * fator_rel) if eh_bloco_ctx else 0.0
        if tok.alinhar_centro and eh_bloco_ctx:
            ref_y = 0.0
        elif tok.modo == "sup":
            if eh_bloco_ctx and prev_alto:
                ref_y = -0.30 * glyph_line_ref_px * fator_rel
            else:
                ref_y = rel_baseline_eq - cell_height_px * 0.32 * escala_base
        elif tok.modo == "sub":
            ref_y = rel_baseline_eq + cell_height_px * 0.18 * escala_base
        else:
            ref_y = rel_baseline_eq

        eh_alto = bool(
            (tok.alinhar_centro and tok.escala_mult > 1.0)
            or (tok.modo == "sup" and prev_alto)
        )
        ch_eff = _resolver_char_token(tok, cache)
        if ch_eff not in cache:
            _registrar_ausente(tok.fallback_char or tok.char)
            adv = fallback_base * mult + tracking_tok
            return [], adv, adv, 0.0, 0.0, eh_alto

        fator_tok = (
            min(fator_variacao, _FATOR_ATENUACAO_LATEX)
            if (eh_bloco_ctx or tok.alinhar_centro or tok.escala_mult > 1.0 or is_script)
            else fator_variacao
        )
        g_ops, adv, g_min_y, g_max_y = _preparar_glifo(
            ch_eff,
            tok.rgb,
            escala_tok,
            tracking_tok,
            vetor=tok.vetor,
            alinhar_centro=(tok.alinhar_centro and eh_bloco_ctx),
            pressao=pressao_state[0],
            fator_variacao=fator_tok,
        )
        ops = [(im_op, rx, ref_y + ry) for im_op, rx, ry in g_ops]
        vis_w, min_y, max_y = _medir_bounds_ops(ops, adv)
        if not ops:
            min_y, max_y = ref_y + g_min_y, ref_y + g_max_y
        return ops, adv, vis_w, min_y, max_y, eh_alto

    def _preparar_itens(
        tokens_seq: tuple[RenderItem, ...] | list[RenderItem],
        escala_base: float,
        eh_bloco_ctx: bool,
        pressao_state: list[float],
        fator_variacao: float = 1.0,
        parent_hl_rgb: tuple[int, int, int] | None = None,
        parent_underline: bool = False,
        parent_strikethrough: bool = False,
    ) -> tuple[list[tuple[Image.Image, float, float]], float, float, float, float]:
        """Prepara sequencia de RenderItems relativos a x=0, y=0."""
        ops: list[tuple[Image.Image, float, float]] = []
        sub_meta: list[
            tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
        ] = []
        cursor = 0.0
        min_y = 0.0
        max_y = 0.0
        max_ink_x = 0.0
        tem_ink = False
        prev_alto = False

        for tok in tokens_seq:
            i_ops, adv, _, _, _, eh_alto = _preparar_item(
                tok,
                escala_base,
                eh_bloco_ctx,
                pressao_state,
                prev_alto=prev_alto,
                fator_variacao=fator_variacao,
                parent_hl_rgb=parent_hl_rgb,
                parent_underline=parent_underline,
                parent_strikethrough=parent_strikethrough,
            )
            sub_meta.append((tok, cursor, adv, i_ops))
            for im_op, rx, ry in i_ops:
                px_x = cursor + rx
                ops.append((im_op, px_x, ry))
                if not tem_ink:
                    min_y = ry
                    max_y = ry + im_op.height
                    tem_ink = True
                else:
                    min_y = min(min_y, ry)
                    max_y = max(max_y, ry + im_op.height)
                max_ink_x = max(max_ink_x, px_x + im_op.width)
            cursor += adv
            prev_alto = eh_alto

        visual_w = max_ink_x if tem_ink else cursor

        has_inner_deco = any(
            (
                getattr(t, "highlight_rgb", None) is not None
                and getattr(t, "highlight_rgb", None) != parent_hl_rgb
            )
            or (bool(getattr(t, "underline", False)) and not parent_underline)
            or (bool(getattr(t, "strikethrough", False)) and not parent_strikethrough)
            for t, _, _, _ in sub_meta
        )
        if has_inner_deco:
            fator_rel_d = escala_base / escala
            base_y_deco = (0.27 * line_height_px * fator_rel_d) if eh_bloco_ctx else 0.0
            hl_ops_sub: list[tuple[Image.Image, float, float]] = []
            hl_runs_sub = _render_decorations_runs(
                sub_meta,
                lambda t: (
                    getattr(t, "highlight_rgb", None) is not None
                    and getattr(t, "highlight_rgb", None) != parent_hl_rgb
                ),
                lambda t: getattr(t, "highlight_rgb", None),
            )
            for hl_rgb, hx0, hx1, h_min_y, h_max_y in hl_runs_sub:
                if hl_rgb is None or hx1 <= hx0:
                    continue
                band_top = min(
                    h_min_y - 2.0 * dpi_scale,
                    base_y_deco - cell_height_px * 0.44 * escala_base,
                )
                band_bot = max(
                    h_max_y + 1.0 * dpi_scale,
                    base_y_deco + cell_height_px * 0.08 * escala_base,
                )
                band_h = max(14.0, band_bot - band_top)
                rgb_u8, alpha_u8, h_ox, h_oy = _criar_patch_marca_texto(
                    hx1 - hx0,
                    band_h,
                    hl_rgb,
                    escala_base,
                    rng,
                    ritmo_humano=ritmo_humano,
                )
                hl_rgba = np.empty((rgb_u8.shape[0], rgb_u8.shape[1], 4), dtype=np.uint8)
                hl_rgba[:, :, :3] = rgb_u8
                hl_rgba[:, :, 3] = alpha_u8
                hl_ops_sub.append(
                    (Image.fromarray(hl_rgba, mode="RGBA"), hx0 + h_ox, band_top + h_oy)
                )

            fg_ops_sub: list[tuple[Image.Image, float, float]] = []
            if not parent_underline:
                ul_runs_sub = _render_decorations_runs(
                    sub_meta,
                    lambda t: bool(getattr(t, "underline", False)),
                    lambda t: t.rgb,
                )
                ul_offset_y = base_y_deco + max(
                    4.0 * dpi_scale, cell_height_px * 0.09 * escala_base
                )
                for u_rgb, ux0, ux1, _, u_max_y in ul_runs_sub:
                    if ux1 <= ux0:
                        continue
                    u_y = max(ul_offset_y, u_max_y + 3.0 * dpi_scale)
                    u_patch, u_ox, u_oy = _criar_patch_sublinhado(
                        ux1 - ux0,
                        u_rgb,
                        escala_base,
                        rng,
                        ritmo_humano=ritmo_humano,
                    )
                    fg_ops_sub.append((u_patch, ux0 + u_ox, u_y + u_oy))

            if not parent_strikethrough:
                st_runs_sub = _render_decorations_runs(
                    sub_meta,
                    lambda t: bool(getattr(t, "strikethrough", False)),
                    lambda t: t.rgb,
                )
                for s_rgb, sx0, sx1, s_min_y, s_max_y in st_runs_sub:
                    if sx1 <= sx0:
                        continue
                    has_tall_sub = any(
                        (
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
                        )
                        for tok, cx, adv, _ in sub_meta
                        if bool(getattr(tok, "strikethrough", False))
                        and not _item_is_blank_space(tok)
                        and tok.rgb == s_rgb
                        and (cx + max(adv, 1.0)) >= (sx0 - 1.0)
                        and cx <= (sx1 + 1.0)
                    )
                    is_tall_sub_span = (
                        s_max_y - s_min_y
                    ) > cell_height_px * 0.72 * escala_base
                    if (has_tall_sub or is_tall_sub_span) and s_max_y > s_min_y:
                        st_offset_y = (s_min_y + s_max_y) * 0.5
                    else:
                        st_offset_y = base_y_deco - max(
                            3.0 * dpi_scale,
                            min(
                                max(0.0, base_y_deco - s_min_y) * 0.35
                                if s_min_y < base_y_deco - 2.0
                                else cell_height_px * 0.13 * escala_base,
                                cell_height_px * 0.20 * escala_base,
                            ),
                        )
                    s_patch, s_ox, s_oy = _criar_patch_rasura(
                        sx1 - sx0,
                        s_rgb,
                        escala_base,
                        rng,
                        ritmo_humano=ritmo_humano,
                    )
                    fg_ops_sub.append((s_patch, sx0 + s_ox, st_offset_y + s_oy))

            if hl_ops_sub or fg_ops_sub:
                ops = hl_ops_sub + ops + fg_ops_sub

        return ops, cursor, visual_w, min_y, max_y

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
                _incluir_bbox(gx_e, ref_y_ext + onda_g, gx_e + adv_e, ref_y_ext + onda_g)

        if deco_extents:
            for dx0, dy0, dx1, dy1 in deco_extents:
                _incluir_bbox(dx0, dy0, dx1, dy1)

        if min_x_line is None or min_y_line is None or max_x_line is None or max_y_line is None:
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
        if ritmo_humano:
            margem_drift = max(
                -6.5 * dpi_scale,
                min(
                    6.5 * dpi_scale,
                    0.65 * margem_drift + rng.uniform(-3.2, 3.2) * dpi_scale,
                ),
            )
            cursor_x_local = margin_left_x + margem_drift
            wave_amp_local = rng.uniform(1.5, 2.5) * dpi_scale
            wave_phase_local = rng.uniform(0.0, math.tau)
            wave_freq_local = rng.uniform(1.0, 2.0) * math.tau / max(400.0, usable_w)
            pressao_local = [rng.uniform(0.88, 1.0)]
        else:
            cursor_x_local = margin_left_x
            wave_amp_local = 0.0
            wave_phase_local = 0.0
            wave_freq_local = 0.0
            pressao_local = [1.0]

        prev_alto_local = False
        preparados_local: list[
            tuple[RenderItem, list[tuple[Image.Image, float, float]], float]
        ] = []
        for item_tok in linha_itens:
            i_ops, adv, _, _, _, eh_alto = _preparar_item(
                item_tok,
                escala_linha,
                eh_bloco_flag,
                pressao_local,
                prev_alto=prev_alto_local,
            )
            preparados_local.append((item_tok, i_ops, adv))
            prev_alto_local = eh_alto

        if forcar_centralizar or (eh_bloco_flag and centralizar_equacoes):
            cur_rel = 0.0
            ink_min: float | None = None
            ink_max: float | None = None
            for _, i_ops, adv in preparados_local:
                for im_op, rx, _ in i_ops:
                    x0 = cur_rel + rx
                    x1 = x0 + im_op.width
                    ink_min = x0 if ink_min is None else min(ink_min, x0)
                    ink_max = x1 if ink_max is None else max(ink_max, x1)
                cur_rel += adv
            if ink_min is None or ink_max is None:
                ink_min = 0.0
                ink_max = cur_rel
            largura_eq = ink_max - ink_min
            if largura_eq < usable_w:
                x_ini = margin_left_x + (usable_w - largura_eq) / 2.0
                if eh_bloco_flag and not forcar_centralizar and ritmo_humano:
                    x_ini += (
                        rng.choice((-1.0, 1.0)) * rng.uniform(8.0, 18.0) * dpi_scale
                        + margem_drift
                    )
                x_ini = max(
                    margin_left_x,
                    min(x_ini, margin_left_x + usable_w - largura_eq),
                )
                cursor_x_local = x_ini - ink_min

        linha_meta: list[
            tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
        ] = []
        cur_pos_x = cursor_x_local
        line_min_y: float | None = None
        line_max_y: float | None = None
        for item_tok, i_ops, adv in preparados_local:
            linha_meta.append((item_tok, cur_pos_x, adv, i_ops))
            for im_op, _, ry in i_ops:
                line_min_y = ry if line_min_y is None else min(line_min_y, ry)
                line_max_y = (
                    (ry + im_op.height)
                    if line_max_y is None
                    else max(line_max_y, ry + im_op.height)
                )
            cur_pos_x += adv

        return (
            linha_meta,
            wave_amp_local,
            wave_phase_local,
            wave_freq_local,
            line_min_y if line_min_y is not None else 0.0,
            line_max_y if line_max_y is not None else 0.0,
            cursor_x_local,
        )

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
                ub = _ink_bbox_alpha(np.asarray(u_patch.getchannel("A")), dest_ux, dest_uy)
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
                sb = _ink_bbox_alpha(np.asarray(s_patch.getchannel("A")), dest_sx, dest_sy)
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
                        cap_stream = [(ch, img_block.caption_rgb) for ch in img_block.caption]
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
                    ((len(cap_lines) * line_height_px + pad_after) if box_mode else (line_height_px * 1.15))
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
                    box_inner_h = max(24.0, float(can_h) - margin_top_px - margin_bottom_px)
                    max_fig_h = min(
                        box_inner_h,
                        max(24.0, float(can_h) - margin_bottom_px - fig_top - caption_reserve),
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
                    (box_mode or linha_idx < len(baselines_custom))
                    and _baseline_em_idx(linha_idx) - line_height_px * 0.55 < target_next_y
                ):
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
            precisa_quebra = (
                linha_idx > start_linha_idx
                and (
                    linha_idx >= len(baselines_custom)
                    or (eh_bloco and (linha_idx + 1 >= len(baselines_custom)))
                )
            )
        else:
            precisa_quebra = (
                baseline_y > start_baseline_y
                and (
                    baseline_y > can_h - margin_bottom_px
                    or (eh_bloco and (baseline_y + line_height_px > can_h - margin_bottom_px))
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
                has_content_box = any(not _item_is_blank_space(t) for t, _, _, _ in linha_meta_box)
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
                    cur_b = _baseline_em_idx(cur_linha_idx) if baselines_custom else start_baseline_y
                    gap_b = (
                        (baselines_custom[cur_linha_idx + 1] - cur_b)
                        if (cur_linha_idx + 1 < len(baselines_custom))
                        else line_height_px
                    )
                else:
                    idx_b = min(cur_linha_idx, len(baselines_custom) - 1)
                    cur_b = baselines_custom[idx_b] if baselines_custom else start_baseline_y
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
                def_ref = (cur_baseline_y + 0.54 * line_height_px) if is_bloco else cur_baseline_y
            cur_top_limit = margin_top_px if (box_mode and at_top_l) else (cur_b - 0.72 * line_height_px)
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
            has_content_l3 = any(not _item_is_blank_space(t) for t, _, _, _ in linha_meta_l3)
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
            while (
                (box_mode or linha_idx < len(baselines_custom))
                and _baseline_em_idx(linha_idx) - 0.72 * line_height_px < target_next_y_l3
            ):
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


def renderizar_lista_pdf_regioes(
    documento: str | Path | bytes,
    regioes: list[dict[str, Any]],
    dir_glifos: str | Path = "glifos",
    *,
    cor_hex: str = "#141414",
    escala: float = 0.68,
    espacamento: float = 0.85,
    ritmo_humano: bool = True,
    micro_variacao: float = MICRO_VARIACAO_DEFAULT,
    usar_latex: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    dpi: int = DOCUMENT_EXPORT_DPI,
    page_index: int | None = None,
    saida_pdf: str | Path | None = None,
    filename: str | None = None,
    retornar_paginas: bool = True,
) -> dict[str, Any]:
    """Renderiza regioes manuscritas sobre todas (ou uma) pagina de um PDF ou imagem."""
    escala = _validate_finite_float(escala, "escala", positive=True)
    espacamento = _validate_finite_float(espacamento, "espacamento", positive=True)
    if seed is not None:
        seed = _validate_strict_int(seed, "seed")
    parse_hex_color(cor_hex)
    micro_norm = _normalizar_micro_variacao(micro_variacao)
    regioes_norm = normalizar_regioes(regioes)

    regioes_por_pagina: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for r_idx, reg in enumerate(regioes_norm):
        regioes_por_pagina.setdefault(int(reg["page"]), []).append((r_idx, reg))

    rendered_pages: list[Image.Image] = []
    page_sizes_pt: list[tuple[float, float]] = []
    regions_meta: list[dict[str, Any]] = []
    overflow_ids: list[str] = []
    ausentes_total: set[str] = set()
    pdf_out_str: str | None = None
    pdf_canvas: Canvas | None = None
    pdf_out: Path | None = None
    keep_pages_in_memory = bool(retornar_paginas or saida_pdf is None)

    if saida_pdf is not None:
        pdf_out = Path(saida_pdf)
        if pdf_out.suffix.lower() != ".pdf":
            pdf_out = pdf_out.with_name(f"{pdf_out.name}.pdf")
        pdf_out.parent.mkdir(parents=True, exist_ok=True)

    preloaded_glyphs = _carregar_glifos(Path(dir_glifos))
    meta_glyphs = preloaded_glyphs[0]
    cell_height_px = float(meta_glyphs.get("cell_height_px", 195.0))
    dpi_scale_local = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)

    try:
        with abrir_documento_raster(documento, filename=filename) as (doc_info, rasterizar_fn):
            page_count = int(doc_info["page_count"])
            pages_info = doc_info["pages"]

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

            for p_idx in target_pages:
                page_rgb, w_pt, h_pt = rasterizar_fn(p_idx, dpi)
                camada_tinta_page: Image.Image | None = None
                final_page_img: Image.Image | None = None
                appended_page = False
                try:
                    page_w, page_h = page_rgb.size
                    p_meta = pages_info[p_idx]
                    page_w_300 = max(1, int(p_meta["width_px_300"]))
                    page_h_300 = max(1, int(p_meta["height_px_300"]))

                    camada_tinta_page = (
                        Image.new("RGBA", (page_w, page_h), (0, 0, 0, 0))
                        if modo_escaneado
                        else None
                    )

                    page_regions = regioes_por_pagina.get(p_idx, [])
                    for r_idx, reg in page_regions:
                        x0 = max(0, min(page_w - 1, int(round(reg["x"] * page_w))))
                        y0 = max(0, min(page_h - 1, int(round(reg["y"] * page_h))))
                        x1 = max(x0 + 1, min(page_w, int(round((reg["x"] + reg["w"]) * page_w))))
                        y1 = max(y0 + 1, min(page_h, int(round((reg["y"] + reg["h"]) * page_h))))
                        box_w = x1 - x0
                        box_h = y1 - y0

                        box_w_300 = max(1, int(round(reg["w"] * page_w_300)))
                        box_h_300 = max(1, int(round(reg["h"] * page_h_300)))

                        reg_cor = reg["cor_hex"] or cor_hex
                        reg_escala = (
                            float(reg["escala"]) if reg["escala"] is not None else float(escala)
                        )
                        reg_pauta_mm = reg["espacamento_linha_mm"]

                        if not reg["text"].strip():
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
                        if reg_pauta_mm is None:
                            crop_rgb = page_rgb.crop((x0, y0, x1, y1))
                            try:
                                lh_fb_local = max(
                                    12.0 * dpi_scale_local,
                                    cell_height_px * 0.92 * reg_escala * (box_h / float(box_h_300)),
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
                            _preloaded_glyphs=preloaded_glyphs,
                            _transparent_canvas=True,
                            _box_meta_out=box_meta,
                        )

                        region_rgba = reg_pages[0]
                        try:
                            if region_rgba.size != (box_w, box_h):
                                resized_rgba = region_rgba.resize(
                                    (box_w, box_h), resample=Image.Resampling.LANCZOS
                                )
                            else:
                                resized_rgba = region_rgba
                            try:
                                if camada_tinta_page is not None:
                                    _compor_regiao_rgba_em_pagina(
                                        camada_tinta_page,
                                        resized_rgba,
                                        x0,
                                        y0,
                                        modo_escaneado=True,
                                    )
                                else:
                                    _compor_regiao_rgba_em_pagina(
                                        page_rgb,
                                        resized_rgba,
                                        x0,
                                        y0,
                                        modo_escaneado=False,
                                    )
                            finally:
                                if resized_rgba is not region_rgba:
                                    resized_rgba.close()
                        finally:
                            region_rgba.close()

                        is_overflow = bool(box_meta.get("overflow", False))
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

                    if camada_tinta_page is not None:
                        scan_seed = (
                            _derivar_subseed(seed, "scan_page", p_idx)
                            if seed is not None
                            else None
                        )
                        scanned_rgba = _finalizar_pagina_escaneada(
                            camada_tinta_page,
                            False,
                            0.0,
                            80.0,
                            page_w,
                            page_h,
                            random.Random(scan_seed),
                            fundo_base=page_rgb,
                            dpi=dpi,
                        )
                        try:
                            final_page_img = scanned_rgba.convert("RGB")
                        finally:
                            scanned_rgba.close()
                        camada_tinta_page.close()
                        camada_tinta_page = None
                        page_rgb.close()
                    else:
                        final_page_img = page_rgb

                    pg_size = (float(w_pt), float(h_pt))
                    page_sizes_pt.append(pg_size)

                    if pdf_out is not None:
                        if pdf_canvas is None:
                            pdf_canvas = Canvas(str(pdf_out), pagesize=pg_size)
                            pdf_canvas.setTitle("handwrite-py - Lista preenchida por regioes")
                        buf = io.BytesIO()
                        try:
                            final_page_img.save(buf, format="PNG")
                            buf.seek(0)
                            pdf_canvas.setPageSize(pg_size)
                            pdf_canvas.drawImage(
                                ImageReader(buf), 0, 0, width=pg_size[0], height=pg_size[1]
                            )
                            pdf_canvas.showPage()
                        finally:
                            buf.close()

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

            if pdf_out is not None:
                if pdf_canvas is None:
                    pdf_canvas = Canvas(str(pdf_out), pagesize=A4)
                    pdf_canvas.setTitle("handwrite-py - Lista preenchida por regioes")
                pdf_canvas.save()
                pdf_out_str = str(pdf_out)
    except Exception:
        for pg in rendered_pages:
            with contextlib.suppress(Exception):
                pg.close()
        rendered_pages.clear()
        raise
    finally:
        _fechar_cache_glifos(preloaded_glyphs[1])

    return {
        "pages": rendered_pages,
        "page_indices": target_pages,
        "page_count": page_count,
        "page_sizes_pt": page_sizes_pt,
        "regions_meta": regions_meta,
        "overflow_ids": overflow_ids,
        "caracteres_ausentes": sorted(ausentes_total),
        "pdf": pdf_out_str,
    }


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
        for pagina_img, png_path in zip(paginas, png_outs):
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
    for png_path, (pg_w_pt, pg_h_pt) in zip(png_outs, page_sizes_pt):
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
