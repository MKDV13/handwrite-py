from __future__ import annotations

import random
import sys
import warnings
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite.renderer as renderer  # noqa: E402
from handwrite.latex import (  # noqa: E402
    BoxedToken,
    FractionToken,
    RenderToken,
    SqrtToken,
    TallOpToken,
)
from handwrite.renderer_items import (  # noqa: E402
    RenderItemContext,
    _escolher_glifo,
    _medir_bounds_ops,
    _preparar_item,
    _registrar_ausente,
)


def _context(
    *,
    cache: dict[str, list[tuple[dict, Image.Image]]] | None = None,
    seed: int = 17,
) -> RenderItemContext:
    if cache is None:
        alpha = Image.new("L", (16, 22), 255)
        metadata = {"baseline_offset": 17, "alinhamento": "base"}
        cache = {char: [(metadata, alpha.copy())] for char in ("a", "1", "∫", "√")}
    return RenderItemContext(
        cache=cache,
        rng=random.Random(seed),
        ultimo_var_por_char={},
        ausentes=set(),
        ausentes_avisados=set(),
        luts_pressao={},
        ALPHA_GAIN_LUT=renderer.ALPHA_GAIN_LUT,
        micro_eff=0.0,
        ritmo_humano=False,
        jitter_factor=1.0,
        escala=0.6,
        space_w=8.0,
        fallback_w=10.0,
        base_tracking=2.0,
        recuo_tab_px=28.0,
        cell_height_px=195.0,
        line_height_px=108.0,
        glyph_line_ref_px=179.4,
        dpi_scale=1.0,
        _FATOR_ATENUACAO_LATEX=renderer._FATOR_ATENUACAO_LATEX,
        _CHARS_ESTRUTURAIS_LATEX=renderer._CHARS_ESTRUTURAIS_LATEX,
        _CHARS_RETICENCIAS_SINTETICAS=renderer._CHARS_RETICENCIAS_SINTETICAS,
        _ESCALA_FRACAO=renderer._ESCALA_FRACAO,
        _ESCALA_OPERADOR_ALTO=renderer._ESCALA_OPERADOR_ALTO,
        _MICRO_ROT_MAX_DEG=renderer._MICRO_ROT_MAX_DEG,
        _MICRO_ALPHA_DROP_MAX=renderer._MICRO_ALPHA_DROP_MAX,
        _aplicar_micro_variacao_glifo=renderer._aplicar_micro_variacao_glifo,
        _criar_patch_vinculum_e_gancho=renderer._criar_patch_vinculum_e_gancho,
        _detectar_ponta_superior_direita=renderer._detectar_ponta_superior_direita,
        _criar_patch_radical_fallback=renderer._criar_patch_radical_fallback,
        _espessura_traco=renderer._espessura_traco,
        _criar_patch_barra_fracao=renderer._criar_patch_barra_fracao,
        _criar_patch_delimitador_alto=renderer._criar_patch_delimitador_alto,
        _criar_patch_caixa_boxed=renderer._criar_patch_caixa_boxed,
        _criar_patch_reticencias=renderer._criar_patch_reticencias,
        _criar_patch_marca_texto=renderer._criar_patch_marca_texto,
        _criar_patch_sublinhado=renderer._criar_patch_sublinhado,
        _criar_patch_rasura=renderer._criar_patch_rasura,
        _render_decorations_runs=renderer._render_decorations_runs,
        _item_is_blank_space=renderer._item_is_blank_space,
        _resolver_char_token=renderer._resolver_char_token,
        _contem_elemento_alto=renderer._contem_elemento_alto,
    )


def test_context_preserva_estado_e_parametros() -> None:
    ctx = _context()
    assert ctx.rng is not None
    assert ctx.cache["a"]
    assert ctx.luts_pressao == {}
    assert ctx.ultimo_var_por_char == {}
    assert ctx.ausentes == set()
    assert ctx.ausentes_avisados == set()
    assert ctx.escala == 0.6


def test_escolha_deterministica_sem_repetir_variacao_imediata() -> None:
    alpha = Image.new("L", (4, 4), 255)
    options = [
        ({"baseline_offset": 3, "alinhamento": "base", "variacao": idx}, alpha)
        for idx in range(3)
    ]

    def choose(seed: int) -> list[int]:
        ctx = _context(cache={"a": options}, seed=seed)
        return [_escolher_glifo(ctx, "a")[0]["variacao"] for _ in range(8)]

    selected = choose(31)
    assert selected == choose(31)
    assert all(a != b for a, b in zip(selected, selected[1:], strict=False))


def test_registra_ausente_e_emite_warning_unico() -> None:
    ctx = _context()
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        _registrar_ausente(ctx, "Ω")
        _registrar_ausente(ctx, "Ω")

    assert ctx.ausentes == {"Ω"}
    assert ctx.ausentes_avisados == {"Ω"}
    assert len(captured) == 1
    assert "U+03A9" in str(captured[0].message)


def test_mede_bounds_dos_ops_e_fallback() -> None:
    image = Image.new("RGBA", (3, 4))
    assert _medir_bounds_ops([(image, 2.0, -3.0), (image, 8.0, 2.0)], 99.0) == (
        11.0,
        -3.0,
        6.0,
    )
    assert _medir_bounds_ops([], 12.5) == (12.5, 0.0, 0.0)


def test_prepara_tokens_isolados() -> None:
    ctx = _context()
    rgb = (20, 40, 60)
    atom = RenderToken("a", rgb)
    items = [
        atom,
        FractionToken((atom,), (RenderToken("1", rgb),), rgb),
        SqrtToken((atom,), rgb),
        TallOpToken("∫", rgb, sup=(atom,)),
        BoxedToken((atom,), rgb),
    ]

    for token in items:
        ops, advance, visual_width, min_y, max_y, _ = _preparar_item(
            ctx, token, 0.6, False, [1.0]
        )
        assert ops
        assert advance > 0
        assert visual_width > 0
        assert min_y < max_y
