"""Gerador de folha-guia A4 para coleta de caligrafia (PT-BR, EN, ES, RU, FR e Matematica)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

CARACTERES_PTBR = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "áàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ"
    ".,;:!?()-/\"'"
    "ªº&#*@"
)
CARACTERES_PT = CARACTERES_PTBR

CARACTERES_EN = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    ".,;:!?()-/\"'"
    "&#*@"
)

CARACTERES_ES = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "áéíóúüñÁÉÍÓÚÜÑ"
    ".,;:!?¿¡()-/\"'"
    "ªº&#*@"
)

CARACTERES_RU = (
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
    "0123456789"
    ".,;:!?()-/\"'"
    "&#*@"
)

CARACTERES_FR = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "àâæçéèêëîïôœùûüÿ"
    "ÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ"
    ".,;:!?()-/\"'"
    "«»€’&#*@"
)

DELIMITADORES_2L = "\uE001\uE002\uE003\uE004\uE005\uE006\uE007"
OPERADORES_ALTOS = frozenset({"∫", "∬", "∭", "∮", "∑", "∏"})
SIMBOLOS_ALINHAMENTO_CENTRO = OPERADORES_ALTOS | frozenset(DELIMITADORES_2L)

_ROTULOS_DELIMITADORES_2L: dict[str, str] = {
    "\uE001": "2L (",
    "\uE002": "2L )",
    "\uE003": "2L [",
    "\uE004": "2L ]",
    "\uE005": "2L {",
    "\uE006": "2L }",
    "\uE007": "2L |",
}

CARACTERES_MATEMATICA = (
    "+=±×·÷<>≤≥≠≈≡∝°"
    "[]{}|%"
    "∂∇∫∬∭∮∑∏√∞→⇒\u20d7"
    "ℝℕℤ∈∪∩"
    "αβγδεηθλμνπρστφψω"
    "ΔΣΦΨΩ"
    + DELIMITADORES_2L
)

CARACTERES_ALL_V1 = "".join(
    dict.fromkeys(
        CARACTERES_PTBR
        + CARACTERES_EN
        + CARACTERES_ES
        + CARACTERES_RU
        + CARACTERES_MATEMATICA
    )
)

CARACTERES_ALL = "".join(
    dict.fromkeys(
        CARACTERES_PTBR
        + CARACTERES_EN
        + CARACTERES_ES
        + CARACTERES_RU
        + CARACTERES_FR
        + CARACTERES_MATEMATICA
    )
)

_LEGACY_SHEET_CHARSETS: dict[str, str] = {
    "all_v1": CARACTERES_ALL_V1,
}

TIPOS_FOLHA: dict[str, str] = {
    "texto": CARACTERES_PTBR,
    "pt": CARACTERES_PTBR,
    "en": CARACTERES_EN,
    "es": CARACTERES_ES,
    "ru": CARACTERES_RU,
    "fr": CARACTERES_FR,
    "matematica": CARACTERES_MATEMATICA,
    "math": CARACTERES_MATEMATICA,
    "all": CARACTERES_ALL,
}

_TITULOS_TIPO_FOLHA: dict[str, str] = {
    "texto": "PT-BR",
    "pt": "PT-BR",
    "en": "EN",
    "es": "ES",
    "ru": "RU",
    "fr": "FR",
    "matematica": "Matematica/Fisica",
    "math": "Matematica/Fisica",
    "all": "Completo (PT/EN/ES/RU/FR + Mat)",
    "all_v1": "Completo v1.0 (PT/EN/ES/RU + Mat)",
}

_FONTES_UNICODE_CANDIDATAS = (
    r"C:\Windows\Fonts\seguisym.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
)
_UNICODE_FONT_NAME = "HandwriteUnicode"
_UNICODE_FONT_CACHE: tuple[str, dict[int, int] | None] | None = None

_FONTES_TEXTO_UNICODE_CANDIDATAS = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    r"C:\Windows\Fonts\seguisym.ttf",
)
_UNICODE_TEXT_FONT_NAME = "HandwriteUnicodeText"
_UNICODE_TEXT_FONT_CACHE: tuple[str, dict[int, int] | None] | None = None

_NOMES_FALLBACK_MATEMATICA: dict[str, str] = {
    "±": "+/-",
    "×": "x",
    "·": "cdot",
    "÷": "div",
    "≤": "<=",
    "≥": ">=",
    "≠": "!=",
    "≈": "approx",
    "≡": "equiv",
    "∝": "propto",
    "°": "deg",
    "∂": "partial",
    "∇": "nabla",
    "∫": "int",
    "∬": "iint",
    "∭": "iiint",
    "∮": "oint",
    "∑": "sum",
    "∏": "prod",
    "√": "sqrt",
    "∞": "infty",
    "→": "->",
    "⇒": "=>",
    "\u20d7": "vec ->",
    "ℝ": "R_real",
    "ℕ": "N_nat",
    "ℤ": "Z_int",
    "∈": "in",
    "∪": "cup",
    "∩": "cap",
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "η": "eta",
    "θ": "theta",
    "λ": "lambda",
    "μ": "mu",
    "ν": "nu",
    "π": "pi",
    "ρ": "rho",
    "σ": "sigma",
    "τ": "tau",
    "φ": "phi",
    "ψ": "psi",
    "ω": "omega",
    "Δ": "Delta",
    "Σ": "Sigma",
    "Φ": "Phi",
    "Ψ": "Psi",
    "Ω": "Omega",
    **_ROTULOS_DELIMITADORES_2L,
}

PAGE_W_MM = 210.0
PAGE_H_MM = 297.0
CANONICAL_SIZE_PX = [2480, 3508]

FIDUCIAL_SIZE_MM = 10.0
FIDUCIALS_MM = {
    "size_mm": FIDUCIAL_SIZE_MM,
    "top_left": [15.0, 15.0],
    "top_right": [195.0, 15.0],
    "bottom_right": [195.0, 282.0],
    "bottom_left": [15.0, 282.0],
}

OMR_SHEET_TYPES: dict[int, str] = {
    1: "pt-BR",
    2: "en",
    3: "es",
    4: "ru",
    5: "matematica",
    6: "all_v1",
    7: "fr",
    8: "all",
}
_OMR_TYPE_TO_CODE: dict[str, int] = {
    "pt": 1,
    "pt-br": 1,
    "pt_br": 1,
    "texto": 1,
    "en": 2,
    "es": 3,
    "ru": 4,
    "matematica": 5,
    "math": 5,
    "all_v1": 6,
    "all-v1": 6,
    "fr": 7,
    "fr-fr": 7,
    "fr_fr": 7,
    "all": 8,
}

OMR_TOTAL_CELLS = 14  # [cal_black=1] + 4(type) + 4(page) + 4(checksum) + [cal_white=0]
OMR_CELL_SIZE_MM = 4.5
OMR_CELL_GAP_MM = 1.5
OMR_TOP_MM = 9.5
OMR_QUIET_ZONE_MM = 1.5
OMR_BAR_WIDTH_MM = (
    OMR_TOTAL_CELLS * OMR_CELL_SIZE_MM + (OMR_TOTAL_CELLS - 1) * OMR_CELL_GAP_MM
)
OMR_LEFT_MM = (PAGE_W_MM - OMR_BAR_WIDTH_MM) / 2.0
OMR_CHECKSUM_MASK = 0xA

COLS = 9
ROWS = 12
GRID_LEFT_MM = 22.0
CELL_W_MM = 16.0
GAP_X_MM = 2.75
GRID_TOP_MM = 23.0
LABEL_H_MM = 3.4
CELL_H_MM = 16.5
GAP_Y_MM = 1.1
BASELINE_RATIO = 0.72
BASELINE_RATIO_CENTRO = 0.50
GUIDE_COLOR_RGB = (0.776, 0.910, 0.969)
SECONDARY_GUIDES_BASE = (0.24, 0.42, 0.92)
SECONDARY_GUIDES_CENTRO = (0.12, 0.88)

ROWS_MATEMATICA = 12
GRID_TOP_MATEMATICA_MM = 23.0
LABEL_H_MATEMATICA_MM = 3.7
CELL_H_MATEMATICA_MM = 16.0
GAP_Y_MATEMATICA_MM = 1.3


def _y_mm_to_pt(y_mm: float) -> float:
    """Converte coordenada Y em mm (origem no topo) para pontos PDF (origem na base)."""
    return (PAGE_H_MM - y_mm) * mm


def _desenhar_fiduciais(pdf: Canvas) -> None:
    """Desenha os 4 marcadores fiduciais quadrados pretos nos cantos da pagina."""
    half = FIDUCIAL_SIZE_MM / 2.0
    size_pt = FIDUCIAL_SIZE_MM * mm
    pdf.setFillColorRGB(0.0, 0.0, 0.0)
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        cx, cy = FIDUCIALS_MM[key]
        x_pt = (cx - half) * mm
        y_bottom_pt = _y_mm_to_pt(cy + half)
        pdf.rect(x_pt, y_bottom_pt, size_pt, size_pt, stroke=0, fill=1)


def _obter_fonte_por_candidatas(
    font_name: str,
    candidatas: tuple[str, ...],
) -> tuple[str, dict[int, int] | None]:
    """Registra e retorna a primeira fonte TrueType disponivel e seu cmap."""
    if font_name in pdfmetrics.getRegisteredFontNames():
        font_obj = pdfmetrics.getFont(font_name)
        cmap = getattr(getattr(font_obj, "face", None), "charToGlyph", None)
        return (font_name, cmap)

    for caminho in candidatas:
        if ("/" in caminho or "\\" in caminho) and not Path(caminho).is_file():
            continue
        try:
            ttfont = TTFont(font_name, caminho)
            pdfmetrics.registerFont(ttfont)
            cmap = getattr(getattr(ttfont, "face", None), "charToGlyph", None)
            return (font_name, cmap)
        except Exception:
            continue

    return ("Helvetica", None)


def _obter_fonte_unicode() -> tuple[str, dict[int, int] | None]:
    """Registra e retorna uma fonte TrueType Unicode (prioridade matematica) e seu cmap."""
    global _UNICODE_FONT_CACHE
    if _UNICODE_FONT_CACHE is None:
        _UNICODE_FONT_CACHE = _obter_fonte_por_candidatas(
            _UNICODE_FONT_NAME,
            _FONTES_UNICODE_CANDIDATAS,
        )
    return _UNICODE_FONT_CACHE


def _obter_fonte_texto_unicode() -> tuple[str, dict[int, int] | None]:
    """Registra e retorna uma fonte TrueType Unicode para textos (cirilico/latim) e seu cmap."""
    global _UNICODE_TEXT_FONT_CACHE
    if _UNICODE_TEXT_FONT_CACHE is None:
        _UNICODE_TEXT_FONT_CACHE = _obter_fonte_por_candidatas(
            _UNICODE_TEXT_FONT_NAME,
            _FONTES_TEXTO_UNICODE_CANDIDATAS,
        )
    return _UNICODE_TEXT_FONT_CACHE


def _rotulo_celula(char: str, cmap: dict[int, int] | None) -> str:
    """Retorna o rotulo legivel da celula, usando fallback se o glifo faltar na fonte."""
    if char in _ROTULOS_DELIMITADORES_2L:
        return _ROTULOS_DELIMITADORES_2L[char]

    if char == "\u20d7":
        if cmap is not None and cmap.get(ord("→"), 0) != 0:
            return "vec →"
        return "vec ->"

    if cmap is not None:
        if cmap.get(ord(char), 0) != 0:
            return char
        return _NOMES_FALLBACK_MATEMATICA.get(char, f"U+{ord(char):04X}")

    if ord(char) <= 255 and (ord(char) >= 32):
        return char
    return _NOMES_FALLBACK_MATEMATICA.get(char, f"U+{ord(char):04X}")


def compute_omr_checksum(sheet_code: int, page_index: int) -> int:
    """Calcula CRC-4 (polinomio x^4+x+1) mascarado com OMR_CHECKSUM_MASK."""
    data8 = ((int(sheet_code) & 0xF) << 4) | (int(page_index) & 0xF)
    crc = 0
    for shift in range(7, -1, -1):
        bit = (data8 >> shift) & 1
        msb = (crc >> 3) & 1
        crc = (crc << 1) & 0xF
        if msb ^ bit:
            crc ^= 0x3
    return crc ^ OMR_CHECKSUM_MASK


def sheet_type_to_omr_code(sheet_type: str) -> int:
    """Converte nome/alias de tipo de folha para o codigo OMR de 4 bits."""
    norm = str(sheet_type or "").strip().lower()
    if norm.startswith(("fr-", "fr_")):
        norm = "fr"
    if norm not in _OMR_TYPE_TO_CODE:
        raise ValueError(f"Tipo de folha sem codigo OMR suportado: {sheet_type!r}")
    return _OMR_TYPE_TO_CODE[norm]


def encode_omr_bits(sheet_type: str, page_index: int) -> list[int]:
    """Codifica tipo da folha e indice de pagina (1..15) em 14 celulas OMR."""
    if not isinstance(page_index, int) or isinstance(page_index, bool) or not (1 <= page_index <= 15):
        raise ValueError(f"Indice de pagina OMR fora do intervalo (1..15): {page_index!r}")
    code = sheet_type_to_omr_code(sheet_type)
    chk = compute_omr_checksum(code, page_index)
    bits = [1]
    for val in (code, page_index, chk):
        for shift in (3, 2, 1, 0):
            bits.append((val >> shift) & 1)
    bits.append(0)
    return bits


def decode_omr_bits(bits: list[int] | tuple[int, ...]) -> dict[str, Any] | None:
    """Decodifica e valida 14 celulas OMR retornando sheet_type e page_index (1..15)."""
    if len(bits) != OMR_TOTAL_CELLS:
        return None
    if any(b not in (0, 1) for b in bits):
        return None
    if bits[0] != 1 or bits[-1] != 0:
        return None

    sheet_code = (bits[1] << 3) | (bits[2] << 2) | (bits[3] << 1) | bits[4]
    page_index = (bits[5] << 3) | (bits[6] << 2) | (bits[7] << 1) | bits[8]
    checksum = (bits[9] << 3) | (bits[10] << 2) | (bits[11] << 1) | bits[12]

    if sheet_code not in OMR_SHEET_TYPES:
        return None
    if not (1 <= page_index <= 15):
        return None
    if checksum != compute_omr_checksum(sheet_code, page_index):
        return None

    return {
        "sheet_type": OMR_SHEET_TYPES[sheet_code],
        "page_index": int(page_index),
    }


def _desenhar_marcador_omr(pdf: Canvas, tipo: str, page_index: int) -> None:
    """Desenha barra binaria OMR de 14 celulas centralizada na margem superior."""
    if page_index < 1 or page_index > 15:
        return
    bits = encode_omr_bits(tipo, page_index)

    qz_x_pt = (OMR_LEFT_MM - OMR_QUIET_ZONE_MM) * mm
    qz_w_pt = (OMR_BAR_WIDTH_MM + 2.0 * OMR_QUIET_ZONE_MM) * mm
    qz_h_pt = (OMR_CELL_SIZE_MM + 2.0 * OMR_QUIET_ZONE_MM) * mm
    qz_y_bottom_pt = _y_mm_to_pt(OMR_TOP_MM + OMR_CELL_SIZE_MM + OMR_QUIET_ZONE_MM)

    pdf.setFillColorRGB(1.0, 1.0, 1.0)
    pdf.rect(qz_x_pt, qz_y_bottom_pt, qz_w_pt, qz_h_pt, stroke=0, fill=1)

    pdf.setStrokeColorRGB(0.88, 0.88, 0.88)
    pdf.setLineWidth(0.35)
    pdf.rect(qz_x_pt, qz_y_bottom_pt, qz_w_pt, qz_h_pt, stroke=1, fill=0)

    cell_pt = OMR_CELL_SIZE_MM * mm
    y_bottom_pt = _y_mm_to_pt(OMR_TOP_MM + OMR_CELL_SIZE_MM)
    pdf.setFillColorRGB(0.0, 0.0, 0.0)
    for idx, bit in enumerate(bits):
        if bit == 1:
            x_mm = OMR_LEFT_MM + idx * (OMR_CELL_SIZE_MM + OMR_CELL_GAP_MM)
            pdf.rect(x_mm * mm, y_bottom_pt, cell_pt, cell_pt, stroke=0, fill=1)


def _desenhar_cabecalho(
    pdf: Canvas,
    page_idx: int,
    num_pages: int,
    tipo: str = "texto",
) -> None:
    """Desenha cabecalho discreto centralizado longe das zonas de silencio dos fiduciais e do OMR."""
    pdf.setFont("Helvetica", 8.5)
    pdf.setFillColorRGB(0.4, 0.4, 0.4)
    titulo_tipo = _TITULOS_TIPO_FOLHA.get(tipo, "PT-BR")
    texto = f"handwrite-py - Folha-guia {titulo_tipo} (Pagina {page_idx + 1}/{num_pages})"
    pdf.drawCentredString((PAGE_W_MM / 2.0) * mm, _y_mm_to_pt(19.2), texto)


def _desenhar_rodape(pdf: Canvas) -> None:
    """Desenha legenda discreta das guias no rodape, fora da grade e dos fiduciais."""
    pdf.setFont("Helvetica", 7.5)
    pdf.setFillColorRGB(0.45, 0.45, 0.45)
    texto = "Guias: linha continua = base/centro  |  tracejadas = topo, altura-x e descendente"
    pdf.drawCentredString((PAGE_W_MM / 2.0) * mm, _y_mm_to_pt(283.5), texto)


def _desenhar_celula(
    pdf: Canvas,
    char: str,
    variacao: int,
    cell_x_mm: float,
    cell_y_mm: float,
    label_font: str = "Helvetica",
    label_cmap: dict[int, int] | None = None,
    cell_h_mm: float = CELL_H_MM,
    baseline_ratio: float = BASELINE_RATIO,
    fallback_font: str | None = None,
    fallback_cmap: dict[int, int] | None = None,
) -> None:
    """Desenha rotulo externo, borda cinza claro e linha de base ciano palida."""
    # Rotulo do caractere fora (acima) da celula de escrita
    font_usada = label_font
    if char in _ROTULOS_DELIMITADORES_2L or char == "\u20d7":
        rotulo = _rotulo_celula(char, label_cmap)
    elif (
        label_cmap is not None
        and label_cmap.get(ord(char), 0) == 0
        and fallback_font is not None
        and fallback_cmap is not None
        and fallback_cmap.get(ord(char), 0) != 0
    ):
        font_usada = fallback_font
        rotulo = char
    elif label_font != "Helvetica" or ord(char) > 255:
        rotulo = _rotulo_celula(char, label_cmap)
    else:
        rotulo = char

    if len(rotulo) >= 6:
        font_size = 5.8
    elif len(rotulo) > 1:
        font_size = 6.5
    else:
        font_size = 8.5

    pdf.setFont(font_usada, font_size)
    pdf.setFillColorRGB(0.27, 0.27, 0.27)
    label_x_pt = (cell_x_mm + CELL_W_MM / 2.0) * mm
    label_y_pt = _y_mm_to_pt(cell_y_mm - 1.2)
    pdf.drawCentredString(label_x_pt, label_y_pt, rotulo)

    # Indicador discreto do numero da variacao fora da celula
    pdf.setFont("Helvetica", 6)
    pdf.setFillColorRGB(0.6, 0.6, 0.6)
    pdf.drawRightString(
        (cell_x_mm + CELL_W_MM - 0.6) * mm,
        _y_mm_to_pt(cell_y_mm - 1.1),
        str(variacao + 1),
    )

    # Borda fina cinza claro
    pdf.setStrokeColorRGB(0.78, 0.78, 0.78)
    pdf.setLineWidth(0.5)
    pdf.rect(
        cell_x_mm * mm,
        _y_mm_to_pt(cell_y_mm + cell_h_mm),
        CELL_W_MM * mm,
        cell_h_mm * mm,
        stroke=1,
        fill=0,
    )

    # Guias secundarias tracejadas (ciano palido) espelhando o Pad Digital
    if math.isclose(baseline_ratio, BASELINE_RATIO_CENTRO, abs_tol=1e-6):
        secondary_ratios: tuple[float, ...] = SECONDARY_GUIDES_CENTRO
    elif math.isclose(baseline_ratio, BASELINE_RATIO, abs_tol=1e-6):
        secondary_ratios = SECONDARY_GUIDES_BASE
    else:
        secondary_ratios = ()

    if secondary_ratios:
        pdf.setStrokeColorRGB(*GUIDE_COLOR_RGB)
        pdf.setLineWidth(0.35)
        pdf.setDash(1.5, 1.5)
        for ratio in secondary_ratios:
            guide_y_mm = cell_y_mm + ratio * cell_h_mm
            pdf.line(
                cell_x_mm * mm,
                _y_mm_to_pt(guide_y_mm),
                (cell_x_mm + CELL_W_MM) * mm,
                _y_mm_to_pt(guide_y_mm),
            )
        pdf.setDash()

    # Linha guia horizontal bem clara (ciano palido)
    baseline_y_mm = cell_y_mm + baseline_ratio * cell_h_mm
    pdf.setStrokeColorRGB(*GUIDE_COLOR_RGB)
    pdf.setLineWidth(0.6)
    pdf.line(
        cell_x_mm * mm,
        _y_mm_to_pt(baseline_y_mm),
        (cell_x_mm + CELL_W_MM) * mm,
        _y_mm_to_pt(baseline_y_mm),
    )


_CANDIDATOS_PRIORIDADE_EXTRAS = (
    "abcdefghijklmnopqrstuvwxyz"
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    "0123456789"
    "ªº&#*@ñ¿¡"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
)


def _selecionar_candidatos_extras(chars_unicos: list[str]) -> list[str]:
    """Seleciona caracteres uteis ordenados por prioridade para variações extras."""
    disponiveis = set(chars_unicos)
    candidatos = [c for c in _CANDIDATOS_PRIORIDADE_EXTRAS if c in disponiveis]
    if candidatos:
        return candidatos
    return list(chars_unicos)


def _preencher_espaco_ocioso_ultima_pagina(
    slots: list[tuple[str, int]],
    chars_unicos: list[str],
    variacoes: int,
    cells_per_page: int,
) -> list[tuple[str, int]]:
    """Preenche espaco ocioso relevante na ultima pagina com variacoes extras balanceadas."""
    if variacoes < 2 or not slots or cells_per_page <= 0:
        return slots

    num_pages = max(1, math.ceil(len(slots) / cells_per_page))
    if num_pages <= 1:
        return slots

    used_last = len(slots) - (num_pages - 1) * cells_per_page
    free_last = cells_per_page - used_last
    if free_last <= 0 or used_last > (cells_per_page // 2):
        return slots

    candidatos = _selecionar_candidatos_extras(chars_unicos)
    if not candidatos:
        return slots

    prox_var = {ch: variacoes for ch in chars_unicos}
    extras: list[tuple[str, int]] = []
    idx = 0
    while len(extras) < free_last:
        ch = candidatos[idx % len(candidatos)]
        var_idx = prox_var.get(ch, variacoes)
        prox_var[ch] = var_idx + 1
        extras.append((ch, var_idx))
        idx += 1

    return slots + extras


def _normalizar_tipo_folha(tipo: str) -> str:
    """Normaliza aliases de tipo de folha preservando nomes canonicos."""
    norm = tipo.strip().lower()
    if norm in ("pt-br", "pt_br"):
        return "pt"
    if norm.startswith(("fr-", "fr_")):
        return "fr"
    if norm == "all-v1":
        return "all_v1"
    return norm


def _preparar_grade_folha(
    tipo: str = "texto",
    variacoes: int = 3,
    caracteres: str | None = None,
) -> tuple[dict[str, Any], list[tuple[str, int]], dict[str, Any]]:
    """Calcula grade, slots e metadados completos de layout para o tipo informado."""
    if variacoes < 1:
        raise ValueError("O numero de variacoes deve ser pelo menos 1.")
    tipo_norm = _normalizar_tipo_folha(tipo)
    if tipo_norm in TIPOS_FOLHA:
        chars_fonte = TIPOS_FOLHA[tipo_norm] if caracteres is None else caracteres
    elif tipo_norm in _LEGACY_SHEET_CHARSETS:
        chars_fonte = (
            _LEGACY_SHEET_CHARSETS[tipo_norm] if caracteres is None else caracteres
        )
    else:
        tipos_validos = ", ".join(repr(k) for k in TIPOS_FOLHA)
        raise ValueError(
            f"Tipo de folha invalido: {tipo!r}. Use um de: {tipos_validos}."
        )
    chars_unicos = list(dict.fromkeys(chars_fonte))
    slots: list[tuple[str, int]] = [
        (ch, v) for ch in chars_unicos for v in range(variacoes)
    ]

    eh_matematica = tipo_norm in ("matematica", "math")
    if eh_matematica:
        rows = ROWS_MATEMATICA
        grid_top_mm = GRID_TOP_MATEMATICA_MM
        label_h_mm = LABEL_H_MATEMATICA_MM
        cell_h_mm = CELL_H_MATEMATICA_MM
        gap_y_mm = GAP_Y_MATEMATICA_MM
    else:
        rows = ROWS
        grid_top_mm = GRID_TOP_MM
        label_h_mm = LABEL_H_MM
        cell_h_mm = CELL_H_MM
        gap_y_mm = GAP_Y_MM

    cells_per_page = COLS * rows
    slots = _preencher_espaco_ocioso_ultima_pagina(
        slots,
        chars_unicos,
        variacoes,
        cells_per_page,
    )
    num_pages = max(1, math.ceil(len(slots) / cells_per_page))

    tl_x, tl_y = FIDUCIALS_MM["top_left"]
    tr_x, _ = FIDUCIALS_MM["top_right"]
    _, bl_y = FIDUCIALS_MM["bottom_left"]
    span_x = tr_x - tl_x
    span_y = bl_y - tl_y

    pitch_x = CELL_W_MM + GAP_X_MM
    pitch_y = label_h_mm + cell_h_mm + gap_y_mm

    cells_meta: list[dict[str, Any]] = []
    for page_idx in range(num_pages):
        start = page_idx * cells_per_page
        end = min(len(slots), start + cells_per_page)
        for local_idx, (ch, var_idx) in enumerate(slots[start:end]):
            row = local_idx // COLS
            col = local_idx % COLS

            cell_x_mm = GRID_LEFT_MM + col * pitch_x
            cell_y_mm = grid_top_mm + row * pitch_y + label_h_mm

            if ch in SIMBOLOS_ALINHAMENTO_CENTRO:
                cell_baseline_ratio = BASELINE_RATIO_CENTRO
                cell_alinhamento = "centro"
            else:
                cell_baseline_ratio = BASELINE_RATIO
                cell_alinhamento = "base"

            cells_meta.append(
                {
                    "page": page_idx,
                    "char": ch,
                    "unicode": f"U+{ord(ch):04X}",
                    "variation": var_idx,
                    "x": round((cell_x_mm - tl_x) / span_x, 6),
                    "y": round((cell_y_mm - tl_y) / span_y, 6),
                    "w": round(CELL_W_MM / span_x, 6),
                    "h": round(cell_h_mm / span_y, 6),
                    "baseline_ratio": cell_baseline_ratio,
                    "baseline_rel": cell_baseline_ratio,
                    "alinhamento": cell_alinhamento,
                }
            )

    layout: dict[str, Any] = {
        "version": 1,
        "tipo": tipo_norm,
        "page_size_mm": [PAGE_W_MM, PAGE_H_MM],
        "canonical_size_px": list(CANONICAL_SIZE_PX),
        "fiducials_mm": FIDUCIALS_MM,
        "variations_per_char": variacoes,
        "num_pages": num_pages,
        "characters": "".join(chars_unicos),
        "cells": cells_meta,
    }
    grid_params = {
        "tipo_norm": tipo_norm,
        "eh_matematica": eh_matematica,
        "chars_unicos": chars_unicos,
        "cells_per_page": cells_per_page,
        "grid_top_mm": grid_top_mm,
        "label_h_mm": label_h_mm,
        "cell_h_mm": cell_h_mm,
        "pitch_x": pitch_x,
        "pitch_y": pitch_y,
    }
    return layout, slots, grid_params


def build_layout_for_sheet_type(
    sheet_type: str,
    variacoes: int = 3,
    caracteres: str | None = None,
) -> dict[str, Any]:
    """Retorna o dicionario de layout completo em memoria para o tipo de folha informado."""
    layout, _, _ = _preparar_grade_folha(
        tipo=sheet_type,
        variacoes=variacoes,
        caracteres=caracteres,
    )
    return layout


def gerar_folha(
    pdf_path: str | Path = "saida/folha_guia.pdf",
    layout_path: str | Path = "saida/layout.json",
    variacoes: int = 3,
    caracteres: str | None = None,
    tipo: str = "texto",
) -> dict[str, Any]:
    """Gera o PDF da folha-guia A4 e o arquivo layout.json correspondente."""
    layout, slots, grid_params = _preparar_grade_folha(
        tipo=tipo,
        variacoes=variacoes,
        caracteres=caracteres,
    )
    tipo_norm = grid_params["tipo_norm"]
    eh_matematica = grid_params["eh_matematica"]
    chars_unicos = grid_params["chars_unicos"]
    cells_per_page = grid_params["cells_per_page"]
    grid_top_mm = grid_params["grid_top_mm"]
    label_h_mm = grid_params["label_h_mm"]
    cell_h_mm = grid_params["cell_h_mm"]
    pitch_x = grid_params["pitch_x"]
    pitch_y = grid_params["pitch_y"]
    num_pages = int(layout["num_pages"])

    pdf_out = Path(pdf_path)
    layout_out = Path(layout_path)
    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    layout_out.parent.mkdir(parents=True, exist_ok=True)

    usa_unicode = (
        eh_matematica
        or tipo_norm in ("ru", "fr", "all")
        or any(ord(c) > 255 or c == "\u20d7" for c in chars_unicos)
    )
    fallback_font: str | None = None
    fallback_cmap: dict[int, int] | None = None
    if usa_unicode:
        if eh_matematica:
            label_font, label_cmap = _obter_fonte_unicode()
            fallback_font, fallback_cmap = _obter_fonte_texto_unicode()
        else:
            label_font, label_cmap = _obter_fonte_texto_unicode()
            fallback_font, fallback_cmap = _obter_fonte_unicode()
    else:
        label_font, label_cmap = "Helvetica", None

    pdf = Canvas(str(pdf_out), pagesize=A4)
    titulo_tipo = _TITULOS_TIPO_FOLHA.get(tipo_norm, "PT-BR")
    pdf.setTitle(f"handwrite-py - Folha-guia {titulo_tipo}")
    emitir_omr = (not isinstance(variacoes, bool)) and variacoes == 3 and caracteres is None

    for page_idx in range(num_pages):
        _desenhar_fiduciais(pdf)
        if emitir_omr:
            _desenhar_marcador_omr(pdf, tipo_norm, page_idx + 1)
        _desenhar_cabecalho(pdf, page_idx, num_pages, tipo=tipo_norm)
        _desenhar_rodape(pdf)

        start = page_idx * cells_per_page
        end = min(len(slots), start + cells_per_page)
        for local_idx, (ch, var_idx) in enumerate(slots[start:end]):
            row = local_idx // COLS
            col = local_idx % COLS

            cell_x_mm = GRID_LEFT_MM + col * pitch_x
            cell_y_mm = grid_top_mm + row * pitch_y + label_h_mm

            if ch in SIMBOLOS_ALINHAMENTO_CENTRO:
                cell_baseline_ratio = BASELINE_RATIO_CENTRO
            else:
                cell_baseline_ratio = BASELINE_RATIO

            _desenhar_celula(
                pdf,
                ch,
                var_idx,
                cell_x_mm,
                cell_y_mm,
                label_font=label_font,
                label_cmap=label_cmap,
                cell_h_mm=cell_h_mm,
                baseline_ratio=cell_baseline_ratio,
                fallback_font=fallback_font,
                fallback_cmap=fallback_cmap,
            )

        pdf.showPage()

    pdf.save()

    layout_out.write_text(
        json.dumps(layout, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return layout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gera folha-guia A4 (PDF) e layout.json para caligrafia."
    )
    parser.add_argument(
        "--tipo",
        choices=list(TIPOS_FOLHA.keys()),
        default="texto",
        help="Conjunto de caracteres da folha: texto/pt (padrao), en, es, ru, fr, matematica/math ou all.",
    )
    parser.add_argument(
        "--pdf",
        default=None,
        help="Caminho do PDF de saida (padrao: saida/folha_guia.pdf ou saida/folha_guia_<tipo>.pdf).",
    )
    parser.add_argument(
        "--layout",
        default=None,
        help="Caminho do JSON de layout (padrao: saida/layout.json ou saida/layout_<tipo>.json).",
    )
    parser.add_argument(
        "--variacoes",
        type=int,
        default=3,
        help="Numero de variacoes por caractere (padrao: 3).",
    )
    args = parser.parse_args(argv)
    if args.tipo == "texto":
        default_pdf = "saida/folha_guia.pdf"
        default_layout = "saida/layout.json"
    elif args.tipo in ("matematica", "math"):
        default_pdf = "saida/folha_guia_matematica.pdf"
        default_layout = "saida/layout_matematica.json"
    else:
        default_pdf = f"saida/folha_guia_{args.tipo}.pdf"
        default_layout = f"saida/layout_{args.tipo}.json"

    pdf_path = args.pdf or default_pdf
    layout_path = args.layout or default_layout
    gerar_folha(
        pdf_path=pdf_path,
        layout_path=layout_path,
        variacoes=args.variacoes,
        tipo=args.tipo,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
