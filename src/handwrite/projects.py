"""Gestao de projetos .hwpy e higienizacao de texto para o handwrite-py."""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

from handwrite.artbook import (
    DEFAULT_BOOKLET_CONFIG,
    normalizar_config_booklet,
    normalizar_mapa_ajustes_paginas,
)
from handwrite.comics import (
    DEFAULT_OUTLINE_COLOR,
    REGION_BG_SHAPES,
    REGION_OUTLINE_MAX,
    REGION_OUTLINE_MIN,
    REGION_PADDING_MAX,
    REGION_PADDING_MIN,
    REGION_ROTATION_MAX,
    REGION_ROTATION_MIN,
    normalizar_presets_regioes,
)
from handwrite.markup import (
    FIGURE_MAX_BYTES,
    MAX_PROJECT_FIGURES,
    decode_figure_base64,
    open_validated_figure_bytes,
    validate_figure_id,
)
from handwrite.paper import normalizar_config_pagina, normalizar_qualidade_exportacao
from handwrite.profiles import (
    _validate_finite_float,
    _validate_strict_int,
    atomic_write_json,
    reject_unc_path,
)

PROJECT_SCHEMA_VERSION = "1.0"
PROJECT_MODES: tuple[str, ...] = ("continuous", "pdf_regions")
VALID_PEN_INSTRUMENTS: tuple[str, ...] = (
    "ballpoint",
    "pencil",
    "fountain",
    "gel",
    "marker",
)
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
PROCEDURAL_PAPER_PRESETS: dict[str, dict[str, Any]] = {
    "grid_5mm": {"pauta": True, "pauta_mm": 5.0, "paper_style": "grid_5mm"},
    "dot_grid_5mm": {"pauta": True, "pauta_mm": 5.0, "paper_style": "dot_grid_5mm"},
    "millimeter": {"pauta": True, "pauta_mm": 5.0, "paper_style": "millimeter"},
    "binder_holes": {"pauta": True, "pauta_mm": 7.0, "paper_style": "binder_holes"},
    "parchment_aged": {"pauta": False, "pauta_mm": 8.0, "paper_style": "parchment_aged"},
    "kraft_vintage": {"pauta": False, "pauta_mm": 8.0, "paper_style": "kraft_vintage"},
}
VALID_FOLD_MODES: tuple[str, ...] = ("none", "single_fold", "trifold")
VALID_FINISH_MODES: tuple[str, ...] = ("clean", "flat_scanner", "desk_photo")
REGION_ALIGNS: tuple[str, ...] = ("left", "center", "right")
REGION_VALIGNS: tuple[str, ...] = ("top", "middle", "bottom")
REGION_BG_FILLS: tuple[str, ...] = ("transparent", "white")
MAX_PROJECT_REGIONS = 250
PDF_DOCUMENT_EMBED_MAX_BYTES = 15 * 1024 * 1024  # 15 MiB
PROJECT_MAX_BYTES = 128 * 1024 * 1024  # 128 MiB
MAX_PROJECT_FIGURES_TOTAL_BYTES = 64 * 1024 * 1024  # 64 MiB
_SAFE_REGION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REGION_HEX_RE = re.compile(r"^#?(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")

DEFAULT_PROJECT_STATE: dict[str, Any] = {
    "segments": [],
    "cor_padrao": "#141414",
    "profile": "",
    "papel_preset": "Pauta Universitária (7 mm)",
    "paper_style": "ruled",
    "pauta": True,
    "pauta_mm": 7.0,
    "fundo_personalizado": None,
    "pen_instrument": "ballpoint",
    "fold_mode": "none",
    "finish_mode": "clean",
    "page_size_preset": "original",
    "page_width_mm": 210.0,
    "page_height_mm": 297.0,
    "page_orientation": "portrait",
    "page_fit_mode": "contain",
    "export_quality": "lossless",
    "scan_effect_scope": "ink_only",
    "page_adjustments": {},
    **DEFAULT_BOOKLET_CONFIG,
    "escala": 0.68,
    "espacamento": 0.85,
    "latex": True,
    "ritmo_humano": True,
    "micro_variacao": 0.5,
    "modo_escaneado": False,
    "centralizar_equacoes": True,
    "pular_primeira_linha": False,
    "seed": None,
    "figures": [],
    "mode": "continuous",
    "regions": [],
    "region_presets": [],
    "pdf_document": None,
}

_AI_PUNCT_LATEX_DICT = {
    "“": '"',
    "”": '"',
    "„": '"',
    "«": '"',
    "»": '"',
    "‘": "'",
    "’": "'",
    "‚": "'",
    "–": "-",
    "—": "-",
    "−": "-",
    "…": "...",
    "\u00a0": " ",
}
_AI_LATIN_FLATTEN_PT_DICT = {
    "ö": "o",
    "Ö": "O",
    "ü": "u",
    "Ü": "U",
    "ä": "a",
    "Ä": "A",
    "ë": "e",
    "Ë": "E",
    "ï": "i",
    "Ï": "I",
    "ÿ": "y",
    "Ÿ": "Y",
    "ñ": "n",
    "Ñ": "N",
    "è": "e",
    "È": "E",
    "ì": "i",
    "Ì": "I",
    "ò": "o",
    "Ò": "O",
    "ù": "u",
    "Ù": "U",
    "î": "i",
    "Î": "I",
    "û": "u",
    "Û": "U",
    "№": "No.",
}
_AI_LATIN_FLATTEN_EN_DICT = {
    **_AI_LATIN_FLATTEN_PT_DICT,
    "á": "a",
    "à": "a",
    "â": "a",
    "ã": "a",
    "Á": "A",
    "À": "A",
    "Â": "A",
    "Ã": "A",
    "é": "e",
    "ê": "e",
    "É": "E",
    "Ê": "E",
    "í": "i",
    "Í": "I",
    "ó": "o",
    "ô": "o",
    "õ": "o",
    "Ó": "O",
    "Ô": "O",
    "Õ": "O",
    "ú": "u",
    "Ú": "U",
    "ç": "c",
    "Ç": "C",
    "ª": "a",
    "º": "o",
}
_AI_LATIN_FLATTEN_ES_DICT = {
    "à": "a",
    "â": "a",
    "ã": "a",
    "ä": "a",
    "À": "A",
    "Â": "A",
    "Ã": "A",
    "Ä": "A",
    "è": "e",
    "ê": "e",
    "ë": "e",
    "È": "E",
    "Ê": "E",
    "Ë": "E",
    "ì": "i",
    "î": "i",
    "ï": "i",
    "Ì": "I",
    "Î": "I",
    "Ï": "I",
    "ò": "o",
    "ô": "o",
    "õ": "o",
    "ö": "o",
    "Ò": "O",
    "Ô": "O",
    "Õ": "O",
    "Ö": "O",
    "ù": "u",
    "û": "u",
    "Ù": "U",
    "Û": "U",
    "ç": "c",
    "Ç": "C",
    "ÿ": "y",
    "Ÿ": "Y",
    "№": "No.",
}
_AI_FLATTEN_RU_DICT = {
    "№": "#",
}
_AI_PUNCT_FR_DICT = {
    "“": '"',
    "”": '"',
    "„": '"',
    "‘": "'",
    "‚": "'",
    "–": "-",
    "—": "-",
    "−": "-",
    "…": "...",
    "\u00a0": " ",
    "\u202f": " ",
}
_AI_LATIN_FLATTEN_FR_DICT = {
    "á": "a",
    "ã": "a",
    "ä": "a",
    "Á": "A",
    "Ã": "A",
    "Ä": "A",
    "í": "i",
    "ì": "i",
    "Í": "I",
    "Ì": "I",
    "ó": "o",
    "ò": "o",
    "õ": "o",
    "ö": "o",
    "Ó": "O",
    "Ò": "O",
    "Õ": "O",
    "Ö": "O",
    "ú": "u",
    "Ú": "U",
    "ñ": "n",
    "Ñ": "N",
    "ª": "a",
    "º": "o",
    "№": "No.",
}

_AI_CHAR_MAP_LATEX_DICT = {
    **_AI_PUNCT_LATEX_DICT,
    **_AI_LATIN_FLATTEN_PT_DICT,
}
_AI_CHAR_MAP_LATEX = str.maketrans(_AI_CHAR_MAP_LATEX_DICT)
_AI_CHAR_MAP = str.maketrans(
    {
        **_AI_CHAR_MAP_LATEX_DICT,
        "×": "x",
        "·": ".",
    }
)

_AI_CHAR_MAPS_BY_LANG: dict[tuple[str, bool], dict[int, str]] = {
    ("pt", True): _AI_CHAR_MAP_LATEX,
    ("pt", False): _AI_CHAR_MAP,
    ("en", True): str.maketrans({**_AI_PUNCT_LATEX_DICT, **_AI_LATIN_FLATTEN_EN_DICT}),
    ("en", False): str.maketrans(
        {**_AI_PUNCT_LATEX_DICT, **_AI_LATIN_FLATTEN_EN_DICT, "×": "x", "·": "."}
    ),
    ("es", True): str.maketrans({**_AI_PUNCT_LATEX_DICT, **_AI_LATIN_FLATTEN_ES_DICT}),
    ("es", False): str.maketrans(
        {**_AI_PUNCT_LATEX_DICT, **_AI_LATIN_FLATTEN_ES_DICT, "×": "x", "·": "."}
    ),
    ("ru", True): str.maketrans({**_AI_PUNCT_LATEX_DICT, **_AI_FLATTEN_RU_DICT}),
    ("ru", False): str.maketrans(
        {**_AI_PUNCT_LATEX_DICT, **_AI_FLATTEN_RU_DICT, "×": "x", "·": "."}
    ),
    ("fr", True): str.maketrans({**_AI_PUNCT_FR_DICT, **_AI_LATIN_FLATTEN_FR_DICT}),
    ("fr", False): str.maketrans(
        {**_AI_PUNCT_FR_DICT, **_AI_LATIN_FLATTEN_FR_DICT, "×": "x", "·": "."}
    ),
}


def _normalizar_idioma_limpeza(idioma: str | None) -> str:
    """Normaliza codigo de idioma para selecao do mapa de higienizacao."""
    low = str(idioma or "pt").strip().lower()
    if low.startswith("es"):
        return "es"
    if low.startswith("ru"):
        return "ru"
    if low.startswith("fr"):
        return "fr"
    if low.startswith("en"):
        return "en"
    return "pt"


def _eh_escapado_texto(texto: str, idx: int) -> bool:
    barras = 0
    k = idx - 1
    while k >= 0 and texto[k] == "\\":
        barras += 1
        k -= 1
    return (barras % 2) == 1


def _eh_dolar_moeda_brl_texto(texto: str, pos: int) -> bool:
    """Retorna True se '$' em pos for parte de moeda 'R$' (ex.: R$50, R$ 50,00)."""
    n = len(texto)
    if pos < 1 or pos >= n or texto[pos] != "$":
        return False
    if texto[pos - 1] != "R":
        return False
    if pos >= 2 and (texto[pos - 2].isalnum() or texto[pos - 2] in ("_", "\\", "$")):
        return False
    if pos + 1 >= n:
        return False
    nxt = texto[pos + 1]
    return nxt.isdigit() or nxt in (" ", "\t")


def _eh_fechamento_dolar_moeda_brl_texto(texto: str, open_pos: int, pos: int) -> bool:
    """Retorna True se '$' em pos for 'R$ <digito>' no meio de um trecho iniciado por '$'."""
    n = len(texto)
    if pos - 1 <= open_pos or pos >= n or texto[pos] != "$":
        return False
    if texto[pos - 1] != "R":
        return False
    if pos >= 2 and (texto[pos - 2].isalnum() or texto[pos - 2] in ("_", "\\", "$")):
        return False
    k = pos + 1
    if k >= n or texto[k] not in (" ", "\t"):
        return False
    while k < n and texto[k] in (" ", "\t"):
        k += 1
    return k < n and texto[k].isdigit()


_LEVEL3_ENV_NAMES: frozenset[str] = frozenset(
    {
        "pmatrix",
        "bmatrix",
        "vmatrix",
        "Bmatrix",
        "matrix",
        "cases",
        "aligned",
        "align",
        "align*",
    }
)
_BEGIN_ENV_TEXT_RE = re.compile(r"\\begin\{([A-Za-z*]+)\}")
_END_ENV_TEXT_RE = re.compile(r"\\end\{([A-Za-z*]+)\}")


def _encontrar_fim_ambiente_texto(texto: str, start_pos: int, env_name: str) -> int | None:
    """Localiza o indice exclusivo apos \\end{env_name} balanceado em texto plano."""
    n = len(texto)
    stack = [env_name]
    k = start_pos
    while k < n:
        if texto[k] == "\\":
            if k + 1 < n and texto[k + 1] == "\\":
                k += 2
                continue
            m_begin = _BEGIN_ENV_TEXT_RE.match(texto, k)
            if m_begin:
                stack.append(m_begin.group(1))
                k = m_begin.end()
                continue
            m_end = _END_ENV_TEXT_RE.match(texto, k)
            if m_end:
                if stack[-1] != m_end.group(1):
                    return None
                stack.pop()
                if not stack:
                    return m_end.end()
                k = m_end.end()
                continue
        k += 1
    return None


def _encontrar_fim_boxed_texto(texto: str, pos: int) -> int | None:
    """Localiza o indice exclusivo apos \\boxed{...} balanceado em texto plano."""
    if not texto.startswith("\\boxed", pos):
        return None
    n = len(texto)
    k = pos + 6
    if k < n and texto[k].isalpha():
        return None
    while k < n and texto[k] in (" ", "\n", "\t"):
        k += 1
    if k >= n or texto[k] != "{":
        return None
    depth = 1
    k += 1
    while k < n and depth > 0:
        ch = texto[k]
        if ch == "\\" and k + 1 < n and texto[k + 1] in ("\\", "{", "}"):
            k += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return None


def _proteger_trechos_latex(texto: str) -> tuple[str, list[str]]:
    """Substitui blocos e expressoes matematicas LaTeX por placeholders temporarios."""
    placeholders: list[str] = []
    out: list[str] = []
    n = len(texto)
    i = 0

    def _push(trecho: str) -> None:
        idx = len(placeholders)
        placeholders.append(trecho)
        out.append(f"\uE0F0M{idx}\uE0F1")

    while i < n:
        ch = texto[i]
        if ch == "$" and not _eh_escapado_texto(texto, i):
            if i + 1 < n and texto[i + 1] == "$":
                j = i + 2
                close_pos: int | None = None
                while j + 1 < n:
                    if (
                        texto[j] == "$"
                        and texto[j + 1] == "$"
                        and not _eh_escapado_texto(texto, j)
                    ):
                        close_pos = j
                        break
                    j += 1
                if close_pos is not None:
                    _push(texto[i : close_pos + 2])
                    i = close_pos + 2
                    continue
                out.append("$$")
                i += 2
                continue

            if (
                i + 1 < n
                and texto[i + 1] not in ("$", " ", "\t", "\n")
                and not _eh_dolar_moeda_brl_texto(texto, i)
            ):
                j = i + 1
                close_pos = None
                while j < n:
                    if texto[j] == "\n":
                        break
                    if texto[j] == "$" and not _eh_escapado_texto(texto, j):
                        if j + 1 < n and texto[j + 1] == "$":
                            j += 2
                            continue
                        if _eh_fechamento_dolar_moeda_brl_texto(texto, i, j):
                            j += 1
                            continue
                        if texto[j - 1] not in (" ", "\t", "\n") and not (
                            j + 1 < n and texto[j + 1].isdigit()
                        ):
                            close_pos = j
                            break
                    j += 1
                if close_pos is not None:
                    _push(texto[i : close_pos + 1])
                    i = close_pos + 1
                    continue

        if ch == "\\" and i + 1 < n and not _eh_escapado_texto(texto, i):
            nxt = texto[i + 1]
            if nxt in ("(", "["):
                close_seq = "\\)" if nxt == "(" else "\\]"
                j = i + 2
                close_pos = None
                while j + 1 < n:
                    if texto[j : j + 2] == close_seq and not _eh_escapado_texto(texto, j):
                        close_pos = j
                        break
                    j += 1
                if close_pos is not None:
                    _push(texto[i : close_pos + 2])
                    i = close_pos + 2
                    continue
            m_begin = _BEGIN_ENV_TEXT_RE.match(texto, i)
            if m_begin and m_begin.group(1) in _LEVEL3_ENV_NAMES:
                end_env = _encontrar_fim_ambiente_texto(
                    texto, m_begin.end(), m_begin.group(1)
                )
                if end_env is not None:
                    _push(texto[i:end_env])
                    i = end_env
                    continue
            end_boxed = _encontrar_fim_boxed_texto(texto, i)
            if end_boxed is not None:
                _push(texto[i:end_boxed])
                i = end_boxed
                continue

        out.append(ch)
        i += 1

    return "".join(out), placeholders


_NOTEBOOK_TAG_PROTECT_RE = re.compile(
    r"(?im)^[ \t]*\[img:[^\n\]]+\][ \t]*$"
    r"|\[/?(?:cor|color|hl|u|s)(?:=[^\n\]]*)?\]"
)


def _proteger_tags_caderno(texto: str) -> tuple[str, list[str]]:
    """Protege linhas [img:...] e tags inline ([cor], [hl], [u], [s]) na higienizacao."""
    placeholders: list[str] = []

    def _sub(match: re.Match[str]) -> str:
        raw = match.group(0)
        # So protege tags com formato conhecido para nao mascarar texto arbitrario
        low = raw.strip().lower()
        if low.startswith("[img:"):
            pass
        elif low.startswith("[/"):
            inner = low[2:-1]
            if inner not in ("cor", "color", "hl", "u", "s"):
                return raw
        else:
            inner = low[1:-1]
            name = inner.split("=", 1)[0]
            has_eq = "=" in inner
            if name in ("u", "s") and has_eq:
                return raw
            if name in ("cor", "color") and not has_eq:
                return raw
            if name not in ("cor", "color", "hl", "u", "s"):
                return raw
        idx = len(placeholders)
        placeholders.append(raw)
        return f"\uE0F0T{idx}\uE0F1"

    protegido = _NOTEBOOK_TAG_PROTECT_RE.sub(_sub, texto)
    return protegido, placeholders


def limpar_texto_ia(
    texto: str,
    preservar_latex: bool = False,
    idioma: str = "pt",
) -> str:
    """Higieniza formatacao Markdown, comandos LaTeX (opcional) e caracteres raros."""
    texto = unicodedata.normalize("NFC", texto)
    texto = texto.replace("\u00a0", " ")
    texto = texto.translate(str.maketrans("", "", "\u200b\u200c\u200d\ufeff"))
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")

    # Remove delimitadores de blocos de codigo Markdown (``` e ```lang)
    texto = re.sub(
        r"^[ \t]*```[a-zA-Z0-9_+-]*[ \t]*\n?", "", texto, flags=re.MULTILINE
    )

    latex_placeholders: list[str] = []
    if preservar_latex:
        texto, latex_placeholders = _proteger_trechos_latex(texto)

    # Remove crases de codigo inline fora de LaTeX (preservando \`a dentro de LaTeX)
    texto = texto.replace("`", "")

    texto, tag_placeholders = _proteger_tags_caderno(texto)

    # Remove marcacoes de link Markdown antes de expandir \sqrt[n]{x} em sqrt[n](x)
    texto = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto)

    if not preservar_latex:
        # Protege R$ e \$ (apenas numero par de barras antes) antes de limpar delimitadores
        texto = re.sub(r"(?<![A-Za-z$])R\$", "\uE0F0BRL\uE0F1", texto)
        texto = re.sub(r"(?<!\\)((?:\\\\)*)\\\$", "\\1\uE0F0ESD\uE0F1", texto)

        # Normaliza quebras LaTeX (\\, \\*, \\[4pt]) ANTES de remover \(/\)/\[/\] e \,/\;/\:/\ 
        texto = re.sub(r"[ \t]*\\\\\*?(?:\[[^\]]*\])?[ \t]*\n?", "\n", texto)

        # Limpa delimitadores e comandos LaTeX comuns mantendo o conteudo legivel
        texto = re.sub(r"\\[\(\)\[\]]", "", texto)
        texto = re.sub(r"^([ \t]*)\$\$?[ \t]*", r"\1", texto, flags=re.MULTILINE)
        texto = re.sub(r"\$\$?", "", texto)
        texto = re.sub(r"\\(?:left|right)\s*\.", "", texto)
        texto = re.sub(r"\\(?:left|right)\b\s*", "", texto)
        for _ in range(4):
            texto = re.sub(r"\\operatorname\*?\{([^{}]*)\}", r"\1", texto)
            texto = re.sub(r"\\(?:vec|overrightarrow)\{([^{}]*)\}", r"\1", texto)
            texto = re.sub(r"\\mathbb\{([^{}]*)\}", r"\1", texto)
            texto = re.sub(
                r"\\(?:text|textrm|textit|textbf|mathrm|mathbf|mathit|mathcal|boldsymbol)\{([^{}]*)\}",
                r"\1",
                texto,
            )
            texto = re.sub(
                r"\\(?:frac|dfrac|tfrac)\{([^{}]*)\}\{([^{}]*)\}", r"\1/\2", texto
            )
            texto = re.sub(
                r"\\sqrt\[([^\[\]]*)\]\{([^{}]*)\}", r"sqrt[\1](\2)", texto
            )
            texto = re.sub(r"\\boxed\{([^{}]*)\}", r"\1", texto)
            texto = re.sub(r"\\sqrt\{([^{}]*)\}", r"sqrt(\1)", texto)
        texto = re.sub(r"\\(?:begin|end)\{[A-Za-z*]+\}", "", texto)
        texto = re.sub(r"\\vec\s+([A-Za-z0-9])", r"\1", texto)
        texto = re.sub(r"\\sqrt\b", "sqrt", texto)
        texto = re.sub(r"\\times\b", "x", texto)
        texto = re.sub(r"\\cdot\b", ".", texto)
        texto = re.sub(r"\\(?:dots|ldots|cdots|vdots|ddots)\b", "...", texto)
        texto = re.sub(r"\\(?:quad|qquad)\b", " ", texto)
        texto = re.sub(r"\\[,;: ]", " ", texto)
        texto = texto.replace(r"\!", "")

    # Remove marcacoes Markdown preservando estrutura de listas e paragrafos
    texto = re.sub(r"^[ \t]*#{1,6}[ \t]*", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^[ \t]*>[ \t]?", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^[ \t]*(?:\*{3,}|_{3,}|-{3,})[ \t]*$", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"^([\t ]*)[*+•◦▪‣–—-][ \t]+", r"\1- ", texto, flags=re.MULTILINE)
    texto = (
        texto.replace("***", "")
        .replace("___", "")
        .replace("**", "")
        .replace("__", "")
    )
    texto = re.sub(r"(?<!\w)\*([^\s*][^*]*?[^\s*]|[^\s*])\*(?!\w)", r"\1", texto)

    # Normaliza pontuacao e caracteres fora do alfabeto do idioma selecionado
    lang_key = _normalizar_idioma_limpeza(idioma)
    char_map = _AI_CHAR_MAPS_BY_LANG[(lang_key, bool(preservar_latex))]
    texto = texto.translate(char_map)

    if not preservar_latex:
        texto = texto.replace("\uE0F0BRL\uE0F1", "R$").replace("\uE0F0ESD\uE0F1", "$")

    # Colapsa espacos multiplos preservando recuo inicial e quebras de linha/paragrafo
    linhas_limpas: list[str] = []
    for linha in texto.split("\n"):
        m = re.match(r"[ \t]*", linha)
        recuo = m.group(0) if m else ""
        corpo = re.sub(r"[ \t]+", " ", linha[len(recuo) :]).strip()
        linhas_limpas.append((recuo + corpo) if corpo else "")
    texto = "\n".join(linhas_limpas)
    texto = re.sub(r"\n{3,}", "\n\n", texto)

    if tag_placeholders:
        for idx, original in enumerate(tag_placeholders):
            texto = texto.replace(f"\uE0F0T{idx}\uE0F1", original)

    if latex_placeholders:
        for idx, original in enumerate(latex_placeholders):
            texto = texto.replace(f"\uE0F0M{idx}\uE0F1", original)

    return texto.strip("\n")


def _normalizar_segmentos(
    raw_segments: Any,
    cor_padrao: str,
    texto_fallback: Any = None,
) -> list[list[str]]:
    """Normaliza segmentos coloridos para [[texto, cor_hex], ...]."""
    if raw_segments is None:
        if texto_fallback is not None:
            return [[str(texto_fallback), cor_padrao]]
        return []

    if not isinstance(raw_segments, (list, tuple)):
        raise ValueError("'segments' deve ser uma lista de pares [texto, cor_hex].")

    normalizados: list[list[str]] = []
    for item in raw_segments:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            texto_seg = str(item[0])
            cor_seg = _normalizar_cor_hex(item[1], "segmento") or cor_padrao
            normalizados.append([texto_seg, cor_seg])
        elif isinstance(item, dict) and "text" in item:
            texto_seg = str(item["text"])
            cor_seg = _normalizar_cor_hex(item.get("color"), "segmento") or cor_padrao
            normalizados.append([texto_seg, cor_seg])
        else:
            raise ValueError("Cada segmento deve ter formato [texto, cor_hex].")
    return normalizados


def normalizar_pen_instrument_estado(value: Any) -> str:
    """Normaliza o instrumento de escrita com fallback seguro para 'ballpoint'."""
    if not isinstance(value, str):
        return "ballpoint"
    norm = value.strip().lower()
    if norm in VALID_PEN_INSTRUMENTS:
        return norm
    return "ballpoint"


def normalizar_fold_mode_estado(value: Any) -> str:
    """Normaliza o modo de dobra com fallback seguro para 'none'."""
    if not isinstance(value, str):
        return "none"
    norm = value.strip().lower()
    if norm in VALID_FOLD_MODES:
        return norm
    return "none"


def normalizar_finish_mode_estado(state: dict[str, Any]) -> tuple[str, bool]:
    """Resolve (finish_mode, modo_escaneado) mantendo retrocompatibilidade total."""
    if "finish_mode" in state and state["finish_mode"] is not None:
        raw_finish = state["finish_mode"]
        if isinstance(raw_finish, str):
            norm = raw_finish.strip().lower()
            finish_mode = norm if norm in VALID_FINISH_MODES else "clean"
        else:
            finish_mode = "clean"
        return finish_mode, (finish_mode != "clean")

    if "modo_escaneado" in state and state["modo_escaneado"] is not None:
        esc = bool(state["modo_escaneado"])
        return ("flat_scanner", True) if esc else ("clean", False)

    default_finish = str(DEFAULT_PROJECT_STATE["finish_mode"])
    return default_finish, (default_finish != "clean")


def _normalizar_micro_variacao(value: Any) -> float:
    """Normaliza micro_variacao para float em [0.0, 1.0] com fallback 0.5."""
    default = float(DEFAULT_PROJECT_STATE["micro_variacao"])
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        num = float(value)
    else:
        raw = str(value).strip()
        if not raw:
            return default
        try:
            num = float(raw)
        except ValueError:
            return default
    if not math.isfinite(num):
        return default
    return max(0.0, min(1.0, num))


def _normalizar_figuras(raw_figures: Any) -> list[dict[str, Any]]:
    """Valida e normaliza a lista de figuras embutidas em base64 no projeto .hwpy."""
    if raw_figures is None:
        return []

    if isinstance(raw_figures, dict):
        itens = []
        for fig_id, entry in raw_figures.items():
            if not isinstance(entry, dict):
                raise ValueError(f"Entrada de figura invalida para id {fig_id!r}.")
            merged = dict(entry)
            merged.setdefault("id", fig_id)
            itens.append(merged)
    elif isinstance(raw_figures, (list, tuple)):
        itens = list(raw_figures)
    else:
        raise ValueError("'figures' deve ser uma lista ou mapa de figuras.")

    if len(itens) > MAX_PROJECT_FIGURES:
        raise ValueError(
            f"Quantidade de figuras excede o limite de {MAX_PROJECT_FIGURES} por projeto."
        )

    normalizadas: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    total_bytes = 0
    for entry in itens:
        if not isinstance(entry, dict):
            raise ValueError("Cada figura deve ser um objeto JSON.")
        fig_id = validate_figure_id(str(entry.get("id") or ""))
        if fig_id in seen_ids:
            raise ValueError(f"ID de figura duplicado no projeto: {fig_id!r}")
        seen_ids.add(fig_id)

        b64_raw = entry.get("data_b64") or entry.get("content_b64")
        raw_bytes = decode_figure_base64(str(b64_raw or ""), max_bytes=FIGURE_MAX_BYTES)
        total_bytes += len(raw_bytes)
        if total_bytes > MAX_PROJECT_FIGURES_TOTAL_BYTES:
            max_mb = max(1, MAX_PROJECT_FIGURES_TOTAL_BYTES // (1024 * 1024))
            raise ValueError(
                f"Tamanho total das figuras embutidas excede o limite de {max_mb} MB."
            )
        img, mime = open_validated_figure_bytes(raw_bytes, max_bytes=FIGURE_MAX_BYTES)
        try:
            width, height = img.size
        finally:
            img.close()

        clean_b64 = base64.b64encode(raw_bytes).decode("ascii")
        raw_name_entry = entry.get("name")
        if raw_name_entry is not None and str(raw_name_entry).strip() in (".", ".."):
            raise ValueError(f"Nome de figura invalido: {raw_name_entry!r}")
        raw_name = str(raw_name_entry or fig_id).replace("\\", "/")
        safe_name = Path(raw_name).name.strip()
        if safe_name in (".", ".."):
            raise ValueError(f"Nome de figura invalido: {raw_name_entry!r}")
        if not safe_name:
            safe_name = fig_id

        normalizadas.append(
            {
                "id": fig_id,
                "name": safe_name,
                "mime": mime,
                "width": int(width),
                "height": int(height),
                "data_b64": clean_b64,
            }
        )
    return normalizadas


def validate_region_id(region_id: str) -> str:
    """Valida um identificador seguro de regiao."""
    cleaned = str(region_id or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _SAFE_REGION_ID_RE.match(cleaned)
    ):
        raise ValueError(f"ID de regiao invalido: {region_id!r}")
    return cleaned


def _parse_finite_float_strict(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.")
    return num


def _normalizar_cor_hex(value: Any, campo: str) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if not _REGION_HEX_RE.match(raw):
        raise ValueError(f"Cor hexadecimal de {campo} invalida: {value!r}")
    s = raw.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return f"#{s.upper()}"


def _normalizar_cor_regiao(value: Any) -> str | None:
    return _normalizar_cor_hex(value, "regiao")


def normalizar_regiao(
    raw: dict[str, Any],
    *,
    fallback_id: str | None = None,
) -> dict[str, Any]:
    """Valida e normaliza uma regiao com coordenadas normalizadas em [0.0, 1.0]."""
    if not isinstance(raw, dict):
        raise ValueError("Cada regiao deve ser um objeto JSON.")

    raw_id = raw.get("id")
    id_str = str(raw_id).strip() if raw_id is not None else ""
    if not id_str and fallback_id is not None:
        id_str = str(fallback_id).strip()
    reg_id = validate_region_id(id_str)

    label_raw = raw.get("label")
    label = str(label_raw).strip() if label_raw is not None else ""
    if not label:
        label = reg_id
    label = label[:80]

    page_raw = raw.get("page", 0)
    if isinstance(page_raw, bool) or isinstance(page_raw, float):
        raise ValueError("Campo 'page' da regiao deve ser um inteiro >= 0.")
    try:
        page_idx = int(page_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("Campo 'page' da regiao deve ser um inteiro >= 0.") from exc
    if page_idx < 0:
        raise ValueError("Campo 'page' da regiao deve ser >= 0.")

    x_raw = _parse_finite_float_strict(raw.get("x", 0.0), "x")
    y_raw = _parse_finite_float_strict(raw.get("y", 0.0), "y")
    w_raw = _parse_finite_float_strict(raw.get("w"), "w")
    h_raw = _parse_finite_float_strict(raw.get("h"), "h")

    if w_raw <= 0.0 or h_raw <= 0.0:
        raise ValueError("Dimensoes 'w' e 'h' da regiao devem ser maiores que zero.")

    x_clamped = max(0.0, min(0.9999, x_raw))
    y_clamped = max(0.0, min(0.9999, y_raw))
    w_clamped = max(0.0001, min(w_raw, 1.0 - x_clamped))
    h_clamped = max(0.0001, min(h_raw, 1.0 - y_clamped))

    x_out = round(x_clamped, 6)
    y_out = round(y_clamped, 6)
    w_out = round(min(w_clamped, 1.0 - x_out), 6)
    h_out = round(min(h_clamped, 1.0 - y_out), 6)
    if w_out <= 0.0 or h_out <= 0.0:
        raise ValueError("Regiao degenerada apos normalizacao de coordenadas.")

    text_raw = raw.get("text", "")
    text = str("" if text_raw is None else text_raw).replace("\r\n", "\n").replace("\r", "\n")

    cor_hex = _normalizar_cor_regiao(raw.get("cor_hex"))

    escala_raw = raw.get("escala")
    if escala_raw is None or (isinstance(escala_raw, str) and escala_raw.strip() == ""):
        escala_out: float | None = None
    else:
        esc_num = _parse_finite_float_strict(escala_raw, "escala")
        if esc_num <= 0.0:
            raise ValueError("Campo 'escala' da regiao deve ser maior que zero.")
        escala_out = round(max(0.15, min(2.5, esc_num)), 4)

    esp_raw = raw.get("espacamento_linha_mm")
    if esp_raw is None or (isinstance(esp_raw, str) and esp_raw.strip() == ""):
        esp_out: float | None = None
    else:
        esp_num = _parse_finite_float_strict(esp_raw, "espacamento_linha_mm")
        if esp_num <= 0.0:
            raise ValueError(
                "Campo 'espacamento_linha_mm' da regiao deve ser maior que zero."
            )
        esp_out = round(max(2.0, min(60.0, esp_num)), 3)

    align_raw = raw.get("align", "left")
    align = (
        str(align_raw).strip().lower()
        if align_raw is not None and str(align_raw).strip()
        else "left"
    )
    if align not in REGION_ALIGNS:
        raise ValueError(
            f"Alinhamento de regiao invalido: {align_raw!r}. Use: {', '.join(REGION_ALIGNS)}."
        )

    valign_raw = raw.get("valign", "top")
    valign = (
        str(valign_raw).strip().lower()
        if valign_raw is not None and str(valign_raw).strip()
        else "top"
    )
    if valign not in REGION_VALIGNS:
        raise ValueError(
            f"Alinhamento vertical de regiao invalido: {valign_raw!r}. Use: {', '.join(REGION_VALIGNS)}."
        )

    bg_fill_raw = raw.get("bg_fill", "transparent")
    bg_fill = (
        str(bg_fill_raw).strip().lower()
        if bg_fill_raw is not None and str(bg_fill_raw).strip()
        else "transparent"
    )
    if bg_fill not in REGION_BG_FILLS:
        raise ValueError(
            f"Preenchimento de fundo de regiao invalido: {bg_fill_raw!r}. Use: {', '.join(REGION_BG_FILLS)}."
        )

    bg_shape_raw = raw.get("bg_shape", "rect")
    bg_shape = (
        str(bg_shape_raw).strip().lower()
        if bg_shape_raw is not None and str(bg_shape_raw).strip()
        else "rect"
    )
    if bg_shape not in REGION_BG_SHAPES:
        raise ValueError(
            f"Forma de fundo de regiao invalida: {bg_shape_raw!r}. Use: {', '.join(REGION_BG_SHAPES)}."
        )

    pad_raw = raw.get("padding_pct", 0.0)
    if pad_raw is None or (isinstance(pad_raw, str) and pad_raw.strip() == ""):
        padding_pct = 0.0
    else:
        padding_pct = round(
            max(
                REGION_PADDING_MIN,
                min(REGION_PADDING_MAX, _parse_finite_float_strict(pad_raw, "padding_pct")),
            ),
            2,
        )

    rot_raw = raw.get("rotation_deg", 0.0)
    if rot_raw is None or (isinstance(rot_raw, str) and rot_raw.strip() == ""):
        rotation_deg = 0.0
    else:
        rotation_deg = round(
            max(
                REGION_ROTATION_MIN,
                min(
                    REGION_ROTATION_MAX,
                    _parse_finite_float_strict(rot_raw, "rotation_deg"),
                ),
            ),
            2,
        )

    outline_raw = raw.get("outline_px", 0)
    if outline_raw is None or (
        isinstance(outline_raw, str) and outline_raw.strip() == ""
    ):
        outline_px = 0
    else:
        if isinstance(outline_raw, bool):
            raise ValueError("Campo 'outline_px' invalido.")
        outline_num = _parse_finite_float_strict(outline_raw, "outline_px")
        outline_px = max(
            REGION_OUTLINE_MIN,
            min(REGION_OUTLINE_MAX, int(round(outline_num))),
        )

    outline_color = (
        _normalizar_cor_regiao(raw.get("outline_color")) or DEFAULT_OUTLINE_COLOR
    )

    return {
        "id": reg_id,
        "label": label,
        "page": page_idx,
        "x": x_out,
        "y": y_out,
        "w": w_out,
        "h": h_out,
        "text": text,
        "cor_hex": cor_hex,
        "escala": escala_out,
        "espacamento_linha_mm": esp_out,
        "align": align,
        "valign": valign,
        "bg_fill": bg_fill,
        "bg_shape": bg_shape,
        "padding_pct": padding_pct,
        "rotation_deg": rotation_deg,
        "outline_px": outline_px,
        "outline_color": outline_color,
    }


def normalizar_regioes(raw_regions: Any) -> list[dict[str, Any]]:
    """Valida e normaliza a lista de regioes do projeto."""
    if raw_regions is None:
        return []
    if not isinstance(raw_regions, (list, tuple)):
        raise ValueError("'regions' deve ser uma lista de regioes.")
    if len(raw_regions) > MAX_PROJECT_REGIONS:
        raise ValueError(
            f"Quantidade de regioes excede o limite de {MAX_PROJECT_REGIONS}."
        )
    normalizadas: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_regions, start=1):
        reg = normalizar_regiao(entry, fallback_id=f"r_{idx}")
        if reg["id"] in seen_ids:
            raise ValueError(f"ID de regiao duplicado: {reg['id']!r}")
        seen_ids.add(reg["id"])
        normalizadas.append(reg)
    return normalizadas


def _normalizar_pdf_document(raw_doc: Any) -> dict[str, Any] | None:
    """Valida e normaliza metadados opcionais (e base64 limitado) do documento PDF/imagem de fundo."""
    if raw_doc is None:
        return None
    if isinstance(raw_doc, (str, Path)):
        raw_str = str(raw_doc).strip()
        if not raw_str:
            return None
        doc_dict: dict[str, Any] = {
            "name": Path(raw_str.replace("\\", "/")).name or "documento.pdf",
            "path": raw_str,
        }
    elif isinstance(raw_doc, dict):
        doc_dict = raw_doc
    else:
        raise ValueError("'pdf_document' deve ser um objeto JSON ou null.")

    raw_path = doc_dict.get("path")
    doc_path = str(raw_path).strip() if raw_path is not None and str(raw_path).strip() else None
    if doc_path is not None:
        doc_path = reject_unc_path(doc_path, "Caminho em pdf_document")

    raw_name_entry = doc_dict.get("name")
    if raw_name_entry is not None and str(raw_name_entry).strip() in (".", ".."):
        raise ValueError(f"Nome de documento invalido: {raw_name_entry!r}")
    raw_name = str(raw_name_entry or (doc_path or "documento.pdf")).replace("\\", "/")
    safe_name = Path(raw_name).name.strip()
    if safe_name in (".", ".."):
        raise ValueError(f"Nome de documento invalido: {raw_name_entry!r}")
    if not safe_name:
        safe_name = "documento.pdf"

    is_pdf = bool(
        doc_dict.get("is_pdf", safe_name.lower().endswith(".pdf"))
    )

    page_count_raw = doc_dict.get("page_count")
    page_count: int | None = None
    if page_count_raw is not None and str(page_count_raw).strip() != "":
        if isinstance(page_count_raw, (bool, float)):
            raise ValueError("'pdf_document.page_count' invalido.")
        try:
            pc = int(page_count_raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("'pdf_document.page_count' invalido.") from exc
        if pc < 1:
            raise ValueError("'pdf_document.page_count' deve ser >= 1.")
        page_count = pc

    clean_b64: str | None = None
    b64_raw = doc_dict.get("data_b64")
    if b64_raw is not None and str(b64_raw).strip() != "":
        b64_str = str(b64_raw).strip()
        if b64_str[:5].lower() == "data:" and "," in b64_str:
            b64_str = b64_str.split(",", 1)[1]
        max_b64_len = PDF_DOCUMENT_EMBED_MAX_BYTES * 4 // 3 + 16
        if len(b64_str) > max_b64_len:
            max_mb = max(1, PDF_DOCUMENT_EMBED_MAX_BYTES // (1024 * 1024))
            raise ValueError(
                f"Documento embutido no projeto excede o limite de {max_mb} MB."
            )
        b64_str = re.sub(r"\s+", "", b64_str)
        if len(b64_str) > max_b64_len:
            max_mb = max(1, PDF_DOCUMENT_EMBED_MAX_BYTES // (1024 * 1024))
            raise ValueError(
                f"Documento embutido no projeto excede o limite de {max_mb} MB."
            )
        try:
            decoded = base64.b64decode(b64_str, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Conteudo base64 de 'pdf_document' invalido.") from exc
        if len(decoded) == 0:
            raise ValueError("Conteudo de 'pdf_document' vazio.")
        if len(decoded) > PDF_DOCUMENT_EMBED_MAX_BYTES:
            max_mb = max(1, PDF_DOCUMENT_EMBED_MAX_BYTES // (1024 * 1024))
            raise ValueError(
                f"Documento embutido no projeto excede o limite de {max_mb} MB."
            )
        clean_b64 = base64.b64encode(decoded).decode("ascii")

    out: dict[str, Any] = {
        "name": safe_name,
        "path": doc_path,
        "is_pdf": is_pdf,
        "page_count": page_count,
    }
    if clean_b64 is not None:
        out["data_b64"] = clean_b64
    return out


def _normalizar_estado_projeto(state: dict[str, Any]) -> dict[str, Any]:
    """Valida e normaliza um dicionario de estado de projeto .hwpy."""
    if not isinstance(state, dict):
        raise ValueError("O estado do projeto deve ser um dicionario.")

    cor_padrao = _normalizar_cor_hex(
        state.get("cor_padrao") or DEFAULT_PROJECT_STATE["cor_padrao"],
        "cor_padrao",
    ) or str(DEFAULT_PROJECT_STATE["cor_padrao"])

    segments = _normalizar_segmentos(
        state.get("segments"),
        cor_padrao=cor_padrao,
        texto_fallback=state.get("texto"),
    )

    raw_papel_preset = state.get("papel_preset")
    has_explicit_papel_preset = raw_papel_preset is not None and str(raw_papel_preset).strip() != ""
    if not has_explicit_papel_preset:
        raw_alias = state.get("paper_preset")
        if raw_alias is not None and str(raw_alias).strip() != "":
            raw_papel_preset = raw_alias
            has_explicit_papel_preset = True

    if has_explicit_papel_preset:
        papel_preset_raw_str = str(raw_papel_preset).strip()
        papel_preset_low = papel_preset_raw_str.lower()
        papel_preset = (
            papel_preset_low
            if papel_preset_low in PROCEDURAL_PAPER_PRESETS
            else papel_preset_raw_str
        )
    else:
        papel_preset = str(DEFAULT_PROJECT_STATE["papel_preset"])

    fundo_raw = state.get("fundo_personalizado", DEFAULT_PROJECT_STATE["fundo_personalizado"])
    if isinstance(fundo_raw, Path):
        fundo_personalizado: str | None = reject_unc_path(
            fundo_raw, "Caminho em fundo_personalizado"
        )
    elif fundo_raw is None or str(fundo_raw).strip() == "":
        fundo_personalizado = None
    else:
        fundo_personalizado = reject_unc_path(
            fundo_raw, "Caminho em fundo_personalizado"
        )

    raw_paper_style = state.get("paper_style")
    valid_explicit_style = (
        raw_paper_style.strip().lower()
        if isinstance(raw_paper_style, str)
        and raw_paper_style.strip().lower() in VALID_PAPER_STYLES
        else None
    )

    if fundo_personalizado is not None:
        paper_style: str | None = None
        pauta = bool(state.get("pauta", DEFAULT_PROJECT_STATE["pauta"]))
        pauta_mm_raw = state.get("pauta_mm", DEFAULT_PROJECT_STATE["pauta_mm"])
        pauta_mm = (
            _validate_finite_float(pauta_mm_raw, "pauta_mm", positive=True)
            if pauta_mm_raw is not None
            else None
        )
    elif papel_preset in PROCEDURAL_PAPER_PRESETS:
        proc = PROCEDURAL_PAPER_PRESETS[papel_preset]
        pauta = bool(state["pauta"]) if "pauta" in state else bool(proc["pauta"])
        if "pauta_mm" in state:
            pauta_mm_raw = state["pauta_mm"]
            pauta_mm = (
                _validate_finite_float(pauta_mm_raw, "pauta_mm", positive=True)
                if pauta_mm_raw is not None
                else None
            )
        else:
            pauta_mm = float(proc["pauta_mm"])
        paper_style = valid_explicit_style or str(proc["paper_style"])
    else:
        if "pauta" in state:
            pauta = bool(state["pauta"])
        elif papel_preset == "Sem pauta":
            pauta = False
        else:
            pauta = bool(DEFAULT_PROJECT_STATE["pauta"])
        pauta_mm_raw = state.get("pauta_mm", DEFAULT_PROJECT_STATE["pauta_mm"])
        pauta_mm = (
            _validate_finite_float(pauta_mm_raw, "pauta_mm", positive=True)
            if pauta_mm_raw is not None
            else None
        )
        if valid_explicit_style is not None:
            paper_style = valid_explicit_style
            if not has_explicit_papel_preset and valid_explicit_style in PROCEDURAL_PAPER_PRESETS:
                papel_preset = valid_explicit_style
        else:
            paper_style = "ruled" if pauta else "blank"

    pen_instrument = normalizar_pen_instrument_estado(state.get("pen_instrument"))
    fold_mode = normalizar_fold_mode_estado(state.get("fold_mode"))
    finish_mode, modo_escaneado = normalizar_finish_mode_estado(state)

    seed_raw = state.get("seed", DEFAULT_PROJECT_STATE["seed"])
    seed = (
        _validate_strict_int(seed_raw, "seed")
        if seed_raw is not None and str(seed_raw).strip() != ""
        else None
    )

    escala = _validate_finite_float(
        state.get("escala", DEFAULT_PROJECT_STATE["escala"]),
        "escala",
        positive=True,
    )
    espacamento = _validate_finite_float(
        state.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"]),
        "espacamento",
        positive=True,
    )

    profile_raw = state.get("profile", DEFAULT_PROJECT_STATE["profile"])
    profile = str(profile_raw).strip() if profile_raw is not None else ""
    if profile and Path(profile.replace("\\", "/")).name.lower() == "demo_profile":
        profile = "demo"

    mode_raw = state.get("mode", DEFAULT_PROJECT_STATE["mode"])
    mode = str(mode_raw or "continuous").strip().lower()
    if mode not in PROJECT_MODES:
        raise ValueError(
            f"Modo de projeto invalido: {mode_raw!r}. Use: {', '.join(PROJECT_MODES)}."
        )

    page_cfg = normalizar_config_pagina(
        page_size_preset=state.get(
            "page_size_preset", DEFAULT_PROJECT_STATE["page_size_preset"]
        ),
        page_width_mm=state.get(
            "page_width_mm", DEFAULT_PROJECT_STATE["page_width_mm"]
        ),
        page_height_mm=state.get(
            "page_height_mm", DEFAULT_PROJECT_STATE["page_height_mm"]
        ),
        page_orientation=state.get(
            "page_orientation", DEFAULT_PROJECT_STATE["page_orientation"]
        ),
        page_fit_mode=state.get(
            "page_fit_mode", DEFAULT_PROJECT_STATE["page_fit_mode"]
        ),
    )
    quality_cfg = normalizar_qualidade_exportacao(
        export_quality=state.get(
            "export_quality", DEFAULT_PROJECT_STATE["export_quality"]
        ),
        scan_effect_scope=state.get(
            "scan_effect_scope", DEFAULT_PROJECT_STATE["scan_effect_scope"]
        ),
    )
    booklet_cfg = normalizar_config_booklet(
        booklet_mode=state.get("booklet_mode", DEFAULT_PROJECT_STATE["booklet_mode"]),
        booklet_direction=state.get(
            "booklet_direction", DEFAULT_PROJECT_STATE["booklet_direction"]
        ),
        booklet_sheet=state.get(
            "booklet_sheet", DEFAULT_PROJECT_STATE["booklet_sheet"]
        ),
        booklet_blank_position=state.get(
            "booklet_blank_position", DEFAULT_PROJECT_STATE["booklet_blank_position"]
        ),
        booklet_fold_guide=state.get(
            "booklet_fold_guide", DEFAULT_PROJECT_STATE["booklet_fold_guide"]
        ),
    )
    page_adjustments = normalizar_mapa_ajustes_paginas(state.get("page_adjustments"))

    return {
        "schema_version": PROJECT_SCHEMA_VERSION,
        "segments": segments,
        "cor_padrao": cor_padrao,
        "profile": profile,
        "papel_preset": papel_preset,
        "paper_style": paper_style,
        "pauta": pauta,
        "pauta_mm": pauta_mm,
        "fundo_personalizado": fundo_personalizado,
        "pen_instrument": pen_instrument,
        "fold_mode": fold_mode,
        "finish_mode": finish_mode,
        **page_cfg,
        **quality_cfg,
        "page_adjustments": page_adjustments,
        **booklet_cfg,
        "escala": escala,
        "espacamento": espacamento,
        "latex": bool(state.get("latex", DEFAULT_PROJECT_STATE["latex"])),
        "ritmo_humano": bool(
            state.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
        ),
        "micro_variacao": _normalizar_micro_variacao(
            state.get("micro_variacao", DEFAULT_PROJECT_STATE["micro_variacao"])
        ),
        "modo_escaneado": modo_escaneado,
        "centralizar_equacoes": bool(
            state.get(
                "centralizar_equacoes",
                DEFAULT_PROJECT_STATE["centralizar_equacoes"],
            )
        ),
        "pular_primeira_linha": bool(
            state.get(
                "pular_primeira_linha",
                DEFAULT_PROJECT_STATE["pular_primeira_linha"],
            )
        ),
        "seed": seed,
        "figures": _normalizar_figuras(state.get("figures")),
        "mode": mode,
        "regions": normalizar_regioes(state.get("regions")),
        "region_presets": normalizar_presets_regioes(state.get("region_presets")),
        "pdf_document": _normalizar_pdf_document(state.get("pdf_document")),
    }


def save_project(path: str | Path, state: dict[str, Any]) -> Path:
    """Salva o estado do projeto em um arquivo JSON .hwpy (schema 1.0)."""
    safe_path = reject_unc_path(path, "Caminho de projeto")
    destino = Path(safe_path)
    if destino.suffix.lower() != ".hwpy":
        destino = destino.with_name(f"{destino.name}.hwpy")
    destino.parent.mkdir(parents=True, exist_ok=True)

    payload = _normalizar_estado_projeto(state)
    atomic_write_json(destino, payload, allow_nan=False)
    return destino


def load_project(
    path: str | Path,
    *,
    max_bytes: int = PROJECT_MAX_BYTES,
) -> dict[str, Any]:
    """Carrega e valida um arquivo de projeto .hwpy."""
    safe_path = reject_unc_path(path, "Caminho de projeto")
    origem = Path(safe_path)
    if not origem.is_file():
        raise FileNotFoundError(f"Arquivo de projeto nao encontrado: {origem}")

    size = origem.stat().st_size
    if size <= 0:
        raise ValueError(f"Arquivo .hwpy vazio: {origem}")
    if size > int(max_bytes):
        max_mb = max(1, int(max_bytes) // (1024 * 1024))
        raise ValueError(f"Arquivo .hwpy excede o limite de {max_mb} MB.")

    try:
        raw = json.loads(origem.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"Arquivo .hwpy invalido: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError("Arquivo .hwpy deve conter um objeto JSON.")

    version = str(raw.get("schema_version", PROJECT_SCHEMA_VERSION))
    if version != PROJECT_SCHEMA_VERSION:
        raise ValueError(
            f"Versao de schema .hwpy nao suportada: {version!r} "
            f"(esperado {PROJECT_SCHEMA_VERSION!r})."
        )

    return _normalizar_estado_projeto(raw)
