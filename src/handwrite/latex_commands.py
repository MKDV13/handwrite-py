"""Handlers puros para os comandos e delimitadores do tokenizador LaTeX."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .latex import (
    AlignedToken,
    BoxedToken,
    CasesToken,
    FractionToken,
    MatrixToken,
    RenderItem,
    RenderToken,
    SqrtToken,
    TallOpToken,
    _DELIMITADOR_PARA_2L,
    _ESCALA_DELIMITADOR_2L,
    _LATEX_CASES_ENVS,
    _LATEX_COMANDOS_CONHECIDOS,
    _LATEX_ESCAPED_CHARS,
    _LATEX_LEVEL3_ENVS,
    _LATEX_MATRIX_ENVS,
    _LATEX_MATHBB,
    _LATEX_SIMBOLOS_NIVEL1,
    _LATEX_TEXTO_FUNCOES,
    _LATEX_TEXT_MODE_CMDS,
    _LATEX_UNWRAP_CMDS,
    _MAX_LATEX_DEPTH,
    _OPERADORES_ALTOS,
    _contem_comando_frac,
    _eh_circ_sobrescrito,
    _encontrar_fechamento_delimitador,
    _encontrar_fechamento_dolar_simples,
    _encontrar_fim_ambiente,
    _ler_colchetes_opcional,
    _ler_comando_ambiente,
    _ler_delimitador_left_right,
    _ler_grupo_estrito,
    _ler_grupo_ou_atomo,
    _ler_limites_operador,
    _pular_espaco_apos_partial,
    _unpack_style,
)

Tokenizer = Callable[..., list[RenderItem]]


@dataclass(frozen=True)
class TokenizerContext:
    modo: str
    vetor: bool
    bloco: bool
    in_math: bool
    depth: int
    apos_cmd_latex: bool
    rgb: tuple[int, int, int]
    highlight_rgb: tuple[int, int, int] | None
    underline: bool
    strikethrough: bool
    previous: RenderItem | None
    tokenize: Tokenizer


@dataclass(frozen=True)
class HandlerResult:
    items: tuple[RenderItem, ...]
    next_pos: int
    apos_cmd_latex: bool
    replace_previous: bool = False


def _tokenize(
    ctx: TokenizerContext,
    items: list[tuple[Any, ...]],
    *,
    modo: str,
    vetor: bool,
    bloco: bool,
    in_math: bool,
) -> list[RenderItem]:
    return ctx.tokenize(
        items,
        modo=modo,
        vetor=vetor,
        bloco=bloco,
        em_matematica=in_math,
        _depth=ctx.depth + 1,
    )


def _render_char(
    item: tuple[Any, ...],
    char: str | None = None,
    *,
    modo: str,
    vetor: bool,
) -> RenderToken:
    highlight_rgb, underline, strikethrough = _unpack_style(item)
    return RenderToken(
        item[0] if char is None else char,
        item[1],
        modo=modo,
        vetor=vetor,
        highlight_rgb=highlight_rgb,
        underline=underline,
        strikethrough=strikethrough,
    )


def _literal_command(
    itens: list[tuple[Any, ...]],
    start: int,
    end: int,
    ctx: TokenizerContext,
    *,
    include_slash: bool = True,
) -> tuple[RenderItem, ...]:
    out: list[RenderItem] = []
    if include_slash:
        out.append(
            RenderToken(
                "\\",
                ctx.rgb,
                modo=ctx.modo,
                vetor=ctx.vetor,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
        )
    out.extend(
        _render_char(item, modo=ctx.modo, vetor=ctx.vetor)
        for item in itens[start:end]
    )
    return tuple(out)


def handle_math_delimiter(
    itens: list[tuple[Any, ...]], pos: int, ctx: TokenizerContext
) -> HandlerResult | None:
    """Consome `$...$` ou `$$...$$`, sem confundir moeda brasileira."""
    if itens[pos][0] != "$":
        return None
    n = len(itens)
    if not ctx.in_math:
        if pos + 1 < n and itens[pos + 1][0] == "$":
            close_pos = _encontrar_fechamento_delimitador(itens, pos + 2, ("$", "$"))
            if close_pos is not None:
                body = _tokenize(
                    ctx,
                    itens[pos + 2 : close_pos],
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    bloco=ctx.bloco,
                    in_math=True,
                )
                return HandlerResult(tuple(body), close_pos + 2, True)
            return HandlerResult(
                (
                    _render_char(itens[pos], modo=ctx.modo, vetor=ctx.vetor),
                    _render_char(itens[pos + 1], modo=ctx.modo, vetor=ctx.vetor),
                ),
                pos + 2,
                False,
            )
        close_pos = _encontrar_fechamento_dolar_simples(itens, pos)
        if close_pos is not None:
            body = _tokenize(
                ctx,
                itens[pos + 1 : close_pos],
                modo=ctx.modo,
                vetor=ctx.vetor,
                bloco=ctx.bloco,
                in_math=True,
            )
            return HandlerResult(tuple(body), close_pos + 1, True)
        return HandlerResult(
            (_render_char(itens[pos], modo=ctx.modo, vetor=ctx.vetor),),
            pos + 1,
            False,
        )
    next_pos = pos + 2 if pos + 1 < n and itens[pos + 1][0] == "$" else pos + 1
    return HandlerResult((), next_pos, ctx.apos_cmd_latex)


def handle_superscript_subscript(
    itens: list[tuple[Any, ...]], pos: int, ctx: TokenizerContext
) -> HandlerResult | None:
    """Consome `^`/`_` e tokeniza o argumento com o estilo herdado."""
    ch = itens[pos][0]
    if ch not in ("^", "_"):
        return None
    if ch == "^":
        is_degree, next_pos = _eh_circ_sobrescrito(itens, pos + 1)
        if is_degree:
            return HandlerResult(
                (
                    RenderToken(
                        "°",
                        ctx.rgb,
                        modo=ctx.modo,
                        vetor=ctx.vetor,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    ),
                ),
                next_pos,
                True,
            )
    if ctx.in_math or ctx.apos_cmd_latex:
        arg_pos = pos + 1
        while arg_pos < len(itens) and itens[arg_pos][0] == " ":
            arg_pos += 1
        if arg_pos < len(itens):
            arg, next_pos = _ler_grupo_ou_atomo(itens, arg_pos)
            if arg:
                tokens = _tokenize(
                    ctx,
                    arg,
                    modo="sup" if ch == "^" else "sub",
                    vetor=False,
                    bloco=False,
                    in_math=True,
                )
                return HandlerResult(tuple(tokens), next_pos, True)
    return HandlerResult(
        (_render_char(itens[pos], modo=ctx.modo, vetor=ctx.vetor),),
        pos + 1,
        False,
    )


def handle_tall_operator(
    itens: list[tuple[Any, ...]], pos: int, ctx: TokenizerContext
) -> HandlerResult | None:
    """Consome operador alto literal e seus limites em bloco matemático."""
    char = itens[pos][0]
    if not (
        ctx.bloco
        and ctx.modo == "normal"
        and char in _OPERADORES_ALTOS
    ):
        return None
    sub_items, sup_items, next_pos = _ler_limites_operador(itens, pos + 1)
    sub_tokens = (
        _tokenize(ctx, sub_items, modo="sub", vetor=False, bloco=False, in_math=True)
        if sub_items
        else []
    )
    sup_tokens = (
        _tokenize(ctx, sup_items, modo="sup", vetor=False, bloco=False, in_math=True)
        if sup_items
        else []
    )
    token = TallOpToken(
        char,
        ctx.rgb,
        sub=tuple(sub_tokens),
        sup=tuple(sup_tokens),
        highlight_rgb=ctx.highlight_rgb,
        underline=ctx.underline,
        strikethrough=ctx.strikethrough,
    )
    return HandlerResult((token,), next_pos, True)


def _handle_environment(
    itens: list[tuple[Any, ...]],
    pos: int,
    cmd_end: int,
    cmd: str,
    ctx: TokenizerContext,
) -> HandlerResult | None:
    if cmd not in ("begin", "end"):
        return None
    if cmd == "begin" and ctx.depth < _MAX_LATEX_DEPTH:
        env_name, after_begin = _ler_comando_ambiente(itens, pos, "begin")
        if env_name in _LATEX_LEVEL3_ENVS:
            body, after_end = _encontrar_fim_ambiente(itens, after_begin, env_name)
            if body is not None:
                from .latex import _dividir_linhas_e_colunas

                raw_rows = _dividir_linhas_e_colunas(body)
                token_rows: list[tuple[tuple[RenderItem, ...], ...]] = []
                for raw_row in raw_rows:
                    token_cells: list[tuple[RenderItem, ...]] = []
                    for raw_cell in raw_row:
                        cell_tokens = (
                            _tokenize(
                                ctx,
                                raw_cell,
                                modo="normal",
                                vetor=False,
                                bloco=True,
                                in_math=True,
                            )
                            if raw_cell
                            else []
                        )
                        token_cells.append(tuple(cell_tokens))
                    token_rows.append(tuple(token_cells))
                rows = tuple(token_rows)
                if env_name in _LATEX_MATRIX_ENVS:
                    left, right = _LATEX_MATRIX_ENVS[env_name]
                    token: RenderItem = MatrixToken(
                        linhas=rows,
                        delimitador_esq=left,
                        delimitador_dir=right,
                        rgb=ctx.rgb,
                        ambiente=env_name,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    )
                elif env_name in _LATEX_CASES_ENVS:
                    token = CasesToken(
                        linhas=rows,
                        rgb=ctx.rgb,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    )
                else:
                    token = AlignedToken(
                        linhas=rows,
                        rgb=ctx.rgb,
                        ambiente=env_name,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    )
                return HandlerResult((token,), after_end, True)
    return HandlerResult(_literal_command(itens, pos + 1, cmd_end, ctx), cmd_end, False)


def _handle_layout_command(
    itens: list[tuple[Any, ...]],
    cmd_end: int,
    cmd: str,
    ctx: TokenizerContext,
) -> HandlerResult | None:
    if cmd in ("quad", "qquad"):
        multiplier = 1.8 if cmd == "quad" else 3.2
        next_pos = cmd_end
        if next_pos < len(itens) and itens[next_pos][0] == " ":
            next_pos += 1
        if isinstance(ctx.previous, RenderToken) and ctx.previous.char == " ":
            prev = ctx.previous
            replacement = RenderToken(
                " ",
                prev.rgb,
                modo=prev.modo,
                vetor=False,
                escala_mult=max(prev.escala_mult, multiplier),
                highlight_rgb=prev.highlight_rgb,
                underline=prev.underline,
                strikethrough=prev.strikethrough,
            )
            return HandlerResult((replacement,), next_pos, True, replace_previous=True)
        if ctx.previous is not None and next_pos < len(itens) and itens[next_pos][0] != " ":
            space = RenderToken(
                " ",
                ctx.rgb,
                modo=ctx.modo,
                vetor=False,
                escala_mult=multiplier,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
            return HandlerResult((space,), next_pos, True)
        return HandlerResult((), next_pos, True)
    if cmd in ("left", "right"):
        delim_info, next_pos = _ler_delimitador_left_right(itens, cmd_end)
        if delim_info is None:
            return HandlerResult((), next_pos, True)
        delim_ch, delim_rgb = delim_info[0], delim_info[1]
        highlight_rgb, underline, strikethrough = _unpack_style(delim_info)
        if ctx.bloco and ctx.modo == "normal" and delim_ch in _DELIMITADOR_PARA_2L:
            token = RenderToken(
                _DELIMITADOR_PARA_2L[delim_ch],
                delim_rgb,
                modo=ctx.modo,
                vetor=False,
                escala_mult=_ESCALA_DELIMITADOR_2L,
                alinhar_centro=True,
                fallback_char=delim_ch,
                highlight_rgb=highlight_rgb,
                underline=underline,
                strikethrough=strikethrough,
            )
        else:
            token = RenderToken(
                delim_ch,
                delim_rgb,
                modo=ctx.modo,
                vetor=False,
                highlight_rgb=highlight_rgb,
                underline=underline,
                strikethrough=strikethrough,
            )
        return HandlerResult((token,), next_pos, True)
    if cmd in ("dots", "ldots"):
        return HandlerResult(
            tuple(
                RenderToken(
                    ".",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                )
                for _ in range(3)
            ),
            cmd_end,
            True,
        )
    if cmd in ("cdots", "vdots", "ddots"):
        char = {"cdots": "⋯", "vdots": "⋮", "ddots": "⋱"}[cmd]
        return HandlerResult(
            (
                RenderToken(
                    char,
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=False,
                    alinhar_centro=True,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                ),
            ),
            cmd_end,
            True,
        )
    return None


def _handle_structured_command(
    itens: list[tuple[Any, ...]],
    pos: int,
    cmd_end: int,
    cmd: str,
    ctx: TokenizerContext,
) -> HandlerResult | None:
    if cmd == "boxed":
        if ctx.depth < _MAX_LATEX_DEPTH:
            arg, next_pos = _ler_grupo_estrito(itens, cmd_end)
            if arg is not None:
                contents = (
                    _tokenize(
                        ctx,
                        arg,
                        modo=ctx.modo,
                        vetor=ctx.vetor,
                        bloco=ctx.bloco,
                        in_math=True,
                    )
                    if arg
                    else []
                )
                return HandlerResult(
                    (
                        BoxedToken(
                            conteudo=tuple(contents),
                            rgb=ctx.rgb,
                            bloco=(ctx.bloco and ctx.modo == "normal"),
                            highlight_rgb=ctx.highlight_rgb,
                            underline=ctx.underline,
                            strikethrough=ctx.strikethrough,
                        ),
                    ),
                    next_pos,
                    True,
                )
        return HandlerResult(
            _literal_command(itens, pos + 1, cmd_end, ctx), cmd_end, False
        )
    if cmd in ("frac", "dfrac", "tfrac"):
        numerator, pos_a = _ler_grupo_ou_atomo(itens, cmd_end)
        denominator, pos_b = _ler_grupo_ou_atomo(itens, pos_a)
        if (
            ctx.bloco
            and ctx.modo == "normal"
            and numerator
            and denominator
            and not _contem_comando_frac(numerator)
            and not _contem_comando_frac(denominator)
        ):
            num_tokens = _tokenize(
                ctx, numerator, modo="normal", vetor=False, bloco=False, in_math=True
            )
            den_tokens = _tokenize(
                ctx, denominator, modo="normal", vetor=False, bloco=False, in_math=True
            )
            if num_tokens and den_tokens:
                return HandlerResult(
                    (
                        FractionToken(
                            tuple(num_tokens),
                            tuple(den_tokens),
                            ctx.rgb,
                            highlight_rgb=ctx.highlight_rgb,
                            underline=ctx.underline,
                            strikethrough=ctx.strikethrough,
                        ),
                    ),
                    pos_b,
                    True,
                )
        out: list[RenderItem] = [
            RenderToken(
                "(",
                ctx.rgb,
                modo=ctx.modo,
                vetor=False,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
        ]
        if numerator:
            out.extend(
                _tokenize(
                    ctx,
                    numerator,
                    modo=ctx.modo,
                    vetor=False,
                    bloco=False,
                    in_math=True,
                )
            )
        if denominator:
            out.append(
                RenderToken(
                    "/",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=False,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                )
            )
            out.extend(
                _tokenize(
                    ctx,
                    denominator,
                    modo=ctx.modo,
                    vetor=False,
                    bloco=False,
                    in_math=True,
                )
            )
        out.append(
            RenderToken(
                ")",
                ctx.rgb,
                modo=ctx.modo,
                vetor=False,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
        )
        return HandlerResult(tuple(out), pos_b, True)
    if cmd == "sqrt":
        optional_index, arg_pos = _ler_colchetes_opcional(itens, cmd_end)
        while arg_pos < len(itens) and itens[arg_pos][0] == " ":
            arg_pos += 1
        if arg_pos < len(itens) and (
            itens[arg_pos][0] == "{" or optional_index is not None
        ):
            arg, next_pos = _ler_grupo_ou_atomo(itens, arg_pos)
            contents = (
                _tokenize(
                    ctx,
                    arg,
                    modo="normal",
                    vetor=False,
                    bloco=ctx.bloco,
                    in_math=True,
                )
                if arg
                else []
            )
            index_tokens = (
                _tokenize(
                    ctx,
                    optional_index,
                    modo="normal",
                    vetor=False,
                    bloco=False,
                    in_math=True,
                )
                if optional_index
                else []
            )
            if contents:
                token: RenderItem = SqrtToken(
                    tuple(contents),
                    ctx.rgb,
                    modo=ctx.modo,
                    bloco=(ctx.bloco and ctx.modo == "normal"),
                    indice=tuple(index_tokens),
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                )
            else:
                token = RenderToken(
                    "√",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                )
            return HandlerResult((token,), next_pos, True)
        return HandlerResult(
            (
                RenderToken(
                    "√",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                ),
            ),
            cmd_end,
            True,
        )
    if cmd in ("vec", "overrightarrow"):
        arg, next_pos = _ler_grupo_ou_atomo(itens, cmd_end)
        tokens = (
            _tokenize(
                ctx,
                arg,
                modo=ctx.modo,
                vetor=True,
                bloco=False,
                in_math=True,
            )
            if arg
            else []
        )
        return HandlerResult(tuple(tokens), next_pos if arg else max(next_pos, cmd_end), True)
    if cmd == "mathbb":
        arg, next_pos = _ler_grupo_ou_atomo(itens, cmd_end)
        if arg:
            key = "".join(item[0] for item in arg).strip()
            if key in _LATEX_MATHBB:
                token = _render_char(
                    arg[0],
                    _LATEX_MATHBB[key],
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                )
                return HandlerResult((token,), next_pos, True)
            tokens = _tokenize(
                ctx,
                arg,
                modo=ctx.modo,
                vetor=ctx.vetor,
                bloco=False,
                in_math=True,
            )
            return HandlerResult(tuple(tokens), next_pos, True)
        return HandlerResult((), max(next_pos, cmd_end), True)
    if cmd in _LATEX_UNWRAP_CMDS:
        arg, next_pos = _ler_grupo_ou_atomo(itens, cmd_end)
        if not arg:
            return HandlerResult((), max(next_pos, cmd_end), True)
        is_text_mode = cmd in _LATEX_TEXT_MODE_CMDS
        tokens = _tokenize(
            ctx,
            arg,
            modo=ctx.modo,
            vetor=ctx.vetor,
            bloco=False if is_text_mode else ctx.bloco,
            in_math=False if is_text_mode else True,
        )
        if is_text_mode and tokens and isinstance(tokens[-1], RenderToken):
            last = tokens[-1]
            if last.char == " " and last.modo == ctx.modo:
                while next_pos < len(itens) and itens[next_pos][0] == " ":
                    next_pos += 1
        return HandlerResult(tuple(tokens), next_pos, True)
    return None


def _handle_symbol_command(
    itens: list[tuple[Any, ...]],
    pos: int,
    cmd_end: int,
    cmd: str,
    ctx: TokenizerContext,
) -> HandlerResult:
    if cmd in _LATEX_SIMBOLOS_NIVEL1:
        symbol = _LATEX_SIMBOLOS_NIVEL1[cmd]
        if ctx.bloco and ctx.modo == "normal" and symbol in _OPERADORES_ALTOS:
            sub_items, sup_items, next_pos = _ler_limites_operador(itens, cmd_end)
            sub_tokens = (
                _tokenize(
                    ctx, sub_items, modo="sub", vetor=False, bloco=False, in_math=True
                )
                if sub_items
                else []
            )
            sup_tokens = (
                _tokenize(
                    ctx, sup_items, modo="sup", vetor=False, bloco=False, in_math=True
                )
                if sup_items
                else []
            )
            token: RenderItem = TallOpToken(
                symbol,
                ctx.rgb,
                sub=tuple(sub_tokens),
                sup=tuple(sup_tokens),
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
            return HandlerResult((token,), next_pos, True)
        token = RenderToken(
            symbol,
            ctx.rgb,
            modo=ctx.modo,
            vetor=ctx.vetor,
            highlight_rgb=ctx.highlight_rgb,
            underline=ctx.underline,
            strikethrough=ctx.strikethrough,
        )
        if cmd == "partial":
            cmd_end = _pular_espaco_apos_partial(itens, cmd_end)
        return HandlerResult((token,), cmd_end, True)
    if cmd in _LATEX_TEXTO_FUNCOES:
        return HandlerResult(
            _literal_command(itens, pos + 1, cmd_end, ctx, include_slash=False),
            cmd_end,
            True,
        )
    return HandlerResult(
        _literal_command(itens, pos + 1, cmd_end, ctx, include_slash=False),
        cmd_end,
        True,
    )


def _handle_named_command(
    itens: list[tuple[Any, ...]],
    pos: int,
    cmd_end: int,
    cmd: str,
    ctx: TokenizerContext,
) -> HandlerResult:
    if not ctx.in_math and cmd not in _LATEX_COMANDOS_CONHECIDOS:
        return HandlerResult(
            (
                RenderToken(
                    "\\",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                ),
            ),
            pos + 1,
            False,
        )
    environment = _handle_environment(itens, pos, cmd_end, cmd, ctx)
    if environment is not None:
        return environment
    layout = _handle_layout_command(itens, cmd_end, cmd, ctx)
    if layout is not None:
        return layout
    structured = _handle_structured_command(itens, pos, cmd_end, cmd, ctx)
    if structured is not None:
        return structured
    return _handle_symbol_command(itens, pos, cmd_end, cmd, ctx)


def handle_backslash(
    itens: list[tuple[Any, ...]], pos: int, ctx: TokenizerContext
) -> HandlerResult | None:
    """Consome escapes, espaçamentos e comandos LaTeX iniciados por barra."""
    if itens[pos][0] != "\\":
        return None
    n = len(itens)
    if pos + 1 >= n:
        if not ctx.in_math:
            return HandlerResult(
                (
                    RenderToken(
                        "\\",
                        ctx.rgb,
                        modo=ctx.modo,
                        vetor=ctx.vetor,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    ),
                ),
                pos + 1,
                False,
            )
        return HandlerResult((), pos + 1, False)
    nxt = itens[pos + 1][0]
    if nxt == "\\":
        next_pos = pos + 2
        if ctx.in_math:
            if next_pos < n and itens[next_pos][0] == "*":
                next_pos += 1
            _, next_pos = _ler_colchetes_opcional(itens, next_pos)
        while next_pos < n and itens[next_pos][0] == " ":
            next_pos += 1
        previous_is_space = isinstance(ctx.previous, RenderToken) and ctx.previous.char == " "
        output: tuple[RenderItem, ...] = ()
        if ctx.previous is not None and not previous_is_space and next_pos < n:
            output = (
                RenderToken(
                    " ",
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=False,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                ),
            )
        return HandlerResult(output, next_pos, False)
    if nxt in ("(", ")", "[", "]"):
        if not ctx.in_math and nxt in ("(", "["):
            close_pair = ("\\", ")") if nxt == "(" else ("\\", "]")
            close_pos = _encontrar_fechamento_delimitador(itens, pos + 2, close_pair)
            if close_pos is not None:
                body = _tokenize(
                    ctx,
                    itens[pos + 2 : close_pos],
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    bloco=ctx.bloco,
                    in_math=True,
                )
                return HandlerResult(tuple(body), close_pos + 2, True)
            return HandlerResult(
                (
                    RenderToken(
                        "\\",
                        ctx.rgb,
                        modo=ctx.modo,
                        vetor=ctx.vetor,
                        highlight_rgb=ctx.highlight_rgb,
                        underline=ctx.underline,
                        strikethrough=ctx.strikethrough,
                    ),
                ),
                pos + 1,
                False,
            )
        return HandlerResult((), pos + 2, ctx.in_math)
    if nxt in (",", ";", ":", "!", " "):
        if nxt == "!":
            return HandlerResult((), pos + 2, True)
        scale = 0.55 if nxt == "," else (0.85 if nxt == ";" else 1.0)
        next_pos = pos + 2
        previous_is_space = isinstance(ctx.previous, RenderToken) and ctx.previous.char == " "
        if previous_is_space:
            if next_pos < n and itens[next_pos][0] == " ":
                next_pos += 1
            return HandlerResult((), next_pos, True)
        if ctx.previous is not None and next_pos < n and itens[next_pos][0] != " ":
            token = RenderToken(
                " ",
                ctx.rgb,
                modo=ctx.modo,
                vetor=False,
                escala_mult=scale,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            )
            return HandlerResult((token,), next_pos, True)
        return HandlerResult((), next_pos, True)
    if nxt in _LATEX_ESCAPED_CHARS:
        token = RenderToken(
            _LATEX_ESCAPED_CHARS[nxt],
            ctx.rgb,
            modo=ctx.modo,
            vetor=ctx.vetor,
            highlight_rgb=ctx.highlight_rgb,
            underline=ctx.underline,
            strikethrough=ctx.strikethrough,
        )
        return HandlerResult((token,), pos + 2, True)
    if nxt.isalpha():
        cmd_end = pos + 1
        while cmd_end < n and itens[cmd_end][0].isalpha():
            cmd_end += 1
        cmd = "".join(item[0] for item in itens[pos + 1 : cmd_end])
        if cmd == "operatorname" and cmd_end < n and itens[cmd_end][0] == "*":
            cmd_end += 1
        return _handle_named_command(itens, pos, cmd_end, cmd, ctx)
    if ctx.in_math:
        return HandlerResult(
            (
                RenderToken(
                    nxt,
                    ctx.rgb,
                    modo=ctx.modo,
                    vetor=ctx.vetor,
                    highlight_rgb=ctx.highlight_rgb,
                    underline=ctx.underline,
                    strikethrough=ctx.strikethrough,
                ),
            ),
            pos + 2,
            False,
        )
    return HandlerResult(
        (
            RenderToken(
                "\\",
                ctx.rgb,
                modo=ctx.modo,
                vetor=ctx.vetor,
                highlight_rgb=ctx.highlight_rgb,
                underline=ctx.underline,
                strikethrough=ctx.strikethrough,
            ),
        ),
        pos + 1,
        False,
    )
