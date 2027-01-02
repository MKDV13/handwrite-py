"""Composicao de linhas, figuras e estado de paginacao."""

from __future__ import annotations

import hashlib
import math
import random
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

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
)
from handwrite.markup import ImageBlock, parse_inline_spans
from handwrite.paper import aplicar_variacao_optica_pagina_normal


LineMeta = list[
    tuple[RenderItem, float, float, list[tuple[Any, float, float]]]
]
DecoExtent = tuple[float, float, float, float]

_U16_255 = np.uint16(255)
_U16_127 = np.uint16(127)
_U32_255 = np.uint32(255)
_U32_127 = np.uint32(127)
_COLOR_INFO_U16_CACHE: dict[
    tuple[int, int, int], tuple[np.ndarray, np.ndarray, float, np.ndarray]
] = {}


def _get_color_info_u16(
    rgb: tuple[int, int, int],
) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
    info = _COLOR_INFO_U16_CACHE.get(rgb)
    if info is None:
        if len(_COLOR_INFO_U16_CACHE) > 256:
            _COLOR_INFO_U16_CACHE.clear()
        col = np.array(rgb, dtype=np.uint16)
        inv = np.array((255 - rgb[0], 255 - rgb[1], 255 - rgb[2]), dtype=np.uint16)
        lum = 0.2126 * float(rgb[0]) + 0.7152 * float(rgb[1]) + 0.0722 * float(rgb[2])
        a_vals = np.arange(256, dtype=np.uint16)[:, None]
        trans_lut = (
            _U16_255 - ((inv[None, :] * a_vals + _U16_127) // _U16_255)
        ).astype(np.uint8)
        col.flags.writeable = False
        inv.flags.writeable = False
        trans_lut.flags.writeable = False
        info = (col, inv, lum, trans_lut)
        _COLOR_INFO_U16_CACHE[rgb] = info
    return info


class _PageBuffer:
    """Buffer RGBA uint8 contiguo para blitting direto sem copias PIL por glifo."""

    __slots__ = ("rgba", "width", "height", "size", "mode")

    def __init__(self, rgba: np.ndarray) -> None:
        self.rgba = np.ascontiguousarray(rgba, dtype=np.uint8)
        self.height = int(self.rgba.shape[0])
        self.width = int(self.rgba.shape[1])
        self.size = (self.width, self.height)
        self.mode = "RGBA"

    def to_pil(self) -> Image.Image:
        return Image.fromarray(self.rgba, mode="RGBA")

    def close(self) -> None:
        self.rgba = np.empty((0, 0, 4), dtype=np.uint8)


def _compor_glifo_em_buffer(
    pagina: _PageBuffer,
    glifo_op: Any,
    dest_x: int,
    dest_y: int,
    *,
    blend_transparent: bool = False,
    blend_mode: str = "auto",
) -> None:
    """Compoe glifo alfa uint8 ou patch PIL RGBA diretamente na ROI do buffer."""
    pw, ph = pagina.width, pagina.height
    is_alpha_op = hasattr(glifo_op, "alpha") and hasattr(glifo_op, "rgb")
    if is_alpha_op:
        gw, gh = int(glifo_op.width), int(glifo_op.height)
    else:
        gw, gh = glifo_op.size

    x0 = max(0, int(dest_x))
    y0 = max(0, int(dest_y))
    x1 = min(pw, int(dest_x) + gw)
    y1 = min(ph, int(dest_y) + gh)
    if x0 >= x1 or y0 >= y1:
        return

    sx0 = x0 - int(dest_x)
    sy0 = y0 - int(dest_y)
    sx1 = sx0 + (x1 - x0)
    sy1 = sy0 + (y1 - y0)

    if is_alpha_op:
        src_a = glifo_op.alpha[sy0:sy1, sx0:sx1]
        src_rgb_tuple = glifo_op.rgb
        src_roi = None
        src_rgb = None
    else:
        pil_rgba = glifo_op if glifo_op.mode == "RGBA" else glifo_op.convert("RGBA")
        owns_pil = pil_rgba is not glifo_op
        try:
            arr_full = np.asarray(pil_rgba, dtype=np.uint8)
            src_roi = np.ascontiguousarray(arr_full[sy0:sy1, sx0:sx1])
        finally:
            if owns_pil:
                pil_rgba.close()
        src_rgb = src_roi[:, :, :3]
        src_a = src_roi[:, :, 3]
        src_rgb_tuple = None

    dst_roi = pagina.rgba[y0:y1, x0:x1]

    if not blend_transparent:
        if is_alpha_op:
            assert src_rgb_tuple is not None
            color_arr, inv_color_arr, ink_lum, trans_lut = _get_color_info_u16(
                src_rgb_tuple
            )
            if blend_mode == "source_over":
                use_source_over = True
            elif blend_mode == "multiply":
                use_source_over = False
            else:
                use_source_over = ink_lum >= 215.0 or (
                    ink_lum > 140.0 and float(dst_roi[:, :, :3].mean()) < 128.0
                )
            if use_source_over:
                a16 = src_a[:, :, None].astype(np.uint16)
                inv_a16 = _U16_255 - a16
                dst_rgb16 = dst_roi[:, :, :3].astype(np.uint16)
                out = (color_arr * a16 + dst_rgb16 * inv_a16 + _U16_127) // _U16_255
                dst_roi[:, :, :3] = out.astype(np.uint8)
            elif (y1 - y0) < 32767 and (x1 - x0) < 32767:
                dst_rgb = dst_roi[:, :, :3]
                dst_rgb[:] = cv2.multiply(dst_rgb, trans_lut[src_a], scale=1.0 / 255.0)
            else:
                a16 = src_a[:, :, None].astype(np.uint16)
                dst_rgb16 = dst_roi[:, :, :3].astype(np.uint16)
                abs_src = (inv_color_arr * a16 + _U16_127) // _U16_255
                trans = _U16_255 - abs_src
                out = (dst_rgb16 * trans + _U16_127) // _U16_255
                dst_roi[:, :, :3] = out.astype(np.uint8)
        else:
            assert src_rgb is not None
            if blend_mode == "source_over":
                use_source_over = True
            elif blend_mode == "multiply":
                use_source_over = False
            else:
                nz = src_a > 0
                if not np.any(nz):
                    return
                px_nz = src_rgb[nz]
                ink_lum = (
                    0.2126 * float(px_nz[:, 0].mean())
                    + 0.7152 * float(px_nz[:, 1].mean())
                    + 0.0722 * float(px_nz[:, 2].mean())
                )
                use_source_over = ink_lum >= 215.0 or (
                    ink_lum > 140.0 and float(dst_roi[:, :, :3].mean()) < 128.0
                )
            a16 = src_a[:, :, None].astype(np.uint16)
            dst_rgb16 = dst_roi[:, :, :3].astype(np.uint16)
            if use_source_over:
                inv_a16 = _U16_255 - a16
                out = (
                    src_rgb.astype(np.uint16) * a16
                    + dst_rgb16 * inv_a16
                    + _U16_127
                ) // _U16_255
            else:
                abs_src = (
                    (_U16_255 - src_rgb.astype(np.uint16)) * a16 + _U16_127
                ) // _U16_255
                trans = _U16_255 - abs_src
                out = (dst_rgb16 * trans + _U16_127) // _U16_255
            dst_roi[:, :, :3] = out.astype(np.uint8)
        return

    dst_a = dst_roi[:, :, 3]
    if not np.any(dst_a):
        mask = src_a > 0
        if not np.any(mask):
            return
        if is_alpha_op:
            assert src_rgb_tuple is not None
            dst_roi[mask, 0] = src_rgb_tuple[0]
            dst_roi[mask, 1] = src_rgb_tuple[1]
            dst_roi[mask, 2] = src_rgb_tuple[2]
            dst_roi[mask, 3] = src_a[mask]
        else:
            assert src_roi is not None
            dst_roi[mask] = src_roi[mask]
        return

    a_s = src_a.astype(np.uint32)
    a_d = dst_a.astype(np.uint32)
    w_s = a_s * _U32_255
    w_d = a_d * (_U32_255 - a_s)
    out_a_255 = w_s + w_d
    nz = out_a_255 > 0
    if not np.any(nz):
        return
    out_a = ((out_a_255 + _U32_127) // _U32_255).astype(np.uint8)
    denom = out_a_255[nz, None]
    half = denom >> np.uint32(1)
    if is_alpha_op:
        assert src_rgb_tuple is not None
        s_c = np.array(src_rgb_tuple, dtype=np.uint32)
    else:
        assert src_rgb is not None
        s_c = src_rgb[nz].astype(np.uint32)
    d_c = dst_roi[nz, :3].astype(np.uint32)
    dst_roi[nz, :3] = (
        (s_c * w_s[nz, None] + d_c * w_d[nz, None] + half) // denom
    ).astype(np.uint8)
    dst_roi[:, :, 3] = out_a


def _compor_multiply_em_buffer(
    pagina: _PageBuffer,
    patch_rgb_u8: np.ndarray,
    patch_alpha_u8: np.ndarray | int,
    dest_x: int,
    dest_y: int,
    *,
    modo_escaneado: bool = False,
) -> None:
    """Compoe patch RGB em modo multiply diretamente na ROI uint8/uint16 do buffer."""
    pw, ph = pagina.width, pagina.height
    gh, gw = int(patch_rgb_u8.shape[0]), int(patch_rgb_u8.shape[1])

    x0 = max(0, int(dest_x))
    y0 = max(0, int(dest_y))
    x1 = min(pw, int(dest_x) + gw)
    y1 = min(ph, int(dest_y) + gh)
    if x0 >= x1 or y0 >= y1:
        return

    sx0 = x0 - int(dest_x)
    sy0 = y0 - int(dest_y)
    sx1 = sx0 + (x1 - x0)
    sy1 = sy0 + (y1 - y0)

    src_rgb16 = patch_rgb_u8[sy0:sy1, sx0:sx1, :3].astype(np.uint16)
    if isinstance(patch_alpha_u8, np.ndarray):
        a_slice = patch_alpha_u8[sy0:sy1, sx0:sx1]
        src_a16 = (a_slice[:, :, None] if a_slice.ndim == 2 else a_slice).astype(
            np.uint16
        )
    else:
        src_a16 = np.uint16(max(0, min(255, int(round(float(patch_alpha_u8))))))

    bg_roi = pagina.rgba[y0:y1, x0:x1]
    abs_src = ((np.uint16(255) - src_rgb16) * src_a16 + np.uint16(127)) // np.uint16(255)

    if modo_escaneado:
        bg_rgb16 = bg_roi[:, :, :3].astype(np.uint16)
        bg_a16 = bg_roi[:, :, 3:4].astype(np.uint16)
        abs_bg = ((np.uint16(255) - bg_rgb16) * bg_a16 + np.uint16(127)) // np.uint16(255)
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
        bg_roi[:, :, :3] = out_rgb.astype(np.uint8)
        bg_roi[:, :, 3] = out_a[:, :, 0].astype(np.uint8)
    else:
        trans = np.uint16(255) - abs_src
        out_rgb = (
            bg_roi[:, :, :3].astype(np.uint16) * trans + np.uint16(127)
        ) // np.uint16(255)
        bg_roi[:, :, :3] = out_rgb.astype(np.uint8)
        bg_roi[:, :, 3] = 255


@dataclass
class RenderPageContext:
    box_mode: bool
    blend_transparent: bool
    can_w: int
    can_h: int
    pauta: bool
    fundo_base_img: Image.Image | None
    first_baseline_y: float
    start_baseline_y: float
    start_linha_idx: int
    line_height_px: float
    margin_left_x: float
    margin_top_px: float
    margin_bottom_px: float
    usable_w: float
    dpi_scale: float
    cell_height_px: float
    escala: float
    ritmo_humano: bool
    centralizar_equacoes: bool
    max_paginas: int | None
    baselines_custom: list[float] | None
    baseline_y: float
    linha_idx: int
    margem_drift: float
    box_overflow: bool
    box_max_y_ink: float
    box_max_x_ink: float
    paginas: list[Image.Image]
    info_out: dict[str, Any] | None
    recursos: dict[str, Any]
    rng: random.Random
    item_ctx: Any
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]]
    figuras_map: dict[str, Any]
    pasta_imagens: Path | None
    latex: bool
    space_w: float
    fallback_w: float
    base_tracking: float
    _preparar_linha_com_estilos_core: Callable[..., Any]
    _preparar_item: Callable[..., Any]
    _compor_glifo: Callable[..., Any]
    _criar_pagina_a4: Callable[..., Any]
    _criar_patch_marca_texto: Callable[..., Any]
    _criar_patch_sublinhado: Callable[..., Any]
    _criar_patch_rasura: Callable[..., Any]
    _render_decorations_runs: Callable[..., Any]
    _compor_multiply_patch: Callable[..., Any]
    _ink_bbox_alpha: Callable[..., Any]
    _item_is_blank_space: Callable[..., Any]
    _contem_latex_nivel3: Callable[..., Any]
    _carregar_imagem_figura: Callable[..., Any]
    _preparar_figura_para_multiply: Callable[..., Any]
    _tokenizar_styled_chars: Callable[..., Any]
    _quebrar_paragrafo_tokens: Callable[..., Any]
    text_align: str = "left"
    custom_page_margins: bool = False
    use_numpy_page_buffer: bool = False
    _page_template_rgba: np.ndarray | None = None
    stroke_width_px: float | None = None
    char_optical_metrics: Any | None = None
    page_index: int = 0
    base_seed: int | None = None
    paper_style: str | None = None
    effective_dpi: int = 300
    underlay_pages: list[Any] | None = None


def _desenhar_ops(
    ctx: RenderPageContext,
    pagina: Image.Image,
    ops: list[tuple[Image.Image, float, float]],
    origin_x: float,
    origin_y: float,
) -> None:
    for img_op, rx, ry in ops:
        ctx._compor_glifo(
            pagina,
            img_op,
            int(round(origin_x + rx)),
            int(round(origin_y + ry)),
        )


def _derivar_rng_pagina_normal(ctx: RenderPageContext) -> random.Random:
    if ctx.base_seed is not None:
        hasher = hashlib.blake2b(digest_size=8)
        hasher.update(str(int(ctx.base_seed)).encode("utf-8"))
        hasher.update(b"|normal_paper|")
        hasher.update(str(int(ctx.page_index)).encode("utf-8"))
        return random.Random(int.from_bytes(hasher.digest(), "big"))
    return random.Random(ctx.rng.randrange(0, 2**64))


def _construir_papel_rgba(
    ctx: RenderPageContext,
    page_idx: int,
    *,
    apply_normal_optics: bool = False,
) -> np.ndarray:
    """Constroi array RGBA uint8 independente do papel para a pagina solicitada."""
    if ctx.fundo_base_img is not None:
        if ctx._page_template_rgba is None:
            rgba_pil = (
                ctx.fundo_base_img
                if ctx.fundo_base_img.mode == "RGBA"
                else ctx.fundo_base_img.convert("RGBA")
            )
            owns_pil = rgba_pil is not ctx.fundo_base_img
            try:
                ctx._page_template_rgba = np.array(rgba_pil, dtype=np.uint8, copy=True)
            finally:
                if owns_pil:
                    rgba_pil.close()
        arr = ctx._page_template_rgba.copy()
    elif ctx.paper_style is not None and ctx.paper_style in (
        "parchment_aged",
        "kraft_vintage",
    ):
        kwargs_proc: dict[str, Any] = {
            "paper_style": ctx.paper_style,
            "dpi": int(ctx.effective_dpi),
            "seed": ctx.base_seed,
            "page_index": int(page_idx),
        }
        if ctx.custom_page_margins:
            kwargs_proc["margin_left_px"] = ctx.margin_left_x
            kwargs_proc["margin_bottom_px"] = ctx.margin_bottom_px
        base_pil = ctx._criar_pagina_a4(
            ctx.pauta,
            ctx.first_baseline_y,
            ctx.line_height_px,
            ctx.can_w,
            ctx.can_h,
            **kwargs_proc,
        )
        try:
            arr = np.array(base_pil, dtype=np.uint8, copy=True)
        finally:
            base_pil.close()
    else:
        if ctx._page_template_rgba is None:
            kwargs_base: dict[str, Any] = {}
            if ctx.custom_page_margins:
                kwargs_base["margin_left_px"] = ctx.margin_left_x
                kwargs_base["margin_bottom_px"] = ctx.margin_bottom_px
            if ctx.paper_style is not None:
                kwargs_base["paper_style"] = ctx.paper_style
                kwargs_base["dpi"] = int(ctx.effective_dpi)
                kwargs_base["seed"] = ctx.base_seed
                kwargs_base["page_index"] = int(page_idx)
            base_pil = ctx._criar_pagina_a4(
                ctx.pauta,
                ctx.first_baseline_y,
                ctx.line_height_px,
                ctx.can_w,
                ctx.can_h,
                **kwargs_base,
            )
            try:
                ctx._page_template_rgba = np.array(base_pil, dtype=np.uint8, copy=True)
            finally:
                base_pil.close()
        arr = ctx._page_template_rgba.copy()

    if apply_normal_optics and int(page_idx) > 0:
        is_proc_textured = ctx.fundo_base_img is None and ctx.paper_style in (
            "parchment_aged",
            "kraft_vintage",
        )
        if not is_proc_textured:
            saved_idx = ctx.page_index
            ctx.page_index = int(page_idx)
            try:
                page_rng = _derivar_rng_pagina_normal(ctx)
            finally:
                ctx.page_index = saved_idx
            aplicar_variacao_optica_pagina_normal(
                arr,
                int(page_idx),
                page_rng,
                is_custom_bg=(
                    ctx.fundo_base_img is not None
                    or (
                        ctx.paper_style is not None
                        and ctx.paper_style not in ("ruled", "blank")
                    )
                ),
                pauta=ctx.pauta,
                dpi_scale=ctx.dpi_scale,
            )
    return arr


def _nova_pagina(ctx: RenderPageContext) -> Any:
    apply_normal_optics = (
        not ctx.blend_transparent and not ctx.box_mode and int(ctx.page_index) > 0
    )
    if not ctx.use_numpy_page_buffer:
        if ctx.blend_transparent:
            return Image.new("RGBA", (ctx.can_w, ctx.can_h), (0, 0, 0, 0))
        if ctx.paper_style is not None:
            arr_style = _construir_papel_rgba(
                ctx, ctx.page_index, apply_normal_optics=apply_normal_optics
            )
            return Image.fromarray(arr_style, mode="RGBA")
        if ctx.fundo_base_img is not None:
            page_pil = ctx.fundo_base_img.convert("RGBA")
        elif ctx.custom_page_margins:
            page_pil = ctx._criar_pagina_a4(
                ctx.pauta,
                ctx.first_baseline_y,
                ctx.line_height_px,
                ctx.can_w,
                ctx.can_h,
                margin_left_px=ctx.margin_left_x,
                margin_bottom_px=ctx.margin_bottom_px,
            )
        else:
            page_pil = ctx._criar_pagina_a4(
                ctx.pauta,
                ctx.first_baseline_y,
                ctx.line_height_px,
                ctx.can_w,
                ctx.can_h,
            )
        if apply_normal_optics:
            arr_pil = np.array(page_pil, dtype=np.uint8, copy=True)
            page_pil.close()
            aplicar_variacao_optica_pagina_normal(
                arr_pil,
                ctx.page_index,
                _derivar_rng_pagina_normal(ctx),
                is_custom_bg=(ctx.fundo_base_img is not None),
                pauta=ctx.pauta,
                dpi_scale=ctx.dpi_scale,
            )
            return Image.fromarray(arr_pil, mode="RGBA")
        return page_pil

    if ctx.blend_transparent:
        return _PageBuffer(np.zeros((ctx.can_h, ctx.can_w, 4), dtype=np.uint8))

    if ctx.paper_style is not None:
        return _PageBuffer(
            _construir_papel_rgba(
                ctx, ctx.page_index, apply_normal_optics=apply_normal_optics
            )
        )

    if ctx._page_template_rgba is None:
        if ctx.fundo_base_img is not None:
            rgba_pil = (
                ctx.fundo_base_img
                if ctx.fundo_base_img.mode == "RGBA"
                else ctx.fundo_base_img.convert("RGBA")
            )
            owns_pil = rgba_pil is not ctx.fundo_base_img
            try:
                ctx._page_template_rgba = np.array(rgba_pil, dtype=np.uint8, copy=True)
            finally:
                if owns_pil:
                    rgba_pil.close()
        else:
            if ctx.custom_page_margins:
                base_pil = ctx._criar_pagina_a4(
                    ctx.pauta,
                    ctx.first_baseline_y,
                    ctx.line_height_px,
                    ctx.can_w,
                    ctx.can_h,
                    margin_left_px=ctx.margin_left_x,
                    margin_bottom_px=ctx.margin_bottom_px,
                )
            else:
                base_pil = ctx._criar_pagina_a4(
                    ctx.pauta,
                    ctx.first_baseline_y,
                    ctx.line_height_px,
                    ctx.can_w,
                    ctx.can_h,
                )
            try:
                ctx._page_template_rgba = np.array(base_pil, dtype=np.uint8, copy=True)
            finally:
                base_pil.close()
    buf = _PageBuffer(ctx._page_template_rgba.copy())
    if apply_normal_optics:
        aplicar_variacao_optica_pagina_normal(
            buf.rgba,
            ctx.page_index,
            _derivar_rng_pagina_normal(ctx),
            is_custom_bg=(ctx.fundo_base_img is not None),
            pauta=ctx.pauta,
            dpi_scale=ctx.dpi_scale,
        )
    return buf


def _baseline_em_idx(ctx: RenderPageContext, idx_b: int) -> float:
    assert ctx.baselines_custom is not None
    if idx_b < len(ctx.baselines_custom):
        return ctx.baselines_custom[idx_b]
    extra = idx_b - (len(ctx.baselines_custom) - 1)
    return ctx.baselines_custom[-1] + extra * ctx.line_height_px


def _iniciar_nova_pagina(ctx: RenderPageContext) -> bool:
    if ctx.max_paginas is not None and len(ctx.paginas) >= ctx.max_paginas:
        if ctx.info_out is not None:
            ctx.info_out["truncated"] = True
        return False
    ctx.page_index = int(ctx.page_index) + 1
    ctx.paginas.append(_nova_pagina(ctx))
    if ctx.underlay_pages is not None:
        ctx.underlay_pages.append(None)
    ctx.baseline_y = ctx.start_baseline_y
    ctx.linha_idx = ctx.start_linha_idx
    ctx.margem_drift = (
        ctx.rng.uniform(-8.0, 10.0) * ctx.dpi_scale
        if (ctx.ritmo_humano and not ctx.box_mode)
        else 0.0
    )
    if hasattr(ctx.item_ctx, "ar1_dy"):
        ctx.item_ctx.ar1_dy = 0.0
    return True


def _registrar_extents_linha(
    ctx: RenderPageContext,
    linha_meta_ext: LineMeta,
    ref_y_ext: float,
    line_max_y_ext: float,
    *,
    is_non_empty: bool,
    wave_amp_ext: float = 0.0,
    wave_phase_ext: float = 0.0,
    wave_freq_ext: float = 0.0,
    line_slope_ext: float = 0.0,
    deco_extents: list[DecoExtent] | None = None,
) -> None:
    if not ctx.box_mode or not is_non_empty:
        return

    center_x_ext = ctx.margin_left_x + ctx.usable_w * 0.5

    def onda_em(x_val: float) -> float:
        off = 0.0
        if wave_amp_ext > 0.0:
            off += wave_amp_ext * math.sin(
                (x_val - ctx.margin_left_x) * wave_freq_ext + wave_phase_ext
            )
        if line_slope_ext != 0.0:
            off += line_slope_ext * (x_val - center_x_ext)
        return off

    min_x_line: float | None = None
    min_y_line: float | None = None
    max_x_line: float | None = None
    max_y_line: float | None = None

    def incluir_bbox(bx0: float, by0: float, bx1: float, by1: float) -> None:
        nonlocal min_x_line, min_y_line, max_x_line, max_y_line
        min_x_line = bx0 if min_x_line is None else min(min_x_line, bx0)
        min_y_line = by0 if min_y_line is None else min(min_y_line, by0)
        max_x_line = bx1 if max_x_line is None else max(max_x_line, bx1)
        max_y_line = by1 if max_y_line is None else max(max_y_line, by1)

    for token, gx, advance, ops in linha_meta_ext:
        onda_g = onda_em(gx)
        if ops:
            for image, rx, ry in ops:
                bx0 = gx + rx
                by0 = ref_y_ext + onda_g + ry
                incluir_bbox(bx0, by0, bx0 + image.width, by0 + image.height)
        elif not ctx._item_is_blank_space(token):
            incluir_bbox(gx, ref_y_ext + onda_g, gx + advance, ref_y_ext + onda_g)

    if deco_extents:
        for bbox in deco_extents:
            incluir_bbox(*bbox)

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

    ctx.box_max_y_ink = max(ctx.box_max_y_ink, max_y_line)
    ctx.box_max_x_ink = max(ctx.box_max_x_ink, max_x_line)
    if (
        ref_y_ext > float(ctx.can_h)
        or max_y_line > float(ctx.can_h) + 1.0
        or max_x_line > float(ctx.can_w) + 1.0
        or min_x_line < -1.0
        or min_y_line < -1.0
    ):
        ctx.box_overflow = True


def _preparar_linha_com_estilos(
    ctx: RenderPageContext,
    linha_itens: list[RenderItem],
    eh_bloco: bool,
    escala_linha: float,
    *,
    forcar_centralizar: bool = False,
) -> tuple[LineMeta, float, float, float, float, float, float, float]:
    prepared, ctx.margem_drift = ctx._preparar_linha_com_estilos_core(
        linha_itens,
        eh_bloco,
        escala_linha,
        forcar_centralizar=forcar_centralizar,
        text_align=ctx.text_align,
        margin_left_x=ctx.margin_left_x,
        usable_w=ctx.usable_w,
        centralizar_equacoes=ctx.centralizar_equacoes,
        dpi_scale=ctx.dpi_scale,
        ritmo_humano=ctx.ritmo_humano,
        rng=ctx.rng,
        margem_drift=ctx.margem_drift,
        cache=ctx.cache,
        base_tracking=ctx.base_tracking,
        cell_height_px=ctx.cell_height_px,
        escala_base=ctx.escala,
        box_mode=ctx.box_mode,
        char_metrics=ctx.char_optical_metrics,
        item_ctx=ctx.item_ctx,
        _preparar_item=lambda *args, **kwargs: ctx._preparar_item(
            ctx.item_ctx, *args, **kwargs
        ),
    )
    if len(prepared) == 7:
        return (*prepared, 0.0)
    return prepared


def _compor_linha_preparada(
    ctx: RenderPageContext,
    pagina: Image.Image,
    linha_meta: LineMeta,
    wave_amp: float,
    wave_phase: float,
    wave_freq: float,
    ref_origin_y: float,
    escala_linha: float,
    *,
    eh_bloco: bool = False,
    line_slope: float = 0.0,
) -> list[DecoExtent]:
    center_x = ctx.margin_left_x + ctx.usable_w * 0.5

    def onda_em(x_val: float) -> float:
        off = 0.0
        if wave_amp > 0.0:
            off += wave_amp * math.sin(
                (x_val - ctx.margin_left_x) * wave_freq + wave_phase
            )
        if line_slope != 0.0:
            off += line_slope * (x_val - center_x)
        return off

    rel_baseline_eq = (
        (0.27 * ctx.line_height_px * (escala_linha / ctx.escala)) if eh_bloco else 0.0
    )
    deco_extents: list[DecoExtent] = []
    hl_runs = ctx._render_decorations_runs(
        linha_meta,
        lambda token: getattr(token, "highlight_rgb", None) is not None,
        lambda token: getattr(token, "highlight_rgb", None),
    )
    for hl_rgb, hx0, hx1, h_min_y, h_max_y in hl_runs:
        if hl_rgb is None or hx1 <= hx0:
            continue
        band_top = min(
            h_min_y - 2.0 * ctx.dpi_scale,
            rel_baseline_eq - ctx.cell_height_px * 0.44 * escala_linha,
        )
        band_bot = max(
            h_max_y + 1.0 * ctx.dpi_scale,
            rel_baseline_eq + ctx.cell_height_px * 0.08 * escala_linha,
        )
        band_h = max(16.0, band_bot - band_top)
        rgb_u8, alpha_u8, h_ox, h_oy = ctx._criar_patch_marca_texto(
            hx1 - hx0,
            band_h,
            hl_rgb,
            escala_linha,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
        )
        onda_mid = onda_em((hx0 + hx1) * 0.5)
        dest_hx = int(round(hx0 + h_ox))
        dest_hy = int(round(ref_origin_y + onda_mid + band_top + h_oy))
        if ctx.box_mode:
            bbox = ctx._ink_bbox_alpha(alpha_u8, dest_hx, dest_hy)
            if bbox is not None:
                deco_extents.append(bbox)
        ctx._compor_multiply_patch(
            pagina,
            rgb_u8,
            alpha_u8,
            dest_hx,
            dest_hy,
            modo_escaneado=ctx.blend_transparent,
        )

    for _, gx, _, ops in linha_meta:
        if ops:
            _desenhar_ops(ctx, pagina, ops, gx, ref_origin_y + onda_em(gx))

    ul_runs = ctx._render_decorations_runs(
        linha_meta,
        lambda token: bool(getattr(token, "underline", False)),
        lambda token: token.rgb,
    )
    ul_offset_y = rel_baseline_eq + max(
        5.0 * ctx.dpi_scale, ctx.cell_height_px * 0.09 * escala_linha
    )
    sw_deco_kwargs = (
        {"stroke_width_px": ctx.stroke_width_px}
        if ctx.stroke_width_px is not None
        else {}
    )
    ul_clearance = 3.0 * ctx.dpi_scale
    if ctx.stroke_width_px is not None:
        est_ul = 0.82 * max(
            1.3, 0.88 * max(1.8, min(12.0, float(ctx.stroke_width_px))) * escala_linha
        )
        ul_clearance = max(ul_clearance, est_ul * 0.65 + 2.5 * ctx.dpi_scale)
    for u_rgb, ux0, ux1, _, u_max_y in ul_runs:
        if ux1 <= ux0:
            continue
        u_y = max(ul_offset_y, u_max_y + ul_clearance)
        u_patch, u_ox, u_oy = ctx._criar_patch_sublinhado(
            ux1 - ux0,
            u_rgb,
            escala_linha,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            **sw_deco_kwargs,
        )
        onda_mid = onda_em((ux0 + ux1) * 0.5)
        dest_ux = int(round(ux0 + u_ox))
        dest_uy = int(round(ref_origin_y + onda_mid + u_y + u_oy))
        if ctx.box_mode:
            bbox = ctx._ink_bbox_alpha(
                np.asarray(u_patch.getchannel("A")), dest_ux, dest_uy
            )
            if bbox is not None:
                deco_extents.append(bbox)
        ctx._compor_glifo(pagina, u_patch, dest_ux, dest_uy)

    st_runs = ctx._render_decorations_runs(
        linha_meta,
        lambda token: bool(getattr(token, "strikethrough", False)),
        lambda token: token.rgb,
    )
    for s_rgb, sx0, sx1, s_min_y, s_max_y in st_runs:
        if sx1 <= sx0:
            continue
        run_tokens = [
            token
            for token, cx, advance, ops in linha_meta
            if bool(getattr(token, "strikethrough", False))
            and not ctx._item_is_blank_space(token)
            and token.rgb == s_rgb
            and ops
            and (cx + max(advance, 1.0)) >= (sx0 - 1.0)
            and cx <= (sx1 + 1.0)
        ]
        has_tall_token = any(
            isinstance(
                token,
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
                isinstance(token, RenderToken)
                and token.alinhar_centro
                and token.escala_mult > 1.0
            )
            for token in run_tokens
        )
        is_tall_span = (
            s_max_y - s_min_y
        ) > ctx.cell_height_px * 0.72 * escala_linha
        if (eh_bloco or has_tall_token or is_tall_span) and s_max_y > s_min_y:
            st_offset_y = (s_min_y + s_max_y) * 0.5
        else:
            token_tops = [
                -min(ry for _, _, ry in ops)
                for token, cx, advance, ops in linha_meta
                if bool(getattr(token, "strikethrough", False))
                and not ctx._item_is_blank_space(token)
                and token.rgb == s_rgb
                and ops
                and (cx + max(advance, 1.0)) >= (sx0 - 1.0)
                and cx <= (sx1 + 1.0)
                and min(ry for _, _, ry in ops) < 0.0
            ]
            if token_tops:
                ref_h = float(statistics.median(token_tops))
                st_offset_y = -max(
                    3.0 * ctx.dpi_scale,
                    min(ref_h * 0.38, ctx.cell_height_px * 0.20 * escala_linha),
                )
            elif s_min_y < -2.0:
                st_offset_y = -max(
                    3.0 * ctx.dpi_scale,
                    min(
                        (-s_min_y) * 0.35,
                        ctx.cell_height_px * 0.20 * escala_linha,
                    ),
                )
            else:
                st_offset_y = -ctx.cell_height_px * 0.13 * escala_linha
        s_patch, s_ox, s_oy = ctx._criar_patch_rasura(
            sx1 - sx0,
            s_rgb,
            escala_linha,
            ctx.rng,
            ritmo_humano=ctx.ritmo_humano,
            **sw_deco_kwargs,
        )
        onda_mid = onda_em((sx0 + sx1) * 0.5)
        dest_sx = int(round(sx0 + s_ox))
        dest_sy = int(round(ref_origin_y + onda_mid + st_offset_y + s_oy))
        if ctx.box_mode:
            bbox = ctx._ink_bbox_alpha(
                np.asarray(s_patch.getchannel("A")), dest_sx, dest_sy
            )
            if bbox is not None:
                deco_extents.append(bbox)
        ctx._compor_glifo(pagina, s_patch, dest_sx, dest_sy)
    return deco_extents


def _desenhar_linha_com_estilos(
    ctx: RenderPageContext,
    pagina: Image.Image,
    linha: list[RenderItem],
    eh_bloco: bool,
    ref_origin_y: float,
    escala_linha: float,
    *,
    forcar_centralizar: bool = False,
) -> None:
    (
        linha_meta,
        wave_amp,
        wave_phase,
        wave_freq,
        _,
        _,
        _,
        line_slope,
    ) = _preparar_linha_com_estilos(
        ctx, linha, eh_bloco, escala_linha, forcar_centralizar=forcar_centralizar
    )
    _compor_linha_preparada(
        ctx,
        pagina,
        linha_meta,
        wave_amp,
        wave_phase,
        wave_freq,
        ref_origin_y,
        escala_linha,
        eh_bloco=eh_bloco,
        line_slope=line_slope,
    )


def _compor_bloco_imagem(ctx: RenderPageContext, img_block: ImageBlock) -> bool:
    raw_fig = ctx._carregar_imagem_figura(
        img_block.image_id, ctx.figuras_map, ctx.pasta_imagens
    )
    if raw_fig is None:
        return True
    try:
        prep_fig = ctx._preparar_figura_para_multiply(raw_fig)
    finally:
        raw_fig.close()

    try:
        has_caption = bool(img_block.caption or img_block.caption_styled)
        cap_escala = max(0.10, ctx.escala * 0.85)
        cap_lines: list[list[RenderItem]] = []
        if has_caption:
            if img_block.caption_styled:
                cap_styled = list(img_block.caption_styled)
            else:
                assert img_block.caption is not None
                cap_stream = [
                    (ch, img_block.caption_rgb) for ch in img_block.caption
                ]
                cap_styled = parse_inline_spans(cap_stream, latex=ctx.latex)
            cap_tokens = ctx._tokenizar_styled_chars(
                cap_styled, bloco=False, latex=ctx.latex
            )
            cap_scale_rel = cap_escala / ctx.escala
            cap_lines = ctx._quebrar_paragrafo_tokens(
                cap_tokens,
                ctx.usable_w,
                ctx.cache,
                cap_escala,
                ctx.space_w * cap_scale_rel,
                ctx.fallback_w * cap_scale_rel,
                ctx.base_tracking * cap_scale_rel,
                img_block.caption_rgb,
            )

        pad_after = max(6.0 * ctx.dpi_scale, ctx.line_height_px * 0.25)
        page_bottom_limit = (
            ctx.can_h - ctx.margin_bottom_px + ctx.line_height_px * 0.15
        )
        caption_reserve = (
            (len(cap_lines) * ctx.line_height_px + pad_after) if cap_lines else 0.0
        )

        if ctx.baselines_custom is not None:
            at_top = ctx.linha_idx <= ctx.start_linha_idx
            cur_base = (
                _baseline_em_idx(ctx, ctx.linha_idx)
                if (ctx.box_mode and ctx.baselines_custom)
                else (
                    ctx.baselines_custom[
                        min(ctx.linha_idx, len(ctx.baselines_custom) - 1)
                    ]
                    if ctx.baselines_custom
                    else ctx.start_baseline_y
                )
            )
        else:
            at_top = ctx.baseline_y <= ctx.start_baseline_y + 1e-3
            cur_base = ctx.baseline_y

        if ctx.box_mode:
            fig_top = max(
                ctx.margin_top_px, cur_base - ctx.line_height_px * 0.75
            )
            box_inner_h = max(
                24.0,
                float(ctx.can_h) - ctx.margin_top_px - ctx.margin_bottom_px,
            )
            max_fig_h = min(
                box_inner_h,
                max(
                    24.0,
                    float(ctx.can_h)
                    - ctx.margin_bottom_px
                    - fig_top
                    - caption_reserve,
                ),
            )
        else:
            top_of_page_y = ctx.start_baseline_y - ctx.line_height_px * 0.75
            fig_top = cur_base - ctx.line_height_px * 0.75
            max_fig_h = max(
                ctx.line_height_px * 1.5,
                page_bottom_limit - top_of_page_y - caption_reserve,
            )

        max_fig_w = max(40.0, ctx.usable_w * img_block.width_ratio)
        scale_fig = min(
            max_fig_w / float(max(1, prep_fig.width)),
            max_fig_h / float(max(1, prep_fig.height)),
        )
        fig_w = max(1, int(round(prep_fig.width * scale_fig)))
        fig_h = max(1, int(round(prep_fig.height * scale_fig)))

        available_h = page_bottom_limit - fig_top - caption_reserve
        if not ctx.box_mode and not at_top and fig_h > available_h:
            if not _iniciar_nova_pagina(ctx):
                return False
            cur_base = (
                ctx.baselines_custom[ctx.start_linha_idx]
                if ctx.baselines_custom is not None
                else ctx.start_baseline_y
            )
            fig_top = cur_base - ctx.line_height_px * 0.75

        if prep_fig.size != (fig_w, fig_h):
            fig_resized = prep_fig.resize(
                (fig_w, fig_h), resample=Image.Resampling.LANCZOS
            )
        else:
            fig_resized = prep_fig

        try:
            dest_x = int(
                round(ctx.margin_left_x + (ctx.usable_w - fig_w) / 2.0)
            )
            dest_y = int(round(fig_top))
            ctx._compor_multiply_patch(
                ctx.paginas[-1],
                np.asarray(fig_resized, dtype=np.uint8),
                255,
                dest_x,
                dest_y,
                modo_escaneado=ctx.blend_transparent,
            )
            if ctx.box_mode:
                ctx.box_max_y_ink = max(
                    ctx.box_max_y_ink, float(dest_y + fig_h)
                )
                ctx.box_max_x_ink = max(
                    ctx.box_max_x_ink, float(dest_x + fig_w)
                )
                if (
                    dest_x < -1
                    or dest_y < -1
                    or float(dest_x + fig_w) > float(ctx.can_w) + 1.0
                    or float(dest_y + fig_h) > float(ctx.can_h) + 1.0
                ):
                    ctx.box_overflow = True
        finally:
            if fig_resized is not prep_fig:
                fig_resized.close()
    finally:
        prep_fig.close()

    fig_bottom = fig_top + fig_h
    target_next_y = fig_bottom + pad_after

    if ctx.baselines_custom is not None:
        while (
            ctx.box_mode or ctx.linha_idx < len(ctx.baselines_custom)
        ) and _baseline_em_idx(ctx, ctx.linha_idx) - ctx.line_height_px * 0.55 < target_next_y:
            ctx.linha_idx += 1
    else:
        while ctx.baseline_y - ctx.line_height_px * 0.55 < target_next_y:
            ctx.baseline_y += ctx.line_height_px

    if cap_lines:
        if ctx.box_mode:
            for cap_i, cap_line in enumerate(cap_lines):
                (
                    cap_meta,
                    cap_wave_amp,
                    cap_wave_phase,
                    cap_wave_freq,
                    cap_min_y,
                    cap_max_y,
                    _,
                    cap_slope,
                ) = _preparar_linha_com_estilos(
                    ctx, cap_line, False, cap_escala, forcar_centralizar=True
                )
                cap_has_content = any(
                    not ctx._item_is_blank_space(token)
                    for token, _, _, _ in cap_meta
                )
                cap_base_y = (
                    _baseline_em_idx(ctx, ctx.linha_idx)
                    if ctx.baselines_custom is not None
                    else ctx.baseline_y
                )
                if cap_i == 0 and (cap_base_y + cap_min_y) < target_next_y:
                    delta_cap = target_next_y - (cap_base_y + cap_min_y)
                    cap_base_y += delta_cap
                    if ctx.baselines_custom is None:
                        ctx.baseline_y += delta_cap
                    else:
                        while _baseline_em_idx(ctx, ctx.linha_idx) < cap_base_y:
                            ctx.linha_idx += 1
                cap_decos = _compor_linha_preparada(
                    ctx,
                    ctx.paginas[-1],
                    cap_meta,
                    cap_wave_amp,
                    cap_wave_phase,
                    cap_wave_freq,
                    cap_base_y,
                    cap_escala,
                    eh_bloco=False,
                    line_slope=cap_slope,
                )
                _registrar_extents_linha(
                    ctx,
                    cap_meta,
                    cap_base_y,
                    cap_max_y,
                    is_non_empty=cap_has_content,
                    wave_amp_ext=cap_wave_amp,
                    wave_phase_ext=cap_wave_phase,
                    wave_freq_ext=cap_wave_freq,
                    line_slope_ext=cap_slope,
                    deco_extents=cap_decos,
                )
                if ctx.baselines_custom is not None:
                    ctx.linha_idx += 1
                else:
                    ctx.baseline_y += ctx.line_height_px
        else:
            for cap_i, cap_line in enumerate(cap_lines):
                if ctx.baselines_custom is not None:
                    if ctx.linha_idx >= len(ctx.baselines_custom):
                        if cap_i == 0:
                            cap_base_y = min(
                                ctx.can_h - ctx.margin_bottom_px,
                                fig_bottom + ctx.line_height_px * 0.82,
                            )
                        else:
                            if not _iniciar_nova_pagina(ctx):
                                return False
                            cap_base_y = ctx.baselines_custom[
                                min(ctx.linha_idx, len(ctx.baselines_custom) - 1)
                            ]
                            ctx.linha_idx += 1
                    else:
                        cap_base_y = ctx.baselines_custom[ctx.linha_idx]
                        ctx.linha_idx += 1
                else:
                    if cap_i > 0 and ctx.baseline_y > (ctx.can_h - ctx.margin_bottom_px):
                        if not _iniciar_nova_pagina(ctx):
                            return False
                    cap_base_y = ctx.baseline_y
                    ctx.baseline_y += ctx.line_height_px
                _desenhar_linha_com_estilos(
                    ctx,
                    ctx.paginas[-1],
                    cap_line,
                    False,
                    cap_base_y,
                    cap_escala,
                    forcar_centralizar=True,
                )
    return True


def _compor_linha_normal(
    ctx: RenderPageContext, linha: list[RenderItem], eh_bloco: bool
) -> bool:
    if ctx.box_mode:
        precisa_quebra = False
    elif ctx.baselines_custom is not None:
        precisa_quebra = ctx.linha_idx > ctx.start_linha_idx and (
            ctx.linha_idx >= len(ctx.baselines_custom)
            or (
                eh_bloco
                and (ctx.linha_idx + 1 >= len(ctx.baselines_custom))
            )
        )
    else:
        precisa_quebra = ctx.baseline_y > ctx.start_baseline_y and (
            ctx.baseline_y > ctx.can_h - ctx.margin_bottom_px
            or (
                eh_bloco
                and (
                    ctx.baseline_y + ctx.line_height_px
                    > ctx.can_h - ctx.margin_bottom_px
                )
            )
        )
    if precisa_quebra and not _iniciar_nova_pagina(ctx):
        return False

    if ctx.baselines_custom is not None:
        if ctx.box_mode:
            base_atual = _baseline_em_idx(ctx, ctx.linha_idx)
            gap_bloco = (
                (
                    ctx.baselines_custom[ctx.linha_idx + 1] - base_atual
                )
                if (
                    eh_bloco
                    and (ctx.linha_idx + 1 < len(ctx.baselines_custom))
                )
                else ctx.line_height_px
            )
            ref_origin_y = (
                base_atual + 0.54 * gap_bloco if eh_bloco else base_atual
            )
        else:
            idx_base = min(ctx.linha_idx, len(ctx.baselines_custom) - 1)
            base_atual = ctx.baselines_custom[idx_base]
            if eh_bloco:
                gap_bloco = (
                    ctx.baselines_custom[idx_base + 1] - base_atual
                    if idx_base + 1 < len(ctx.baselines_custom)
                    else ctx.line_height_px
                )
                ref_origin_y = base_atual + 0.54 * gap_bloco
            else:
                ref_origin_y = base_atual
    else:
        ref_origin_y = (
            ctx.baseline_y + 0.54 * ctx.line_height_px
            if eh_bloco
            else ctx.baseline_y
        )

    pagina_atual = ctx.paginas[-1]
    if ctx.box_mode:
        (
            linha_meta,
            wave_amp,
            wave_phase,
            wave_freq,
            line_min_y,
            line_max_y,
            _,
            line_slope,
        ) = _preparar_linha_com_estilos(ctx, linha, eh_bloco, ctx.escala)
        has_content = any(
            not ctx._item_is_blank_space(token)
            for token, _, _, _ in linha_meta
        )
        if (
            has_content
            and ctx.baselines_custom is None
            and ctx.baseline_y <= ctx.start_baseline_y + 1e-3
            and (ref_origin_y + line_min_y) < ctx.margin_top_px
        ):
            new_ref_origin_y = max(ref_origin_y, ctx.margin_top_px - line_min_y)
            ctx.baseline_y += new_ref_origin_y - ref_origin_y
            ref_origin_y = new_ref_origin_y
        decos = _compor_linha_preparada(
            ctx,
            pagina_atual,
            linha_meta,
            wave_amp,
            wave_phase,
            wave_freq,
            ref_origin_y,
            ctx.escala,
            eh_bloco=eh_bloco,
            line_slope=line_slope,
        )
        _registrar_extents_linha(
            ctx,
            linha_meta,
            ref_origin_y,
            line_max_y,
            is_non_empty=has_content,
            wave_amp_ext=wave_amp,
            wave_phase_ext=wave_phase,
            wave_freq_ext=wave_freq,
            line_slope_ext=line_slope,
            deco_extents=decos,
        )
    else:
        _desenhar_linha_com_estilos(
            ctx, pagina_atual, linha, eh_bloco, ref_origin_y, ctx.escala
        )

    if ctx.baselines_custom is not None:
        ctx.linha_idx += 2 if eh_bloco else 1
    else:
        ctx.baseline_y += (
            2.0 * ctx.line_height_px if eh_bloco else ctx.line_height_px
        )
    return True


def _calc_ref_y_l3(
    ctx: RenderPageContext,
    linha_idx: int,
    baseline_y: float,
    eh_bloco: bool,
    min_y: float,
) -> tuple[float, float, bool]:
    if ctx.baselines_custom is not None:
        at_top = linha_idx <= ctx.start_linha_idx
        if ctx.box_mode:
            cur_base = (
                _baseline_em_idx(ctx, linha_idx)
                if ctx.baselines_custom
                else ctx.start_baseline_y
            )
            gap = (
                ctx.baselines_custom[linha_idx + 1] - cur_base
                if linha_idx + 1 < len(ctx.baselines_custom)
                else ctx.line_height_px
            )
        else:
            idx_base = min(linha_idx, len(ctx.baselines_custom) - 1)
            cur_base = (
                ctx.baselines_custom[idx_base]
                if ctx.baselines_custom
                else ctx.start_baseline_y
            )
            gap = (
                ctx.baselines_custom[idx_base + 1] - cur_base
                if idx_base + 1 < len(ctx.baselines_custom)
                else ctx.line_height_px
            )
        default_ref = (
            cur_base + 0.54 * gap if eh_bloco else cur_base
        )
    else:
        at_top = baseline_y <= ctx.start_baseline_y + 1e-3
        cur_base = baseline_y
        default_ref = (
            baseline_y + 0.54 * ctx.line_height_px
            if eh_bloco
            else baseline_y
        )
    top_limit = (
        ctx.margin_top_px
        if (ctx.box_mode and at_top)
        else (cur_base - 0.72 * ctx.line_height_px)
    )
    return max(default_ref, top_limit - min_y), cur_base, at_top


def _compor_bloco_latex_nivel3(
    ctx: RenderPageContext, linha: list[RenderItem], eh_bloco: bool
) -> bool:
    (
        linha_meta,
        wave_amp,
        wave_phase,
        wave_freq,
        line_min_y,
        line_max_y,
        _,
        line_slope,
    ) = _preparar_linha_com_estilos(ctx, linha, eh_bloco, ctx.escala)
    ref_origin_y, _, at_top = _calc_ref_y_l3(
        ctx, ctx.linha_idx, ctx.baseline_y, eh_bloco, line_min_y
    )
    block_bottom_y = ref_origin_y + line_max_y
    page_bottom = (
        ctx.can_h - ctx.margin_bottom_px + ctx.line_height_px * 0.15
    )
    if not ctx.box_mode and not at_top and block_bottom_y > page_bottom:
        if not _iniciar_nova_pagina(ctx):
            return False
        ref_origin_y, _, _ = _calc_ref_y_l3(
            ctx, ctx.linha_idx, ctx.baseline_y, eh_bloco, line_min_y
        )
        block_bottom_y = ref_origin_y + line_max_y

    decos = _compor_linha_preparada(
        ctx,
        ctx.paginas[-1],
        linha_meta,
        wave_amp,
        wave_phase,
        wave_freq,
        ref_origin_y,
        ctx.escala,
        eh_bloco=eh_bloco,
        line_slope=line_slope,
    )
    if ctx.box_mode:
        has_content = any(
            not ctx._item_is_blank_space(token)
            for token, _, _, _ in linha_meta
        )
        _registrar_extents_linha(
            ctx,
            linha_meta,
            ref_origin_y,
            line_max_y,
            is_non_empty=has_content,
            wave_amp_ext=wave_amp,
            wave_phase_ext=wave_phase,
            wave_freq_ext=wave_freq,
            line_slope_ext=line_slope,
            deco_extents=decos,
        )

    pad_after = max(6.0 * ctx.dpi_scale, ctx.line_height_px * 0.25)
    target_next_y = block_bottom_y + pad_after
    min_step = 2 if eh_bloco else 1
    if ctx.baselines_custom is not None:
        ctx.linha_idx += min_step
        while (
            ctx.box_mode or ctx.linha_idx < len(ctx.baselines_custom)
        ) and _baseline_em_idx(ctx, ctx.linha_idx) - 0.72 * ctx.line_height_px < target_next_y:
            ctx.linha_idx += 1
    else:
        ctx.baseline_y += min_step * ctx.line_height_px
        while ctx.baseline_y - 0.72 * ctx.line_height_px < target_next_y:
            ctx.baseline_y += ctx.line_height_px
    return True


def compose_render_lines(
    ctx: RenderPageContext, linhas_render: list[tuple[str, Any]]
) -> None:
    ctx.paginas = [_nova_pagina(ctx)]
    ctx.recursos["paginas"] = ctx.paginas
    ctx.margem_drift = (
        ctx.rng.uniform(-8.0, 10.0) * ctx.dpi_scale
        if (ctx.ritmo_humano and not ctx.box_mode)
        else 0.0
    )
    if hasattr(ctx.item_ctx, "ar1_dy"):
        ctx.item_ctx.ar1_dy = 0.0
    for tipo_linha, conteudo_linha in linhas_render:
        if tipo_linha == "image":
            if not _compor_bloco_imagem(ctx, conteudo_linha):
                break
            continue
        eh_bloco = tipo_linha == "equation"
        linha = conteudo_linha
        if not ctx._contem_latex_nivel3(linha):
            if not _compor_linha_normal(ctx, linha, eh_bloco):
                break
        elif not _compor_bloco_latex_nivel3(ctx, linha, eh_bloco):
            break
    if ctx.info_out is not None:
        ctx.info_out.setdefault("truncated", False)
