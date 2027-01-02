"""Renderizador de texto UTF-8 com glifos extraidos em paginas A4 (PNG e PDF)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib  # noqa: F401
import io  # noqa: F401
import json
import logging
import math
import os
import random
import statistics
import threading
import warnings
import zlib
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path
from types import MappingProxyType
from typing import Any

import cv2  # noqa: F401
import numpy as np
import reportlab.rl_config as _rl_config
from pypdf import PdfReader, PdfWriter  # noqa: F401
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    StreamObject,
)
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader  # noqa: F401
from reportlab.pdfgen.canvas import Canvas  # noqa: F401

_rl_config.useA85 = 0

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
from handwrite.instruments import (
    VALID_PEN_INSTRUMENTS,  # noqa: F401
    aplicar_instrumento_tinta,
    normalizar_pen_instrument,
)
from handwrite.paper_styles import (
    VALID_FOLD_MODES,  # noqa: F401
    VALID_PAPER_STYLES,  # noqa: F401
    aplicar_dobras_papel,
    gerar_papel_procedural,  # noqa: F401
    normalizar_fold_mode,
    normalizar_paper_style,
)
from handwrite.scanner import (
    OpticaPaginaBase,  # noqa: F401
    VALID_FINISH_MODES,  # noqa: F401
    _compor_tinta_rgba_em_papel_rgb,
    _finalizar_pagina_escaneada,
    _finalizar_pagina_foto_mesa,
    _finalizar_tinta_escaneada,  # noqa: F401
    analisar_optica_pagina_base,  # noqa: F401
    resolver_finish_mode,
)
from handwrite.renderer_items import (
    RenderItemContext,
    _CONTOUR_BINS,
    _GlyphAlphaOp,
    _aplicar_porosidade_alpha_u8,
    _calcular_kerning_contorno,  # noqa: F401
    _calcular_stroke_width_perfil,
    _computar_perfil_contorno_glifo,
    _gerar_grade_elastica_3x3,
    _gerar_tile_porosidade,
    _obter_alpha_u8,
    _obter_contorno_glifo,  # noqa: F401
    _preparar_item,
    _warp_glifo_alpha_u8,
)
from handwrite.renderer_compose import (
    RenderPageContext,
    _PageBuffer,
    _compor_bloco_imagem,
    _compor_bloco_latex_nivel3,
    _compor_glifo_em_buffer,
    _compor_linha_normal,
    _compor_multiply_em_buffer,
    _construir_papel_rgba,
    _nova_pagina,
    compose_render_lines,  # noqa: F401
)

logger = logging.getLogger(__name__)

MAX_RENDER_PAGES = 200
PREVIEW_CONTINUOUS_DPI = 135
_GLYPH_CACHE_MAX_PROFILES = 6
_GLYPH_CACHE_LOCK = threading.RLock()
_GLYPH_CACHE: OrderedDict[
    Path,
    tuple[
        Any,
        dict[str, Any],
        dict[str, list[tuple[dict[str, Any], Image.Image]]],
    ],
] = OrderedDict()

ALPHA_GAIN_LUT = [
    0 if v == 0 else min(255, int(round(((v / 255.0) ** 0.92) * 1.04 * 255.0)))
    for v in range(256)
]
_ALPHA_GAIN_LUT_NP = np.array(ALPHA_GAIN_LUT, dtype=np.uint8)
_ALPHA_GAIN_LUT_NP.flags.writeable = False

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
_LATEX_FAST_TRIGGERS: frozenset[str] = frozenset({"$", "\\", "^", "_"})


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


_POROSITY_TILE_FALLBACK: np.ndarray | None = None
_POROSITY_TILE_LOCK = threading.Lock()


def _obter_tile_porosidade_fallback() -> np.ndarray:
    """Inicializa sob demanda tile deterministico para chamadas standalone."""
    global _POROSITY_TILE_FALLBACK
    if _POROSITY_TILE_FALLBACK is None:
        with _POROSITY_TILE_LOCK:
            if _POROSITY_TILE_FALLBACK is None:
                _POROSITY_TILE_FALLBACK = _gerar_tile_porosidade(random.Random(202703))
    return _POROSITY_TILE_FALLBACK


def _aplicar_micro_variacao_glifo(
    alpha_orig: Image.Image | np.ndarray,
    escala_tok: float,
    baseline_offset_orig: float,
    pressao: float,
    intensidade: float,
    rng: random.Random,
    lut_fn: Callable[[float], Any],
    *,
    alinhar_centro: bool = False,
    base_angle: float = 0.0,
    return_array: bool = False,
    porosity_tile: np.ndarray | None = None,
    porosity_mult_cache: dict[int, np.ndarray] | None = None,
    elastic_grid: np.ndarray | None = None,
    elastic_max_disp: tuple[float, float] | None = None,
    m_inv_buf: np.ndarray | None = None,
) -> tuple[Any, int, int, float, float]:
    """Aplica micro-escala, pressao, shear, rotacao, deformacao elastica 3x3 e porosidade."""
    alpha_u8 = _obter_alpha_u8(alpha_orig)
    scale_x_mult = 1.0 + rng.uniform(-_MICRO_SCALE_MAX, _MICRO_SCALE_MAX) * intensidade
    scale_y_mult = 1.0 + rng.uniform(-_MICRO_SCALE_MAX, _MICRO_SCALE_MAX) * intensidade

    pressao_micro = 1.0 - rng.uniform(0.0, _MICRO_ALPHA_DROP_MAX) * intensidade
    pressao_eff = max(0.70, min(1.0, pressao * pressao_micro))
    lut = lut_fn(pressao_eff)
    lut_u8 = (
        lut
        if (isinstance(lut, np.ndarray) and lut.dtype == np.uint8)
        else np.asarray(lut, dtype=np.uint8)
    )

    micro_angle = rng.uniform(-_MICRO_ROT_MAX_DEG, _MICRO_ROT_MAX_DEG) * intensidade
    angle = base_angle + micro_angle
    shear = rng.uniform(-_MICRO_SHEAR_MAX, _MICRO_SHEAR_MAX) * intensidade

    if elastic_grid is None and intensidade > 0.0 and alpha_u8.ndim == 2:
        elastic_grid = _gerar_grade_elastica_3x3(
            int(alpha_u8.shape[1]), int(alpha_u8.shape[0]), intensidade, rng
        )

    alpha_warped_u8, scaled_w, scaled_h, shift_x, shift_y = _warp_glifo_alpha_u8(
        alpha_u8,
        escala_tok * scale_x_mult,
        escala_tok * scale_y_mult,
        float(baseline_offset_orig),
        angle,
        shear,
        lut_u8,
        alinhar_centro=alinhar_centro,
        elastic_grid=elastic_grid,
        elastic_max_disp=elastic_max_disp,
        m_inv_buf=m_inv_buf,
    )
    if intensidade > 0.0:
        tile = (
            porosity_tile
            if porosity_tile is not None
            else _obter_tile_porosidade_fallback()
        )
        alpha_warped_u8 = _aplicar_porosidade_alpha_u8(
            alpha_warped_u8,
            intensidade,
            rng,
            tile,
            mult_cache=porosity_mult_cache,
        )
    if return_array:
        return alpha_warped_u8, scaled_w, scaled_h, shift_x, shift_y
    return Image.fromarray(alpha_warped_u8, mode="L"), scaled_w, scaled_h, shift_x, shift_y


_aplicar_micro_variacao_glifo._supports_u8_array = True  # type: ignore[attr-defined]
_aplicar_micro_variacao_glifo._supports_porosity_tile = True  # type: ignore[attr-defined]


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


def _assinatura_perfil_glifos(glifos_root: Path) -> Any:
    """Computa assinatura leve (mtime_ns/size de metadados.json e PNGs) para invalidacao."""
    meta_path = glifos_root / "metadados.json"
    if not meta_path.is_file():
        raise FileNotFoundError(
            f"Arquivo metadados.json nao encontrado em: {glifos_root}"
        )
    meta_stat = meta_path.stat()
    png_entries: list[tuple[str, int, int]] = []
    max_mtime_ns = 0

    def _walk(cur_dir: str, rel_prefix: str) -> None:
        nonlocal max_mtime_ns
        try:
            with os.scandir(cur_dir) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            next_prefix = (
                                f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
                            )
                            _walk(entry.path, next_prefix)
                        elif (
                            entry.is_file(follow_symlinks=False)
                            and entry.name.lower().endswith(".png")
                        ):
                            st = entry.stat(follow_symlinks=False)
                            rel = (
                                f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
                            )
                            mt_ns = int(st.st_mtime_ns)
                            if mt_ns > max_mtime_ns:
                                max_mtime_ns = mt_ns
                            png_entries.append((rel, mt_ns, int(st.st_size)))
                    except OSError:
                        continue
        except OSError:
            return

    _walk(str(glifos_root), "")
    png_entries.sort(key=lambda item: item[0])
    hasher = hashlib.blake2b(digest_size=16)
    for rel, mt_ns, sz in png_entries:
        hasher.update(rel.encode("utf-8", errors="surrogatepass"))
        hasher.update(b"|")
        hasher.update(str(mt_ns).encode("ascii"))
        hasher.update(b"|")
        hasher.update(str(sz).encode("ascii"))
        hasher.update(b"\n")
    return (
        int(meta_stat.st_mtime_ns),
        int(meta_stat.st_size),
        len(png_entries),
        max_mtime_ns,
        hasher.digest(),
    )


def _clonar_bundle_glifos(
    meta: dict[str, Any],
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> tuple[dict[str, Any], dict[str, list[tuple[dict[str, Any], Image.Image]]]]:
    """Retorna copia independente de metadados e canais alfa para evitar mutacao no cache."""
    meta_copy = dict(meta)
    if isinstance(meta.get("canonical_size_px"), list):
        meta_copy["canonical_size_px"] = list(meta["canonical_size_px"])
    if isinstance(meta.get("glifos"), dict):
        meta_copy["glifos"] = {
            ch: [dict(item) for item in variacoes]
            for ch, variacoes in meta["glifos"].items()
            if isinstance(variacoes, list)
        }
    if "stroke_width_px" in meta:
        meta_copy["stroke_width_px"] = meta["stroke_width_px"]
    if "_char_optical_metrics" in meta:
        meta_copy["_char_optical_metrics"] = meta["_char_optical_metrics"]
    cache_copy: dict[str, list[tuple[dict[str, Any], Image.Image]]] = {}
    for ch, lista in cache.items():
        clonados: list[tuple[dict[str, Any], Image.Image]] = []
        for item, alpha in lista:
            alpha_copy = alpha.copy()
            cached_u8 = getattr(alpha, "_handwrite_alpha_u8", None)
            if cached_u8 is not None:
                alpha_copy._handwrite_alpha_u8 = cached_u8  # type: ignore[attr-defined]
            c_left = getattr(alpha, "_handwrite_contour_left", None)
            c_right = getattr(alpha, "_handwrite_contour_right", None)
            c_cell_h = getattr(alpha, "_handwrite_contour_cell_h", None)
            if c_left is not None and c_right is not None:
                alpha_copy._handwrite_contour_left = c_left  # type: ignore[attr-defined]
                alpha_copy._handwrite_contour_right = c_right  # type: ignore[attr-defined]
                alpha_copy._handwrite_contour_cell_h = c_cell_h  # type: ignore[attr-defined]
            clonados.append((dict(item), alpha_copy))
        cache_copy[ch] = clonados
    return meta_copy, cache_copy


def _combinar_perfis_contorno_char(
    lefts: list[np.ndarray],
    rights: list[np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    """Combina contornos K=16 das variacoes de um caractere em um par read-only."""
    l_stack = np.stack(lefts, axis=0)
    r_stack = np.stack(rights, axis=0)
    rep_l = np.full(_CONTOUR_BINS, np.inf, dtype=np.float32)
    rep_r = np.full(_CONTOUR_BINS, np.inf, dtype=np.float32)
    for b in range(_CONTOUR_BINS):
        lv = l_stack[:, b]
        lf = lv[np.isfinite(lv)]
        if lf.size:
            rep_l[b] = float(np.mean(lf))
        rv = r_stack[:, b]
        rf = rv[np.isfinite(rv)]
        if rf.size:
            rep_r[b] = float(np.mean(rf))
    rep_l.flags.writeable = False
    rep_r.flags.writeable = False
    return rep_l, rep_r


def limpar_cache_glifos(perfil_dir: str | Path | None = None) -> None:
    """Invalida e fecha entradas do cache LRU de glifos (um perfil ou todos)."""
    with _GLYPH_CACHE_LOCK:
        if perfil_dir is None:
            while _GLYPH_CACHE:
                _, (_, _, cached_imgs) = _GLYPH_CACHE.popitem(last=False)
                _fechar_cache_glifos(cached_imgs)
            return
        alvo = Path(perfil_dir).resolve()
        entry = _GLYPH_CACHE.pop(alvo, None)
        if entry is not None:
            _fechar_cache_glifos(entry[2])


def _carregar_glifos_bundle(
    glifos_dir: Path,
    *,
    clone: bool = True,
) -> tuple[dict[str, Any], dict[str, list[tuple[dict[str, Any], Image.Image]]]]:
    """Carrega metadados.json, canais alfa e metricas opticas cacheadas (LRU)."""
    glifos_root = glifos_dir.resolve()
    meta_path = glifos_root / "metadados.json"
    if not meta_path.is_file():
        raise FileNotFoundError(
            f"Arquivo metadados.json nao encontrado em: {glifos_dir}"
        )

    sig = _assinatura_perfil_glifos(glifos_root)
    with _GLYPH_CACHE_LOCK:
        cached_entry = _GLYPH_CACHE.get(glifos_root)
        if cached_entry is not None and cached_entry[0] == sig:
            _GLYPH_CACHE.move_to_end(glifos_root)
            if clone:
                return _clonar_bundle_glifos(cached_entry[1], cached_entry[2])
            return cached_entry[1], cached_entry[2]

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("metadados.json invalido")
    cell_h_meta = float(meta.get("cell_height_px", 195.0))
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]] = {}
    char_metrics: dict[str, tuple[float, np.ndarray, np.ndarray, str]] = {}
    for ch, variacoes in meta.get("glifos", {}).items():
        lista: list[tuple[dict[str, Any], Image.Image]] = []
        lefts_ch: list[np.ndarray] = []
        rights_ch: list[np.ndarray] = []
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
                alpha_u8 = np.array(alpha, dtype=np.uint8, copy=True)
                alpha_u8.flags.writeable = False
                alpha._handwrite_alpha_u8 = alpha_u8  # type: ignore[attr-defined]
                bo_val = float(item.get("baseline_offset", 0.78 * alpha_u8.shape[0]))
                c_left, c_right = _computar_perfil_contorno_glifo(
                    alpha_u8, bo_val, cell_h_meta
                )
                alpha._handwrite_contour_left = c_left  # type: ignore[attr-defined]
                alpha._handwrite_contour_right = c_right  # type: ignore[attr-defined]
                alpha._handwrite_contour_cell_h = cell_h_meta  # type: ignore[attr-defined]
                lefts_ch.append(c_left)
                rights_ch.append(c_right)
            except (OSError, Image.DecompressionBombError) as exc:
                logger.warning(
                    "Ignorando variacao PNG corrompida em %s: %s", img_path, exc
                )
                continue
            lista.append((item, alpha))
        if lista:
            cache[ch] = lista
            med_w = float(statistics.median(item["largura"] for item, _ in lista))
            rep_l, rep_r = _combinar_perfis_contorno_char(lefts_ch, rights_ch)
            alinh = str(lista[0][0].get("alinhamento", "base"))
            char_metrics[ch] = (med_w, rep_l, rep_r, alinh)

    stroke_w = _calcular_stroke_width_perfil(cache)
    if stroke_w is not None:
        meta["stroke_width_px"] = stroke_w
    meta["_char_optical_metrics"] = MappingProxyType(char_metrics)

    with _GLYPH_CACHE_LOCK:
        old_entry = _GLYPH_CACHE.pop(glifos_root, None)
        if old_entry is not None:
            _fechar_cache_glifos(old_entry[2])
        _GLYPH_CACHE[glifos_root] = (sig, meta, cache)
        _GLYPH_CACHE.move_to_end(glifos_root)
        while len(_GLYPH_CACHE) > _GLYPH_CACHE_MAX_PROFILES:
            _, (_, _, evicted_cache) = _GLYPH_CACHE.popitem(last=False)
            _fechar_cache_glifos(evicted_cache)
        if clone:
            return _clonar_bundle_glifos(meta, cache)
        return meta, cache


def _carregar_glifos(
    glifos_dir: Path,
) -> tuple[dict[str, Any], dict[str, list[tuple[dict[str, Any], Image.Image]]]]:
    """Carrega metadados.json e canais alfa dos glifos com cache LRU invalidado por mtime."""
    return _carregar_glifos_bundle(glifos_dir, clone=True)


_CARREGAR_GLIFOS_PADRAO = _carregar_glifos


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


def _preparar_caminhos_saida_streaming(
    saida: str | Path,
) -> tuple[Path, Callable[[int], Path], Path | None]:
    """Resolve caminhos de saida de forma incremental para streaming pagina a pagina."""
    raw_str = str(saida)
    destino = Path(saida)
    if raw_str.endswith(("/", "\\")) or destino.is_dir():
        destino.mkdir(parents=True, exist_ok=True)
        pdf_path = destino / "documento.pdf"
        return pdf_path, lambda i: destino / f"pagina_{i + 1:03d}.png", None

    sufixo = destino.suffix.lower()

    if sufixo == ".pdf":
        destino.parent.mkdir(parents=True, exist_ok=True)
        return (
            destino,
            lambda i: destino.parent / f"{destino.stem}_pagina_{i + 1:03d}.png",
            None,
        )

    if sufixo == ".png":
        destino.parent.mkdir(parents=True, exist_ok=True)
        pdf_path = destino.with_suffix(".pdf")
        return (
            pdf_path,
            lambda i: destino.parent / f"{destino.stem}_pagina_{i + 1:03d}.png",
            destino,
        )

    if sufixo != "":
        pdf_path = destino.with_name(f"{destino.name}.pdf")
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        return (
            pdf_path,
            lambda i: pdf_path.parent / f"{pdf_path.stem}_pagina_{i + 1:03d}.png",
            None,
        )

    destino.mkdir(parents=True, exist_ok=True)
    pdf_path = destino / "documento.pdf"
    return pdf_path, lambda i: destino / f"pagina_{i + 1:03d}.png", None


def _selecionar_codificacao_pdf_continuo(
    quality_eff: str,
    modo_escaneado: bool,
) -> tuple[str, int, bool]:
    """Retorna (encoding, jpeg_quality, downscale_web) para PDF binario sem ASCII85."""
    if quality_eff == "web":
        return "dct", 88, True
    if modo_escaneado or quality_eff == "standard_300":
        return "dct", 92, False
    return "flate", 0, False


def _criar_xobject_imagem_binaria(
    writer: PdfWriter,
    image: Image.Image,
    *,
    encoding: str = "flate",
    jpeg_quality: int = 92,
) -> Any:
    """Cria XObject de imagem PDF com stream binario (/DCTDecode ou /FlateDecode)."""
    w, h = image.size
    if encoding == "dct":
        rgb = image if image.mode == "RGB" else image.convert("RGB")
        owns_rgb = rgb is not image
        buf = io.BytesIO()
        try:
            rgb.save(
                buf,
                format="JPEG",
                quality=int(jpeg_quality),
                optimize=True,
                subsampling=0,
            )
            raw_bytes = buf.getvalue()
        finally:
            buf.close()
            if owns_rgb:
                rgb.close()
        img_obj = StreamObject()
        img_obj._data = raw_bytes
        img_obj.update(
            {
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(w),
                NameObject("/Height"): NumberObject(h),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): NameObject("/DCTDecode"),
                NameObject("/Length"): NumberObject(len(raw_bytes)),
            }
        )
        return writer._add_object(img_obj)

    if encoding == "flate":
        smask_ref: Any | None = None
        if image.mode in ("RGBA", "LA"):
            rgba = image if image.mode == "RGBA" else image.convert("RGBA")
            owns_rgba = rgba is not image
            rgb_conv: Image.Image | None = None
            alpha_ch: Image.Image | None = None
            try:
                rgb_conv = rgba.convert("RGB")
                alpha_ch = rgba.getchannel("A")
                rgb_compressed = zlib.compress(rgb_conv.tobytes(), level=6)
                alpha_compressed = zlib.compress(alpha_ch.tobytes(), level=6)
            finally:
                if alpha_ch is not None:
                    alpha_ch.close()
                if rgb_conv is not None:
                    rgb_conv.close()
                if owns_rgba:
                    rgba.close()
            smask_obj = StreamObject()
            smask_obj._data = alpha_compressed
            smask_obj.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(w),
                    NameObject("/Height"): NumberObject(h),
                    NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                    NameObject("/Filter"): NameObject("/FlateDecode"),
                    NameObject("/Length"): NumberObject(len(alpha_compressed)),
                }
            )
            smask_ref = writer._add_object(smask_obj)
            raw_bytes = rgb_compressed
        else:
            rgb = image if image.mode == "RGB" else image.convert("RGB")
            owns_rgb = rgb is not image
            try:
                raw_bytes = zlib.compress(rgb.tobytes(), level=6)
            finally:
                if owns_rgb:
                    rgb.close()

        img_obj = StreamObject()
        img_obj._data = raw_bytes
        props: dict[NameObject, Any] = {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(w),
            NameObject("/Height"): NumberObject(h),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/Filter"): NameObject("/FlateDecode"),
            NameObject("/Length"): NumberObject(len(raw_bytes)),
        }
        if smask_ref is not None:
            props[NameObject("/SMask")] = smask_ref
        img_obj.update(props)
        return writer._add_object(img_obj)

    raise ValueError(f"Codificacao PDF de imagem desconhecida: {encoding!r}")


def _adicionar_pagina_imagem_pdf(
    writer: PdfWriter,
    image: Image.Image,
    pg_w_pt: float,
    pg_h_pt: float,
    *,
    encoding: str = "flate",
    jpeg_quality: int = 92,
) -> Any:
    """Adiciona pagina PDF contendo um XObject binario de pagina inteira."""
    page = writer.add_blank_page(width=pg_w_pt, height=pg_h_pt)
    img_ref = _criar_xobject_imagem_binaria(
        writer,
        image,
        encoding=encoding,
        jpeg_quality=jpeg_quality,
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): img_ref})}
    )
    content = DecodedStreamObject()
    content.set_data(
        f"q {pg_w_pt:.6f} 0 0 {pg_h_pt:.6f} 0 0 cm /Im0 Do Q".encode("ascii")
    )
    page[NameObject("/Contents")] = writer._add_object(content)
    return page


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


def _validar_params_render(
    *,
    cor: str,
    escala: float,
    espacamento: float,
    pauta_mm: float | None,
    seed: int | None,
    max_paginas: int | None,
    micro_variacao: float,
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
) -> tuple[float, float, float | None, int | None, int | None, float, tuple[int, int, int]]:
    """Valida parametros escalares de renderizacao de forma imediata."""
    escala_v = _validate_finite_float(escala, "escala", positive=True)
    espacamento_v = _validate_finite_float(espacamento, "espacamento", positive=True)
    pauta_mm_v = (
        _validate_finite_float(pauta_mm, "pauta_mm", positive=True)
        if pauta_mm is not None
        else None
    )
    seed_v = _validate_strict_int(seed, "seed") if seed is not None else None
    max_pag_v: int | None = None
    if max_paginas is not None:
        max_pag_v = _validate_strict_int(max_paginas, "max_paginas")
        if max_pag_v <= 0 or max_pag_v > MAX_RENDER_PAGES:
            raise ValueError(f"max_paginas deve estar entre 1 e {MAX_RENDER_PAGES}.")
    dpi_v = _validate_strict_int(render_dpi, "render_dpi")
    if not (36 <= dpi_v <= 600):
        raise ValueError("render_dpi deve estar entre 36 e 600.")
    if target_page_index is not None:
        t_idx = _validate_strict_int(target_page_index, "target_page_index")
        if t_idx < 0:
            raise ValueError("target_page_index deve ser >= 0.")
    micro_norm = _normalizar_micro_variacao(micro_variacao)
    default_rgb = parse_hex_color(cor)
    return escala_v, espacamento_v, pauta_mm_v, seed_v, max_pag_v, micro_norm, default_rgb


def _is_cancelled(cancel_event: threading.Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def iter_renderizar_paginas(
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
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> Iterator[Image.Image]:
    """Gera uma pagina PIL por vez em streaming (RAM constante no modo continuo)."""
    _validar_params_render(
        cor=cor,
        escala=escala,
        espacamento=espacamento,
        pauta_mm=pauta_mm,
        seed=seed,
        max_paginas=max_paginas,
        micro_variacao=micro_variacao,
        render_dpi=render_dpi,
        target_page_index=target_page_index,
    )
    return _iter_renderizar_paginas_core(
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
        render_dpi=render_dpi,
        target_page_index=target_page_index,
        cancel_event=cancel_event,
        pen_instrument=pen_instrument,
        paper_style=paper_style,
        fold_mode=fold_mode,
        finish_mode=finish_mode,
        transparent_ink=transparent_ink,
    )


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
    *,
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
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
        render_dpi=render_dpi,
        target_page_index=target_page_index,
        cancel_event=cancel_event,
        pen_instrument=pen_instrument,
        paper_style=paper_style,
        fold_mode=fold_mode,
        finish_mode=finish_mode,
        transparent_ink=transparent_ink,
    )


def _fechar_cache_glifos(
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> None:
    """Fecha com seguranca todas as imagens alfa carregadas no cache de glifos."""
    for lista in cache.values():
        for _, alpha_img in lista:
            with contextlib.suppress(Exception):
                alpha_img.close()


def _iter_renderizar_paginas_core(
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
    _ausentes_out: list[str] | None = None,
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> Iterator[Image.Image]:
    """Nucleo em streaming compartilhado entre modo continuo e caixas de regiao."""
    escala, espacamento, pauta_mm, seed, max_paginas, micro_variacao_norm, default_rgb = (
        _validar_params_render(
            cor=cor,
            escala=escala,
            espacamento=espacamento,
            pauta_mm=pauta_mm,
            seed=seed,
            max_paginas=max_paginas,
            micro_variacao=micro_variacao,
            render_dpi=render_dpi,
            target_page_index=target_page_index,
        )
    )
    if _is_cancelled(cancel_event):
        if info_out is not None:
            info_out["cancelled"] = True
        return
    micro_eff = micro_variacao_norm if ritmo_humano else 0.0

    owns_cache = False
    if _preloaded_glyphs is not None:
        meta, cache = _preloaded_glyphs
    elif _carregar_glifos is _CARREGAR_GLIFOS_PADRAO:
        meta, cache = _carregar_glifos_bundle(Path(glifos_dir), clone=False)
    else:
        meta, cache = _carregar_glifos(Path(glifos_dir))
        owns_cache = True

    recursos: dict[str, Any] = {"paginas": [], "underlays": [], "fundo": None}
    try:
        yield from _iter_renderizar_paginas_core_impl(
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
            _ausentes_out=_ausentes_out,
            _recursos=recursos,
            render_dpi=int(render_dpi),
            target_page_index=target_page_index,
            cancel_event=cancel_event,
            pen_instrument=pen_instrument,
            paper_style=paper_style,
            fold_mode=fold_mode,
            finish_mode=finish_mode,
            transparent_ink=transparent_ink,
        )
    finally:
        for pg in recursos["paginas"]:
            with contextlib.suppress(Exception):
                pg.close()
        recursos["paginas"].clear()
        for ul in recursos.get("underlays", ()):
            if ul is not None:
                with contextlib.suppress(Exception):
                    ul.close()
        if "underlays" in recursos:
            recursos["underlays"].clear()
        fundo_res = recursos.get("fundo")
        if fundo_res is not None:
            with contextlib.suppress(Exception):
                fundo_res.close()
        if owns_cache:
            _fechar_cache_glifos(cache)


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
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> tuple[list[Image.Image], list[str]]:
    """Nucleo de renderizacao compartilhado entre modo continuo e caixas de regiao."""
    ausentes_out: list[str] = []
    paginas: list[Image.Image] = []
    local_info: dict[str, Any] = info_out if info_out is not None else {}
    page_iter = _iter_renderizar_paginas_core(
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
        info_out=local_info,
        micro_variacao=micro_variacao,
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
        _preloaded_glyphs=_preloaded_glyphs,
        _transparent_canvas=_transparent_canvas,
        _box_meta_out=_box_meta_out,
        _ausentes_out=ausentes_out,
        render_dpi=render_dpi,
        target_page_index=target_page_index,
        cancel_event=cancel_event,
        pen_instrument=pen_instrument,
        paper_style=paper_style,
        fold_mode=fold_mode,
        finish_mode=finish_mode,
        transparent_ink=transparent_ink,
    )
    try:
        for pg in page_iter:
            if _is_cancelled(cancel_event):
                with contextlib.suppress(Exception):
                    pg.close()
                local_info["cancelled"] = True
                break
            paginas.append(pg)
    except Exception:
        for pg in paginas:
            with contextlib.suppress(Exception):
                pg.close()
        raise
    finally:
        page_iter.close()
    if local_info.get("cancelled") or _is_cancelled(cancel_event):
        for pg in paginas:
            with contextlib.suppress(Exception):
                pg.close()
        local_info["cancelled"] = True
        return [], []
    return paginas, ausentes_out


def _paginar_linhas_continuas(
    compose_ctx: RenderPageContext,
    linhas_render: list[tuple[str, Any]],
    *,
    max_paginas: int | None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[list[tuple[str, Any]]], bool, bool]:
    """Particiona linhas em paginas sem rasterizar paginas nao visiveis."""
    page_slices: list[list[tuple[str, Any]]] = [[]]
    truncated = False
    baseline_y = compose_ctx.start_baseline_y
    linha_idx = compose_ctx.start_linha_idx

    def _start_new_slice() -> bool:
        nonlocal baseline_y, linha_idx, truncated
        if max_paginas is not None and len(page_slices) >= max_paginas:
            truncated = True
            return False
        page_slices.append([])
        baseline_y = compose_ctx.start_baseline_y
        linha_idx = compose_ctx.start_linha_idx
        return True

    def _cur_base(idx_b: int) -> float:
        assert compose_ctx.baselines_custom is not None
        return compose_ctx.baselines_custom[
            min(idx_b, len(compose_ctx.baselines_custom) - 1)
        ]

    for tipo_linha, conteudo_linha in linhas_render:
        if _is_cancelled(cancel_event):
            return [], truncated, True

        if tipo_linha == "image":
            img_block = conteudo_linha
            raw_fig = _carregar_imagem_figura(
                img_block.image_id, compose_ctx.figuras_map, compose_ctx.pasta_imagens
            )
            if raw_fig is None:
                page_slices[-1].append((tipo_linha, conteudo_linha))
                continue
            try:
                prep_fig = _preparar_figura_para_multiply(raw_fig)
                fig_pw, fig_ph = prep_fig.size
            finally:
                raw_fig.close()
            try:
                prep_fig.close()
            except Exception:
                pass
            has_caption = bool(img_block.caption or img_block.caption_styled)
            num_cap_lines = 0
            if has_caption:
                if img_block.caption_styled:
                    cap_styled = list(img_block.caption_styled)
                else:
                    assert img_block.caption is not None
                    cap_stream = [(ch, img_block.caption_rgb) for ch in img_block.caption]
                    cap_styled = parse_inline_spans(cap_stream, latex=compose_ctx.latex)
                cap_tokens = _tokenizar_styled_chars(
                    cap_styled, bloco=False, latex=compose_ctx.latex
                )
                cap_escala = max(0.10, compose_ctx.escala * 0.85)
                cap_scale_rel = cap_escala / compose_ctx.escala
                cap_lines = _quebrar_paragrafo_tokens(
                    cap_tokens,
                    compose_ctx.usable_w,
                    compose_ctx.cache,
                    cap_escala,
                    compose_ctx.space_w * cap_scale_rel,
                    compose_ctx.fallback_w * cap_scale_rel,
                    compose_ctx.base_tracking * cap_scale_rel,
                    img_block.caption_rgb,
                    cell_height_px=compose_ctx.cell_height_px,
                    char_metrics=compose_ctx.char_optical_metrics,
                    eh_bloco=False,
                )
                num_cap_lines = max(1, len(cap_lines))
            pad_after = max(6.0 * compose_ctx.dpi_scale, compose_ctx.line_height_px * 0.25)
            page_bottom_limit = (
                compose_ctx.can_h
                - compose_ctx.margin_bottom_px
                + compose_ctx.line_height_px * 0.15
            )
            caption_reserve = (
                (num_cap_lines * compose_ctx.line_height_px + pad_after)
                if num_cap_lines > 0
                else 0.0
            )
            if compose_ctx.baselines_custom is not None:
                at_top = linha_idx <= compose_ctx.start_linha_idx
                cur_base = _cur_base(linha_idx)
            else:
                at_top = baseline_y <= compose_ctx.start_baseline_y + 1e-3
                cur_base = baseline_y
            top_of_page_y = compose_ctx.start_baseline_y - compose_ctx.line_height_px * 0.75
            fig_top = cur_base - compose_ctx.line_height_px * 0.75
            max_fig_h = max(
                compose_ctx.line_height_px * 1.5,
                page_bottom_limit - top_of_page_y - caption_reserve,
            )
            max_fig_w = max(40.0, compose_ctx.usable_w * img_block.width_ratio)
            scale_fig = min(
                max_fig_w / float(max(1, fig_pw)),
                max_fig_h / float(max(1, fig_ph)),
            )
            fig_h = max(1, int(round(fig_ph * scale_fig)))
            available_h = page_bottom_limit - fig_top - caption_reserve
            if not at_top and fig_h > available_h:
                if not _start_new_slice():
                    break
                cur_base = (
                    compose_ctx.baselines_custom[compose_ctx.start_linha_idx]
                    if compose_ctx.baselines_custom is not None
                    else compose_ctx.start_baseline_y
                )
                fig_top = cur_base - compose_ctx.line_height_px * 0.75
            page_slices[-1].append((tipo_linha, conteudo_linha))
            target_next_y = fig_top + fig_h + pad_after
            if compose_ctx.baselines_custom is not None:
                while (
                    linha_idx < len(compose_ctx.baselines_custom)
                    and compose_ctx.baselines_custom[linha_idx]
                    - compose_ctx.line_height_px * 0.55
                    < target_next_y
                ):
                    linha_idx += 1
                if num_cap_lines > 0:
                    linha_idx = min(
                        len(compose_ctx.baselines_custom), linha_idx + num_cap_lines
                    )
            else:
                while baseline_y - compose_ctx.line_height_px * 0.55 < target_next_y:
                    baseline_y += compose_ctx.line_height_px
                if num_cap_lines > 0:
                    baseline_y += num_cap_lines * compose_ctx.line_height_px
            continue

        eh_bloco = tipo_linha == "equation"
        if not _contem_latex_nivel3(conteudo_linha):
            if compose_ctx.baselines_custom is not None:
                precisa_quebra = linha_idx > compose_ctx.start_linha_idx and (
                    linha_idx >= len(compose_ctx.baselines_custom)
                    or (eh_bloco and (linha_idx + 1 >= len(compose_ctx.baselines_custom)))
                )
            else:
                precisa_quebra = baseline_y > compose_ctx.start_baseline_y and (
                    baseline_y > compose_ctx.can_h - compose_ctx.margin_bottom_px
                    or (
                        eh_bloco
                        and (
                            baseline_y + compose_ctx.line_height_px
                            > compose_ctx.can_h - compose_ctx.margin_bottom_px
                        )
                    )
                )
            if precisa_quebra and not _start_new_slice():
                break
            page_slices[-1].append((tipo_linha, conteudo_linha))
            if compose_ctx.baselines_custom is not None:
                linha_idx += 2 if eh_bloco else 1
            else:
                baseline_y += (
                    2.0 * compose_ctx.line_height_px
                    if eh_bloco
                    else compose_ctx.line_height_px
                )
            continue

        # Bloco LaTeX Nivel 3: mede altura vertical descartando ops temporarios.
        from handwrite.renderer_compose import _calc_ref_y_l3, _preparar_linha_com_estilos

        saved_drift = compose_ctx.margem_drift
        saved_state = compose_ctx.rng.getstate()
        (
            linha_meta,
            _wa,
            _wp,
            _wf,
            line_min_y,
            line_max_y,
            _,
            _,
        ) = _preparar_linha_com_estilos(
            compose_ctx, conteudo_linha, eh_bloco, compose_ctx.escala
        )
        compose_ctx.margem_drift = saved_drift
        compose_ctx.rng.setstate(saved_state)
        for _tok, _gx, _adv, ops in linha_meta:
            for img_op, _rx, _ry in ops:
                with contextlib.suppress(Exception):
                    img_op.close()
        ref_origin_y, _, at_top = _calc_ref_y_l3(
            compose_ctx, linha_idx, baseline_y, eh_bloco, line_min_y
        )
        block_bottom_y = ref_origin_y + line_max_y
        page_bottom = (
            compose_ctx.can_h
            - compose_ctx.margin_bottom_px
            + compose_ctx.line_height_px * 0.15
        )
        if not at_top and block_bottom_y > page_bottom:
            if not _start_new_slice():
                break
            ref_origin_y, _, _ = _calc_ref_y_l3(
                compose_ctx, linha_idx, baseline_y, eh_bloco, line_min_y
            )
            block_bottom_y = ref_origin_y + line_max_y
        page_slices[-1].append((tipo_linha, conteudo_linha))
        pad_after = max(6.0 * compose_ctx.dpi_scale, compose_ctx.line_height_px * 0.25)
        target_next_y = block_bottom_y + pad_after
        min_step = 2 if eh_bloco else 1
        if compose_ctx.baselines_custom is not None:
            linha_idx += min_step
            while (
                linha_idx < len(compose_ctx.baselines_custom)
                and compose_ctx.baselines_custom[linha_idx]
                - 0.72 * compose_ctx.line_height_px
                < target_next_y
            ):
                linha_idx += 1
        else:
            baseline_y += min_step * compose_ctx.line_height_px
            while baseline_y - 0.72 * compose_ctx.line_height_px < target_next_y:
                baseline_y += compose_ctx.line_height_px

    return page_slices, truncated, False


def _iter_renderizar_paginas_core_impl(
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
    _ausentes_out: list[str] | None,
    _recursos: dict[str, Any],
    render_dpi: int = DOCUMENT_EXPORT_DPI,
    target_page_index: int | None = None,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> Iterator[Image.Image]:

    box_mode = _box_size is not None
    finish_eff = resolver_finish_mode(finish_mode, modo_escaneado)
    pen_eff = normalizar_pen_instrument(pen_instrument)
    fold_eff = "none" if transparent_ink else normalizar_fold_mode(fold_mode)
    paper_style_eff = (
        normalizar_paper_style(paper_style, pauta=pauta)
        if (paper_style is not None and str(paper_style).strip())
        else None
    )
    if transparent_ink:
        paper_style_eff = None
    pauta_eff = (
        (paper_style_eff == "ruled")
        if paper_style_eff in ("ruled", "blank")
        else pauta
    )
    if transparent_ink:
        pauta_eff = False
    separate_ink_layer = (not box_mode) and (pen_eff != "ballpoint")
    blend_transparent = bool(
        finish_eff != "clean"
        or separate_ink_layer
        or _transparent_canvas
        or transparent_ink
    )
    effective_dpi = DOCUMENT_EXPORT_DPI if box_mode else int(render_dpi)
    dpi_ratio = (
        1.0
        if effective_dpi == DOCUMENT_EXPORT_DPI
        else (float(effective_dpi) / float(DOCUMENT_EXPORT_DPI))
    )
    escala_eff = escala * dpi_ratio
    px_per_mm_eff = float(effective_dpi) / MM_PER_INCH

    meta_can_w, meta_can_h = [
        int(v) for v in meta.get("canonical_size_px", [PAGE_W_PX, PAGE_H_PX])
    ]
    cell_height_px = float(meta.get("cell_height_px", 195.0))
    profile_stroke_w = meta.get("stroke_width_px")
    char_optical_metrics = meta.get("_char_optical_metrics")
    glyph_line_ref_px = max(24.0 * dpi_ratio, cell_height_px * 0.92 * escala_eff)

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
            line_height_px = max(18.0, float(pauta_mm) * px_per_mm_eff)
        else:
            line_height_px = max(20.0, cell_height_px * 0.92 * escala_eff)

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
            can_w = mm_to_px(target_w_mm, effective_dpi)
            can_h = mm_to_px(target_h_mm, effective_dpi)
            page_size_pt = (mm_to_pt(target_w_mm), mm_to_pt(target_h_mm))
            custom_page_margins = True
            dpi_scale = (float(meta_can_w) / float(PAGE_W_PX)) * dpi_ratio
        else:
            can_w = max(1, int(round(meta_can_w * dpi_ratio))) if dpi_ratio != 1.0 else meta_can_w
            can_h = max(1, int(round(meta_can_h * dpi_ratio))) if dpi_ratio != 1.0 else meta_can_h
            dpi_scale = can_w / float(PAGE_W_PX)

        if pauta_mm is not None:
            if float(pauta_mm) <= 0:
                raise ValueError("pauta_mm deve ser maior que zero.")
            line_height_px = max(24.0 * dpi_ratio, float(pauta_mm) * px_per_mm_eff)
        else:
            line_height_px = max(
                24.0 * dpi_ratio, cell_height_px * 0.92 * ESCALA_PAUTA_REF * dpi_ratio
            )

        if fundo_personalizado is not None and not transparent_ink:
            fundo_path = Path(fundo_personalizado)
            if target_mm is not None:
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        can_w,
                        can_h,
                        line_height_fallback=line_height_px,
                        fit_mode=fit_mode_eff,
                        dpi=effective_dpi,
                    )
                )
            elif fundo_path.suffix.lower() == ".pdf":
                pdf_info = inspecionar_documento_paginas(fundo_path)
                p0 = pdf_info["pages"][0]
                pdf_w_eff = (
                    max(1, int(round(int(p0["width_px_300"]) * dpi_ratio)))
                    if dpi_ratio != 1.0
                    else max(1, int(p0["width_px_300"]))
                )
                pdf_h_eff = (
                    max(1, int(round(int(p0["height_px_300"]) * dpi_ratio)))
                    if dpi_ratio != 1.0
                    else max(1, int(p0["height_px_300"]))
                )
                page_size_pt = (float(p0["width_pt"]), float(p0["height_pt"]))
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        pdf_w_eff,
                        pdf_h_eff,
                        line_height_fallback=line_height_px,
                        fit_mode=None,
                        dpi=effective_dpi,
                    )
                )
                dpi_scale = (float(meta_can_w) / float(PAGE_W_PX)) * dpi_ratio
            else:
                fundo_base_img, baselines_custom, x_esq, x_dir = (
                    _carregar_fundo_personalizado(
                        fundo_path,
                        can_w,
                        can_h,
                        line_height_fallback=line_height_px,
                        dpi=effective_dpi,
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
                if step_med_custom >= 24.0 * dpi_ratio:
                    line_height_px = step_med_custom
            sy = can_h / float(PAGE_H_PX)
            margin_left_x = float(x_esq)
            usable_w = max(100.0 * dpi_ratio, float(x_dir) - float(x_esq))
            margin_top_px = float(MARGIN_TOP_PX) * sy
            margin_bottom_px = float(MARGIN_BOTTOM_PX) * sy
        else:
            if target_mm is not None:
                m_scale_x = min(dpi_ratio, can_w / float(PAGE_W_PX))
                m_scale_y = min(dpi_ratio, can_h / float(PAGE_H_PX))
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
            usable_w = max(
                100.0 * dpi_ratio, float(can_w) - margin_left_x - margin_right_px
            )

        if (
            target_mm is None
            and page_size_pt is None
            and effective_dpi == DOCUMENT_EXPORT_DPI
            and (can_w, can_h) == (PAGE_W_PX, PAGE_H_PX)
        ):
            page_size_pt = A4

    larguras_todas = [item["largura"] for lista in cache.values() for item, _ in lista]
    ref_char_w = (
        float(statistics.median(larguras_todas))
        if larguras_todas
        else cell_height_px * 0.42
    )
    space_w = ref_char_w * escala_eff * 0.72
    fallback_w = ref_char_w * escala_eff * 0.75
    base_tracking = ref_char_w * escala_eff * 0.14 * espacamento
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
    shared_kern_cache: dict[tuple[str, str], float] = {}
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

        use_latex_line = latex and (
            eh_bloco or any(sc.char in _LATEX_FAST_TRIGGERS for sc in styled_corpo)
        )
        tokens_p = _tokenizar_styled_chars(
            styled_corpo, bloco=eh_bloco, latex=use_latex_line
        )
        for linha_quebrada in _quebrar_paragrafo_tokens(
            tokens_p,
            usable_w,
            cache,
            escala_eff,
            space_w,
            fallback_w,
            base_tracking,
            default_rgb,
            recuo=recuo_tokens,
            tab_w=recuo_tab_px,
            line_width_fn=ellipse_line_width_fn,
            line_index_offset=len(linhas_render),
            cell_height_px=cell_height_px,
            char_metrics=char_optical_metrics,
            eh_bloco=eh_bloco,
            kern_cache=shared_kern_cache,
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
        escala=escala_eff,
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
        alpha_gain_lut_np=_ALPHA_GAIN_LUT_NP,
        stroke_width_px=profile_stroke_w,
        usable_w=usable_w,
        char_optical_metrics=char_optical_metrics,
    )

    def _compor_glifo_dispatch(
        pagina: Any, glifo_op: Any, dest_x: int, dest_y: int
    ) -> None:
        if isinstance(pagina, _PageBuffer):
            _compor_glifo_em_buffer(
                pagina,
                glifo_op,
                dest_x,
                dest_y,
                blend_transparent=blend_transparent,
            )
            return
        if isinstance(glifo_op, _GlyphAlphaOp):
            rgba = Image.new("RGBA", (glifo_op.width, glifo_op.height), (*glifo_op.rgb, 255))
            alpha_img = Image.fromarray(glifo_op.alpha, mode="L")
            try:
                rgba.putalpha(alpha_img)
                _compor_glifo(pagina, rgba, dest_x, dest_y)
            finally:
                alpha_img.close()
                rgba.close()
            return
        _compor_glifo(pagina, glifo_op, dest_x, dest_y)

    if fundo_base_img is not None:
        paper_style_eff = None

    def _compor_multiply_dispatch(
        pagina: Any,
        patch_rgb_u8: np.ndarray,
        patch_alpha_u8: np.ndarray | int,
        dest_x: int,
        dest_y: int,
        *,
        modo_escaneado: bool = False,
    ) -> None:
        if (
            separate_ink_layer
            and underlay_pages is not None
            and isinstance(pagina, _PageBuffer)
        ):
            if not underlay_pages:
                underlay_pages.append(None)
            cur_ul = underlay_pages[-1]
            if cur_ul is None:
                cur_ul = _PageBuffer(np.zeros((can_h, can_w, 4), dtype=np.uint8))
                underlay_pages[-1] = cur_ul
            _compor_multiply_em_buffer(
                cur_ul,
                patch_rgb_u8,
                patch_alpha_u8,
                dest_x,
                dest_y,
                modo_escaneado=True,
            )
            return
        if isinstance(pagina, _PageBuffer):
            _compor_multiply_em_buffer(
                pagina,
                patch_rgb_u8,
                patch_alpha_u8,
                dest_x,
                dest_y,
                modo_escaneado=modo_escaneado,
            )
            return
        _compor_multiply_patch(
            pagina,
            patch_rgb_u8,
            patch_alpha_u8,
            dest_x,
            dest_y,
            modo_escaneado=modo_escaneado,
        )

    underlay_pages: list[Any] | None = [] if separate_ink_layer else None
    if underlay_pages is not None:
        _recursos["underlays"] = underlay_pages

    compose_ctx = RenderPageContext(
        box_mode=box_mode,
        blend_transparent=blend_transparent,
        can_w=can_w,
        can_h=can_h,
        pauta=pauta_eff,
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
        escala=escala_eff,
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
        _compor_glifo=_compor_glifo_dispatch,
        _criar_pagina_a4=_criar_pagina_a4,
        _criar_patch_marca_texto=_criar_patch_marca_texto,
        _criar_patch_sublinhado=_criar_patch_sublinhado,
        _criar_patch_rasura=_criar_patch_rasura,
        _render_decorations_runs=_render_decorations_runs,
        _compor_multiply_patch=_compor_multiply_dispatch,
        _ink_bbox_alpha=_ink_bbox_alpha,
        _item_is_blank_space=_item_is_blank_space,
        _contem_latex_nivel3=_contem_latex_nivel3,
        _carregar_imagem_figura=_carregar_imagem_figura,
        _preparar_figura_para_multiply=_preparar_figura_para_multiply,
        _tokenizar_styled_chars=_tokenizar_styled_chars,
        _quebrar_paragrafo_tokens=_quebrar_paragrafo_tokens,
        text_align=_box_align if box_mode else "left",
        custom_page_margins=custom_page_margins,
        use_numpy_page_buffer=True,
        stroke_width_px=profile_stroke_w,
        char_optical_metrics=char_optical_metrics,
        page_index=0,
        base_seed=seed,
        paper_style=paper_style_eff,
        effective_dpi=effective_dpi,
        underlay_pages=underlay_pages,
    )

    def _finalizar_para_emissao(
        raw_page: Any,
        page_idx: int,
        underlay_page: Any | None = None,
    ) -> Image.Image:
        # Caminho rapido intacto para defaults (clean, ballpoint, none) e box_mode.
        if box_mode or (
            not transparent_ink
            and finish_eff == "clean"
            and pen_eff == "ballpoint"
            and fold_eff == "none"
        ):
            if isinstance(raw_page, _PageBuffer):
                img = raw_page.to_pil()
                raw_page.close()
                return img
            return raw_page

        try:
            ink_input: np.ndarray | None = None
            if pen_eff != "ballpoint":
                raw_ink = (
                    raw_page.rgba
                    if isinstance(raw_page, _PageBuffer)
                    else np.asarray(raw_page, dtype=np.uint8)
                )
                inst_rng = (
                    random.Random(
                        _derivar_subseed(seed, "pen_instrument", pen_eff, page_idx)
                    )
                    if seed is not None
                    else rng
                )
                ink_input = aplicar_instrumento_tinta(
                    raw_ink, pen_eff, inst_rng, dpi=effective_dpi
                )

            if transparent_ink:
                if ink_input is None:
                    raw_ink = (
                        raw_page.rgba
                        if isinstance(raw_page, _PageBuffer)
                        else np.asarray(raw_page, dtype=np.uint8)
                    )
                    ink_input = np.array(raw_ink, dtype=np.uint8, copy=True)
                ink_img = Image.fromarray(ink_input, mode="RGBA")
                if finish_eff == "flat_scanner" or modo_escaneado:
                    scan_rng = (
                        random.Random(_derivar_subseed(seed, "scan_ink", page_idx))
                        if seed is not None
                        else rng
                    )
                    try:
                        return _finalizar_tinta_escaneada(
                            ink_img, scan_rng, dpi=effective_dpi
                        )
                    finally:
                        ink_img.close()
                return ink_img

            if finish_eff == "clean":
                if pen_eff == "ballpoint":
                    # fold_eff != "none": aplica dobras diretamente sobre papel+tinta ja compostos.
                    arr_page = (
                        raw_page.rgba
                        if isinstance(raw_page, _PageBuffer)
                        else np.array(raw_page, dtype=np.uint8, copy=True)
                    )
                    fold_rng = (
                        random.Random(_derivar_subseed(seed, "fold_page", page_idx))
                        if seed is not None
                        else rng
                    )
                    folded_arr = aplicar_dobras_papel(
                        arr_page, fold_eff, fold_rng, dpi=effective_dpi
                    )
                    return Image.fromarray(folded_arr, mode="RGBA")

                assert ink_input is not None
                paper_rgba = _construir_papel_rgba(
                    compose_ctx, page_idx, apply_normal_optics=True
                )
                paper_rgb = np.ascontiguousarray(paper_rgba[:, :, :3])
                if underlay_page is not None:
                    ul_arr = (
                        underlay_page.rgba
                        if isinstance(underlay_page, _PageBuffer)
                        else np.asarray(underlay_page, dtype=np.uint8)
                    )
                    _compor_tinta_rgba_em_papel_rgb(
                        paper_rgb, ul_arr, absorb_blur=False, dpi=effective_dpi
                    )
                _compor_tinta_rgba_em_papel_rgb(
                    paper_rgb, ink_input, absorb_blur=False, dpi=effective_dpi
                )
                if fold_eff != "none":
                    fold_rng = (
                        random.Random(_derivar_subseed(seed, "fold_page", page_idx))
                        if seed is not None
                        else rng
                    )
                    paper_rgb = aplicar_dobras_papel(
                        paper_rgb, fold_eff, fold_rng, dpi=effective_dpi
                    )
                paper_rgba[:, :, :3] = paper_rgb
                paper_rgba[:, :, 3] = 255
                return Image.fromarray(paper_rgba, mode="RGBA")

            if finish_eff == "flat_scanner":
                scan_rng = (
                    random.Random(_derivar_subseed(seed, "scan_page", page_idx))
                    if seed is not None
                    else rng
                )
                if ink_input is None:
                    ink_input = (
                        raw_page.rgba
                        if isinstance(raw_page, _PageBuffer)
                        else np.asarray(raw_page, dtype=np.uint8)
                    )
                scan_fundo_pil: Image.Image | None = None
                owns_scan_fundo = False
                try:
                    if underlay_page is not None:
                        base_rgba = _construir_papel_rgba(
                            compose_ctx, page_idx, apply_normal_optics=False
                        )
                        base_rgb = np.ascontiguousarray(base_rgba[:, :, :3])
                        ul_arr = (
                            underlay_page.rgba
                            if isinstance(underlay_page, _PageBuffer)
                            else np.asarray(underlay_page, dtype=np.uint8)
                        )
                        _compor_tinta_rgba_em_papel_rgb(
                            base_rgb, ul_arr, absorb_blur=False, dpi=effective_dpi
                        )
                        scan_fundo_pil = Image.fromarray(base_rgb, mode="RGB")
                        owns_scan_fundo = True
                    else:
                        scan_fundo_pil = fundo_base_img
                    return _finalizar_pagina_escaneada(
                        ink_input,
                        pauta_eff,
                        first_baseline_y,
                        line_height_px,
                        can_w,
                        can_h,
                        scan_rng,
                        fundo_base=scan_fundo_pil,
                        dpi=effective_dpi,
                        margin_left_px=margin_left_x if custom_page_margins else None,
                        margin_bottom_px=margin_bottom_px if custom_page_margins else None,
                        page_index=page_idx,
                        paper_style=None if owns_scan_fundo else paper_style_eff,
                        fold_mode=fold_eff,
                        paper_seed=seed,
                    )
                finally:
                    if owns_scan_fundo and scan_fundo_pil is not None:
                        scan_fundo_pil.close()

            # finish_eff == "desk_photo"
            if ink_input is None:
                ink_input = (
                    raw_page.rgba
                    if isinstance(raw_page, _PageBuffer)
                    else np.asarray(raw_page, dtype=np.uint8)
                )
            sheet_rgba = _construir_papel_rgba(
                compose_ctx, page_idx, apply_normal_optics=False
            )
            sheet_rgb = np.ascontiguousarray(sheet_rgba[:, :, :3])
            if underlay_page is not None:
                ul_arr = (
                    underlay_page.rgba
                    if isinstance(underlay_page, _PageBuffer)
                    else np.asarray(underlay_page, dtype=np.uint8)
                )
                _compor_tinta_rgba_em_papel_rgb(
                    sheet_rgb, ul_arr, absorb_blur=False, dpi=effective_dpi
                )
            _compor_tinta_rgba_em_papel_rgb(
                sheet_rgb, ink_input, absorb_blur=True, dpi=effective_dpi
            )
            if fold_eff != "none":
                fold_rng = (
                    random.Random(_derivar_subseed(seed, "fold_page", page_idx))
                    if seed is not None
                    else rng
                )
                sheet_rgb = aplicar_dobras_papel(
                    sheet_rgb, fold_eff, fold_rng, dpi=effective_dpi
                )
            desk_rng = (
                random.Random(_derivar_subseed(seed, "desk_photo", page_idx))
                if seed is not None
                else rng
            )
            return _finalizar_pagina_foto_mesa(
                sheet_rgb,
                desk_rng,
                dpi=effective_dpi,
                page_index=page_idx,
            )
        finally:
            if underlay_page is not None:
                with contextlib.suppress(Exception):
                    underlay_page.close()
            raw_page.close()

    if info_out is not None and page_size_pt is not None:
        info_out["page_size_pt"] = page_size_pt

    if _is_cancelled(cancel_event):
        if info_out is not None:
            info_out["cancelled"] = True
        return

    # Caminho sob demanda: pagina apenas por layout e rasteriza SOMENTE a pagina visivel.
    if target_page_index is not None and not box_mode:
        page_slices, truncated_flag, was_cancelled = _paginar_linhas_continuas(
            compose_ctx,
            linhas_render,
            max_paginas=max_paginas,
            cancel_event=cancel_event,
        )
        if was_cancelled or _is_cancelled(cancel_event):
            if info_out is not None:
                info_out["cancelled"] = True
            return
        total_pages = max(1, len(page_slices))
        eff_page_idx = max(0, min(int(target_page_index), total_pages - 1))
        if info_out is not None:
            info_out["total_pages"] = total_pages
            info_out["num_paginas"] = total_pages
            info_out["page_index"] = eff_page_idx
            info_out["truncated"] = bool(truncated_flag)

        if seed is not None:
            page_seed = (
                int(seed)
                if eff_page_idx == 0
                else _derivar_subseed(seed, "preview_page", eff_page_idx)
            )
            rng.seed(page_seed)

        compose_ctx.max_paginas = 1
        compose_ctx.page_index = eff_page_idx
        compose_ctx.baseline_y = compose_ctx.start_baseline_y
        compose_ctx.linha_idx = compose_ctx.start_linha_idx
        compose_ctx.paginas = [_nova_pagina(compose_ctx)]
        compose_ctx.recursos["paginas"] = compose_ctx.paginas
        if underlay_pages is not None:
            underlay_pages.clear()
            underlay_pages.append(None)
        compose_ctx.margem_drift = (
            rng.uniform(-8.0, 10.0) * dpi_scale
            if (ritmo_humano and not box_mode)
            else 0.0
        )
        item_ctx.ar1_dy = 0.0

        for tipo_linha, conteudo_linha in page_slices[eff_page_idx]:
            if _is_cancelled(cancel_event):
                if info_out is not None:
                    info_out["cancelled"] = True
                return
            if tipo_linha == "image":
                ok = _compor_bloco_imagem(compose_ctx, conteudo_linha)
            elif not _contem_latex_nivel3(conteudo_linha):
                ok = _compor_linha_normal(
                    compose_ctx, conteudo_linha, tipo_linha == "equation"
                )
            else:
                ok = _compor_bloco_latex_nivel3(
                    compose_ctx, conteudo_linha, tipo_linha == "equation"
                )
            if not ok:
                break

        if _is_cancelled(cancel_event):
            if info_out is not None:
                info_out["cancelled"] = True
            return

        ausentes_sorted = sorted(ausentes)
        if _ausentes_out is not None:
            _ausentes_out.extend(ausentes_sorted)
        if info_out is not None:
            info_out["caracteres_ausentes"] = ausentes_sorted

        if compose_ctx.paginas:
            finished_raw = compose_ctx.paginas.pop(0)
            finished_ul = (
                underlay_pages.pop(0)
                if (underlay_pages is not None and underlay_pages)
                else None
            )
            final_page = _finalizar_para_emissao(
                finished_raw, eff_page_idx, finished_ul
            )
            if _is_cancelled(cancel_event):
                with contextlib.suppress(Exception):
                    final_page.close()
                if info_out is not None:
                    info_out["cancelled"] = True
                return
            yield final_page
        return

    compose_ctx.page_index = 0
    compose_ctx.paginas = [_nova_pagina(compose_ctx)]
    compose_ctx.recursos["paginas"] = compose_ctx.paginas
    if underlay_pages is not None:
        underlay_pages.clear()
        underlay_pages.append(None)
    compose_ctx.margem_drift = (
        rng.uniform(-8.0, 10.0) * dpi_scale if (ritmo_humano and not box_mode) else 0.0
    )
    item_ctx.ar1_dy = 0.0
    emitted_count = 0

    for tipo_linha, conteudo_linha in linhas_render:
        if _is_cancelled(cancel_event):
            if info_out is not None:
                info_out["cancelled"] = True
            return
        if max_paginas is not None:
            compose_ctx.max_paginas = max(0, max_paginas - emitted_count)
        if tipo_linha == "image":
            ok = _compor_bloco_imagem(compose_ctx, conteudo_linha)
        elif not _contem_latex_nivel3(conteudo_linha):
            ok = _compor_linha_normal(
                compose_ctx, conteudo_linha, tipo_linha == "equation"
            )
        else:
            ok = _compor_bloco_latex_nivel3(
                compose_ctx, conteudo_linha, tipo_linha == "equation"
            )

        while len(compose_ctx.paginas) > 1:
            if _is_cancelled(cancel_event):
                if info_out is not None:
                    info_out["cancelled"] = True
                return
            finished_raw = compose_ctx.paginas.pop(0)
            finished_ul = (
                underlay_pages.pop(0)
                if (underlay_pages is not None and underlay_pages)
                else None
            )
            final_page = _finalizar_para_emissao(
                finished_raw, emitted_count, finished_ul
            )
            emitted_count += 1
            if info_out is not None:
                info_out["num_paginas"] = emitted_count
            yield final_page

        if not ok:
            break

    if _is_cancelled(cancel_event):
        if info_out is not None:
            info_out["cancelled"] = True
        return

    ausentes_sorted = sorted(ausentes)
    if _ausentes_out is not None:
        _ausentes_out.extend(ausentes_sorted)
    if info_out is not None:
        info_out.setdefault("truncated", False)
        info_out["caracteres_ausentes"] = ausentes_sorted
    if _box_meta_out is not None:
        _box_meta_out["overflow"] = bool(compose_ctx.box_overflow)
        _box_meta_out["max_y_px"] = float(compose_ctx.box_max_y_ink)
        _box_meta_out["max_x_px"] = float(compose_ctx.box_max_x_ink)

    while compose_ctx.paginas:
        if _is_cancelled(cancel_event):
            if info_out is not None:
                info_out["cancelled"] = True
            return
        finished_raw = compose_ctx.paginas.pop(0)
        finished_ul = (
            underlay_pages.pop(0)
            if (underlay_pages is not None and underlay_pages)
            else None
        )
        final_page = _finalizar_para_emissao(
            finished_raw, emitted_count, finished_ul
        )
        emitted_count += 1
        if info_out is not None:
            info_out["num_paginas"] = emitted_count
        yield final_page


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
    salvar_pngs: bool = True,
    *,
    cancel_event: threading.Event | None = None,
    pen_instrument: str = "ballpoint",
    paper_style: str | None = None,
    fold_mode: str = "none",
    finish_mode: str | None = None,
    transparent_ink: bool = False,
) -> dict[str, Any]:
    """Renderiza arquivo .txt UTF-8 (ou segmentos coloridos) em streaming para PDF e PNGs opcionais."""
    quality_cfg = normalizar_qualidade_exportacao(export_quality=export_quality)
    quality_eff = quality_cfg["export_quality"]
    if segmentos is not None:
        texto_arg = ""
    else:
        if texto_path is None:
            raise ValueError("Informe texto_path ou segmentos.")
        texto_arg = Path(texto_path).read_text(encoding="utf-8")

    pdf_out, png_for_idx, single_png_direct = _preparar_caminhos_saida_streaming(
        saida_path
    )
    finish_eff = resolver_finish_mode(finish_mode, modo_escaneado)
    encoding, jpeg_quality, downscale_web = _selecionar_codificacao_pdf_continuo(
        quality_eff, finish_eff != "clean"
    )
    render_info: dict[str, Any] = {}
    out_pdf_writer = PdfWriter()
    out_pdf_writer.add_metadata({"/Title": "handwrite-py - Texto renderizado"})
    png_outs: list[Path] = []
    num_pages = 0

    page_iter = iter_renderizar_paginas(
        texto=texto_arg,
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
        cancel_event=cancel_event,
        pen_instrument=pen_instrument,
        paper_style=paper_style,
        fold_mode=fold_mode,
        finish_mode=finish_mode,
        transparent_ink=transparent_ink,
    )
    cancelled = False
    try:
        for page_idx, pagina_img in enumerate(page_iter):
            if _is_cancelled(cancel_event):
                cancelled = True
                with contextlib.suppress(Exception):
                    pagina_img.close()
                break
            rgb_img: Image.Image | None = None
            pdf_img: Image.Image | None = None
            try:
                explicit_page_pt = render_info.get("page_size_pt")
                pw, ph = pagina_img.size
                if explicit_page_pt is not None:
                    pg_w_pt = float(explicit_page_pt[0])
                    pg_h_pt = float(explicit_page_pt[1])
                elif (pw, ph) == (PAGE_W_PX, PAGE_H_PX):
                    pg_w_pt, pg_h_pt = float(A4[0]), float(A4[1])
                else:
                    pg_w_pt = pw * 72.0 / 300.0
                    pg_h_pt = ph * 72.0 / 300.0

                if transparent_ink:
                    white = Image.new("RGBA", pagina_img.size, (255, 255, 255, 255))
                    rgba_img = (
                        pagina_img
                        if pagina_img.mode == "RGBA"
                        else pagina_img.convert("RGBA")
                    )
                    owns_rgba = rgba_img is not pagina_img
                    try:
                        white.alpha_composite(rgba_img)
                        rgb_img = white.convert("RGB")
                    finally:
                        if owns_rgba:
                            rgba_img.close()
                        white.close()
                else:
                    rgb_img = (
                        pagina_img
                        if pagina_img.mode == "RGB"
                        else pagina_img.convert("RGB")
                    )
                if salvar_pngs:
                    if single_png_direct is not None and page_idx == 0:
                        png_path = single_png_direct
                    else:
                        if single_png_direct is not None and page_idx == 1 and png_outs:
                            indexed_first = png_for_idx(0)
                            png_outs[0].replace(indexed_first)
                            png_outs[0] = indexed_first
                        png_path = png_for_idx(page_idx)
                    if transparent_ink:
                        tmp_png = png_path.with_name(f"{png_path.name}.tmp")
                        try:
                            pagina_img.save(str(tmp_png), format="PNG", dpi=(300, 300))
                            os.replace(tmp_png, png_path)
                        except Exception:
                            with contextlib.suppress(OSError):
                                tmp_png.unlink()
                            raise
                    else:
                        rgb_img.save(png_path, format="PNG", dpi=(300, 300))
                    png_outs.append(png_path)

                if downscale_web:
                    scale_web = 200.0 / float(DOCUMENT_EXPORT_DPI)
                    tw_web = max(1, int(round(rgb_img.width * scale_web)))
                    th_web = max(1, int(round(rgb_img.height * scale_web)))
                    pdf_img = rgb_img.resize(
                        (tw_web, th_web), resample=Image.Resampling.LANCZOS
                    )
                    target_img = pdf_img
                else:
                    target_img = rgb_img

                _adicionar_pagina_imagem_pdf(
                    out_pdf_writer,
                    target_img,
                    pg_w_pt,
                    pg_h_pt,
                    encoding=encoding,
                    jpeg_quality=jpeg_quality,
                )
                num_pages += 1
            finally:
                if pdf_img is not None:
                    with contextlib.suppress(Exception):
                        pdf_img.close()
                if rgb_img is not None and rgb_img is not pagina_img:
                    with contextlib.suppress(Exception):
                        rgb_img.close()
                with contextlib.suppress(Exception):
                    pagina_img.close()
    finally:
        page_iter.close()

    if cancelled or render_info.get("cancelled") or _is_cancelled(cancel_event):
        for p_out in png_outs:
            with contextlib.suppress(OSError):
                p_out.unlink()
        return {
            "pdf": None,
            "pngs": [],
            "num_paginas": 0,
            "caracteres_ausentes": [],
            "cancelled": True,
        }

    if num_pages > 0:
        _salvar_pdf_pypdf_atomico(out_pdf_writer, pdf_out)

    return {
        "pdf": str(pdf_out),
        "pngs": [str(p) for p in png_outs],
        "num_paginas": num_pages,
        "caracteres_ausentes": list(render_info.get("caracteres_ausentes", [])),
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
