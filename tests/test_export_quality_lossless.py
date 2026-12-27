"""Testes do Lote A: exportacao lossless/vetorial, raster em 1 passo e modo escaneado inteligente."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from _i18n_helper import _extract_i18n_dictionaries
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge, PDF_REGIONS_PREVIEW_MAX_WIDTH_PX, PREVIEW_MAX_WIDTH_PX  # noqa: E402
from handwrite.paper import (  # noqa: E402
    abrir_documento_completo,
    calcular_geometria_encaixe,
    mm_to_pt,
    mm_to_px,
    normalizar_qualidade_exportacao,
)
from handwrite.projects import load_project, save_project  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    renderizar_lista_pdf_regioes,
    renderizar_texto,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_vector_pdf(path: Path, sizes_mm: list[tuple[float, float]]) -> Path:
    doc = pymupdf.Document()
    for idx, (w_mm, h_mm) in enumerate(sizes_mm):
        page = doc.new_page(width=mm_to_pt(w_mm), height=mm_to_pt(h_mm))
        page.insert_text(
            (36, 48),
            f"VETOR_UNICO_PAGINA_{idx + 1}",
            fontsize=14,
            color=(0, 0, 0),
        )
        page.draw_rect(
            pymupdf.Rect(30, 70, mm_to_pt(w_mm) - 30, mm_to_pt(h_mm) - 30),
            color=(0.2, 0.2, 0.2),
            width=1.0,
        )
    doc.save(str(path))
    doc.close()
    return path


def _make_highres_image(
    path: Path,
    size: tuple[int, int] = (3000, 4200),
    *,
    dpi: tuple[int, int] = (72, 72),
) -> Path:
    im = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(im)
    for x in range(0, size[0], 60):
        draw.line([(x, 0), (x, size[1])], fill=(20, 20, 20), width=2)
    im.save(path, format="PNG", dpi=dpi)
    return path


def test_normalizar_qualidade_exportacao_e_geometria() -> None:
    assert normalizar_qualidade_exportacao() == {
        "export_quality": "lossless",
        "scan_effect_scope": "ink_only",
    }
    assert normalizar_qualidade_exportacao("print_600", "full_page") == {
        "export_quality": "print_600",
        "scan_effect_scope": "full_page",
    }
    with pytest.raises(ValueError):
        normalizar_qualidade_exportacao("ultra_8k", "ink_only")
    with pytest.raises(ValueError):
        normalizar_qualidade_exportacao("lossless", "margin_only")

    g_contain = calcular_geometria_encaixe(100, 100, 200, 400, "contain")
    assert g_contain["dest_rect"] == pytest.approx((0.0, 100.0, 200.0, 300.0))
    assert g_contain["keep_proportion"] is True

    g_cover = calcular_geometria_encaixe(100, 200, 200, 200, "cover")
    assert g_cover["dest_rect"] == pytest.approx((0.0, 0.0, 200.0, 200.0))
    assert g_cover["src_clip"] == pytest.approx((0.0, 50.0, 100.0, 150.0))

    g_stretch = calcular_geometria_encaixe(100, 200, 300, 400, "stretch")
    assert g_stretch["keep_proportion"] is False


def test_exportacao_lossless_preserva_vetores_em_contain_cover_stretch(
    tmp_path: Path,
) -> None:
    src_pdf = _make_vector_pdf(tmp_path / "origem_a5.pdf", [(148.0, 210.0), (148.0, 210.0)])

    for fit in ("contain", "cover", "stretch"):
        out_pdf = tmp_path / f"lossless_{fit}.pdf"
        res = renderizar_lista_pdf_regioes(
            documento=src_pdf,
            regioes=[
                {
                    "id": "r1",
                    "page": 0,
                    "x": 0.15,
                    "y": 0.3,
                    "w": 0.7,
                    "h": 0.25,
                    "text": "Nota lossless",
                }
            ],
            dir_glifos=DEMO_DIR,
            seed=42,
            modo_escaneado=True,
            scan_effect_scope="ink_only",
            export_quality="lossless",
            page_size_preset="a4",
            page_fit_mode=fit,
            saida_pdf=out_pdf,
            retornar_paginas=False,
        )
        assert res["pages"] == []
        with pymupdf.open(str(out_pdf)) as doc:
            assert len(doc) == 2
            for pg in doc:
                assert abs(pg.rect.width - mm_to_pt(210.0)) < 0.5
                assert abs(pg.rect.height - mm_to_pt(297.0)) < 0.5
            # Texto vetorial preservado tanto na pagina com regiao quanto na pagina de arte pura!
            assert "VETOR_UNICO_PAGINA_1" in doc[0].get_text()
            assert "VETOR_UNICO_PAGINA_2" in doc[1].get_text()


def test_imagem_alta_res_72dpi_preserva_pixels_nativos_em_lossless(
    tmp_path: Path,
) -> None:
    img_path = _make_highres_image(tmp_path / "arte_ibis_72dpi.png", (3000, 4200), dpi=(72, 72))
    out_pdf = tmp_path / "a5_lossless.pdf"

    renderizar_lista_pdf_regioes(
        documento=img_path,
        regioes=[],
        dir_glifos=DEMO_DIR,
        modo_escaneado=True,
        scan_effect_scope="ink_only",
        export_quality="lossless",
        page_size_preset="a5",
        page_fit_mode="contain",
        saida_pdf=out_pdf,
        retornar_paginas=False,
    )

    with pymupdf.open(str(out_pdf)) as doc:
        rect = doc[0].rect
        assert abs(rect.width - mm_to_pt(148.0)) < 0.5
        assert abs(rect.height - mm_to_pt(210.0)) < 0.5
        imgs = doc[0].get_images(full=True)
        assert len(imgs) == 1
        # Resolucao nativa 3000x4200 intacta (sem downscale para 1748x2480 de 300 DPI A5!)
        assert imgs[0][2] == 3000
        assert imgs[0][3] == 4200


def test_ink_only_vs_full_page_preserva_pixels_fora_da_regiao(tmp_path: Path) -> None:
    bg_path = tmp_path / "arte_limpa.png"
    im = Image.new("RGB", (800, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.line([(40, 40), (760, 40)], fill=(0, 0, 0), width=2)
    im.save(bg_path, format="PNG")

    reg = [
        {
            "id": "r1",
            "page": 0,
            "x": 0.2,
            "y": 0.3,
            "w": 0.6,
            "h": 0.3,
            "text": "Ola mundo",
        }
    ]

    r_ink = renderizar_lista_pdf_regioes(
        documento=bg_path,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        seed=99,
        modo_escaneado=True,
        scan_effect_scope="ink_only",
        dpi=150,
    )
    r_full = renderizar_lista_pdf_regioes(
        documento=bg_path,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        seed=99,
        modo_escaneado=True,
        scan_effect_scope="full_page",
        dpi=150,
    )
    with abrir_documento_completo(bg_path) as h:
        base_150, _, _ = h.rasterizar(0, 150)

    arr_base = np.asarray(base_150)
    arr_ink = np.asarray(r_ink["pages"][0])
    arr_full = np.asarray(r_full["pages"][0])
    x0, y0, x1, y1 = r_ink["regions_meta"][0]["bbox_px"]
    outside = np.ones((arr_base.shape[0], arr_base.shape[1]), dtype=bool)
    outside[y0:y1, x0:x1] = False

    # Em ink_only, 100% dos pixels fora da caixa permanecem identicos ao original!
    assert np.array_equal(arr_ink[outside], arr_base[outside])
    # Em full_page, a folha inteira recebe textura/rotacao bicubica
    assert not np.array_equal(arr_full[outside], arr_base[outside])

    base_150.close()
    r_ink["pages"][0].close()
    r_full["pages"][0].close()


def test_perfis_print_600_e_web_em_ambos_modos(tmp_path: Path) -> None:
    src_pdf = _make_vector_pdf(tmp_path / "src.pdf", [(148.0, 210.0)])

    out_600 = tmp_path / "out_600.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=[],
        dir_glifos=DEMO_DIR,
        dpi=600,
        export_quality="print_600",
        page_size_preset="a5",
        saida_pdf=out_600,
        retornar_paginas=False,
    )
    with pymupdf.open(str(out_600)) as doc600:
        img_info = doc600[0].get_images(full=True)[0]
        assert img_info[2] == mm_to_px(148.0, 600)
        assert img_info[3] == mm_to_px(210.0, 600)

    out_web = tmp_path / "out_web.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=[],
        dir_glifos=DEMO_DIR,
        dpi=200,
        export_quality="web",
        page_size_preset="a5",
        saida_pdf=out_web,
        retornar_paginas=False,
    )
    with pymupdf.open(str(out_web)) as doc_web:
        img_web = doc_web[0].get_images(full=True)[0]
        assert img_web[2] == mm_to_px(148.0, 200)
        assert img_web[3] == mm_to_px(210.0, 200)
        assert abs(doc_web[0].rect.width - mm_to_pt(148.0)) < 0.5

    # Modo continuo: fundo PDF A5 -> A4 com export_quality lossless e web
    out_cont_ll = tmp_path / "cont_ll.pdf"
    out_cont_web = tmp_path / "cont_web.pdf"
    renderizar_texto(
        segmentos=[("Texto continuo nitido", "#141414")],
        glifos_dir=DEMO_DIR,
        saida_path=out_cont_ll,
        fundo_personalizado=src_pdf,
        page_size_preset="a4",
        page_fit_mode="contain",
        export_quality="lossless",
        modo_escaneado=False,
        ritmo_humano=False,
    )
    renderizar_texto(
        segmentos=[("Texto continuo nitido", "#141414")],
        glifos_dir=DEMO_DIR,
        saida_path=out_cont_web,
        fundo_personalizado=src_pdf,
        page_size_preset="a4",
        page_fit_mode="contain",
        export_quality="web",
        modo_escaneado=False,
        ritmo_humano=False,
    )
    with pymupdf.open(str(out_cont_ll)) as d_ll, pymupdf.open(str(out_cont_web)) as d_web:
        assert abs(d_ll[0].rect.width - mm_to_pt(210.0)) < 0.5
        assert abs(d_web[0].rect.width - mm_to_pt(210.0)) < 0.5
        assert d_ll[0].get_images(full=True)[0][2] == mm_to_px(210.0, 300)
        assert abs(d_web[0].get_images(full=True)[0][2] - mm_to_px(210.0, 200)) <= 1


def test_bridge_preview_nitida_hwpy_e_i18n(tmp_path: Path) -> None:
    assert PREVIEW_MAX_WIDTH_PX == 1100
    assert PDF_REGIONS_PREVIEW_MAX_WIDTH_PX == 1600
    bridge = HandwriteBridge(base_dir=tmp_path)
    src_pdf = _make_vector_pdf(tmp_path / "b.pdf", [(210.0, 297.0)])
    bridge.load_pdf_regions_document(str(src_pdf))

    out_pdf = tmp_path / "bridge_lossless.pdf"
    res = bridge.export_pdf_regions(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "export_quality": "lossless",
            "scan_effect_scope": "ink_only",
            "modo_escaneado": True,
            "page_size_preset": "a4",
            "regions": [],
        },
        output_path=str(out_pdf),
    )
    assert res["ok"] is True
    with pymupdf.open(str(out_pdf)) as doc:
        assert "VETOR_UNICO_PAGINA_1" in doc[0].get_text()

    # Round-trip .hwpy + retrocompatibilidade
    hwpy = tmp_path / "q.hwpy"
    save_project(
        hwpy,
        {
            "mode": "pdf_regions",
            "export_quality": "print_600",
            "scan_effect_scope": "full_page",
        },
    )
    loaded = load_project(hwpy)
    assert loaded["export_quality"] == "print_600"
    assert loaded["scan_effect_scope"] == "full_page"

    legacy = tmp_path / "leg.hwpy"
    legacy.write_text(json.dumps({"schema_version": "1.0"}), encoding="utf-8")
    leg_loaded = load_project(legacy)
    assert leg_loaded["export_quality"] == "lossless"
    assert leg_loaded["scan_effect_scope"] == "ink_only"

    # Paridade i18n
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    ref_keys = set(dicts["pt-BR"].keys())
    for lang, data in dicts.items():
        assert set(data.keys()) == ref_keys, f"Divergencia em {lang}"
