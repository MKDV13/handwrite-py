"""Parser e tokenizador LaTeX Niveis 1, 2 e 3 para o motor handwrite-py."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _unpack_style(
    item: tuple[Any, ...],
) -> tuple[tuple[int, int, int] | None, bool, bool]:
    """Extrai (highlight_rgb, underline, strikethrough) de 2-tupla ou 3-tupla."""
    if len(item) >= 3 and item[2] is not None:
        st = item[2]
        return st.highlight_rgb, bool(st.underline), bool(st.strikethrough)
    return None, False, False


def _replace_item_char(item: tuple[Any, ...], new_char: str) -> tuple[Any, ...]:
    """Retorna copia do item substituindo o caractere e preservando rgb/style."""
    if len(item) >= 3:
        return (new_char, item[1], item[2])
    return (new_char, item[1])


def _eh_dolar_moeda_brl(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> bool:
    """Retorna True se '$' em pos for parte de moeda 'R$' (ex.: R$50, R$ 50,00)."""
    n = len(itens)
    if pos < 1 or pos >= n or itens[pos][0] != "$":
        return False
    if itens[pos - 1][0] != "R":
        return False
    if pos >= 2 and (
        itens[pos - 2][0].isalnum() or itens[pos - 2][0] in ("_", "\\", "$")
    ):
        return False
    if pos + 1 >= n:
        return False
    nxt = itens[pos + 1][0]
    return nxt.isdigit() or nxt in (" ", "\t")


def _eh_fechamento_dolar_moeda_brl(
    itens: list[tuple[Any, ...]],
    open_pos: int,
    pos: int,
) -> bool:
    """Retorna True se '$' em pos for um 'R$ <digito>' no meio de um texto com '$'."""
    n = len(itens)
    if pos - 1 <= open_pos or pos >= n or itens[pos][0] != "$":
        return False
    if itens[pos - 1][0] != "R":
        return False
    if pos >= 2 and (
        itens[pos - 2][0].isalnum() or itens[pos - 2][0] in ("_", "\\", "$")
    ):
        return False
    k = pos + 1
    if k >= n or itens[k][0] not in (" ", "\t"):
        return False
    while k < n and itens[k][0] in (" ", "\t"):
        k += 1
    return k < n and itens[k][0].isdigit()


_LATEX_SIMBOLOS_NIVEL1: dict[str, str] = {
    "partial": "∂",
    "nabla": "∇",
    "int": "∫",
    "iint": "∬",
    "iiint": "∭",
    "oint": "∮",
    "sum": "∑",
    "prod": "∏",
    "sqrt": "√",
    "infty": "∞",
    "pm": "±",
    "times": "×",
    "cdot": "·",
    "div": "÷",
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "ne": "≠",
    "neq": "≠",
    "approx": "≈",
    "equiv": "≡",
    "propto": "∝",
    "circ": "°",
    "degree": "°",
    "to": "→",
    "rightarrow": "→",
    "Rightarrow": "⇒",
    "in": "∈",
    "cup": "∪",
    "cap": "∩",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ε",
    "varepsilon": "ε",
    "eta": "η",
    "theta": "θ",
    "vartheta": "θ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "pi": "π",
    "rho": "ρ",
    "varrho": "ρ",
    "sigma": "σ",
    "varsigma": "σ",
    "tau": "τ",
    "phi": "φ",
    "varphi": "φ",
    "psi": "ψ",
    "omega": "ω",
    "Delta": "Δ",
    "Sigma": "Σ",
    "Phi": "Φ",
    "Psi": "Ψ",
    "Omega": "Ω",
    "vert": "|",
    "lvert": "|",
    "rvert": "|",
    "mid": "|",
}

_LATEX_MATHBB: dict[str, str] = {
    "R": "ℝ",
    "N": "ℕ",
    "Z": "ℤ",
}

_LATEX_UNWRAP_CMDS = {
    "operatorname",
    "text",
    "textrm",
    "textit",
    "textbf",
    "mathrm",
    "mathbf",
    "mathit",
    "mathcal",
    "boldsymbol",
}

_LATEX_TEXTO_FUNCOES = {
    "sin",
    "cos",
    "tan",
    "sen",
    "ln",
    "log",
    "lim",
    "exp",
    "det",
    "max",
    "min",
}

_LATEX_ESCAPED_CHARS: dict[str, str] = {
    "{": "{",
    "}": "}",
    "%": "%",
    "|": "|",
    "_": "_",
    "^": "^",
    "$": "$",
    "&": "&",
}

_LATEX_MATRIX_ENVS: dict[str, tuple[str | None, str | None]] = {
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "vmatrix": ("|", "|"),
    "Bmatrix": ("{", "}"),
    "matrix": (None, None),
}
_LATEX_ALIGN_ENVS = frozenset({"aligned", "align", "align*"})
_LATEX_CASES_ENVS = frozenset({"cases"})
_LATEX_LEVEL3_ENVS = (
    frozenset(_LATEX_MATRIX_ENVS) | _LATEX_ALIGN_ENVS | _LATEX_CASES_ENVS
)
_LATEX_TEXT_MODE_CMDS = frozenset({"text", "textrm", "textit", "textbf"})
_MAX_LATEX_DEPTH = 12

_OPERADORES_ALTOS = frozenset({"∫", "∬", "∭", "∮", "∑", "∏"})
_DELIMITADOR_PARA_2L: dict[str, str] = {
    "(": "\uE001",
    ")": "\uE002",
    "[": "\uE003",
    "]": "\uE004",
    "{": "\uE005",
    "}": "\uE006",
    "|": "\uE007",
}
_ESCALA_OPERADOR_ALTO = 1.42
_ESCALA_DELIMITADOR_2L = 1.42
_ESCALA_FRACAO = 0.78


@dataclass(frozen=True)
class RenderToken:
    """Unidade de renderizacao com caractere alvo, cor RGB, modo e flag de vetor."""

    char: str
    rgb: tuple[int, int, int]
    modo: str = "normal"  # "normal" | "sup" | "sub"
    vetor: bool = False
    escala_mult: float = 1.0
    alinhar_centro: bool = False
    fallback_char: str | None = None
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False


@dataclass(frozen=True)
class FractionToken:
    """Fracao empilhada de 1 nivel para blocos de equacao."""

    numerador: tuple[RenderItem, ...]
    denominador: tuple[RenderItem, ...]
    rgb: tuple[int, int, int]
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False


@dataclass(frozen=True)
class TallOpToken:
    """Operador alto centralizado (integral/somatorio/produtorio) com limites."""

    char: str
    rgb: tuple[int, int, int]
    sub: tuple[RenderItem, ...] = ()
    sup: tuple[RenderItem, ...] = ()
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False


@dataclass(frozen=True)
class SqrtToken:
    """Raiz quadrada expansivel com vinculum e ganchinho final."""

    conteudo: tuple[RenderItem, ...]
    rgb: tuple[int, int, int]
    modo: str = "normal"  # "normal" | "sup" | "sub"
    bloco: bool = False
    indice: tuple[RenderItem, ...] = ()
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False


@dataclass(frozen=True)
class MatrixToken:
    """Matriz LaTeX (pmatrix, bmatrix, vmatrix, Bmatrix, matrix)."""

    linhas: tuple[tuple[tuple[RenderItem, ...], ...], ...]
    delimitador_esq: str | None
    delimitador_dir: str | None
    rgb: tuple[int, int, int]
    ambiente: str = "pmatrix"
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False

    @property
    def color_rgb(self) -> tuple[int, int, int]:
        return self.rgb


@dataclass(frozen=True)
class CasesToken:
    """Sistema ou funcao por partes (ambiente cases)."""

    linhas: tuple[tuple[tuple[RenderItem, ...], ...], ...]
    rgb: tuple[int, int, int]
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False

    @property
    def color_rgb(self) -> tuple[int, int, int]:
        return self.rgb


@dataclass(frozen=True)
class AlignedToken:
    """Bloco de equacoes alinhadas (aligned, align, align*)."""

    linhas: tuple[tuple[tuple[RenderItem, ...], ...], ...]
    rgb: tuple[int, int, int]
    ambiente: str = "aligned"
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False

    @property
    def color_rgb(self) -> tuple[int, int, int]:
        return self.rgb


@dataclass(frozen=True)
class BoxedToken:
    """Conteudo destacado com contorno retangular desenhado a mao (\\boxed{...})."""

    conteudo: tuple[RenderItem, ...]
    rgb: tuple[int, int, int]
    bloco: bool = False
    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False

    @property
    def color_rgb(self) -> tuple[int, int, int]:
        return self.rgb


RenderItem = (
    RenderToken
    | FractionToken
    | TallOpToken
    | SqrtToken
    | MatrixToken
    | CasesToken
    | AlignedToken
    | BoxedToken
)


def _contem_elemento_alto(item: RenderItem) -> bool:
    """Retorna True se o item for alto ou contiver elemento alto em subarvore."""
    if isinstance(
        item, (FractionToken, TallOpToken, MatrixToken, CasesToken, AlignedToken)
    ):
        return True
    if isinstance(item, (SqrtToken, BoxedToken)):
        return any(_contem_elemento_alto(sub) for sub in item.conteudo)
    return False


_LATEX_CMDS_NAO_OPERANDO = frozenset(
    {
        "cdot",
        "times",
        "pm",
        "div",
        "le",
        "leq",
        "ge",
        "geq",
        "ne",
        "neq",
        "approx",
        "equiv",
        "propto",
        "to",
        "rightarrow",
        "Rightarrow",
        "in",
        "cup",
        "cap",
        "quad",
        "qquad",
        "mid",
        "vert",
        "lvert",
        "rvert",
        "right",
        "dots",
        "ldots",
        "cdots",
        "vdots",
        "ddots",
    }
)


_LATEX_COMANDOS_CONHECIDOS = (
    frozenset(_LATEX_SIMBOLOS_NIVEL1)
    | frozenset(_LATEX_UNWRAP_CMDS)
    | frozenset(_LATEX_TEXTO_FUNCOES)
    | frozenset(
        {
            "quad",
            "qquad",
            "left",
            "right",
            "dots",
            "ldots",
            "cdots",
            "vdots",
            "ddots",
            "frac",
            "dfrac",
            "tfrac",
            "sqrt",
            "vec",
            "overrightarrow",
            "mathbb",
            "boxed",
            "begin",
            "end",
        }
    )
)


def _pular_espaco_apos_partial(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> int:
    """Retorna nova posicao pulando espacos apos \\partial se o proximo for operando."""
    n = len(itens)
    k = pos
    while k < n and itens[k][0] == " ":
        k += 1
    if k == pos or k >= n:
        return pos
    ch = itens[k][0]
    if ch.isalnum() or ch == "{":
        return k
    if ch == "\\" and k + 1 < n and itens[k + 1][0].isalpha():
        j = k + 1
        while j < n and itens[j][0].isalpha():
            j += 1
        if "".join(it[0] for it in itens[k + 1 : j]) not in _LATEX_CMDS_NAO_OPERANDO:
            return k
    return pos


def _ler_colchetes_opcional(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[list[tuple[str, tuple[int, int, int]]] | None, int]:
    """Le um argumento opcional [...] balanceado a partir de pos."""
    n = len(itens)
    k = pos
    while k < n and itens[k][0] == " ":
        k += 1
    if k >= n or itens[k][0] != "[":
        return None, pos

    depth_br = 1
    depth_cb = 0
    start = k + 1
    i = start
    while i < n and depth_br > 0:
        ch = itens[i][0]
        if ch == "\\" and i + 1 < n and itens[i + 1][0] in ("\\", "[", "]", "{", "}"):
            i += 2
            continue
        if ch == "{":
            depth_cb += 1
        elif ch == "}":
            if depth_cb > 0:
                depth_cb -= 1
        elif depth_cb == 0:
            if ch == "[":
                depth_br += 1
            elif ch == "]":
                depth_br -= 1
                if depth_br == 0:
                    return itens[start:i], i + 1
        i += 1
    return None, pos


def _ler_grupo_estrito(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[list[tuple[str, tuple[int, int, int]]] | None, int]:
    """Le um grupo {...} obrigatorio e balanceado; retorna (None, pos) se ausente/aberto."""
    n = len(itens)
    k = pos
    while k < n and itens[k][0] in (" ", "\n", "\t"):
        k += 1
    if k >= n or itens[k][0] != "{":
        return None, pos
    depth = 1
    start = k + 1
    i = start
    while i < n and depth > 0:
        ch = itens[i][0]
        if ch == "\\" and i + 1 < n and itens[i + 1][0] in ("\\", "{", "}"):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return itens[start:i], i + 1
        i += 1
    return None, pos


def _ler_comando_ambiente(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
    esperado: str,
) -> tuple[str | None, int]:
    """Verifica se itens[pos:] inicia \\begin{nome} ou \\end{nome}."""
    n = len(itens)
    if pos >= n or itens[pos][0] != "\\":
        return None, pos
    cmd_len = len(esperado)
    if pos + 1 + cmd_len > n:
        return None, pos
    if any(itens[pos + 1 + offset][0] != esperado[offset] for offset in range(cmd_len)):
        return None, pos
    after_cmd = pos + 1 + cmd_len
    if after_cmd < n and itens[after_cmd][0].isalpha():
        return None, pos
    arg, next_pos = _ler_grupo_estrito(itens, after_cmd)
    if arg is None:
        return None, pos
    env_name = "".join(it[0] for it in arg).strip()
    if not env_name:
        return None, pos
    return env_name, next_pos


def _encontrar_fim_ambiente(
    itens: list[tuple[str, tuple[int, int, int]]],
    start_pos: int,
    env_name: str,
) -> tuple[list[tuple[str, tuple[int, int, int]]] | None, int]:
    """Localiza o \\end{env_name} balanceado considerando ambientes aninhados."""
    n = len(itens)
    env_stack = [env_name]
    k = start_pos
    while k < n:
        if itens[k][0] == "\\":
            if k + 1 < n and itens[k + 1][0] == "\\":
                k += 2
                continue
            begin_name, after_begin = _ler_comando_ambiente(itens, k, "begin")
            if begin_name is not None:
                env_stack.append(begin_name)
                k = after_begin
                continue
            end_name, after_end = _ler_comando_ambiente(itens, k, "end")
            if end_name is not None:
                if env_stack[-1] != end_name:
                    return None, start_pos
                env_stack.pop()
                if not env_stack:
                    return itens[start_pos:k], after_end
                k = after_end
                continue
        k += 1
    return None, start_pos


def _strip_espacos_stream(
    itens: list[tuple[str, tuple[int, int, int]]],
) -> list[tuple[str, tuple[int, int, int]]]:
    ini = 0
    fim = len(itens)
    while ini < fim and itens[ini][0] in (" ", "\n", "\t"):
        ini += 1
    while fim > ini and itens[fim - 1][0] in (" ", "\n", "\t"):
        fim -= 1
    return itens[ini:fim]


def _dividir_linhas_e_colunas(
    body_itens: list[tuple[Any, ...]],
) -> list[list[list[tuple[Any, ...]]]]:
    """Divide o corpo de um ambiente em linhas (\\\\) e colunas (&) no nivel raiz."""
    rows: list[list[list[tuple[Any, ...]]]] = [[[]]]
    depth_cb = 0
    env_depth = 0
    n = len(body_itens)
    k = 0

    while k < n:
        item_k = body_itens[k]
        ch = item_k[0]
        if ch == "\\" and k + 1 < n:
            nxt = body_itens[k + 1][0]
            if nxt in ("{", "}", "&"):
                rows[-1][-1].append(item_k)
                rows[-1][-1].append(body_itens[k + 1])
                k += 2
                continue
            if nxt == "\\":
                if depth_cb == 0 and env_depth == 0:
                    rows[-1][-1] = _strip_espacos_stream(rows[-1][-1])
                    rows.append([[]])
                    k += 2
                    if k < n and body_itens[k][0] == "*":
                        k += 1
                    _, k = _ler_colchetes_opcional(body_itens, k)
                    continue
                rows[-1][-1].append(item_k)
                rows[-1][-1].append(body_itens[k + 1])
                k += 2
                continue
            begin_name, after_begin = _ler_comando_ambiente(body_itens, k, "begin")
            if begin_name is not None:
                env_depth += 1
                rows[-1][-1].extend(body_itens[k:after_begin])
                k = after_begin
                continue
            end_name, after_end = _ler_comando_ambiente(body_itens, k, "end")
            if end_name is not None:
                if env_depth > 0:
                    env_depth -= 1
                rows[-1][-1].extend(body_itens[k:after_end])
                k = after_end
                continue

        if ch == "{":
            depth_cb += 1
            rows[-1][-1].append(item_k)
            k += 1
            continue
        if ch == "}":
            if depth_cb > 0:
                depth_cb -= 1
            rows[-1][-1].append(item_k)
            k += 1
            continue
        if ch == "&" and depth_cb == 0 and env_depth == 0:
            rows[-1][-1] = _strip_espacos_stream(rows[-1][-1])
            rows[-1].append([])
            k += 1
            continue

        rows[-1][-1].append(_replace_item_char(item_k, " ") if ch in ("\n", "\t") else item_k)
        k += 1

    rows[-1][-1] = _strip_espacos_stream(rows[-1][-1])
    if len(rows) > 1 and rows[-1] == [[]]:
        rows.pop()
    return rows


def _ler_grupo_ou_atomo(
    itens: list[tuple[Any, ...]],
    pos: int,
    _depth: int = 0,
) -> tuple[list[tuple[Any, ...]], int]:
    """Le um grupo {...} balanceado ou um unico atomo LaTeX a partir de pos."""
    n = len(itens)
    while pos < n and itens[pos][0] == " ":
        pos += 1
    if pos >= n:
        return [], pos

    if itens[pos][0] == "{":
        depth = 1
        start = pos + 1
        i = start
        while i < n and depth > 0:
            ch = itens[i][0]
            if ch == "\\" and i + 1 < n and itens[i + 1][0] in ("\\", "{", "}"):
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return itens[start:i], i + 1
            i += 1
        return itens[start:n], n

    if itens[pos][0] == "\\":
        i = pos + 1
        if i < n and itens[i][0].isalpha():
            while i < n and itens[i][0].isalpha():
                i += 1
            if i < n and itens[i][0] == "*":
                i += 1
            cmd_nome = "".join(it[0] for it in itens[pos + 1 : i]).rstrip("*")
            if _depth < _MAX_LATEX_DEPTH:
                if cmd_nome == "sqrt":
                    _, after_opt = _ler_colchetes_opcional(itens, i)
                    sub, next_pos = _ler_grupo_ou_atomo(
                        itens, after_opt, _depth=_depth + 1
                    )
                    if sub:
                        return itens[pos:next_pos], next_pos
                    return itens[pos:after_opt], after_opt
                if cmd_nome in _LATEX_UNWRAP_CMDS or cmd_nome in (
                    "mathbb",
                    "vec",
                    "overrightarrow",
                    "boxed",
                ):
                    sub, next_pos = _ler_grupo_ou_atomo(itens, i, _depth=_depth + 1)
                    if sub:
                        return itens[pos:next_pos], next_pos
                if cmd_nome in ("frac", "dfrac", "tfrac"):
                    _, pos_a = _ler_grupo_ou_atomo(itens, i, _depth=_depth + 1)
                    _, pos_b = _ler_grupo_ou_atomo(itens, pos_a, _depth=_depth + 1)
                    return itens[pos:pos_b], pos_b
            return itens[pos:i], i
        if i < n:
            return itens[pos : i + 1], i + 1
        return itens[pos : pos + 1], pos + 1

    return [itens[pos]], pos + 1


def _extrair_texto_puro(itens: list[tuple[Any, ...]]) -> str:
    return "".join(it[0] for it in itens)


def _eh_circ_sobrescrito(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> tuple[bool, int]:
    """Verifica se a partir de pos ha \\circ ou {\\circ} para converter ^\\circ em °."""
    n = len(itens)
    i = pos
    while i < n and itens[i][0] == " ":
        i += 1
    if i >= n:
        return False, pos

    if itens[i][0] == "{":
        sub, next_pos = _ler_grupo_ou_atomo(itens, i)
        if _extrair_texto_puro(sub).strip() == "\\circ":
            return True, next_pos
        return False, pos

    if itens[i][0] == "\\":
        j = i + 1
        while j < n and itens[j][0].isalpha():
            j += 1
        if "".join(it[0] for it in itens[i + 1 : j]) == "circ":
            return True, j
    return False, pos


def _eh_escapado_stream(
    itens: list[tuple[str, tuple[int, int, int]]],
    idx: int,
) -> bool:
    """Retorna True se o caractere em idx estiver precedido por numero impar de barras."""
    barras = 0
    k = idx - 1
    while k >= 0 and itens[k][0] == "\\":
        barras += 1
        k -= 1
    return (barras % 2) == 1


def _contem_comando_frac(itens: list[tuple[Any, ...]]) -> bool:
    """Verifica se itens contem \\frac, \\dfrac ou \\tfrac nao escapado."""
    n = len(itens)
    i = 0
    while i < n:
        if itens[i][0] == "\\" and not _eh_escapado_stream(itens, i):
            j = i + 1
            if j < n and itens[j][0].isalpha():
                while j < n and itens[j][0].isalpha():
                    j += 1
                cmd = "".join(it[0] for it in itens[i + 1 : j])
                if cmd in ("frac", "dfrac", "tfrac"):
                    return True
                i = j
                continue
        i += 1
    return False


def _ler_delimitador_left_right(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> tuple[tuple[Any, ...] | None, int]:
    """Le o delimitador imediatamente apos \\left ou \\right."""
    n = len(itens)
    k = pos
    while k < n and itens[k][0] == " ":
        k += 1
    if k >= n:
        return None, k

    item_k = itens[k]
    ch = item_k[0]
    if ch == ".":
        return None, k + 1
    if ch in ("(", ")", "[", "]", "|", "<", ">"):
        return _replace_item_char(item_k, ch), k + 1
    if ch == "\\" and k + 1 < n:
        nxt = itens[k + 1][0]
        if nxt in ("{", "}", "|"):
            return _replace_item_char(item_k, nxt), k + 2
        if nxt.isalpha():
            j = k + 1
            while j < n and itens[j][0].isalpha():
                j += 1
            cmd = "".join(it[0] for it in itens[k + 1 : j])
            mapa_delim = {
                "vert": "|",
                "lvert": "|",
                "rvert": "|",
                "mid": "|",
                "Vert": "|",
                "lVert": "|",
                "rVert": "|",
                "lbrace": "{",
                "rbrace": "}",
                "langle": "<",
                "rangle": ">",
            }
            if cmd in mapa_delim:
                return _replace_item_char(item_k, mapa_delim[cmd]), j
            return None, k
    return None, k


def _ler_limites_operador(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> tuple[
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
    int,
]:
    """Le limites subscrito (_) e sobrescrito (^) opcionais apos operador alto."""
    n = len(itens)
    k = pos
    sub: list[tuple[Any, ...]] = []
    sup: list[tuple[Any, ...]] = []
    visto_sub = False
    visto_sup = False

    for _ in range(3):
        while k < n and itens[k][0] == " ":
            k += 1
        if k >= n:
            break
        if itens[k][0] == "\\":
            j = k + 1
            while j < n and itens[j][0].isalpha():
                j += 1
            cmd = "".join(it[0] for it in itens[k + 1 : j])
            if cmd in ("limits", "nolimits"):
                k = j
                continue
            break
        if itens[k][0] == "_" and not visto_sub:
            arg, next_pos = _ler_grupo_ou_atomo(itens, k + 1)
            sub = arg
            k = next_pos
            visto_sub = True
            continue
        if itens[k][0] == "^" and not visto_sup:
            arg, next_pos = _ler_grupo_ou_atomo(itens, k + 1)
            sup = arg
            k = next_pos
            visto_sup = True
            continue
        break

    return sub, sup, k


def _encontrar_fechamento_dolar_simples(
    itens: list[tuple[Any, ...]],
    pos: int,
) -> int | None:
    """Encontra o '$' de fechamento de um trecho $...$ (regra estilo Pandoc)."""
    n = len(itens)
    if pos + 1 >= n or itens[pos][0] != "$" or _eh_escapado_stream(itens, pos):
        return None
    if _eh_dolar_moeda_brl(itens, pos):
        return None
    if itens[pos + 1][0] in ("$", " ", "\t", "\n"):
        return None

    j = pos + 1
    while j < n:
        ch_j = itens[j][0]
        if ch_j == "\n":
            return None
        if ch_j == "$" and not _eh_escapado_stream(itens, j):
            if j + 1 < n and itens[j + 1][0] == "$":
                j += 2
                continue
            if _eh_fechamento_dolar_moeda_brl(itens, pos, j):
                j += 1
                continue
            if itens[j - 1][0] not in (" ", "\t", "\n") and not (
                j + 1 < n and itens[j + 1][0].isdigit()
            ):
                return j
        j += 1
    return None


def _encontrar_fechamento_delimitador(
    itens: list[tuple[str, tuple[int, int, int]]],
    start: int,
    par: tuple[str, str],
) -> int | None:
    """Localiza fechamento de delimitador de 2 caracteres ($$, \\) ou \\])."""
    n = len(itens)
    c0, c1 = par
    j = start
    while j + 1 < n:
        if (
            itens[j][0] == c0
            and itens[j + 1][0] == c1
            and not _eh_escapado_stream(itens, j)
        ):
            return j
        j += 1
    return None


def tokenizar_latex_paragrafo(
    itens: list[tuple[Any, ...]],
    modo: str = "normal",
    vetor: bool = False,
    bloco: bool = False,
    em_matematica: bool | None = None,
) -> list[RenderItem]:
    """Converte um paragrafo colorido com sintaxe LaTeX Niveis 1, 2 e 3 em RenderItems."""
    return _tokenizar_latex_impl(
        itens,
        modo=modo,
        vetor=vetor,
        bloco=bloco,
        em_matematica=em_matematica,
        _depth=0,
    )


def _tokenizar_latex_impl(
    itens: list[tuple[Any, ...]],
    modo: str = "normal",
    vetor: bool = False,
    bloco: bool = False,
    em_matematica: bool | None = None,
    _depth: int = 0,
) -> list[RenderItem]:
    """Implementacao interna do tokenizador LaTeX com limite de profundidade."""
    if _depth >= _MAX_LATEX_DEPTH:
        out_lit: list[RenderItem] = []
        for item_l in itens:
            hl_l, ul_l, st_l = _unpack_style(item_l)
            out_lit.append(
                RenderToken(
                    item_l[0],
                    item_l[1],
                    modo=modo,
                    vetor=vetor,
                    highlight_rgb=hl_l,
                    underline=ul_l,
                    strikethrough=st_l,
                )
            )
        return out_lit

    out: list[RenderItem] = []
    n = len(itens)
    i = 0
    in_math = bloco if em_matematica is None else em_matematica
    apos_cmd_latex = False

    while i < n:
        item_i = itens[i]
        ch = item_i[0]
        rgb = item_i[1]
        hl_rgb, ul, st = _unpack_style(item_i)

        # Delimitadores $ e $$
        if ch == "$":
            if not in_math:
                if i + 1 < n and itens[i + 1][0] == "$":
                    close_pos = _encontrar_fechamento_delimitador(
                        itens, i + 2, ("$", "$")
                    )
                    if close_pos is not None:
                        out.extend(
                            _tokenizar_latex_impl(
                                itens[i + 2 : close_pos],
                                modo=modo,
                                vetor=vetor,
                                bloco=bloco,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                        i = close_pos + 2
                        apos_cmd_latex = True
                        continue
                    item_nxt = itens[i + 1]
                    hl_nxt, ul_nxt, st_nxt = _unpack_style(item_nxt)
                    out.append(
                        RenderToken(
                            "$",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    out.append(
                        RenderToken(
                            "$",
                            item_nxt[1],
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_nxt,
                            underline=ul_nxt,
                            strikethrough=st_nxt,
                        )
                    )
                    i += 2
                    apos_cmd_latex = False
                    continue

                close_pos = _encontrar_fechamento_dolar_simples(itens, i)
                if close_pos is not None:
                    out.extend(
                        _tokenizar_latex_impl(
                            itens[i + 1 : close_pos],
                            modo=modo,
                            vetor=vetor,
                            bloco=bloco,
                            em_matematica=True,
                            _depth=_depth + 1,
                        )
                    )
                    i = close_pos + 1
                    apos_cmd_latex = True
                    continue
                out.append(
                    RenderToken(
                        "$",
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                i += 1
                apos_cmd_latex = False
                continue

            if i + 1 < n and itens[i + 1][0] == "$":
                i += 2
            else:
                i += 1
            continue

        # Chaves de agrupamento em modo matematico; literais em prosa
        if ch in ("{", "}"):
            if not in_math:
                out.append(
                    RenderToken(
                        ch,
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                apos_cmd_latex = False
            i += 1
            continue

        # Operadores altos literais em bloco de equacao
        if bloco and modo == "normal" and ch in _OPERADORES_ALTOS:
            sub_itens, sup_itens, next_pos = _ler_limites_operador(itens, i + 1)
            sub_toks = (
                _tokenizar_latex_impl(
                    sub_itens,
                    modo="sub",
                    vetor=False,
                    bloco=False,
                    em_matematica=True,
                    _depth=_depth + 1,
                )
                if sub_itens
                else []
            )
            sup_toks = (
                _tokenizar_latex_impl(
                    sup_itens,
                    modo="sup",
                    vetor=False,
                    bloco=False,
                    em_matematica=True,
                    _depth=_depth + 1,
                )
                if sup_itens
                else []
            )
            out.append(
                TallOpToken(
                    ch,
                    rgb,
                    sub=tuple(sub_toks),
                    sup=tuple(sup_toks),
                    highlight_rgb=hl_rgb,
                    underline=ul,
                    strikethrough=st,
                )
            )
            i = next_pos
            apos_cmd_latex = True
            continue

        # Sobrescrito
        if ch == "^":
            is_deg, next_pos = _eh_circ_sobrescrito(itens, i + 1)
            if is_deg:
                out.append(
                    RenderToken(
                        "°",
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                i = next_pos
                apos_cmd_latex = True
                continue
            if in_math or apos_cmd_latex:
                j = i + 1
                while j < n and itens[j][0] == " ":
                    j += 1
                if j < n:
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        out.extend(
                            _tokenizar_latex_impl(
                                arg,
                                modo="sup",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
            out.append(
                RenderToken(
                    "^",
                    rgb,
                    modo=modo,
                    vetor=vetor,
                    highlight_rgb=hl_rgb,
                    underline=ul,
                    strikethrough=st,
                )
            )
            i += 1
            apos_cmd_latex = False
            continue

        # Subscrito
        if ch == "_":
            if in_math or apos_cmd_latex:
                j = i + 1
                while j < n and itens[j][0] == " ":
                    j += 1
                if j < n:
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        out.extend(
                            _tokenizar_latex_impl(
                                arg,
                                modo="sub",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
            out.append(
                RenderToken(
                    "_",
                    rgb,
                    modo=modo,
                    vetor=vetor,
                    highlight_rgb=hl_rgb,
                    underline=ul,
                    strikethrough=st,
                )
            )
            i += 1
            apos_cmd_latex = False
            continue

        # Comandos iniciados por barra invertida
        if ch == "\\":
            if i + 1 >= n:
                if not in_math:
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                i += 1
                apos_cmd_latex = False
                continue

            nxt = itens[i + 1][0]

            # Quebra de linha / separador explicitamente tratado (\\)
            if nxt == "\\":
                k = i + 2
                if in_math:
                    if k < n and itens[k][0] == "*":
                        k += 1
                    _, k = _ler_colchetes_opcional(itens, k)
                while k < n and itens[k][0] == " ":
                    k += 1
                prev_is_space = bool(
                    out and isinstance(out[-1], RenderToken) and out[-1].char == " "
                )
                if out and not prev_is_space and k < n:
                    out.append(
                        RenderToken(
                            " ",
                            rgb,
                            modo=modo,
                            vetor=False,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                i = k
                apos_cmd_latex = False
                continue

            # Delimitadores \( \), \[ \]
            if nxt in ("(", ")", "[", "]"):
                if not in_math and nxt in ("(", "["):
                    close_par = ("\\", ")") if nxt == "(" else ("\\", "]")
                    close_pos = _encontrar_fechamento_delimitador(
                        itens, i + 2, close_par
                    )
                    if close_pos is not None:
                        out.extend(
                            _tokenizar_latex_impl(
                                itens[i + 2 : close_pos],
                                modo=modo,
                                vetor=vetor,
                                bloco=bloco,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                        i = close_pos + 2
                        apos_cmd_latex = True
                        continue
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    i += 1
                    apos_cmd_latex = False
                    continue
                i += 2
                apos_cmd_latex = in_math
                continue

            # Espacos finos / medios / negativos
            if nxt in (",", ";", ":", "!", " "):
                if nxt != "!":
                    escala_esp = (
                        0.55 if nxt == "," else (0.85 if nxt == ";" else 1.0)
                    )
                    prev_is_space = bool(
                        out and isinstance(out[-1], RenderToken) and out[-1].char == " "
                    )
                    k = i + 2
                    if prev_is_space:
                        if k < n and itens[k][0] == " ":
                            k += 1
                    elif out and k < n and itens[k][0] != " ":
                        out.append(
                            RenderToken(
                                " ",
                                rgb,
                                modo=modo,
                                vetor=False,
                                escala_mult=escala_esp,
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                    i = k
                else:
                    i += 2
                apos_cmd_latex = True
                continue

            # Pontuacao escapada
            if nxt in _LATEX_ESCAPED_CHARS:
                out.append(
                    RenderToken(
                        _LATEX_ESCAPED_CHARS[nxt],
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                i += 2
                apos_cmd_latex = True
                continue

            if nxt.isalpha():
                j = i + 1
                while j < n and itens[j][0].isalpha():
                    j += 1
                cmd = "".join(it[0] for it in itens[i + 1 : j])
                if cmd == "operatorname" and j < n and itens[j][0] == "*":
                    j += 1

                if not in_math and cmd not in _LATEX_COMANDOS_CONHECIDOS:
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    i += 1
                    apos_cmd_latex = False
                    continue

                if cmd == "begin":
                    if _depth < _MAX_LATEX_DEPTH:
                        env_name, after_begin = _ler_comando_ambiente(itens, i, "begin")
                        if env_name in _LATEX_LEVEL3_ENVS:
                            body, after_end = _encontrar_fim_ambiente(
                                itens, after_begin, env_name
                            )
                            if body is not None:
                                raw_rows = _dividir_linhas_e_colunas(body)
                                tok_rows: list[tuple[tuple[RenderItem, ...], ...]] = []
                                for raw_row in raw_rows:
                                    tok_cells: list[tuple[RenderItem, ...]] = []
                                    for raw_cell in raw_row:
                                        cell_toks = (
                                            _tokenizar_latex_impl(
                                                raw_cell,
                                                modo="normal",
                                                vetor=False,
                                                bloco=True,
                                                em_matematica=True,
                                                _depth=_depth + 1,
                                            )
                                            if raw_cell
                                            else []
                                        )
                                        tok_cells.append(tuple(cell_toks))
                                    tok_rows.append(tuple(tok_cells))
                                rows_tuple = tuple(tok_rows)
                                if env_name in _LATEX_MATRIX_ENVS:
                                    d_esq, d_dir = _LATEX_MATRIX_ENVS[env_name]
                                    out.append(
                                        MatrixToken(
                                            linhas=rows_tuple,
                                            delimitador_esq=d_esq,
                                            delimitador_dir=d_dir,
                                            rgb=rgb,
                                            ambiente=env_name,
                                            highlight_rgb=hl_rgb,
                                            underline=ul,
                                            strikethrough=st,
                                        )
                                    )
                                elif env_name in _LATEX_CASES_ENVS:
                                    out.append(
                                        CasesToken(
                                            linhas=rows_tuple,
                                            rgb=rgb,
                                            highlight_rgb=hl_rgb,
                                            underline=ul,
                                            strikethrough=st,
                                        )
                                    )
                                else:
                                    out.append(
                                        AlignedToken(
                                            linhas=rows_tuple,
                                            rgb=rgb,
                                            ambiente=env_name,
                                            highlight_rgb=hl_rgb,
                                            underline=ul,
                                            strikethrough=st,
                                        )
                                    )
                                i = after_end
                                apos_cmd_latex = True
                                continue
                    # Degradacao segura: ambiente desconhecido ou malformado vira literal
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    for fn_item in itens[i + 1 : j]:
                        fn_hl, fn_ul, fn_st = _unpack_style(fn_item)
                        out.append(
                            RenderToken(
                                fn_item[0],
                                fn_item[1],
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=fn_hl,
                                underline=fn_ul,
                                strikethrough=fn_st,
                            )
                        )
                    i = j
                    apos_cmd_latex = False
                    continue

                if cmd == "end":
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    for fn_item in itens[i + 1 : j]:
                        fn_hl, fn_ul, fn_st = _unpack_style(fn_item)
                        out.append(
                            RenderToken(
                                fn_item[0],
                                fn_item[1],
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=fn_hl,
                                underline=fn_ul,
                                strikethrough=fn_st,
                            )
                        )
                    i = j
                    apos_cmd_latex = False
                    continue

                if cmd in ("quad", "qquad"):
                    mult_q = 1.8 if cmd == "quad" else 3.2
                    k = j
                    if k < n and itens[k][0] == " ":
                        k += 1
                    prev_is_space = bool(
                        out and isinstance(out[-1], RenderToken) and out[-1].char == " "
                    )
                    if prev_is_space:
                        prev_tok = out[-1]
                        assert isinstance(prev_tok, RenderToken)
                        out[-1] = RenderToken(
                            " ",
                            prev_tok.rgb,
                            modo=prev_tok.modo,
                            vetor=False,
                            escala_mult=max(prev_tok.escala_mult, mult_q),
                            highlight_rgb=prev_tok.highlight_rgb,
                            underline=prev_tok.underline,
                            strikethrough=prev_tok.strikethrough,
                        )
                    elif out and k < n and itens[k][0] != " ":
                        out.append(
                            RenderToken(
                                " ",
                                rgb,
                                modo=modo,
                                vetor=False,
                                escala_mult=mult_q,
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                    i = k
                    apos_cmd_latex = True
                    continue

                if cmd in ("left", "right"):
                    delim_info, next_pos = _ler_delimitador_left_right(itens, j)
                    if delim_info is not None:
                        delim_ch = delim_info[0]
                        delim_rgb = delim_info[1]
                        d_hl, d_ul, d_st = _unpack_style(delim_info)
                        if bloco and modo == "normal" and delim_ch in _DELIMITADOR_PARA_2L:
                            out.append(
                                RenderToken(
                                    _DELIMITADOR_PARA_2L[delim_ch],
                                    delim_rgb,
                                    modo=modo,
                                    vetor=False,
                                    escala_mult=_ESCALA_DELIMITADOR_2L,
                                    alinhar_centro=True,
                                    fallback_char=delim_ch,
                                    highlight_rgb=d_hl,
                                    underline=d_ul,
                                    strikethrough=d_st,
                                )
                            )
                        else:
                            out.append(
                                RenderToken(
                                    delim_ch,
                                    delim_rgb,
                                    modo=modo,
                                    vetor=False,
                                    highlight_rgb=d_hl,
                                    underline=d_ul,
                                    strikethrough=d_st,
                                )
                            )
                    i = next_pos
                    apos_cmd_latex = True
                    continue

                if cmd in ("dots", "ldots"):
                    for _ in range(3):
                        out.append(
                            RenderToken(
                                ".",
                                rgb,
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                    i = j
                    apos_cmd_latex = True
                    continue

                if cmd in ("cdots", "vdots", "ddots"):
                    mapa_ret = {"cdots": "⋯", "vdots": "⋮", "ddots": "⋱"}
                    out.append(
                        RenderToken(
                            mapa_ret[cmd],
                            rgb,
                            modo=modo,
                            vetor=False,
                            alinhar_centro=True,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    i = j
                    apos_cmd_latex = True
                    continue

                if cmd == "boxed":
                    if _depth < _MAX_LATEX_DEPTH:
                        arg_b, next_pos_b = _ler_grupo_estrito(itens, j)
                        if arg_b is not None:
                            inner_toks = (
                                _tokenizar_latex_impl(
                                    arg_b,
                                    modo=modo,
                                    vetor=vetor,
                                    bloco=bloco,
                                    em_matematica=True,
                                    _depth=_depth + 1,
                                )
                                if arg_b
                                else []
                            )
                            out.append(
                                BoxedToken(
                                    conteudo=tuple(inner_toks),
                                    rgb=rgb,
                                    bloco=(bloco and modo == "normal"),
                                    highlight_rgb=hl_rgb,
                                    underline=ul,
                                    strikethrough=st,
                                )
                            )
                            i = next_pos_b
                            apos_cmd_latex = True
                            continue
                    # Degradacao segura: \boxed sem '}' vira texto literal
                    out.append(
                        RenderToken(
                            "\\",
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    for fn_item in itens[i + 1 : j]:
                        fn_hl, fn_ul, fn_st = _unpack_style(fn_item)
                        out.append(
                            RenderToken(
                                fn_item[0],
                                fn_item[1],
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=fn_hl,
                                underline=fn_ul,
                                strikethrough=fn_st,
                            )
                        )
                    i = j
                    apos_cmd_latex = False
                    continue

                if cmd in ("frac", "dfrac", "tfrac"):
                    num, pos_a = _ler_grupo_ou_atomo(itens, j)
                    den, pos_b = _ler_grupo_ou_atomo(itens, pos_a)
                    if (
                        bloco
                        and modo == "normal"
                        and num
                        and den
                        and not _contem_comando_frac(num)
                        and not _contem_comando_frac(den)
                    ):
                        num_toks = _tokenizar_latex_impl(
                            num,
                            modo="normal",
                            vetor=False,
                            bloco=False,
                            em_matematica=True,
                            _depth=_depth + 1,
                        )
                        den_toks = _tokenizar_latex_impl(
                            den,
                            modo="normal",
                            vetor=False,
                            bloco=False,
                            em_matematica=True,
                            _depth=_depth + 1,
                        )
                        if num_toks and den_toks:
                            out.append(
                                FractionToken(
                                    tuple(num_toks),
                                    tuple(den_toks),
                                    rgb,
                                    highlight_rgb=hl_rgb,
                                    underline=ul,
                                    strikethrough=st,
                                )
                            )
                            i = pos_b
                            apos_cmd_latex = True
                            continue
                    out.append(
                        RenderToken(
                            "(",
                            rgb,
                            modo=modo,
                            vetor=False,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    if num:
                        out.extend(
                            _tokenizar_latex_impl(
                                num,
                                modo=modo,
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                    if den:
                        out.append(
                            RenderToken(
                                "/",
                                rgb,
                                modo=modo,
                                vetor=False,
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                        out.extend(
                            _tokenizar_latex_impl(
                                den,
                                modo=modo,
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                    out.append(
                        RenderToken(
                            ")",
                            rgb,
                            modo=modo,
                            vetor=False,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    i = pos_b
                    apos_cmd_latex = True
                    continue

                if cmd == "sqrt":
                    opt_idx, k = _ler_colchetes_opcional(itens, j)
                    while k < n and itens[k][0] == " ":
                        k += 1
                    if k < n and (itens[k][0] == "{" or opt_idx is not None):
                        arg, next_pos = _ler_grupo_ou_atomo(itens, k)
                        inner_toks = (
                            _tokenizar_latex_impl(
                                arg,
                                modo="normal",
                                vetor=False,
                                bloco=bloco,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                            if arg
                            else []
                        )
                        indice_toks = (
                            _tokenizar_latex_impl(
                                opt_idx,
                                modo="normal",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                            if opt_idx
                            else []
                        )
                        if inner_toks:
                            out.append(
                                SqrtToken(
                                    tuple(inner_toks),
                                    rgb,
                                    modo=modo,
                                    bloco=(bloco and modo == "normal"),
                                    indice=tuple(indice_toks),
                                    highlight_rgb=hl_rgb,
                                    underline=ul,
                                    strikethrough=st,
                                )
                            )
                        else:
                            out.append(
                                RenderToken(
                                    "√",
                                    rgb,
                                    modo=modo,
                                    vetor=vetor,
                                    highlight_rgb=hl_rgb,
                                    underline=ul,
                                    strikethrough=st,
                                )
                            )
                        i = next_pos
                    else:
                        out.append(
                            RenderToken(
                                "√",
                                rgb,
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                        i = j
                    apos_cmd_latex = True
                    continue

                if cmd in ("vec", "overrightarrow"):
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        out.extend(
                            _tokenizar_latex_impl(
                                arg,
                                modo=modo,
                                vetor=True,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                        )
                        i = next_pos
                    else:
                        i = next_pos if next_pos > j else j
                    apos_cmd_latex = True
                    continue

                if cmd == "mathbb":
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        chave = _extrair_texto_puro(arg).strip()
                        if chave in _LATEX_MATHBB:
                            arg0 = arg[0]
                            a_hl, a_ul, a_st = _unpack_style(arg0)
                            out.append(
                                RenderToken(
                                    _LATEX_MATHBB[chave],
                                    arg0[1],
                                    modo=modo,
                                    vetor=vetor,
                                    highlight_rgb=a_hl,
                                    underline=a_ul,
                                    strikethrough=a_st,
                                )
                            )
                        else:
                            out.extend(
                                _tokenizar_latex_impl(
                                    arg,
                                    modo=modo,
                                    vetor=vetor,
                                    bloco=False,
                                    em_matematica=True,
                                    _depth=_depth + 1,
                                )
                            )
                        i = next_pos
                    else:
                        i = next_pos if next_pos > j else j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_UNWRAP_CMDS:
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        is_text_mode = cmd in _LATEX_TEXT_MODE_CMDS
                        out.extend(
                            _tokenizar_latex_impl(
                                arg,
                                modo=modo,
                                vetor=vetor,
                                bloco=False if is_text_mode else bloco,
                                em_matematica=False if is_text_mode else True,
                                _depth=_depth + 1,
                            )
                        )
                        if (
                            is_text_mode
                            and out
                            and isinstance(out[-1], RenderToken)
                            and out[-1].char == " "
                            and out[-1].modo == modo
                        ):
                            while next_pos < n and itens[next_pos][0] == " ":
                                next_pos += 1
                        i = next_pos
                    else:
                        i = next_pos if next_pos > j else j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_SIMBOLOS_NIVEL1:
                    simb = _LATEX_SIMBOLOS_NIVEL1[cmd]
                    if bloco and modo == "normal" and simb in _OPERADORES_ALTOS:
                        sub_itens, sup_itens, next_pos = _ler_limites_operador(itens, j)
                        sub_toks = (
                            _tokenizar_latex_impl(
                                sub_itens,
                                modo="sub",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                            if sub_itens
                            else []
                        )
                        sup_toks = (
                            _tokenizar_latex_impl(
                                sup_itens,
                                modo="sup",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                                _depth=_depth + 1,
                            )
                            if sup_itens
                            else []
                        )
                        out.append(
                            TallOpToken(
                                simb,
                                rgb,
                                sub=tuple(sub_toks),
                                sup=tuple(sup_toks),
                                highlight_rgb=hl_rgb,
                                underline=ul,
                                strikethrough=st,
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
                    out.append(
                        RenderToken(
                            simb,
                            rgb,
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=hl_rgb,
                            underline=ul,
                            strikethrough=st,
                        )
                    )
                    if cmd == "partial":
                        j = _pular_espaco_apos_partial(itens, j)
                    i = j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_TEXTO_FUNCOES:
                    for fn_item in itens[i + 1 : j]:
                        fn_hl, fn_ul, fn_st = _unpack_style(fn_item)
                        out.append(
                            RenderToken(
                                fn_item[0],
                                fn_item[1],
                                modo=modo,
                                vetor=vetor,
                                highlight_rgb=fn_hl,
                                underline=fn_ul,
                                strikethrough=fn_st,
                            )
                        )
                    i = j
                    apos_cmd_latex = True
                    continue

                # Comando desconhecido em modo matematico: emite nome sem a barra
                for fn_item in itens[i + 1 : j]:
                    fn_hl, fn_ul, fn_st = _unpack_style(fn_item)
                    out.append(
                        RenderToken(
                            fn_item[0],
                            fn_item[1],
                            modo=modo,
                            vetor=vetor,
                            highlight_rgb=fn_hl,
                            underline=fn_ul,
                            strikethrough=fn_st,
                        )
                    )
                i = j
                apos_cmd_latex = True
                continue

            # Outro escape de 1 caractere
            if in_math:
                out.append(
                    RenderToken(
                        nxt,
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                i += 2
            else:
                out.append(
                    RenderToken(
                        "\\",
                        rgb,
                        modo=modo,
                        vetor=vetor,
                        highlight_rgb=hl_rgb,
                        underline=ul,
                        strikethrough=st,
                    )
                )
                i += 1
            apos_cmd_latex = False
            continue

        out.append(
            RenderToken(
                ch,
                rgb,
                modo=modo,
                vetor=vetor,
                highlight_rgb=hl_rgb,
                underline=ul,
                strikethrough=st,
            )
        )
        i += 1
        apos_cmd_latex = False

    if bloco and modo == "normal":
        tem_elemento_alto = any(_contem_elemento_alto(t) for t in out)
        if not tem_elemento_alto:
            out = [
                RenderToken(
                    t.fallback_char,
                    t.rgb,
                    modo=t.modo,
                    vetor=t.vetor,
                    highlight_rgb=t.highlight_rgb,
                    underline=t.underline,
                    strikethrough=t.strikethrough,
                )
                if isinstance(t, RenderToken) and t.fallback_char is not None
                else t
                for t in out
            ]
    return out
