"""Gerador de folha-guia A4 para coleta de caligrafia (PT-BR, EN, ES, RU e Matematica)."""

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

CARACTERES_ALL = "".join(
    dict.fromkeys(
        CARACTERES_PTBR
        + CARACTERES_EN
        + CARACTERES_ES
        + CARACTERES_RU
        + CARACTERES_MATEMATICA
    )
)

TIPOS_FOLHA: dict[str, str] = {
    "texto": CARACTERES_PTBR,
    "pt": CARACTERES_PTBR,
    "en": CARACTERES_EN,
    "es": CARACTERES_ES,
    "ru": CARACTERES_RU,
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
    "matematica": "Matematica/Fisica",
    "math": "Matematica/Fisica",
    "all": "Completo (PT/EN/ES/RU + Mat)",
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


def _desenhar_cabecalho(
    pdf: Canvas,
    page_idx: int,
    num_pages: int,
    tipo: str = "texto",
) -> None:
    """Desenha cabecalho discreto centralizado longe das zonas de silencio dos fiduciais."""
    pdf.setFont("Helvetica", 9)
    pdf.setFillColorRGB(0.4, 0.4, 0.4)
    titulo_tipo = _TITULOS_TIPO_FOLHA.get(tipo, "PT-BR")
    texto = f"handwrite-py - Folha-guia {titulo_tipo} (Pagina {page_idx + 1}/{num_pages})"
    pdf.drawCentredString((PAGE_W_MM / 2.0) * mm, _y_mm_to_pt(16.0), texto)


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

    # Linha guia horizontal bem clara (ciano palido)
    baseline_y_mm = cell_y_mm + baseline_ratio * cell_h_mm
    pdf.setStrokeColorRGB(0.776, 0.910, 0.969)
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
    return norm


def gerar_folha(
    pdf_path: str | Path = "saida/folha_guia.pdf",
    layout_path: str | Path = "saida/layout.json",
    variacoes: int = 3,
    caracteres: str | None = None,
    tipo: str = "texto",
) -> dict[str, Any]:
    """Gera o PDF da folha-guia A4 e o arquivo layout.json correspondente."""
    if variacoes < 1:
        raise ValueError("O numero de variacoes deve ser pelo menos 1.")
    tipo_norm = _normalizar_tipo_folha(tipo)
    if tipo_norm not in TIPOS_FOLHA:
        tipos_validos = ", ".join(repr(k) for k in TIPOS_FOLHA)
        raise ValueError(
            f"Tipo de folha invalido: {tipo!r}. Use um de: {tipos_validos}."
        )

    chars_fonte = TIPOS_FOLHA[tipo_norm] if caracteres is None else caracteres

    pdf_out = Path(pdf_path)
    layout_out = Path(layout_path)
    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    layout_out.parent.mkdir(parents=True, exist_ok=True)

    chars_unicos = list(dict.fromkeys(chars_fonte))
    slots: list[tuple[str, int]] = [
        (ch, v) for ch in chars_unicos for v in range(variacoes)
    ]

    eh_matematica = tipo_norm in ("matematica", "math")
    usa_unicode = (
        eh_matematica
        or tipo_norm in ("ru", "all")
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

    pdf = Canvas(str(pdf_out), pagesize=A4)
    titulo_tipo = _TITULOS_TIPO_FOLHA.get(tipo_norm, "PT-BR")
    pdf.setTitle(f"handwrite-py - Folha-guia {titulo_tipo}")

    cells_meta: list[dict[str, Any]] = []
    for page_idx in range(num_pages):
        _desenhar_fiduciais(pdf)
        _desenhar_cabecalho(pdf, page_idx, num_pages, tipo=tipo_norm)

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

        pdf.showPage()

    pdf.save()

    layout: dict[str, Any] = {
        "version": 1,
        "tipo": tipo_norm,
        "page_size_mm": [PAGE_W_MM, PAGE_H_MM],
        "canonical_size_px": CANONICAL_SIZE_PX,
        "fiducials_mm": FIDUCIALS_MM,
        "variations_per_char": variacoes,
        "num_pages": num_pages,
        "characters": "".join(chars_unicos),
        "cells": cells_meta,
    }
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
        help="Conjunto de caracteres da folha: texto/pt (padrao), en, es, ru, matematica/math ou all.",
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
