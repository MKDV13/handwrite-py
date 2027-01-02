"""Testes dedicados do Lote 3C (Fase 3): Instrumentos (A4-02), Papeis/Dobras (A4-03) e Foto na Mesa (A4-06)."""

from __future__ import annotations

import json
import random
import sys
import warnings
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import paper as paper_mod  # noqa: E402
from handwrite.instruments import (  # noqa: E402
    VALID_PEN_INSTRUMENTS,
    aplicar_instrumento_tinta,
    normalizar_pen_instrument,
)
from handwrite.paper import (  # noqa: E402
    PAGE_H_PX,
    PAGE_W_PX,
    limpar_caches_papel,
    mm_to_pt,
)
from handwrite.paper_styles import (  # noqa: E402
    VALID_FOLD_MODES,
    VALID_PAPER_STYLES,
    aplicar_dobras_papel,
    gerar_papel_procedural,
    normalizar_fold_mode,
    normalizar_paper_style,
)
from handwrite.renderer import (  # noqa: E402
    PREVIEW_CONTINUOUS_DPI,
    renderizar_paginas,
    renderizar_texto,
)
from handwrite.renderer_items import _calcular_stroke_width_perfil  # noqa: E402
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes  # noqa: E402
from handwrite.scanner import (  # noqa: E402
    VALID_FINISH_MODES,
    _finalizar_pagina_foto_mesa,
    _gerar_fundo_mesa_procedural,
    resolver_finish_mode,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_sample_pdf(path: Path, num_pages: int = 1) -> Path:
    c = Canvas(str(path), pagesize=(mm_to_pt(210.0), mm_to_pt(297.0)))
    for idx in range(num_pages):
        c.setFillColorRGB(0.98, 0.98, 0.97)
        c.rect(0, 0, mm_to_pt(210.0), mm_to_pt(297.0), stroke=0, fill=1)
        c.setFillColorRGB(0.08, 0.08, 0.08)
        c.setFont("Helvetica", 14)
        c.drawString(48, mm_to_pt(270.0), f"Lote 3C Page {idx + 1}")
        c.showPage()
    c.save()
    return path


def _make_stroke_rgba(
    w: int = 240,
    h: int = 160,
    rgb: tuple[int, int, int] = (20, 20, 20),
    thickness: int = 6,
) -> np.ndarray:
    alpha = np.zeros((h, w), dtype=np.uint8)
    cv2.line(alpha, (40, 120), (200, 40), 255, thickness, lineType=cv2.LINE_AA)
    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = rgb[0]
    out[:, :, 1] = rgb[1]
    out[:, :, 2] = rgb[2]
    out[:, :, 3] = alpha
    return out


# ---------------------------------------------------------------------------
# A4-02: Instrumentos de escrita
# ---------------------------------------------------------------------------


def test_a4_02_normalizar_pen_instrument() -> None:
    assert VALID_PEN_INSTRUMENTS == ("ballpoint", "pencil", "fountain", "gel", "marker")
    for inst in VALID_PEN_INSTRUMENTS:
        assert normalizar_pen_instrument(inst) == inst
        assert normalizar_pen_instrument(f"  {inst.upper()}  ") == inst
    assert normalizar_pen_instrument(None) == "ballpoint"
    assert normalizar_pen_instrument("") == "ballpoint"
    assert normalizar_pen_instrument("invalido") == "ballpoint"
    assert normalizar_pen_instrument(123) == "ballpoint"


def test_a4_02_aplicar_instrumento_vazio_e_propriedades_fisicas() -> None:
    # Camada vazia retorna intacta (O(1)) em todos os 5 instrumentos
    empty = np.zeros((180, 220, 4), dtype=np.uint8)
    for inst in VALID_PEN_INSTRUMENTS:
        res_empty = aplicar_instrumento_tinta(empty, inst, random.Random(42), dpi=300)
        assert res_empty.shape == empty.shape
        assert res_empty.dtype == np.uint8
        assert int(res_empty[:, :, 3].max()) == 0

    stroke_black = _make_stroke_rgba(rgb=(0, 0, 0), thickness=8)
    outputs: dict[str, np.ndarray] = {}
    for inst in VALID_PEN_INSTRUMENTS:
        out_a = aplicar_instrumento_tinta(stroke_black, inst, random.Random(101), dpi=300)
        out_b = aplicar_instrumento_tinta(stroke_black, inst, random.Random(101), dpi=300)
        # Determinismo bit-a-bit por seed
        assert np.array_equal(out_a, out_b)
        outputs[inst] = out_a

    # Todos os instrumentos produzem resultados distintos entre si
    for i, a_name in enumerate(VALID_PEN_INSTRUMENTS):
        for b_name in VALID_PEN_INSTRUMENTS[i + 1 :]:
            assert not np.array_equal(outputs[a_name], outputs[b_name]), (
                f"{a_name} e {b_name} nao devem ser identicos"
            )

    # Pencil: eleva piso escuro (nunca preto chapado 0), preserva alpha==0 e tem mais grao que gel
    pencil = outputs["pencil"]
    gel = outputs["gel"]
    nz_p = pencil[:, :, 3] > 0
    orig_nz = stroke_black[:, :, 3] > 0
    assert np.array_equal(nz_p, orig_nz)  # pencil nao expande fora do traco original
    assert int(pencil[nz_p, :3].min()) >= 55
    assert float(pencil[nz_p, :3].mean()) > float(gel[gel[:, :, 3] > 0, :3].mean()) + 35.0
    assert float(np.std(pencil[nz_p, 3])) > float(np.std(gel[orig_nz, 3]))

    # Pencil preserva tinta branca intacta
    stroke_white = _make_stroke_rgba(rgb=(252, 252, 252), thickness=6)
    pencil_w = aplicar_instrumento_tinta(stroke_white, "pencil", random.Random(7), dpi=300)
    nz_w = stroke_white[:, :, 3] > 180
    assert float(pencil_w[nz_w, :3].mean()) >= 250.0

    # Marker: expande area de cobertura mais que ballpoint e gel, preservando cor sem halo preto
    ballpoint = outputs["ballpoint"]
    marker = outputs["marker"]
    cov_bp = int(np.count_nonzero(ballpoint[:, :, 3] > 0))
    cov_gel = int(np.count_nonzero(gel[:, :, 3] > 0))
    cov_mk = int(np.count_nonzero(marker[:, :, 3] > 0))
    assert cov_gel > cov_bp
    assert cov_mk > cov_gel * 1.15
    assert cov_mk > cov_bp * 1.35

    stroke_blue = _make_stroke_rgba(rgb=(29, 78, 216), thickness=6)
    marker_blue = aplicar_instrumento_tinta(stroke_blue, "marker", random.Random(55), dpi=300)
    exp_ring = (marker_blue[:, :, 3] > 0) & (stroke_blue[:, :, 3] == 0)
    assert np.any(exp_ring)
    assert float(marker_blue[exp_ring, 2].mean()) > 170.0  # canal B azul preservado
    assert float(marker_blue[exp_ring, 0].mean()) < 60.0  # sem halo branco/cinza
    assert int(marker_blue[0, 0, 3]) == 0  # fundo distante continua alpha==0

    # Gel: densidade de opacidade maior nos pixels de borda/meio-tom que ballpoint
    mid_mask = (stroke_black[:, :, 3] >= 60) & (stroke_black[:, :, 3] <= 190)
    assert float(gel[mid_mask, 3].mean()) > float(ballpoint[mid_mask, 3].mean()) + 30.0

    # Fountain: assimetria direcional (traco \ perpendicular a pena 40° expande mais que /)
    up_right = np.zeros((160, 160, 4), dtype=np.uint8)
    ur_a = np.zeros((160, 160), dtype=np.uint8)
    cv2.line(ur_a, (35, 125), (125, 35), 255, 2, lineType=cv2.LINE_AA)
    up_right[:, :, :3] = 30
    up_right[:, :, 3] = ur_a
    down_right = np.zeros((160, 160, 4), dtype=np.uint8)
    dr_a = np.zeros((160, 160), dtype=np.uint8)
    cv2.line(dr_a, (35, 35), (125, 125), 255, 2, lineType=cv2.LINE_AA)
    down_right[:, :, :3] = 30
    down_right[:, :, 3] = dr_a

    f_ur = aplicar_instrumento_tinta(up_right, "fountain", random.Random(9), dpi=300)
    f_dr = aplicar_instrumento_tinta(down_right, "fountain", random.Random(9), dpi=300)
    area_ur = int(np.count_nonzero(f_ur[:, :, 3] > 30))
    area_dr = int(np.count_nonzero(f_dr[:, :, 3] > 30))
    assert area_dr > area_ur * 1.25

    # Fountain: pooling escurece bordas em relacao ao centro de traco espesso
    thick_bar = np.zeros((120, 200, 4), dtype=np.uint8)
    thick_bar[40:80, 30:170, :3] = 100
    thick_bar[40:80, 30:170, 3] = 255
    f_bar = aplicar_instrumento_tinta(thick_bar, "fountain", random.Random(3), dpi=300)
    ys_edge = np.flatnonzero(f_bar[:, 100, 3] > 36)
    y_top = int(ys_edge[0])
    center_lum = float(f_bar[56:64, 90:110, :3].mean())
    edge_lum = float(f_bar[y_top : y_top + 2, 90:110, :3].mean())
    assert edge_lum < center_lum - 10.0


def test_a4_02_renderizar_paginas_instrumentos_e_modo_regioes(tmp_path: Path) -> None:
    texto = (
        "[hl]Destaque[/hl] com [u]sublinhado[/u] e [s]rasura[/s].\n"
        r"Formula: $\frac{a+b}{c} + \sqrt{x}$"
    )
    renders: dict[str, np.ndarray] = {}
    for inst in VALID_PEN_INSTRUMENTS:
        p1, _ = renderizar_paginas(
            texto=texto,
            glifos_dir=DEMO_DIR,
            pauta=True,
            modo_escaneado=False,
            seed=321,
            render_dpi=135,
            pen_instrument=inst,
        )
        p2, _ = renderizar_paginas(
            texto=texto,
            glifos_dir=DEMO_DIR,
            pauta=True,
            modo_escaneado=False,
            seed=321,
            render_dpi=135,
            pen_instrument=inst,
        )
        try:
            a1 = np.asarray(p1[0], dtype=np.uint8)
            assert np.array_equal(a1, np.asarray(p2[0], dtype=np.uint8))
            renders[inst] = a1
        finally:
            for pg in p1 + p2:
                pg.close()

    for i, a_name in enumerate(VALID_PEN_INSTRUMENTS):
        for b_name in VALID_PEN_INSTRUMENTS[i + 1 :]:
            assert not np.array_equal(renders[a_name], renders[b_name])

    # Verifica preservacao de tinta clara/branca com source_over no caminho de instrumento
    p_white_fnt, _ = renderizar_paginas(
        texto="[cor=#FAFAFA]Teste[/cor]",
        glifos_dir=DEMO_DIR,
        pauta=False,
        paper_style="kraft_vintage",
        modo_escaneado=False,
        seed=77,
        render_dpi=135,
        pen_instrument="fountain",
    )
    try:
        arr_wf = np.asarray(p_white_fnt[0], dtype=np.uint8)
        assert int(arr_wf[:, :, :3].max()) >= 245
    finally:
        for pg in p_white_fnt:
            pg.close()

    # Modo Regioes: instrumento global + override por regiao + balao HQ branco intacto
    pdf_path = _make_sample_pdf(tmp_path / "regions_inst.pdf")
    regioes = [
        {
            "id": "r_pencil",
            "label": "Grafite",
            "page": 0,
            "x": 0.08,
            "y": 0.14,
            "w": 0.80,
            "h": 0.16,
            "text": "Texto em grafite",
            "cor_hex": "#101010",
            "pen_instrument": "pencil",
        },
        {
            "id": "r_marker",
            "label": "Marcador",
            "page": 0,
            "x": 0.08,
            "y": 0.36,
            "w": 0.80,
            "h": 0.16,
            "text": "Texto em marcador",
            "cor_hex": "#101010",
            "pen_instrument": "marker",
        },
        {
            "id": "r_balloon",
            "label": "Balao",
            "page": 0,
            "x": 0.15,
            "y": 0.58,
            "w": 0.65,
            "h": 0.24,
            "text": "Oi!",
            "cor_hex": "#101010",
            "bg_fill": "white",
            "bg_shape": "ellipse",
            "pen_instrument": "pencil",
        },
    ]
    res_inst = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=DEMO_DIR,
        dpi=150,
        seed=55,
        pen_instrument="ballpoint",
    )
    res_bp = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[{**r, "pen_instrument": "ballpoint"} for r in regioes],
        dir_glifos=DEMO_DIR,
        dpi=150,
        seed=55,
        pen_instrument="ballpoint",
    )
    try:
        arr_inst = np.asarray(res_inst["pages"][0], dtype=np.uint8)
        arr_bp = np.asarray(res_bp["pages"][0], dtype=np.uint8)
        assert not np.array_equal(arr_inst, arr_bp)
        # Balao branco permanece branco puro no preenchimento solido (nao granulado)
        bx0, by0, bx1, by1 = res_inst["regions_meta"][2]["bbox_px"]
        balloon_roi = arr_inst[by0:by1, bx0:bx1]
        pure_white = np.all(balloon_roi == 255, axis=2)
        assert int(np.count_nonzero(pure_white)) > 1500
    finally:
        for pg in res_inst["pages"] + res_bp["pages"]:
            pg.close()


# ---------------------------------------------------------------------------
# A4-03: Papeis procedurais e dobras fisicas
# ---------------------------------------------------------------------------


def test_a4_03_normalizers_e_papeis_procedurais_300_e_135() -> None:
    assert VALID_PAPER_STYLES == (
        "ruled",
        "blank",
        "grid_5mm",
        "dot_grid_5mm",
        "millimeter",
        "binder_holes",
        "parchment_aged",
        "kraft_vintage",
    )
    assert VALID_FOLD_MODES == ("none", "single_fold", "trifold")
    assert normalizar_paper_style(None, pauta=True) == "ruled"
    assert normalizar_paper_style(None, pauta=False) == "blank"
    assert normalizar_paper_style("GRID_5MM", pauta=False) == "grid_5mm"
    assert normalizar_paper_style("desconhecido", pauta=False) == "blank"
    assert normalizar_fold_mode(None) == "none"
    assert normalizar_fold_mode("TRIFOLD") == "trifold"
    assert normalizar_fold_mode("desconhecido") == "none"

    proc_styles = (
        "grid_5mm",
        "dot_grid_5mm",
        "millimeter",
        "binder_holes",
        "parchment_aged",
        "kraft_vintage",
    )
    blank_ref = gerar_papel_procedural("blank", 1116, 1579, dpi=135)

    for dpi, w, h in ((135, 1116, 1579), (300, PAGE_W_PX, PAGE_H_PX)):
        for style in proc_styles:
            a1 = gerar_papel_procedural(style, w, h, dpi=dpi, seed=42, page_index=0)
            a2 = gerar_papel_procedural(style, w, h, dpi=dpi, seed=42, page_index=0)
            assert a1.shape == (h, w, 3)
            assert a1.dtype == np.uint8
            assert np.isfinite(a1).all()
            assert np.array_equal(a1, a2)

            if style == "kraft_vintage":
                mean_rgb = a1.mean(axis=(0, 1))
                assert mean_rgb[0] > mean_rgb[1] > mean_rgb[2]  # tom pardo quente
                assert float(mean_rgb.mean()) < float(blank_ref.mean()) - 40.0
                b1 = gerar_papel_procedural(style, w, h, dpi=dpi, seed=42, page_index=1)
                assert not np.array_equal(a1, b1)

            elif style == "parchment_aged":
                center = a1[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3]
                border = np.concatenate(
                    [
                        a1[: max(12, h // 18), :, :].reshape(-1, 3),
                        a1[-max(12, h // 18) :, :, :].reshape(-1, 3),
                        a1[:, : max(12, w // 18), :].reshape(-1, 3),
                        a1[:, -max(12, w // 18) :, :].reshape(-1, 3),
                    ],
                    axis=0,
                )
                assert float(border.mean()) < float(center.mean()) - 10.0
                b1 = gerar_papel_procedural(style, w, h, dpi=dpi, seed=42, page_index=1)
                assert not np.array_equal(a1, b1)

            elif style == "grid_5mm":
                gray = a1.mean(axis=2)
                # Escolhe coluna central livre de linha vertical para medir passo horizontal.
                sample_x = w // 2
                for dx_off in range(0, 40):
                    cand = w // 2 + dx_off
                    if float(np.median(gray[h // 4 : 3 * h // 4, cand])) > 245.0:
                        sample_x = cand
                        break
                col_lines = np.where(gray[h // 4 : 3 * h // 4, sample_x] < 235.0)[0]
                assert len(col_lines) >= 15
                diffs = np.diff(col_lines)
                major_diffs = diffs[diffs > 4]
                assert len(major_diffs) >= 10
                expected_step = 5.0 * float(dpi) / 25.4
                assert abs(float(np.median(major_diffs)) - expected_step) <= 1.5

            elif style == "dot_grid_5mm":
                gray = a1.mean(axis=2)
                dark_frac = float(np.count_nonzero(gray < 210.0)) / float(gray.size)
                assert 0.0002 < dark_frac < 0.02

            elif style == "millimeter":
                gray = a1[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].mean(axis=2)
                # Tres niveis distintos (fundo + 1mm + 5mm + 10mm)
                assert int(np.count_nonzero(gray < 192.0)) > 100
                assert int(np.count_nonzero((gray >= 195.0) & (gray < 220.0))) > 100
                assert int(np.count_nonzero((gray >= 220.0) & (gray < 240.0))) > 100

            elif style == "binder_holes":
                # Borda esquerda possui perfuracoes mais escuras que a area central limpa
                hole_cx = min(
                    int(round(11.5 * float(dpi) / 25.4)),
                    max(6, int(round((25.0 * float(dpi) / 25.4) * 0.44))),
                )
                hole_cy = int(round(h * 0.38))
                patch_hole = a1[
                    max(0, hole_cy - 30) : min(h, hole_cy + 30),
                    max(0, hole_cx - 30) : min(w, hole_cx + 30),
                ]
                assert int(patch_hole.min()) < 185
                text_area_margin = int(round(25.0 * float(dpi) / 25.4)) + 40
                clean_patch = a1[h // 2 - 40 : h // 2 + 40, text_area_margin : text_area_margin + 80]
                assert float(clean_patch.mean()) > 240.0


def test_a4_03_dobras_papel_e_integracao_render(tmp_path: Path) -> None:
    w, h = 1116, 1579
    base = np.full((h, w, 3), 245, dtype=np.uint8)
    # Traco vertical escuro cruzando os vincos para validar deslocamento em papel + tinta
    base[:, w // 2 - 4 : w // 2 + 4] = 25

    none_out = aplicar_dobras_papel(base, "none", random.Random(1), dpi=135)
    assert np.array_equal(none_out, base)

    sf1 = aplicar_dobras_papel(base, "single_fold", random.Random(12), dpi=135)
    sf2 = aplicar_dobras_papel(base, "single_fold", random.Random(12), dpi=135)
    assert np.array_equal(sf1, sf2)
    diff_sf = np.abs(sf1.astype(np.float32) - base.astype(np.float32)).mean(axis=(1, 2))
    mid_band = float(diff_sf[int(h * 0.45) : int(h * 0.55)].max())
    top_band = float(diff_sf[int(h * 0.10) : int(h * 0.20)].mean())
    assert mid_band > 15.0
    assert mid_band > top_band * 3.0

    tf1 = aplicar_dobras_papel(base, "trifold", random.Random(12), dpi=135)
    tf2 = aplicar_dobras_papel(base, "trifold", random.Random(12), dpi=135)
    assert np.array_equal(tf1, tf2)
    diff_tf = np.abs(tf1.astype(np.float32) - base.astype(np.float32)).mean(axis=(1, 2))
    peak_1 = float(diff_tf[int(h * 0.28) : int(h * 0.38)].max())
    peak_2 = float(diff_tf[int(h * 0.61) : int(h * 0.71)].max())
    assert peak_1 > 15.0
    assert peak_2 > 15.0

    # Integracao: cache LRU de papel procedural, scanner preservando papel e precedencia de fundo_personalizado
    limpar_caches_papel()
    p_grid, _ = renderizar_paginas(
        texto="Teste de malha quadriculada",
        glifos_dir=DEMO_DIR,
        paper_style="grid_5mm",
        modo_escaneado=True,
        fold_mode="single_fold",
        seed=90,
        render_dpi=135,
    )
    p_ruled, _ = renderizar_paginas(
        texto="Teste de malha quadriculada",
        glifos_dir=DEMO_DIR,
        paper_style="ruled",
        modo_escaneado=True,
        fold_mode="none",
        seed=90,
        render_dpi=135,
    )
    try:
        assert not np.array_equal(np.asarray(p_grid[0]), np.asarray(p_ruled[0]))
    finally:
        for pg in p_grid + p_ruled:
            pg.close()

    # Precedencia de fundo_personalizado sobre paper_style
    custom_bg = tmp_path / "bg_verde.png"
    Image.new("RGB", (600, 840), (210, 240, 215)).save(custom_bg, format="PNG")
    p_cust, _ = renderizar_paginas(
        texto="Fundo custom",
        glifos_dir=DEMO_DIR,
        paper_style="kraft_vintage",
        fundo_personalizado=custom_bg,
        modo_escaneado=False,
        seed=15,
        render_dpi=135,
    )
    try:
        arr_c = np.asarray(p_cust[0], dtype=np.uint8)
        # Canal G maior que R (papel verde custom venceu kraft pardo)
        assert float(arr_c[400:450, 400:450, 1].mean()) > float(
            arr_c[400:450, 400:450, 0].mean()
        )
    finally:
        for pg in p_cust:
            pg.close()

    # Verifica cache LRU populado para estilo geometrico no modo normal
    limpar_caches_papel()
    p_dot, _ = renderizar_paginas(
        texto="Cache check",
        glifos_dir=DEMO_DIR,
        paper_style="dot_grid_5mm",
        modo_escaneado=False,
        seed=15,
        render_dpi=135,
    )
    try:
        assert len(paper_mod._A4_PAGE_CACHE._entries) >= 1
    finally:
        for pg in p_dot:
            pg.close()


# ---------------------------------------------------------------------------
# A4-06: Foto de Celular na Mesa
# ---------------------------------------------------------------------------


def test_a4_06_resolver_finish_mode_retrocompativel() -> None:
    assert VALID_FINISH_MODES == ("clean", "flat_scanner", "desk_photo")
    assert resolver_finish_mode(None, False) == "clean"
    assert resolver_finish_mode(None, True) == "flat_scanner"
    assert resolver_finish_mode("", False) == "clean"
    assert resolver_finish_mode("", True) == "flat_scanner"
    assert resolver_finish_mode("clean", True) == "clean"
    assert resolver_finish_mode("flat_scanner", False) == "flat_scanner"
    assert resolver_finish_mode("DESK_PHOTO", False) == "desk_photo"
    assert resolver_finish_mode("desk_photo", True) == "desk_photo"
    assert resolver_finish_mode("invalido", True) == "flat_scanner"
    assert resolver_finish_mode("invalido", False) == "clean"


def test_a4_06_foto_mesa_composicao_completa_e_regioes(tmp_path: Path) -> None:
    w, h = 1116, 1579
    sheet = np.full((h, w, 3), 248, dtype=np.uint8)
    d0 = _finalizar_pagina_foto_mesa(sheet, random.Random(77), dpi=PREVIEW_CONTINUOUS_DPI, page_index=0)
    d0_rep = _finalizar_pagina_foto_mesa(sheet, random.Random(77), dpi=PREVIEW_CONTINUOUS_DPI, page_index=0)
    d1 = _finalizar_pagina_foto_mesa(sheet, random.Random(77), dpi=PREVIEW_CONTINUOUS_DPI, page_index=1)
    try:
        assert d0.mode == "RGB" and d0.size == (w, h)
        a0 = np.asarray(d0, dtype=np.uint8)
        a1 = np.asarray(d1, dtype=np.uint8)
        assert np.array_equal(a0, np.asarray(d0_rep, dtype=np.uint8))
        assert not np.array_equal(a0, a1)

        # Borda de mesa visivelmente mais escura que o centro claro da folha
        center_lum = float(a0[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].mean())
        edge_lum = float(
            np.concatenate(
                [
                    a0[:25, :, :].reshape(-1, 3),
                    a0[-25:, :, :].reshape(-1, 3),
                    a0[:, :25, :].reshape(-1, 3),
                    a0[:, -25:, :].reshape(-1, 3),
                ],
                axis=0,
            ).mean()
        )
        assert center_lum > 180.0
        assert edge_lum < 110.0
        assert center_lum > edge_lum + 90.0
    finally:
        d0.close()
        d0_rep.close()
        d1.close()

    # Combo completo: parchment_aged + fountain + trifold + desk_photo
    c1, _ = renderizar_paginas(
        texto="Carta manuscrita em pergaminho envelhecido com pena tinteiro e dobra tripla.",
        glifos_dir=DEMO_DIR,
        paper_style="parchment_aged",
        pen_instrument="fountain",
        fold_mode="trifold",
        finish_mode="desk_photo",
        seed=2027,
        render_dpi=PREVIEW_CONTINUOUS_DPI,
    )
    c2, _ = renderizar_paginas(
        texto="Carta manuscrita em pergaminho envelhecido com pena tinteiro e dobra tripla.",
        glifos_dir=DEMO_DIR,
        paper_style="parchment_aged",
        pen_instrument="fountain",
        fold_mode="trifold",
        finish_mode="desk_photo",
        seed=2027,
        render_dpi=PREVIEW_CONTINUOUS_DPI,
    )
    try:
        assert c1[0].mode == "RGB"
        assert c1[0].size == (w, h)
        assert np.array_equal(np.asarray(c1[0]), np.asarray(c2[0]))
    finally:
        for pg in c1 + c2:
            pg.close()

    # Modo Regioes com finish_mode="desk_photo"
    pdf_path = _make_sample_pdf(tmp_path / "desk_regions.pdf")
    res_desk = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[
            {
                "id": "r1",
                "label": "Nota",
                "page": 0,
                "x": 0.10,
                "y": 0.20,
                "w": 0.78,
                "h": 0.20,
                "text": "Resposta na mesa",
            }
        ],
        dir_glifos=DEMO_DIR,
        dpi=135,
        seed=19,
        finish_mode="desk_photo",
    )
    try:
        pg = res_desk["pages"][0]
        assert pg.mode == "RGB"
        arr_d = np.asarray(pg, dtype=np.uint8)
        assert float(arr_d[:20, :20].mean()) < 110.0
        assert float(arr_d[pg.height // 2 - 40 : pg.height // 2 + 40, pg.width // 2 - 40 : pg.width // 2 + 40].mean()) > 170.0
    finally:
        for pg in res_desk["pages"]:
            pg.close()

    # Smoke test de renderizar_texto com todos os novos parametros
    txt_in = tmp_path / "entrada.txt"
    txt_in.write_text("Smoke test completo do Lote 3C.", encoding="utf-8")
    out_pdf = tmp_path / "saida.pdf"
    res_txt = renderizar_texto(
        texto_path=txt_in,
        glifos_dir=DEMO_DIR,
        saida_path=out_pdf,
        paper_style="grid_5mm",
        pen_instrument="gel",
        fold_mode="single_fold",
        finish_mode="desk_photo",
        seed=7,
    )
    assert res_txt["num_paginas"] == 1
    assert Path(res_txt["pdf"]).is_file()
    assert len(res_txt["pngs"]) == 1 and Path(res_txt["pngs"][0]).is_file()


def test_a4_06_foto_mesa_oclusao_contato_e_madeira_procedural() -> None:
    w, h = 1116, 1579
    dpi = PREVIEW_CONTINUOUS_DPI
    px_per_mm = float(dpi) / 25.4
    sheet = np.full((h, w, 3), 248, dtype=np.uint8)

    for style in ("dark_wood", "matte_neutral"):
        d0 = _finalizar_pagina_foto_mesa(
            sheet, random.Random(314), dpi=dpi, page_index=0, desk_style=style
        )
        d0_rep = _finalizar_pagina_foto_mesa(
            sheet, random.Random(314), dpi=dpi, page_index=0, desk_style=style
        )
        d1 = _finalizar_pagina_foto_mesa(
            sheet, random.Random(314), dpi=dpi, page_index=1, desk_style=style
        )
        try:
            assert d0.mode == "RGB" and d0.size == (w, h)
            a0 = np.asarray(d0, dtype=np.uint8)
            a1 = np.asarray(d1, dtype=np.uint8)
            assert np.array_equal(a0, np.asarray(d0_rep, dtype=np.uint8))
            assert not np.array_equal(a0, a1)

            gray = cv2.cvtColor(a0, cv2.COLOR_RGB2GRAY)
            sheet_bin = (gray > 155).astype(np.uint8)
            k_skip = max(3, int(round(2.0 * 2 + 1)) | 1)
            k_near = max(5, int(round(2.8 * px_per_mm * 2 + 1)) | 1)
            k_far = max(15, int(round(10.0 * px_per_mm * 2 + 1)) | 1)
            dil_skip = cv2.dilate(sheet_bin, np.ones((k_skip, k_skip), np.uint8))
            dil_near = cv2.dilate(sheet_bin, np.ones((k_near, k_near), np.uint8))
            dil_far = cv2.dilate(sheet_bin, np.ones((k_far, k_far), np.uint8))

            near_ring = (dil_near > 0) & (dil_skip == 0)
            outer_desk = dil_far == 0
            assert int(np.count_nonzero(near_ring)) > 1000
            assert int(np.count_nonzero(outer_desk)) > 1000

            near_lum = float(gray[near_ring].mean())
            outer_lum = float(gray[outer_desk].mean())
            assert near_lum < outer_lum - 5.0, (
                f"{style}: oclusao de contato deveria escurecer borda "
                f"(near={near_lum:.2f}, outer={outer_lum:.2f})"
            )

            if style == "dark_wood":
                outer_rgb = a0[outer_desk].astype(np.float32)
                outer_std = float(gray[outer_desk].std())
                rb_diff = float((outer_rgb[:, 0] - outer_rgb[:, 2]).mean())
                assert 1.5 < outer_std < 20.0
                assert 3.0 < rb_diff < 35.0
        finally:
            d0.close()
            d0_rep.close()
            d1.close()

    # Verifica ausencia de bandas senoidais periodicas (>= 4 ciclos na altura) no perfil vertical da madeira.
    wood = _gerar_fundo_mesa_procedural(
        900, 1200, random.Random(42), desk_style="dark_wood"
    )
    prof = wood.mean(axis=(1, 2)).astype(np.float64)
    prof -= prof.mean()
    power = np.abs(np.fft.rfft(prof)) ** 2
    ac_power = power[1:]
    periodic_power = power[4:]
    total_ac = float(ac_power.sum())
    assert total_ac > 0.0
    max_peak_ratio = float(periodic_power.max() / total_ac)
    assert max_peak_ratio < 0.35, f"pico senoidal periodico detectado: {max_peak_ratio:.3f}"


def test_runtime_warning_zero_umr_sum_stroke_width(tmp_path: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)

        # Glifos solidos 100% opacos nao devem disparar overflow em distanceTransform/median.
        solid_img = Image.new("L", (60, 80), 255)
        try:
            cache_solid = {"a": [({"largura": 60, "altura": 80, "alinhamento": "base"}, solid_img)]}
            assert _calcular_stroke_width_perfil(cache_solid) is None
        finally:
            solid_img.close()

        # Glifo com traco realista retorna espessura finita sem warnings.
        stroke_arr = np.zeros((80, 60), dtype=np.uint8)
        cv2.line(stroke_arr, (12, 12), (48, 68), 255, 8, lineType=cv2.LINE_AA)
        stroke_img = Image.fromarray(stroke_arr, mode="L")
        try:
            cache_stroke = {"a": [({"largura": 60, "altura": 80, "alinhamento": "base"}, stroke_img)]}
            sw = _calcular_stroke_width_perfil(cache_stroke)
            assert isinstance(sw, float) and np.isfinite(sw)
            assert 2.0 < sw < 20.0
        finally:
            stroke_img.close()

        # Perfil isolado em tmp_path com glifos RGBA totalmente opacos renderiza sem RuntimeWarning.
        glifos_dir = tmp_path / "perfil_opaco"
        glifos_dir.mkdir(parents=True, exist_ok=True)
        glifos_meta: dict[str, list[dict[str, object]]] = {}
        for ch in ("a", "b", "c"):
            fname = f"U+{ord(ch):04X}_0.png"
            Image.new("RGBA", (70, 90), (0, 0, 0, 255)).save(glifos_dir / fname, format="PNG")
            glifos_meta[ch] = [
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
                    "glifos": glifos_meta,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        pages, ausentes = renderizar_paginas(
            texto="abc",
            glifos_dir=glifos_dir,
            escala=0.5,
            seed=42,
            latex=False,
            ritmo_humano=False,
        )
        try:
            assert ausentes == []
            assert len(pages) == 1
        finally:
            for pg in pages:
                pg.close()
