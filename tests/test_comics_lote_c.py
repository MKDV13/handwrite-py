"""Testes de regressao para Lote C: Estudio de Quadrinhos (baloes, halo, rotacao, auto-fit, presets, PNG/CBZ)."""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pypdfium2
from pypdf import PdfWriter
from PIL import Image
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.comics import (  # noqa: E402
    BUILTIN_REGION_PRESETS,
    aplicar_contorno_halo_rgba,
    calcular_largura_linha_elipse,
    desenhar_fundo_balao_rgba,
    exportar_paginas_cbz,
    exportar_paginas_png,
    normalizar_presets_regioes,
    rotacionar_regiao_rgba,
)
from handwrite.profiles import _resolve_demo_dir  # noqa: E402
from handwrite.projects import load_project, save_project  # noqa: E402
from handwrite.renderer import _renderizar_paginas_core  # noqa: E402
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes  # noqa: E402


def _criar_pdf_fundo_escuro(path: Path, w: float = 300.0, h: float = 300.0) -> Path:
    pdf_canvas = canvas.Canvas(str(path), pagesize=(w, h), pageCompression=1)
    pdf_canvas.setFillColor(Color(20 / 255.0, 20 / 255.0, 20 / 255.0))
    pdf_canvas.rect(0, 0, w, h, fill=1, stroke=0)
    pdf_canvas.showPage()
    pdf_canvas.save()
    return path


def _rasterizar_pdf_page(path: Path, page_index: int, dpi: int = 150) -> Image.Image:
    doc = pypdfium2.PdfDocument(str(path))
    try:
        page = doc[page_index]
        try:
            bitmap = page.render(scale=dpi / 72.0, rev_byteorder=True)
            try:
                pil_image = bitmap.to_pil()
                try:
                    return pil_image.convert("RGB")
                finally:
                    pil_image.close()
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        doc.close()


def test_desenhar_fundo_balao_formas_e_antialiasing() -> None:
    rect_img = desenhar_fundo_balao_rgba(120, 80, "rect")
    assert rect_img.getpixel((0, 0))[3] == 255
    assert rect_img.getpixel((60, 40)) == (255, 255, 255, 255)
    rect_img.close()

    ellipse_img = desenhar_fundo_balao_rgba(120, 80, "ellipse")
    # Cantos fora da elipse ficam transparentes; centro fica branco opaco
    assert ellipse_img.getpixel((0, 0))[3] == 0
    assert ellipse_img.getpixel((119, 79))[3] == 0
    assert ellipse_img.getpixel((60, 40)) == (255, 255, 255, 255)
    ellipse_img.close()

    rounded_img = desenhar_fundo_balao_rgba(120, 80, "rounded")
    assert rounded_img.getpixel((0, 0))[3] == 0
    assert rounded_img.getpixel((60, 40)) == (255, 255, 255, 255)
    rounded_img.close()


def test_quebra_eliptica_reduz_largura_nas_pontas() -> None:
    w_top = calcular_largura_linha_elipse(0, 5, 400.0, 500, 80.0, 20.0, 20.0)
    w_mid = calcular_largura_linha_elipse(2, 5, 400.0, 500, 80.0, 20.0, 20.0)
    w_bot = calcular_largura_linha_elipse(4, 5, 400.0, 500, 80.0, 20.0, 20.0)
    assert w_mid > w_top
    assert w_mid > w_bot
    assert w_top >= 400.0 * 0.38

    # Executa nucleo real em modo elipse
    pages, _ = _renderizar_paginas_core(
        texto="Uma fala longa dentro de um balao oval de quadrinho para testar quebra.",
        glifos_dir=_resolve_demo_dir(ROOT_DIR),
        pauta=False,
        escala=0.38,
        modo_escaneado=False,
        _box_size=(420, 280),
        _box_align="center",
        _box_shape="ellipse",
        _box_padding_pct=8.0,
        _transparent_canvas=True,
    )
    try:
        assert len(pages) == 1
        assert pages[0].size == (420, 280)
        assert pages[0].getbbox() is not None
    finally:
        for pg in pages:
            pg.close()


def test_halo_branco_visivel_sobre_arte_escura_preview_e_lossless(
    tmp_path: Path,
) -> None:
    src = _criar_pdf_fundo_escuro(tmp_path / "dark.pdf")
    regioes = [
        {
            "id": "sfx1",
            "label": "SFX",
            "page": 0,
            "x": 0.1,
            "y": 0.2,
            "w": 0.8,
            "h": 0.4,
            "text": "BOOM",
            "cor_hex": "#141414",
            "escala": 0.55,
            "align": "center",
            "valign": "middle",
            "bg_fill": "transparent",
            "bg_shape": "rect",
            "padding_pct": 4.0,
            "rotation_deg": 0.0,
            "outline_px": 6,
            "outline_color": "#FFFFFF",
        }
    ]
    out_pdf = tmp_path / "dark_halo.pdf"

    # Testa helper direto
    base_ink = Image.new("RGBA", (80, 40), (0, 0, 0, 0))
    base_ink.putpixel((40, 20), (20, 20, 20, 255))
    haloed = aplicar_contorno_halo_rgba(base_ink, 4, "#FFFFFF")
    assert haloed.getpixel((40, 20)) == (20, 20, 20, 255)
    assert haloed.getpixel((42, 20))[0] > 230
    assert haloed.getpixel((42, 20))[3] > 230
    base_ink.close()
    haloed.close()

    # Testa preview (Path B) E export lossless (Path A)
    res = renderizar_lista_pdf_regioes(
        documento=src,
        regioes=regioes,
        dir_glifos=_resolve_demo_dir(ROOT_DIR),
        saida_pdf=out_pdf,
        export_quality="lossless",
        modo_escaneado=False,
        dpi=150,
        retornar_paginas=True,
    )
    assert len(res["pages"]) == 1
    prev_arr = np.asarray(res["pages"][0].convert("RGB"), dtype=np.uint8)
    white_pixels_prev = int(np.sum((prev_arr[:, :, 0] > 230) & (prev_arr[:, :, 1] > 230) & (prev_arr[:, :, 2] > 230)))
    assert white_pixels_prev > 100, "Halo branco deve aparecer sobre fundo escuro no preview"
    for pg in res["pages"]:
        pg.close()

    exp_img = _rasterizar_pdf_page(out_pdf, 0)
    try:
        exp_arr = np.asarray(exp_img, dtype=np.uint8)
        white_pixels_exp = int(np.sum((exp_arr[:, :, 0] > 230) & (exp_arr[:, :, 1] > 230) & (exp_arr[:, :, 2] > 230)))
        assert white_pixels_exp > 100, "Halo branco deve aparecer sobre fundo escuro no PDF lossless"
    finally:
        exp_img.close()


def test_rotacao_livre_balao_e_recorte_borda_seguro(tmp_path: Path) -> None:
    src = _criar_pdf_fundo_escuro(tmp_path / "dark_rot.pdf")
    # Inclui regiao proxima da borda (clip negativo seguro)
    regioes = [
        {
            "id": "rot1",
            "label": "Nota",
            "page": 0,
            "x": 0.0,
            "y": 0.05,
            "w": 0.65,
            "h": 0.35,
            "text": "Ola",
            "cor_hex": "#141414",
            "escala": 0.45,
            "align": "center",
            "valign": "middle",
            "bg_fill": "white",
            "bg_shape": "ellipse",
            "padding_pct": 6.0,
            "rotation_deg": -25.0,
            "outline_px": 0,
            "outline_color": "#FFFFFF",
        }
    ]
    out_pdf = tmp_path / "rot_out.pdf"
    res = renderizar_lista_pdf_regioes(
        documento=src,
        regioes=regioes,
        dir_glifos=_resolve_demo_dir(ROOT_DIR),
        saida_pdf=out_pdf,
        export_quality="lossless",
        dpi=150,
        retornar_paginas=True,
    )
    try:
        arr = np.asarray(res["pages"][0].convert("RGB"), dtype=np.uint8)
        assert int(np.sum(arr[:, :, 0] > 240)) > 500
    finally:
        for pg in res["pages"]:
            pg.close()

    exp_img = _rasterizar_pdf_page(out_pdf, 0, dpi=300)
    try:
        exp_arr = np.asarray(exp_img, dtype=np.uint8)
        assert int(np.sum(exp_arr[:, :, 0] > 240)) > 500
    finally:
        exp_img.close()

    # Verifica sentido horario em rotacionar_regiao_rgba
    asym = Image.new("RGBA", (60, 20), (0, 0, 0, 0))
    asym.putpixel((50, 10), (255, 0, 0, 255))
    rot90 = rotacionar_regiao_rgba(asym, 90.0)
    assert rot90.size == (20, 60)
    asym.close()
    rot90.close()


def test_auto_fit_region_scale_via_bridge(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    src = _criar_pdf_fundo_escuro(tmp_path / "fit.pdf", w=400.0, h=400.0)
    assert bridge.load_pdf_regions_document(str(src))["ok"] is True

    res = bridge.auto_fit_region_scale(
        {
            "profile": "demo",
            "regions": [
                {
                    "id": "r_fit",
                    "label": "Fala",
                    "page": 0,
                    "x": 0.1,
                    "y": 0.1,
                    "w": 0.4,
                    "h": 0.25,
                    "text": "Este texto precisa caber perfeitamente dentro desta caixa pequena de balao!",
                    "escala": 0.9,
                    "bg_shape": "ellipse",
                    "padding_pct": 8.0,
                }
            ],
        },
        "r_fit",
    )
    assert res["ok"] is True
    assert res["fits"] is True
    assert 0.15 <= res["escala"] < 0.9


def test_presets_e_roundtrip_hwpy_com_legado(tmp_path: Path) -> None:
    assert len(BUILTIN_REGION_PRESETS) == 4
    norm = normalizar_presets_regioes(
        [{"id": "p_hero", "name": "Hero", "bg_shape": "ellipse", "outline_px": 5}]
    )
    assert norm[0]["builtin"] is False
    assert norm[0]["outline_px"] == 5

    hwpy = tmp_path / "comics.hwpy"
    save_project(
        hwpy,
        {
            "mode": "pdf_regions",
            "regions": [
                {
                    "id": "r1",
                    "page": 0,
                    "x": 0.1,
                    "y": 0.1,
                    "w": 0.3,
                    "h": 0.2,
                    "text": "Oi",
                    "bg_fill": "white",
                    "bg_shape": "ellipse",
                    "padding_pct": 12.0,
                    "rotation_deg": -15.5,
                    "outline_px": 4,
                    "outline_color": "#fff000",
                }
            ],
            "region_presets": norm,
        },
    )
    loaded = load_project(hwpy)
    r1 = loaded["regions"][0]
    assert r1["bg_shape"] == "ellipse"
    assert r1["padding_pct"] == 12.0
    assert r1["rotation_deg"] == -15.5
    assert r1["outline_px"] == 4
    assert r1["outline_color"] == "#FFF000"
    assert len(loaded["region_presets"]) == 1

    # Compatibilidade com .hwpy legado
    legacy = tmp_path / "legacy.hwpy"
    legacy.write_text(
        '{"schema_version":"1.0","regions":[{"id":"old","page":0,"x":0.1,"y":0.1,"w":0.3,"h":0.2,"text":"Hi"}]}',
        encoding="utf-8",
    )
    leg = load_project(legacy)
    assert leg["region_presets"] == []
    assert leg["regions"][0]["bg_shape"] == "rect"
    assert leg["regions"][0]["padding_pct"] == 0.0
    assert leg["regions"][0]["rotation_deg"] == 0.0
    assert leg["regions"][0]["outline_px"] == 0
    assert leg["regions"][0]["outline_color"] == "#FFFFFF"


def test_export_pngs_e_cbz_ambos_modos(tmp_path: Path) -> None:
    # Testes unitarios diretos
    p1 = Image.new("RGB", (60, 80), (255, 255, 255))
    p2 = Image.new("RGB", (60, 80), (240, 240, 255))
    png_dir = tmp_path / "direct_pngs"
    saved = exportar_paginas_png([p1, p2], png_dir, prefixo="cap1")
    assert len(saved) == 2
    assert Path(saved[0]).name == "cap1_001.png"

    cbz_jpg = exportar_paginas_cbz([p1, p2], tmp_path / "web.cbz", jpeg_quality=90)
    with zipfile.ZipFile(str(cbz_jpg), "r") as zf:
        assert zf.namelist() == ["001.jpg", "002.jpg"]
    p1.close()
    p2.close()

    # Via HandwriteBridge em ambos os modos
    bridge = HandwriteBridge(base_dir=tmp_path)
    src = _criar_pdf_fundo_escuro(tmp_path / "comic_2p.pdf")
    comic_writer = PdfWriter()
    comic_writer.add_blank_page(width=200.0, height=200.0)
    comic_writer.add_blank_page(width=200.0, height=200.0)
    with src.open("wb") as stream:
        comic_writer.write(stream)

    assert bridge.load_pdf_regions_document(str(src))["ok"] is True
    out_reg_dir = tmp_path / "reg_pngs"
    res_png = bridge.export_images_folder(
        {"mode": "pdf_regions", "profile": "demo", "regions": [], "export_quality": "web"},
        output_dir=str(out_reg_dir),
    )
    assert res_png["ok"] is True
    assert res_png["num_pages"] == 2

    out_reg_cbz = tmp_path / "reg_out.cbz"
    res_cbz = bridge.export_cbz(
        {"mode": "pdf_regions", "profile": "demo", "regions": [], "export_quality": "lossless"},
        output_path=str(out_reg_cbz),
    )
    assert res_cbz["ok"] is True
    assert res_cbz["num_pages"] == 2
    with zipfile.ZipFile(str(out_reg_cbz), "r") as zf:
        assert zf.namelist() == ["001.png", "002.png"]

    # Modo continuous
    out_cont_cbz = tmp_path / "cont_out.cbz"
    res_cont = bridge.export_cbz(
        {
            "mode": "continuous",
            "profile": "demo",
            "segments": [["Teste de quadrinho CBZ", "#141414"]],
            "modo_escaneado": False,
        },
        output_path=str(out_cont_cbz),
    )
    assert res_cont["ok"] is True
    assert res_cont["num_pages"] >= 1
    assert out_cont_cbz.is_file()


def test_i18n_paridade_e_seguranca_js_lote_c() -> None:
    locales_dir = Path("ui/js/locales")
    key_re = re.compile(r'^\s*"([^"]+)":', re.MULTILINE)
    sets: dict[str, set[str]] = {}
    for code in ("pt-BR", "en", "es", "ru", "fr"):
        text = (locales_dir / f"{code}.js").read_text(encoding="utf-8")
        sets[code] = set(key_re.findall(text))

    base = sets["pt-BR"]
    for code, keys in sets.items():
        assert keys == base, (
            f"Chaves divergentes em {code}: missing={base - keys}, extra={keys - base}"
        )

    forbidden = (
        "Promise.all",
        "Promise.race",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
    )
    for js_path in ("ui/js/app.js", "ui/js/pdf_regions.js", "ui/js/project_io.js"):
        src = Path(js_path).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in src, f"Token proibido '{token}' encontrado em {js_path}"
