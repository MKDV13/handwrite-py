"""Arsenal de instrumentos de escrita (esferografica, grafite, tinteiro, gel e marcador)."""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

VALID_PEN_INSTRUMENTS: tuple[str, ...] = (
    "ballpoint",
    "pencil",
    "fountain",
    "gel",
    "marker",
)

_GEL_ALPHA_LUT_CACHE: np.ndarray | None = None


def normalizar_pen_instrument(valor: Any) -> str:
    """Valida e normaliza o identificador do instrumento de escrita."""
    if not isinstance(valor, str):
        return "ballpoint"
    norm = valor.strip().lower()
    if norm in VALID_PEN_INSTRUMENTS:
        return norm
    return "ballpoint"


def _resolver_np_rng(rng: Any) -> np.random.Generator:
    """Converte rng (Random, Generator, int ou None) em numpy Generator deterministico."""
    import numpy as np

    if isinstance(rng, np.random.Generator):
        return rng
    if isinstance(rng, random.Random):
        return np.random.default_rng(rng.randrange(0, 2**32))
    if isinstance(rng, int) and not isinstance(rng, bool):
        return np.random.default_rng(int(rng) & 0xFFFFFFFF)
    return np.random.default_rng()


def _encontrar_bbox_alfa(
    alpha_u8: np.ndarray,
    margin: int,
) -> tuple[int, int, int, int] | None:
    """Retorna (y0, y1, x0, x1) da regiao nao-zero expandida por margin, ou None."""
    import numpy as np

    h, w = int(alpha_u8.shape[0]), int(alpha_u8.shape[1])
    row_any = np.any(alpha_u8, axis=1)
    if not np.any(row_any):
        return None
    rows_nz = np.flatnonzero(row_any)
    ry0 = max(0, int(rows_nz[0]) - margin)
    ry1 = min(h, int(rows_nz[-1]) + margin + 1)
    col_any = np.any(alpha_u8[ry0:ry1], axis=0)
    cols_nz = np.flatnonzero(col_any)
    rx0 = max(0, int(cols_nz[0]) - margin)
    rx1 = min(w, int(cols_nz[-1]) + margin + 1)
    return ry0, ry1, rx0, rx1


def _obter_gel_alpha_lut() -> np.ndarray:
    """Retorna LUT read-only uint8 para densidade cheia e uniforme da caneta gel."""
    global _GEL_ALPHA_LUT_CACHE
    if _GEL_ALPHA_LUT_CACHE is None:
        import numpy as np

        vals = [
            0
            if v == 0
            else min(255, int(round(((v / 255.0) ** 0.56) * 1.16 * 255.0)))
            for v in range(256)
        ]
        lut = np.array(vals, dtype=np.uint8)
        lut.flags.writeable = False
        _GEL_ALPHA_LUT_CACHE = lut
    return _GEL_ALPHA_LUT_CACHE


def _propagar_rgb_expansao(
    rgb_roi: np.ndarray,
    orig_alpha: np.ndarray,
    new_alpha: np.ndarray,
    prop_kernel: np.ndarray,
    *,
    oversize: bool = False,
) -> np.ndarray:
    """Propaga cor local dos tracos para pixels recem-expandidos sem halos pretos ou brancos."""
    import cv2

    orig_zero = orig_alpha == 0
    rgb_clean = rgb_roi.copy()
    rgb_clean[orig_zero] = 0
    if oversize:
        rgb_clean[new_alpha == 0] = 0
        return rgb_clean

    rgb_dil = cv2.dilate(rgb_clean, prop_kernel)
    # Preserva RGB exato onde ja havia tinta; usa RGB dilatado apenas na expansao nova.
    expanded_only = (new_alpha > 0) & orig_zero
    rgb_clean[expanded_only] = rgb_dil[expanded_only]
    return rgb_clean


def _construir_kernel_pena_tinteiro(dpi_scale: float) -> tuple[np.ndarray, int]:
    """Cria kernel eliptico caligrafico rotacionado a ~40 graus (borda na direcao /)."""
    import numpy as np

    nib_len = max(3, int(round(5.4 * dpi_scale)) | 1)
    nib_k = nib_len + 2
    if nib_k % 2 == 0:
        nib_k += 1
    center = nib_k // 2
    theta = math.radians(-40.0)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    semi_major = max(1.5, nib_len * 0.52)
    semi_minor = max(0.65, 0.72 * dpi_scale)

    yy, xx = np.ogrid[0:nib_k, 0:nib_k]
    dx = (xx - center).astype(np.float32)
    dy = (yy - center).astype(np.float32)
    u = dx * cos_t + dy * sin_t
    v = -dx * sin_t + dy * cos_t
    mask = ((u / semi_major) ** 2 + (v / semi_minor) ** 2) <= 1.0
    kernel = mask.astype(np.uint8)
    kernel[center, center] = 1
    return kernel, nib_k


def _aplicar_pencil(
    rgb_roi: np.ndarray,
    a_roi: np.ndarray,
    np_rng: np.random.Generator,
    dpi_scale: float,
    *,
    oversize: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Aplica elevacao do ponto de preto (grafite) e textura granular de papel no alfa."""
    import cv2
    import numpy as np

    roi_h, roi_w = int(a_roi.shape[0]), int(a_roi.shape[1])
    nz_y, nz_x = np.nonzero(a_roi)
    if nz_y.size == 0:
        return np.zeros_like(rgb_roi), np.zeros_like(a_roi)

    rgb_nz = rgb_roi[nz_y, nz_x].astype(np.uint16)
    a_nz = a_roi[nz_y, nz_x]

    # 1. Elevacao esparsa do piso escuro para grafite (sem afetar tinta branca/clara).
    lum = (
        rgb_nz[:, 0] * np.uint16(77)
        + rgb_nz[:, 1] * np.uint16(150)
        + rgb_nz[:, 2] * np.uint16(29)
    ) >> np.uint16(8)
    weight = np.where(
        lum <= np.uint16(140),
        np.uint16(255),
        np.where(
            lum >= np.uint16(215),
            np.uint16(0),
            ((np.uint16(215) - lum) * np.uint16(255)) // np.uint16(75),
        ),
    )[:, None]
    floor_val = np.uint16(66)
    c_lift = floor_val + (
        rgb_nz * (np.uint16(255) - floor_val) + np.uint16(127)
    ) // np.uint16(255)
    rgb_blended = (
        c_lift * weight + rgb_nz * (np.uint16(255) - weight) + np.uint16(127)
    ) // np.uint16(255)

    # 2. Textura granular esparsa (tile 256x256 indexado sem np.tile + campo suave).
    tile_sz = 256
    tooth_hi = np_rng.uniform(0.36, 1.00, size=(tile_sz, tile_sz)).astype(np.float32)
    fiber_lo = np_rng.uniform(0.72, 1.04, size=(tile_sz // 2, tile_sz // 2)).astype(
        np.float32
    )
    if oversize:
        fiber_256 = np.repeat(np.repeat(fiber_lo, 2, axis=0), 2, axis=1)
    else:
        fiber_256 = cv2.resize(fiber_lo, (tile_sz, tile_sz), interpolation=cv2.INTER_LINEAR)
    tile_256 = np.clip(0.72 * tooth_hi + 0.28 * fiber_256, 0.38, 1.00)

    off_y = int(np_rng.integers(0, tile_sz))
    off_x = int(np_rng.integers(0, tile_sz))
    tooth_nz = tile_256[(nz_y + off_y) & 255, (nz_x + off_x) & 255]

    press_h = max(4, int(round(roi_h / max(4.0, 8.0 * dpi_scale))))
    press_w = max(4, int(round(roi_w / max(4.0, 8.0 * dpi_scale))))
    press_lo_u8 = np_rng.integers(214, 256, size=(press_h, press_w), dtype=np.uint8)
    if oversize:
        py_idx = np.clip((nz_y * press_h) // max(1, roi_h), 0, press_h - 1)
        px_idx = np.clip((nz_x * press_w) // max(1, roi_w), 0, press_w - 1)
        press_nz = press_lo_u8[py_idx, px_idx].astype(np.float32) * np.float32(1.0 / 245.0)
    else:
        press_u8 = cv2.resize(
            press_lo_u8, (roi_w, roi_h), interpolation=cv2.INTER_LINEAR
        )
        press_nz = press_u8[nz_y, nz_x].astype(np.float32) * np.float32(1.0 / 245.0)

    grain_nz = np.clip(tooth_nz * press_nz, 0.38, 1.00)

    # Brilho sutil correlacionado de grafite apenas sobre pixels nao-brancos.
    rgb_nz_i16 = rgb_blended.astype(np.int16)
    dark_nz = lum < np.uint16(215)
    sheen_nz = np.rint((grain_nz - 0.72) * 18.0).astype(np.int16)
    rgb_nz_i16[dark_nz] = np.clip(
        rgb_nz_i16[dark_nz] + sheen_nz[dark_nz, None], 0, 255
    )

    rgb_out = np.zeros_like(rgb_roi)
    rgb_out[nz_y, nz_x] = rgb_nz_i16.astype(np.uint8)

    a_out = np.zeros_like(a_roi)
    a_mod = np.clip(np.rint(a_nz.astype(np.float32) * grain_nz), 0, 255).astype(np.uint8)
    a_out[nz_y, nz_x] = a_mod
    return rgb_out, a_out


def _aplicar_fountain(
    rgb_roi: np.ndarray,
    a_roi: np.ndarray,
    dpi_scale: float,
    *,
    oversize: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Aplica contraste fino/grosso caligrafico (~40 graus) e ink pooling nas bordas."""
    import cv2
    import numpy as np

    nib_kernel, nib_k = _construir_kernel_pena_tinteiro(dpi_scale)
    if oversize:
        a_callig = a_roi.copy()
        rgb_out = rgb_roi.copy()
        rgb_out[a_callig == 0] = 0
        return rgb_out, a_callig

    a_dil = cv2.dilate(a_roi, nib_kernel)
    a_blend = cv2.addWeighted(a_dil, 0.86, a_roi, 0.14, 0.0)
    blur_sigma = max(0.25, 0.45 * dpi_scale)
    a_smooth = cv2.GaussianBlur(a_blend, (3, 3), blur_sigma)
    a_callig = np.where(a_dil > 0, a_smooth, np.uint8(0))

    prop_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (nib_k + 2, nib_k + 2))
    rgb_out = _propagar_rgb_expansao(rgb_roi, a_roi, a_callig, prop_k, oversize=False)

    nz_y, nz_x = np.nonzero(a_callig)
    if nz_y.size == 0:
        return rgb_out, a_callig

    # Ink pooling esparso: distancia interna ate a borda do traco.
    stroke_bin = (a_callig > 36).astype(np.uint8)
    dist = cv2.distanceTransform(stroke_bin, cv2.DIST_L2, 3)
    rim_px = np.float32(max(2.2, 3.4 * dpi_scale))
    pool_nz = np.clip(1.0 - dist[nz_y, nz_x] / rim_px, 0.0, 1.0).astype(np.float32)

    rgb_nz = rgb_out[nz_y, nz_x]
    rgb_u16 = rgb_nz.astype(np.uint16)
    lum_nz = (
        rgb_u16[:, 0] * np.uint16(77)
        + rgb_u16[:, 1] * np.uint16(150)
        + rgb_u16[:, 2] * np.uint16(29)
    ) >> np.uint16(8)
    dark_nz = lum_nz < np.uint16(215)
    if np.any(dark_nz):
        mult_d = np.clip(1.04 - 0.24 * pool_nz[dark_nz], 0.78, 1.04)[:, None]
        rgb_nz = rgb_nz.copy()
        rgb_nz[dark_nz] = np.clip(
            np.rint(rgb_nz[dark_nz].astype(np.float32) * mult_d), 0, 255
        ).astype(np.uint8)
        rgb_out[nz_y, nz_x] = rgb_nz

    a_nz = a_callig[nz_y, nz_x].astype(np.int16)
    boost_nz = np.rint(pool_nz * 30.0).astype(np.int16)
    a_callig[nz_y, nz_x] = np.clip(a_nz + boost_nz, 0, 255).astype(np.uint8)
    return rgb_out, a_callig


def _aplicar_gel(
    rgb_roi: np.ndarray,
    a_roi: np.ndarray,
    dpi_scale: float,
    *,
    oversize: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Aplica dilatacao suave (~1 px a 300 DPI) e opacidade densa e uniforme."""
    import cv2
    import numpy as np

    r_px = max(1, int(round(1.0 * dpi_scale)))
    k_size = 2 * r_px + 1
    lut = _obter_gel_alpha_lut()
    if oversize:
        a_out = lut[a_roi]
        rgb_out = rgb_roi.copy()
        rgb_out[a_out == 0] = 0
        return rgb_out, a_out

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))
    a_dil = cv2.dilate(a_roi, kernel)
    dil_w = min(0.85, max(0.40, 0.74 * (dpi_scale / float(r_px))))
    a_soft = cv2.addWeighted(a_dil, dil_w, a_roi, 1.0 - dil_w, 0.0)
    a_out = lut[a_soft]

    prop_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size + 2, k_size + 2))
    rgb_out = _propagar_rgb_expansao(rgb_roi, a_roi, a_out, prop_k, oversize=False)

    # Leve ganho de riqueza/saturacao escura (~0.95x) esparso em tintas nao-brancas.
    nz_y, nz_x = np.nonzero(a_out)
    if nz_y.size > 0:
        rgb_nz = rgb_out[nz_y, nz_x]
        rgb_u16 = rgb_nz.astype(np.uint16)
        lum_nz = (
            rgb_u16[:, 0] * np.uint16(77)
            + rgb_u16[:, 1] * np.uint16(150)
            + rgb_u16[:, 2] * np.uint16(29)
        ) >> np.uint16(8)
        dark_nz = lum_nz < np.uint16(215)
        if np.any(dark_nz):
            rgb_dark = (
                (rgb_u16[dark_nz] * np.uint16(242) + np.uint16(127)) // np.uint16(255)
            ).astype(np.uint8)
            rgb_nz[dark_nz] = rgb_dark
            rgb_out[nz_y, nz_x] = rgb_nz
    return rgb_out, a_out


def _aplicar_marker(
    rgb_roi: np.ndarray,
    a_roi: np.ndarray,
    np_rng: np.random.Generator,
    dpi_scale: float,
    *,
    oversize: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Aplica expansao porosa larga e leve sangramento organico de fibra nas bordas."""
    import cv2
    import numpy as np

    roi_h, roi_w = int(a_roi.shape[0]), int(a_roi.shape[1])
    r_px = max(2, int(round(2.8 * dpi_scale)))
    k_blur = max(3, int(round(4.0 * dpi_scale)) | 1)
    sigma_bleed = max(0.6, 1.35 * dpi_scale)

    if oversize:
        rgb_out = rgb_roi.copy()
        rgb_out[a_roi == 0] = 0
        return rgb_out, a_roi.copy()

    k_exp = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_px + 1, 2 * r_px + 1))
    a_exp = cv2.dilate(a_roi, k_exp)
    a_blur = cv2.GaussianBlur(a_exp, (k_blur, k_blur), sigma_bleed)

    # Ruido anisotropico de fibra em uint8 para sangramento organico.
    fh = max(4, int(round(roi_h / max(2.0, 3.0 * dpi_scale))))
    fw = max(4, int(round(roi_w / max(2.0, 1.8 * dpi_scale))))
    fiber_lo_u8 = np_rng.integers(115, 256, size=(fh, fw), dtype=np.uint8)
    fiber_u8 = cv2.resize(fiber_lo_u8, (roi_w, roi_h), interpolation=cv2.INTER_LINEAR)

    a_out = np.zeros_like(a_roi)
    act_y, act_x = np.nonzero((a_exp > 0) | (a_blur >= 16))
    if act_y.size > 0:
        ae = a_exp[act_y, act_x]
        ab = a_blur[act_y, act_x]
        # Normaliza fiber_u8 [115..255] -> [0.45..1.15]
        fib = (fiber_u8[act_y, act_x].astype(np.float32) - np.float32(115.0)) * np.float32(
            0.70 / 140.0
        ) + np.float32(0.45)

        core = ae >= 180
        res = np.zeros(act_y.size, dtype=np.uint8)
        if np.any(core):
            cm = np.clip(0.86 + 0.10 * fib[core], 0.84, 0.98)
            res[core] = np.clip(
                np.rint(ae[core].astype(np.float32) * cm), 0, 255
            ).astype(np.uint8)
        bleed = (~core) & (ab >= 16)
        if np.any(bleed):
            bm = np.clip(0.62 + 0.56 * fib[bleed], 0.35, 1.25)
            b_val = np.clip(
                np.rint(ab[bleed].astype(np.float32) * bm), 0, 235
            ).astype(np.uint8)
            b_val[b_val < 14] = 0
            res[bleed] = b_val
        a_out[act_y, act_x] = res

    prop_r = r_px + (k_blur // 2) + 1
    prop_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * prop_r + 1, 2 * prop_r + 1))
    rgb_out = _propagar_rgb_expansao(rgb_roi, a_roi, a_out, prop_k, oversize=False)
    return rgb_out, a_out


def aplicar_instrumento_tinta(
    ink_rgba: np.ndarray,
    instrument: str,
    rng: Any,
    *,
    dpi: int = 300,
) -> np.ndarray:
    """Aplica o efeito fisico de um instrumento de escrita sobre camada RGBA de tinta.

    Opera estritamente sobre o bounding box nao-zero de alfa, pulando camadas
    vazias em O(1) e preservando pixels transparentes intactos.
    """
    import numpy as np

    inst = normalizar_pen_instrument(instrument)
    src = np.asarray(ink_rgba, dtype=np.uint8)
    if src.ndim != 3 or src.shape[2] != 4:
        raise ValueError("ink_rgba deve ter formato (altura, largura, 4).")
    if src.size == 0 or inst == "ballpoint":
        return src.copy()

    dpi_scale = max(36.0, float(dpi)) / 300.0
    if inst == "pencil":
        margin = 0
    elif inst == "gel":
        r_px = max(1, int(round(1.0 * dpi_scale)))
        margin = r_px + 2
    elif inst == "fountain":
        nib_len = max(3, int(round(5.4 * dpi_scale)) | 1)
        nib_k = nib_len + 2
        if nib_k % 2 == 0:
            nib_k += 1
        margin = (nib_k // 2) + 3
    else:  # marker
        r_px = max(2, int(round(2.8 * dpi_scale)))
        k_blur = max(3, int(round(4.0 * dpi_scale)) | 1)
        margin = r_px + (k_blur // 2) + 3

    bbox = _encontrar_bbox_alfa(src[:, :, 3], margin)
    if bbox is None:
        return src.copy()

    ry0, ry1, rx0, rx1 = bbox
    roi_h = ry1 - ry0
    roi_w = rx1 - rx0
    oversize = roi_w >= 32767 or roi_h >= 32767

    out = src.copy()
    roi = out[ry0:ry1, rx0:rx1]
    rgb_roi = np.ascontiguousarray(roi[:, :, :3])
    a_roi = np.ascontiguousarray(roi[:, :, 3])
    np_rng = _resolver_np_rng(rng)

    if inst == "pencil":
        rgb_new, a_new = _aplicar_pencil(
            rgb_roi, a_roi, np_rng, dpi_scale, oversize=oversize
        )
    elif inst == "fountain":
        rgb_new, a_new = _aplicar_fountain(
            rgb_roi, a_roi, dpi_scale, oversize=oversize
        )
    elif inst == "gel":
        rgb_new, a_new = _aplicar_gel(
            rgb_roi, a_roi, dpi_scale, oversize=oversize
        )
    else:  # marker
        rgb_new, a_new = _aplicar_marker(
            rgb_roi, a_roi, np_rng, dpi_scale, oversize=oversize
        )

    out[ry0:ry1, rx0:rx1, :3] = rgb_new
    out[ry0:ry1, rx0:rx1, 3] = a_new
    return out
