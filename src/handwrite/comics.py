"""Ferramentas de estudio de quadrinhos: baloes elipticos, halo, rotacao livre, presets e CBZ/PNG."""

from __future__ import annotations

import contextlib
import io
import math
import os
import re
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

from handwrite.errors import OperationCancelledError
from handwrite.profiles import reject_unc_path

REGION_BG_SHAPES: tuple[str, ...] = ("rect", "rounded", "ellipse")
REGION_PADDING_MIN = 0.0
REGION_PADDING_MAX = 25.0
REGION_ROTATION_MIN = -180.0
REGION_ROTATION_MAX = 180.0
REGION_OUTLINE_MIN = 0
REGION_OUTLINE_MAX = 12
DEFAULT_OUTLINE_COLOR = "#FFFFFF"
MAX_REGION_PRESETS = 32

_SAFE_PRESET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HEX_RE = re.compile(r"^#?(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
_ALLOWED_ALIGNS: frozenset[str] = frozenset({"left", "center", "right"})
_ALLOWED_VALIGNS: frozenset[str] = frozenset({"top", "middle", "bottom"})
_ALLOWED_BG_FILLS: frozenset[str] = frozenset({"transparent", "white"})

BUILTIN_REGION_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "balloon_speech",
        "builtin_id": "balloon_speech",
        "name": "Fala (Balão oval)",
        "builtin": True,
        "cor_hex": "#141414",
        "escala": None,
        "espacamento_linha_mm": None,
        "align": "center",
        "valign": "middle",
        "bg_fill": "white",
        "bg_shape": "ellipse",
        "padding_pct": 8.0,
        "rotation_deg": 0.0,
        "outline_px": 0,
        "outline_color": "#FFFFFF",
    },
    {
        "id": "balloon_whisper",
        "builtin_id": "balloon_whisper",
        "name": "Sussurro (Pequeno)",
        "builtin": True,
        "cor_hex": "#4B5563",
        "escala": 0.42,
        "espacamento_linha_mm": None,
        "align": "center",
        "valign": "middle",
        "bg_fill": "white",
        "bg_shape": "ellipse",
        "padding_pct": 10.0,
        "rotation_deg": 0.0,
        "outline_px": 0,
        "outline_color": "#FFFFFF",
    },
    {
        "id": "sfx_halo",
        "builtin_id": "sfx_halo",
        "name": "SFX / Fala sobre arte",
        "builtin": True,
        "cor_hex": "#141414",
        "escala": None,
        "espacamento_linha_mm": None,
        "align": "center",
        "valign": "middle",
        "bg_fill": "transparent",
        "bg_shape": "rect",
        "padding_pct": 2.0,
        "rotation_deg": 0.0,
        "outline_px": 6,
        "outline_color": "#FFFFFF",
    },
    {
        "id": "caption_box",
        "builtin_id": "caption_box",
        "name": "Legenda / Narrativa",
        "builtin": True,
        "cor_hex": "#141414",
        "escala": None,
        "espacamento_linha_mm": None,
        "align": "left",
        "valign": "top",
        "bg_fill": "white",
        "bg_shape": "rounded",
        "padding_pct": 6.0,
        "rotation_deg": 0.0,
        "outline_px": 0,
        "outline_color": "#FFFFFF",
    },
)


def _norm_hex_color(value: Any, *, default: str | None = None) -> str | None:
    if value is None:
        return default
    raw = str(value).strip()
    if not raw:
        return default
    if not _HEX_RE.match(raw):
        raise ValueError(f"Cor hexadecimal invalida: {value!r}")
    s = raw.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return f"#{s.upper()}"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    norm = _norm_hex_color(hex_color, default=DEFAULT_OUTLINE_COLOR)
    assert norm is not None
    s = norm.lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _clamp_float(value: Any, field: str, lo: float, hi: float, default: float) -> float:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field}' invalido.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Campo '{field}' deve ser numerico.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field}' deve ser finito.")
    return max(lo, min(hi, num))


def _clamp_int(value: Any, field: str, lo: int, hi: int, default: int) -> int:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    if isinstance(value, bool):
        raise ValueError(f"Campo '{field}' invalido.")
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Campo '{field}' deve ser inteiro.") from exc
    return max(lo, min(hi, num))


def normalizar_preset_regiao(
    raw: dict[str, Any],
    *,
    fallback_id: str | None = None,
) -> dict[str, Any]:
    """Valida e normaliza um preset reutilizavel de estilo de regiao."""
    if not isinstance(raw, dict):
        raise ValueError("Cada preset de regiao deve ser um objeto JSON.")

    raw_id = raw.get("id")
    id_str = str(raw_id).strip() if raw_id is not None else ""
    if not id_str and fallback_id is not None:
        id_str = str(fallback_id).strip()
    if (
        not id_str
        or ".." in id_str
        or "/" in id_str
        or "\\" in id_str
        or not _SAFE_PRESET_ID_RE.match(id_str)
    ):
        raise ValueError(f"ID de preset invalido: {raw_id!r}")

    name_raw = str(raw.get("name") or id_str).strip()[:60]
    if not name_raw:
        name_raw = id_str

    cor_hex = _norm_hex_color(raw.get("cor_hex"), default=None)

    esc_raw = raw.get("escala")
    if esc_raw is None or (isinstance(esc_raw, str) and esc_raw.strip() == ""):
        escala: float | None = None
    else:
        esc_num = _clamp_float(esc_raw, "escala", 0.15, 2.5, 0.68)
        escala = round(esc_num, 4)

    esp_raw = raw.get("espacamento_linha_mm")
    if esp_raw is None or (isinstance(esp_raw, str) and esp_raw.strip() == ""):
        esp_mm: float | None = None
    else:
        esp_mm = round(_clamp_float(esp_raw, "espacamento_linha_mm", 2.0, 60.0, 7.0), 3)

    align = str(raw.get("align") or "left").strip().lower()
    if align not in _ALLOWED_ALIGNS:
        raise ValueError(f"Alinhamento invalido em preset: {align!r}")

    valign = str(raw.get("valign") or "top").strip().lower()
    if valign not in _ALLOWED_VALIGNS:
        raise ValueError(f"Alinhamento vertical invalido em preset: {valign!r}")

    bg_fill = str(raw.get("bg_fill") or "transparent").strip().lower()
    if bg_fill not in _ALLOWED_BG_FILLS:
        raise ValueError(f"bg_fill invalido em preset: {bg_fill!r}")

    bg_shape = str(raw.get("bg_shape") or "rect").strip().lower()
    if bg_shape not in REGION_BG_SHAPES:
        raise ValueError(f"bg_shape invalido em preset: {bg_shape!r}")

    padding_pct = round(
        _clamp_float(
            raw.get("padding_pct"),
            "padding_pct",
            REGION_PADDING_MIN,
            REGION_PADDING_MAX,
            0.0,
        ),
        2,
    )
    rotation_deg = round(
        _clamp_float(
            raw.get("rotation_deg"),
            "rotation_deg",
            REGION_ROTATION_MIN,
            REGION_ROTATION_MAX,
            0.0,
        ),
        2,
    )
    outline_px = _clamp_int(
        raw.get("outline_px"),
        "outline_px",
        REGION_OUTLINE_MIN,
        REGION_OUTLINE_MAX,
        0,
    )
    outline_color = (
        _norm_hex_color(raw.get("outline_color"), default=DEFAULT_OUTLINE_COLOR)
        or DEFAULT_OUTLINE_COLOR
    )

    return {
        "id": id_str,
        "name": name_raw,
        "builtin": False,
        "cor_hex": cor_hex,
        "escala": escala,
        "espacamento_linha_mm": esp_mm,
        "align": align,
        "valign": valign,
        "bg_fill": bg_fill,
        "bg_shape": bg_shape,
        "padding_pct": padding_pct,
        "rotation_deg": rotation_deg,
        "outline_px": outline_px,
        "outline_color": outline_color,
    }


def normalizar_presets_regioes(raw: Any) -> list[dict[str, Any]]:
    """Normaliza a lista de presets personalizados do projeto .hwpy."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValueError("'region_presets' deve ser uma lista de presets.")
    if len(raw) > MAX_REGION_PRESETS:
        raise ValueError(
            f"Quantidade de presets excede o limite de {MAX_REGION_PRESETS}."
        )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw, start=1):
        preset = normalizar_preset_regiao(entry, fallback_id=f"p_{idx}")
        if preset["id"] in seen:
            raise ValueError(f"ID de preset duplicado: {preset['id']!r}")
        seen.add(preset["id"])
        out.append(preset)
    return out


def calcular_largura_linha_elipse(
    line_idx: int,
    total_lines_cap: int,
    usable_w: float,
    can_h: int,
    line_height_px: float,
    pad_top: float,
    pad_bottom: float,
) -> float:
    """Calcula a largura efetiva da corda horizontal de uma elipse na linha informada."""
    max_w = max(24.0, float(usable_w))
    inner_h = max(1.0, float(can_h) - float(pad_top) - float(pad_bottom))
    ry = inner_h / 2.0
    cy = float(pad_top) + ry

    cap = max(1, int(total_lines_cap))
    idx_eff = max(0, min(cap - 1, int(line_idx)))
    # Centraliza verticalmente o perfil da elipse ao redor da capacidade estimada
    y_center = float(pad_top) + (float(idx_eff) + 0.5) * max(1.0, float(line_height_px))
    dy = (y_center - cy) / max(1.0, ry)
    dy_clamped = max(-0.92, min(0.92, dy))
    chord_ratio = math.sqrt(max(0.0, 1.0 - dy_clamped * dy_clamped))
    min_w = max(24.0, max_w * 0.38)
    return max(min_w, min(max_w, max_w * chord_ratio))


def desenhar_fundo_balao_rgba(
    w: int,
    h: int,
    shape: str = "rect",
    fill_rgb: tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """Desenha fundo de balao (rect, rounded ou ellipse) com supersampling 2x anti-aliased."""
    tw = max(1, int(w))
    th = max(1, int(h))
    shape_norm = str(shape or "rect").strip().lower()
    if shape_norm not in REGION_BG_SHAPES:
        shape_norm = "rect"
    fill_rgba = (int(fill_rgb[0]), int(fill_rgb[1]), int(fill_rgb[2]), 255)

    if shape_norm == "rect":
        return Image.new("RGBA", (tw, th), fill_rgba)

    scale = 2
    sw, sh = tw * scale, th * scale
    hi = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(hi)
    if shape_norm == "ellipse":
        draw.ellipse([0, 0, sw - 1, sh - 1], fill=fill_rgba)
    else:
        rad = max(2, int(round(0.18 * min(sw, sh))))
        draw.rounded_rectangle([0, 0, sw - 1, sh - 1], radius=rad, fill=fill_rgba)
    out = hi.resize((tw, th), resample=Image.Resampling.LANCZOS)
    hi.close()
    return out


def aplicar_contorno_halo_rgba(
    region_rgba: Image.Image,
    outline_px: int,
    outline_hex: str = DEFAULT_OUTLINE_COLOR,
) -> Image.Image:
    """Adiciona contorno/halo organico ao redor dos pixels de tinta de uma regiao RGBA."""
    radius = _clamp_int(
        outline_px, "outline_px", REGION_OUTLINE_MIN, REGION_OUTLINE_MAX, 0
    )
    src = region_rgba if region_rgba.mode == "RGBA" else region_rgba.convert("RGBA")
    owns_src = src is not region_rgba
    try:
        if radius <= 0:
            out = src.copy()
            out.load()
            return out

        arr = np.asarray(src, dtype=np.uint8)
        alpha = arr[:, :, 3]
        if not np.any(alpha):
            out = src.copy()
            out.load()
            return out

        k_size = radius * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))
        dilated = cv2.dilate(alpha, kernel)
        halo_a = cv2.GaussianBlur(dilated, (3, 3), 0)
        # Mantem nucleo do halo opaco onde a dilatacao original era alta
        halo_a = np.maximum(halo_a, dilated)

        r, g, b = _hex_to_rgb(outline_hex)
        halo_arr = np.zeros_like(arr)
        halo_arr[:, :, 0] = r
        halo_arr[:, :, 1] = g
        halo_arr[:, :, 2] = b
        halo_arr[:, :, 3] = halo_a

        halo_img = Image.fromarray(halo_arr, mode="RGBA")
        try:
            composited = Image.alpha_composite(halo_img, src)
            composited.load()
            return composited
        finally:
            halo_img.close()
    finally:
        if owns_src:
            src.close()


def rotacionar_regiao_rgba(
    region_rgba: Image.Image,
    angle_deg: float,
) -> Image.Image:
    """Rotaciona regiao RGBA no sentido horario (paridade com CSS rotate(deg))."""
    ang = float(angle_deg)
    src = region_rgba if region_rgba.mode == "RGBA" else region_rgba.convert("RGBA")
    owns_src = src is not region_rgba
    try:
        if abs(ang) < 1e-3:
            out = src.copy()
            out.load()
            return out
        rotated = src.rotate(
            -ang, resample=Image.Resampling.BICUBIC, expand=True
        )
        rotated.load()
        return rotated
    finally:
        if owns_src:
            src.close()


def exportar_paginas_png(
    paginas: list[Image.Image],
    destino_dir: str | Path,
    *,
    prefixo: str = "pagina",
    progress_cb: Callable[[int, int, str], Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[str]:
    """Exporta lista de paginas como sequencia numerada de PNGs RGB de forma atomica."""
    if not paginas:
        raise ValueError("Nenhuma pagina disponivel para exportacao.")
    out_dir = Path(reject_unc_path(destino_dir, "Pasta de exportacao PNG"))
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", str(prefixo or "pagina")).strip("_")
    if not safe_prefix:
        safe_prefix = "pagina"

    total = len(paginas)
    created_tmps: list[Path] = []
    staged_pairs: list[tuple[Path, Path]] = []
    try:
        for idx, pg in enumerate(paginas, start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise OperationCancelledError("Exportacao de PNGs cancelada.")
            out_file = out_dir / f"{safe_prefix}_{idx:03d}.png"
            tmp_file = out_file.with_suffix(".png.tmp")
            created_tmps.append(tmp_file)
            rgb = pg if pg.mode == "RGB" else pg.convert("RGB")
            owns_rgb = rgb is not pg
            try:
                rgb.save(str(tmp_file), format="PNG")
            finally:
                if owns_rgb:
                    rgb.close()
            staged_pairs.append((tmp_file, out_file))
            if progress_cb is not None:
                progress_cb(idx, total, "saving")

        if cancel_event is not None and cancel_event.is_set():
            raise OperationCancelledError("Exportacao de PNGs cancelada.")

        saved: list[str] = []
        for tmp_file, out_file in staged_pairs:
            os.replace(tmp_file, out_file)
            saved.append(str(out_file))
        return saved
    except Exception:
        for tmp_file in created_tmps:
            with contextlib.suppress(OSError):
                tmp_file.unlink()
        raise


def exportar_paginas_cbz(
    paginas: list[Image.Image],
    destino_cbz: str | Path,
    *,
    jpeg_quality: int | None = None,
    progress_cb: Callable[[int, int, str], Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Exporta lista de paginas como arquivo .cbz (ZIP plano com imagens numeradas)."""
    if not paginas:
        raise ValueError("Nenhuma pagina disponivel para exportacao.")
    dst = Path(reject_unc_path(destino_cbz, "Caminho de exportacao CBZ"))
    if dst.suffix.lower() != ".cbz":
        dst = dst.with_name(f"{dst.name}.cbz")
    dst.parent.mkdir(parents=True, exist_ok=True)

    use_jpeg = jpeg_quality is not None
    q_int = max(50, min(98, int(jpeg_quality))) if use_jpeg else 0
    ext = "jpg" if use_jpeg else "png"
    total = len(paginas)

    tmp_path = dst.with_suffix(f"{dst.suffix}.tmp")
    try:
        with zipfile.ZipFile(
            str(tmp_path), mode="w", compression=zipfile.ZIP_DEFLATED
        ) as zf:
            for idx, pg in enumerate(paginas, start=1):
                if cancel_event is not None and cancel_event.is_set():
                    raise OperationCancelledError("Exportacao de CBZ cancelada.")
                rgb = pg if pg.mode == "RGB" else pg.convert("RGB")
                owns_rgb = rgb is not pg
                buf = io.BytesIO()
                try:
                    if use_jpeg:
                        rgb.save(
                            buf,
                            format="JPEG",
                            quality=q_int,
                            optimize=True,
                            subsampling=0,
                        )
                    else:
                        rgb.save(buf, format="PNG")
                    zf.writestr(f"{idx:03d}.{ext}", buf.getvalue())
                finally:
                    buf.close()
                    if owns_rgb:
                        rgb.close()
                if progress_cb is not None:
                    progress_cb(idx, total, "packing")
        if cancel_event is not None and cancel_event.is_set():
            raise OperationCancelledError("Exportacao de CBZ cancelada.")
        tmp_path.replace(dst)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    return dst
