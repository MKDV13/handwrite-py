"""Gera o perfil manuscrito embutido 'Demo' usando a fonte Caveat (SIL OFL 1.1).

Baixa temporariamente Caveat[wght].ttf e OFL.txt do repositorio oficial
google/fonts (sem commitar .ttf no repositorio nem usar fontes proprietarias).
Produz PNGs otimizados em modo LA com seed deterministica e variacoes organicas.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import random
import shutil
import struct
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.sheets import (  # noqa: E402
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_FR,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
    DELIMITADORES_2L,
    OPERADORES_ALTOS,
    SIMBOLOS_ALINHAMENTO_CENTRO,
)

CAVEAT_TTF_URL = (
    "https://raw.githubusercontent.com/google/fonts/main/ofl/caveat/Caveat%5Bwght%5D.ttf"
)
CAVEAT_OFL_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/caveat/OFL.txt"

SIMBOLOS_DEMO_EXTRAS = "ªº&#*@"
OPERADORES_MAT_EXTRAS = "²³^_"
FORBIDDEN_MISSING_CHAR = "\u00a5"  # '¥' deve permanecer ausente para teste de glifo ausente

CARACTERES_TEXTO_DEMO = "".join(
    dict.fromkeys(
        CARACTERES_PTBR
        + CARACTERES_EN
        + CARACTERES_ES
        + CARACTERES_RU
        + CARACTERES_FR
        + SIMBOLOS_DEMO_EXTRAS
    )
)

_DELIMITADOR_BASE: dict[str, str] = {
    "\uE001": "(",
    "\uE002": ")",
    "\uE003": "[",
    "\uE004": "]",
    "\uE005": "{",
    "\uE006": "}",
    "\uE007": "|",
}

_ASCII_LETTERS_DIGITS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
)
_LATIN_ACCENTS = set(
    "áàâãéèêëíîïóòôõúùûüçñÿæœ"
    "ÁÀÂÃÉÈÊËÍÎÏÓÒÔÕÚÙÛÜÇÑŸÆŒ"
)
_CYRILLIC_LETTERS = set(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
)
_RARE_SINGLE_VAR = set(DELIMITADORES_2L) | {"\u20d7"}

DEFAULT_SEED = 20260401
CANVAS_W = 360
CANVAS_H = 360
CANVAS_CX = CANVAS_W / 2.0
CANVAS_Y_BASE = 228.0


def _download_file(url: str, dest: Path, timeout: float = 30.0) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "handwrite-py-demo-generator/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Falha ao baixar {url}: {exc}") from exc
    if not data:
        raise RuntimeError(f"Resposta vazia ao baixar {url}")
    dest.write_bytes(data)


def _read_ttf_tables(data: bytes) -> dict[str, tuple[int, int]]:
    if len(data) < 12:
        raise ValueError("Arquivo TTF truncado.")
    num_tables = struct.unpack_from(">H", data, 4)[0]
    tables: dict[str, tuple[int, int]] = {}
    for idx in range(num_tables):
        pos = 12 + idx * 16
        if pos + 16 > len(data):
            break
        tag = data[pos : pos + 4].decode("ascii", errors="replace")
        _check, offset, length = struct.unpack_from(">III", data, pos + 4)
        tables[tag] = (offset, length)
    return tables


def _extract_ttf_cmap(ttf_path: Path) -> set[int]:
    """Extrai codepoints Unicode com glifo != 0 diretamente da tabela cmap (fmt 4/12)."""
    data = ttf_path.read_bytes()
    tables = _read_ttf_tables(data)
    if "cmap" not in tables:
        return set()
    cmap_off, _cmap_len = tables["cmap"]
    num_sub = struct.unpack_from(">H", data, cmap_off + 2)[0]
    codepoints: set[int] = set()
    for i in range(num_sub):
        rec_off = cmap_off + 4 + i * 8
        platform_id, encoding_id, sub_rel = struct.unpack_from(">HHI", data, rec_off)
        if not (
            (platform_id == 3 and encoding_id in (1, 10))
            or (platform_id == 0 and encoding_id in (0, 3, 4))
        ):
            continue
        sub_off = cmap_off + sub_rel
        fmt = struct.unpack_from(">H", data, sub_off)[0]
        if fmt == 4:
            seg_count = struct.unpack_from(">H", data, sub_off + 6)[0] // 2
            end_codes_off = sub_off + 14
            start_codes_off = end_codes_off + seg_count * 2 + 2
            id_delta_off = start_codes_off + seg_count * 2
            id_range_off = id_delta_off + seg_count * 2
            for s in range(seg_count):
                end_c = struct.unpack_from(">H", data, end_codes_off + s * 2)[0]
                start_c = struct.unpack_from(">H", data, start_codes_off + s * 2)[0]
                if start_c == 0xFFFF and end_c == 0xFFFF:
                    continue
                delta = struct.unpack_from(">h", data, id_delta_off + s * 2)[0]
                ro_pos = id_range_off + s * 2
                ro = struct.unpack_from(">H", data, ro_pos)[0]
                for cp in range(start_c, end_c + 1):
                    if ro == 0:
                        gid = (cp + delta) & 0xFFFF
                    else:
                        glyph_pos = ro_pos + ro + (cp - start_c) * 2
                        if glyph_pos + 2 > len(data):
                            continue
                        raw_gid = struct.unpack_from(">H", data, glyph_pos)[0]
                        gid = ((raw_gid + delta) & 0xFFFF) if raw_gid != 0 else 0
                    if gid != 0:
                        codepoints.add(cp)
        elif fmt == 12:
            num_groups = struct.unpack_from(">I", data, sub_off + 12)[0]
            grp_off = sub_off + 16
            for g in range(num_groups):
                start_c, end_c, start_gid = struct.unpack_from(">III", data, grp_off + g * 12)
                for cp in range(start_c, end_c + 1):
                    if start_gid + (cp - start_c) != 0:
                        codepoints.add(cp)
    return codepoints


def _extract_ttf_version(ttf_path: Path) -> str:
    """Extrai a string de versao (nameID 5) da tabela name do TTF."""
    data = ttf_path.read_bytes()
    tables = _read_ttf_tables(data)
    if "name" not in tables:
        return "unknown"
    name_off, _name_len = tables["name"]
    count, str_off = struct.unpack_from(">HH", data, name_off + 2)
    storage = name_off + str_off
    for i in range(count):
        rec = name_off + 6 + i * 12
        platform_id, _enc_id, _lang_id, name_id, length, offset = struct.unpack_from(
            ">HHHHHH", data, rec
        )
        if name_id != 5:
            continue
        raw = data[storage + offset : storage + offset + length]
        if platform_id in (0, 3):
            return raw.decode("utf-16-be", errors="replace").strip()
        return raw.decode("latin-1", errors="replace").strip()
    return "unknown"


def _load_caveat_font(ttf_path: Path, size: int, weight: float) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(ttf_path), size=size)
    try:
        font.set_variation_by_axes([float(weight)])
    except Exception:
        pass
    return font


def _glyph_bbox(mask_l: np.ndarray, thresh: int = 24) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(mask_l > thresh)
    if ys.size == 0 or xs.size == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _render_raw_char(
    ttf_path: Path,
    ch: str,
    font_size: int,
    weight: float,
    *,
    y_base: float = CANVAS_Y_BASE,
    canvas_w: int = CANVAS_W,
    canvas_h: int = CANVAS_H,
) -> Image.Image:
    font = _load_caveat_font(ttf_path, font_size, weight)
    mask = Image.new("L", (canvas_w, canvas_h), 0)
    draw = ImageDraw.Draw(mask)
    draw.text((canvas_w / 2.0, y_base), ch, font=font, fill=255, anchor="ms")
    return mask


def _calibrate_metrics(ttf_path: Path) -> dict[str, float]:
    """Calibra tamanho base da Caveat para casar com cell_height_px=195 e espessura de traco."""
    target_cap_h = 90.0
    probe_size = 128
    h_arr = np.asarray(_render_raw_char(ttf_path, "H", probe_size, 500.0), dtype=np.uint8)
    hb = _glyph_bbox(h_arr)
    if hb is None:
        raise RuntimeError("Falha ao calibrar metrica de 'H' na Caveat.")
    measured_h = float(hb[3] - hb[1])
    base_size = int(round(probe_size * (target_cap_h / measured_h)))
    base_size = max(72, min(180, base_size))

    h_arr2 = np.asarray(_render_raw_char(ttf_path, "H", base_size, 500.0), dtype=np.uint8)
    a_arr2 = np.asarray(_render_raw_char(ttf_path, "a", base_size, 500.0), dtype=np.uint8)
    p_arr2 = np.asarray(_render_raw_char(ttf_path, "p", base_size, 500.0), dtype=np.uint8)
    hb2 = _glyph_bbox(h_arr2)
    ab2 = _glyph_bbox(a_arr2)
    pb2 = _glyph_bbox(p_arr2)
    cap_h = float(hb2[3] - hb2[1]) if hb2 else target_cap_h
    x_h = float(ab2[3] - ab2[1]) if ab2 else 54.0
    desc_d = float(max(0.0, (pb2[3] - CANVAS_Y_BASE))) if pb2 else 28.0

    # Espessura mediana de traco via distanceTransform
    samples: list[float] = []
    for ref_ch in ("a", "e", "n", "o", "s", "H", "E", "N"):
        arr = np.asarray(_render_raw_char(ttf_path, ref_ch, base_size, 500.0), dtype=np.uint8)
        ink = (arr > 64).astype(np.uint8)
        if np.count_nonzero(ink) < 16:
            continue
        dt = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
        vals = dt[ink > 0]
        if vals.size:
            samples.append(2.0 * float(np.median(vals)))
    stroke_w = float(np.median(samples)) if samples else 7.5
    return {
        "base_size": float(base_size),
        "cap_h": cap_h,
        "x_h": x_h,
        "desc_d": desc_d,
        "stroke_w": max(4.5, min(12.0, stroke_w)),
    }


def _eval_bezier(
    pts: list[tuple[float, float]],
    steps: int = 28,
) -> list[tuple[float, float]]:
    """Avalia curva Bezier de qualquer grau (linear, quadratica, cubica)."""
    n = len(pts) - 1
    out: list[tuple[float, float]] = []
    for s in range(steps + 1):
        t = s / float(steps)
        x = 0.0
        y = 0.0
        for i, (px, py) in enumerate(pts):
            bern = math.comb(n, i) * ((1.0 - t) ** (n - i)) * (t**i)
            x += bern * px
            y += bern * py
        out.append((x, y))
    return out


class _StrokeCanvas:
    """Canvas supersampled (2x) para desenhar simbolos/glifos ausentes na Caveat."""

    def __init__(self, width: int = CANVAS_W, height: int = CANVAS_H, ss: int = 2) -> None:
        self.width = width
        self.height = height
        self.ss = ss
        self.img = np.zeros((height * ss, width * ss), dtype=np.uint8)
        self.slant = 0.085  # leve inclinacao manuscrita consistente com Caveat

    def _pt(self, x: float, y: float, y_ref: float = CANVAS_Y_BASE) -> tuple[int, int]:
        xs = x + (y_ref - y) * self.slant
        return (int(round(xs * self.ss)), int(round(y * self.ss)))

    def polyline(
        self,
        pts: list[tuple[float, float]],
        stroke_w: float,
        *,
        intensity: int = 250,
    ) -> None:
        if len(pts) < 2:
            return
        t = max(1, int(round(stroke_w * self.ss)))
        arr = np.array([self._pt(x, y) for x, y in pts], dtype=np.int32).reshape((-1, 1, 2))
        cv2.polylines(self.img, [arr], False, int(intensity), thickness=t, lineType=cv2.LINE_AA)
        # Caps arredondados para aspecto de caneta
        r = max(1, t // 2)
        cv2.circle(self.img, self._pt(*pts[0]), r, int(intensity), thickness=-1, lineType=cv2.LINE_AA)
        cv2.circle(self.img, self._pt(*pts[-1]), r, int(intensity), thickness=-1, lineType=cv2.LINE_AA)

    def bezier(
        self,
        ctrl: list[tuple[float, float]],
        stroke_w: float,
        steps: int = 28,
        intensity: int = 250,
    ) -> None:
        self.polyline(_eval_bezier(ctrl, steps=steps), stroke_w, intensity=intensity)

    def circle_outline(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        stroke_w: float,
        *,
        start_deg: float = 0.0,
        end_deg: float = 360.0,
        steps: int = 40,
    ) -> None:
        pts: list[tuple[float, float]] = []
        for i in range(steps + 1):
            ang = math.radians(start_deg + (end_deg - start_deg) * (i / float(steps)))
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        self.polyline(pts, stroke_w)

    def dot(self, cx: float, cy: float, radius: float, intensity: int = 252) -> None:
        cv2.circle(
            self.img,
            self._pt(cx, cy),
            max(1, int(round(radius * self.ss))),
            int(intensity),
            thickness=-1,
            lineType=cv2.LINE_AA,
        )

    def to_image(self) -> Image.Image:
        small = cv2.resize(
            self.img,
            (self.width, self.height),
            interpolation=cv2.INTER_AREA,
        )
        return Image.fromarray(small, mode="L")


def _draw_superscript_from_digit(
    ttf_path: Path,
    digit: str,
    metrics: dict[str, float],
    weight: float,
) -> Image.Image:
    base_size = int(round(metrics["base_size"] * 0.58))
    cap_h = metrics["cap_h"]
    y_super = CANVAS_Y_BASE - cap_h * 0.44
    return _render_raw_char(ttf_path, digit, base_size, min(580.0, weight + 30.0), y_base=y_super)


def _draw_procedural_glyph(
    ch: str,
    metrics: dict[str, float],
    ttf_path: Path,
    weight: float,
    rng: random.Random,
) -> Image.Image | None:
    """Desenha glifo manuscrito procedural para operadores/simbolos ausentes na Caveat."""
    if ch == "²":
        return _draw_superscript_from_digit(ttf_path, "2", metrics, weight)
    if ch == "³":
        return _draw_superscript_from_digit(ttf_path, "3", metrics, weight)

    sw = metrics["stroke_w"] * rng.uniform(0.95, 1.07)
    cx = CANVAS_CX
    yb = CANVAS_Y_BASE
    xh = metrics["x_h"]
    ch_h = metrics["cap_h"]
    mid_y = yb - xh * 0.58
    top_x = yb - xh
    top_c = yb - ch_h
    desc = yb + metrics["desc_d"] * 0.85

    sc = _StrokeCanvas()
    j = lambda amp=1.6: rng.uniform(-amp, amp)  # noqa: E731

    if ch == "\u20d7":
        # Seta combinante de vetor
        ym = yb - ch_h * 0.5
        sc.polyline([(cx - 24 + j(), ym + j(0.8)), (cx + 24 + j(), ym + j(0.8))], sw * 0.72)
        sc.polyline(
            [
                (cx + 12 + j(0.8), ym - 9 + j(0.8)),
                (cx + 24 + j(0.8), ym + j(0.8)),
                (cx + 11 + j(0.8), ym + 9 + j(0.8)),
            ],
            sw * 0.72,
        )
    elif ch == "±":
        sc.polyline([(cx - 22 + j(), mid_y - 12 + j()), (cx + 22 + j(), mid_y - 12 + j())], sw)
        sc.polyline([(cx + j(), mid_y - 32 + j()), (cx + j(), mid_y + 8 + j())], sw)
        sc.polyline([(cx - 22 + j(), mid_y + 22 + j()), (cx + 22 + j(), mid_y + 22 + j())], sw)
    elif ch == "×":
        r = 18.0
        sc.polyline([(cx - r + j(), mid_y - r + j()), (cx + r + j(), mid_y + r + j())], sw)
        sc.polyline([(cx + r + j(), mid_y - r + j()), (cx - r + j(), mid_y + r + j())], sw)
    elif ch == "÷":
        sc.polyline([(cx - 24 + j(), mid_y + j()), (cx + 24 + j(), mid_y + j())], sw)
        sc.dot(cx + j(0.8), mid_y - 19 + j(0.8), sw * 0.65)
        sc.dot(cx + j(0.8), mid_y + 19 + j(0.8), sw * 0.65)
    elif ch == "·":
        sc.dot(cx + j(0.6), mid_y + j(0.6), sw * 0.72)
    elif ch == "°":
        sc.circle_outline(cx, top_c + 12, 10.5, 11.0, sw * 0.78)
    elif ch == "^":
        sc.polyline(
            [(cx - 19 + j(), top_c + 24 + j()), (cx + j(), top_c + 2 + j()), (cx + 19 + j(), top_c + 25 + j())],
            sw * 0.88,
        )
    elif ch == "_":
        sc.polyline([(cx - 28 + j(), yb + 12 + j(0.8)), (cx + 28 + j(), yb + 12 + j(0.8))], sw * 0.88)
    elif ch == "≠":
        sc.polyline([(cx - 24 + j(), mid_y - 10 + j()), (cx + 24 + j(), mid_y - 10 + j())], sw)
        sc.polyline([(cx - 24 + j(), mid_y + 10 + j()), (cx + 24 + j(), mid_y + 10 + j())], sw)
        sc.polyline([(cx + 13 + j(), mid_y - 28 + j()), (cx - 13 + j(), mid_y + 28 + j())], sw * 0.92)
    elif ch == "≤":
        sc.polyline(
            [(cx + 20 + j(), mid_y - 26 + j()), (cx - 20 + j(), mid_y - 7 + j()), (cx + 20 + j(), mid_y + 10 + j())],
            sw,
        )
        sc.polyline([(cx - 20 + j(), mid_y + 23 + j()), (cx + 20 + j(), mid_y + 21 + j())], sw)
    elif ch == "≥":
        sc.polyline(
            [(cx - 20 + j(), mid_y - 26 + j()), (cx + 20 + j(), mid_y - 7 + j()), (cx - 20 + j(), mid_y + 10 + j())],
            sw,
        )
        sc.polyline([(cx - 20 + j(), mid_y + 23 + j()), (cx + 20 + j(), mid_y + 21 + j())], sw)
    elif ch == "≈":
        for dy in (-10.0, 10.0):
            sc.bezier(
                [
                    (cx - 25 + j(), mid_y + dy + 4 + j()),
                    (cx - 10 + j(), mid_y + dy - 12 + j()),
                    (cx + 10 + j(), mid_y + dy + 14 + j()),
                    (cx + 25 + j(), mid_y + dy - 3 + j()),
                ],
                sw * 0.92,
            )
    elif ch == "≡":
        for dy in (-17.0, 0.0, 17.0):
            sc.polyline([(cx - 25 + j(), mid_y + dy + j()), (cx + 25 + j(), mid_y + dy + j())], sw * 0.92)
    elif ch == "∝":
        sc.bezier(
            [(cx + 24, mid_y - 16), (cx - 28, mid_y - 24), (cx - 28, mid_y + 24), (cx + 24, mid_y + 16)],
            sw * 0.92,
            steps=36,
        )
    elif ch == "∞":
        pts: list[tuple[float, float]] = []
        for i in range(65):
            t = 2.0 * math.pi * (i / 64.0)
            denom = 1.0 + math.sin(t) ** 2
            x = cx + 32.0 * math.cos(t) / denom
            y = mid_y + 22.0 * math.sin(t) * math.cos(t) / denom
            pts.append((x, y))
        sc.polyline(pts, sw * 0.9)
    elif ch == "√":
        sc.polyline(
            [
                (cx - 26 + j(), mid_y + 4 + j()),
                (cx - 17 + j(), mid_y - 3 + j()),
                (cx - 7 + j(), yb + 4 + j()),
                (cx + 18 + j(), top_c - 6 + j()),
                (cx + 30 + j(), top_c - 6 + j()),
            ],
            sw * 0.95,
        )
    elif ch in ("∫", "∬", "∭", "∮"):
        offsets = {
            "∫": (0.0,),
            "∬": (-14.0, 14.0),
            "∭": (-26.0, 0.0, 26.0),
            "∮": (0.0,),
        }[ch]
        for ox in offsets:
            sc.bezier(
                [
                    (cx + ox + 17 + j(1.0), top_c - 10 + j(1.0)),
                    (cx + ox + 2 + j(1.0), top_c - 22 + j(1.0)),
                    (cx + ox - 2 + j(1.0), desc + 22 + j(1.0)),
                    (cx + ox - 17 + j(1.0), desc + 10 + j(1.0)),
                ],
                sw * 0.95,
                steps=40,
            )
        if ch == "∮":
            sc.circle_outline(cx, (top_c + desc) / 2.0, 15.0, 16.0, sw * 0.85)
    elif ch == "∑":
        sc.polyline(
            [
                (cx + 30 + j(), top_c - 8 + j()),
                (cx - 28 + j(), top_c - 8 + j()),
                (cx + 6 + j(), mid_y + j()),
                (cx - 28 + j(), desc + 4 + j()),
                (cx + 30 + j(), desc + 4 + j()),
            ],
            sw,
        )
    elif ch == "∏":
        sc.polyline([(cx - 34 + j(), top_c - 4 + j()), (cx + 34 + j(), top_c - 4 + j())], sw)
        sc.polyline([(cx - 20 + j(), top_c - 4 + j()), (cx - 20 + j(), desc + 4 + j())], sw)
        sc.polyline([(cx + 20 + j(), top_c - 4 + j()), (cx + 20 + j(), desc + 4 + j())], sw)
    elif ch == "∂":
        sc.bezier(
            [(cx - 12, top_c + 10), (cx + 6, top_c - 8), (cx + 28, top_c + 10), (cx + 20, yb - 16)],
            sw * 0.95,
        )
        sc.circle_outline(cx - 2, mid_y + 14, 19.0, 20.0, sw * 0.92, start_deg=-15, end_deg=335)
    elif ch == "∇":
        sc.polyline(
            [
                (cx - 28 + j(), top_c + 2 + j()),
                (cx + 28 + j(), top_c + 2 + j()),
                (cx + j(), yb + 2 + j()),
                (cx - 28 + j(), top_c + 2 + j()),
            ],
            sw * 0.95,
        )
    elif ch == "→":
        sc.polyline([(cx - 30 + j(), mid_y + j()), (cx + 26 + j(), mid_y + j())], sw * 0.9)
        sc.polyline(
            [(cx + 12 + j(), mid_y - 13 + j()), (cx + 26 + j(), mid_y + j()), (cx + 11 + j(), mid_y + 13 + j())],
            sw * 0.9,
        )
    elif ch == "⇒":
        sc.polyline([(cx - 30 + j(), mid_y - 8 + j()), (cx + 19 + j(), mid_y - 8 + j())], sw * 0.88)
        sc.polyline([(cx - 30 + j(), mid_y + 8 + j()), (cx + 19 + j(), mid_y + 8 + j())], sw * 0.88)
        sc.polyline(
            [(cx + 10 + j(), mid_y - 19 + j()), (cx + 28 + j(), mid_y + j()), (cx + 10 + j(), mid_y + 19 + j())],
            sw * 0.88,
        )
    elif ch == "ℝ":
        sc.polyline([(cx - 22, top_c), (cx - 22, yb)], sw * 0.82)
        sc.polyline([(cx - 12, top_c), (cx - 12, yb)], sw * 0.82)
        sc.bezier([(cx - 22, top_c), (cx + 24, top_c - 2), (cx + 24, mid_y + 4), (cx - 12, mid_y + 4)], sw * 0.85)
        sc.polyline([(cx - 4, mid_y + 4), (cx + 24, yb)], sw * 0.9)
    elif ch == "ℕ":
        sc.polyline([(cx - 22, top_c), (cx - 22, yb)], sw * 0.84)
        sc.polyline([(cx + 22, top_c), (cx + 22, yb)], sw * 0.84)
        sc.polyline([(cx - 22, top_c), (cx + 14, yb)], sw * 0.82)
        sc.polyline([(cx - 14, top_c), (cx + 22, yb)], sw * 0.82)
    elif ch == "ℤ":
        sc.polyline([(cx - 24, top_c), (cx + 24, top_c)], sw * 0.88)
        sc.polyline([(cx - 24, yb), (cx + 24, yb)], sw * 0.88)
        sc.polyline([(cx + 18, top_c), (cx - 22, yb)], sw * 0.82)
        sc.polyline([(cx + 26, top_c), (cx - 14, yb)], sw * 0.82)
    elif ch == "∈":
        sc.circle_outline(cx + 2, mid_y, 21.0, 22.0, sw * 0.92, start_deg=90, end_deg=270)
        sc.polyline([(cx + 2, mid_y - 22), (cx + 22, mid_y - 22)], sw * 0.92)
        sc.polyline([(cx + 2, mid_y + 22), (cx + 22, mid_y + 22)], sw * 0.92)
        sc.polyline([(cx - 18, mid_y), (cx + 20, mid_y)], sw * 0.88)
    elif ch == "∪":
        sc.bezier([(cx - 22, top_c + 26), (cx - 22, yb + 12), (cx + 22, yb + 12), (cx + 22, top_c + 26)], sw * 0.92)
    elif ch == "∩":
        sc.bezier([(cx - 22, yb), (cx - 22, top_c + 12), (cx + 22, top_c + 12), (cx + 22, yb)], sw * 0.92)
    elif ch == "α":
        sc.bezier(
            [
                (cx + 26, top_x + 4),
                (cx + 6, yb + 20),
                (cx - 26, yb + 8),
                (cx - 24, top_x - 2),
                (cx + 4, top_x - 6),
                (cx + 18, yb - 4),
                (cx + 28, yb + 2),
            ],
            sw * 0.92,
            steps=44,
        )
    elif ch == "β":
        sc.polyline([(cx - 18, desc + 6), (cx - 18, top_c + 2)], sw * 0.92)
        sc.bezier([(cx - 18, top_c + 6), (cx + 22, top_c - 6), (cx + 20, mid_y - 8), (cx - 10, mid_y - 4)], sw * 0.9)
        sc.bezier([(cx - 10, mid_y - 4), (cx + 26, mid_y - 2), (cx + 24, yb + 6), (cx - 16, yb - 2)], sw * 0.9)
    elif ch == "γ":
        sc.polyline([(cx - 22, top_x + 2), (cx - 2, yb - 2)], sw * 0.9)
        sc.bezier([(cx + 22, top_x + 2), (cx + 4, yb + 2), (cx - 12, desc + 14), (cx + 4, desc + 10)], sw * 0.9)
    elif ch == "δ":
        sc.circle_outline(cx, yb - xh * 0.48, 18.0, 20.0, sw * 0.9, start_deg=0, end_deg=355)
        sc.bezier([(cx + 10, yb - xh * 0.8), (cx - 22, top_c + 6), (cx + 6, top_c - 8), (cx + 20, top_c + 8)], sw * 0.9)
    elif ch == "ε":
        sc.bezier([(cx + 18, top_x + 6), (cx - 18, top_x - 2), (cx - 18, mid_y + 2), (cx + 10, mid_y + 2)], sw * 0.9)
        sc.bezier([(cx + 10, mid_y + 2), (cx - 22, mid_y + 6), (cx - 20, yb + 6), (cx + 18, yb - 2)], sw * 0.9)
    elif ch == "η":
        sc.bezier([(cx - 22, top_x + 12), (cx - 18, top_x - 2), (cx - 14, top_x + 12), (cx - 16, yb)], sw * 0.9)
        sc.bezier([(cx - 15, top_x + 20), (cx + 4, top_x - 6), (cx + 20, top_x + 10), (cx + 18, desc + 10)], sw * 0.9)
    elif ch == "θ":
        sc.circle_outline(cx, (top_c + yb) / 2.0, 19.0, 39.0, sw * 0.92)
        sc.polyline([(cx - 18, (top_c + yb) / 2.0), (cx + 18, (top_c + yb) / 2.0)], sw * 0.85)
    elif ch == "λ":
        sc.polyline([(cx - 18, top_c + 4), (cx - 4, top_c + 4), (cx + 22, yb)], sw * 0.94)
        sc.polyline([(cx + 2, mid_y - 4), (cx - 22, yb)], sw * 0.92)
    elif ch == "μ":
        sc.polyline([(cx - 20, top_x + 4), (cx - 24, desc + 12)], sw * 0.92)
        sc.bezier([(cx - 20, yb - 12), (cx - 8, yb + 10), (cx + 10, yb + 6), (cx + 18, top_x + 4)], sw * 0.92)
        sc.polyline([(cx + 18, top_x + 4), (cx + 22, yb + 2)], sw * 0.92)
    elif ch == "ν":
        sc.polyline([(cx - 18, top_x + 4), (cx - 2, yb), (cx + 20, top_x + 2)], sw * 0.92)
    elif ch == "π":
        sc.polyline([(cx - 26, top_x + 4), (cx + 26, top_x + 2)], sw * 0.95)
        sc.polyline([(cx - 12, top_x + 4), (cx - 14, yb)], sw * 0.92)
        sc.bezier([(cx + 12, top_x + 4), (cx + 10, yb - 6), (cx + 18, yb + 4), (cx + 24, yb - 2)], sw * 0.92)
    elif ch == "ρ":
        sc.circle_outline(cx + 2, yb - xh * 0.5, 17.0, 19.0, sw * 0.92, start_deg=0, end_deg=355)
        sc.polyline([(cx - 15, yb - xh * 0.45), (cx - 20, desc + 10)], sw * 0.92)
    elif ch == "σ":
        sc.circle_outline(cx - 4, yb - xh * 0.5, 19.0, 20.0, sw * 0.92)
        sc.polyline([(cx + 2, top_x + 4), (cx + 28, top_x + 2)], sw * 0.92)
    elif ch == "τ":
        sc.polyline([(cx - 22, top_x + 4), (cx + 22, top_x + 2)], sw * 0.94)
        sc.bezier([(cx, top_x + 4), (cx - 2, yb - 4), (cx + 6, yb + 6), (cx + 16, yb - 2)], sw * 0.94)
    elif ch == "φ":
        sc.circle_outline(cx, yb - xh * 0.5, 21.0, 19.0, sw * 0.92)
        sc.polyline([(cx, top_c + 18), (cx, desc + 10)], sw * 0.92)
    elif ch == "ψ":
        sc.bezier([(cx - 24, top_x), (cx - 24, yb + 12), (cx + 24, yb + 12), (cx + 24, top_x)], sw * 0.92)
        sc.polyline([(cx, top_c + 10), (cx, desc + 10)], sw * 0.92)
    elif ch == "ω":
        sc.bezier([(cx - 24, top_x + 2), (cx - 28, yb + 10), (cx - 2, yb + 8), (cx, mid_y + 6)], sw * 0.92)
        sc.bezier([(cx, mid_y + 6), (cx + 2, yb + 8), (cx + 28, yb + 10), (cx + 24, top_x + 2)], sw * 0.92)
    elif ch == "Δ":
        sc.polyline([(cx, top_c + 2), (cx - 32, yb), (cx + 32, yb), (cx, top_c + 2)], sw)
    elif ch == "Σ":
        sc.polyline(
            [
                (cx + 26, top_c + 2),
                (cx - 26, top_c + 2),
                (cx + 6, (top_c + yb) / 2.0),
                (cx - 26, yb),
                (cx + 26, yb),
            ],
            sw,
        )
    elif ch == "Φ":
        sc.circle_outline(cx, (top_c + yb) / 2.0, 24.0, 26.0, sw * 0.94)
        sc.polyline([(cx, top_c - 4), (cx, yb + 4)], sw * 0.94)
    elif ch == "Ψ":
        sc.bezier([(cx - 28, top_c + 8), (cx - 28, mid_y + 22), (cx + 28, mid_y + 22), (cx + 28, top_c + 8)], sw * 0.94)
        sc.polyline([(cx, top_c), (cx, yb + 2)], sw * 0.94)
    elif ch == "Ω":
        sc.circle_outline(cx, (top_c + yb) / 2.0 - 2, 26.0, 32.0, sw * 0.95, start_deg=128, end_deg=412)
        sc.polyline([(cx - 34, yb), (cx - 14, yb)], sw * 0.95)
        sc.polyline([(cx + 14, yb), (cx + 34, yb)], sw * 0.95)
    else:
        return None

    return sc.to_image()


def _apply_elastic_displacement(
    arr: np.ndarray,
    rng: random.Random,
    y_base: float,
    amplitude: float,
) -> np.ndarray:
    """Aplica deformacao elastica suave de baixa frequencia via cv2.remap (grid 3x3)."""
    h, w = arr.shape
    grid_x = rng.uniform(-amplitude, amplitude)
    ctrl_dx = np.array(
        [[rng.uniform(-amplitude, amplitude) for _ in range(3)] for _ in range(3)],
        dtype=np.float32,
    )
    ctrl_dy = np.array(
        [[rng.uniform(-amplitude, amplitude) for _ in range(3)] for _ in range(3)],
        dtype=np.float32,
    )
    # Suaviza deslocamento vertical na linha de base para preservar alinhamento exato
    ctrl_dx[1, 1] = grid_x * 0.5
    ctrl_dy[2, :] *= 0.28

    dx = cv2.resize(ctrl_dx, (w, h), interpolation=cv2.INTER_CUBIC)
    dy = cv2.resize(ctrl_dy, (w, h), interpolation=cv2.INTER_CUBIC)

    yy, xx = np.indices((h, w), dtype=np.float32)
    # Atenua levemente deformacao vertical proxima a y_base
    dist_base = np.clip(np.abs(yy - float(y_base)) / 48.0, 0.25, 1.0)
    dy = dy * dist_base

    map_x = (xx + dx).astype(np.float32)
    map_y = (yy + dy).astype(np.float32)
    return cv2.remap(
        arr,
        map_x,
        map_y,
        interpolation=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def _apply_organic_variation(
    mask_l: Image.Image,
    y_base: float,
    rng: random.Random,
    var_idx: int,
    n_vars: int,
    *,
    stretch_y: float = 1.0,
    attempt: int = 0,
) -> tuple[np.ndarray, float]:
    """Aplica micro-rotacao, cisalhamento, deformacao elastica suave e pressao de tinta."""
    # Espalha angulos/cisalhamentos entre variacoes para garantir diversidade real
    spread = (var_idx - (n_vars - 1) / 2.0) / max(1.0, n_vars / 2.0)
    angle = spread * 1.4 + rng.uniform(-1.55, 1.55) + attempt * 0.17
    angle = max(-3.0, min(3.0, angle))
    shear = -spread * 0.022 + rng.uniform(-0.032, 0.032) + attempt * 0.003
    shear = max(-0.06, min(0.06, shear))
    scale_x = rng.uniform(0.955, 1.045)
    scale_y = rng.uniform(0.96, 1.04) * stretch_y

    w, h = mask_l.size
    cx, cy = w / 2.0, y_base

    a = 1.0 / scale_x
    b = -shear / scale_x
    c = cx - a * cx - b * cy
    d = 0.0
    e = 1.0 / scale_y
    f = cy - d * cx - e * cy

    transformed = mask_l.transform(
        (w, h),
        Image.Transform.AFFINE,
        (a, b, c, d, e, f),
        resample=Image.Resampling.BICUBIC,
    )
    rotated = transformed.rotate(
        angle,
        resample=Image.Resampling.BICUBIC,
        center=(cx, cy),
    )

    arr = np.asarray(rotated, dtype=np.uint8)
    # Deformacao elastica suave de baixa frequencia
    amp = rng.uniform(0.85, 1.65)
    arr = _apply_elastic_displacement(arr, rng, y_base=y_base, amplitude=amp)

    # Leve suavizacao e variacao de pressao de tinta
    if rng.random() < 0.55:
        arr = np.asarray(
            Image.fromarray(arr, mode="L").filter(ImageFilter.GaussianBlur(radius=0.32)),
            dtype=np.uint8,
        )

    arr_f = arr.astype(np.float32) / 255.0
    gamma = rng.uniform(0.84, 1.12)
    arr_f = np.power(np.clip(arr_f, 0.0, 1.0), gamma)

    # Gradiente sutil de pressao da caneta ao longo da largura
    grad_dir = rng.uniform(-0.06, 0.06)
    x_grad = np.linspace(1.0 - grad_dir, 1.0 + grad_dir, w, dtype=np.float32)[None, :]
    arr_out = np.clip(arr_f * x_grad * 252.0, 0.0, 255.0).astype(np.uint8)
    arr_out[arr_out < 12] = 0

    ys, xs = np.nonzero(arr_out > 0)
    if ys.size == 0 or xs.size == 0:
        raise ValueError("Glifo sintetico resultou em mascara vazia.")

    pad = 2
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)
    y1 = min(h, int(ys.max()) + 1 + pad)

    cropped_alpha = arr_out[y0:y1, x0:x1]
    baseline_offset = round(float(y_base - y0), 2)
    return cropped_alpha, baseline_offset


def _encode_optimized_la_png(alpha: np.ndarray) -> bytes:
    """Codifica canal alfa como PNG LA (2 canais, lossless, leve e compativel com RGBA)."""
    la = np.zeros((alpha.shape[0], alpha.shape[1], 2), dtype=np.uint8)
    la[:, :, 1] = alpha
    buf = io.BytesIO()
    Image.fromarray(la, mode="LA").save(
        buf,
        format="PNG",
        optimize=True,
        compress_level=9,
    )
    return buf.getvalue()


def _variation_count_for_char(ch: str) -> int:
    if ch in _ASCII_LETTERS_DIGITS or ch in _LATIN_ACCENTS:
        return 5
    if ch in _CYRILLIC_LETTERS:
        return 4
    if ch in _RARE_SINGLE_VAR:
        return 1
    return 2


def _build_charset() -> list[str]:
    chars = list(
        dict.fromkeys(
            CARACTERES_TEXTO_DEMO + CARACTERES_MATEMATICA + OPERADORES_MAT_EXTRAS
        )
    )
    chars = [ch for ch in chars if ch != FORBIDDEN_MISSING_CHAR]
    if FORBIDDEN_MISSING_CHAR in chars:
        raise AssertionError("U+00A5 ('¥') nao pode estar presente no demo_profile.")
    return chars


def generate_demo_profile(
    output_dir: Path | None = None,
    *,
    seed: int = DEFAULT_SEED,
    font_path: Path | None = None,
    ofl_path: Path | None = None,
) -> dict[str, Any]:
    out_root = output_dir.resolve() if output_dir is not None else (ROOT_DIR / "assets" / "demo_profile")
    chars = _build_charset()
    rng = random.Random(seed)

    with tempfile.TemporaryDirectory(prefix="handwrite_caveat_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        if font_path is not None:
            ttf_path = font_path.resolve()
        else:
            ttf_path = tmp_dir / "Caveat[wght].ttf"
            _download_file(CAVEAT_TTF_URL, ttf_path)

        if ofl_path is not None:
            lic_path = ofl_path.resolve()
        else:
            lic_path = tmp_dir / "OFL.txt"
            _download_file(CAVEAT_OFL_URL, lic_path)

        font_version = _extract_ttf_version(ttf_path)
        cmap = _extract_ttf_cmap(ttf_path)
        metrics = _calibrate_metrics(ttf_path)

        staging_dir = tmp_dir / "staging_demo_profile"
        staging_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(lic_path, staging_dir / "OFL.txt")

        glifos_meta: dict[str, list[dict[str, Any]]] = {}
        from_font = 0
        from_proc = 0

        for ch in chars:
            n_vars = _variation_count_for_char(ch)
            unicode_code = f"U+{ord(ch):04X}"
            char_dir = staging_dir / unicode_code
            char_dir.mkdir(parents=True, exist_ok=True)

            alinhamento = "centro" if ch in SIMBOLOS_ALINHAMENTO_CENTRO else "base"
            is_delim_2l = ch in DELIMITADORES_2L
            is_tall_op = ch in OPERADORES_ALTOS
            render_ch = _DELIMITADOR_BASE[ch] if is_delim_2l else ch
            in_cmap = ord(render_ch) in cmap

            if in_cmap and not (ch in ("²", "³")):
                from_font += 1
            else:
                from_proc += 1

            seen_hashes: set[str] = set()
            itens: list[dict[str, Any]] = []
            for var_idx in range(n_vars):
                for attempt in range(8):
                    weight = 500.0 + rng.uniform(-25.0, 30.0)
                    if is_delim_2l and ord(render_ch) in cmap:
                        fsize = int(round(metrics["base_size"] * 1.24 + rng.randint(-2, 2)))
                        mask = _render_raw_char(ttf_path, render_ch, fsize, weight)
                        stretch_y = 1.28
                    elif is_tall_op and ord(render_ch) in cmap:
                        fsize = int(round(metrics["base_size"] * 1.20 + rng.randint(-2, 2)))
                        mask = _render_raw_char(ttf_path, render_ch, fsize, weight)
                        stretch_y = 1.10
                    elif ord(render_ch) in cmap and ch not in ("²", "³"):
                        fsize = int(round(metrics["base_size"] + rng.randint(-2, 2)))
                        mask = _render_raw_char(ttf_path, render_ch, fsize, weight)
                        stretch_y = 1.0
                    else:
                        proc = _draw_procedural_glyph(ch, metrics, ttf_path, weight, rng)
                        if proc is None:
                            raise RuntimeError(
                                f"Caractere {ch!r} ({unicode_code}) ausente na Caveat e sem gerador procedural."
                            )
                        mask = proc
                        stretch_y = 1.0

                    alpha, bo = _apply_organic_variation(
                        mask,
                        CANVAS_Y_BASE,
                        rng,
                        var_idx,
                        n_vars,
                        stretch_y=stretch_y,
                        attempt=attempt,
                    )
                    png_bytes = _encode_optimized_la_png(alpha)
                    digest = hashlib.sha256(png_bytes).hexdigest()
                    if digest not in seen_hashes:
                        seen_hashes.add(digest)
                        break
                else:
                    raise RuntimeError(
                        f"Nao foi possivel gerar variacao unica para {ch!r} ({unicode_code}) var {var_idx}."
                    )

                gh, gw = alpha.shape
                if alinhamento == "centro":
                    bo = round(gh / 2.0, 2)

                rel_file = f"{unicode_code}/{var_idx}.png"
                (staging_dir / rel_file).write_bytes(png_bytes)
                itens.append(
                    {
                        "variacao": var_idx,
                        "unicode": unicode_code,
                        "arquivo": rel_file,
                        "largura": int(gw),
                        "altura": int(gh),
                        "baseline_offset": bo,
                        "alinhamento": alinhamento,
                    }
                )
            glifos_meta[ch] = itens

        metadados: dict[str, Any] = {
            "version": 1,
            "nome": "Demo",
            "readonly": True,
            "sintetico": True,
            "font_source": "Caveat (SIL OFL 1.1)",
            "font_version": font_version,
            "canonical_size_px": [2480, 3508],
            "cell_height_px": 195.0,
            "glifos": glifos_meta,
        }
        (staging_dir / "metadados.json").write_text(
            json.dumps(metadados, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # Substitui o diretorio de destino apenas apos geracao 100% bem-sucedida
        out_root.mkdir(parents=True, exist_ok=True)
        for existing in list(out_root.iterdir()):
            if existing.is_dir():
                shutil.rmtree(existing)
            else:
                existing.unlink()
        for item in staging_dir.iterdir():
            dest = out_root / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)

    total_vars = sum(len(v) for v in glifos_meta.values())
    total_bytes = sum(p.stat().st_size for p in out_root.rglob("*") if p.is_file())
    summary = {
        "font_version": font_version,
        "chars": len(glifos_meta),
        "variations": total_vars,
        "from_font": from_font,
        "from_procedural": from_proc,
        "size_mb": round(total_bytes / (1024.0 * 1024.0), 3),
        "metrics": metrics,
        "yen_present": FORBIDDEN_MISSING_CHAR in glifos_meta,
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera perfil Demo usando Caveat (SIL OFL 1.1).")
    parser.add_argument("--output-dir", type=Path, default=ROOT_DIR / "assets" / "demo_profile")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--font-path", type=Path, default=None)
    parser.add_argument("--ofl-path", type=Path, default=None)
    args = parser.parse_args()

    summary = generate_demo_profile(
        output_dir=args.output_dir,
        seed=args.seed,
        font_path=args.font_path,
        ofl_path=args.ofl_path,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
