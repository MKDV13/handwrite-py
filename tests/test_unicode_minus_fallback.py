from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.latex import RenderToken
from handwrite.renderer import renderizar_paginas
from handwrite.renderer_layout import _estimar_largura_char, _resolver_char_token
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes


def _criar_perfil(glifos_dir: Path, caracteres: set[str]) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    glifos: dict[str, list[dict[str, object]]] = {}
    for char in caracteres:
        filename = f"U+{ord(char):04X}_0.png"
        Image.new("RGBA", (70, 90), (0, 0, 0, 255)).save(glifos_dir / filename)
        glifos[char] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(char):04X}",
                "arquivo": filename,
                "largura": 70,
                "altura": 90,
                "baseline_offset": 70,
            }
        ]

    (glifos_dir / "metadados.json").write_text(
        json.dumps(
            {
                "canonical_size_px": [2480, 3508],
                "cell_height_px": 195.0,
                "glifos": glifos,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _caracteres_perfil(texto: str) -> set[str]:
    return (set(texto) - {" ", "\u2212", "\u2010", "\u2011", "\u2012"}) | {"-"}


def test_render_continuo_e_latex_usam_fallback_de_hifen_unicode(
    tmp_path: Path,
) -> None:
    texto = "−22,1178° \u2010\u2011\u2012"
    glifos_dir = tmp_path / "glifos"
    _criar_perfil(glifos_dir, _caracteres_perfil(texto))

    _, ausentes = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    assert ausentes == []

    _, ausentes_latex = renderizar_paginas(
        texto="$$−22$$",
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
        latex=True,
        ritmo_humano=False,
    )
    assert ausentes_latex == []


def test_medicao_de_largura_usa_glifo_hifen_de_fallback() -> None:
    glyph = {"largura": 70}
    cache = {"-": [(glyph, Image.new("L", (70, 90)))]}

    widths = [
        _estimar_largura_char(char, cache, 0.5, 8.0, 10.0, 2.0)
        for char in ("\u2212", "\u2010", "\u2011", "\u2012")
    ]

    assert widths == [37.0, 37.0, 37.0, 37.0]


def test_pdf_regions_usa_fallback_de_menos_unicode(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos"
    _criar_perfil(glifos_dir, _caracteres_perfil("−22,1178°"))
    documento = tmp_path / "pagina.png"
    Image.new("RGB", (1000, 700), "white").save(documento)

    resultado = renderizar_lista_pdf_regioes(
        documento=documento,
        regioes=[
            {
                "id": "minus",
                "page": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.8,
                "h": 0.5,
                "text": "−22,1178°",
            }
        ],
        dir_glifos=glifos_dir,
        escala=0.5,
        seed=42,
        ritmo_humano=False,
        dpi=72,
    )

    assert "−" not in resultado["caracteres_ausentes"]


def test_glifo_menos_nativo_tem_prioridade_sobre_fallback(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos_nativos"
    _criar_perfil(glifos_dir, _caracteres_perfil("−22") | {"\u2212"})
    token = RenderToken("\u2212", (0, 0, 0))
    assert _resolver_char_token(token, {"\u2212": [], "-": []}) == "\u2212"

    _, ausentes = renderizar_paginas(
        texto="−22",
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )

    assert ausentes == []
