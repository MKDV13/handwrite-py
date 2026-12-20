"""Gera o perfil sintetico embutido 'Demo' em assets/demo_profile/."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.pdfbase.ttfonts import TTFont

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

_HAND_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoepr.ttf",
    r"C:\Windows\Fonts\Inkfree.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
)

_MATH_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\seguisym.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
)

_TEXT_FALLBACK_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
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
SIMBOLOS_DEMO_EXTRAS = "ªº&#*@"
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


def _carregar_fonte(candidatas: tuple[str, ...]) -> tuple[str, dict[int, int] | None]:
    """Seleciona a primeira fonte TTF disponivel no sistema e seu cmap."""
    for idx, caminho in enumerate(candidatas):
        if ("/" in caminho or "\\" in caminho) and not Path(caminho).is_file():
            continue
        try:
            tt = TTFont(f"_demo_font_{idx}", caminho)
            cmap = getattr(getattr(tt, "face", None), "charToGlyph", None)
            # Valida tambem carregamento via Pillow
            ImageFont.truetype(caminho, 48)
            return caminho, cmap
        except Exception:
            continue
    raise RuntimeError("Nenhuma fonte TTF adequada encontrada para gerar o perfil Demo.")


def _tem_glifo(cmap: dict[int, int] | None, ch: str) -> bool:
    if cmap is None:
        return True
    return cmap.get(ord(ch), 0) != 0


def _aplicar_variacao_organica(
    mask_l: Image.Image,
    y_base: float,
    rng: random.Random,
    *,
    stretch_y: float = 1.0,
) -> tuple[np.ndarray, float]:
    """Aplica micro-rotacao, cisalhamento e pressao organica, retornando alpha e baseline."""
    scale_x = rng.uniform(0.96, 1.04)
    scale_y = rng.uniform(0.96, 1.04) * stretch_y
    shear = rng.uniform(-0.04, 0.04)
    angle = rng.uniform(-1.8, 1.8)

    w, h = mask_l.size
    cx, cy = w / 2.0, y_base

    # Mapeamento inverso afim em torno de (cx, y_base)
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

    arr = np.asarray(rotated, dtype=np.float32) / 255.0
    # Leve suavizacao e curva de pressao de caneta
    if rng.random() < 0.6:
        arr = np.asarray(
            Image.fromarray((arr * 255.0).astype(np.uint8), mode="L").filter(
                ImageFilter.GaussianBlur(radius=0.35)
            ),
            dtype=np.float32,
        ) / 255.0
    gamma = rng.uniform(0.86, 1.04)
    arr = np.clip(np.power(arr, gamma) * 250.0, 0.0, 255.0).astype(np.uint8)
    arr[arr < 12] = 0

    ys, xs = np.nonzero(arr > 0)
    if ys.size == 0 or xs.size == 0:
        raise ValueError("Glifo sintetico resultou em mascara vazia.")

    pad = 2
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)
    y1 = min(h, int(ys.max()) + 1 + pad)

    cropped_alpha = arr[y0:y1, x0:x1]
    baseline_offset = round(float(y_base - y0), 2)
    return cropped_alpha, baseline_offset


def _desenhar_seta_vetor(rng: random.Random) -> tuple[np.ndarray, float]:
    """Desenha seta combinante '\u20d7' sintetica leve para vetores."""
    w, h = 64, 28
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    y_mid = h * 0.52 + rng.uniform(-1.0, 1.0)
    x_start = 8.0 + rng.uniform(-1.5, 1.5)
    x_end = w - 9.0 + rng.uniform(-1.5, 1.5)
    tilt = rng.uniform(-1.0, 1.0)
    stroke = 4
    draw.line([(x_start, y_mid), (x_end, y_mid + tilt)], fill=245, width=stroke)
    draw.line(
        [(x_end - 9, y_mid + tilt - 6), (x_end, y_mid + tilt), (x_end - 9, y_mid + tilt + 6)],
        fill=245,
        width=stroke,
    )
    arr = np.asarray(img, dtype=np.uint8)
    ys, xs = np.nonzero(arr > 0)
    pad = 2
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)
    y1 = min(h, int(ys.max()) + 1 + pad)
    cropped = arr[y0:y1, x0:x1]
    return cropped, round(float(cropped.shape[0]), 2)


def _renderizar_glifo_sintetico(
    ch: str,
    var_idx: int,
    hand_font_path: str,
    hand_cmap: dict[int, int] | None,
    text_fallback_path: str,
    text_fallback_cmap: dict[int, int] | None,
    math_font_path: str,
    math_cmap: dict[int, int] | None,
    rng: random.Random,
) -> tuple[Image.Image, float, str]:
    """Gera um glifo RGBA sintetico e retorna (imagem_rgba, baseline_offset, alinhamento)."""
    if ch == "\u20d7":
        alpha, bo = _desenhar_seta_vetor(rng)
        rgba = np.zeros((alpha.shape[0], alpha.shape[1], 4), dtype=np.uint8)
        rgba[:, :, 3] = alpha
        return Image.fromarray(rgba, mode="RGBA"), bo, "base"

    alinhamento = "centro" if ch in SIMBOLOS_ALINHAMENTO_CENTRO else "base"

    if ch in DELIMITADORES_2L:
        char_render = _DELIMITADOR_BASE[ch]
        fonte_path = hand_font_path if _tem_glifo(hand_cmap, char_render) else math_font_path
        font_size = 128 + rng.randint(-3, 3)
        stretch_y = 1.28
    elif ch in OPERADORES_ALTOS:
        char_render = ch
        fonte_path = math_font_path if _tem_glifo(math_cmap, ch) else hand_font_path
        font_size = 126 + rng.randint(-3, 3)
        stretch_y = 1.08
    else:
        char_render = ch
        if ch in CARACTERES_TEXTO_DEMO:
            if _tem_glifo(hand_cmap, ch):
                fonte_path = hand_font_path
                font_size = 104 + rng.randint(-3, 3)
            elif _tem_glifo(text_fallback_cmap, ch):
                fonte_path = text_fallback_path
                font_size = 104 + rng.randint(-3, 3)
            else:
                fonte_path = math_font_path
                font_size = 108 + rng.randint(-3, 3)
        elif _tem_glifo(hand_cmap, ch) and ch not in {"√", "∂", "∇", "ℝ", "ℕ", "ℤ", "→", "⇒"}:
            fonte_path = hand_font_path
            font_size = 104 + rng.randint(-3, 3)
        else:
            fonte_path = math_font_path
            font_size = 108 + rng.randint(-3, 3)
        stretch_y = 1.0

    pil_font = ImageFont.truetype(fonte_path, font_size)
    canvas_w, canvas_h = 280, 280
    cx = canvas_w / 2.0
    y_base = 175.0
    mask = Image.new("L", (canvas_w, canvas_h), 0)
    draw = ImageDraw.Draw(mask)
    draw.text((cx, y_base), char_render, font=pil_font, fill=255, anchor="ls")

    alpha, baseline_offset = _aplicar_variacao_organica(
        mask,
        y_base,
        rng,
        stretch_y=stretch_y,
    )
    gh, gw = alpha.shape
    if alinhamento == "centro":
        baseline_offset = round(gh / 2.0, 2)

    rgba = np.zeros((gh, gw, 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA"), baseline_offset, alinhamento


def gerar_demo_profile(
    saida_dir: str | Path | None = None,
    variacoes: int = 2,
    seed: int = 2026,
) -> dict[str, Any]:
    """Gera perfil sintetico Demo em assets/demo_profile/ usando fontes do sistema."""
    out_root = Path(saida_dir) if saida_dir is not None else (ROOT_DIR / "assets" / "demo_profile")
    out_root.mkdir(parents=True, exist_ok=True)

    hand_font_path, hand_cmap = _carregar_fonte(_HAND_FONT_CANDIDATES)
    text_fallback_path, text_fallback_cmap = _carregar_fonte(_TEXT_FALLBACK_CANDIDATES)
    math_font_path, math_cmap = _carregar_fonte(_MATH_FONT_CANDIDATES)

    chars_unicos = list(
        dict.fromkeys(CARACTERES_TEXTO_DEMO + CARACTERES_MATEMATICA)
    )
    rng = random.Random(seed)

    glifos_meta: dict[str, list[dict[str, Any]]] = {}
    for ch in chars_unicos:
        unicode_code = f"U+{ord(ch):04X}"
        char_dir = out_root / unicode_code
        char_dir.mkdir(parents=True, exist_ok=True)
        itens: list[dict[str, Any]] = []

        for var_idx in range(variacoes):
            img_rgba, bo, alinhamento = _renderizar_glifo_sintetico(
                ch=ch,
                var_idx=var_idx,
                hand_font_path=hand_font_path,
                hand_cmap=hand_cmap,
                text_fallback_path=text_fallback_path,
                text_fallback_cmap=text_fallback_cmap,
                math_font_path=math_font_path,
                math_cmap=math_cmap,
                rng=rng,
            )
            rel_file = f"{unicode_code}/{var_idx}.png"
            img_rgba.save(out_root / rel_file, format="PNG", optimize=True)
            itens.append(
                {
                    "variacao": var_idx,
                    "unicode": unicode_code,
                    "arquivo": rel_file,
                    "largura": int(img_rgba.width),
                    "altura": int(img_rgba.height),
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
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": glifos_meta,
    }
    (out_root / "metadados.json").write_text(
        json.dumps(metadados, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return metadados


if __name__ == "__main__":
    meta = gerar_demo_profile()
    total_vars = sum(len(v) for v in meta["glifos"].values())
    print(f"Demo gerado: {len(meta['glifos'])} caracteres, {total_vars} variacoes.")
