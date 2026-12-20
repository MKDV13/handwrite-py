"""Parser e tokenizador LaTeX Niveis 1 e 2 para o motor handwrite-py."""

from __future__ import annotations

from dataclasses import dataclass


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
}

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


RenderItem = RenderToken | FractionToken | TallOpToken | SqrtToken


def _contem_elemento_alto(item: RenderItem) -> bool:
    """Retorna True se o item for alto ou contiver elemento alto em subarvore."""
    if isinstance(item, (FractionToken, TallOpToken)):
        return True
    if isinstance(item, SqrtToken):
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
            "frac",
            "dfrac",
            "tfrac",
            "sqrt",
            "vec",
            "overrightarrow",
            "mathbb",
        }
    )
)


def _pular_espaco_apos_partial(
    itens: list[tuple[str, tuple[int, int, int]]],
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
        if "".join(c for c, _ in itens[k + 1 : j]) not in _LATEX_CMDS_NAO_OPERANDO:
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


def _ler_grupo_ou_atomo(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[list[tuple[str, tuple[int, int, int]]], int]:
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
            cmd_nome = "".join(ch for ch, _ in itens[pos + 1 : i]).rstrip("*")
            if cmd_nome == "sqrt":
                _, after_opt = _ler_colchetes_opcional(itens, i)
                sub, next_pos = _ler_grupo_ou_atomo(itens, after_opt)
                if sub:
                    return itens[pos:next_pos], next_pos
                return itens[pos:after_opt], after_opt
            if cmd_nome in _LATEX_UNWRAP_CMDS or cmd_nome in ("mathbb", "vec", "overrightarrow"):
                sub, next_pos = _ler_grupo_ou_atomo(itens, i)
                if sub:
                    return itens[pos:next_pos], next_pos
            if cmd_nome in ("frac", "dfrac", "tfrac"):
                _, pos_a = _ler_grupo_ou_atomo(itens, i)
                _, pos_b = _ler_grupo_ou_atomo(itens, pos_a)
                return itens[pos:pos_b], pos_b
            return itens[pos:i], i
        if i < n:
            return itens[pos : i + 1], i + 1
        return itens[pos : pos + 1], pos + 1

    return [itens[pos]], pos + 1


def _extrair_texto_puro(itens: list[tuple[str, tuple[int, int, int]]]) -> str:
    return "".join(ch for ch, _ in itens)


def _eh_circ_sobrescrito(
    itens: list[tuple[str, tuple[int, int, int]]],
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
        if "".join(ch for ch, _ in itens[i + 1 : j]) == "circ":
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


def _contem_comando_frac(itens: list[tuple[str, tuple[int, int, int]]]) -> bool:
    """Verifica se itens contem \\frac, \\dfrac ou \\tfrac nao escapado."""
    n = len(itens)
    i = 0
    while i < n:
        if itens[i][0] == "\\" and not _eh_escapado_stream(itens, i):
            j = i + 1
            if j < n and itens[j][0].isalpha():
                while j < n and itens[j][0].isalpha():
                    j += 1
                cmd = "".join(ch for ch, _ in itens[i + 1 : j])
                if cmd in ("frac", "dfrac", "tfrac"):
                    return True
                i = j
                continue
        i += 1
    return False


def _ler_delimitador_left_right(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[tuple[str, tuple[int, int, int]] | None, int]:
    """Le o delimitador imediatamente apos \\left ou \\right."""
    n = len(itens)
    k = pos
    while k < n and itens[k][0] == " ":
        k += 1
    if k >= n:
        return None, k

    ch, rgb = itens[k]
    if ch == ".":
        return None, k + 1
    if ch in ("(", ")", "[", "]", "|", "<", ">"):
        return (ch, rgb), k + 1
    if ch == "\\" and k + 1 < n:
        nxt = itens[k + 1][0]
        if nxt in ("{", "}", "|"):
            return (nxt, rgb), k + 2
        if nxt.isalpha():
            j = k + 1
            while j < n and itens[j][0].isalpha():
                j += 1
            cmd = "".join(c for c, _ in itens[k + 1 : j])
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
                return (mapa_delim[cmd], rgb), j
            return None, k
    return None, k


def _ler_limites_operador(
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[
    list[tuple[str, tuple[int, int, int]]],
    list[tuple[str, tuple[int, int, int]]],
    int,
]:
    """Le limites subscrito (_) e sobrescrito (^) opcionais apos operador alto."""
    n = len(itens)
    k = pos
    sub: list[tuple[str, tuple[int, int, int]]] = []
    sup: list[tuple[str, tuple[int, int, int]]] = []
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
            cmd = "".join(c for c, _ in itens[k + 1 : j])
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
    itens: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> int | None:
    """Encontra o '$' de fechamento de um trecho $...$ (regra estilo Pandoc)."""
    n = len(itens)
    if pos + 1 >= n or itens[pos][0] != "$" or _eh_escapado_stream(itens, pos):
        return None
    if itens[pos + 1][0] in ("$", " ", "\t", "\n"):
        return None

    j = pos + 1
    while j < n:
        if itens[j][0] == "$" and not _eh_escapado_stream(itens, j):
            if j + 1 < n and itens[j + 1][0] == "$":
                j += 2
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
    itens: list[tuple[str, tuple[int, int, int]]],
    modo: str = "normal",
    vetor: bool = False,
    bloco: bool = False,
    em_matematica: bool | None = None,
) -> list[RenderItem]:
    """Converte um paragrafo colorido com sintaxe LaTeX Niveis 1 e 2 em RenderItems."""
    out: list[RenderItem] = []
    n = len(itens)
    i = 0
    in_math = bloco if em_matematica is None else em_matematica
    apos_cmd_latex = False

    while i < n:
        ch, rgb = itens[i]

        # Delimitadores $ e $$
        if ch == "$":
            if not in_math:
                if i + 1 < n and itens[i + 1][0] == "$":
                    close_pos = _encontrar_fechamento_delimitador(
                        itens, i + 2, ("$", "$")
                    )
                    if close_pos is not None:
                        out.extend(
                            tokenizar_latex_paragrafo(
                                itens[i + 2 : close_pos],
                                modo=modo,
                                vetor=vetor,
                                bloco=bloco,
                                em_matematica=True,
                            )
                        )
                        i = close_pos + 2
                        apos_cmd_latex = True
                        continue
                    out.append(RenderToken("$", rgb, modo=modo, vetor=vetor))
                    i += 1
                    apos_cmd_latex = False
                    continue

                close_pos = _encontrar_fechamento_dolar_simples(itens, i)
                if close_pos is not None:
                    out.extend(
                        tokenizar_latex_paragrafo(
                            itens[i + 1 : close_pos],
                            modo=modo,
                            vetor=vetor,
                            bloco=bloco,
                            em_matematica=True,
                        )
                    )
                    i = close_pos + 1
                    apos_cmd_latex = True
                    continue
                out.append(RenderToken("$", rgb, modo=modo, vetor=vetor))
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
                out.append(RenderToken(ch, rgb, modo=modo, vetor=vetor))
                apos_cmd_latex = False
            i += 1
            continue

        # Operadores altos literais em bloco de equacao
        if bloco and modo == "normal" and ch in _OPERADORES_ALTOS:
            sub_itens, sup_itens, next_pos = _ler_limites_operador(itens, i + 1)
            sub_toks = (
                tokenizar_latex_paragrafo(
                    sub_itens, modo="sub", vetor=False, bloco=False, em_matematica=True
                )
                if sub_itens
                else []
            )
            sup_toks = (
                tokenizar_latex_paragrafo(
                    sup_itens, modo="sup", vetor=False, bloco=False, em_matematica=True
                )
                if sup_itens
                else []
            )
            out.append(TallOpToken(ch, rgb, sub=tuple(sub_toks), sup=tuple(sup_toks)))
            i = next_pos
            apos_cmd_latex = True
            continue

        # Sobrescrito
        if ch == "^":
            is_deg, next_pos = _eh_circ_sobrescrito(itens, i + 1)
            if is_deg:
                out.append(RenderToken("°", rgb, modo=modo, vetor=vetor))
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
                            tokenizar_latex_paragrafo(
                                arg,
                                modo="sup",
                                vetor=vetor,
                                bloco=False,
                                em_matematica=True,
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
            out.append(RenderToken("^", rgb, modo=modo, vetor=vetor))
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
                            tokenizar_latex_paragrafo(
                                arg,
                                modo="sub",
                                vetor=vetor,
                                bloco=False,
                                em_matematica=True,
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
            out.append(RenderToken("_", rgb, modo=modo, vetor=vetor))
            i += 1
            apos_cmd_latex = False
            continue

        # Comandos iniciados por barra invertida
        if ch == "\\":
            if i + 1 >= n:
                if not in_math:
                    out.append(RenderToken("\\", rgb, modo=modo, vetor=vetor))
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
                    out.append(RenderToken(" ", rgb, modo=modo, vetor=False))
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
                            tokenizar_latex_paragrafo(
                                itens[i + 2 : close_pos],
                                modo=modo,
                                vetor=vetor,
                                bloco=bloco,
                                em_matematica=True,
                            )
                        )
                        i = close_pos + 2
                        apos_cmd_latex = True
                        continue
                    out.append(RenderToken("\\", rgb, modo=modo, vetor=vetor))
                    i += 1
                    apos_cmd_latex = False
                    continue
                i += 2
                apos_cmd_latex = in_math
                continue

            # Espacos finos / negativos
            if nxt in (",", ";", ":", "!", " "):
                if nxt != "!":
                    prev_is_space = bool(
                        out and isinstance(out[-1], RenderToken) and out[-1].char == " "
                    )
                    k = i + 2
                    if prev_is_space:
                        if k < n and itens[k][0] == " ":
                            k += 1
                    elif out and k < n and itens[k][0] != " ":
                        out.append(RenderToken(" ", rgb, modo=modo, vetor=False))
                    i = k
                else:
                    i += 2
                apos_cmd_latex = True
                continue

            # Pontuacao escapada
            if nxt in _LATEX_ESCAPED_CHARS:
                out.append(
                    RenderToken(_LATEX_ESCAPED_CHARS[nxt], rgb, modo=modo, vetor=vetor)
                )
                i += 2
                apos_cmd_latex = True
                continue

            if nxt.isalpha():
                j = i + 1
                while j < n and itens[j][0].isalpha():
                    j += 1
                cmd = "".join(c for c, _ in itens[i + 1 : j])
                if cmd == "operatorname" and j < n and itens[j][0] == "*":
                    j += 1

                if not in_math and cmd not in _LATEX_COMANDOS_CONHECIDOS:
                    out.append(RenderToken("\\", rgb, modo=modo, vetor=vetor))
                    i += 1
                    apos_cmd_latex = False
                    continue

                if cmd in ("quad", "qquad"):
                    prev_is_space = bool(
                        out and isinstance(out[-1], RenderToken) and out[-1].char == " "
                    )
                    k = j
                    if prev_is_space:
                        if k < n and itens[k][0] == " ":
                            k += 1
                    elif out and k < n and itens[k][0] != " ":
                        out.append(RenderToken(" ", rgb, modo=modo, vetor=False))
                    i = k
                    apos_cmd_latex = True
                    continue

                if cmd in ("left", "right"):
                    if bloco and modo == "normal":
                        delim_info, next_pos = _ler_delimitador_left_right(itens, j)
                        if delim_info is not None:
                            delim_ch, delim_rgb = delim_info
                            if delim_ch in _DELIMITADOR_PARA_2L:
                                out.append(
                                    RenderToken(
                                        _DELIMITADOR_PARA_2L[delim_ch],
                                        delim_rgb,
                                        modo=modo,
                                        vetor=False,
                                        escala_mult=_ESCALA_DELIMITADOR_2L,
                                        alinhar_centro=True,
                                        fallback_char=delim_ch,
                                    )
                                )
                            else:
                                out.append(
                                    RenderToken(
                                        delim_ch, delim_rgb, modo=modo, vetor=False
                                    )
                                )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
                    k = j
                    while k < n and itens[k][0] == " ":
                        k += 1
                    if k < n and itens[k][0] == ".":
                        k += 1
                    i = k
                    apos_cmd_latex = True
                    continue

                if cmd in ("dots", "ldots", "cdots"):
                    for _ in range(3):
                        out.append(RenderToken(".", rgb, modo=modo, vetor=vetor))
                    i = j
                    apos_cmd_latex = True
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
                        num_toks = tokenizar_latex_paragrafo(
                            num,
                            modo="normal",
                            vetor=False,
                            bloco=False,
                            em_matematica=True,
                        )
                        den_toks = tokenizar_latex_paragrafo(
                            den,
                            modo="normal",
                            vetor=False,
                            bloco=False,
                            em_matematica=True,
                        )
                        if num_toks and den_toks:
                            out.append(
                                FractionToken(tuple(num_toks), tuple(den_toks), rgb)
                            )
                            i = pos_b
                            apos_cmd_latex = True
                            continue
                    out.append(RenderToken("(", rgb, modo=modo, vetor=False))
                    if num:
                        out.extend(
                            tokenizar_latex_paragrafo(
                                num,
                                modo=modo,
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                            )
                        )
                    if den:
                        out.append(RenderToken("/", rgb, modo=modo, vetor=False))
                        out.extend(
                            tokenizar_latex_paragrafo(
                                den,
                                modo=modo,
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                            )
                        )
                    out.append(RenderToken(")", rgb, modo=modo, vetor=False))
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
                            tokenizar_latex_paragrafo(
                                arg,
                                modo="normal",
                                vetor=False,
                                bloco=bloco,
                                em_matematica=True,
                            )
                            if arg
                            else []
                        )
                        indice_toks = (
                            tokenizar_latex_paragrafo(
                                opt_idx,
                                modo="normal",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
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
                                )
                            )
                        else:
                            out.append(RenderToken("√", rgb, modo=modo, vetor=vetor))
                        i = next_pos
                    else:
                        out.append(RenderToken("√", rgb, modo=modo, vetor=vetor))
                        i = j
                    apos_cmd_latex = True
                    continue

                if cmd in ("vec", "overrightarrow"):
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        out.extend(
                            tokenizar_latex_paragrafo(
                                arg,
                                modo=modo,
                                vetor=True,
                                bloco=False,
                                em_matematica=True,
                            )
                        )
                        i = next_pos
                    else:
                        i = j
                    apos_cmd_latex = True
                    continue

                if cmd == "mathbb":
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        chave = _extrair_texto_puro(arg).strip()
                        if chave in _LATEX_MATHBB:
                            arg_rgb = arg[0][1]
                            out.append(
                                RenderToken(
                                    _LATEX_MATHBB[chave], arg_rgb, modo=modo, vetor=vetor
                                )
                            )
                        else:
                            out.extend(
                                tokenizar_latex_paragrafo(
                                    arg,
                                    modo=modo,
                                    vetor=vetor,
                                    bloco=False,
                                    em_matematica=True,
                                )
                            )
                        i = next_pos
                    else:
                        i = j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_UNWRAP_CMDS:
                    arg, next_pos = _ler_grupo_ou_atomo(itens, j)
                    if arg:
                        out.extend(
                            tokenizar_latex_paragrafo(
                                arg,
                                modo=modo,
                                vetor=vetor,
                                bloco=bloco,
                                em_matematica=True,
                            )
                        )
                        i = next_pos
                    else:
                        i = j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_SIMBOLOS_NIVEL1:
                    simb = _LATEX_SIMBOLOS_NIVEL1[cmd]
                    if bloco and modo == "normal" and simb in _OPERADORES_ALTOS:
                        sub_itens, sup_itens, next_pos = _ler_limites_operador(itens, j)
                        sub_toks = (
                            tokenizar_latex_paragrafo(
                                sub_itens,
                                modo="sub",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
                            )
                            if sub_itens
                            else []
                        )
                        sup_toks = (
                            tokenizar_latex_paragrafo(
                                sup_itens,
                                modo="sup",
                                vetor=False,
                                bloco=False,
                                em_matematica=True,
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
                            )
                        )
                        i = next_pos
                        apos_cmd_latex = True
                        continue
                    out.append(RenderToken(simb, rgb, modo=modo, vetor=vetor))
                    if cmd == "partial":
                        j = _pular_espaco_apos_partial(itens, j)
                    i = j
                    apos_cmd_latex = True
                    continue

                if cmd in _LATEX_TEXTO_FUNCOES:
                    for c_fn, fn_rgb in itens[i + 1 : j]:
                        out.append(RenderToken(c_fn, fn_rgb, modo=modo, vetor=vetor))
                    i = j
                    apos_cmd_latex = True
                    continue

                # Comando desconhecido em modo matematico: emite nome sem a barra
                for c_fn, fn_rgb in itens[i + 1 : j]:
                    out.append(RenderToken(c_fn, fn_rgb, modo=modo, vetor=vetor))
                i = j
                apos_cmd_latex = True
                continue

            # Outro escape de 1 caractere
            if in_math:
                out.append(RenderToken(nxt, rgb, modo=modo, vetor=vetor))
                i += 2
            else:
                out.append(RenderToken("\\", rgb, modo=modo, vetor=vetor))
                i += 1
            apos_cmd_latex = False
            continue

        out.append(RenderToken(ch, rgb, modo=modo, vetor=vetor))
        i += 1
        apos_cmd_latex = False

    if bloco and modo == "normal":
        tem_elemento_alto = any(_contem_elemento_alto(t) for t in out)
        if not tem_elemento_alto:
            out = [
                RenderToken(t.fallback_char, t.rgb, modo=t.modo, vetor=t.vetor)
                if isinstance(t, RenderToken) and t.fallback_char is not None
                else t
                for t in out
            ]
    return out
