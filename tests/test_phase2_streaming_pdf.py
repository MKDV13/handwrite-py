"""Testes dedicados do Lote 2A: streaming de paginas, PDF binario sem ASCII85 e staging seguro."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import renderer as renderer_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import mm_to_pt, mm_to_px  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    iter_renderizar_paginas,
    renderizar_lista_pdf_regioes,
    renderizar_paginas,
    renderizar_texto,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _texto_multipagina(linhas: int = 135) -> str:
    return "\n".join(f"Linha {i:03d} de teste para streaming." for i in range(1, linhas + 1))


def _make_vector_pdf(path: Path, text: str = "VETOR_BASE_2A", num_pages: int = 1) -> Path:
    c = Canvas(str(path), pagesize=(mm_to_pt(210.0), mm_to_pt(297.0)))
    for idx in range(num_pages):
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 14)
        c.drawString(48, mm_to_pt(270.0), f"{text}_{idx + 1}")
        c.setStrokeColorRGB(0.25, 0.25, 0.25)
        c.rect(36, 36, mm_to_pt(210.0) - 72, mm_to_pt(297.0) - 96, stroke=1, fill=0)
        c.showPage()
    c.save()
    return path


def _encrypt_pdf(
    src_path: Path,
    dst_path: Path,
    *,
    user_password: str,
    owner_password: str,
) -> Path:
    reader = PdfReader(str(src_path))
    writer = PdfWriter(clone_from=reader)
    writer.encrypt(user_password=user_password, owner_password=owner_password)
    with dst_path.open("wb") as stream:
        writer.write(stream)
    return dst_path


def _collect_image_filters(page) -> list[object]:
    resources = page.get("/Resources")
    if resources is None:
        return []
    xobjects = resources.get_object().get("/XObject")
    if xobjects is None:
        return []
    filters: list[object] = []
    for ref in xobjects.get_object().values():
        obj = ref.get_object()
        if obj.get("/Subtype") == "/Image":
            filters.append(obj.get("/Filter"))
        elif obj.get("/Subtype") == "/Form":
            filters.extend(_collect_image_filters(obj))
    return filters


def _collect_image_widths(page) -> list[int]:
    resources = page.get("/Resources")
    if resources is None:
        return []
    xobjects = resources.get_object().get("/XObject")
    if xobjects is None:
        return []
    widths: list[int] = []
    for ref in xobjects.get_object().values():
        obj = ref.get_object()
        if obj.get("/Subtype") == "/Image":
            widths.append(int(obj["/Width"]))
    return widths


def _assert_pdf_opens_and_renders(pdf_path: Path, expected_pages: int | None = None) -> None:
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        assert len(doc) >= 1
        if expected_pages is not None:
            assert len(doc) == expected_pages
        page = doc[0]
        bmp = page.render(scale=0.5, fill_color=(255, 255, 255, 255))
        try:
            pil = bmp.to_pil().convert("RGB")
            try:
                assert pil.width > 100 and pil.height > 100
            finally:
                pil.close()
        finally:
            bmp.close()
            page.close()
    finally:
        doc.close()


def test_iter_renderizar_paginas_streaming_e_paridade(tmp_path: Path) -> None:
    texto = _texto_multipagina(120)

    # Validacao eager antes de consumir o gerador
    with pytest.raises(ValueError):
        iter_renderizar_paginas(texto="oi", glifos_dir=DEMO_DIR, escala=-1.0)

    gen = iter_renderizar_paginas(
        texto=texto,
        glifos_dir=DEMO_DIR,
        pauta=True,
        seed=42,
        modo_escaneado=True,
        ritmo_humano=True,
    )
    assert inspect.isgenerator(gen)

    streamed: list[np.ndarray] = []
    for pg in gen:
        try:
            streamed.append(np.asarray(pg.convert("RGB"), dtype=np.uint8).copy())
        finally:
            pg.close()

    assert len(streamed) >= 4

    list_pages, _ = renderizar_paginas(
        texto=texto,
        glifos_dir=DEMO_DIR,
        pauta=True,
        seed=42,
        modo_escaneado=True,
        ritmo_humano=True,
    )
    try:
        assert len(list_pages) == len(streamed)
        for arr_s, pg_l in zip(streamed, list_pages, strict=True):
            arr_l = np.asarray(pg_l.convert("RGB"), dtype=np.uint8)
            assert np.array_equal(arr_s, arr_l)
    finally:
        for pg in list_pages:
            pg.close()


def test_renderizar_texto_fecha_pagina_antes_da_proxima_e_salvar_pngs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    texto = _texto_multipagina(120)
    txt_file = tmp_path / "multi.txt"
    txt_file.write_text(texto, encoding="utf-8")

    orig_iter = renderer_mod.iter_renderizar_paginas
    open_pages = 0
    max_open = 0
    yielded = 0

    def _tracking_iter(*args, **kwargs):
        nonlocal open_pages, max_open, yielded
        for pg in orig_iter(*args, **kwargs):
            yielded += 1
            open_pages += 1
            max_open = max(max_open, open_pages)
            orig_close = pg.close
            closed_flag = False

            def _tracked_close(c=orig_close):
                nonlocal open_pages, closed_flag
                if not closed_flag:
                    closed_flag = True
                    open_pages -= 1
                return c()

            pg.close = _tracked_close  # type: ignore[method-assign]
            yield pg

    monkeypatch.setattr(renderer_mod, "iter_renderizar_paginas", _tracking_iter)

    # salvar_pngs=False -> somente PDF, zero PNGs
    dir_pdf_only = tmp_path / "pdf_only"
    pdf_only_path = dir_pdf_only / "doc.pdf"
    res_no_png = renderizar_texto(
        texto_path=txt_file,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_only_path,
        seed=7,
        salvar_pngs=False,
    )
    assert yielded >= 4
    assert max_open == 1
    assert open_pages == 0
    assert res_no_png["pngs"] == []
    assert res_no_png["num_paginas"] == yielded
    assert pdf_only_path.is_file()
    assert list(dir_pdf_only.glob("*.png")) == []

    # salvar_pngs=True -> PDF + todos os PNGs
    dir_with_png = tmp_path / "with_png"
    pdf_with_png_path = dir_with_png / "doc.pdf"
    res_png = renderizar_texto(
        texto_path=txt_file,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_with_png_path,
        seed=7,
        salvar_pngs=True,
    )
    assert len(res_png["pngs"]) == res_png["num_paginas"]
    assert len(list(dir_with_png.glob("*.png"))) == res_png["num_paginas"]
    for p in res_png["pngs"]:
        assert Path(p).is_file()

    # saida_path terminando em .png: 1 pagina usa nome direto; multipagina renomeia para _pagina_001.png
    single_out = tmp_path / "single" / "unico.png"
    res_single = renderizar_texto(
        segmentos=[("Uma pagina", "#141414")],
        glifos_dir=DEMO_DIR,
        saida_path=single_out,
        salvar_pngs=True,
    )
    assert res_single["num_paginas"] == 1
    assert res_single["pngs"] == [str(single_out)]
    assert single_out.is_file()
    assert single_out.with_suffix(".pdf").is_file()

    multi_png_out = tmp_path / "multi_png" / "caderno.png"
    res_multi_png = renderizar_texto(
        texto_path=txt_file,
        glifos_dir=DEMO_DIR,
        saida_path=multi_png_out,
        seed=7,
        salvar_pngs=True,
    )
    assert res_multi_png["num_paginas"] >= 4
    assert not multi_png_out.exists()
    assert Path(res_multi_png["pngs"][0]).name == "caderno_pagina_001.png"
    assert Path(res_multi_png["pngs"][0]).is_file()


def test_renderer_zero_ascii85_e_filtros_por_qualidade(tmp_path: Path) -> None:
    segs = [("Teste de filtro PDF binario.", "#1A1A1A")]

    # 1. modo_escaneado=True -> DCTDecode sem ASCII85
    pdf_scan = tmp_path / "cont_scan.pdf"
    renderizar_texto(
        segmentos=segs,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_scan,
        modo_escaneado=True,
        export_quality="lossless",
        seed=1,
        salvar_pngs=False,
    )
    assert b"ASCII85" not in pdf_scan.read_bytes()
    filters_scan = _collect_image_filters(PdfReader(str(pdf_scan)).pages[0])
    assert filters_scan and all(f == "/DCTDecode" for f in filters_scan)
    _assert_pdf_opens_and_renders(pdf_scan, 1)

    # 2. standard_300 nao-escaneado -> DCTDecode sem ASCII85
    pdf_std = tmp_path / "cont_std300.pdf"
    renderizar_texto(
        segmentos=segs,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_std,
        modo_escaneado=False,
        export_quality="standard_300",
        seed=1,
        salvar_pngs=False,
    )
    assert b"ASCII85" not in pdf_std.read_bytes()
    filters_std = _collect_image_filters(PdfReader(str(pdf_std)).pages[0])
    assert filters_std and all(f == "/DCTDecode" for f in filters_std)
    _assert_pdf_opens_and_renders(pdf_std, 1)

    # 3. lossless nao-escaneado -> FlateDecode sem ASCII85
    pdf_ll = tmp_path / "cont_lossless.pdf"
    renderizar_texto(
        segmentos=segs,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_ll,
        modo_escaneado=False,
        export_quality="lossless",
        seed=1,
        salvar_pngs=False,
    )
    assert b"ASCII85" not in pdf_ll.read_bytes()
    filters_ll = _collect_image_filters(PdfReader(str(pdf_ll)).pages[0])
    assert filters_ll and all(f == "/FlateDecode" for f in filters_ll)
    _assert_pdf_opens_and_renders(pdf_ll, 1)

    # 4. web -> DCTDecode em ~200 DPI sem ASCII85
    pdf_web = tmp_path / "cont_web.pdf"
    renderizar_texto(
        segmentos=segs,
        glifos_dir=DEMO_DIR,
        saida_path=pdf_web,
        modo_escaneado=False,
        export_quality="web",
        seed=1,
        salvar_pngs=False,
    )
    assert b"ASCII85" not in pdf_web.read_bytes()
    page_web = PdfReader(str(pdf_web)).pages[0]
    filters_web = _collect_image_filters(page_web)
    assert filters_web and all(f == "/DCTDecode" for f in filters_web)
    assert abs(_collect_image_widths(page_web)[0] - mm_to_px(210.0, 200)) <= 2
    _assert_pdf_opens_and_renders(pdf_web, 1)


def test_pdf_regions_zero_ascii85_e_filtros(tmp_path: Path) -> None:
    src_pdf = _make_vector_pdf(tmp_path / "src.pdf")
    reg = [
        {
            "id": "r1",
            "page": 0,
            "x": 0.15,
            "y": 0.2,
            "w": 0.7,
            "h": 0.2,
            "text": "Resposta binaria",
        }
    ]

    # Caminho A: lossless com regiao manuscrita -> sem ASCII85
    out_a = tmp_path / "reg_lossless.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        export_quality="lossless",
        saida_pdf=out_a,
        retornar_paginas=False,
        seed=3,
    )
    assert b"ASCII85" not in out_a.read_bytes()
    _assert_pdf_opens_and_renders(out_a, 1)

    # Caminho B: standard_300 -> DCTDecode sem ASCII85
    out_std = tmp_path / "reg_std300.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        export_quality="standard_300",
        dpi=300,
        saida_pdf=out_std,
        retornar_paginas=False,
        seed=3,
    )
    assert b"ASCII85" not in out_std.read_bytes()
    f_std = _collect_image_filters(PdfReader(str(out_std)).pages[0])
    assert f_std and all(f == "/DCTDecode" for f in f_std)
    _assert_pdf_opens_and_renders(out_std, 1)

    # Caminho B: full_page escaneado -> DCTDecode sem ASCII85
    out_scan = tmp_path / "reg_full_scan.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=reg,
        dir_glifos=DEMO_DIR,
        modo_escaneado=True,
        scan_effect_scope="full_page",
        export_quality="lossless",
        dpi=150,
        saida_pdf=out_scan,
        retornar_paginas=False,
        seed=3,
    )
    assert b"ASCII85" not in out_scan.read_bytes()
    f_scan = _collect_image_filters(PdfReader(str(out_scan)).pages[0])
    assert f_scan and all(f == "/DCTDecode" for f in f_scan)
    _assert_pdf_opens_and_renders(out_scan, 1)

    # Caminho B: print_600 nao-escaneado -> FlateDecode sem ASCII85
    out_600 = tmp_path / "reg_print600.pdf"
    renderizar_lista_pdf_regioes(
        documento=src_pdf,
        regioes=[],
        dir_glifos=DEMO_DIR,
        modo_escaneado=False,
        export_quality="print_600",
        dpi=150,
        saida_pdf=out_600,
        retornar_paginas=False,
    )
    assert b"ASCII85" not in out_600.read_bytes()
    f_600 = _collect_image_filters(PdfReader(str(out_600)).pages[0])
    assert f_600 and all(f == "/FlateDecode" for f in f_600)
    _assert_pdf_opens_and_renders(out_600, 1)


def test_pdf_regions_owner_password_decrypt_e_user_password_rejeitado(
    tmp_path: Path,
) -> None:
    base_pdf = _make_vector_pdf(tmp_path / "base_pw.pdf", text="OWNER_OK")
    owner_pdf = _encrypt_pdf(
        base_pdf,
        tmp_path / "owner_only.pdf",
        user_password="",
        owner_password="secret_owner_password",
    )
    locked_pdf = _encrypt_pdf(
        base_pdf,
        tmp_path / "user_locked.pdf",
        user_password="locked_user_password",
        owner_password="secret_owner_password",
    )

    out_pdf = tmp_path / "owner_exported.pdf"
    res = renderizar_lista_pdf_regioes(
        documento=owner_pdf,
        regioes=[
            {
                "id": "q1",
                "page": 0,
                "x": 0.15,
                "y": 0.25,
                "w": 0.7,
                "h": 0.2,
                "text": "Texto liberado",
            }
        ],
        dir_glifos=DEMO_DIR,
        export_quality="lossless",
        saida_pdf=out_pdf,
        retornar_paginas=False,
        seed=9,
    )
    assert res["pdf"] == str(out_pdf)
    assert out_pdf.is_file()
    assert "OWNER_OK_1" in PdfReader(str(out_pdf)).pages[0].extract_text()
    _assert_pdf_opens_and_renders(out_pdf, 1)

    with pytest.raises(ValueError, match="senha"):
        renderizar_lista_pdf_regioes(
            documento=locked_pdf,
            regioes=[],
            dir_glifos=DEMO_DIR,
            export_quality="lossless",
            saida_pdf=tmp_path / "locked_out.pdf",
            retornar_paginas=False,
        )


def test_export_images_folder_staging_tmp_sucesso_e_falha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    payload_cont = {
        "mode": "continuous",
        "profile": "demo",
        "texto": _texto_multipagina(120),
        "pauta": True,
        "modo_escaneado": False,
        "seed": 11,
    }

    # Sucesso no modo continuo
    out_cont = tmp_path / "imgs_cont"
    res_ok = bridge.export_images_folder(payload_cont, output_dir=str(out_cont))
    assert res_ok["ok"] is True
    assert res_ok["num_pages"] >= 4
    assert list(out_cont.glob("*.tmp")) == []
    assert len(list(out_cont.glob("*.png"))) == res_ok["num_pages"]
    for fpath in res_ok["files"]:
        with Image.open(fpath) as im:
            assert im.format == "PNG"

    # Sucesso no modo pdf_regions
    src_pdf = _make_vector_pdf(tmp_path / "reg_2p.pdf", num_pages=2)
    assert bridge.load_pdf_regions_document(str(src_pdf))["ok"] is True
    out_reg = tmp_path / "imgs_reg"
    res_reg = bridge.export_images_folder(
        {"mode": "pdf_regions", "profile": "demo", "regions": [], "export_quality": "web"},
        output_dir=str(out_reg),
    )
    assert res_reg["ok"] is True
    assert res_reg["num_pages"] == 2
    assert list(out_reg.glob("*.tmp")) == []
    assert len(list(out_reg.glob("*.png"))) == 2

    # Falha simulada na 2a pagina: grava bytes parciais no .tmp e lanca OSError
    out_fail = tmp_path / "imgs_fail"
    orig_save = Image.Image.save
    save_calls = 0

    def _fail_on_second(self, fp, *args, **kwargs):
        nonlocal save_calls
        save_calls += 1
        if save_calls == 2 and isinstance(fp, (str, Path)):
            Path(fp).write_bytes(b"partial-corrupt")
            raise OSError("disco cheio simulado")
        return orig_save(self, fp, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", _fail_on_second)
    res_fail = bridge.export_images_folder(payload_cont, output_dir=str(out_fail))
    assert res_fail["ok"] is False
    assert "disco cheio" in str(res_fail["error"])
    assert list(out_fail.glob("*.tmp")) == []
    assert list(out_fail.glob("*.png")) == []


def test_bridge_export_pdf_sem_lixo_png(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    # 1. Continuo normal
    dir_norm = tmp_path / "exp_norm"
    pdf_norm = dir_norm / "saida.pdf"
    r_norm = bridge.export_pdf(
        {
            "mode": "continuous",
            "profile": "demo",
            "texto": _texto_multipagina(120),
            "modo_escaneado": False,
            "seed": 5,
        },
        output_path=str(pdf_norm),
    )
    assert r_norm["ok"] is True
    assert r_norm["pngs"] == []
    assert r_norm["num_pages"] >= 4
    assert [p.name for p in dir_norm.iterdir()] == ["saida.pdf"]

    # 2. Continuo booklet
    dir_book = tmp_path / "exp_booklet"
    pdf_book = dir_book / "livreto.pdf"
    r_book = bridge.export_pdf(
        {
            "mode": "continuous",
            "profile": "demo",
            "texto": "Pagina de livreto sem PNG.",
            "modo_escaneado": False,
            "booklet_mode": True,
            "seed": 5,
        },
        output_path=str(pdf_book),
    )
    assert r_book["ok"] is True
    assert r_book["pngs"] == []
    assert [p.name for p in dir_book.iterdir()] == ["livreto.pdf"]

    # 3. PDF Regions
    src_pdf = _make_vector_pdf(tmp_path / "src_reg_exp.pdf")
    assert bridge.load_pdf_regions_document(str(src_pdf))["ok"] is True
    dir_reg = tmp_path / "exp_reg"
    pdf_reg = dir_reg / "regioes.pdf"
    r_reg = bridge.export_pdf(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": [],
            "export_quality": "lossless",
        },
        output_path=str(pdf_reg),
    )
    assert r_reg["ok"] is True
    assert r_reg["pngs"] == []
    assert [p.name for p in dir_reg.iterdir()] == ["regioes.pdf"]
