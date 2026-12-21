"""Testes unitários dos handlers extraídos do tokenizador LaTeX."""

from __future__ import annotations

from types import SimpleNamespace

from handwrite.latex import (
    BoxedToken,
    FractionToken,
    RenderToken,
    SqrtToken,
    _MAX_LATEX_DEPTH,
    _tokenizar_latex_impl,
    _unpack_style,
)
from handwrite.latex_commands import (
    TokenizerContext,
    handle_backslash,
    handle_math_delimiter,
    handle_superscript_subscript,
)


RGB = (20, 30, 40)
HIGHLIGHT = (240, 220, 100)
STYLE = SimpleNamespace(
    highlight_rgb=HIGHLIGHT,
    underline=True,
    strikethrough=True,
)


def _stream(text: str, *, styled: bool = False) -> list[tuple[object, ...]]:
    if styled:
        return [(char, RGB, STYLE) for char in text]
    return [(char, RGB) for char in text]


def _context(
    items: list[tuple[object, ...]],
    *,
    in_math: bool = False,
    bloco: bool = False,
    apos_cmd_latex: bool = False,
    previous: RenderToken | None = None,
) -> TokenizerContext:
    highlight_rgb, underline, strikethrough = _unpack_style(items[0])
    return TokenizerContext(
        modo="normal",
        vetor=False,
        bloco=bloco,
        in_math=in_math,
        depth=0,
        apos_cmd_latex=apos_cmd_latex,
        rgb=items[0][1],  # type: ignore[arg-type]
        highlight_rgb=highlight_rgb,
        underline=underline,
        strikethrough=strikethrough,
        previous=previous,
        tokenize=_tokenizar_latex_impl,
    )


def test_math_delimiter_handler_preserves_brl_currency() -> None:
    items = _stream("R$ 50,00 e $x$")
    dollar_pos = 1
    result = handle_math_delimiter(items, dollar_pos, _context(items[dollar_pos:]))

    assert result is not None
    assert result.next_pos == dollar_pos + 1
    assert result.items == (RenderToken("$", RGB),)
    tokens = _tokenizar_latex_impl(items)
    assert "".join(token.char for token in tokens if isinstance(token, RenderToken)) == "R$ 50,00 e x"


def test_script_handler_keeps_style_and_subscript_mode() -> None:
    items = _stream("_x", styled=True)
    result = handle_superscript_subscript(
        items,
        0,
        _context(items, in_math=True),
    )

    assert result is not None
    assert result.next_pos == 2
    assert result.items == (
        RenderToken(
            "x",
            RGB,
            modo="sub",
            highlight_rgb=HIGHLIGHT,
            underline=True,
            strikethrough=True,
        ),
    )
    assert result.apos_cmd_latex is True


def test_backslash_handler_parses_nested_structures_and_propagates_style() -> None:
    items = _stream(r"\boxed{\sqrt{\frac{a}{b}}}", styled=True)
    result = handle_backslash(
        items,
        0,
        _context(items, in_math=True, bloco=True),
    )

    assert result is not None
    assert result.next_pos == len(items)
    assert len(result.items) == 1
    boxed = result.items[0]
    assert isinstance(boxed, BoxedToken)
    assert (boxed.highlight_rgb, boxed.underline, boxed.strikethrough) == (
        HIGHLIGHT,
        True,
        True,
    )
    assert len(boxed.conteudo) == 1 and isinstance(boxed.conteudo[0], SqrtToken)
    sqrt = boxed.conteudo[0]
    assert len(sqrt.conteudo) == 1 and isinstance(sqrt.conteudo[0], FractionToken)
    fraction = sqrt.conteudo[0]
    assert (fraction.highlight_rgb, fraction.underline, fraction.strikethrough) == (
        HIGHLIGHT,
        True,
        True,
    )


def test_malformed_environment_degrades_to_literal() -> None:
    source = r"\begin{pmatrix}x & y"
    tokens = _tokenizar_latex_impl(_stream(source), em_matematica=False)

    assert "".join(token.char for token in tokens if isinstance(token, RenderToken)) == source


def test_recursion_limit_keeps_latex_commands_literal() -> None:
    tokens = _tokenizar_latex_impl(
        _stream(r"\frac{a}{b}"),
        em_matematica=True,
        _depth=_MAX_LATEX_DEPTH,
    )

    assert "".join(token.char for token in tokens if isinstance(token, RenderToken)) == r"\frac{a}{b}"
    assert all(isinstance(token, RenderToken) for token in tokens)
