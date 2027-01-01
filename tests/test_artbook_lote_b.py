"""Testes de regressao para Lote B: livreto, ajustes por pagina, limpeza de scan e miniaturas."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.artbook import (  # noqa: E402
    DEFAULT_PAGE_ADJUSTMENT,
    calcular_ordem_livreto,
    impor_pdf_livreto,
    normalizar_ajuste_pagina,
    normalizar_mapa_ajustes_paginas,
)
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import (  # noqa: E402
    DocumentoAberto,
    abrir_documento_completo,
    mm_to_pt,
)
from handwrite.profiles import _resolve_demo_dir  # noqa: E402
from handwrite.projects import load_project, save_project  # noqa: E402
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes  # noqa: E402


def _criar_pdf_vetorial_quadrantes(path: Path, *, num_pages: int = 1) -> Path:
    """Cria PDF vetorial com 4 quadrantes coloridos e texto vetorial em cada pagina."""
    doc = canvas.Canvas(str(path), pagesize=(200.0, 300.0))
    for i in range(num_pages):
        # PDF coordinates start at the lower-left; preserve the original visual quadrants.
        for x, y, color in (
            (0, 150, (1, 0, 0)),
            (100, 150, (0, 1, 0)),
            (0, 0, (0, 0, 1)),
            (100, 0, (1, 1, 0)),
        ):
            doc.setFillColorRGB(*color)
            doc.rect(x, y, 100, 150, fill=1, stroke=0)
        doc.setFillColorRGB(0, 0, 0)
        doc.setFont("Helvetica", 14)
        doc.drawString(20, 260, f"PAGINA {i + 1}")
        doc.showPage()
    doc.save()
    return path


def _raster_pdf_page(path: Path, page_index: int = 0) -> Image.Image:
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[page_index]
        try:
            return page.render(scale=1).to_pil().convert("RGB")
        finally:
            page.close()
    finally:
        doc.close()


def _quadrantes_dominantes(img_rgb: Image.Image) -> tuple[str, str, str, str]:
    """Classifica a cor dominante (R/G/B/Y) em cada quadrante (TL, TR, BL, BR)."""
    arr = np.asarray(img_rgb.convert("RGB"), dtype=np.int16)
    h, w = arr.shape[:2]
    coords = [
        (h // 4, w // 4),
        (h // 4, (3 * w) // 4),
        ((3 * h) // 4, w // 4),
        ((3 * h) // 4, (3 * w) // 4),
    ]
    out: list[str] = []
    for y, x in coords:
        r, g, b = int(arr[y, x, 0]), int(arr[y, x, 1]), int(arr[y, x, 2])
        if r > 180 and g > 180 and b < 80:
            out.append("Y")
        elif r > 180 and g < 80 and b < 80:
            out.append("R")
        elif g > 180 and r < 80 and b < 80:
            out.append("G")
        elif b > 180 and r < 80 and g < 80:
            out.append("B")
        else:
            out.append(f"?({r},{g},{b})")
    return (out[0], out[1], out[2], out[3])


@pytest.mark.parametrize(
    ("num_pages", "expected_faces", "expected_blanks"),
    [
        (4, [(3, 0), (1, 2)], 0),
        (5, [(4, 0), (1, None), (None, 2), (3, None)], 3),
        (8, [(7, 0), (1, 6), (5, 2), (3, 4)], 0),
        (13, [(12, 0), (1, None), (None, 2), (3, None), (11, 4), (5, 10), (9, 6), (7, 8)], 3),
        (16, [(15, 0), (1, 14), (13, 2), (3, 12), (11, 4), (5, 10), (9, 6), (7, 8)], 0),
    ],
)
def test_calcular_ordem_livreto_ltr_before_back_cover(
    num_pages: int,
    expected_faces: list[tuple[int | None, int | None]],
    expected_blanks: int,
) -> None:
    faces = calcular_ordem_livreto(
        num_pages, direction="ltr", blank_position="before_back_cover"
    )
    assert faces == expected_faces
    flat = [p for pair in faces for p in pair]
    assert flat.count(None) == expected_blanks
    assert sorted(p for p in flat if p is not None) == list(range(num_pages))


def test_calcular_ordem_livreto_rtl_e_end() -> None:
    faces_rtl = calcular_ordem_livreto(4, direction="rtl")
    assert faces_rtl == [(0, 3), (2, 1)]

    faces_end = calcular_ordem_livreto(5, direction="ltr", blank_position="end")
    assert faces_end[0] == (None, 0)
    assert (4, 3) in faces_end or (3, 4) in faces_end
    flat = [p for pair in faces_end for p in pair]
    assert flat.count(None) == 3


def test_impor_pdf_livreto_preserva_vetores_e_dimensoes(tmp_path: Path) -> None:
    src = _criar_pdf_vetorial_quadrantes(tmp_path / "origem_5p.pdf", num_pages=5)
    dst = tmp_path / "livreto_a4.pdf"

    info = impor_pdf_livreto(
        src,
        dst,
        direction="ltr",
        sheet_preset="a4_landscape",
        blank_position="before_back_cover",
        fold_guide=True,
    )

    assert info["source_pages"] == 5
    assert info["booklet_pages"] == 4
    assert info["physical_sheets"] == 2
    assert info["blank_pages"] == 3
    assert dst.is_file()

    doc = PdfReader(str(dst))
    assert len(doc.pages) == 4
    for p in doc.pages:
        exp_w = mm_to_pt(297.0)
        exp_h = mm_to_pt(210.0)
        assert abs(float(p.mediabox.width) - exp_w) < 0.5
        assert abs(float(p.mediabox.height) - exp_h) < 0.5
    # Face 0 (frente folha 1): pagina 5 na esquerda, pagina 1 na direita.
    text_positions: dict[str, float] = {}

    def _capture_text_x(text: str, cm: tuple, tm: tuple, *_args: object) -> None:
        for page_label in ("PAGINA 5", "PAGINA 1"):
            if page_label in text:
                text_positions[page_label] = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]

    txt0 = doc.pages[0].extract_text(visitor_text=_capture_text_x)
    assert "PAGINA 5" in txt0
    assert "PAGINA 1" in txt0
    # Text remains vector and each page is positioned on its intended half.
    assert text_positions["PAGINA 5"] < exp_w / 2
    assert text_positions["PAGINA 1"] > exp_w / 2


def test_impor_pdf_livreto_respeita_rotate_e_cropbox_com_origem_nao_zero(
    tmp_path: Path,
) -> None:
    src = tmp_path / "rotate_cropbox.pdf"
    fixture = canvas.Canvas(str(src), pagesize=(400.0, 500.0))
    fixture.setFillColorRGB(1, 0, 0)
    fixture.rect(70, 80, 200, 300, fill=1, stroke=0)
    fixture.save()

    source_page = PdfReader(str(src)).pages[0]
    source_page.mediabox = RectangleObject([20, 30, 420, 530])
    source_page.cropbox = RectangleObject([70, 80, 270, 380])
    source_page.rotate(90)
    rotated_src = tmp_path / "rotate_cropbox_nonzero_origin.pdf"
    writer = PdfWriter()
    writer.add_page(source_page)
    with rotated_src.open("wb") as stream:
        writer.write(stream)

    dst = tmp_path / "livreto_rotate_cropbox.pdf"
    info = impor_pdf_livreto(
        rotated_src,
        dst,
        sheet_preset="auto",
        fold_guide=False,
    )

    assert info["source_pages"] == 1
    output_page = PdfReader(str(dst)).pages[0]
    assert abs(float(output_page.mediabox.width) - 600.0) < 0.5
    assert abs(float(output_page.mediabox.height) - 200.0) < 0.5
    rendered = _raster_pdf_page(dst)
    assert rendered.getpixel((150, 100)) == (255, 255, 255)
    assert rendered.getpixel((450, 100))[0] > 200
    assert rendered.getpixel((450, 100))[1] < 80


@pytest.mark.parametrize("rot_deg", [90, 180, 270])
def test_paridade_rotacao_cw_lossless_vs_preview(tmp_path: Path, rot_deg: int) -> None:
    src = _criar_pdf_vetorial_quadrantes(tmp_path / "quad.pdf", num_pages=1)
    out_pdf = tmp_path / f"rot_{rot_deg}.pdf"
    adj = {"0": {"rotation_deg": rot_deg}}

    res = renderizar_lista_pdf_regioes(
        documento=src,
        regioes=[],
        dir_glifos=_resolve_demo_dir(ROOT_DIR),
        saida_pdf=out_pdf,
        export_quality="lossless",
        page_adjustments=adj,
        retornar_paginas=False,
    )
    assert res["pdf"] == str(out_pdf)

    # Verifica dimensoes e quadrantes do PDF exportado (lossless show_pdf_page)
    page = PdfReader(str(out_pdf)).pages[0]
    if rot_deg in (90, 270):
        assert abs(float(page.mediabox.width) - 300.0) < 0.5
        assert abs(float(page.mediabox.height) - 200.0) < 0.5
    else:
        assert abs(float(page.mediabox.width) - 200.0) < 0.5
        assert abs(float(page.mediabox.height) - 300.0) < 0.5
    img_exp = _raster_pdf_page(out_pdf)

    # Verifica paridade exata com preview rasterizar_ajustado
    with abrir_documento_completo(src) as handle:
        tw, th = (300, 200) if rot_deg in (90, 270) else (200, 300)
        img_prev = handle.rasterizar_ajustado(
            0, tw, th, fit_mode="contain", adjustment=adj["0"]
        )

    assert _quadrantes_dominantes(img_exp) == _quadrantes_dominantes(img_prev)
    img_exp.close()
    img_prev.close()


def test_recorte_e_limpeza_scan_preservam_pagina_vizinha_vetorial(tmp_path: Path) -> None:
    src = tmp_path / "scan_2p.pdf"
    doc = canvas.Canvas(str(src), pagesize=(200.0, 200.0))
    doc.setFillColor(Color(240 / 255.0, 232 / 255.0, 210 / 255.0))
    doc.rect(0, 0, 200, 200, fill=1, stroke=0)
    doc.setFillColor(Color(40 / 255.0, 40 / 255.0, 40 / 255.0))
    doc.rect(70, 70, 60, 60, fill=1, stroke=0)
    doc.showPage()
    doc.setFillColorRGB(0, 0, 0)
    doc.setFont("Helvetica", 12)
    doc.drawString(20, 140, "VETORIAL INTACTO")
    doc.save()

    out_pdf = tmp_path / "limpo.pdf"
    adj = {
        "0": {
            "crop_top": 0.1,
            "crop_left": 0.1,
            "white_point": 220,
            "black_point": 30,
            "grayscale": True,
            "despeckle": True,
        }
    }
    renderizar_lista_pdf_regioes(
        documento=src,
        regioes=[],
        dir_glifos=_resolve_demo_dir(ROOT_DIR),
        saida_pdf=out_pdf,
        export_quality="lossless",
        page_adjustments=adj,
        retornar_paginas=False,
    )

    out_doc = PdfReader(str(out_pdf))
    assert len(out_doc.pages) == 2
    # Pagina 0 recortada 10% top e left -> 180x180
    assert abs(float(out_doc.pages[0].mediabox.width) - 180.0) < 0.5
    assert abs(float(out_doc.pages[0].mediabox.height) - 180.0) < 0.5
    img0 = _raster_pdf_page(out_pdf)
    arr0 = np.asarray(img0, dtype=np.uint8)
    # Canto (papel amarelado) virou branco puro
    assert tuple(int(v) for v in arr0[5, 5]) == (255, 255, 255)
    # Traco central escureceu bastante
    assert int(arr0[arr0.shape[0] // 2, arr0.shape[1] // 2, 0]) <= 30
    # Pagina 1 permaneceu 100% vetorial.
    assert "VETORIAL INTACTO" in out_doc.pages[1].extract_text()


def test_normalizacao_ajuste_e_roundtrip_hwpy(tmp_path: Path) -> None:
    adj_clamped = normalizar_ajuste_pagina(
        {"crop_top": 0.6, "crop_bottom": 0.6, "white_point": 150, "black_point": 140}
    )
    assert adj_clamped["crop_top"] + adj_clamped["crop_bottom"] < 0.9
    assert adj_clamped["white_point"] == 180
    assert adj_clamped["black_point"] < adj_clamped["white_point"] - 20

    assert normalizar_mapa_ajustes_paginas({"0": dict(DEFAULT_PAGE_ADJUSTMENT)}) == {}

    # Round-trip .hwpy com novos campos
    hwpy_path = tmp_path / "artbook.hwpy"
    save_project(
        hwpy_path,
        {
            "mode": "pdf_regions",
            "page_adjustments": {"1": {"rotation_deg": 90, "grayscale": True}},
            "booklet_mode": True,
            "booklet_direction": "rtl",
            "booklet_sheet": "a3_landscape",
            "booklet_blank_position": "end",
            "booklet_fold_guide": False,
        },
    )
    loaded = load_project(hwpy_path)
    assert loaded["booklet_mode"] is True
    assert loaded["booklet_direction"] == "rtl"
    assert loaded["booklet_sheet"] == "a3_landscape"
    assert loaded["booklet_blank_position"] == "end"
    assert loaded["booklet_fold_guide"] is False
    assert loaded["page_adjustments"]["1"]["rotation_deg"] == 90
    assert loaded["page_adjustments"]["1"]["grayscale"] is True

    # Compatibilidade legado (sem campos novos)
    legacy_path = tmp_path / "legacy.hwpy"
    legacy_path.write_text('{"schema_version": "1.0", "segments": [["Oi", "#141414"]]}', encoding="utf-8")
    leg = load_project(legacy_path)
    assert leg["booklet_mode"] is False
    assert leg["booklet_direction"] == "ltr"
    assert leg["page_adjustments"] == {}


def test_bridge_thumbnails_e_export_booklet_ambos_modos(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    src = _criar_pdf_vetorial_quadrantes(tmp_path / "doc_4p.pdf", num_pages=4)

    loaded = bridge.load_pdf_regions_document(str(src))
    assert loaded["ok"] is True

    thumbs = bridge.get_pdf_regions_thumbnails(
        max_dim=140, page_adjustments={"0": {"rotation_deg": 90}}
    )
    assert thumbs["ok"] is True
    assert thumbs["page_count"] == 4
    assert thumbs["thumbnails"][0]["adjusted"] is True
    assert thumbs["thumbnails"][0]["rotation_deg"] == 90
    assert thumbs["thumbnails"][0]["data_url"].startswith("data:image/jpeg;base64,")
    assert thumbs["thumbnails"][0]["width"] > thumbs["thumbnails"][0]["height"]
    assert thumbs["thumbnails"][1]["adjusted"] is False

    # Export pdf_regions com booklet=True
    out_reg = tmp_path / "out_regions_booklet.pdf"
    res_reg = bridge.export_pdf_regions(
        {
            "profile": "demo",
            "regions": [],
            "booklet_mode": True,
            "booklet_direction": "ltr",
            "booklet_sheet": "a4_landscape",
            "booklet_fold_guide": True,
        },
        output_path=str(out_reg),
    )
    assert res_reg["ok"] is True
    assert res_reg["booklet"] is True
    assert res_reg["booklet_sheets"] == 1
    assert res_reg["booklet_pages"] == 2
    assert res_reg["booklet_blank_pages"] == 0
    assert out_reg.is_file()

    # Export modo continuous com booklet=True
    out_cont = tmp_path / "out_cont_booklet.pdf"
    res_cont = bridge.export_pdf(
        {
            "mode": "continuous",
            "profile": "demo",
            "segments": [["Linha de teste para livreto", "#141414"]],
            "modo_escaneado": False,
            "booklet_mode": True,
            "booklet_direction": "rtl",
            "booklet_sheet": "auto",
        },
        output_path=str(out_cont),
    )
    assert res_cont["ok"] is True
    assert res_cont["booklet"] is True
    assert res_cont["pngs"] == []
    assert res_cont["booklet_pages"] >= 2
    assert out_cont.is_file()


def test_bridge_thumbnails_incrementais_rasterizam_apenas_paginas_solicitadas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    src = _criar_pdf_vetorial_quadrantes(tmp_path / "doc_incremental.pdf", num_pages=4)
    assert bridge.load_pdf_regions_document(str(src))["ok"] is True

    rasterized: list[int] = []
    original = DocumentoAberto.rasterizar_ajustado

    def track_rasterization(self, page_index, *args, **kwargs):
        rasterized.append(page_index)
        return original(self, page_index, *args, **kwargs)

    monkeypatch.setattr(DocumentoAberto, "rasterizar_ajustado", track_rasterization)

    partial = bridge.get_pdf_regions_thumbnails(140, {}, page_indices=[2])
    assert partial["ok"] is True
    assert partial["partial"] is True
    assert partial["page_count"] == 4
    assert rasterized == [2]
    assert len(partial["thumbnails"]) == 1
    assert partial["thumbnails"][0]["page_index"] == 2
    assert partial["thumbnails"][0]["data_url"].startswith("data:image/jpeg;base64,")

    rasterized.clear()
    frontend_partial = bridge.get_pdf_regions_thumbnails(140, {}, [2, 2, -1, 4])
    assert frontend_partial["ok"] is True
    assert [item["page_index"] for item in frontend_partial["thumbnails"]] == [2]
    assert rasterized == [2]

    rasterized.clear()
    complete = bridge.get_pdf_regions_thumbnails(140, {})
    assert complete["ok"] is True
    assert "partial" not in complete
    assert complete["page_count"] == 4
    assert [item["page_index"] for item in complete["thumbnails"]] == [0, 1, 2, 3]
    assert rasterized == [0, 1, 2, 3]

    rasterized.clear()
    empty = bridge.get_pdf_regions_thumbnails(140, {}, page_indices=[-1, 4])
    assert empty["ok"] is True
    assert empty["partial"] is True
    assert empty["thumbnails"] == []
    assert rasterized == []


def test_i18n_paridade_e_seguranca_js() -> None:
    locales_dir = Path("ui/js/locales")
    key_re = re.compile(r'^\s*"([^"]+)":', re.MULTILINE)
    sets: dict[str, set[str]] = {}
    for code in ("pt-BR", "en", "es", "ru", "fr"):
        text = (locales_dir / f"{code}.js").read_text(encoding="utf-8")
        sets[code] = set(key_re.findall(text))

    base = sets["pt-BR"]
    for code, keys in sets.items():
        assert keys == base, f"Chaves divergentes em {code}: missing={base - keys}, extra={keys - base}"

    forbidden = ("Promise.all", "Promise.race", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")
    for js_path in ("ui/js/app.js", "ui/js/pdf_regions.js", "ui/js/project_io.js"):
        src = Path(js_path).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in src, f"Token proibido '{token}' encontrado em {js_path}"
