from __future__ import annotations

import random
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.latex import RenderToken  # noqa: E402
from handwrite.markup import ImageBlock  # noqa: E402
from handwrite.renderer_compose import (  # noqa: E402
    RenderPageContext,
    _baseline_em_idx,
    _compor_bloco_imagem,
    _compor_bloco_latex_nivel3,
    _compor_linha_preparada,
    _registrar_extents_linha,
    compose_render_lines,
)


def _context(**overrides: Any) -> RenderPageContext:
    defaults: dict[str, Any] = {
        "box_mode": False,
        "blend_transparent": False,
        "can_w": 100,
        "can_h": 100,
        "pauta": False,
        "fundo_base_img": None,
        "first_baseline_y": 20.0,
        "start_baseline_y": 20.0,
        "start_linha_idx": 0,
        "line_height_px": 20.0,
        "margin_left_x": 5.0,
        "margin_top_px": 5.0,
        "margin_bottom_px": 5.0,
        "usable_w": 90.0,
        "dpi_scale": 1.0,
        "cell_height_px": 20.0,
        "escala": 1.0,
        "ritmo_humano": False,
        "centralizar_equacoes": False,
        "max_paginas": None,
        "baselines_custom": None,
        "baseline_y": 20.0,
        "linha_idx": 0,
        "margem_drift": 0.0,
        "box_overflow": False,
        "box_max_y_ink": 0.0,
        "box_max_x_ink": 0.0,
        "paginas": [Image.new("RGBA", (100, 100), (255, 255, 255, 255))],
        "info_out": None,
        "recursos": {},
        "rng": random.Random(3),
        "item_ctx": object(),
        "cache": {},
        "figuras_map": {},
        "pasta_imagens": None,
        "latex": False,
        "space_w": 5.0,
        "fallback_w": 5.0,
        "base_tracking": 0.0,
        "_preparar_linha_com_estilos_core": lambda *args, **kwargs: (
            [],
            kwargs["margem_drift"],
        ),
        "_preparar_item": lambda *args, **kwargs: None,
        "_compor_glifo": lambda *args, **kwargs: None,
        "_criar_pagina_a4": lambda *args, **kwargs: Image.new(
            "RGBA", (100, 100), (255, 255, 255, 255)
        ),
        "_criar_patch_marca_texto": lambda *args, **kwargs: (
            np.zeros((2, 2, 3), dtype=np.uint8),
            np.zeros((2, 2), dtype=np.uint8),
            0,
            0,
        ),
        "_criar_patch_sublinhado": lambda *args, **kwargs: (
            Image.new("RGBA", (2, 2)),
            0,
            0,
        ),
        "_criar_patch_rasura": lambda *args, **kwargs: (
            Image.new("RGBA", (2, 2)),
            0,
            0,
        ),
        "_render_decorations_runs": lambda *args, **kwargs: [],
        "_compor_multiply_patch": lambda *args, **kwargs: None,
        "_ink_bbox_alpha": lambda *args, **kwargs: None,
        "_item_is_blank_space": lambda token: token.char.isspace(),
        "_contem_latex_nivel3": lambda linha: True,
        "_carregar_imagem_figura": lambda *args, **kwargs: None,
        "_preparar_figura_para_multiply": lambda image: image.copy(),
        "_tokenizar_styled_chars": lambda chars, **kwargs: [
            RenderToken(item.char, item.rgb) for item in chars
        ],
        "_quebrar_paragrafo_tokens": lambda tokens, *args, **kwargs: [tokens],
    }
    defaults.update(overrides)
    return RenderPageContext(**defaults)


def test_paginacao_respeita_max_paginas_e_marca_truncamento() -> None:
    ctx = _context(
        max_paginas=1,
        info_out={},
        linha_idx=1,
        baselines_custom=[20.0],
        _contem_latex_nivel3=lambda linha: False,
    )

    compose_render_lines(ctx, [("text", [RenderToken("x", (10, 10, 10))])])

    assert len(ctx.paginas) == 1
    assert ctx.info_out == {"truncated": True}
    assert ctx.recursos["paginas"] is ctx.paginas


def test_baseline_em_indice_estende_espacamento_apos_pautas() -> None:
    ctx = _context(baselines_custom=[10.0, 30.0, 50.0], line_height_px=18.0)

    assert _baseline_em_idx(ctx, 1) == 30.0
    assert _baseline_em_idx(ctx, 3) == 68.0
    assert _baseline_em_idx(ctx, 5) == 104.0


def test_registra_extents_box_mode_com_e_sem_overflow() -> None:
    token = RenderToken("x", (10, 10, 10))
    ink = Image.new("RGBA", (8, 6))
    within = _context(box_mode=True)
    _registrar_extents_linha(within, [(token, 10.0, 8.0, [(ink, 0, 0)])], 10.0, 6.0, is_non_empty=True)
    assert within.box_overflow is False
    assert within.box_max_x_ink == 18.0
    assert within.box_max_y_ink == 16.0

    overflow = _context(box_mode=True, can_w=15)
    _registrar_extents_linha(overflow, [(token, 10.0, 8.0, [(ink, 0, 0)])], 10.0, 6.0, is_non_empty=True)
    assert overflow.box_overflow is True
    assert overflow.box_max_x_ink == 18.0


def test_compor_linha_preserva_ordem_das_camadas() -> None:
    operations: list[str] = []
    token = RenderToken(
        "x",
        (10, 10, 10),
        highlight_rgb=(255, 200, 0),
        underline=True,
        strikethrough=True,
    )
    glyph = Image.new("RGBA", (3, 5), (10, 10, 10, 255))

    def decorations(meta, predicate, color):
        if any(predicate(item) for item, *_ in meta):
            return [(color(token), 0.0, 8.0, -2.0, 3.0)]
        return []

    ctx = _context(
        _render_decorations_runs=decorations,
        _criar_patch_marca_texto=lambda *args, **kwargs: (
            np.zeros((2, 2, 3), dtype=np.uint8),
            np.ones((2, 2), dtype=np.uint8),
            0,
            0,
        ),
        _compor_multiply_patch=lambda *args, **kwargs: operations.append("highlight"),
        _compor_glifo=lambda page, image, *args: operations.append(
            "glyph" if image is glyph else "decoration"
        ),
        _criar_patch_sublinhado=lambda *args, **kwargs: (
            Image.new("RGBA", (2, 2)),
            0,
            0,
        ),
        _criar_patch_rasura=lambda *args, **kwargs: (
            Image.new("RGBA", (2, 2)),
            0,
            0,
        ),
    )

    _compor_linha_preparada(
        ctx,
        ctx.paginas[0],
        [(token, 0.0, 8.0, [(glyph, 0.0, 0.0)])],
        0.0,
        0.0,
        0.0,
        10.0,
        1.0,
    )

    assert operations == ["highlight", "glyph", "decoration", "decoration"]


def test_bloco_imagem_compõe_figura_e_legenda(tmp_path: Path) -> None:
    image_path = tmp_path / "figure.png"
    Image.new("RGB", (20, 10), (200, 30, 40)).save(image_path)
    events: list[str] = []
    glyph = Image.new("RGBA", (2, 3), (10, 10, 10, 255))

    def prepare_line(items, *args, **kwargs):
        return (
            [(items[0], 10.0, 5.0, [(glyph, 0.0, 0.0)])],
            0.0,
            0.0,
            0.0,
            -1.0,
            3.0,
            5.0,
        ), kwargs["margem_drift"]

    ctx = _context(
        _carregar_imagem_figura=lambda *args: _open_image(image_path),
        _compor_multiply_patch=lambda *args, **kwargs: events.append("figure"),
        _compor_glifo=lambda *args, **kwargs: events.append("caption"),
        _preparar_linha_com_estilos_core=prepare_line,
    )
    result = _compor_bloco_imagem(ctx, ImageBlock("fig", caption="cap"))

    assert result is True
    assert events == ["figure", "caption"]
    assert ctx.baseline_y > ctx.start_baseline_y


def test_bloco_latex_nivel3_quebra_pagina_para_evitar_corte() -> None:
    token = RenderToken("x", (10, 10, 10))
    glyph = Image.new("RGBA", (4, 50), (10, 10, 10, 255))

    def prepare_line(items, *args, **kwargs):
        return (
            [(items[0], 10.0, 4.0, [(glyph, 0.0, 0.0)])],
            0.0,
            0.0,
            0.0,
            0.0,
            50.0,
            4.0,
        ), kwargs["margem_drift"]

    ctx = _context(
        can_h=100,
        margin_bottom_px=5.0,
        start_baseline_y=20.0,
        baseline_y=80.0,
        line_height_px=20.0,
        _preparar_linha_com_estilos_core=prepare_line,
        _compor_glifo=lambda *args, **kwargs: None,
    )

    assert _compor_bloco_latex_nivel3(ctx, [token], eh_bloco=True) is True
    assert len(ctx.paginas) == 2


def _open_image(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGBA")
