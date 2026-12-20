"""Gestao de projetos .hwpy e higienizacao de texto para o handwrite-py."""

from __future__ import annotations

import base64
import json
import math
import re
from pathlib import Path
from typing import Any

from handwrite.markup import (
    FIGURE_MAX_BYTES,
    MAX_PROJECT_FIGURES,
    decode_figure_base64,
    open_validated_figure_bytes,
    validate_figure_id,
)

PROJECT_SCHEMA_VERSION = "1.0"

DEFAULT_PROJECT_STATE: dict[str, Any] = {
    "segments": [],
    "cor_padrao": "#141414",
    "profile": "",
    "papel_preset": "Pauta Universitária (7 mm)",
    "pauta": True,
    "pauta_mm": 7.0,
    "fundo_personalizado": None,
    "escala": 0.68,
    "espacamento": 0.85,
    "latex": True,
    "ritmo_humano": True,
    "micro_variacao": 0.5,
    "modo_escaneado": True,
    "centralizar_equacoes": True,
    "pular_primeira_linha": False,
    "seed": None,
    "figures": [],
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
                out.append("$")
                i += 1
                continue

            if i + 1 < n and texto[i + 1] not in ("$", " ", "\t", "\n"):
                j = i + 1
                close_pos = None
                while j < n:
                    if texto[j] == "$" and not _eh_escapado_texto(texto, j):
                        if j + 1 < n and texto[j + 1] == "$":
                            j += 2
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
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")

    # Remove delimitadores de blocos de codigo Markdown (``` e ```lang) e crases
    texto = re.sub(
        r"^[ \t]*```[a-zA-Z0-9_+-]*[ \t]*\n?", "", texto, flags=re.MULTILINE
    )
    texto = texto.replace("`", "")

    latex_placeholders: list[str] = []
    if preservar_latex:
        texto, latex_placeholders = _proteger_trechos_latex(texto)

    texto, tag_placeholders = _proteger_tags_caderno(texto)

    # Remove marcacoes de link Markdown antes de expandir \sqrt[n]{x} em sqrt[n](x)
    texto = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto)

    if not preservar_latex:
        # Protege R$ e \$ antes de remover delimitadores matematicos
        texto = re.sub(r"(?<![A-Za-z$])R\$", "\uE0F0BRL\uE0F1", texto)
        texto = texto.replace(r"\$", "\uE0F0ESD\uE0F1")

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
            cor_seg = str(item[1]).strip() if item[1] is not None else cor_padrao
            normalizados.append([texto_seg, cor_seg or cor_padrao])
        elif isinstance(item, dict) and "text" in item:
            texto_seg = str(item["text"])
            cor_seg = str(item.get("color") or cor_padrao).strip()
            normalizados.append([texto_seg, cor_seg or cor_padrao])
        else:
            raise ValueError("Cada segmento deve ter formato [texto, cor_hex].")
    return normalizados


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
    for entry in itens:
        if not isinstance(entry, dict):
            raise ValueError("Cada figura deve ser um objeto JSON.")
        fig_id = validate_figure_id(str(entry.get("id") or ""))
        if fig_id in seen_ids:
            raise ValueError(f"ID de figura duplicado no projeto: {fig_id!r}")
        seen_ids.add(fig_id)

        b64_raw = entry.get("data_b64") or entry.get("content_b64")
        raw_bytes = decode_figure_base64(str(b64_raw or ""), max_bytes=FIGURE_MAX_BYTES)
        img, mime = open_validated_figure_bytes(raw_bytes, max_bytes=FIGURE_MAX_BYTES)
        try:
            width, height = img.size
        finally:
            img.close()

        clean_b64 = base64.b64encode(raw_bytes).decode("ascii")
        raw_name = str(entry.get("name") or fig_id).replace("\\", "/")
        safe_name = Path(raw_name).name.strip() or fig_id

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


def _normalizar_estado_projeto(state: dict[str, Any]) -> dict[str, Any]:
    """Valida e normaliza um dicionario de estado de projeto .hwpy."""
    if not isinstance(state, dict):
        raise ValueError("O estado do projeto deve ser um dicionario.")

    cor_padrao = str(state.get("cor_padrao") or DEFAULT_PROJECT_STATE["cor_padrao"]).strip()
    if not cor_padrao:
        cor_padrao = str(DEFAULT_PROJECT_STATE["cor_padrao"])

    segments = _normalizar_segmentos(
        state.get("segments"),
        cor_padrao=cor_padrao,
        texto_fallback=state.get("texto"),
    )

    pauta_mm_raw = state.get("pauta_mm", DEFAULT_PROJECT_STATE["pauta_mm"])
    pauta_mm = float(pauta_mm_raw) if pauta_mm_raw is not None else None

    fundo_raw = state.get("fundo_personalizado", DEFAULT_PROJECT_STATE["fundo_personalizado"])
    if isinstance(fundo_raw, Path):
        fundo_personalizado: str | None = str(fundo_raw)
    elif fundo_raw is None or str(fundo_raw).strip() == "":
        fundo_personalizado = None
    else:
        fundo_personalizado = str(fundo_raw)

    seed_raw = state.get("seed", DEFAULT_PROJECT_STATE["seed"])
    seed = int(seed_raw) if seed_raw is not None and str(seed_raw).strip() != "" else None

    profile_raw = state.get("profile", DEFAULT_PROJECT_STATE["profile"])
    profile = str(profile_raw).strip() if profile_raw is not None else ""
    if profile and Path(profile.replace("\\", "/")).name.lower() == "demo_profile":
        profile = "demo"

    return {
        "schema_version": PROJECT_SCHEMA_VERSION,
        "segments": segments,
        "cor_padrao": cor_padrao,
        "profile": profile,
        "papel_preset": str(
            state.get("papel_preset") or DEFAULT_PROJECT_STATE["papel_preset"]
        ),
        "pauta": bool(state.get("pauta", DEFAULT_PROJECT_STATE["pauta"])),
        "pauta_mm": pauta_mm,
        "fundo_personalizado": fundo_personalizado,
        "escala": float(state.get("escala", DEFAULT_PROJECT_STATE["escala"])),
        "espacamento": float(
            state.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"])
        ),
        "latex": bool(state.get("latex", DEFAULT_PROJECT_STATE["latex"])),
        "ritmo_humano": bool(
            state.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
        ),
        "micro_variacao": _normalizar_micro_variacao(
            state.get("micro_variacao", DEFAULT_PROJECT_STATE["micro_variacao"])
        ),
        "modo_escaneado": bool(
            state.get("modo_escaneado", DEFAULT_PROJECT_STATE["modo_escaneado"])
        ),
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
    }


def save_project(path: str | Path, state: dict[str, Any]) -> Path:
    """Salva o estado do projeto em um arquivo JSON .hwpy (schema 1.0)."""
    destino = Path(path)
    if destino.suffix.lower() != ".hwpy":
        destino = destino.with_name(f"{destino.name}.hwpy")
    destino.parent.mkdir(parents=True, exist_ok=True)

    payload = _normalizar_estado_projeto(state)
    destino.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return destino


def load_project(path: str | Path) -> dict[str, Any]:
    """Carrega e valida um arquivo de projeto .hwpy."""
    origem = Path(path)
    if not origem.is_file():
        raise FileNotFoundError(f"Arquivo de projeto nao encontrado: {origem}")

    try:
        raw = json.loads(origem.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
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
