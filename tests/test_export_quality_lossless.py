"""Testes do Lote A: exportacao lossless/vetorial, raster em 1 passo e modo escaneado inteligente."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from _i18n_helper import _extract_i18n_dictionaries
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge, PDF_REGIONS_PREVIEW_MAX_WIDTH_PX, PREVIEW_MAX_WIDTH_PX  # noqa: E402
from handwrite.paper import (  # noqa: E402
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
    canvas: Canvas | None = None
    for idx, (w_mm, h_mm) in enumerate(sizes_mm):
        page_size = (mm_to_pt(w_mm), mm_to_pt(h_mm))
        if canvas is None:
            canvas = Canvas(str(path), pagesize=page_size)
        else:
            canvas.setPageSize(page_size)
        canvas.setFillColorRGB(0, 0, 0)
        canvas.setFont("Helvetica", 14)
        canvas.drawString(36, page_size[1] - 48, f"VETOR_UNICO_PAGINA_{idx + 1}")
        canvas.setStrokeColorRGB(0.2, 0.2, 0.2)
        canvas.setLineWidth(1.0)
        canvas.rect(
            30,
            30,
            page_size[0] - 60,
            page_size[1] - 100,
            stroke=1,
            fill=0,
        )
        canvas.showPage()
    if canvas is not None:
        canvas.save()
    return path


def _pdf_image_dimensions(page) -> list[tuple[int, int]]:
    resources = page.get("/Resources")
    if resources is None:
        return []
    xobjects = resources.get_object().get("/XObject")
    if xobjects is None:
        return []
    images: list[tuple[int, int]] = []
    for ref in xobjects.get_object().values():
        image = ref.get_object()
        if image.get("/Subtype") == "/Image":
            images.append((int(image["/Width"]), int(image["/Height"])))
    return images


def _rasterize_pdf_page(
    path: Path, dpi: int = 150, page_index: int = 0
) -> Image.Image:
    document = pdfium.PdfDocument(str(path))
    page = document[page_index]
    bitmap = page.render(scale=float(dpi) / 72.0)
    try:
        image = bitmap.to_pil().convert("RGB")
        image.load()
        return image
    finally:
        bitmap.close()
        page.close()
        document.close()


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


def _image_as_pdf(image_path: Path, pdf_path: Path) -> Path:
    with Image.open(image_path) as image:
        page_size = (image.width * 72.0 / 300.0, image.height * 72.0 / 300.0)
    canvas = Canvas(str(pdf_path), pagesize=page_size)
    canvas.drawImage(
        str(image_path),
        0,
        0,
        width=page_size[0],
        height=page_size[1],
        preserveAspectRatio=False,
    )
    canvas.showPage()
    canvas.save()
    return pdf_path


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
        reader = PdfReader(str(out_pdf))
        assert len(reader.pages) == 2
        for page in reader.pages:
            assert abs(float(page.mediabox.width) - mm_to_pt(210.0)) < 0.5
            assert abs(float(page.mediabox.height) - mm_to_pt(297.0)) < 0.5
        # Texto vetorial preservado tanto na pagina com regiao quanto na pagina de arte pura!
        assert "VETOR_UNICO_PAGINA_1" in reader.pages[0].extract_text()
        assert "VETOR_UNICO_PAGINA_2" in reader.pages[1].extract_text()


def test_exportacao_lossless_cropbox_rotate_e_crop_visual(tmp_path: Path) -> None:
    source_path = tmp_path / "crop_rotate.pdf"
    canvas = Canvas(str(source_path), pagesize=(600, 800))
    canvas.setFillColorRGB(1, 0, 1)
    canvas.rect(0, 0, 600, 800, stroke=0, fill=1)
    for x, y, color in (
        (100, 400, (1, 0, 0)),
        (300, 400, (0, 1, 0)),
        (100, 100, (0, 0, 1)),
        (300, 100, (1, 1, 0)),
    ):
        canvas.setFillColorRGB(*color)
        canvas.rect(x, y, 200, 300, stroke=0, fill=1)
    canvas.showPage()
    canvas.save()

    source_reader = PdfReader(str(source_path))
    fixture_writer = PdfWriter()
    fixture_writer.append_pages_from_reader(source_reader)
    fixture_page = fixture_writer.pages[0]
    fixture_page.cropbox = RectangleObject((100, 100, 500, 700))
    fixture_page.rotate(90)
    source_path_rotated = tmp_path / "crop_rotate_source.pdf"
    with source_path_rotated.open("wb") as stream:
        fixture_writer.write(stream)

    output_path = tmp_path / "crop_rotate_output.pdf"
    renderizar_lista_pdf_regioes(
        documento=source_path_rotated,
        regioes=[],
        dir_glifos=DEMO_DIR,
        export_quality="lossless",
        page_adjustments={
            "0": {
                "rotation_deg": 90,
                "crop_left": 0.1,
                "crop_top": 0.1,
                "crop_right": 0.1,
                "crop_bottom": 0.1,
            }
        },
        saida_pdf=output_path,
        retornar_paginas=False,
    )

    output_page = PdfReader(str(output_path)).pages[0]
    assert abs(float(output_page.mediabox.width) - 320.0) < 2.0
    assert abs(float(output_page.mediabox.height) - 480.0) < 2.0
    rendered = _rasterize_pdf_page(output_path, dpi=72)
    pixels = np.asarray(rendered)
    red = (pixels[:, :, 0] > 220) & (pixels[:, :, 1] < 40) & (pixels[:, :, 2] < 40)
    green = (pixels[:, :, 1] > 220) & (pixels[:, :, 0] < 40) & (pixels[:, :, 2] < 40)
    blue = (pixels[:, :, 2] > 220) & (pixels[:, :, 0] < 40) & (pixels[:, :, 1] < 40)
    yellow = (pixels[:, :, 0] > 220) & (pixels[:, :, 1] > 220) & (pixels[:, :, 2] < 40)
    magenta = (
        (pixels[:, :, 0] > 220)
        & (pixels[:, :, 1] < 40)
        & (pixels[:, :, 2] > 220)
    )
    assert all(np.count_nonzero(mask) > 1000 for mask in (red, green, blue, yellow))
    assert np.count_nonzero(magenta) == 0
    rendered.close()


def test_cover_aplica_clip_vetorial_ao_conteudo_fora_do_destino(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "cover_source.pdf"
    canvas = Canvas(str(source_path), pagesize=(100, 100))
    canvas.setFillColorRGB(1, 0, 0)
    canvas.rect(0, 0, 100, 100, stroke=0, fill=1)
    canvas.setFillColorRGB(0, 0, 1)
    canvas.rect(10, 0, 80, 100, stroke=0, fill=1)
    canvas.showPage()
    canvas.save()

    output_path = tmp_path / "cover_output.pdf"
    renderizar_lista_pdf_regioes(
        documento=source_path,
        regioes=[],
        dir_glifos=DEMO_DIR,
        export_quality="lossless",
        page_size_preset="a5",
        page_fit_mode="cover",
        saida_pdf=output_path,
        retornar_paginas=False,
    )

    rendered = _rasterize_pdf_page(output_path, dpi=72)
    pixels = np.asarray(rendered)
    red = (pixels[:, :, 0] > 220) & (pixels[:, :, 1] < 40) & (pixels[:, :, 2] < 40)
    blue = (pixels[:, :, 2] > 220) & (pixels[:, :, 0] < 40) & (pixels[:, :, 1] < 40)
    assert np.count_nonzero(red) == 0
    assert np.count_nonzero(blue) > 10000
    rendered.close()


def test_pdf_reader_stream_fechado_quando_exportacao_falha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from handwrite import renderer_pdf_regions

    source_path = _make_vector_pdf(tmp_path / "stream_source.pdf", [(148.0, 210.0)])
    opened_streams = []
    original_reader = renderer_pdf_regions.PdfReader

    def tracking_reader(stream, *args, **kwargs):
        reader = original_reader(stream, *args, **kwargs)
        if kwargs.get("strict") is False:
            opened_streams.append(stream)
        return reader

    def fail_region(*args, **kwargs):
        raise RuntimeError("falha simulada na renderizacao da regiao")

    monkeypatch.setattr(renderer_pdf_regions, "PdfReader", tracking_reader)
    monkeypatch.setattr(
        renderer_pdf_regions,
        "_renderizar_regiao_lossless_em_pagina",
        fail_region,
    )
    with pytest.raises(RuntimeError, match="falha simulada"):
        renderizar_lista_pdf_regioes(
            documento=source_path,
            regioes=[
                {
                    "id": "r1",
                    "page": 0,
                    "x": 0.1,
                    "y": 0.2,
                    "w": 0.8,
                    "h": 0.3,
                    "text": "Falha",
                }
            ],
            dir_glifos=DEMO_DIR,
            saida_pdf=tmp_path / "falha.pdf",
            retornar_paginas=False,
        )
    assert len(opened_streams) == 1
    assert opened_streams[0].closed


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

    reader = PdfReader(str(out_pdf))
    page = reader.pages[0]
    assert abs(float(page.mediabox.width) - mm_to_pt(148.0)) < 0.5
    assert abs(float(page.mediabox.height) - mm_to_pt(210.0)) < 0.5
    imgs = _pdf_image_dimensions(page)
    assert len(imgs) == 1
    # Resolucao nativa 3000x4200 intacta (sem downscale para 1748x2480 de 300 DPI A5!)
    assert imgs[0] == (3000, 4200)


def test_ink_only_vs_full_page_preserva_pixels_fora_da_regiao(tmp_path: Path) -> None:
    bg_path = tmp_path / "arte_limpa.png"
    im = Image.new("RGB", (800, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.line([(40, 40), (760, 40)], fill=(0, 0, 0), width=2)
    im.save(bg_path, format="PNG")
    bg_pdf = _image_as_pdf(bg_path, tmp_path / "arte_limpa.pdf")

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

    out_ink = tmp_path / "ink_only.pdf"
    out_full = tmp_path / "full_page.pdf"
    r_ink = renderizar_lista_pdf_regioes(
        documento=bg_path,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        seed=99,
        modo_escaneado=True,
        scan_effect_scope="ink_only",
        dpi=150,
        saida_pdf=out_ink,
        retornar_paginas=False,
    )
    renderizar_lista_pdf_regioes(
        documento=bg_path,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        seed=99,
        modo_escaneado=True,
        scan_effect_scope="full_page",
        dpi=150,
        saida_pdf=out_full,
        retornar_paginas=False,
    )
    base_150 = _rasterize_pdf_page(bg_pdf)
    ink_150 = _rasterize_pdf_page(out_ink)
    full_150 = _rasterize_pdf_page(out_full)
    arr_base = np.asarray(base_150)
    arr_ink = np.asarray(ink_150)
    arr_full = np.asarray(full_150)
    page_w_300 = int(round(r_ink["page_sizes_pt"][0][0] * 300.0 / 72.0))
    page_h_300 = int(round(r_ink["page_sizes_pt"][0][1] * 300.0 / 72.0))
    page_w_150 = arr_ink.shape[1]
    page_h_150 = arr_ink.shape[0]
    x0, y0, x1, y1 = r_ink["regions_meta"][0]["bbox_px"]
    x0 = int(round(x0 * page_w_150 / page_w_300))
    x1 = int(round(x1 * page_w_150 / page_w_300))
    y0 = int(round(y0 * page_h_150 / page_h_300))
    y1 = int(round(y1 * page_h_150 / page_h_300))
    outside = np.ones((arr_base.shape[0], arr_base.shape[1]), dtype=bool)
    outside[y0:y1, x0:x1] = False

    # Em ink_only, 100% dos pixels fora da caixa permanecem identicos ao original!
    assert np.array_equal(arr_ink[outside], arr_base[outside])
    # Em full_page, a folha inteira recebe textura/rotacao bicubica
    assert not np.array_equal(arr_full[outside], arr_base[outside])
    base_150.close()
    ink_150.close()
    full_150.close()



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
    page_600 = PdfReader(str(out_600)).pages[0]
    img_info = _pdf_image_dimensions(page_600)[0]
    assert img_info == (mm_to_px(148.0, 600), mm_to_px(210.0, 600))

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
    page_web = PdfReader(str(out_web)).pages[0]
    img_web = _pdf_image_dimensions(page_web)[0]
    assert img_web == (mm_to_px(148.0, 200), mm_to_px(210.0, 200))
    assert abs(float(page_web.mediabox.width) - mm_to_pt(148.0)) < 0.5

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
    page_cont_ll = PdfReader(str(out_cont_ll)).pages[0]
    page_cont_web = PdfReader(str(out_cont_web)).pages[0]
    assert abs(float(page_cont_ll.mediabox.width) - mm_to_pt(210.0)) < 0.5
    assert abs(float(page_cont_web.mediabox.width) - mm_to_pt(210.0)) < 0.5
    assert _pdf_image_dimensions(page_cont_ll)[0][0] == mm_to_px(210.0, 300)
    assert abs(
        _pdf_image_dimensions(page_cont_web)[0][0] - mm_to_px(210.0, 200)
    ) <= 1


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
    assert "VETOR_UNICO_PAGINA_1" in PdfReader(str(out_pdf)).pages[0].extract_text()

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
