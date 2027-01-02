"""Testes do Lote 1: deteccao offline de regioes, Set-of-Mark, auto-fit e CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)
from reportlab.pdfgen import canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import autofill_pdf  # noqa: E402
from handwrite.paper import mm_to_pt, rasterizar_pagina_documento  # noqa: E402
from handwrite.projects import load_project  # noqa: E402
from handwrite.region_detect import (  # noqa: E402
    _metricas_sobreposicao,
    apply_answers_to_project,
    detect_pdf_regions,
    render_annotated_pages,
)
from handwrite.renderer import _renderizar_paginas_core  # noqa: E402
from handwrite.renderer_pdf_regions import calcular_escala_auto_ajuste  # noqa: E402

PAGE_W_PT = mm_to_pt(210.0)
PAGE_H_PT = mm_to_pt(297.0)


def _desenhar_tabela_sintetica(c: canvas.Canvas) -> None:
    """Desenha tabela 5x3 (cabecalho + rotulos A-D + 8 celulas vazias) na pagina atual."""
    c.setFont("Helvetica-Bold", 14)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(mm_to_pt(20), PAGE_H_PT - mm_to_pt(20), "Tabela de Respostas")

    x0 = mm_to_pt(20)
    col_widths = [mm_to_pt(25), mm_to_pt(70), mm_to_pt(70)]
    y_top = PAGE_H_PT - mm_to_pt(35)
    row_h = mm_to_pt(16)
    num_rows = 5

    # Linhas horizontais e verticais
    c.setStrokeColorRGB(0.1, 0.1, 0.1)
    c.setLineWidth(1.0)
    total_w = sum(col_widths)
    for r in range(num_rows + 1):
        yr = y_top - r * row_h
        c.line(x0, yr, x0 + total_w, yr)

    cx = x0
    for cw in col_widths:
        c.line(cx, y_top, cx, y_top - num_rows * row_h)
        cx += cw
    c.line(cx, y_top, cx, y_top - num_rows * row_h)

    # Cabecalho (linha 0)
    c.setFont("Helvetica-Bold", 11)
    headers = ["Item", "Resposta 1", "Resposta 2"]
    cx = x0
    for text, cw in zip(headers, col_widths, strict=True):
        c.drawCentredString(cx + cw / 2.0, y_top - row_h * 0.62, text)
        cx += cw

    # Coluna lateral de rotulos A-D (linhas 1..4)
    c.setFont("Helvetica-Bold", 12)
    for r_idx, lbl in enumerate(("A", "B", "C", "D"), start=1):
        yr = y_top - r_idx * row_h
        c.drawCentredString(x0 + col_widths[0] / 2.0, yr - row_h * 0.62, lbl)


def _desenhar_linhas_pautadas_sinteticas(
    c: canvas.Canvas,
    *,
    num_linhas: int = 4,
    passo_mm: float = 10.0,
) -> None:
    """Desenha titulo e bloco de linhas horizontais com espacamento exato em mm."""
    c.setFont("Helvetica", 13)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(mm_to_pt(20), PAGE_H_PT - mm_to_pt(25), "Dissertacao curta:")

    c.setStrokeColorRGB(0.45, 0.50, 0.58)
    c.setLineWidth(0.9)
    x0 = mm_to_pt(20)
    x1 = mm_to_pt(190)
    y_first = PAGE_H_PT - mm_to_pt(45)
    step_pt = mm_to_pt(passo_mm)
    for idx in range(num_linhas):
        yl = y_first - idx * step_pt
        c.line(x0, yl, x1, yl)


def _criar_pdf_tabela(destino: Path) -> Path:
    c = canvas.Canvas(str(destino), pagesize=(PAGE_W_PT, PAGE_H_PT), pageCompression=1)
    _desenhar_tabela_sintetica(c)
    c.showPage()
    c.save()
    return destino


def _criar_pdf_linhas(
    destino: Path, *, num_linhas: int = 4, passo_mm: float = 10.0
) -> Path:
    c = canvas.Canvas(str(destino), pagesize=(PAGE_W_PT, PAGE_H_PT), pageCompression=1)
    _desenhar_linhas_pautadas_sinteticas(c, num_linhas=num_linhas, passo_mm=passo_mm)
    c.showPage()
    c.save()
    return destino


def _criar_pdf_duas_paginas(destino: Path) -> Path:
    c = canvas.Canvas(str(destino), pagesize=(PAGE_W_PT, PAGE_H_PT), pageCompression=1)
    _desenhar_tabela_sintetica(c)
    c.showPage()
    _desenhar_linhas_pautadas_sinteticas(c, num_linhas=4, passo_mm=10.0)
    c.showPage()
    c.save()
    return destino


def _criar_pdf_acroform(destino: Path) -> Path:
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)

    def _add_tx_widget(name: str, rect: tuple[float, float, float, float]) -> None:
        annot = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject("/Tx"),
                NameObject("/T"): TextStringObject(name),
                NameObject("/Rect"): ArrayObject([FloatObject(v) for v in rect]),
                NameObject("/F"): NumberObject(4),
                NameObject("/Ff"): NumberObject(0),
            }
        )
        annot_ref = writer._add_object(annot)
        if "/Annots" not in page:
            page[NameObject("/Annots")] = ArrayObject()
        page[NameObject("/Annots")].append(annot_ref)

    # Em PDF a origem e inferior-esquerda: campo superior primeiro na leitura
    _add_tx_widget("nome_inferior", (60, 200, 300, 240))
    _add_tx_widget("nome_superior", (60, 680, 360, 720))

    with destino.open("wb") as fp:
        writer.write(fp)
    return destino


def test_detect_table_empty_cells_filters_headers_and_labels(tmp_path: Path) -> None:
    pdf_path = _criar_pdf_tabela(tmp_path / "tabela.pdf")
    result = detect_pdf_regions(
        pdf_path,
        dpi=150,
        include_acroform=False,
        include_tables=True,
        include_lines=False,
    )
    regions = result["regions"]
    meta = result["regions_meta"]

    assert len(regions) == 8
    assert [r["id"] for r in regions] == [f"Q{i}" for i in range(1, 9)]

    for reg in regions:
        assert meta[reg["id"]]["kind"] == "table_cell"
        assert reg["align"] == "center"
        assert reg["valign"] == "middle"
        assert reg["bg_fill"] == "transparent"
        # Nenhuma celula deve cair no cabecalho (y < 51 mm) nem na coluna de rotulos (x < 45 mm)
        assert reg["y"] * 297.0 >= 49.0
        assert reg["x"] * 210.0 >= 43.0

    # Ordem de leitura: 4 linhas x 2 colunas (esquerda -> direita, cima -> baixo)
    for row in range(4):
        left = regions[row * 2]
        right = regions[row * 2 + 1]
        assert abs(left["y"] - right["y"]) < 0.01
        assert left["x"] < right["x"]
        if row > 0:
            prev_left = regions[(row - 1) * 2]
            assert left["y"] > prev_left["y"]

    # Zero sobreposicao significativa entre celulas detectadas
    for i in range(len(regions)):
        for j in range(i + 1, len(regions)):
            iou, containment = _metricas_sobreposicao(regions[i], regions[j])
            assert iou < 0.1
            assert containment < 0.1


def test_detect_ruled_lines_block_and_spacing_mm(tmp_path: Path) -> None:
    pdf_path = _criar_pdf_linhas(tmp_path / "linhas.pdf", num_linhas=4, passo_mm=10.0)
    result = detect_pdf_regions(
        pdf_path,
        dpi=150,
        include_acroform=False,
        include_tables=True,
        include_lines=True,
    )
    regions = result["regions"]
    meta = result["regions_meta"]

    assert len(regions) == 1
    reg = regions[0]
    assert reg["id"] == "Q1"
    assert meta["Q1"]["kind"] == "ruled_lines"
    assert meta["Q1"]["line_count"] == 4
    assert reg["align"] == "left"
    assert reg["valign"] == "top"
    assert reg["bg_fill"] == "transparent"
    assert reg["espacamento_linha_mm"] is not None
    assert abs(float(reg["espacamento_linha_mm"]) - 10.0) <= 0.6


def test_detect_acroform_widgets(tmp_path: Path) -> None:
    pdf_path = _criar_pdf_acroform(tmp_path / "form.pdf")
    result = detect_pdf_regions(
        pdf_path,
        dpi=150,
        include_acroform=True,
        include_tables=False,
        include_lines=False,
    )
    regions = result["regions"]
    meta = result["regions_meta"]

    assert len(regions) == 2
    assert [r["id"] for r in regions] == ["Q1", "Q2"]
    assert meta["Q1"]["kind"] == "acroform"
    assert meta["Q2"]["kind"] == "acroform"
    assert meta["Q1"]["field_name"] == "nome_superior"
    assert meta["Q2"]["field_name"] == "nome_inferior"

    # Y invertido corretamente: rect (60, 680, 360, 720) em pagina 600x800 -> y=0.10, h=0.05
    q1 = regions[0]
    assert q1["x"] == pytest.approx(0.10, abs=0.002)
    assert q1["y"] == pytest.approx(0.10, abs=0.002)
    assert q1["w"] == pytest.approx(0.50, abs=0.002)
    assert q1["h"] == pytest.approx(0.05, abs=0.002)


def test_auto_fit_truncates_down_and_never_overflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import handwrite.renderer_pdf_regions as rpr

    demo_dir = ROOT_DIR / "assets" / "demo_profile"

    # Parte A: regressao direta do bug 0.556 -> 0.56 (arredondamento para cima)
    def _fake_render_core(**kwargs: Any) -> tuple[list[Image.Image], list[str]]:
        esc = float(kwargs["escala"])
        meta_out = kwargs.get("_box_meta_out")
        if meta_out is not None:
            meta_out["overflow"] = esc > 0.556
        return [Image.new("RGBA", (10, 10), (0, 0, 0, 0))], []

    monkeypatch.setattr(rpr, "_renderizar_paginas_core", _fake_render_core)
    monkeypatch.setattr(rpr, "_carregar_glifos", lambda _p: ({}, {}))
    monkeypatch.setattr(rpr, "_fechar_cache_glifos", lambda _c: None)

    scale_fake, fits_fake = calcular_escala_auto_ajuste(
        {"id": "t1", "text": "teste", "escala": 1.0},
        400,
        200,
        demo_dir,
        min_scale=0.15,
        max_scale=2.0,
    )
    assert fits_fake is True
    assert scale_fake == 0.55

    # Parte B: integracao real com demo_profile garantindo overflow=False na escala retornada
    monkeypatch.undo()
    reg = {
        "id": "t_real",
        "text": "Este texto longo precisa caber exatamente sem gerar overflow na caixa!",
        "escala": 1.2,
        "align": "left",
    }
    scale_real, fits_real = calcular_escala_auto_ajuste(
        reg,
        520,
        180,
        demo_dir,
        seed=7,
        ritmo_humano=False,
        min_scale=0.15,
        max_scale=2.0,
    )
    assert fits_real is True

    box_meta: dict[str, Any] = {}
    pages, _ = _renderizar_paginas_core(
        texto=reg["text"],
        glifos_dir=demo_dir,
        pauta=False,
        escala=scale_real,
        seed=7,
        ritmo_humano=False,
        modo_escaneado=False,
        _box_size=(520, 180),
        _box_align="left",
        _transparent_canvas=True,
        _box_meta_out=box_meta,
    )
    for pg in pages:
        pg.close()
    assert box_meta.get("overflow", False) is False


def test_e2e_detect_annotate_apply_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf_path = _criar_pdf_duas_paginas(tmp_path / "lista_2p.pdf")
    detected = detect_pdf_regions(pdf_path, dpi=150)

    # 8 celulas vazias na pagina 0 + 1 bloco de linhas na pagina 1 = 9 regioes
    assert len(detected["regions"]) == 9
    assert [r["page"] for r in detected["regions"]] == [0] * 8 + [1]

    # Mapa Set-of-Mark
    ann_dir = tmp_path / "annotated"
    ann_paths = render_annotated_pages(pdf_path, detected, ann_dir, dpi=120)
    assert [p.name for p in ann_paths] == ["page_01.png", "page_02.png"]
    for p_idx, ann_file in enumerate(ann_paths):
        assert ann_file.is_file()
        raw_img, _, _ = rasterizar_pagina_documento(pdf_path, page_index=p_idx, dpi=120)
        ann_img = Image.open(ann_file).convert("RGB")
        try:
            assert not np.array_equal(np.asarray(raw_img), np.asarray(ann_img))
        finally:
            ann_img.close()
            raw_img.close()

    # apply_answers_to_project: Q1 cabe, Q2 recebe texto gigante para forcar overflow em min_scale
    giant_text = "\n".join(
        [f"Linha muito longa numero {i} com conteudo extenso demais" for i in range(1, 25)]
    )
    answers = {"Q1": "OK", "Q2": giant_text}
    out_hwpy = tmp_path / "saida_e2e.hwpy"
    summary = apply_answers_to_project(
        pdf_path,
        detected["regions"],
        answers,
        "demo",
        out_hwpy,
        auto_fit=True,
        base_dir=ROOT_DIR,
    )
    assert summary["filled_count"] == 2
    assert summary["total_regions"] == 9
    assert "Q2" in summary["overflow_ids"]
    assert "Q1" not in summary["overflow_ids"]
    assert "Q1" in summary["scales"]

    loaded = load_project(out_hwpy)
    assert loaded["mode"] == "pdf_regions"
    assert loaded["profile"] == "demo"
    assert loaded["pdf_document"]["page_count"] == 2
    reg_by_id = {r["id"]: r for r in loaded["regions"]}
    assert reg_by_id["Q1"]["text"] == "OK"
    assert reg_by_id["Q1"]["escala"] == pytest.approx(summary["scales"]["Q1"])

    # CLI: detect com --pages 1 e depois detect completo
    cli_dir_p1 = tmp_path / "cli_p1"
    assert autofill_pdf.main(["detect", str(pdf_path), "--out-dir", str(cli_dir_p1), "--pages", "1"]) == 0
    slots_p1 = json.loads((cli_dir_p1 / "slots.json").read_text(encoding="utf-8"))
    assert len(slots_p1["regions"]) == 8
    assert (cli_dir_p1 / "annotated" / "page_01.png").is_file()
    assert not (cli_dir_p1 / "annotated" / "page_02.png").exists()

    cli_dir = tmp_path / "cli_all"
    assert autofill_pdf.main(["detect", str(pdf_path), "--out-dir", str(cli_dir)]) == 0
    slots_path = cli_dir / "slots.json"
    template_path = cli_dir / "answers_template.json"
    assert slots_path.is_file()
    assert template_path.is_file()
    template = json.loads(template_path.read_text(encoding="utf-8"))
    assert list(template.keys()) == [f"Q{i}" for i in range(1, 10)]

    # CLI: apply com --export-pdf a partir de slots.json
    answers_path = tmp_path / "respostas.json"
    answers_path.write_text(
        json.dumps({"Q1": "42", "Q9": "Texto manuscrito nas linhas pautadas."}, ensure_ascii=False),
        encoding="utf-8",
    )
    cli_hwpy = tmp_path / "cli_out.hwpy"
    cli_pdf = tmp_path / "cli_out.pdf"
    rc = autofill_pdf.main(
        [
            "apply",
            str(slots_path),
            "--answers",
            str(answers_path),
            "--profile",
            "demo",
            "--out",
            str(cli_hwpy),
            "--export-pdf",
            str(cli_pdf),
            "--base-dir",
            str(ROOT_DIR),
        ]
    )
    assert rc == 0
    assert cli_hwpy.is_file()
    assert cli_pdf.is_file()
    assert len(PdfReader(str(cli_pdf)).pages) == 2

    out_text = capsys.readouterr().out
    assert "overflow_ids" in out_text
