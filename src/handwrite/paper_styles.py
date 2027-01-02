"""Biblioteca de papeis procedurais (300-600 DPI) e pos-composicao de dobras fisicas."""

from __future__ import annotations

import hashlib
import math
import random
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

VALID_PAPER_STYLES: tuple[str, ...] = (
    "ruled",
    "blank",
    "grid_5mm",
    "dot_grid_5mm",
    "millimeter",
    "binder_holes",
    "parchment_aged",
    "kraft_vintage",
)

VALID_FOLD_MODES: tuple[str, ...] = (
    "none",
    "single_fold",
    "trifold",
)

_TEXTURED_PAPER_STYLES: frozenset[str] = frozenset({"parchment_aged", "kraft_vintage"})
_MM_PER_INCH = 25.4
_OPENCV_MAX_DIM = 32767


def normalizar_paper_style(valor: Any, *, pauta: bool = True) -> str:
    """Valida e normaliza o estilo de papel procedural."""
    if isinstance(valor, str):
        norm = valor.strip().lower()
        if norm in VALID_PAPER_STYLES:
            return norm
    return "ruled" if bool(pauta) else "blank"


def normalizar_fold_mode(valor: Any) -> str:
    """Valida e normaliza o modo de dobra fisica."""
    if not isinstance(valor, str):
        return "none"
    norm = valor.strip().lower()
    if norm in VALID_FOLD_MODES:
        return norm
    return "none"


def _derivar_rng_papel(
    seed: int | None,
    style: str,
    page_index: int,
) -> np.random.Generator:
    """Deriva numpy Generator deterministico por (seed, style, page_index)."""
    import numpy as np

    base_seed = 202703 if seed is None else int(seed)
    h = hashlib.blake2b(digest_size=8)
    h.update(str(base_seed).encode("utf-8"))
    h.update(b"|paper_style|")
    h.update(style.encode("utf-8"))
    h.update(b"|")
    h.update(int(page_index).to_bytes(8, "big", signed=True))
    return np.random.default_rng(int.from_bytes(h.digest(), "big"))


def _resolver_py_rng(rng: Any) -> random.Random:
    """Converte rng (Random, Generator, int ou None) em random.Random deterministico."""
    if isinstance(rng, random.Random):
        return rng
    if isinstance(rng, int) and not isinstance(rng, bool):
        return random.Random(int(rng))
    if hasattr(rng, "integers"):
        return random.Random(int(rng.integers(0, 2**63)))
    return random.Random()


def _grade_posicoes(
    anchor: float,
    step: float,
    lo: int,
    hi: int,
) -> list[int]:
    """Gera posicoes inteiras alinhadas a anchor com passo exato em [lo, hi]."""
    if step <= 0.0 or hi < lo:
        return []
    k_min = int(math.ceil((float(lo) - anchor) / step))
    k_max = int(math.floor((float(hi) - anchor) / step))
    out: list[int] = []
    for k in range(k_min, k_max + 1):
        pos = int(round(anchor + k * step))
        if lo <= pos <= hi:
            out.append(pos)
    return out


def _desenhar_linhas_h(
    canvas: np.ndarray,
    ys: list[int],
    x0: int,
    x1: int,
    color: tuple[int, int, int],
    thickness: int,
) -> None:
    """Desenha linhas horizontais vetorizadas por slice."""
    h, w = int(canvas.shape[0]), int(canvas.shape[1])
    xa = max(0, min(w, int(x0)))
    xb = max(0, min(w, int(x1)))
    if xa >= xb:
        return
    half_lo = thickness // 2
    half_hi = thickness - half_lo
    for y in ys:
        ya = max(0, y - half_lo)
        yb = min(h, y + half_hi)
        if ya < yb:
            canvas[ya:yb, xa:xb] = color


def _desenhar_linhas_v(
    canvas: np.ndarray,
    xs: list[int],
    y0: int,
    y1: int,
    color: tuple[int, int, int],
    thickness: int,
) -> None:
    """Desenha linhas verticais vetorizadas por slice."""
    h, w = int(canvas.shape[0]), int(canvas.shape[1])
    ya = max(0, min(h, int(y0)))
    yb = max(0, min(h, int(y1)))
    if ya >= yb:
        return
    half_lo = thickness // 2
    half_hi = thickness - half_lo
    for x in xs:
        xa = max(0, x - half_lo)
        xb = min(w, x + half_hi)
        if xa < xb:
            canvas[ya:yb, xa:xb] = color


def _resize_gray_ou_rgb(
    arr: np.ndarray,
    target_w: int,
    target_h: int,
    *,
    cubic: bool = False,
) -> np.ndarray:
    """Redimensiona array uint8/float32 com OpenCV (ou fallback PIL se oversize)."""
    import cv2
    import numpy as np

    h, w = int(arr.shape[0]), int(arr.shape[1])
    if (w, h) == (target_w, target_h):
        return arr
    oversize = (
        w >= _OPENCV_MAX_DIM
        or h >= _OPENCV_MAX_DIM
        or target_w >= _OPENCV_MAX_DIM
        or target_h >= _OPENCV_MAX_DIM
    )
    if not oversize:
        interp = cv2.INTER_CUBIC if cubic else cv2.INTER_LINEAR
        return cv2.resize(arr, (target_w, target_h), interpolation=interp)

    from PIL import Image

    is_rgb = arr.ndim == 3 and arr.shape[2] == 3
    mode = "RGB" if is_rgb else "L"
    pil_src = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode=mode)
    try:
        resamp = Image.Resampling.BICUBIC if cubic else Image.Resampling.BILINEAR
        pil_dst = pil_src.resize((target_w, target_h), resample=resamp)
        try:
            return np.array(pil_dst, dtype=arr.dtype, copy=True)
        finally:
            pil_dst.close()
    finally:
        pil_src.close()


def _aplicar_grao_simd(
    canvas_rgb: np.ndarray,
    np_rng: np.random.Generator,
    std: float,
    *,
    oversize: bool,
) -> np.ndarray:
    """Aplica grao procedural fino em meia resolucao usando SIMD uint8."""
    import cv2
    import numpy as np

    h, w = int(canvas_rgb.shape[0]), int(canvas_rgb.shape[1])
    gh = max(8, h // 2)
    gw = max(8, w // 2)
    noise_lo = np.clip(
        np.rint(128.0 + np_rng.standard_normal(size=(gh, gw), dtype=np.float32) * np.float32(std)),
        0,
        255,
    ).astype(np.uint8)
    noise_u8 = _resize_gray_ou_rgb(noise_lo, w, h, cubic=False)
    if oversize:
        delta = noise_u8.astype(np.int16) - np.int16(128)
        return np.clip(canvas_rgb.astype(np.int16) + delta[:, :, None], 0, 255).astype(
            np.uint8
        )
    pos = cv2.subtract(noise_u8, 128)
    neg = cv2.subtract(128, noise_u8)
    cv2.add(canvas_rgb, cv2.cvtColor(pos, cv2.COLOR_GRAY2RGB), dst=canvas_rgb)
    cv2.subtract(canvas_rgb, cv2.cvtColor(neg, cv2.COLOR_GRAY2RGB), dst=canvas_rgb)
    return canvas_rgb


def _gerar_ruled(
    w: int,
    h: int,
    base_y: float,
    lh: float,
    margin_left: float,
    margin_bottom: float,
    dpi_scale: float,
) -> np.ndarray:
    import numpy as np

    canvas = np.full((h, w, 3), (253, 253, 251), dtype=np.uint8)
    line_w = max(1, int(round(2.0 * dpi_scale)))
    x_start = max(4, min(w - 1, int(round(margin_left * 0.4))))
    x_end = max(x_start + 1, w - x_start)
    margin_x = max(4, min(w - 1, int(round(margin_left - 20.0 * dpi_scale))))

    ys: list[int] = []
    y = base_y
    limit = float(h) - margin_bottom
    while y <= limit:
        yi = int(round(y))
        if 0 <= yi < h:
            ys.append(yi)
        y += lh
    _desenhar_linhas_h(canvas, ys, x_start, x_end, (203, 217, 230), line_w)
    _desenhar_linhas_v(canvas, [margin_x], 0, h, (232, 180, 184), line_w)
    return canvas


def _gerar_grid_5mm(
    w: int,
    h: int,
    px_per_mm: float,
    dpi_scale: float,
    base_y: float,
    margin_left: float,
) -> np.ndarray:
    import numpy as np

    canvas = np.full((h, w, 3), (252, 252, 250), dtype=np.uint8)
    step = 5.0 * px_per_mm
    pad_x = min(max(4, int(round(8.0 * px_per_mm))), max(0, w // 4))
    pad_y = min(max(4, int(round(8.0 * px_per_mm))), max(0, h // 4))
    x0, x1 = pad_x, max(pad_x + 1, w - pad_x - 1)
    y0, y1 = pad_y, max(pad_y + 1, h - pad_y - 1)

    xs = _grade_posicoes(margin_left, step, x0, x1)
    ys = _grade_posicoes(base_y, step, y0, y1)
    line_w = max(1, int(round(1.2 * dpi_scale)))
    frame_w = max(1, int(round(1.8 * dpi_scale)))

    _desenhar_linhas_h(canvas, ys, x0, x1 + 1, (204, 216, 228), line_w)
    _desenhar_linhas_v(canvas, xs, y0, y1 + 1, (204, 216, 228), line_w)
    # Borda externa discreta delimitando a malha.
    _desenhar_linhas_h(canvas, [y0, y1], x0, x1 + 1, (188, 204, 220), frame_w)
    _desenhar_linhas_v(canvas, [x0, x1], y0, y1 + 1, (188, 204, 220), frame_w)
    return canvas


def _gerar_dot_grid_5mm(
    w: int,
    h: int,
    px_per_mm: float,
    dpi_scale: float,
    base_y: float,
    margin_left: float,
) -> np.ndarray:
    import numpy as np

    bg = np.array((252, 251, 247), dtype=np.uint8)
    dot_col = np.array((172, 182, 194), dtype=np.float32)
    bg_f = bg.astype(np.float32)
    canvas = np.empty((h, w, 3), dtype=np.uint8)
    canvas[:, :] = bg

    step = 5.0 * px_per_mm
    pad_x = min(max(4, int(round(8.0 * px_per_mm))), max(0, w // 4))
    pad_y = min(max(4, int(round(8.0 * px_per_mm))), max(0, h // 4))
    x0, x1 = pad_x, max(pad_x + 1, w - pad_x - 1)
    y0, y1 = pad_y, max(pad_y + 1, h - pad_y - 1)

    xs = _grade_posicoes(margin_left, step, x0, x1)
    ys = _grade_posicoes(base_y, step, y0, y1)
    if not xs or not ys:
        return canvas

    r = max(1.0, round(2.0 * dpi_scale))
    rad_i = int(math.ceil(r + 0.5))
    yy, xx = np.ogrid[-rad_i : rad_i + 1, -rad_i : rad_i + 1]
    dist = np.hypot(xx.astype(np.float32), yy.astype(np.float32))
    cov = np.clip(r + 0.5 - dist, 0.0, 1.0)
    dot_patch = np.clip(
        np.rint(bg_f[None, None, :] * (1.0 - cov[:, :, None]) + dot_col[None, None, :] * cov[:, :, None]),
        0,
        255,
    ).astype(np.uint8)
    patch_sz = 2 * rad_i + 1

    # Copia o mesmo disco AA em todas as coordenadas da matriz.
    for cy in ys:
        py0 = max(0, cy - rad_i)
        py1 = min(h, cy + rad_i + 1)
        sy0 = py0 - (cy - rad_i)
        sy1 = sy0 + (py1 - py0)
        for cx in xs:
            px0 = max(0, cx - rad_i)
            px1 = min(w, cx + rad_i + 1)
            sx0 = px0 - (cx - rad_i)
            sx1 = sx0 + (px1 - px0)
            if sy0 == 0 and sy1 == patch_sz and sx0 == 0 and sx1 == patch_sz:
                canvas[py0:py1, px0:px1] = dot_patch
            else:
                canvas[py0:py1, px0:px1] = dot_patch[sy0:sy1, sx0:sx1]
    return canvas


def _gerar_millimeter(
    w: int,
    h: int,
    px_per_mm: float,
    dpi_scale: float,
    base_y: float,
    margin_left: float,
) -> np.ndarray:
    import numpy as np

    canvas = np.full((h, w, 3), (251, 252, 248), dtype=np.uint8)
    mm_step = max(1.0, px_per_mm)
    pad_x = min(max(4, int(round(10.0 * px_per_mm))), max(0, w // 4))
    pad_y = min(max(4, int(round(10.0 * px_per_mm))), max(0, h // 4))
    x0, x1 = pad_x, max(pad_x + 1, w - pad_x - 1)
    y0, y1 = pad_y, max(pad_y + 1, h - pad_y - 1)

    def _split_tiers(anchor: float, lo: int, hi: int) -> tuple[list[int], list[int], list[int]]:
        t1: list[int] = []
        t5: list[int] = []
        t10: list[int] = []
        k_min = int(math.ceil((float(lo) - anchor) / mm_step))
        k_max = int(math.floor((float(hi) - anchor) / mm_step))
        for k in range(k_min, k_max + 1):
            pos = int(round(anchor + k * mm_step))
            if not (lo <= pos <= hi):
                continue
            if k % 10 == 0:
                t10.append(pos)
            elif k % 5 == 0:
                t5.append(pos)
            else:
                t1.append(pos)
        return t1, t5, t10

    x1s, x5s, x10s = _split_tiers(margin_left, x0, x1)
    y1s, y5s, y10s = _split_tiers(base_y, y0, y1)

    th_1 = 1
    th_5 = max(1, int(round(1.5 * dpi_scale)))
    th_10 = max(2, int(round(2.4 * dpi_scale)))

    # Camadas em ordem crescente para que 10 mm fique sempre nitido sobre 5 mm e 1 mm.
    _desenhar_linhas_h(canvas, y1s, x0, x1 + 1, (226, 238, 228), th_1)
    _desenhar_linhas_v(canvas, x1s, y0, y1 + 1, (226, 238, 228), th_1)
    _desenhar_linhas_h(canvas, y5s, x0, x1 + 1, (196, 222, 200), th_5)
    _desenhar_linhas_v(canvas, x5s, y0, y1 + 1, (196, 222, 200), th_5)
    _desenhar_linhas_h(canvas, y10s, x0, x1 + 1, (164, 202, 172), th_10)
    _desenhar_linhas_v(canvas, x10s, y0, y1 + 1, (164, 202, 172), th_10)
    return canvas


def _gerar_binder_holes(
    w: int,
    h: int,
    px_per_mm: float,
    dpi_scale: float,
    base_y: float,
    lh: float,
    margin_left: float,
    margin_bottom: float,
) -> np.ndarray:
    import numpy as np

    canvas = np.full((h, w, 3), (253, 253, 251), dtype=np.uint8)
    line_w = max(1, int(round(2.0 * dpi_scale)))

    x_start = min(
        max(6, w - 12),
        max(int(round(18.0 * px_per_mm)), int(round(margin_left * 0.62))),
    )
    x_end = max(x_start + 1, w - max(10, int(round(10.0 * px_per_mm))))
    margin_x = max(x_start + 4, min(w - 1, int(round(margin_left - 18.0 * dpi_scale))))

    ys: list[int] = []
    y = base_y
    limit = float(h) - margin_bottom
    while y <= limit:
        yi = int(round(y))
        if 0 <= yi < h:
            ys.append(yi)
        y += lh
    _desenhar_linhas_h(canvas, ys, x_start, x_end, (203, 217, 230), line_w)
    _desenhar_linhas_v(canvas, [margin_x], 0, h, (232, 180, 184), line_w)

    # 4 perfuracoes circulares realistas na borda esquerda com sombra interna de recorte.
    cx = min(int(round(11.5 * px_per_mm)), max(6, int(round(margin_left * 0.44))))
    r = float(max(4, min(int(round(3.3 * px_per_mm)), max(4, cx - 2))))
    patch_r = int(math.ceil(r + 4.0 * dpi_scale)) + 2

    yy, xx = np.ogrid[-patch_r : patch_r + 1, -patch_r : patch_r + 1]
    xf = xx.astype(np.float32)
    yf = yy.astype(np.float32)
    dist = np.hypot(xf, yf)

    # Distancia deslocada para formar sombra interna em crescente (luz vinda do canto sup.-esq.).
    sh_off = max(1.5, r * 0.16)
    dist_sh = np.hypot(xf - sh_off, yf - sh_off)

    hole_fill = np.array((226, 228, 232), dtype=np.float32)
    shadow_col = np.array((142, 146, 152), dtype=np.float32)
    bevel_col = np.array((214, 216, 218), dtype=np.float32)

    inside_cov = np.clip(r + 0.5 - dist, 0.0, 1.0)
    crescent = np.clip((dist_sh - (r - sh_off * 0.75)) / max(1.2, sh_off * 1.15), 0.0, 1.0)
    rim_shadow = np.clip((dist - (r - max(1.2, 2.2 * dpi_scale))) / max(1.0, 2.2 * dpi_scale), 0.0, 1.0)
    shadow_w = np.clip(np.maximum(crescent * 0.90, rim_shadow * 0.42), 0.0, 1.0)
    inner_rgb = (
        hole_fill[None, None, :] * (1.0 - shadow_w[:, :, None])
        + shadow_col[None, None, :] * shadow_w[:, :, None]
    )

    bevel_ring = np.clip(1.0 - np.abs(dist - (r + 1.0)) / max(0.9, 1.4 * dpi_scale), 0.0, 1.0) * (
        1.0 - inside_cov
    )

    for frac in (0.14, 0.38, 0.62, 0.86):
        cy = int(round(h * frac))
        py0 = max(0, cy - patch_r)
        py1 = min(h, cy + patch_r + 1)
        px0 = max(0, cx - patch_r)
        px1 = min(w, cx + patch_r + 1)
        sy0 = py0 - (cy - patch_r)
        sy1 = sy0 + (py1 - py0)
        sx0 = px0 - (cx - patch_r)
        sx1 = sx0 + (px1 - px0)

        bg_p = canvas[py0:py1, px0:px1].astype(np.float32)
        bv = bevel_ring[sy0:sy1, sx0:sx1, None] * 0.55
        ic = inside_cov[sy0:sy1, sx0:sx1, None]
        ir = inner_rgb[sy0:sy1, sx0:sx1]

        out_p = bg_p * (1.0 - bv) + bevel_col[None, None, :] * bv
        out_p = out_p * (1.0 - ic) + ir * ic
        canvas[py0:py1, px0:px1] = np.clip(np.rint(out_p), 0, 255).astype(np.uint8)
    return canvas


def _gerar_parchment_aged(
    w: int,
    h: int,
    np_rng: np.random.Generator,
) -> np.ndarray:
    import numpy as np

    lo_w = max(32, w // 4)
    lo_h = max(32, h // 4)
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM

    # Duas oitavas de ruido de baixa e media frequencia.
    oct1 = np_rng.standard_normal(size=(max(6, lo_h // 24), max(6, lo_w // 18)), dtype=np.float32)
    oct2 = np_rng.standard_normal(size=(max(12, lo_h // 8), max(12, lo_w // 6)), dtype=np.float32)
    n1 = _resize_gray_ou_rgb(
        np.clip(oct1 * 32.0 + 128.0, 0, 255).astype(np.uint8), lo_w, lo_h, cubic=True
    ).astype(np.float32) - 128.0
    n2 = _resize_gray_ou_rgb(
        np.clip(oct2 * 24.0 + 128.0, 0, 255).astype(np.uint8), lo_w, lo_h, cubic=False
    ).astype(np.float32) - 128.0
    mottle = np.clip((n1 * 0.48 + n2 * 0.28) / 32.0, -1.0, 1.0)

    # Manchas organicas sutis de envelhecimento / cha.
    yy = np.linspace(0.0, 1.0, lo_h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, lo_w, dtype=np.float32)[None, :]
    blotches = np.zeros((lo_h, lo_w), dtype=np.float32)
    n_blotches = int(np_rng.integers(4, 7))
    for _ in range(n_blotches):
        bx = float(np_rng.uniform(0.08, 0.92))
        by = float(np_rng.uniform(0.08, 0.92))
        rx = float(np_rng.uniform(0.10, 0.28))
        ry = float(np_rng.uniform(0.08, 0.24))
        strength = float(np_rng.uniform(0.18, 0.42))
        d2 = ((xx - bx) / rx) ** 2 + ((yy - by) / ry) ** 2
        blotches += strength * np.exp(-d2 * 1.45).astype(np.float32)
    blotches = np.clip(blotches, 0.0, 0.65)

    # Escurecimento gradual sepia nas bordas (vinheta organica).
    dx_e = np.abs(xx - 0.5) * 2.0
    dy_e = np.abs(yy - 0.5) * 2.0
    edge_cheb = np.maximum(dx_e, dy_e)
    edge_rad = np.hypot(dx_e * 0.85, dy_e * 0.85)
    edge_mix = np.clip(0.55 * edge_cheb + 0.45 * edge_rad + 0.08 * mottle, 0.0, 1.35)
    edge_dark = np.clip((edge_mix - 0.36) / 0.72, 0.0, 1.0) ** 1.55

    base_r = np.float32(241.0) + mottle * np.float32(9.0) - blotches * np.float32(16.0) - edge_dark * np.float32(36.0)
    base_g = np.float32(229.0) + mottle * np.float32(10.0) - blotches * np.float32(20.0) - edge_dark * np.float32(46.0)
    base_b = np.float32(199.0) + mottle * np.float32(12.0) - blotches * np.float32(26.0) - edge_dark * np.float32(56.0)

    lo_rgb = np.empty((lo_h, lo_w, 3), dtype=np.uint8)
    lo_rgb[:, :, 0] = np.clip(np.rint(base_r), 0, 255).astype(np.uint8)
    lo_rgb[:, :, 1] = np.clip(np.rint(base_g), 0, 255).astype(np.uint8)
    lo_rgb[:, :, 2] = np.clip(np.rint(base_b), 0, 255).astype(np.uint8)

    canvas = _resize_gray_ou_rgb(lo_rgb, w, h, cubic=False)
    return _aplicar_grao_simd(canvas, np_rng, std=3.2, oversize=oversize)


def _gerar_kraft_vintage(
    w: int,
    h: int,
    dpi_scale: float,
    np_rng: np.random.Generator,
) -> np.ndarray:
    import cv2
    import numpy as np

    lo_w = max(32, w // 4)
    lo_h = max(32, h // 4)
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM

    # Manchas de densidade da polpa de celulose.
    pulp_lo = np_rng.standard_normal(size=(max(8, lo_h // 10), max(8, lo_w // 8)), dtype=np.float32)
    pulp = _resize_gray_ou_rgb(
        np.clip(pulp_lo * 28.0 + 128.0, 0, 255).astype(np.uint8), lo_w, lo_h, cubic=True
    ).astype(np.float32) - 128.0
    pulp_norm = np.clip(pulp / 32.0, -1.0, 1.0)

    # Estrias direcionais sutis (sentido longitudinal da bobina).
    streak_lo = np_rng.standard_normal(size=(max(6, lo_h // 18), max(16, lo_w // 2)), dtype=np.float32)
    streak = _resize_gray_ou_rgb(
        np.clip(streak_lo * 22.0 + 128.0, 0, 255).astype(np.uint8), lo_w, lo_h, cubic=False
    ).astype(np.float32) - 128.0
    streak_norm = np.clip(streak / 42.0, -1.0, 1.0)

    yy = np.linspace(-1.0, 1.0, lo_h, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, lo_w, dtype=np.float32)[None, :]
    vign = np.clip(0.5 * (xx * xx + yy * yy), 0.0, 1.0)

    base_r = np.float32(206.0) + pulp_norm * np.float32(8.0) + streak_norm * np.float32(5.0) - vign * np.float32(9.0)
    base_g = np.float32(178.0) + pulp_norm * np.float32(7.5) + streak_norm * np.float32(4.5) - vign * np.float32(8.0)
    base_b = np.float32(138.0) + pulp_norm * np.float32(6.5) + streak_norm * np.float32(3.5) - vign * np.float32(7.0)

    lo_rgb = np.empty((lo_h, lo_w, 3), dtype=np.uint8)
    lo_rgb[:, :, 0] = np.clip(np.rint(base_r), 0, 255).astype(np.uint8)
    lo_rgb[:, :, 1] = np.clip(np.rint(base_g), 0, 255).astype(np.uint8)
    lo_rgb[:, :, 2] = np.clip(np.rint(base_b), 0, 255).astype(np.uint8)

    # Desenha micro-fibras direcionais e pequenos pontos de celulose em meia resolucao.
    mid_w = max(32, w // 2)
    mid_h = max(32, h // 2)
    mid_rgb = _resize_gray_ou_rgb(lo_rgb, mid_w, mid_h, cubic=False)

    if mid_w < _OPENCV_MAX_DIM and mid_h < _OPENCV_MAX_DIM:
        fiber_layer = mid_rgb.copy()
        n_fibers = 220
        dark_col = (152, 122, 86)
        light_col = (226, 206, 170)
        xs_f = np_rng.integers(0, mid_w, size=n_fibers)
        ys_f = np_rng.integers(0, mid_h, size=n_fibers)
        lens_f = np_rng.uniform(3.0 * dpi_scale, 14.0 * dpi_scale, size=n_fibers)
        # Predominantemente verticais com leve inclinacao organica.
        angs_f = np_rng.normal(math.pi * 0.5, 0.34, size=n_fibers)
        is_light = np_rng.random(size=n_fibers) < 0.38
        for i in range(n_fibers):
            x0 = int(xs_f[i])
            y0 = int(ys_f[i])
            dx = int(round(math.cos(float(angs_f[i])) * float(lens_f[i])))
            dy = int(round(math.sin(float(angs_f[i])) * float(lens_f[i])))
            col = light_col if bool(is_light[i]) else dark_col
            cv2.line(fiber_layer, (x0, y0), (x0 + dx, y0 + dy), col, 1, lineType=cv2.LINE_AA)

        # Pontos esparsos de polpa natural escura.
        n_flecks = 140
        fx = np_rng.integers(0, mid_w, size=n_flecks)
        fy = np_rng.integers(0, mid_h, size=n_flecks)
        fiber_layer[fy, fx] = (132, 102, 70)
        cv2.addWeighted(fiber_layer, 0.30, mid_rgb, 0.70, 0.0, dst=mid_rgb)

    canvas = _resize_gray_ou_rgb(mid_rgb, w, h, cubic=False)
    return _aplicar_grao_simd(canvas, np_rng, std=4.2, oversize=oversize)


def gerar_papel_procedural(
    style: str,
    largura_px: int,
    altura_px: int,
    dpi: int = 300,
    *,
    seed: int | None = None,
    page_index: int = 0,
    pauta_mm: float = 7.0,
    margem_topo_mm: float = 25.0,
    margem_esq_mm: float = 25.0,
    margem_inf_mm: float = 22.0,
    first_baseline_y: float | None = None,
    line_height_px: float | None = None,
    rgba: bool = False,
) -> np.ndarray:
    """Gera folha procedural em uint8 (RGB ou RGBA) em alta nitidez."""
    import numpy as np

    w = max(1, int(largura_px))
    h = max(1, int(altura_px))
    dpi_eff = max(36, int(dpi))
    px_per_mm = float(dpi_eff) / _MM_PER_INCH
    dpi_scale = float(dpi_eff) / 300.0

    resolved = normalizar_paper_style(style, pauta=True)
    lh = (
        float(line_height_px)
        if line_height_px is not None
        else max(8.0, float(pauta_mm) * px_per_mm)
    )
    margin_left = max(4.0, float(margem_esq_mm) * px_per_mm)
    margin_top = max(4.0, float(margem_topo_mm) * px_per_mm)
    margin_bottom = max(4.0, float(margem_inf_mm) * px_per_mm)
    base_y = (
        float(first_baseline_y)
        if first_baseline_y is not None
        else (margin_top + lh * 0.72)
    )

    if resolved == "blank":
        rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    elif resolved == "ruled":
        rgb = _gerar_ruled(w, h, base_y, lh, margin_left, margin_bottom, dpi_scale)
    elif resolved == "grid_5mm":
        rgb = _gerar_grid_5mm(w, h, px_per_mm, dpi_scale, base_y, margin_left)
    elif resolved == "dot_grid_5mm":
        rgb = _gerar_dot_grid_5mm(w, h, px_per_mm, dpi_scale, base_y, margin_left)
    elif resolved == "millimeter":
        rgb = _gerar_millimeter(w, h, px_per_mm, dpi_scale, base_y, margin_left)
    elif resolved == "binder_holes":
        rgb = _gerar_binder_holes(
            w, h, px_per_mm, dpi_scale, base_y, lh, margin_left, margin_bottom
        )
    elif resolved == "parchment_aged":
        np_rng = _derivar_rng_papel(seed, resolved, page_index)
        rgb = _gerar_parchment_aged(w, h, np_rng)
    else:  # kraft_vintage
        np_rng = _derivar_rng_papel(seed, resolved, page_index)
        rgb = _gerar_kraft_vintage(w, h, dpi_scale, np_rng)

    if not rgba:
        return rgb
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[:, :, :3] = rgb
    out[:, :, 3] = 255
    return out


def aplicar_dobras_papel(
    img_rgb: np.ndarray,
    fold_mode: str,
    rng: Any,
    *,
    dpi: int = 300,
) -> np.ndarray:
    """Aplica vincos fisicos horizontais (sombra, realce e micro-deslocamento) em papel e tinta."""
    import cv2
    import numpy as np

    mode = normalizar_fold_mode(fold_mode)
    if mode == "none":
        return img_rgb

    src = np.asarray(img_rgb, dtype=np.uint8)
    if src.ndim != 3 or src.shape[2] not in (3, 4):
        raise ValueError("img_rgb deve ter formato (altura, largura, 3 ou 4).")
    h, w = int(src.shape[0]), int(src.shape[1])
    if h < 16 or w < 16:
        return src.copy()

    out = src.copy()
    has_alpha = src.shape[2] == 4
    rgb = out[:, :, :3]

    py_rng = _resolver_py_rng(rng)
    dpi_scale = max(36.0, float(dpi)) / 300.0
    oversize = w >= _OPENCV_MAX_DIM or h >= _OPENCV_MAX_DIM

    if mode == "single_fold":
        fold_fracs = [0.50 + py_rng.uniform(-0.008, 0.008)]
    else:  # trifold
        fold_fracs = [
            (1.0 / 3.0) + py_rng.uniform(-0.007, 0.007),
            (2.0 / 3.0) + py_rng.uniform(-0.007, 0.007),
        ]

    # 1. Leve inclinacao de iluminacao por painel entre dobras.
    panel_mult = np.ones((h, 1), dtype=np.float32)
    y_norm_full = np.arange(h, dtype=np.float32)
    panel_deltas = [py_rng.uniform(-0.022, 0.022) for _ in range(len(fold_fracs) + 1)]
    sig_w = max(4.0, 12.0 * dpi_scale)
    prev_val = panel_deltas[0]
    panel_mult[:, 0] += prev_val
    for idx_f, frac in enumerate(fold_fracs):
        yc = float(frac) * float(h)
        step = 1.0 / (1.0 + np.exp(-np.clip((y_norm_full - yc) / sig_w, -20.0, 20.0)))
        diff = panel_deltas[idx_f + 1] - prev_val
        panel_mult[:, 0] += step.astype(np.float32) * np.float32(diff)
        prev_val = panel_deltas[idx_f + 1]
    if not oversize:
        pm_u8 = np.clip(np.rint(panel_mult * 240.0), 180, 255).astype(np.uint8)
        pm_col = np.repeat(pm_u8[:, :, None], 3, axis=2)
        pm_full = cv2.resize(pm_col, (w, h), interpolation=cv2.INTER_NEAREST)
        cv2.multiply(rgb, pm_full, dst=rgb, scale=1.0 / 240.0)
    else:
        rgb[:] = np.clip(
            np.rint(rgb.astype(np.float32) * panel_mult[:, :, None]), 0, 255
        ).astype(np.uint8)

    # 2. Para cada vinco: micro-deslocamento geometrico + perfil sombra/especular assimetrico.
    band_half = max(18, int(round(52.0 * dpi_scale)))
    x_idx = np.arange(w, dtype=np.float32)[None, :]
    x_u = x_idx / float(max(1, w - 1))

    for frac in fold_fracs:
        y_center = float(frac) * float(h)
        y_s0 = max(0, int(math.floor(y_center)) - band_half)
        y_s1 = min(h, int(math.ceil(y_center)) + band_half)
        sh = y_s1 - y_s0
        if sh < 4:
            continue

        tilt = py_rng.uniform(-0.003, 0.003) * float(h)
        amp1 = py_rng.uniform(1.0, 2.0) * dpi_scale
        amp2 = py_rng.uniform(0.4, 1.0) * dpi_scale
        ph1 = py_rng.uniform(0.0, math.tau)
        ph2 = py_rng.uniform(0.0, math.tau)
        y_line = (
            y_center
            + tilt * (x_u - 0.5)
            + amp1 * np.sin(math.tau * x_u + ph1)
            + amp2 * np.sin(2.5 * math.tau * x_u + ph2)
        ).astype(np.float32)

        y_local = np.arange(sh, dtype=np.float32)[:, None]
        y_abs = y_local + float(y_s0)
        dy = y_abs - y_line  # negativo acima da linha, positivo abaixo

        strip = rgb[y_s0:y_s1, :].copy()
        if not oversize:
            disp_x = np.float32(py_rng.uniform(0.9, 1.8) * dpi_scale * py_rng.choice((-1.0, 1.0)))
            disp_y = np.float32(py_rng.uniform(0.7, 1.5) * dpi_scale * py_rng.choice((-1.0, 1.0)))
            w_d = np.float32(max(4.0, 10.0 * dpi_scale))
            env_x = np.exp(-((dy / w_d) ** 2))
            env_y = np.tanh(dy / w_d) * np.exp(-((dy / (np.float32(2.5) * w_d)) ** 2))
            map_x = (x_idx + disp_x * env_x).astype(np.float32)
            map_y = (y_local + disp_y * env_y).astype(np.float32)
            strip = cv2.remap(
                strip,
                map_x,
                map_y,
                interpolation=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT_101,
            )

        # Modulacao organica ao longo do vinco.
        mod_x = (
            0.96
            + 0.12 * np.sin(math.tau * x_u * 1.5 + py_rng.uniform(0.0, math.tau))
            + 0.06 * np.sin(math.tau * x_u * 4.0 + py_rng.uniform(0.0, math.tau))
        ).astype(np.float32)
        mod_x = np.clip(mod_x, 0.85, 1.15)

        sigma_s = np.float32(max(6.0, 16.0 * dpi_scale))
        sigma_core = np.float32(max(1.8, 3.0 * dpi_scale))
        sigma_h = np.float32(max(3.5, 7.5 * dpi_scale))

        shadow_strength = np.float32(py_rng.uniform(0.14, 0.17))
        core_strength = np.float32(py_rng.uniform(0.09, 0.12))
        hilite_strength = np.float32(py_rng.uniform(0.06, 0.085))

        valley = np.exp(-0.5 * ((dy + sigma_s * 0.48) / sigma_s) ** 2) * (dy <= sigma_s * 0.25)
        core = np.exp(-0.5 * ((dy + 1.2 * dpi_scale) / sigma_core) ** 2)
        ridge = np.exp(-0.5 * ((dy - sigma_h * 0.55) / sigma_h) ** 2) * (dy >= -sigma_h * 0.20)

        illum = (
            np.float32(1.0)
            - (valley * shadow_strength + core * core_strength) * mod_x
            + (ridge * hilite_strength) * mod_x
        )
        # Leve brilho aditivo na crista do vinco para marcar tinta que cruza a dobra.
        sheen = (ridge * mod_x * np.float32(11.0))[:, :, None]
        strip_f = strip.astype(np.float32) * illum[:, :, None] + sheen
        rgb[y_s0:y_s1, :] = np.clip(np.rint(strip_f), 0, 255).astype(np.uint8)

    if has_alpha:
        out[:, :, 3] = src[:, :, 3]
    return out
