"""Testes dedicados do Lote 3B (Fase 3): Casamento Optico (A2-06) e Optica por Pagina (A2-10)."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import paper as paper_mod  # noqa: E402
from handwrite import renderer_pdf_regions as rpr_mod  # noqa: E402
from handwrite.paper import (  # noqa: E402
    PAGE_H_PX,
    PAGE_W_PX,
    limpar_caches_papel,
    mm_to_pt,
    rasterizar_pagina_documento,
)
from handwrite.renderer import (  # noqa: E402
    iter_renderizar_paginas,
    renderizar_paginas,
)
from handwrite.renderer_pdf_regions import (  # noqa: E402
    OpticaPaginaBase,
    analisar_optica_pagina_base,
    aplicar_casamento_optico_tinta,
    renderizar_lista_pdf_regioes,
)
from handwrite.scanner import _finalizar_pagina_escaneada  # noqa: E402

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_digital_pdf(path: Path) -> Path:
    w_pt, h_pt = mm_to_pt(210.0), mm_to_pt(297.0)
    c = Canvas(str(path), pagesize=(w_pt, h_pt))
    c.setFillColorRGB(0.0, 0.0, 0.0)
    c.setFont("Helvetica", 14)
    for i in range(6):
        c.drawString(54, h_pt - 72 - i * 32, f"Questao {i + 1}: Resolva a equacao linear abaixo.")
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(1.2)
    for i in range(4):
        c.line(54, h_pt - 340 - i * 28, w_pt - 54, h_pt - 340 - i * 28)
    c.showPage()
    c.save()
    return path


def _make_scanned_soft_pdf(
    digital_pdf: Path,
    dst_pdf: Path,
    *,
    black_level: float = 40.0,
    bg_level: float = 240.0,
    blur_sigma: float = 1.5,
    noise_sigma: float = 4.0,
) -> Path:
    base_rgb, w_pt, h_pt = rasterizar_pagina_documento(digital_pdf, page_index=0, dpi=300)
    try:
        arr = np.asarray(base_rgb, dtype=np.float32) / 255.0
        soft = black_level + arr * (bg_level - black_level)
        soft = cv2.GaussianBlur(soft, (0, 0), sigmaX=blur_sigma)
        rng = np.random.default_rng(12345)
        soft += rng.normal(0.0, noise_sigma, size=soft.shape).astype(np.float32)
        soft_img = Image.fromarray(np.clip(np.rint(soft), 0, 255).astype(np.uint8), mode="RGB")
        try:
            c = Canvas(str(dst_pdf), pagesize=(w_pt, h_pt))
            c.drawImage(ImageReader(soft_img), 0, 0, width=w_pt, height=h_pt, preserveAspectRatio=False)
            c.showPage()
            c.save()
        finally:
            soft_img.close()
    finally:
        base_rgb.close()
    return dst_pdf


def _make_dark_pdf(path: Path) -> Path:
    w_pt, h_pt = 320.0, 320.0
    c = Canvas(str(path), pagesize=(w_pt, h_pt))
    c.setFillColorRGB(20 / 255.0, 20 / 255.0, 20 / 255.0)
    c.rect(0, 0, w_pt, h_pt, stroke=0, fill=1)
    c.showPage()
    c.save()
    return path


def _rasterizar_pdf_pil(path: Path, page_index: int = 0, dpi: int = 150) -> Image.Image:
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[page_index]
        try:
            bmp = page.render(scale=float(dpi) / 72.0, rev_byteorder=True)
            try:
                img = bmp.to_pil().convert("RGB")
                img.load()
                return img
            finally:
                bmp.close()
        finally:
            page.close()
    finally:
        doc.close()


def _medir_laplaciano_bordas(rgb: np.ndarray, dark_thr: float = 180.0) -> float:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    dmask = (gray < dark_thr).astype(np.uint8)
    if int(np.count_nonzero(dmask)) < 20:
        return 0.0
    emask = (cv2.dilate(dmask, np.ones((5, 5), dtype=np.uint8)) > 0) & (
        cv2.erode(dmask, np.ones((3, 3), dtype=np.uint8)) == 0
    )
    if int(np.count_nonzero(emask)) < 20:
        return 0.0
    lap1 = cv2.Laplacian(gray.astype(np.float32), cv2.CV_32F, ksize=1)
    return float(np.var(lap1[emask]))


def test_a2_06_analisar_optica_diferencia_digital_vs_escaneado_e_bordas(
    tmp_path: Path,
) -> None:
    digital_pdf = _make_digital_pdf(tmp_path / "digital.pdf")
    scanned_pdf = _make_scanned_soft_pdf(digital_pdf, tmp_path / "scanned.pdf")

    dig_img, _, _ = rasterizar_pagina_documento(digital_pdf, page_index=0, dpi=300)
    scn_img, _, _ = rasterizar_pagina_documento(scanned_pdf, page_index=0, dpi=300)
    try:
        opt_dig = analisar_optica_pagina_base(dig_img, dpi=300)
        opt_scn = analisar_optica_pagina_base(scn_img, dpi=300)
    finally:
        dig_img.close()
        scn_img.close()

    assert isinstance(opt_dig, OpticaPaginaBase)
    # Acesso por atributo e por chave dict-like
    assert opt_dig["blur_sigma"] == opt_dig.blur_sigma
    assert opt_dig.get("noise_sigma") == opt_dig.noise_sigma

    # PDF digital vetorial limpo
    assert opt_dig.blur_sigma == 0.0
    assert opt_dig.black_point == 0
    assert opt_dig.noise_sigma == 0.0
    assert opt_dig.laplacian_var > 5000.0

    # PDF escaneado suave
    assert opt_scn.blur_sigma > 0.4
    assert 20 <= opt_scn.black_point <= 65
    assert opt_scn.noise_sigma >= 1.5
    assert opt_scn.laplacian_var < opt_dig.laplacian_var * 0.25

    # Folha totalmente branca ou escura nao gera falso blur/black_point
    blank = np.full((600, 500, 3), 255, dtype=np.uint8)
    dark = np.full((600, 500, 3), 22, dtype=np.uint8)
    opt_blank = analisar_optica_pagina_base(blank, dpi=300)
    opt_dark = analisar_optica_pagina_base(dark, dpi=300)
    assert opt_blank.blur_sigma == 0.0 and opt_blank.black_point == 0 and opt_blank.noise_sigma == 0.0
    assert opt_dark.blur_sigma == 0.0 and opt_dark.black_point == 0


def test_a2_06_casamento_optico_uma_vez_por_pagina_e_qualidade_tinta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digital_pdf = _make_digital_pdf(tmp_path / "digital_reg.pdf")
    scanned_pdf = _make_scanned_soft_pdf(digital_pdf, tmp_path / "scanned_reg.pdf")

    regioes_multi = [
        {
            "id": f"r{i}",
            "label": f"Q{i + 1}",
            "page": 0,
            "x": 0.10,
            "y": 0.48 + i * 0.11,
            "w": 0.78,
            "h": 0.09,
            "text": "Resposta manuscrita de teste",
            "cor_hex": "#101010",
            "escala": 0.58,
        }
        for i in range(4)
    ]

    calls = 0
    orig_analisar = rpr_mod.analisar_optica_pagina_base

    def _counting_analisar(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig_analisar(*args, **kwargs)

    monkeypatch.setattr(rpr_mod, "analisar_optica_pagina_base", _counting_analisar)

    # Caminho B: 4 regioes na mesma pagina -> analise chamada exatamente 1 vez!
    res_scn_1 = renderizar_lista_pdf_regioes(
        documento=scanned_pdf,
        regioes=regioes_multi,
        dir_glifos=DEMO_DIR,
        dpi=300,
        seed=42,
        modo_escaneado=False,
    )
    assert calls == 1
    calls = 0

    res_scn_2 = renderizar_lista_pdf_regioes(
        documento=scanned_pdf,
        regioes=regioes_multi,
        dir_glifos=DEMO_DIR,
        dpi=300,
        seed=42,
        modo_escaneado=False,
    )
    assert calls == 1
    assert np.array_equal(
        np.asarray(res_scn_1["pages"][0]), np.asarray(res_scn_2["pages"][0])
    )

    # Compara nitidez/ponto de preto no escaneado vs digital
    res_dig = renderizar_lista_pdf_regioes(
        documento=digital_pdf,
        regioes=[regioes_multi[0]],
        dir_glifos=DEMO_DIR,
        dpi=300,
        seed=42,
        modo_escaneado=False,
    )
    # Sem casamento (simulado forcando optica neutra)
    monkeypatch.setattr(
        rpr_mod,
        "analisar_optica_pagina_base",
        lambda *args, **kwargs: OpticaPaginaBase(0.0, 0.0, 0, 0.0, 300),
    )
    res_scn_sem = renderizar_lista_pdf_regioes(
        documento=scanned_pdf,
        regioes=[regioes_multi[0]],
        dir_glifos=DEMO_DIR,
        dpi=300,
        seed=42,
        modo_escaneado=False,
    )
    monkeypatch.setattr(rpr_mod, "analisar_optica_pagina_base", orig_analisar)

    x0, y0, x1, y1 = res_scn_1["regions_meta"][0]["bbox_px"]
    scn_arr = np.asarray(res_scn_1["pages"][0], dtype=np.uint8)
    scn_sem_arr = np.asarray(res_scn_sem["pages"][0], dtype=np.uint8)
    dig_arr = np.asarray(res_dig["pages"][0], dtype=np.uint8)

    roi_scn = scn_arr[y0:y1, x0:x1]
    roi_sem = scn_sem_arr[y0:y1, x0:x1]
    roi_dig = dig_arr[y0:y1, x0:x1]

    # Ponto de preto da tinta no escaneado nao cai para preto digital estourado
    bp_matched = float(np.percentile(cv2.cvtColor(roi_scn, cv2.COLOR_RGB2GRAY), 0.5))
    bp_unmatched = float(np.percentile(cv2.cvtColor(roi_sem, cv2.COLOR_RGB2GRAY), 0.5))
    assert bp_matched > bp_unmatched + 15.0
    assert bp_matched >= 30.0

    # Nitidez (variancia Laplaciana nas bordas) reduz fortemente no escaneado, mas permanece alta no digital
    lv_matched = _medir_laplaciano_bordas(roi_scn)
    lv_unmatched = _medir_laplaciano_bordas(roi_sem)
    lv_digital = _medir_laplaciano_bordas(roi_dig)
    assert lv_matched < lv_unmatched * 0.35
    assert lv_digital > lv_matched * 3.0

    # Caminho A lossless: chama analisar_optica_pagina_base exatamente 1 vez
    calls_a = 0

    def _counting_a(*args, **kwargs):
        nonlocal calls_a
        calls_a += 1
        return orig_analisar(*args, **kwargs)

    monkeypatch.setattr(rpr_mod, "analisar_optica_pagina_base", _counting_a)
    out_lossless = tmp_path / "scanned_lossless.pdf"
    res_a = renderizar_lista_pdf_regioes(
        documento=scanned_pdf,
        regioes=regioes_multi[:2],
        dir_glifos=DEMO_DIR,
        export_quality="lossless",
        saida_pdf=out_lossless,
        retornar_paginas=False,
        seed=42,
    )
    assert calls_a == 1
    assert res_a["pdf"] == str(out_lossless)
    exp_img = _rasterizar_pdf_pil(out_lossless, dpi=150)
    assert exp_img.width > 500
    exp_img.close()

    for res in (res_scn_1, res_scn_2, res_dig, res_scn_sem):
        for pg in res["pages"]:
            pg.close()


def test_a2_06_preserva_baloes_hq_halo_branco_e_tinta_clara(tmp_path: Path) -> None:
    dark_pdf = _make_dark_pdf(tmp_path / "dark_comic.pdf")
    regioes = [
        {
            "id": "hq_halo",
            "label": "SFX",
            "page": 0,
            "x": 0.08,
            "y": 0.10,
            "w": 0.84,
            "h": 0.32,
            "text": "POW",
            "cor_hex": "#141414",
            "escala": 0.55,
            "align": "center",
            "valign": "middle",
            "bg_fill": "transparent",
            "outline_px": 6,
            "outline_color": "#FFFFFF",
        },
        {
            "id": "hq_balao",
            "label": "Fala",
            "page": 0,
            "x": 0.12,
            "y": 0.50,
            "w": 0.76,
            "h": 0.34,
            "text": "Oi!",
            "cor_hex": "#141414",
            "escala": 0.50,
            "align": "center",
            "valign": "middle",
            "bg_fill": "white",
            "bg_shape": "ellipse",
        },
    ]
    res = renderizar_lista_pdf_regioes(
        documento=dark_pdf,
        regioes=regioes,
        dir_glifos=DEMO_DIR,
        dpi=150,
        seed=7,
    )
    try:
        arr = np.asarray(res["pages"][0], dtype=np.uint8)
        white_mask = (arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)
        assert int(np.count_nonzero(white_mask[: arr.shape[0] // 2])) > 100
        assert int(np.count_nonzero(white_mask[arr.shape[0] // 2 :])) > 500
    finally:
        for pg in res["pages"]:
            pg.close()

    # Tambem testa aplicar_casamento_optico_tinta preservando tinta branca (sem escurecer/elevar)
    white_ink = Image.new("RGBA", (60, 40), (0, 0, 0, 0))
    ImageDraw.Draw(white_ink).rectangle([15, 10, 45, 30], fill=(250, 250, 250, 255))
    try:
        matched = aplicar_casamento_optico_tinta(
            white_ink,
            OpticaPaginaBase(500.0, 0.0, 50, 0.0, 300),
            random.Random(1),
            dpi=300,
        )
        try:
            assert matched.getpixel((30, 20)) == (250, 250, 250, 255)
        finally:
            matched.close()
    finally:
        white_ink.close()


def test_a2_10_scanner_iluminacao_lombada_alternada_e_zero_cunha_solida() -> None:
    w, h = PAGE_W_PX, PAGE_H_PX
    vazia = np.zeros((h, w, 4), dtype=np.uint8)

    p0 = _finalizar_pagina_escaneada(
        vazia, False, 290.0, 90.0, w, h, random.Random(42), page_index=0
    )
    p1 = _finalizar_pagina_escaneada(
        vazia, False, 290.0, 90.0, w, h, random.Random(42), page_index=1
    )
    p1_repeat = _finalizar_pagina_escaneada(
        vazia, False, 290.0, 90.0, w, h, random.Random(42), page_index=1
    )
    try:
        a0 = np.asarray(p0, dtype=np.uint8)
        a1 = np.asarray(p1, dtype=np.uint8)
        a1_rep = np.asarray(p1_repeat, dtype=np.uint8)

        # Determinismo bit-a-bit por (seed, page_index)
        assert np.array_equal(a1, a1_rep)
        # Pagina 0 vs Pagina 1 com variacao optica real
        assert not np.array_equal(a0, a1)
        assert float(np.mean(np.abs(a0.astype(np.float32) - a1.astype(np.float32)))) > 0.5

        # Sombra de lombada alternando lado:
        # compara queda de borda (interior - borda) na esquerda vs direita
        f0 = a0.astype(np.float32).mean(axis=2)
        f1 = a1.astype(np.float32).mean(axis=2)
        mid_y = slice(h // 3, 2 * h // 3)
        drop_left_0 = float(f0[mid_y, 260:420].mean() - f0[mid_y, 12:70].mean())
        drop_right_0 = float(f0[mid_y, w - 420 : w - 260].mean() - f0[mid_y, w - 70 : w - 12].mean())
        drop_left_1 = float(f1[mid_y, 260:420].mean() - f1[mid_y, 12:70].mean())
        drop_right_1 = float(f1[mid_y, w - 420 : w - 260].mean() - f1[mid_y, w - 70 : w - 12].mean())
        # Pagina 0 (par): queda maior na direita; Pagina 1 (impar): queda maior na esquerda
        assert drop_right_0 > drop_left_0
        assert drop_left_1 > drop_right_1

        # Zero cunha solida nos cantos (150x150 e subcanto extremo 24x24)
        for arr in (a0, a1):
            corner_150 = arr[:150, :150]
            corner_24 = arr[:24, :24]
            assert float(np.std(corner_150)) > 0.8
            assert float(np.std(corner_24)) > 0.6
            assert len(np.unique(corner_24.reshape(-1, 3), axis=0)) >= 4
    finally:
        p0.close()
        p1.close()
        p1_repeat.close()

    # Tambem verifica variacao e determinismo com fundo_base
    fundo = Image.new("RGB", (800, 1100), (242, 239, 232))
    ink_small = np.zeros((1100, 800, 4), dtype=np.uint8)
    try:
        fb0 = _finalizar_pagina_escaneada(
            ink_small, False, 100.0, 40.0, 800, 1100, random.Random(77), fundo_base=fundo, dpi=120, page_index=0
        )
        fb1 = _finalizar_pagina_escaneada(
            ink_small, False, 100.0, 40.0, 800, 1100, random.Random(77), fundo_base=fundo, dpi=120, page_index=1
        )
        fb1_rep = _finalizar_pagina_escaneada(
            ink_small, False, 100.0, 40.0, 800, 1100, random.Random(77), fundo_base=fundo, dpi=120, page_index=1
        )
        try:
            assert np.array_equal(np.asarray(fb1), np.asarray(fb1_rep))
            assert not np.array_equal(np.asarray(fb0), np.asarray(fb1))
        finally:
            fb0.close()
            fb1.close()
            fb1_rep.close()
    finally:
        fundo.close()


def test_a2_10_modo_normal_multipagina_sem_clones_e_cache_intacto(
    tmp_path: Path,
) -> None:
    limpar_caches_papel()
    texto_multi = "\n".join(f"Linha {i:03d} multipagina." for i in range(1, 75))

    # 1. Folha pautada no modo normal
    p_ruled_1, _ = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=DEMO_DIR,
        pauta=True,
        pauta_mm=7.0,
        modo_escaneado=False,
        seed=55,
    )
    p_ruled_2, _ = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=DEMO_DIR,
        pauta=True,
        pauta_mm=7.0,
        modo_escaneado=False,
        seed=55,
    )
    try:
        assert len(p_ruled_1) >= 2
        m0 = np.asarray(p_ruled_1[0], dtype=np.float32)[:200, :200, :3]
        m1 = np.asarray(p_ruled_1[1], dtype=np.float32)[:200, :200, :3]
        m1_rep = np.asarray(p_ruled_2[1], dtype=np.float32)[:200, :200, :3]
        diff_ruled = float(np.mean(np.abs(m0 - m1)))
        assert 0.1 < diff_ruled < 8.0
        assert np.array_equal(np.asarray(p_ruled_1[1]), np.asarray(p_ruled_2[1]))
        assert float(np.mean(np.abs(m1 - m1_rep))) == 0.0
        # Paridade com iter_renderizar_paginas e target_page_index=1
        streamed = list(
            iter_renderizar_paginas(
                texto=texto_multi,
                glifos_dir=DEMO_DIR,
                pauta=True,
                pauta_mm=7.0,
                modo_escaneado=False,
                seed=55,
            )
        )
        try:
            assert np.array_equal(np.asarray(streamed[1]), np.asarray(p_ruled_1[1]))
        finally:
            for sp in streamed:
                sp.close()
        single_p1, _ = renderizar_paginas(
            texto=texto_multi,
            glifos_dir=DEMO_DIR,
            pauta=True,
            pauta_mm=7.0,
            modo_escaneado=False,
            seed=55,
            target_page_index=1,
        )
        single_p1_rep, _ = renderizar_paginas(
            texto=texto_multi,
            glifos_dir=DEMO_DIR,
            pauta=True,
            pauta_mm=7.0,
            modo_escaneado=False,
            seed=55,
            target_page_index=1,
        )
        try:
            # Variacao optica do papel identica na margem (independente do RNG caligrafico sob demanda)
            assert np.array_equal(
                np.asarray(single_p1[0])[:200, :200, :3],
                np.asarray(p_ruled_1[1])[:200, :200, :3],
            )
            assert np.array_equal(np.asarray(single_p1[0]), np.asarray(single_p1_rep[0]))
        finally:
            for sp in single_p1 + single_p1_rep:
                sp.close()
    finally:
        for pg in p_ruled_1 + p_ruled_2:
            pg.close()

    # 2. Folha limpa no modo normal
    p_blank, _ = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=DEMO_DIR,
        pauta=False,
        modo_escaneado=False,
        seed=55,
    )
    try:
        assert len(p_blank) >= 2
        b0 = np.asarray(p_blank[0], dtype=np.float32)[:200, :200, :3]
        b1 = np.asarray(p_blank[1], dtype=np.float32)[:200, :200, :3]
        diff_blank = float(np.mean(np.abs(b0 - b1)))
        assert 0.1 < diff_blank < 8.0
    finally:
        for pg in p_blank:
            pg.close()

    # 3. Fundo personalizado no modo normal (sem mutar cache LRU)
    bg_path = tmp_path / "fundo_custom.png"
    bg_arr = np.full((1200, 900, 3), (246, 244, 238), dtype=np.uint8)
    for y_line in range(180, 1080, 48):
        cv2.line(bg_arr, (70, y_line), (830, y_line), (205, 212, 220), 2)
    Image.fromarray(bg_arr, mode="RGB").save(bg_path, format="PNG")

    p_cust_1, _ = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=DEMO_DIR,
        pauta=False,
        modo_escaneado=False,
        fundo_personalizado=bg_path,
        seed=88,
        render_dpi=150,
    )
    p_cust_2, _ = renderizar_paginas(
        texto=texto_multi,
        glifos_dir=DEMO_DIR,
        pauta=False,
        modo_escaneado=False,
        fundo_personalizado=bg_path,
        seed=88,
        render_dpi=150,
    )
    try:
        assert len(p_cust_1) >= 2
        c0 = np.asarray(p_cust_1[0], dtype=np.float32)[:140, :140, :3]
        c1 = np.asarray(p_cust_1[1], dtype=np.float32)[:140, :140, :3]
        diff_cust = float(np.mean(np.abs(c0 - c1)))
        assert 0.1 < diff_cust < 8.0
        assert np.array_equal(np.asarray(p_cust_1[1]), np.asarray(p_cust_2[1]))
    finally:
        for pg in p_cust_1 + p_cust_2:
            pg.close()

    # Confirma que os caches LRU permaneceram populados e integros
    assert len(paper_mod._A4_PAGE_CACHE._entries) >= 1
    assert len(paper_mod._CUSTOM_BG_CACHE._entries) >= 1
    with pytest.raises(KeyError):
        _ = OpticaPaginaBase(0.0, 0.0, 0, 0.0)["inexistente"]
