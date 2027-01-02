"""Teste sintetico ponta a ponta do pipeline handwrite-py."""

from __future__ import annotations

import json
import math
import sys
import unicodedata
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from extrair_glifos import extrair_glifos  # noqa: E402
from handwrite.extractor import INK_GAMMA, _extrair_tinta_celula  # noqa: E402
from gerar_folha import (  # noqa: E402
    CARACTERES_ALL,
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
    gerar_folha,
)
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.projects import limpar_texto_ia, load_project, save_project  # noqa: E402
from handwrite.sheets import COLS, ROWS, ROWS_MATEMATICA  # noqa: E402
from renderizar_texto import (  # noqa: E402
    MARGIN_LEFT_PX,
    MARGIN_RIGHT_PX,
    FractionToken,
    RenderToken,
    _carregar_fundo_personalizado,
    renderizar_paginas,
    renderizar_texto,
    tokenizar_latex_paragrafo,
)


def test_extracao_preserva_meio_tons_e_margem_segura(tmp_path: Path) -> None:
    assert INK_GAMMA == 0.80

    roi = np.full((40, 40, 3), 255, dtype=np.uint8)
    cv2.line(roi, (12, 9), (25, 29), (20, 20, 20), thickness=3)
    extracted = _extrair_tinta_celula(roi, 32.0)
    assert extracted is not None
    rgba, _ = extracted
    output = tmp_path / "glifo_sintetico.png"
    Image.fromarray(rgba, mode="RGBA").save(output)

    with Image.open(output) as glyph:
        alpha = np.asarray(glyph)[:, :, 3]
    assert alpha.max() > 0
    assert np.all(alpha[0, :] == 0)
    assert np.all(alpha[-1, :] == 0)
    assert np.all(alpha[:, 0] == 0)
    assert np.all(alpha[:, -1] == 0)

    for draw in (
        lambda image: cv2.circle(image, (20, 20), 2, (20, 20, 20), thickness=-1),
        lambda image: cv2.line(image, (20, 17), (17, 23), (20, 20, 20), thickness=2),
    ):
        punctuation = np.full((40, 40, 3), 255, dtype=np.uint8)
        draw(punctuation)
        tiny_glyph = _extrair_tinta_celula(punctuation, 30.0)
        assert tiny_glyph is not None
        assert np.any(tiny_glyph[0][:, :, 3] > 0)


def _desenhar_glifo_sintetico(
    img_bgr: np.ndarray,
    ch: str,
    x0: float,
    y0: float,
    cw: float,
    ch_px: float,
    var_idx: int,
) -> None:
    """Desenha traco de caneta sintetico na celula para simular letra de forma."""
    cx = int(round(x0 + cw * 0.50 + (var_idx - 1) * 2))
    cy_body_top = int(round(y0 + ch_px * 0.35))
    cy_base = int(round(y0 + ch_px * 0.72))
    cy_desc = int(round(y0 + ch_px * 0.88))
    cy_mid = (cy_body_top + cy_base) // 2
    rx = int(round(cw * 0.19))
    ry = max(6, (cy_base - cy_body_top) // 2)
    ink = (25, 25, 32)
    thickness = 5

    if ch == "o":
        cv2.ellipse(img_bgr, (cx, cy_mid), (rx, ry), 0, 0, 360, ink, thickness)
    elif ch == "a":
        cv2.ellipse(img_bgr, (cx - 2, cy_mid), (rx, ry), 0, 0, 360, ink, thickness)
        x_stem = cx + rx - 2
        cv2.line(img_bgr, (x_stem, cy_body_top), (x_stem, cy_base), ink, thickness)
    elif ch == "p":
        cv2.ellipse(img_bgr, (cx + 4, cy_mid), (rx, ry), 0, 0, 360, ink, thickness)
        x_stem = cx + 4 - rx
        cv2.line(img_bgr, (x_stem, cy_body_top), (x_stem, cy_desc), ink, thickness)
    elif ch == "g":
        cv2.ellipse(img_bgr, (cx, cy_mid), (rx, ry), 0, 0, 360, ink, thickness)
        x_stem = cx + rx
        cv2.line(img_bgr, (x_stem, cy_body_top), (x_stem, cy_desc), ink, thickness)
        cv2.ellipse(
            img_bgr,
            (cx, cy_desc - 4),
            (rx, max(5, (cy_desc - cy_base) // 2)),
            0,
            10,
            170,
            ink,
            thickness,
        )


def _criar_imagem_folha_sintetica(layout: dict) -> np.ndarray:
    """Cria imagem sintetica da pagina 0 com gradiente de sombra e distorcao."""
    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)

    canvas = np.full((can_h, can_w, 3), (250, 250, 248), dtype=np.uint8)

    # 4 fiduciais pretos solidos
    fid = layout["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        fx = int(round(fid[key][0] * sx))
        fy = int(round(fid[key][1] * sy))
        cv2.rectangle(
            canvas,
            (fx - half_x, fy - half_y),
            (fx + half_x, fy + half_y),
            (0, 0, 0),
            thickness=-1,
        )

    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    chars_alvo = {"a", "o", "p", "g"}
    for cell in layout["cells"]:
        if int(cell["page"]) != 0:
            continue
        x0 = tl_px_x + float(cell["x"]) * span_x
        y0 = tl_px_y + float(cell["y"]) * span_y
        cw = float(cell["w"]) * span_x
        ch_px = float(cell["h"]) * span_y

        # Borda cinza claro e linha de base ciano palida (#C6E8F7 -> BGR 247, 232, 198)
        cv2.rectangle(
            canvas,
            (int(round(x0)), int(round(y0))),
            (int(round(x0 + cw)), int(round(y0 + ch_px))),
            (200, 200, 200),
            thickness=2,
        )
        y_base = int(round(y0 + float(cell["baseline_ratio"]) * ch_px))
        cv2.line(
            canvas,
            (int(round(x0)), y_base),
            (int(round(x0 + cw)), y_base),
            (247, 232, 198),
            thickness=2,
        )

        if cell["char"] in chars_alvo:
            _desenhar_glifo_sintetico(
                canvas,
                cell["char"],
                x0,
                y0,
                cw,
                ch_px,
                int(cell["variation"]),
            )

    # Gradiente de iluminacao (~25% mais escuro no canto inferior direito)
    gx = np.linspace(1.0, 0.85, can_w, dtype=np.float32)[None, :]
    gy = np.linspace(1.0, 0.88, can_h, dtype=np.float32)[:, None]
    iluminacao = gx * gy
    canvas = np.clip(canvas.astype(np.float32) * iluminacao[:, :, None], 0, 255).astype(
        np.uint8
    )

    # Coloca sobre fundo de mesa cinza e aplica leve rotacao + perspectiva
    pad = 160
    desk_w = can_w + 2 * pad
    desk_h = can_h + 2 * pad
    desk = np.full((desk_h, desk_w, 3), (175, 175, 175), dtype=np.uint8)
    desk[pad : pad + can_h, pad : pad + can_w] = canvas

    src_pts = np.array(
        [
            [pad, pad],
            [pad + can_w, pad],
            [pad + can_w, pad + can_h],
            [pad, pad + can_h],
        ],
        dtype=np.float32,
    )
    angle = math.radians(2.5)
    cx, cy = desk_w / 2.0, desk_h / 2.0
    rot_pts = []
    for x, y in src_pts:
        dx, dy = x - cx, y - cy
        rx = cx + dx * math.cos(angle) - dy * math.sin(angle)
        ry = cy + dx * math.sin(angle) + dy * math.cos(angle)
        rot_pts.append([rx, ry])
    dst_pts = np.array(rot_pts, dtype=np.float32) + np.array(
        [[25, 18], [-35, 32], [18, -28], [-22, -16]], dtype=np.float32
    )

    matriz = cv2.getPerspectiveTransform(src_pts, dst_pts)
    return cv2.warpPerspective(
        desk, matriz, (desk_w, desk_h), borderValue=(175, 175, 175)
    )


def test_pipeline_ponta_a_ponta(tmp_path: Path) -> None:
    pdf_guia = tmp_path / "saida" / "folha_guia.pdf"
    layout_path = tmp_path / "saida" / "layout.json"
    layout = gerar_folha(pdf_path=pdf_guia, layout_path=layout_path, variacoes=3)

    assert pdf_guia.is_file()
    assert pdf_guia.read_bytes().startswith(b"%PDF")
    assert len(layout["cells"]) == len(set(CARACTERES_PTBR)) * 3

    foto_sintetica = _criar_imagem_folha_sintetica(layout)
    foto_path = tmp_path / "foto_pagina_0.png"
    ok, buf = cv2.imencode(".png", foto_sintetica)
    assert ok
    buf.tofile(str(foto_path))

    glifos_dir = tmp_path / "glifos"
    metadados = extrair_glifos(
        imagens=[foto_path],
        layout_path=layout_path,
        saida_dir=glifos_dir,
    )

    assert (glifos_dir / "metadados.json").is_file()
    metadados_lido = json.loads(
        (glifos_dir / "metadados.json").read_text(encoding="utf-8")
    )
    assert metadados_lido == metadados

    for ch in ("a", "o", "p", "g"):
        assert ch in metadados["glifos"]
        variacoes = metadados["glifos"][ch]
        assert len(variacoes) == 3
        for item in variacoes:
            png_file = glifos_dir / item["arquivo"]
            assert png_file.is_file()
            with Image.open(png_file) as im:
                assert im.mode == "RGBA"
                alpha = np.array(im.getchannel("A"))
            assert int(alpha.min()) == 0
            assert int(alpha.max()) > 200

            h = item["altura"]
            bo = item["baseline_offset"]
            if ch in ("a", "o"):
                assert 0.80 * h <= bo <= 1.15 * h
            else:
                assert 0.45 * h <= bo <= 0.80 * h
                assert (h - bo) > 15

    # Celulas vazias nao devem ser extraidas
    assert "b" not in metadados["glifos"]

    texto_path = tmp_path / "texto.txt"
    texto_path.write_text("papo gago\npaga o papo z!\n", encoding="utf-8")
    pdf_saida = tmp_path / "render" / "resultado.pdf"

    with pytest.warns(UserWarning, match="Caractere ausente"):
        res = renderizar_texto(
            texto_path=texto_path,
            glifos_dir=glifos_dir,
            saida_path=pdf_saida,
            pauta=True,
            cor="#1D3557",
            escala=0.5,
            seed=42,
        )

    assert pdf_saida.is_file()
    pdf_bytes = pdf_saida.read_bytes()
    assert len(pdf_bytes) > 1000
    assert pdf_bytes.startswith(b"%PDF")

    assert len(res["pngs"]) == 1
    png_saida = Path(res["pngs"][0])
    assert png_saida.is_file()
    with Image.open(png_saida) as im_out:
        assert im_out.size == (2480, 3508)
        arr = np.array(im_out.convert("RGB"), dtype=np.int16)

    # Verifica presenca de pixels tingidos proximos a #1D3557 (29, 53, 87)
    dist = np.abs(arr - np.array([29, 53, 87], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist <= 35)) > 200
    assert "z" in res["caracteres_ausentes"]
    assert "!" in res["caracteres_ausentes"]


def test_renderizar_segmentos_coloridos(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos_color"
    glifos_dir.mkdir(parents=True, exist_ok=True)

    meta_glifos: dict[str, list[dict]] = {}
    for ch in ("a", "o"):
        meta_glifos[ch] = []
        for var in range(2):
            img = Image.new("RGBA", (80, 100), (0, 0, 0, 0))
            arr = np.zeros((100, 80, 4), dtype=np.uint8)
            arr[25:75, 20:60, 3] = 255
            img = Image.fromarray(arr, mode="RGBA")
            fname = f"{ord(ch):04x}_{var}.png"
            img.save(glifos_dir / fname)
            meta_glifos[ch].append(
                {
                    "arquivo": fname,
                    "largura": 80,
                    "altura": 100,
                    "baseline_offset": 75,
                }
            )

    metadados = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(metadados), encoding="utf-8"
    )

    paginas, ausentes = renderizar_paginas(
        segmentos=[("aa", "#1D4ED8"), (" ", "#141414"), ("oo", "#B91C1C")],
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        seed=42,
    )
    assert ausentes == []
    arr = np.array(paginas[0].convert("RGB"), dtype=np.int16)

    dist_azul = np.abs(arr - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    dist_verm = np.abs(arr - np.array([185, 28, 28], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist_azul <= 35)) > 200
    assert int(np.count_nonzero(dist_verm <= 35)) > 200

    p_str, _ = renderizar_paginas(
        texto="ao ao",
        glifos_dir=glifos_dir,
        cor="#1D3557",
        escala=0.5,
        seed=42,
    )
    p_seg, _ = renderizar_paginas(
        segmentos=[("ao ao", "#1D3557")],
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
    )
    assert np.array_equal(np.array(p_str[0]), np.array(p_seg[0]))

    pdf_out = tmp_path / "colorido.pdf"
    res = renderizar_texto(
        segmentos=[("a", "#1D4ED8"), ("o", "#B91C1C")],
        glifos_dir=glifos_dir,
        saida_path=pdf_out,
        escala=0.5,
        seed=7,
    )
    assert pdf_out.is_file()
    assert pdf_out.read_bytes().startswith(b"%PDF")
    assert Path(res["pngs"][0]).is_file()


def test_limpar_texto_ia() -> None:
    bruto = (
        "### Título **Importante** __Aqui__\n"
        "```python\n"
        "x = 1\n"
        "```\n"
        "* Item   com “aspas” e ‘simples’ – travessão…\n"
        "+ Outro item 1º e 2ª vez: ü, ö, ä, ñ, coração e ação\n\n"
        "Fórmula: $$\\left(\\operatorname{sen}(x) \\cdot \\vec{v} \\times \\mathbb{R}\\right)$$\n"
        "Vetor $\\vec{A}$ com   espaços."
    )
    limpo = limpar_texto_ia(bruto)
    assert limpo == (
        "Título Importante Aqui\n"
        "x = 1\n"
        "- Item com \"aspas\" e 'simples' - travessão...\n"
        "- Outro item 1º e 2ª vez: u, o, a, n, coração e ação\n\n"
        "Fórmula: (sen(x) . v x R)\n"
        "Vetor A com espaços."
    )


def _criar_perfil_glifos_simples(glifos_dir: Path, caracteres: set[str]) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}
    for ch in caracteres:
        arr = np.zeros((90, 70, 4), dtype=np.uint8)
        arr[20:70, 18:52, 3] = 255
        fname = f"U+{ord(ch):04X}_0.png"
        Image.fromarray(arr, mode="RGBA").save(glifos_dir / fname)
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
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
                "glifos": meta_glifos,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_limpar_texto_ia_normaliza_unicode_e_espacos() -> None:
    composto = "Café coração ação éêíóôõúç"
    normalizado = limpar_texto_ia(unicodedata.normalize("NFD", composto))
    assert unicodedata.is_normalized("NFC", normalizado)
    assert normalizado == composto

    com_invisiveis = "Oi\u200b\u200c\u200d\ufeff\u00a0fim"
    assert limpar_texto_ia(com_invisiveis) == "Oi fim"


def test_renderizar_normaliza_unicode_e_descarta_largura_zero(
    tmp_path: Path,
) -> None:
    texto = "Café coração ação"
    glifos_dir = tmp_path / "glifos_unicode"
    _criar_perfil_glifos_simples(glifos_dir, set(texto) - {" "})

    _, ausentes = renderizar_paginas(
        texto=unicodedata.normalize("NFD", texto),
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    assert ausentes == []
    assert not any(unicodedata.combining(ch) for ch in ausentes)

    texto_invisiveis = "Oi\u200b\u200c\u200d\ufeff\u00a0fim"
    glifos_basicos = tmp_path / "glifos_espacos"
    _criar_perfil_glifos_simples(glifos_basicos, set("Oifm"))
    paginas_normalizadas, ausentes = renderizar_paginas(
        texto=texto_invisiveis,
        glifos_dir=glifos_basicos,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    paginas_referencia, ausentes_referencia = renderizar_paginas(
        texto="Oi fim",
        glifos_dir=glifos_basicos,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    assert ausentes == ausentes_referencia == []
    assert np.array_equal(
        np.array(paginas_normalizadas[0]), np.array(paginas_referencia[0])
    )


def test_renderizar_fallback_pontuacao_tipografica(tmp_path: Path) -> None:
    texto = "“Aspas” ‘simples’ — travessão – meia-risca …"
    glifos_dir = tmp_path / "glifos_pontuacao"
    caracteres = (
        set(texto) - {" ", "“", "”", "‘", "’", "—", "–", "…"}
    ) | {'"', "'", "-", "."}
    _criar_perfil_glifos_simples(glifos_dir, caracteres)

    _, ausentes = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    assert ausentes == []

    glifos_aspa_tipografica = tmp_path / "glifos_aspa_tipografica"
    _criar_perfil_glifos_simples(glifos_aspa_tipografica, {"“", "O", "i"})
    _, ausentes = renderizar_paginas(
        texto="“Oi",
        glifos_dir=glifos_aspa_tipografica,
        escala=0.5,
        seed=42,
        latex=False,
        ritmo_humano=False,
    )
    assert ausentes == []


def test_gerar_folha_matematica(tmp_path: Path) -> None:
    pdf_math = tmp_path / "saida" / "folha_guia_matematica.pdf"
    layout_math = tmp_path / "saida" / "layout_matematica.json"
    layout = gerar_folha(
        pdf_path=pdf_math,
        layout_path=layout_math,
        variacoes=3,
        tipo="matematica",
    )

    assert pdf_math.is_file()
    assert pdf_math.read_bytes().startswith(b"%PDF")
    assert layout_math.is_file()
    assert layout["tipo"] == "matematica"
    assert layout["num_pages"] == 2
    assert len(CARACTERES_MATEMATICA) == 69
    assert len(set(CARACTERES_MATEMATICA)) == 69
    assert len(layout["characters"]) == 69
    assert len(layout["cells"]) == 69 * 3

    simbolos_centro = {"∫", "∬", "∭", "∮", "∑", "∏", "\uE001", "\uE002", "\uE003", "\uE004", "\uE005", "\uE006", "\uE007"}
    for esperado in ("∬", "ℝ", "\u20d7", "α", "Ω", "·", *simbolos_centro):
        assert esperado in layout["characters"]

    for cell in layout["cells"]:
        if cell["char"] in simbolos_centro:
            assert cell["baseline_rel"] == 0.5
            assert cell["baseline_ratio"] == 0.5
            assert cell["alinhamento"] == "centro"
        else:
            assert cell["baseline_rel"] == 0.72
            assert cell["alinhamento"] == "base"


def test_extrair_glifo_pequeno_e_alinhamento(tmp_path: Path) -> None:
    pdf_math = tmp_path / "saida" / "folha_pequenos.pdf"
    layout_path = tmp_path / "saida" / "layout_pequenos.json"
    layout = gerar_folha(
        pdf_path=pdf_math,
        layout_path=layout_path,
        variacoes=2,
        caracteres="·°∫\uE007+",
        tipo="matematica",
    )

    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx, sy = can_w / float(page_w_mm), can_h / float(page_h_mm)
    canvas = np.full((can_h, can_w, 3), (250, 250, 248), dtype=np.uint8)

    fid = layout["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        fx, fy = int(round(fid[key][0] * sx)), int(round(fid[key][1] * sy))
        cv2.rectangle(
            canvas,
            (fx - half_x, fy - half_y),
            (fx + half_x, fy + half_y),
            (0, 0, 0),
            thickness=-1,
        )

    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    for cell in layout["cells"]:
        x0 = tl_px_x + float(cell["x"]) * span_x
        y0 = tl_px_y + float(cell["y"]) * span_y
        cw = float(cell["w"]) * span_x
        ch_px = float(cell["h"]) * span_y
        cx = int(round(x0 + cw * 0.5))
        cy = int(round(y0 + ch_px * 0.5))

        cv2.rectangle(
            canvas,
            (int(round(x0)), int(round(y0))),
            (int(round(x0 + cw)), int(round(y0 + ch_px))),
            (200, 200, 200),
            thickness=2,
        )
        y_base = int(round(y0 + float(cell["baseline_rel"]) * ch_px))
        cv2.line(
            canvas,
            (int(round(x0)), y_base),
            (int(round(x0 + cw)), y_base),
            (247, 232, 198),
            thickness=2,
        )

        if cell["char"] == "·":
            cv2.circle(canvas, (cx, cy), 2, (20, 20, 25), thickness=-1)
        elif cell["char"] == "°":
            cv2.circle(canvas, (cx, int(round(y0 + ch_px * 0.30))), 4, (20, 20, 25), thickness=2)
        elif cell["char"] in ("∫", "\uE007"):
            cv2.line(
                canvas,
                (cx, int(round(y0 + ch_px * 0.16))),
                (cx, int(round(y0 + ch_px * 0.84))),
                (20, 20, 25),
                thickness=5,
            )

    foto_path = tmp_path / "pagina_pequenos.png"
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    buf.tofile(str(foto_path))

    glifos_dir = tmp_path / "glifos_pequenos"
    meta = extrair_glifos(
        imagens=[foto_path],
        layout_path=layout_path,
        saida_dir=glifos_dir,
    )

    assert "+" not in meta["glifos"]
    for ch in ("·", "°"):
        assert len(meta["glifos"][ch]) == 2
        assert all(item["alinhamento"] == "base" for item in meta["glifos"][ch])
    for ch in ("∫", "\uE007"):
        assert len(meta["glifos"][ch]) == 2
        assert all(item["alinhamento"] == "centro" for item in meta["glifos"][ch])


def test_extrair_glifos_acumular(tmp_path: Path) -> None:
    pdf_guia = tmp_path / "saida" / "folha_guia_texto.pdf"
    layout_path = tmp_path / "saida" / "layout_texto.json"
    layout = gerar_folha(
        pdf_path=pdf_guia,
        layout_path=layout_path,
        variacoes=3,
        tipo="texto",
    )

    foto_sintetica = _criar_imagem_folha_sintetica(layout)
    foto_path = tmp_path / "foto_pagina_0.png"
    ok, buf = cv2.imencode(".png", foto_sintetica)
    assert ok
    buf.tofile(str(foto_path))

    glifos_dir = tmp_path / "glifos"
    meta1 = extrair_glifos(
        imagens=[foto_path],
        layout_path=layout_path,
        saida_dir=glifos_dir,
        acumular=False,
    )
    assert len(meta1["glifos"]["a"]) == 3
    bytes_a0 = (glifos_dir / "U+0061" / "0.png").read_bytes()

    # Segunda extracao da mesma folha com acumular=True deve gerar 3..5 sem sobrescrever 0..2
    meta2 = extrair_glifos(
        imagens=[foto_path],
        layout_path=layout_path,
        saida_dir=glifos_dir,
        acumular=True,
    )
    for ch in ("a", "o", "p", "g"):
        vars_ch = meta2["glifos"][ch]
        assert len(vars_ch) == 6
        assert [v["variacao"] for v in vars_ch] == [0, 1, 2, 3, 4, 5]
        for idx in range(6):
            assert (glifos_dir / f"U+{ord(ch):04X}" / f"{idx}.png").is_file()
    assert (glifos_dir / "U+0061" / "0.png").read_bytes() == bytes_a0

    # Combinando ficha de matematica sem apagar os caracteres de texto anteriores
    pdf_math = tmp_path / "saida" / "folha_guia_matematica.pdf"
    layout_math_path = tmp_path / "saida" / "layout_matematica.json"
    layout_math = gerar_folha(
        pdf_path=pdf_math,
        layout_path=layout_math_path,
        variacoes=2,
        caracteres="α",
        tipo="matematica",
    )
    # Reutiliza _criar_imagem_folha_sintetica desenhando traco para 'α' na celula
    can_w, can_h = [int(v) for v in layout_math["canonical_size_px"]]
    # Cria pagina limpa com os fiduciais e um traco na primeira celula de 'α'
    page_math = np.full((can_h, can_w, 3), (250, 250, 248), dtype=np.uint8)
    page_w_mm, page_h_mm = layout_math["page_size_mm"]
    sx, sy = can_w / float(page_w_mm), can_h / float(page_h_mm)
    fid = layout_math["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        fx, fy = int(round(fid[key][0] * sx)), int(round(fid[key][1] * sy))
        cv2.rectangle(
            page_math, (fx - half_x, fy - half_y), (fx + half_x, fy + half_y), (0, 0, 0), -1
        )
    tl_px_x, tl_px_y = fid["top_left"][0] * sx, fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy
    for cell in layout_math["cells"]:
        x0 = tl_px_x + float(cell["x"]) * span_x
        y0 = tl_px_y + float(cell["y"]) * span_y
        cw = float(cell["w"]) * span_x
        ch_px = float(cell["h"]) * span_y
        _desenhar_glifo_sintetico(page_math, "o", x0, y0, cw, ch_px, int(cell["variation"]))

    foto_math_path = tmp_path / "foto_math.png"
    ok_m, buf_m = cv2.imencode(".png", page_math)
    assert ok_m
    buf_m.tofile(str(foto_math_path))
    meta3 = extrair_glifos(
        imagens=[foto_math_path],
        layout_path=layout_math_path,
        saida_dir=glifos_dir,
        acumular=True,
    )
    assert len(meta3["glifos"]["a"]) == 6
    assert len(meta3["glifos"]["α"]) == 2


def _criar_glifos_latex_sinteticos(glifos_dir: Path, incluir_seta_vec: bool = True) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    chars = list("∬SF·ndemℝ3()/√°ab90→")
    if incluir_seta_vec:
        chars.append("\u20d7")

    meta_glifos: dict[str, list[dict]] = {}
    for ch in chars:
        arr = np.zeros((90, 70, 4), dtype=np.uint8)
        if ch == "\u20d7":
            arr[18:28, 12:58, 3] = 255
        else:
            arr[20:70, 18:52, 3] = 255
        img = Image.fromarray(arr, mode="RGBA")
        fname = f"U+{ord(ch):04X}_0.png"
        img.save(glifos_dir / fname)
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 70,
                "altura": 90,
                "baseline_offset": 70,
            }
        ]

    metadados = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(metadados, ensure_ascii=False), encoding="utf-8"
    )


def test_renderizar_latex_niveis_1_e_2(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos_latex"
    _criar_glifos_latex_sinteticos(glifos_dir, incluir_seta_vec=True)

    texto_file = tmp_path / "formula.txt"
    texto_file.write_text(
        r"$\iint_S \vec{F} \cdot \vec{n} \, dS$ em $\mathbb{R}^3$ e \frac{a}{b} \sqrt{a} 90^\circ",
        encoding="utf-8",
    )
    pdf_out = tmp_path / "latex.pdf"
    res = renderizar_texto(
        texto_path=texto_file,
        glifos_dir=glifos_dir,
        saida_path=pdf_out,
        cor="#1D4ED8",
        escala=0.5,
        seed=42,
        latex=True,
    )
    assert res["caracteres_ausentes"] == []
    assert pdf_out.is_file()
    assert pdf_out.read_bytes().startswith(b"%PDF")

    with Image.open(res["pngs"][0]) as im_out:
        arr = np.array(im_out.convert("RGB"), dtype=np.int16)
    dist = np.abs(arr - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist <= 35)) > 500

    # Testa fallback para '→' quando '\u20d7' nao esta presente
    glifos_fb = tmp_path / "glifos_latex_fb"
    _criar_glifos_latex_sinteticos(glifos_fb, incluir_seta_vec=False)
    paginas_fb, ausentes_fb = renderizar_paginas(
        segmentos=[(r"\vec{F}", "#B91C1C"), (" ", "#141414"), (r"\mathbb{R}^3", "#1D4ED8")],
        glifos_dir=glifos_fb,
        escala=0.5,
        seed=7,
        latex=True,
    )
    assert ausentes_fb == []
    arr_fb = np.array(paginas_fb[0].convert("RGB"), dtype=np.int16)
    dist_verm = np.abs(arr_fb - np.array([185, 28, 28], dtype=np.int16)).max(axis=2)
    dist_azul = np.abs(arr_fb - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist_verm <= 35)) > 200
    assert int(np.count_nonzero(dist_azul <= 35)) > 200

    # Testa limpar_texto_ia preservando LaTeX
    bruto_latex = "### **Teorema**\n“Fluxo”: $\\iint_S \\vec{F} \\cdot \\vec{n} \\, dS$ – ö"
    limpo_latex = limpar_texto_ia(bruto_latex, preservar_latex=True)
    assert limpo_latex == (
        "Teorema\n"
        '"Fluxo": $\\iint_S \\vec{F} \\cdot \\vec{n} \\, dS$ - o'
    )


def _criar_glifos_bloco_sinteticos(
    glifos_dir: Path,
    incluir_delim_2l: bool = True,
) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    chars = list("∬SF·nd=R∂ru×v|()ab/c") + ["\u20d7"]
    if incluir_delim_2l:
        chars.append("\uE007")

    meta_glifos: dict[str, list[dict]] = {}
    for ch in chars:
        arr = np.zeros((90, 70, 4), dtype=np.uint8)
        if ch == "\u20d7":
            arr[18:28, 12:58, 3] = 255
        elif ch in ("∬", "\uE007"):
            arr[8:82, 26:44, 3] = 255
        else:
            arr[20:70, 18:52, 3] = 255
        img = Image.fromarray(arr, mode="RGBA")
        fname = f"U+{ord(ch):04X}_0.png"
        img.save(glifos_dir / fname)
        alinhamento = "centro" if ch in ("∬", "\uE007") else "base"
        bo = 45 if alinhamento == "centro" else 70
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 70,
                "altura": 90,
                "baseline_offset": bo,
                "alinhamento": alinhamento,
            }
        ]

    metadados = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(metadados, ensure_ascii=False), encoding="utf-8"
    )


def test_renderizar_bloco_equacao_2_linhas(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos_bloco"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=True)

    texto_file = tmp_path / "bloco.txt"
    texto_file.write_text(
        r"$$ \iint_S \vec{F} \cdot \vec{n} \, dS = \iint_R \left| \frac{\partial \vec{r}}{\partial u} \times \frac{\partial \vec{r}}{\partial v} \right| du\,dv $$",
        encoding="utf-8",
    )
    pdf_out = tmp_path / "bloco.pdf"
    res = renderizar_texto(
        texto_path=texto_file,
        glifos_dir=glifos_dir,
        saida_path=pdf_out,
        pauta=True,
        cor="#1D4ED8",
        escala=0.5,
        seed=42,
        latex=True,
    )
    assert res["caracteres_ausentes"] == []
    assert pdf_out.is_file()
    assert pdf_out.read_bytes().startswith(b"%PDF")
    with Image.open(res["pngs"][0]) as im_out:
        arr = np.array(im_out.convert("RGB"), dtype=np.int16)
    dist = np.abs(arr - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist <= 35)) > 800

    # Fallback para '|' normal quando \uE007 ainda nao existe em glifos/
    glifos_fb = tmp_path / "glifos_bloco_fb"
    _criar_glifos_bloco_sinteticos(glifos_fb, incluir_delim_2l=False)
    paginas_fb, ausentes_fb = renderizar_paginas(
        texto=r"$$ \left| \frac{a}{b} \right| $$",
        glifos_dir=glifos_fb,
        escala=0.5,
        seed=7,
        latex=True,
    )
    assert ausentes_fb == []
    assert len(paginas_fb) == 1

    # Inline ($\frac{a}{b}$), \[...\] e fracao aninhada (fallback linear)
    paginas_mix, ausentes_mix = renderizar_paginas(
        texto="a $\\frac{a}{b}$\n\\[ \\frac{a}{b} \\]\n$$ \\frac{\\frac{a}{b}}{c} $$",
        glifos_dir=glifos_dir,
        escala=0.5,
        seed=7,
        latex=True,
    )
    assert ausentes_mix == []
    assert len(paginas_mix) == 1


def _criar_glifos_superficie_sinteticos(
    glifos_dir: Path,
    incluir_raiz: bool = True,
) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    chars = list("∬Sf(x,y,z)d=Rg1+∂2A") + ["\uE001", "\uE002"]
    if incluir_raiz:
        chars.append("√")

    meta_glifos: dict[str, list[dict]] = {}
    for ch in chars:
        arr = np.zeros((90, 70, 4), dtype=np.uint8)
        if ch in ("∬", "\uE001", "\uE002"):
            arr[8:82, 26:44, 3] = 255
        elif ch == "√":
            alpha = np.zeros((90, 70), dtype=np.uint8)
            pts = np.array([[6, 52], [18, 46], [32, 78], [62, 10]], dtype=np.int32)
            cv2.polylines(alpha, [pts], False, 255, 5, lineType=cv2.LINE_AA)
            arr[:, :, 3] = alpha
        else:
            arr[20:70, 18:52, 3] = 255
        img = Image.fromarray(arr, mode="RGBA")
        fname = f"U+{ord(ch):04X}_0.png"
        img.save(glifos_dir / fname)
        alinhamento = "centro" if ch in ("∬", "\uE001", "\uE002") else "base"
        bo = 45 if alinhamento == "centro" else 70
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 70,
                "altura": 90,
                "baseline_offset": bo,
                "alinhamento": alinhamento,
            }
        ]

    metadados = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(metadados, ensure_ascii=False), encoding="utf-8"
    )


def test_raiz_expansivel_e_polimento_visual(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "glifos_superficie"
    _criar_glifos_superficie_sinteticos(glifos_dir, incluir_raiz=True)

    formula_superficie = (
        r"$$ \iint_S f(x,y,z)\,dS = \iint_R f(x,y,g(x,y)) "
        r"\sqrt{1 + \left(\frac{\partial z}{\partial x}\right)^2 "
        r"+ \left(\frac{\partial z}{\partial y}\right)^2} dA $$"
    )
    texto_file = tmp_path / "superficie.txt"
    texto_file.write_text(formula_superficie, encoding="utf-8")

    pdf_out = tmp_path / "superficie.pdf"
    res = renderizar_texto(
        texto_path=texto_file,
        glifos_dir=glifos_dir,
        saida_path=pdf_out,
        pauta=True,
        cor="#1D4ED8",
        escala=0.68,
        seed=42,
        latex=True,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    assert res["caracteres_ausentes"] == []
    assert pdf_out.is_file()
    assert pdf_out.read_bytes().startswith(b"%PDF")
    with Image.open(res["pngs"][0]) as im_out:
        arr = np.array(im_out.convert("RGB"), dtype=np.int16)
    dist_azul = np.abs(arr - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist_azul <= 35)) > 1500

    # Fallback seguro quando '√' nao existe em glifos/
    glifos_sem_raiz = tmp_path / "glifos_sem_raiz"
    _criar_glifos_superficie_sinteticos(glifos_sem_raiz, incluir_raiz=False)
    with pytest.warns(UserWarning, match="Caractere ausente"):
        pags_fb, ausentes_fb = renderizar_paginas(
            texto=r"$$ \sqrt{\frac{z}{x}} $$",
            glifos_dir=glifos_sem_raiz,
            escala=0.68,
            seed=7,
            latex=True,
            ritmo_humano=True,
            modo_escaneado=False,
        )
    assert "√" in ausentes_fb
    assert len(pags_fb) == 1

    # Execucao com ritmo_humano=True e modo_escaneado=True (com e sem pauta)
    for usar_pauta in (False, True):
        pags_scan1, aus_scan1 = renderizar_paginas(
            texto=formula_superficie,
            glifos_dir=glifos_dir,
            pauta=usar_pauta,
            cor="#1D4ED8",
            escala=0.68,
            seed=99,
            latex=True,
            ritmo_humano=True,
            modo_escaneado=True,
        )
        pags_scan2, _ = renderizar_paginas(
            texto=formula_superficie,
            glifos_dir=glifos_dir,
            pauta=usar_pauta,
            cor="#1D4ED8",
            escala=0.68,
            seed=99,
            latex=True,
            ritmo_humano=True,
            modo_escaneado=True,
        )
        assert aus_scan1 == []
        assert len(pags_scan1) == 1
        arr_scan = np.array(pags_scan1[0].convert("RGB"), dtype=np.uint8)
        assert np.array_equal(arr_scan, np.array(pags_scan2[0].convert("RGB"), dtype=np.uint8))

        bg_amostra = arr_scan[60:200, 60:200]
        assert not np.all(bg_amostra == 255)
        assert float(bg_amostra.mean()) < 252.0
        assert float(bg_amostra[:, :, 0].mean()) > float(bg_amostra[:, :, 2].mean())


def _mascara_tinta(pagina: Image.Image) -> np.ndarray:
    arr = np.array(pagina.convert("RGB"), dtype=np.int16)
    return arr.min(axis=2) < 160


def test_partial_sem_espaco_extra() -> None:
    rgb = (0, 0, 0)

    toks_inline = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"$\frac{\partial P}{\partial x}$"],
        bloco=False,
    )
    assert "".join(t.char for t in toks_inline if isinstance(t, RenderToken)) == "(∂P/∂x)"

    toks_eq = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"\partial S = C"],
        bloco=False,
    )
    assert "".join(t.char for t in toks_eq if isinstance(t, RenderToken)) == "∂S = C"

    toks_vec = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"\partial \vec{r}"],
        bloco=False,
    )
    render_vec = [t for t in toks_vec if isinstance(t, RenderToken)]
    assert "".join(t.char for t in render_vec) == "∂r"
    assert render_vec[-1].vetor is True

    toks_bloco = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"\frac{\partial P}{\partial x}"],
        bloco=True,
    )
    fracs = [t for t in toks_bloco if isinstance(t, FractionToken)]
    assert len(fracs) == 1
    assert "".join(t.char for t in fracs[0].numerador if isinstance(t, RenderToken)) == "∂P"
    assert "".join(t.char for t in fracs[0].denominador if isinstance(t, RenderToken)) == "∂x"


def test_equacao_bloco_centralizada(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_centro"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    pags_cen, aus_cen = renderizar_paginas(
        texto=r"$$ a = b $$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        seed=3,
        latex=True,
        ritmo_humano=False,
        modo_escaneado=False,
        centralizar_equacoes=True,
    )
    assert aus_cen == []
    cols_cen = np.where(_mascara_tinta(pags_cen[0]).any(axis=0))[0]
    x_min_cen = int(cols_cen.min())
    x_max_cen = int(cols_cen.max())

    pags_esq, aus_esq = renderizar_paginas(
        texto=r"$$ a = b $$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        seed=3,
        latex=True,
        ritmo_humano=False,
        modo_escaneado=False,
        centralizar_equacoes=False,
    )
    assert aus_esq == []
    cols_esq = np.where(_mascara_tinta(pags_esq[0]).any(axis=0))[0]
    x_min_esq = int(cols_esq.min())

    assert x_min_cen > MARGIN_LEFT_PX + 600
    assert x_min_esq < MARGIN_LEFT_PX + 80
    margem_dir_eq = (2480 - MARGIN_RIGHT_PX) - x_max_cen
    margem_esq_eq = x_min_cen - MARGIN_LEFT_PX
    assert abs(margem_esq_eq - margem_dir_eq) < 40

    pags_ritmo, aus_ritmo = renderizar_paginas(
        texto=r"$$ a = b $$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        seed=3,
        latex=True,
        ritmo_humano=True,
        modo_escaneado=False,
        centralizar_equacoes=True,
    )
    assert aus_ritmo == []
    cols_ritmo = np.where(_mascara_tinta(pags_ritmo[0]).any(axis=0))[0]
    assert int(cols_ritmo.min()) > MARGIN_LEFT_PX + 600


def test_recuo_paragrafo_tab(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_tab"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    texto = "\t" + " ".join(["ab"] * 45)
    pags, ausentes = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        seed=5,
        latex=True,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert ausentes == []

    mask = _mascara_tinta(pags[0])
    rows = np.where(mask.any(axis=1))[0]
    splits = np.where(np.diff(rows) > 5)[0] + 1
    bandas = np.split(rows, splits)
    assert len(bandas) >= 2

    x_linha1 = int(np.where(mask[bandas[0]].any(axis=0))[0].min())
    x_linha2 = int(np.where(mask[bandas[1]].any(axis=0))[0].min())
    assert 100 < (x_linha1 - x_linha2) < 230
    assert abs(x_linha2 - MARGIN_LEFT_PX) < 60

    assert limpar_texto_ia("\tParagrafo   com  recuo\n  segunda") == (
        "\tParagrafo com recuo\n  segunda"
    )


def test_escala_nao_altera_pauta(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_escala"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    pags_peq, aus_peq = renderizar_paginas(
        texto="ab ab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.45,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    pags_grd, aus_grd = renderizar_paginas(
        texto="ab ab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.95,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus_peq == []
    assert aus_grd == []
    assert len(pags_peq) == 1
    assert len(pags_grd) == 1

    def _linhas_pauta_y(pagina: Image.Image) -> list[int]:
        arr = np.array(pagina.convert("RGB"), dtype=np.uint8)
        faixa = arr[:, 140:240]
        eh_pauta = np.all(
            faixa == np.array([203, 217, 230], dtype=np.uint8), axis=(1, 2)
        )
        ys = np.where(eh_pauta)[0]
        assert len(ys) > 0
        splits = np.where(np.diff(ys) > 2)[0] + 1
        return [int(grupo[0]) for grupo in np.split(ys, splits)]

    def _altura_tinta(pagina: Image.Image) -> int:
        rows = np.where(_mascara_tinta(pagina).any(axis=1))[0]
        assert len(rows) > 0
        return int(rows.max() - rows.min() + 1)

    ys_peq = _linhas_pauta_y(pags_peq[0])
    ys_grd = _linhas_pauta_y(pags_grd[0])
    assert len(ys_peq) >= 15
    assert ys_peq == ys_grd
    assert _altura_tinta(pags_grd[0]) > _altura_tinta(pags_peq[0])


def test_presets_pauta_mm(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_pauta_mm"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    pags_6, aus_6 = renderizar_paginas(
        texto="ab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.68,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        pauta_mm=6.0,
    )
    pags_10, aus_10 = renderizar_paginas(
        texto="ab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.68,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        pauta_mm=10.0,
    )
    assert aus_6 == []
    assert aus_10 == []

    def _linhas_pauta_y(pagina: Image.Image) -> list[int]:
        arr = np.array(pagina.convert("RGB"), dtype=np.uint8)
        faixa = arr[:, 140:240]
        eh_pauta = np.all(
            faixa == np.array([203, 217, 230], dtype=np.uint8), axis=(1, 2)
        )
        ys = np.where(eh_pauta)[0]
        assert len(ys) > 0
        splits = np.where(np.diff(ys) > 2)[0] + 1
        return [int(grupo[0]) for grupo in np.split(ys, splits)]

    ys_6 = _linhas_pauta_y(pags_6[0])
    ys_10 = _linhas_pauta_y(pags_10[0])
    assert len(ys_6) > len(ys_10) >= 15

    step_6 = float(np.median(np.diff(ys_6)))
    step_10 = float(np.median(np.diff(ys_10)))
    assert step_6 < step_10
    assert abs(step_6 - (6.0 * 3508.0 / 297.0)) <= 2.0
    assert abs(step_10 - (10.0 * 3508.0 / 297.0)) <= 2.0


def test_fundo_personalizado_deteccao_e_render(tmp_path: Path) -> None:
    fundo_arr = np.full((3508, 2480, 3), 255, dtype=np.uint8)
    esperados_y = [360 + i * 110 for i in range(25)]
    for y_l in esperados_y:
        cv2.line(fundo_arr, (180, y_l), (2300, y_l), (205, 205, 205), thickness=2)

    cv2.putText(
        fundo_arr,
        "Marca d'agua - Folha A4",
        (950, 3380),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.1,
        (190, 190, 190),
        2,
        cv2.LINE_AA,
    )

    fundo_path = tmp_path / "folha_custom.png"
    Image.fromarray(fundo_arr, mode="RGB").save(fundo_path)

    fundo_img, baselines_y, x_esq, x_dir = _carregar_fundo_personalizado(
        fundo_path, 2480, 3508
    )
    assert fundo_img.size == (2480, 3508)
    assert len(baselines_y) == len(esperados_y)
    for detectado, esperado in zip(baselines_y, esperados_y, strict=True):
        assert abs(detectado - esperado) <= 2.0
    assert 150.0 <= x_esq <= 320.0
    assert 2150.0 <= x_dir <= 2380.0
    assert (x_dir - x_esq) > 1800.0

    glifos_dir = tmp_path / "g_custom"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    for modo_scan in (False, True):
        pags, aus = renderizar_paginas(
            texto="ab ab\n$$ a = b $$\nab",
            glifos_dir=glifos_dir,
            pauta=True,
            cor="#1D4ED8",
            escala=0.68,
            seed=42,
            ritmo_humano=True,
            modo_escaneado=modo_scan,
            fundo_personalizado=fundo_path,
        )
        assert aus == []
        assert len(pags) == 1
        assert pags[0].size == (2480, 3508)

        arr_out = np.array(pags[0].convert("RGB"), dtype=np.int16)
        dist_azul = np.abs(arr_out - np.array([29, 78, 216], dtype=np.int16)).max(
            axis=2
        )
        assert int(np.count_nonzero(dist_azul <= 45)) > 300

        if not modo_scan:
            faixa_esq = arr_out[:, 140:170]
            pauta_sint = np.all(
                faixa_esq == np.array([203, 217, 230], dtype=np.int16), axis=(1, 2)
            )
            assert int(np.count_nonzero(pauta_sint)) == 0


def _linhas_pauta_azuis_y(pagina: Image.Image) -> list[int]:
    arr = np.array(pagina.convert("RGB"), dtype=np.uint8)
    faixa = arr[:, 140:240]
    eh_pauta = np.all(
        faixa == np.array([203, 217, 230], dtype=np.uint8), axis=(1, 2)
    )
    ys = np.where(eh_pauta)[0]
    assert len(ys) > 0
    splits = np.where(np.diff(ys) > 2)[0] + 1
    return [int(grupo[0]) for grupo in np.split(ys, splits)]


def _criar_imagens_sinteticas_layout(layout: dict) -> list[np.ndarray]:
    """Cria uma imagem sintetica por pagina do layout com tracos em todas as celulas."""
    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)
    fid = layout["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    by_page: dict[int, list[dict]] = {}
    for cell in layout["cells"]:
        by_page.setdefault(int(cell["page"]), []).append(cell)

    imagens: list[np.ndarray] = []
    for page_idx in range(int(layout["num_pages"])):
        canvas = np.full((can_h, can_w, 3), (250, 250, 248), dtype=np.uint8)
        for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
            fx = int(round(fid[key][0] * sx))
            fy = int(round(fid[key][1] * sy))
            cv2.rectangle(
                canvas,
                (fx - half_x, fy - half_y),
                (fx + half_x, fy + half_y),
                (0, 0, 0),
                thickness=-1,
            )

        for cell in by_page.get(page_idx, []):
            x0 = tl_px_x + float(cell["x"]) * span_x
            y0 = tl_px_y + float(cell["y"]) * span_y
            cw = float(cell["w"]) * span_x
            ch_px = float(cell["h"]) * span_y
            cv2.rectangle(
                canvas,
                (int(round(x0)), int(round(y0))),
                (int(round(x0 + cw)), int(round(y0 + ch_px))),
                (200, 200, 200),
                thickness=2,
            )
            y_base = int(round(y0 + float(cell["baseline_ratio"]) * ch_px))
            cv2.line(
                canvas,
                (int(round(x0)), y_base),
                (int(round(x0 + cw)), y_base),
                (247, 232, 198),
                thickness=2,
            )
            _desenhar_glifo_sintetico(
                canvas,
                "o",
                x0,
                y0,
                cw,
                ch_px,
                int(cell["variation"]) % 3,
            )
        imagens.append(canvas)
    return imagens


def test_pular_primeira_linha_todas_paginas(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_skip"
    _criar_glifos_bloco_sinteticos(glifos_dir, incluir_delim_2l=False)

    # 1. Pauta padrao (7 mm): primeira linha deve ser pulada sem mover a pauta
    pags_normal, aus_n = renderizar_paginas(
        texto="ab\nab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.5,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        pauta_mm=7.0,
        pular_primeira_linha=False,
    )
    pags_skip, aus_s = renderizar_paginas(
        texto="ab\nab",
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.5,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        pauta_mm=7.0,
        pular_primeira_linha=True,
    )
    assert aus_n == []
    assert aus_s == []
    ys_pauta_n = _linhas_pauta_azuis_y(pags_normal[0])
    ys_pauta_s = _linhas_pauta_azuis_y(pags_skip[0])
    assert ys_pauta_n == ys_pauta_s

    top_normal = int(np.where(_mascara_tinta(pags_normal[0]).any(axis=1))[0].min())
    top_skip = int(np.where(_mascara_tinta(pags_skip[0]).any(axis=1))[0].min())
    passo_7mm = 7.0 * 3508.0 / 297.0
    assert abs((top_skip - top_normal) - passo_7mm) <= 5.0

    # 2. Multiplas paginas com pauta: todas as paginas devem pular a 1a linha util
    texto_multi = "\n".join(["ab"] * 45)
    pags_multi, aus_m = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.5,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        pauta_mm=10.0,
        pular_primeira_linha=True,
    )
    assert aus_m == []
    assert len(pags_multi) >= 2
    for pag in pags_multi:
        ys_p = _linhas_pauta_azuis_y(pag)
        mask_t = _mascara_tinta(pag)
        # Nenhuma tinta na primeira linha util (acima/na primeira pauta)
        assert not mask_t[max(0, ys_p[0] - 40) : ys_p[0] + 10, :].any()
        # Tinta presente na segunda linha util (proxima a ys_p[1])
        assert mask_t[max(0, ys_p[1] - 45) : ys_p[1] + 10, :].any()

    # 3. Fundo personalizado (baselines_y): pula linha 0 em todas as paginas
    fundo_arr = np.full((3508, 2480, 3), 255, dtype=np.uint8)
    esperados_y = [400 + i * 160 for i in range(5)]
    for y_l in esperados_y:
        cv2.line(fundo_arr, (180, y_l), (2300, y_l), (205, 205, 205), thickness=2)
    fundo_path = tmp_path / "fundo_skip.png"
    Image.fromarray(fundo_arr, mode="RGB").save(fundo_path)

    pags_custom, aus_c = renderizar_paginas(
        texto="\n".join(["ab"] * 6),
        glifos_dir=glifos_dir,
        pauta=False,
        cor="#1D4ED8",
        escala=0.5,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
        fundo_personalizado=fundo_path,
        pular_primeira_linha=True,
    )
    assert aus_c == []
    # 5 linhas no fundo - 1 pulada = 4 uteis por pagina -> 6 linhas em 2 paginas
    assert len(pags_custom) == 2
    for pag in pags_custom:
        arr_rgb = np.array(pag.convert("RGB"), dtype=np.int16)
        ink_azul = np.abs(arr_rgb - np.array([29, 78, 216], dtype=np.int16)).max(axis=2) <= 45
        # Sem tinta azul na 1a linha (y=400)
        assert not ink_azul[350:420, :].any()
        # Com tinta azul na 2a linha (y=560)
        assert ink_azul[500:580, :].any()

    # 4. Persistencia .hwpy e bridge (render_preview + export_pdf)
    proj_path = save_project(
        tmp_path / "skip_test.hwpy",
        {
            "segments": [["ab", "#141414"]],
            "pular_primeira_linha": True,
        },
    )
    loaded = load_project(proj_path)
    assert loaded["pular_primeira_linha"] is True

    legacy_path = tmp_path / "legacy.hwpy"
    legacy_path.write_text(
        json.dumps({"schema_version": "1.0", "segments": [["ab", "#141414"]]}),
        encoding="utf-8",
    )
    assert load_project(legacy_path)["pular_primeira_linha"] is False

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    payload = {
        "profile": str(demo_dir),
        "segments": [["Teste de linha pulada.", "#141414"]],
        "pauta": True,
        "pauta_mm": 7.0,
        "modo_escaneado": False,
        "pular_primeira_linha": True,
        "seed": 7,
    }
    prev = bridge.render_preview(payload)
    assert prev["ok"] is True
    assert prev["ausentes"] == []
    pdf_out = tmp_path / "skip_bridge.pdf"
    exp = bridge.export_pdf(payload, output_path=str(pdf_out))
    assert exp["ok"] is True
    assert pdf_out.is_file()


def test_novos_simbolos_demo_e_folha_guia(tmp_path: Path) -> None:
    novos_simbolos = ("ª", "º", "&", "#", "*", "@")
    for sym in novos_simbolos:
        assert sym in CARACTERES_PTBR

    # Folha-guia padrao 'texto' contem todos os novos simbolos
    layout_texto = gerar_folha(
        pdf_path=tmp_path / "folha_texto.pdf",
        layout_path=tmp_path / "layout_texto.json",
        variacoes=1,
        tipo="texto",
    )
    chars_layout = {c["char"] for c in layout_texto["cells"]}
    for sym in novos_simbolos:
        assert sym in layout_texto["characters"]
        assert sym in chars_layout

    # Perfil Demo contem os novos glifos em metadados e arquivos PNG validos
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    demo_meta = json.loads((demo_dir / "metadados.json").read_text(encoding="utf-8"))
    for sym in novos_simbolos:
        assert sym in demo_meta["glifos"]
        assert len(demo_meta["glifos"][sym]) >= 1
        for item in demo_meta["glifos"][sym]:
            assert (demo_dir / item["arquivo"]).is_file()

    # Extrator extrai normalmente os 6 novos simbolos a partir da folha-guia
    layout_sym = gerar_folha(
        pdf_path=tmp_path / "folha_sym.pdf",
        layout_path=tmp_path / "layout_sym.json",
        variacoes=2,
        caracteres="ªº&#*@",
        tipo="texto",
    )
    imgs_sym = _criar_imagens_sinteticas_layout(layout_sym)
    foto_sym = tmp_path / "foto_sym.png"
    ok, buf = cv2.imencode(".png", imgs_sym[0])
    assert ok
    buf.tofile(str(foto_sym))

    meta_extr = extrair_glifos(
        imagens=[foto_sym],
        layout_path=tmp_path / "layout_sym.json",
        saida_dir=tmp_path / "glifos_sym",
    )
    for sym in novos_simbolos:
        assert sym in meta_extr["glifos"]
        assert len(meta_extr["glifos"][sym]) == 2

    # Renderizacao com perfil Demo (com e sem LaTeX) sem caracteres ausentes
    texto_teste = "1ª 2º A&B #1 *ok* user@ex.com"
    for usar_latex in (True, False):
        pags, ausentes = renderizar_paginas(
            texto=texto_teste,
            glifos_dir=demo_dir,
            pauta=False,
            cor="#141414",
            escala=0.65,
            seed=11,
            latex=usar_latex,
            ritmo_humano=False,
            modo_escaneado=False,
        )
        assert ausentes == []
        assert len(pags) == 1
        assert int(np.count_nonzero(_mascara_tinta(pags[0]))) > 500


def test_folha_guia_aproveitamento_espaco_e_extracao(tmp_path: Path) -> None:
    cells_texto = COLS * ROWS
    cells_math = COLS * ROWS_MATEMATICA

    # Texto PT-BR (104 chars, 12x9 = 108 celulas/pag): 3 variacoes -> 3 paginas bem ocupadas (96/108 na ultima)
    layout_txt = gerar_folha(
        pdf_path=tmp_path / "txt.pdf",
        layout_path=tmp_path / "txt.json",
        variacoes=3,
        tipo="texto",
    )
    assert layout_txt["num_pages"] == 3
    pags_txt_ultima = [c for c in layout_txt["cells"] if c["page"] == 2]
    assert len(pags_txt_ultima) > cells_texto // 2

    # Matematica (69 chars, 12x9 = 108 celulas/pag): 2 variacoes -> 138 base (30 na pag 2 <= 54) -> preenche pag 2
    layout_math = gerar_folha(
        pdf_path=tmp_path / "math.pdf",
        layout_path=tmp_path / "math.json",
        variacoes=2,
        tipo="matematica",
    )
    assert layout_math["num_pages"] == 2
    assert layout_math["variations_per_char"] == 2
    assert len(layout_math["cells"]) == 2 * cells_math
    pares_math = [(c["char"], c["variation"]) for c in layout_math["cells"]]
    assert len(pares_math) == len(set(pares_math))

    # Conjunto com letras, digitos e novos simbolos que deixaria pag 2 quase vazia (58 * 2 = 116 -> 8 na pag 2)
    chars_teste = "abcdefghijklmnopqrstuvwxyz0123456789ªº&#*@ABCDEFGHIJKLMNOP"
    assert len(chars_teste) == 58
    pdf_opt = tmp_path / "opt.pdf"
    layout_opt_path = tmp_path / "opt.json"
    layout_opt = gerar_folha(
        pdf_path=pdf_opt,
        layout_path=layout_opt_path,
        variacoes=2,
        caracteres=chars_teste,
        tipo="texto",
    )
    assert layout_opt["num_pages"] == 2
    assert layout_opt["variations_per_char"] == 2
    assert len(layout_opt["cells"]) == 2 * cells_texto

    contagens: dict[str, list[int]] = {}
    for c in layout_opt["cells"]:
        contagens.setdefault(c["char"], []).append(int(c["variation"]))
    for ch in chars_teste:
        vars_ch = sorted(contagens[ch])
        assert vars_ch == list(range(len(vars_ch)))
        assert len(vars_ch) >= 2
    for ch_prio in ("a", "0", "ª", "º", "&", "#", "*", "@"):
        assert len(contagens[ch_prio]) > 2

    # Garante que o extractor.py extrai todas as paginas e variacoes extras sem erros
    imgs_opt = _criar_imagens_sinteticas_layout(layout_opt)
    img_paths: list[Path] = []
    for idx, img_bgr in enumerate(imgs_opt):
        p = tmp_path / f"opt_pag_{idx}.png"
        ok, buf = cv2.imencode(".png", img_bgr)
        assert ok
        buf.tofile(str(p))
        img_paths.append(p)

    meta_opt = extrair_glifos(
        imagens=img_paths,
        layout_path=layout_opt_path,
        saida_dir=tmp_path / "glifos_opt",
    )
    for ch in chars_teste:
        assert len(meta_opt["glifos"][ch]) == len(contagens[ch])


def test_folha_guia_idiomas_en_es_ru_e_extracao(tmp_path: Path) -> None:
    cells_texto = COLS * ROWS

    # 1. Ingles (EN): sem caracteres especificos de PT, ES ou RU
    layout_en = gerar_folha(
        pdf_path=tmp_path / "en.pdf",
        layout_path=tmp_path / "en.json",
        variacoes=2,
        tipo="en",
    )
    assert (tmp_path / "en.pdf").read_bytes().startswith(b"%PDF")
    assert layout_en["tipo"] == "en"
    assert set(layout_en["characters"]) == set(CARACTERES_EN)
    for ch_excl in ("ç", "ã", "õ", "ª", "º", "ñ", "¿", "¡", "Я", "ё"):
        assert ch_excl not in layout_en["characters"]
    for sym in ("&", "#", "*", "@"):
        assert sym in layout_en["characters"]

    # 2. Espanhol (ES): inclui ñ, Ñ, ¿, ¡ e vogais acentuadas espanholas
    layout_es = gerar_folha(
        pdf_path=tmp_path / "es.pdf",
        layout_path=tmp_path / "es.json",
        variacoes=2,
        tipo="es",
    )
    assert (tmp_path / "es.pdf").read_bytes().startswith(b"%PDF")
    assert layout_es["tipo"] == "es"
    assert set(layout_es["characters"]) == set(CARACTERES_ES)
    for ch_es in "ñÑ¿¡áéíóúüÁÉÍÓÚÜªº&#*@":
        assert ch_es in layout_es["characters"]
    for ch_excl in ("ç", "ã", "õ", "А", "я"):
        assert ch_excl not in layout_es["characters"]

    # 3. Russo (RU): alfabeto cirilico completo (А-Я, а-я, Ё, ё), digitos e pontuacao
    layout_ru = gerar_folha(
        pdf_path=tmp_path / "ru.pdf",
        layout_path=tmp_path / "ru.json",
        variacoes=2,
        tipo="ru",
    )
    assert (tmp_path / "ru.pdf").read_bytes().startswith(b"%PDF")
    assert layout_ru["tipo"] == "ru"
    assert set(layout_ru["characters"]) == set(CARACTERES_RU)
    for code in range(ord("А"), ord("Я") + 1):
        assert chr(code) in layout_ru["characters"]
    for code in range(ord("а"), ord("я") + 1):
        assert chr(code) in layout_ru["characters"]
    assert "Ё" in layout_ru["characters"]
    assert "ё" in layout_ru["characters"]
    for sym in ("&", "#", "*", "@"):
        assert sym in layout_ru["characters"]
    assert "a" not in layout_ru["characters"]
    pares_ru = [(c["char"], c["variation"]) for c in layout_ru["cells"]]
    assert len(pares_ru) == len(set(pares_ru))
    # 92 chars * 2 = 184 celulas -> 2 paginas (76 na pag 2 > metade de 108)
    assert layout_ru["num_pages"] == 2
    assert len([c for c in layout_ru["cells"] if c["page"] == 1]) > cells_texto // 2

    # Smoke check para 'pt', 'math' e 'all'
    for tipo_extra in ("pt", "math", "all"):
        res_extra = gerar_folha(
            pdf_path=tmp_path / f"{tipo_extra}.pdf",
            layout_path=tmp_path / f"{tipo_extra}.json",
            variacoes=1,
            tipo=tipo_extra,
        )
        assert (tmp_path / f"{tipo_extra}.pdf").read_bytes().startswith(b"%PDF")
        assert res_extra["tipo"] == tipo_extra
    assert set(CARACTERES_ALL) >= (
        set(CARACTERES_PTBR)
        | set(CARACTERES_EN)
        | set(CARACTERES_ES)
        | set(CARACTERES_RU)
        | set(CARACTERES_MATEMATICA)
    )

    # 4. Extracao sintetica para caracteres ES e RU
    for sub_nome, chars_sub, tipo_sub in (
        ("es_sub", "ñÑ¿¡üÜáéíóú", "es"),
        ("ru_sub", "АЯаяЁёЖЩ", "ru"),
    ):
        layout_sub_path = tmp_path / f"{sub_nome}.json"
        layout_sub = gerar_folha(
            pdf_path=tmp_path / f"{sub_nome}.pdf",
            layout_path=layout_sub_path,
            variacoes=2,
            caracteres=chars_sub,
            tipo=tipo_sub,
        )
        imgs_sub = _criar_imagens_sinteticas_layout(layout_sub)
        img_sub_path = tmp_path / f"{sub_nome}_pag0.png"
        ok_s, buf_s = cv2.imencode(".png", imgs_sub[0])
        assert ok_s
        buf_s.tofile(str(img_sub_path))

        meta_sub = extrair_glifos(
            imagens=[img_sub_path],
            layout_path=layout_sub_path,
            saida_dir=tmp_path / f"glifos_{sub_nome}",
        )
        for ch in chars_sub:
            assert ch in meta_sub["glifos"]
            assert len(meta_sub["glifos"][ch]) == 2


def test_lote3_latex_edge_cases_vec_left_right_e_arg_vazio() -> None:
    rgb = (0, 0, 0)

    # \vec{v_0}: subscrito '0' nao herda segunda seta de vetor
    toks_vec = tokenizar_latex_paragrafo([(c, rgb) for c in r"\vec{v_0}"], bloco=True)
    r_vec = [t for t in toks_vec if isinstance(t, RenderToken)]
    assert len(r_vec) == 2
    assert r_vec[0].char == "v" and r_vec[0].vetor is True
    assert r_vec[1].char == "0" and r_vec[1].modo == "sub" and r_vec[1].vetor is False

    # \left\langle x \right\rangle e \left\Vert x \right\Vert em modo inline
    toks_ang = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"$\left\langle x \right\rangle$"], bloco=False
    )
    txt_ang = "".join(t.char for t in toks_ang if isinstance(t, RenderToken))
    assert txt_ang == "< x >"
    assert "langle" not in txt_ang and "rangle" not in txt_ang

    toks_vert = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"$\left\Vert x \right\Vert$"], bloco=False
    )
    txt_vert = "".join(t.char for t in toks_vert if isinstance(t, RenderToken))
    assert txt_vert == "| x |"
    assert "Vert" not in txt_vert

    # \text{}, \vec{} e \mathbb{} em prosa (in_math=False) nao emitem '{}' literal
    for cmd_vazio in (r"\text{}", r"\vec{}", r"\mathbb{}"):
        toks_v = tokenizar_latex_paragrafo(
            [(c, rgb) for c in f"a {cmd_vazio} b"], bloco=False
        )
        txt_v = "".join(t.char for t in toks_v if isinstance(t, RenderToken))
        assert "{" not in txt_v and "}" not in txt_v
        assert txt_v == "a  b"


def test_guias_secundarias_folha_guia_removidas_no_extractor(tmp_path: Path) -> None:
    import pypdfium2

    from handwrite.extractor import (
        INNER_MARGIN_RATIO,
        detectar_fiduciais,
        normalizar_iluminacao,
        retificar_pagina,
    )

    pdf_path = tmp_path / "saida" / "folha_guias.pdf"
    layout_path = tmp_path / "saida" / "layout_guias.json"
    layout = gerar_folha(
        pdf_path=pdf_path,
        layout_path=layout_path,
        variacoes=2,
        caracteres="Ab∫∑",
        tipo="texto",
    )

    doc = pypdfium2.PdfDocument(str(pdf_path))
    try:
        page = doc[0]
        try:
            bitmap = page.render(scale=300 / 72.0, rev_byteorder=True)
            try:
                pil_img = bitmap.to_pil()
                try:
                    rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
                finally:
                    pil_img.close()
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        doc.close()

    img_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    fid_src = detectar_fiduciais(img_bgr)
    warped = retificar_pagina(img_bgr, fid_src, layout)
    norm_warped = normalizar_iluminacao(warped)

    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)
    fid = layout["fiducials_mm"]
    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    def _cell_rect(cell: dict) -> tuple[float, float, float, float]:
        x0 = tl_px_x + float(cell["x"]) * span_x
        y0 = tl_px_y + float(cell["y"]) * span_y
        cw = float(cell["w"]) * span_x
        ch = float(cell["h"]) * span_y
        return x0, y0, cw, ch

    # Confirma presenca das guias ciano palido nas celulas vazias rasterizadas do PDF
    for empty_char, expected_ratios in (
        ("b", (0.24, 0.42, 0.72, 0.92)),
        ("∑", (0.12, 0.50, 0.88)),
    ):
        empty_cells = [c for c in layout["cells"] if c["char"] == empty_char]
        assert len(empty_cells) == 2
        for cell in empty_cells:
            x0, y0, cw, ch = _cell_rect(cell)
            margin_x = max(4, int(round(cw * INNER_MARGIN_RATIO)))
            margin_y = max(4, int(round(ch * INNER_MARGIN_RATIO)))
            ix0 = max(0, int(round(x0)) + margin_x)
            iy0 = max(0, int(round(y0)) + margin_y)
            ix1 = min(can_w, int(round(x0 + cw)) - margin_x)
            iy1 = min(can_h, int(round(y0 + ch)) - margin_y)

            roi_raw = warped[iy0:iy1, ix0:ix1]
            b_ch = roi_raw[:, :, 0].astype(np.float32)
            r_ch = roi_raw[:, :, 2].astype(np.float32)
            for ratio in expected_ratios:
                y_line = int(round(y0 + ratio * ch)) - iy0
                band = slice(max(0, y_line - 2), min(roi_raw.shape[0], y_line + 3))
                # Deve haver pixels ciano (B > R) ao longo da linha guia rasterizada
                assert int(np.count_nonzero((b_ch[band, :] - r_ch[band, :]) > 12.0)) > 10

            roi_norm = norm_warped[iy0:iy1, ix0:ix1]
            y_base_roi = y0 + float(cell["baseline_rel"]) * ch - iy0
            assert _extrair_tinta_celula(roi_norm, y_base_roi) is None

    # Simula tracos escuros cruzando todas as guias em 'A' (base) e '∫' (centro)
    drawn = warped.copy()
    expected_strokes: dict[tuple[str, int], tuple[int, int, float, float]] = {}
    for cell in layout["cells"]:
        ch_char = cell["char"]
        if ch_char not in ("A", "∫"):
            continue
        x0, y0, cw, ch = _cell_rect(cell)
        cx = int(round(x0 + cw * 0.50))
        if ch_char == "A":
            y_top = int(round(y0 + 0.20 * ch))
            y_bot = int(round(y0 + 0.94 * ch))
        else:
            y_top = int(round(y0 + 0.10 * ch))
            y_bot = int(round(y0 + 0.90 * ch))
        cv2.line(drawn, (cx, y_top), (cx, y_bot), (22, 22, 28), thickness=5)
        y_base = y0 + float(cell["baseline_rel"]) * ch
        expected_strokes[(ch_char, int(cell["variation"]))] = (
            y_top,
            y_bot,
            y_base,
            cw,
        )

    foto_path = tmp_path / "folha_guias_preenchida.png"
    ok, buf = cv2.imencode(".png", drawn)
    assert ok
    buf.tofile(str(foto_path))

    glifos_dir = tmp_path / "glifos_guias"
    meta = extrair_glifos(
        imagens=[foto_path],
        layout_path=layout_path,
        saida_dir=glifos_dir,
    )

    # Guias secundarias e principais nao geram ruido/fantasmas em celulas vazias
    assert "b" not in meta["glifos"]
    assert "∑" not in meta["glifos"]

    for ch_char, expected_align in (("A", "base"), ("∫", "centro")):
        assert ch_char in meta["glifos"]
        variacoes = meta["glifos"][ch_char]
        assert len(variacoes) == 2
        for item in variacoes:
            assert item["alinhamento"] == expected_align
            y_top, y_bot, y_base, cw = expected_strokes[(ch_char, int(item["variacao"]))]
            expected_bo = (y_base - (y_top - 4))
            assert abs(float(item["baseline_offset"]) - expected_bo) <= 8.0
            assert float(item["largura"]) < cw * 0.65

            png_file = glifos_dir / item["arquivo"]
            with Image.open(png_file) as im:
                alpha = np.asarray(im.getchannel("A"))
            # Traco vertical continuo sem lacunas horizontais onde cruzou as guias
            row_max = alpha.max(axis=1)
            ys_ink = np.nonzero(row_max > 0)[0]
            assert ys_ink.size > (y_bot - y_top - 10)
            y_start, y_end = int(ys_ink.min()), int(ys_ink.max())
            assert int(row_max[y_start : y_end + 1].min()) > 120
