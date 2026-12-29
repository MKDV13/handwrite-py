"""Testes de tamanho fisico de pagina, redimensionamento e ferramentas de artbook/quadrinhos."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from _i18n_helper import _extract_i18n_dictionaries
from PIL import Image, ImageDraw
from pypdf import PdfReader
from reportlab.pdfgen import canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import (  # noqa: E402
    ajustar_imagem_para_pagina,
    anexar_arquivos_ao_pdf,
    inspecionar_documento_paginas,
    mm_to_pt,
    mm_to_px,
    montar_pdf_de_arquivos,
    normalizar_config_pagina,
    pt_to_mm,
    remover_pagina_pdf,
    reordenar_pagina_pdf,
    resolver_dimensoes_pagina_alvo,
)
from handwrite.projects import load_project, normalizar_regiao, save_project  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    renderizar_lista_pdf_regioes,
    renderizar_paginas,
    renderizar_texto,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_pdf(path: Path, sizes_mm: list[tuple[float, float]]) -> Path:
    first_size = sizes_mm[0]
    doc = canvas.Canvas(
        str(path), pagesize=(mm_to_pt(first_size[0]), mm_to_pt(first_size[1]))
    )
    for idx, (w_mm, h_mm) in enumerate(sizes_mm):
        doc.setPageSize((mm_to_pt(w_mm), mm_to_pt(h_mm)))
        doc.setFillColorRGB(0, 0, 0)
        doc.setFont("Helvetica", 12)
        doc.drawString(
            30,
            mm_to_pt(h_mm) - 40,
            f"Pagina {idx + 1} ({w_mm:g}x{h_mm:g}mm)",
        )
        doc.showPage()
    doc.save()
    return path


def _make_image(
    path: Path,
    size: tuple[int, int],
    color: tuple[int, int, int] = (255, 255, 255),
    *,
    dpi: tuple[int, int] | None = None,
) -> Path:
    im = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([10, 10, size[0] - 11, size[1] - 11], outline=(20, 20, 20), width=4)
    kwargs = {"dpi": dpi} if dpi is not None else {}
    im.save(path, **kwargs)
    return path


def test_normalizar_config_pagina_e_validacao() -> None:
    cfg_a5 = normalizar_config_pagina("a5", None, None, "portrait", "contain")
    assert cfg_a5["page_width_mm"] == 148.0
    assert cfg_a5["page_height_mm"] == 210.0

    cfg_a5_land = normalizar_config_pagina("a5", None, None, "landscape", "cover")
    assert cfg_a5_land["page_width_mm"] == 210.0
    assert cfg_a5_land["page_height_mm"] == 148.0
    assert cfg_a5_land["page_fit_mode"] == "cover"

    cfg_comic = normalizar_config_pagina("comic_us", None, None, "portrait", "stretch")
    assert cfg_comic["page_width_mm"] == 170.0
    assert cfg_comic["page_height_mm"] == 260.0

    cfg_sq = normalizar_config_pagina("square_21", None, None, "landscape", "contain")
    assert cfg_sq["page_width_mm"] == 210.0
    assert cfg_sq["page_height_mm"] == 210.0

    cfg_custom = normalizar_config_pagina("custom", 185.5, 240.0, "portrait", "contain")
    assert cfg_custom["page_width_mm"] == 185.5
    assert cfg_custom["page_height_mm"] == 240.0

    assert resolver_dimensoes_pagina_alvo("original", 210, 297, "portrait") is None
    assert resolver_dimensoes_pagina_alvo("a3", None, None, "landscape") == (420.0, 297.0)

    for bad_args in (
        ("inexistente", 210, 297, "portrait", "contain"),
        ("a4", 210, 297, "diagonal", "contain"),
        ("a4", 210, 297, "portrait", "zoom"),
        ("custom", 10, 297, "portrait", "contain"),
        ("custom", 999, 297, "portrait", "contain"),
        ("custom", float("nan"), 297, "portrait", "contain"),
    ):
        with pytest.raises(ValueError):
            normalizar_config_pagina(*bad_args)


def test_ajustar_imagem_contain_cover_stretch() -> None:
    # Imagem 4:3 com papel off-white claro na borda e quadrado vermelho central
    src = Image.new("RGB", (400, 300), (244, 241, 234))
    draw = ImageDraw.Draw(src)
    draw.rectangle([100, 50, 300, 250], fill=(200, 30, 30))

    # contain -> preserva cor de borda off-white nas barras superior/inferior
    out_contain = ajustar_imagem_para_pagina(src, 300, 400, "contain")
    assert out_contain.size == (300, 400)
    top_px = out_contain.getpixel((150, 5))
    assert all(abs(a - b) <= 3 for a, b in zip(top_px, (244, 241, 234), strict=True))

    # cover -> preenche totalmente sem bordas
    out_cover = ajustar_imagem_para_pagina(src, 300, 400, "cover")
    assert out_cover.size == (300, 400)
    mid_px = out_cover.getpixel((150, 200))
    assert mid_px[0] > 170 and mid_px[1] < 80

    # stretch -> dimensoes exatas
    out_stretch = ajustar_imagem_para_pagina(src, 300, 400, "stretch")
    assert out_stretch.size == (300, 400)

    # borda escura cai em fundo branco no contain
    dark = Image.new("RGB", (400, 200), (25, 25, 30))
    out_dark = ajustar_imagem_para_pagina(dark, 200, 400, "contain")
    assert out_dark.getpixel((100, 5)) == (255, 255, 255)


def test_dimensoes_exatas_modo_continuo_e_pauta_mm_real(tmp_path: Path) -> None:
    presets = [
        ("a5", "portrait", 148.0, 210.0),
        ("b5", "portrait", 176.0, 250.0),
        ("comic_us", "portrait", 170.0, 260.0),
        ("square_21", "portrait", 210.0, 210.0),
        ("a4", "landscape", 297.0, 210.0),
        ("custom", "portrait", 190.0, 250.0),
    ]
    for preset, orient, exp_w_mm, exp_h_mm in presets:
        out_pdf = tmp_path / f"cont_{preset}_{orient}.pdf"
        renderizar_texto(
            segmentos=[("Teste de artbook", "#141414")],
            glifos_dir=DEMO_DIR,
            saida_path=out_pdf,
            pauta=True,
            pauta_mm=7.0,
            modo_escaneado=False,
            ritmo_humano=False,
            page_size_preset=preset,
            page_width_mm=exp_w_mm if preset == "custom" else None,
            page_height_mm=exp_h_mm if preset == "custom" else None,
            page_orientation=orient,
        )
        page = PdfReader(str(out_pdf)).pages[0]
        assert abs(float(page.mediabox.width) - mm_to_pt(exp_w_mm)) < 0.5
        assert abs(float(page.mediabox.height) - mm_to_pt(exp_h_mm)) < 0.5

    # Precisao fisica da pauta_mm = 7.0 em A5 vs A4 (~82.68 px em ambos)
    pags_a4, _ = renderizar_paginas(
        texto="A",
        glifos_dir=DEMO_DIR,
        pauta=True,
        pauta_mm=7.0,
        modo_escaneado=False,
        ritmo_humano=False,
        page_size_preset="a4",
    )
    pags_a5, _ = renderizar_paginas(
        texto="A",
        glifos_dir=DEMO_DIR,
        pauta=True,
        pauta_mm=7.0,
        modo_escaneado=False,
        ritmo_humano=False,
        page_size_preset="a5",
    )
    def _line_step(img: Image.Image) -> float:
        arr = np.asarray(img.convert("RGB"), dtype=np.int16)
        col = arr[:, 160:220]
        is_line = np.all(col == np.array([203, 217, 230], dtype=np.int16), axis=2).any(axis=1)
        ys = np.where(is_line)[0]
        splits = np.where(np.diff(ys) > 3)[0] + 1
        centers = [float(g.mean()) for g in np.split(ys, splits) if len(g) > 0]
        return float(np.median(np.diff(centers)))

    step_a4 = _line_step(pags_a4[0])
    step_a5 = _line_step(pags_a5[0])
    expected_step = 7.0 * 300.0 / 25.4
    assert abs(step_a4 - expected_step) <= 1.5
    assert abs(step_a5 - expected_step) <= 1.5
    assert abs(step_a4 - step_a5) <= 1.0


def test_fundo_pdf_original_e_imagem_com_fit_mode(tmp_path: Path) -> None:
    # Fundo PDF em tamanho B5 no modo 'original' preserva tamanho fisico B5
    fundo_pdf = _make_pdf(tmp_path / "fundo_b5.pdf", [(176.0, 250.0)])
    out_orig = tmp_path / "out_fundo_orig.pdf"
    renderizar_texto(
        segmentos=[("Nota em B5", "#141414")],
        glifos_dir=DEMO_DIR,
        saida_path=out_orig,
        fundo_personalizado=fundo_pdf,
        modo_escaneado=False,
        ritmo_humano=False,
        page_size_preset="original",
    )
    page = PdfReader(str(out_orig)).pages[0]
    assert abs(float(page.mediabox.width) - mm_to_pt(176.0)) < 0.5
    assert abs(float(page.mediabox.height) - mm_to_pt(250.0)) < 0.5

    # Fundo imagem 4:3 ajustado para A4 com contain/cover/stretch gera dimensao exata A4
    fundo_img = _make_image(tmp_path / "fundo_43.png", (800, 600), (250, 248, 242))
    for fit in ("contain", "cover", "stretch"):
        out_fit = tmp_path / f"out_fit_{fit}.pdf"
        res = renderizar_texto(
            segmentos=[("Texto", "#141414")],
            glifos_dir=DEMO_DIR,
            saida_path=out_fit,
            fundo_personalizado=fundo_img,
            modo_escaneado=True,
            ritmo_humano=False,
            page_size_preset="a4",
            page_fit_mode=fit,
            seed=11,
        )
        with Image.open(res["pngs"][0]) as im_out:
            assert im_out.size == (mm_to_px(210.0), mm_to_px(297.0))
        page = PdfReader(str(out_fit)).pages[0]
        assert abs(float(page.mediabox.width) - mm_to_pt(210.0)) < 0.5
        assert abs(float(page.mediabox.height) - mm_to_pt(297.0)) < 0.5


def test_imagem_dpi_embutido_e_fallback_sem_dpi(tmp_path: Path) -> None:
    # Scan A4 a 200 DPI = 1654 x 2339 px -> deve reportar ~210 x 297 mm
    scan_200 = _make_image(tmp_path / "scan_200dpi.png", (1654, 2339), dpi=(200, 200))
    info_200 = inspecionar_documento_paginas(scan_200)
    assert abs(info_200["pages"][0]["width_mm"] - 210.0) < 0.5
    assert abs(info_200["pages"][0]["height_mm"] - 297.0) < 0.5

    # Imagem sem DPI mantem fallback 300 DPI (width_px_300 == orig_w)
    img_nodpi = _make_image(tmp_path / "sem_dpi.png", (900, 1200), dpi=None)
    info_nodpi = inspecionar_documento_paginas(img_nodpi)
    assert info_nodpi["pages"][0]["width_px_300"] == 900
    assert info_nodpi["pages"][0]["height_px_300"] == 1200


def test_normalizacao_pdf_tamanhos_mistos_e_montagem(tmp_path: Path) -> None:
    mixed_pdf = _make_pdf(
        tmp_path / "artbook_misto.pdf",
        [(210.0, 297.0), (148.0, 210.0), (297.0, 210.0)],
    )
    info = inspecionar_documento_paginas(mixed_pdf)
    assert info["has_mixed_sizes"] is True

    # Normalizar todas as paginas para Comic US (170 x 260 mm)
    out_norm = tmp_path / "artbook_norm.pdf"
    res = renderizar_lista_pdf_regioes(
        documento=mixed_pdf,
        regioes=[],
        dir_glifos=DEMO_DIR,
        dpi=120,
        saida_pdf=out_norm,
        page_size_preset="comic_us",
        page_fit_mode="contain",
    )
    assert res["page_count"] == 3
    doc = PdfReader(str(out_norm))
    assert len(doc.pages) == 3
    for pg in doc.pages:
        assert abs(float(pg.mediabox.width) - mm_to_pt(170.0)) < 0.5
        assert abs(float(pg.mediabox.height) - mm_to_pt(260.0)) < 0.5

    # Montagem, anexacao, reordenacao e remocao
    img_p1 = _make_image(tmp_path / "capa.png", (1000, 1400), dpi=(150, 150))
    pdf_p2 = _make_pdf(tmp_path / "pg2.pdf", [(210.0, 297.0)])
    mounted = montar_pdf_de_arquivos([img_p1, pdf_p2], tmp_path / "montado.pdf")
    info_m = inspecionar_documento_paginas(mounted)
    assert info_m["page_count"] == 2
    assert abs(pt_to_mm(info_m["pages"][0]["width_pt"]) - (1000 / 150 * 25.4)) < 0.5

    img_p3 = _make_image(tmp_path / "extra.png", (800, 800))
    appended = anexar_arquivos_ao_pdf(mounted, [img_p3], tmp_path / "anexado.pdf")
    assert inspecionar_documento_paginas(appended)["page_count"] == 3

    reordered = reordenar_pagina_pdf(appended, 2, 0, tmp_path / "reordenado.pdf")
    info_r = inspecionar_documento_paginas(reordered)
    assert info_r["page_count"] == 3
    assert abs(info_r["pages"][0]["width_mm"] - info_r["pages"][0]["height_mm"]) < 0.5

    deleted = remover_pagina_pdf(reordered, 0, tmp_path / "removido.pdf")
    assert inspecionar_documento_paginas(deleted)["page_count"] == 2

    # Nao permite remover ultima pagina
    single = remover_pagina_pdf(deleted, 0, tmp_path / "uma.pdf")
    with pytest.raises(ValueError):
        remover_pagina_pdf(single, 0, tmp_path / "zero.pdf")


def test_alinhamento_e_fundo_branco_balao_em_regioes(tmp_path: Path) -> None:
    # Fundo cinza escuro para confirmar bg_fill="white"
    dark_bg = _make_image(tmp_path / "quadrinho_cinza.png", (900, 900), (140, 140, 140))

    res_left = renderizar_lista_pdf_regioes(
        documento=dark_bg,
        regioes=[
            {
                "id": "r_left",
                "page": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.8,
                "h": 0.3,
                "text": "Oi",
                "align": "left",
                "valign": "top",
                "bg_fill": "white",
            }
        ],
        dir_glifos=DEMO_DIR,
        seed=5,
        modo_escaneado=False,
        ritmo_humano=False,
        dpi=120,
    )
    res_right_bot = renderizar_lista_pdf_regioes(
        documento=dark_bg,
        regioes=[
            {
                "id": "r_rb",
                "page": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.8,
                "h": 0.3,
                "text": "Oi",
                "align": "right",
                "valign": "bottom",
                "bg_fill": "white",
            }
        ],
        dir_glifos=DEMO_DIR,
        seed=5,
        modo_escaneado=False,
        ritmo_humano=False,
        dpi=120,
    )

    arr_l = np.asarray(res_left["pages"][0].convert("RGB"))
    arr_r = np.asarray(res_right_bot["pages"][0].convert("RGB"))
    x0, y0, x1, y1 = res_left["regions_meta"][0]["bbox_px"]
    # Canto superior esquerdo dentro da caixa deve estar branco (balao) e fora ainda cinza
    assert int(arr_l[y0 + 3, x0 + 3].min()) >= 250
    assert int(arr_l[max(0, y0 - 10), max(0, x0 - 10)].max()) <= 150

    def _ink_centroid(arr: np.ndarray) -> tuple[float, float]:
        roi = arr[y0:y1, x0:x1]
        ink = roi.mean(axis=2) < 180
        ys, xs = np.where(ink)
        assert len(xs) > 0
        return float(xs.mean()), float(ys.mean())

    cx_l, cy_l = _ink_centroid(arr_l)
    cx_r, cy_r = _ink_centroid(arr_r)
    box_w = x1 - x0
    box_h = y1 - y0
    assert cx_r > cx_l + box_w * 0.4
    assert cy_r > cy_l + box_h * 0.2

    # Validacao de enums invalidos
    with pytest.raises(ValueError):
        normalizar_regiao({"id": "bad", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "align": "justify"})
    with pytest.raises(ValueError):
        normalizar_regiao({"id": "bad", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "valign": "stretch"})
    with pytest.raises(ValueError):
        normalizar_regiao({"id": "bad", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "bg_fill": "black"})


def test_bridge_multifile_append_move_delete_e_hwpy_roundtrip(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    p1 = _make_pdf(tmp_path / "p1.pdf", [(210.0, 297.0)])
    p2 = _make_image(tmp_path / "p2.png", (1000, 1000))
    p3 = _make_pdf(tmp_path / "p3.pdf", [(148.0, 210.0)])

    loaded = bridge.load_pdf_regions_documents([str(p1), str(p2)])
    assert loaded["ok"] is True
    assert loaded["document"]["page_count"] == 2
    assert loaded["document"]["has_mixed_sizes"] is True

    appended = bridge.append_pdf_regions_documents([str(p3)])
    assert appended["ok"] is True
    assert appended["document"]["page_count"] == 3
    assert appended["added_start_page"] == 2

    moved = bridge.move_pdf_regions_page(2, 0)
    assert moved["ok"] is True
    assert moved["page_index"] == 0
    assert abs(moved["document"]["pages"][0]["width_mm"] - 148.0) < 0.5

    deleted = bridge.delete_pdf_regions_page(0)
    assert deleted["ok"] is True
    assert deleted["document"]["page_count"] == 2

    # Base64 multi-file
    b64_1 = base64.b64encode(p1.read_bytes()).decode("ascii")
    b64_2 = base64.b64encode(p2.read_bytes()).decode("ascii")
    loaded_b64 = bridge.load_pdf_regions_documents_base64(
        [{"name": "a.pdf", "data_b64": b64_1}, {"name": "b.png", "data_b64": b64_2}]
    )
    assert loaded_b64["ok"] is True
    assert loaded_b64["document"]["page_count"] == 2

    # Round-trip .hwpy com novos campos
    hwpy_path = tmp_path / "artbook.hwpy"
    save_project(
        hwpy_path,
        {
            "mode": "pdf_regions",
            "page_size_preset": "comic_us",
            "page_width_mm": 170.0,
            "page_height_mm": 260.0,
            "page_orientation": "portrait",
            "page_fit_mode": "cover",
            "regions": [
                {
                    "id": "b1",
                    "label": "Balao 1",
                    "page": 0,
                    "x": 0.1,
                    "y": 0.1,
                    "w": 0.4,
                    "h": 0.2,
                    "text": "Ola!",
                    "align": "center",
                    "valign": "middle",
                    "bg_fill": "white",
                }
            ],
        },
    )
    state_loaded = load_project(hwpy_path)
    assert state_loaded["page_size_preset"] == "comic_us"
    assert state_loaded["page_fit_mode"] == "cover"
    assert state_loaded["regions"][0]["align"] == "center"
    assert state_loaded["regions"][0]["valign"] == "middle"
    assert state_loaded["regions"][0]["bg_fill"] == "white"

    # Retrocompatibilidade com .hwpy legado sem campos novos
    legacy_hwpy = tmp_path / "legado.hwpy"
    legacy_hwpy.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "mode": "pdf_regions",
                "regions": [
                    {"id": "old1", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2, "text": "Antigo"}
                ],
            }
        ),
        encoding="utf-8",
    )
    legacy_loaded = load_project(legacy_hwpy)
    assert legacy_loaded["page_size_preset"] == "original"
    assert legacy_loaded["page_fit_mode"] == "contain"
    assert legacy_loaded["regions"][0]["align"] == "left"
    assert legacy_loaded["regions"][0]["valign"] == "top"
    assert legacy_loaded["regions"][0]["bg_fill"] == "transparent"


def test_i18n_paridade_e_seguranca_js() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    ref_keys = set(dicts["pt-BR"].keys())
    for lang, data in dicts.items():
        assert set(data.keys()) == ref_keys, f"Divergencia de chaves i18n em {lang}"

    for rel in ("ui/js/pdf_regions.js", "ui/js/app.js", "ui/js/dnd.js"):
        src = (ROOT_DIR / rel).read_text(encoding="utf-8")
        assert "Promise.all" not in src, f"Promise.all proibido em {rel}"
        assert "Promise.race" not in src, f"Promise.race proibido em {rel}"
        assert "innerHTML" not in src, f"innerHTML proibido em {rel}"
        assert "outerHTML" not in src, f"outerHTML proibido em {rel}"
        assert "insertAdjacentHTML" not in src, f"insertAdjacentHTML proibido em {rel}"
