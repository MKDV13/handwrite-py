"""Testes do Bloco 5: preenchimento de listas em PDF por regioes."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import numpy as np
import pypdfium2
import pytest
from pypdf import PdfReader, PdfWriter
from _i18n_helper import _extract_i18n_dictionaries
from PIL import Image, ImageDraw
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import (  # noqa: E402
    _ler_paginas_pdf,
    anexar_arquivos_ao_pdf,
    detectar_pautas_regiao,
    inspecionar_documento_paginas,
    reordenar_pagina_pdf,
    rasterizar_pagina_documento,
    remover_pagina_pdf,
)
from handwrite.projects import (  # noqa: E402
    load_project,
    normalizar_regiao,
    normalizar_regioes,
    save_project,
)
from handwrite.renderer import renderizar_lista_pdf_regioes  # noqa: E402


def _criar_pdf_multipagina(
    destino: Path,
    *,
    num_paginas: int = 3,
    com_pautas_pag0: bool = False,
) -> Path:
    """Cria PDF A4 sintetico com enunciados impressos e opcionalmente linhas pautadas."""
    pdf_canvas = canvas.Canvas(
        str(destino), pagesize=(595.28, 841.89), pageCompression=1
    )
    for idx in range(num_paginas):
        pdf_canvas.setFont("Helvetica", 14)
        pdf_canvas.setFillColorRGB(0, 0, 0)
        pdf_canvas.drawString(
            60, 841.89 - 72, f"Exercicio {idx + 1}: Responda no quadro abaixo."
        )
        # Borda cinza bem clara ao redor da area de resposta (apenas na pagina 0 se pautada)
        if idx == 0 and com_pautas_pag0:
            pdf_canvas.setStrokeColor(Color(0.65, 0.72, 0.80))
            pdf_canvas.setLineWidth(0.9)
            for y_line in range(220, 420, 28):
                pdf_canvas.line(70, 841.89 - y_line, 525, 841.89 - y_line)
        pdf_canvas.showPage()
    pdf_canvas.save()
    return destino


def _criar_imagem_lista(destino: Path, size: tuple[int, int] = (1200, 1600)) -> Path:
    im = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([80, 60, size[0] - 80, 140], outline=(30, 30, 30), width=4)
    im.save(destino, format="PNG")
    return destino


def test_inspecao_multipagina_imagem_validacao_e_preservacao_paginas(
    tmp_path: Path,
) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    pdf_path = _criar_pdf_multipagina(tmp_path / "lista_3p.pdf", num_paginas=3)
    img_path = _criar_imagem_lista(tmp_path / "folha_unica.png")

    # 1. Inspecao de PDF multipagina e imagem unica
    info_pdf = inspecionar_documento_paginas(pdf_path)
    assert info_pdf["is_pdf"] is True
    assert info_pdf["page_count"] == 3
    assert len(info_pdf["pages"]) == 3
    assert info_pdf["pages"][0]["width_px_300"] > 2000

    info_img = inspecionar_documento_paginas(img_path)
    assert info_img["is_pdf"] is False
    assert info_img["page_count"] == 1
    assert info_img["pages"][0]["width_px_300"] == 1200
    assert info_img["pages"][0]["height_px_300"] == 1600

    # Validacao de bytes e erros
    info_bytes = inspecionar_documento_paginas(
        pdf_path.read_bytes(), filename="lista.pdf"
    )
    assert info_bytes["page_count"] == 3

    with pytest.raises(FileNotFoundError):
        inspecionar_documento_paginas(tmp_path / "nao_existe.pdf")
    with pytest.raises(ValueError):
        inspecionar_documento_paginas(b"", filename="vazio.pdf")
    with pytest.raises(ValueError):
        inspecionar_documento_paginas(b"abc", filename="script.exe")
    with pytest.raises(ValueError):
        inspecionar_documento_paginas(pdf_path, max_bytes=10)

    # 2. Validacao e clamping de coordenadas normalizadas
    clamped = normalizar_regiao(
        {
            "id": "q1_ok",
            "label": "Q1",
            "page": 0,
            "x": -0.2,
            "y": 0.9,
            "w": 1.5,
            "h": 0.5,
            "text": "abc",
            "cor_hex": "#1d4ed8",
            "escala": 0.7,
            "espacamento_linha_mm": 7.0,
        }
    )
    assert clamped["x"] == 0.0
    assert clamped["y"] == pytest.approx(0.9)
    assert clamped["x"] + clamped["w"] <= 1.0
    assert clamped["y"] + clamped["h"] <= 1.0
    assert clamped["cor_hex"] == "#1D4ED8"

    for bad_reg in (
        {"id": "../evil", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
        {"id": "q_neg", "page": -1, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
        {"id": "q_zero_w", "x": 0.1, "y": 0.1, "w": 0.0, "h": 0.2},
        {"id": "q_zero_h", "x": 0.1, "y": 0.1, "w": 0.2, "h": -0.1},
        {"id": "q_bad_hex", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "cor_hex": "azul"},
        {"id": "q_nan", "x": float("nan"), "y": 0.1, "w": 0.2, "h": 0.2},
    ):
        with pytest.raises(ValueError):
            normalizar_regiao(bad_reg)

    with pytest.raises(ValueError):
        normalizar_regioes(
            [
                {"id": "dup", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
                {"id": "dup", "x": 0.4, "y": 0.4, "w": 0.2, "h": 0.2},
            ]
        )

    # 3. Exportacao preserva todas as paginas (inclusive pagina 1 sem regioes)
    out_pdf = tmp_path / "lista_preenchida.pdf"
    res = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[
            {
                "id": "r_p0",
                "label": "Q1",
                "page": 0,
                "x": 0.1,
                "y": 0.2,
                "w": 0.8,
                "h": 0.25,
                "text": "Resposta pagina 1",
            },
            {
                "id": "r_p2",
                "label": "Q3",
                "page": 2,
                "x": 0.1,
                "y": 0.2,
                "w": 0.8,
                "h": 0.25,
                "text": "Resposta pagina 3",
            },
        ],
        dir_glifos=demo_dir,
        seed=42,
        modo_escaneado=False,
        dpi=120,
        saida_pdf=out_pdf,
    )
    assert out_pdf.is_file()
    assert res["page_count"] == 3
    assert len(PdfReader(str(out_pdf)).pages) == 3

    # Pagina 1 (sem regioes) permanece identica a pagina original rasterizada
    orig_p1, _, _ = rasterizar_pagina_documento(pdf_path, page_index=1, dpi=120)
    assert np.array_equal(np.asarray(res["pages"][1]), np.asarray(orig_p1))
    orig_p1.close()
    for pg in res["pages"]:
        pg.close()


def test_renderizar_lista_pdf_regioes_imagem_e_pdf_protegido(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    image_path = _criar_imagem_lista(tmp_path / "lista.png", size=(600, 800))
    image_result = renderizar_lista_pdf_regioes(
        documento=image_path,
        regioes=[
            {
                "id": "imagem_r1",
                "page": 0,
                "x": 0.1,
                "y": 0.2,
                "w": 0.8,
                "h": 0.3,
                "text": "Resposta em imagem",
            }
        ],
        dir_glifos=demo_dir,
        dpi=96,
    )
    assert image_result["page_count"] == 1
    assert len(image_result["pages"]) == 1
    assert image_result["regions_meta"][0]["id"] == "imagem_r1"
    for page in image_result["pages"]:
        page.close()

    protected_path = tmp_path / "protegido.pdf"
    protected = PdfWriter()
    protected.add_blank_page(width=595.28, height=841.89)
    protected.encrypt(
        user_password="user-secret",
        owner_password="owner-secret",
        algorithm="RC4-128",
    )
    with protected_path.open("wb") as stream:
        protected.write(stream)
    with pytest.raises(ValueError, match="protegido por senha"):
        renderizar_lista_pdf_regioes(
            documento=protected_path,
            regioes=[],
            dir_glifos=demo_dir,
        )


def test_pdf_com_senha_de_owner_vazia_em_operacoes_de_paginas(
    tmp_path: Path,
) -> None:
    protected_path = tmp_path / "owner_only.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595.28, height=841.89)
    writer.add_blank_page(width=595.28, height=841.89)
    writer.encrypt(user_password="", owner_password="owner_secret")
    with protected_path.open("wb") as stream:
        writer.write(stream)

    with protected_path.open("rb") as stream:
        _, pages = _ler_paginas_pdf(stream, protected_path.name)
        assert len(pages) == 2

    moved_path = tmp_path / "moved.pdf"
    reordenar_pagina_pdf(protected_path, 0, 1, moved_path)
    assert len(PdfReader(str(moved_path)).pages) == 2

    removed_path = tmp_path / "removed.pdf"
    remover_pagina_pdf(protected_path, 1, removed_path)
    assert len(PdfReader(str(removed_path)).pages) == 1

    attachment_path = _criar_pdf_multipagina(
        tmp_path / "attachment.pdf", num_paginas=1
    )
    appended_path = tmp_path / "appended.pdf"
    anexar_arquivos_ao_pdf(
        protected_path, [attachment_path], appended_path
    )
    assert len(PdfReader(str(appended_path)).pages) == 3

    user_protected = PdfWriter()
    user_protected.add_blank_page(width=595.28, height=841.89)
    user_protected.encrypt(
        user_password="segredo", owner_password="owner_secret"
    )
    user_protected_path = tmp_path / "user_protected.pdf"
    with user_protected_path.open("wb") as stream:
        user_protected.write(stream)
    with user_protected_path.open("rb") as stream:
        with pytest.raises(ValueError, match="protegido por senha"):
            _ler_paginas_pdf(stream, user_protected_path.name)


def test_clipping_estrito_destaques_latex_e_deteccao_pautas(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    pdf_path = _criar_pdf_multipagina(
        tmp_path / "lista_pautada.pdf", num_paginas=1, com_pautas_pag0=True
    )

    # Deteccao de pautas dentro de recorte pautado vs area em branco
    base_rgb, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=150)
    pw, ph = base_rgb.size
    crop_pauta = base_rgb.crop(
        (int(pw * 0.12), int(ph * 0.24), int(pw * 0.88), int(ph * 0.52))
    )
    linhas_det = detectar_pautas_regiao(crop_pauta, line_height_fallback=40.0)
    assert len(linhas_det) >= 4
    crop_pauta.close()

    crop_branco = base_rgb.crop(
        (int(pw * 0.12), int(ph * 0.65), int(pw * 0.88), int(ph * 0.90))
    )
    assert detectar_pautas_regiao(crop_branco, line_height_fallback=40.0) == []
    crop_branco.close()

    # Renderiza texto + LaTeX (\frac, \boxed) + destaques ([hl], [u], [s]) em caixa delimitada
    reg = {
        "id": "r_rich",
        "label": "Q1",
        "page": 0,
        "x": 0.12,
        "y": 0.25,
        "w": 0.72,
        "h": 0.22,
        "text": (
            "[hl]Solucao:[/hl] [cor=#1D4ED8][u]resultado importante[/u][/cor] "
            "[cor=#B91C1C][s]erro[/s][/cor]\n"
            "$$\\boxed{\\frac{x + 1}{2} = 5}$$\n"
            "Linha extra para garantir preenchimento denso e clipping se passar da borda."
        ),
    }
    res = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[reg],
        dir_glifos=demo_dir,
        escala=0.65,
        seed=17,
        usar_latex=True,
        ritmo_humano=True,
        micro_variacao=0.6,
        modo_escaneado=False,
        dpi=150,
    )
    rendered = res["pages"][0]
    arr_orig = np.asarray(base_rgb, dtype=np.int16)
    arr_ren = np.asarray(rendered, dtype=np.int16)
    x0, y0, x1, y1 = res["regions_meta"][0]["bbox_px"]

    # 1. Zero tinta vazando para fora da bounding box da regiao!
    outside_mask = np.ones((ph, pw), dtype=bool)
    outside_mask[y0:y1, x0:x1] = False
    assert np.array_equal(arr_ren[outside_mask], arr_orig[outside_mask])

    # 2. Tinta manuscrita, marca-texto amarelo, azul e vermelho presentes DENTRO da caixa
    inside_ren = arr_ren[y0:y1, x0:x1]
    inside_orig = arr_orig[y0:y1, x0:x1]
    diff_inside = np.abs(inside_ren - inside_orig).max(axis=2) > 20
    assert int(np.count_nonzero(diff_inside)) > 2500

    hl_inside = (
        (inside_ren[:, :, 0] > 215)
        & (inside_ren[:, :, 1] > 200)
        & (inside_ren[:, :, 2] < 185)
    )
    assert int(np.count_nonzero(hl_inside)) > 300

    blue_inside = (inside_ren[:, :, 2] > 160) & (inside_ren[:, :, 0] < 100)
    assert int(np.count_nonzero(blue_inside)) > 150

    red_inside = (inside_ren[:, :, 0] > 150) & (inside_ren[:, :, 2] < 100)
    assert int(np.count_nonzero(red_inside)) > 100

    base_rgb.close()
    rendered.close()


def test_deteccao_overflow_real(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    pdf_path = _criar_pdf_multipagina(tmp_path / "lista_overflow.pdf", num_paginas=1)

    res = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[
            {
                "id": "cabe",
                "label": "Q1",
                "page": 0,
                "x": 0.1,
                "y": 0.15,
                "w": 0.8,
                "h": 0.25,
                "text": "x = 42",
                "escala": 0.55,
            },
            {
                "id": "estoura",
                "label": "Q2",
                "page": 0,
                "x": 0.1,
                "y": 0.55,
                "w": 0.5,
                "h": 0.05,
                "text": "\n".join(
                    [f"Linha de texto bem extensa numero {i}" for i in range(1, 8)]
                ),
                "escala": 0.72,
            },
        ],
        dir_glifos=demo_dir,
        seed=9,
        modo_escaneado=False,
        dpi=120,
    )
    meta_by_id = {m["id"]: m for m in res["regions_meta"]}
    assert meta_by_id["cabe"]["overflow"] is False
    assert meta_by_id["estoura"]["overflow"] is True
    assert res["overflow_ids"] == ["estoura"]
    for pg in res["pages"]:
        pg.close()


def test_consistencia_dpi_determinismo_seed_e_modo_escaneado(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    pdf_path = _criar_pdf_multipagina(tmp_path / "lista_det.pdf", num_paginas=1)
    regioes = [
        {
            "id": "q1",
            "label": "Q1",
            "page": 0,
            "x": 0.15,
            "y": 0.25,
            "w": 0.70,
            "h": 0.30,
            "text": "Teste deterministico: $$\\frac{a}{b} + \\sqrt{x}$$",
        }
    ]

    # 1. Consistencia proporcional entre DPI de previa (120) e exportacao (300)
    r_prev = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=101,
        dpi=120,
        modo_escaneado=False,
    )
    r_exp = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=101,
        dpi=300,
        modo_escaneado=False,
    )
    assert r_prev["overflow_ids"] == r_exp["overflow_ids"]

    orig_prev, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=120)
    orig_exp, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=300)
    diff_prev = np.abs(
        np.asarray(r_prev["pages"][0], dtype=np.int16)
        - np.asarray(orig_prev, dtype=np.int16)
    ).max(axis=2) > 20
    diff_exp = np.abs(
        np.asarray(r_exp["pages"][0], dtype=np.int16)
        - np.asarray(orig_exp, dtype=np.int16)
    ).max(axis=2) > 20

    yp, xp = np.nonzero(diff_prev)
    ye, xe = np.nonzero(diff_exp)
    assert len(xp) > 100 and len(xe) > 400
    assert abs((xp.mean() / r_prev["pages"][0].width) - (xe.mean() / r_exp["pages"][0].width)) < 0.02
    assert abs((yp.mean() / r_prev["pages"][0].height) - (ye.mean() / r_exp["pages"][0].height)) < 0.02

    # 2. Determinismo por seed + micro_variacao + modo_escaneado=True
    r_sc1 = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=777,
        micro_variacao=0.7,
        modo_escaneado=True,
        dpi=120,
    )
    r_sc2 = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=777,
        micro_variacao=0.7,
        modo_escaneado=True,
        dpi=120,
    )
    r_sc_diff = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=888,
        micro_variacao=0.7,
        modo_escaneado=True,
        dpi=120,
    )
    assert np.array_equal(np.asarray(r_sc1["pages"][0]), np.asarray(r_sc2["pages"][0]))
    assert not np.array_equal(
        np.asarray(r_sc1["pages"][0]), np.asarray(r_sc_diff["pages"][0])
    )

    # micro_variacao=0.0 vs 1.0 gera diferenca real
    r_m0 = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=55,
        micro_variacao=0.0,
        modo_escaneado=False,
        dpi=150,
    )
    r_m1 = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=55,
        micro_variacao=1.0,
        modo_escaneado=False,
        dpi=150,
    )
    assert not np.array_equal(np.asarray(r_m0["pages"][0]), np.asarray(r_m1["pages"][0]))

    for img in (
        orig_prev,
        orig_exp,
        r_prev["pages"][0],
        r_exp["pages"][0],
        r_sc1["pages"][0],
        r_sc2["pages"][0],
        r_sc_diff["pages"][0],
        r_m0["pages"][0],
        r_m1["pages"][0],
    ):
        img.close()


def test_hwpy_roundtrip_bridge_i18n_e_contratos_ui(tmp_path: Path) -> None:
    pdf_path = _criar_pdf_multipagina(tmp_path / "lista_bridge.pdf", num_paginas=2)
    raw_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")

    # 1. Retrocompatibilidade de .hwpy antigo
    legacy_path = tmp_path / "antigo.hwpy"
    legacy_path.write_text(
        json.dumps({"schema_version": "1.0", "segments": [["Texto legado", "#141414"]]}),
        encoding="utf-8",
    )
    loaded_legacy = load_project(legacy_path)
    assert loaded_legacy["mode"] == "continuous"
    assert loaded_legacy["regions"] == []
    assert loaded_legacy["pdf_document"] is None

    # 2. Round-trip .hwpy com regioes e pdf_document embutido
    reg_payload = [
        {
            "id": "r_1",
            "label": "Q1",
            "page": 0,
            "x": 0.1,
            "y": 0.2,
            "w": 0.8,
            "h": 0.2,
            "text": "[hl]Resposta 1[/hl]",
            "cor_hex": "#1D4ED8",
            "escala": 0.65,
            "espacamento_linha_mm": 7.0,
        },
        {
            "id": "r_2",
            "label": "Q2",
            "page": 1,
            "x": 0.12,
            "y": 0.3,
            "w": 0.7,
            "h": 0.25,
            "text": "Resposta 2",
        },
    ]
    saved_path = save_project(
        tmp_path / "lista_proj.hwpy",
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": reg_payload,
            "pdf_document": {
                "name": pdf_path.name,
                "path": str(pdf_path),
                "is_pdf": True,
                "page_count": 2,
                "data_b64": raw_b64,
            },
        },
    )
    loaded = load_project(saved_path)
    assert loaded["mode"] == "pdf_regions"
    assert len(loaded["regions"]) == 2
    assert loaded["regions"][0]["cor_hex"] == "#1D4ED8"
    assert loaded["pdf_document"]["page_count"] == 2
    assert loaded["pdf_document"]["data_b64"] == raw_b64

    # 3. HandwriteBridge: todos os novos endpoints
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    pick_cancel = bridge.pick_pdf_regions_document()
    assert pick_cancel["ok"] is True and pick_cancel["cancelled"] is True

    loaded_doc = bridge.load_pdf_regions_document(str(pdf_path))
    assert loaded_doc["ok"] is True
    assert loaded_doc["document"]["page_count"] == 2
    assert loaded_doc["page_image"].startswith("data:image/jpeg;base64,")

    page1 = bridge.get_pdf_regions_page(1)
    assert page1["ok"] is True
    assert page1["page_index"] == 1
    assert page1["page_count"] == 2

    preview = bridge.render_pdf_regions_preview(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "page_index": 0,
            "regions": reg_payload,
            "seed": 42,
            "modo_escaneado": False,
        }
    )
    assert preview["ok"] is True
    assert preview["page_image"].startswith("data:image/jpeg;base64,")
    assert preview["overflow_ids"] == []

    exported_pdf = tmp_path / "bridge_lista_out.pdf"
    exp = bridge.export_pdf(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": reg_payload,
            "seed": 42,
            "modo_escaneado": False,
        },
        output_path=str(exported_pdf),
    )
    assert exp["ok"] is True
    assert exp["num_pages"] == 2
    assert exported_pdf.is_file() and exported_pdf.read_bytes().startswith(b"%PDF")

    # save_project + load_project via bridge hidrata pdf_document_info
    bridge_hwpy = tmp_path / "bridge_regions.hwpy"
    sr = bridge.save_project(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": reg_payload,
        },
        path=str(bridge_hwpy),
    )
    assert sr["ok"] is True

    bridge2 = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    lr = bridge2.load_project(str(bridge_hwpy))
    assert lr["ok"] is True
    assert lr["state"]["mode"] == "pdf_regions"
    assert lr["pdf_document_info"]["missing"] is False
    assert lr["pdf_document_info"]["document"]["page_count"] == 2

    # Upload via base64 usa temp gerenciado limpo em _cleanup_dropped_temp_files
    b64_doc = bridge2.load_pdf_regions_document_base64("drop_lista.pdf", raw_b64)
    assert b64_doc["ok"] is True
    assert b64_doc["document"]["page_count"] == 2
    tmp_root = bridge2._drop_temp_dir
    assert tmp_root is not None and tmp_root.is_dir()
    bridge2._cleanup_dropped_temp_files()
    assert not tmp_root.exists()

    # 4. Paridade i18n nos 5 idiomas (pt-BR, en, es, ru, fr)
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    base_keys = set(dicts["pt-BR"].keys())
    required_keys = (
        "write.modeContinuous",
        "write.modePdfRegions",
        "regions.loadDoc",
        "regions.listTitle",
        "regions.duplicate",
        "regions.delete",
        "regions.overflowBadge",
        "regions.overflowAlert",
        "regions.toggleBoxesHide",
        "regions.toggleBoxesShow",
        "toast.pdfDocLoaded",
        "toast.pdfRegionsNeedDoc",
        "toast.pdfExportedOverflow",
        "dnd.overlayHintPdfRegions",
    )
    for lang in ("pt-BR", "en", "es", "ru", "fr"):
        assert set(dicts[lang].keys()) == base_keys
        for k in required_keys:
            assert dicts[lang][k].strip() != ""

    # 5. Contratos UI: zero <input type="file"> e zero Promise.all
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'type="file"' not in html.lower()
    assert 'id="btn-mode-continuous"' in html
    assert 'id="btn-mode-pdf-regions"' in html
    assert 'id="regions-editor-pane"' in html
    assert 'id="regions-overlay"' in html

    for js_rel in ("ui/js/app.js", "ui/js/pdf_regions.js"):
        js_text = (ROOT_DIR / js_rel).read_text(encoding="utf-8")
        assert "Promise.all" not in js_text


def test_lote2_isolamento_sessao_pdf_regions_continuous_e_concorrencia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import atexit
    from concurrent.futures import ThreadPoolExecutor
    from handwrite import bridge as bridge_mod

    pdf_path = _criar_pdf_multipagina(tmp_path / "lista_iso.pdf", num_paginas=2)
    raw_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
    bad_b64 = base64.b64encode(b"nao-eh-pdf").decode("ascii")

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    assert "figure" in bridge._drop_batches_by_kind

    # 1. Falha ao carregar base64 invalido nao apaga documento/temp anterior
    ok_doc = bridge.load_pdf_regions_document_base64("valido.pdf", raw_b64)
    assert ok_doc["ok"] is True
    prev_doc_path = Path(ok_doc["document"]["path"])
    assert prev_doc_path.is_file()

    bad_doc = bridge.load_pdf_regions_document_base64("corrompido.pdf", bad_b64)
    assert bad_doc["ok"] is False
    assert prev_doc_path.is_file()
    assert bridge._pdf_region_doc_path == prev_doc_path
    assert len(bridge._drop_batches_by_kind["pdf_list"]) == 1

    # 2. save_project em modo continuous nao persiste pdf_document temporario pendente
    cont_path = tmp_path / "cont_save.hwpy"
    sr = bridge.save_project(
        {
            "mode": "continuous",
            "profile": "demo",
            "segments": [["Oi", "#141414"]],
            "pdf_document": {"name": "tmp.pdf", "path": str(prev_doc_path)},
        },
        path=str(cont_path),
    )
    assert sr["ok"] is True
    saved_cont = json.loads(cont_path.read_text(encoding="utf-8"))
    assert saved_cont["pdf_document"] is None

    # 3. load_project continuous limpa lotes pdf_list e reseta estado de pdf_regions
    lr_cont = bridge.load_project(str(cont_path))
    assert lr_cont["ok"] is True
    assert bridge._pdf_region_doc_path is None
    assert bridge._pdf_region_doc_meta is None
    assert bridge._drop_batches_by_kind["pdf_list"] == []
    assert not prev_doc_path.exists()

    # 4. Falha em _hydrate_pdf_document_from_project nao altera self._figures
    fig_path = tmp_path / "fig_keep.png"
    Image.new("RGB", (64, 64), (20, 80, 180)).save(fig_path, format="PNG")
    fig_b64 = base64.b64encode(fig_path.read_bytes()).decode("ascii")
    att = bridge.attach_figure_base64("fig_keep.png", fig_b64)
    assert att["ok"] is True
    figs_antes = dict(bridge._figures)

    def _boom_hydrate(_state):
        raise RuntimeError("falha de hidratacao")

    monkeypatch.setattr(bridge, "_hydrate_pdf_document_from_project", _boom_hydrate)
    res_lp_fail = bridge.load_project(str(cont_path))
    assert res_lp_fail["ok"] is False
    assert bridge._figures == figs_antes

    proj_b64 = base64.b64encode(cont_path.read_bytes()).decode("ascii")
    res_dp_fail = bridge.receive_dropped_project("cont.hwpy", proj_b64)
    assert res_dp_fail["ok"] is False
    assert bridge._figures == figs_antes
    monkeypatch.undo()

    # 5. render_preview fecha imagens mesmo quando ocorre erro ao codificar
    closed_flags: list[bool] = []

    class _TrackedImage:
        width = 200
        height = 200

        def convert(self, mode: str):
            return self

        def save(self, *args, **kwargs):
            raise RuntimeError("erro de save")

        def close(self):
            closed_flags.append(True)

    monkeypatch.setattr(
        bridge_mod,
        "renderizar_paginas",
        lambda **kwargs: ([_TrackedImage()], []),
    )
    res_prev = bridge.render_preview({"profile": "demo", "texto": "x"})
    assert res_prev["ok"] is False
    assert len(closed_flags) >= 2
    monkeypatch.undo()

    # 6. _cleanup_dropped_temp_files chama atexit.unregister
    unregistered: list = []
    orig_unreg = atexit.unregister
    monkeypatch.setattr(
        bridge_mod.atexit,
        "unregister",
        lambda cb: (unregistered.append(cb), orig_unreg(cb)),
    )
    bridge._ensure_drop_temp_dir()
    bridge._cleanup_dropped_temp_files()
    assert len(unregistered) == 1
    monkeypatch.undo()

    # 7. Concorrencia em attach_figure_base64 / list_figures / remove_figure sem IDs duplicados
    bridge_c = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    def _add_fig(idx: int):
        return bridge_c.attach_figure_base64(f"f{idx}.png", fig_b64)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_add_fig, range(12)))
    assert all(r["ok"] for r in results)
    ids = [r["figure"]["id"] for r in results]
    assert len(ids) == len(set(ids))
    assert len(bridge_c.list_figures()["figures"]) == 12


def test_lote4_paridade_pautas_120_vs_300_dpi(tmp_path: Path) -> None:
    pdf_path = _criar_pdf_multipagina(
        tmp_path / "pautas_dpi.pdf", num_paginas=1, com_pautas_pag0=True
    )
    img_120, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=120)
    img_300, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=300)
    try:
        for crop_box_norm in ((0.12, 0.24, 0.88, 0.52), (0.12, 0.25, 0.45, 0.40)):
            x0n, y0n, x1n, y1n = crop_box_norm
            crop_120 = img_120.crop(
                (
                    int(img_120.width * x0n),
                    int(img_120.height * y0n),
                    int(img_120.width * x1n),
                    int(img_120.height * y1n),
                )
            )
            crop_300 = img_300.crop(
                (
                    int(img_300.width * x0n),
                    int(img_300.height * y0n),
                    int(img_300.width * x1n),
                    int(img_300.height * y1n),
                )
            )
            try:
                l_120 = detectar_pautas_regiao(
                    crop_120,
                    line_height_fallback=40.0 * (120.0 / 300.0),
                    dpi=120,
                )
                l_300 = detectar_pautas_regiao(
                    crop_300,
                    line_height_fallback=40.0,
                    dpi=300,
                )
                assert len(l_300) >= 3
                assert len(l_120) == len(l_300)
                for y120, y300 in zip(l_120, l_300, strict=True):
                    assert abs((y120 / crop_120.height) - (y300 / crop_300.height)) < 0.015
            finally:
                crop_120.close()
                crop_300.close()
    finally:
        img_120.close()
        img_300.close()


def test_lote4_abertura_unica_pdfium_streaming_e_cleanup_excecao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from handwrite import renderer as renderer_mod

    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    pdf_path = _criar_pdf_multipagina(tmp_path / "multi_3p.pdf", num_paginas=3)
    regioes = [
        {
            "id": f"r{i}",
            "label": f"Q{i + 1}",
            "page": i,
            "x": 0.1,
            "y": 0.2,
            "w": 0.7,
            "h": 0.2,
            "text": f"Resp {i + 1}",
        }
        for i in range(3)
    ]

    open_count = 0
    closed_docs: list[int] = []
    orig_open = pypdfium2.PdfDocument

    class _TrackedDocument:
        def __init__(self, doc):
            self._doc = doc

        def __len__(self):
            return len(self._doc)

        def __getitem__(self, index):
            return self._doc[index]

        def close(self):
            closed_docs.append(1)
            self._doc.close()

    def _counting_open(*args, **kwargs):
        nonlocal open_count
        open_count += 1
        return _TrackedDocument(orig_open(*args, **kwargs))

    monkeypatch.setattr(pypdfium2, "PdfDocument", _counting_open)

    # 1. Abertura unica com retornar_paginas=True
    r_mem = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=11,
        dpi=120,
        retornar_paginas=True,
    )
    assert open_count == 1
    assert closed_docs == [1]
    assert len(r_mem["pages"]) == 3
    for pg in r_mem["pages"]:
        pg.close()

    # 2. Abertura unica com streaming para PDF (retornar_paginas=False)
    open_count = 0
    out_pdf = tmp_path / "streaming_3p.pdf"
    r_stream = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=regioes,
        dir_glifos=demo_dir,
        seed=11,
        dpi=120,
        saida_pdf=out_pdf,
        retornar_paginas=False,
    )
    assert open_count == 1
    assert closed_docs == [1, 1]
    assert r_stream["pages"] == []
    assert out_pdf.is_file()
    assert len(PdfReader(str(out_pdf)).pages) == 3

    # 3. Excecao no meio de PDF multipagina fecha paginas ja renderizadas
    open_count = 0
    closed_docs.clear()
    closed_imgs: list[int] = []
    real_compor = renderer_mod._compor_regiao_rgba_em_pagina
    call_counter = 0

    def _boom_on_page2(destino, regiao_rgba, x0, y0, *, modo_escaneado=False):
        nonlocal call_counter
        call_counter += 1
        if call_counter == 1 or call_counter == 2:
            orig_close = destino.close
            idx_track = call_counter

            def _tracked_close():
                closed_imgs.append(idx_track)
                return orig_close()

            destino.close = _tracked_close  # type: ignore[method-assign]
        if call_counter == 3:
            raise RuntimeError("falha simulada na pagina 3")
        return real_compor(destino, regiao_rgba, x0, y0, modo_escaneado=modo_escaneado)

    monkeypatch.setattr(renderer_mod, "_compor_regiao_rgba_em_pagina", _boom_on_page2)
    with pytest.raises(RuntimeError, match="falha simulada na pagina 3"):
        renderizar_lista_pdf_regioes(
            documento=pdf_path,
            regioes=regioes,
            dir_glifos=demo_dir,
            seed=11,
            dpi=120,
            retornar_paginas=True,
        )
    assert 1 in closed_imgs and 2 in closed_imgs
    assert open_count == 1
    assert closed_docs == [1]


def test_lote4_box_mode_colisao_pos_figura_matriz_overflow_e_legenda(
    tmp_path: Path,
) -> None:
    from handwrite.renderer import _renderizar_paginas_core

    demo_dir = ROOT_DIR / "assets" / "demo_profile"

    # 1. Linha 1 x Linha 2 sem colisao em box_mode com baselines_custom=None
    meta_l12: dict = {}
    p_l12, _ = _renderizar_paginas_core(
        texto=r"[cor=#1D4ED8]$$\frac{a}{b}$$[/cor]" + "\n" + "[cor=#B91C1C]Linha 2[/cor]",
        glifos_dir=demo_dir,
        escala=0.65,
        seed=5,
        ritmo_humano=False,
        _box_size=(600, 420),
        _box_baselines=None,
        _transparent_canvas=True,
        _box_meta_out=meta_l12,
    )
    arr_l12 = np.asarray(p_l12[0], dtype=np.int16)
    blue_ys = np.where((arr_l12[:, :, 3] > 30) & (arr_l12[:, :, 2] > 150) & (arr_l12[:, :, 0] < 90))[0]
    red_ys = np.where((arr_l12[:, :, 3] > 30) & (arr_l12[:, :, 0] > 150) & (arr_l12[:, :, 2] < 90))[0]
    assert len(blue_ys) > 50 and len(red_ys) > 50
    assert int(red_ys.min()) > int(blue_ys.max())
    p_l12[0].close()

    # 2. Avanco pos-matriz (Nivel 3) quando linha_idx >= len(baselines_custom)
    meta_mat: dict = {}
    p_mat, _ = _renderizar_paginas_core(
        texto=(
            "[cor=#1D4ED8]$$\n\\begin{pmatrix}\n1 \\\\ 2 \\\\ 3 \\\\ 4\n\\end{pmatrix}\n$$[/cor]\n"
            "[cor=#B91C1C]Depois matriz[/cor]"
        ),
        glifos_dir=demo_dir,
        escala=0.58,
        seed=6,
        ritmo_humano=False,
        _box_size=(700, 700),
        _box_baselines=[60.0, 120.0],
        _transparent_canvas=True,
        _box_meta_out=meta_mat,
    )
    arr_mat = np.asarray(p_mat[0], dtype=np.int16)
    b_ys_m = np.where((arr_mat[:, :, 3] > 30) & (arr_mat[:, :, 2] > 150) & (arr_mat[:, :, 0] < 90))[0]
    r_ys_m = np.where((arr_mat[:, :, 3] > 30) & (arr_mat[:, :, 0] > 150) & (arr_mat[:, :, 2] < 90))[0]
    assert len(b_ys_m) > 100 and len(r_ys_m) > 50
    assert int(r_ys_m.min()) > int(b_ys_m.max())
    p_mat[0].close()

    # 3. Avanco pos-figura + legenda longa sem sobrepor a figura em box_mode
    fig_img = Image.new("RGB", (400, 300), (20, 160, 60))
    meta_fig_short: dict = {}
    p_fig_s, _ = _renderizar_paginas_core(
        texto=(
            "[img:fg|largura=70%|legenda=[cor=#B91C1C]Legenda bem longa para quebrar em varias linhas dentro da regiao estreita[/cor]]\n"
            "[cor=#1D4ED8]Apos figura[/cor]"
        ),
        glifos_dir=demo_dir,
        escala=0.55,
        seed=7,
        ritmo_humano=False,
        figuras={"fg": fig_img},
        _box_size=(460, 520),
        _box_baselines=[55.0, 110.0],
        _transparent_canvas=True,
        _box_meta_out=meta_fig_short,
    )
    arr_fig_s = np.asarray(p_fig_s[0], dtype=np.int16)
    g_ys_s = np.where((arr_fig_s[:, :, 3] > 30) & (arr_fig_s[:, :, 1] > 120) & (arr_fig_s[:, :, 0] < 80) & (arr_fig_s[:, :, 2] < 100))[0]
    r_ys_s = np.where((arr_fig_s[:, :, 3] > 30) & (arr_fig_s[:, :, 0] > 150) & (arr_fig_s[:, :, 2] < 90))[0]
    assert len(g_ys_s) > 1000 and len(r_ys_s) > 50
    assert int(r_ys_s.min()) > int(g_ys_s.max())
    assert meta_fig_short["overflow"] is True
    p_fig_s[0].close()

    meta_fig: dict = {}
    p_fig, _ = _renderizar_paginas_core(
        texto=(
            "[img:fg|largura=70%|legenda=[cor=#B91C1C]Legenda bem longa para quebrar em varias linhas dentro da regiao estreita[/cor]]\n"
            "[cor=#1D4ED8]Apos figura[/cor]"
        ),
        glifos_dir=demo_dir,
        escala=0.45,
        seed=7,
        ritmo_humano=False,
        figuras={"fg": fig_img},
        _box_size=(460, 760),
        _box_baselines=[85.0, 170.0],
        _transparent_canvas=True,
        _box_meta_out=meta_fig,
    )
    arr_fig = np.asarray(p_fig[0], dtype=np.int16)
    green_ys = np.where((arr_fig[:, :, 3] > 30) & (arr_fig[:, :, 1] > 120) & (arr_fig[:, :, 0] < 80) & (arr_fig[:, :, 2] < 100))[0]
    cap_red_ys = np.where((arr_fig[:, :, 3] > 30) & (arr_fig[:, :, 0] > 150) & (arr_fig[:, :, 2] < 90))[0]
    after_blue_ys = np.where((arr_fig[:, :, 3] > 30) & (arr_fig[:, :, 2] > 150) & (arr_fig[:, :, 0] < 90))[0]
    assert len(green_ys) > 1000 and len(cap_red_ys) > 50 and len(after_blue_ys) > 50
    # Legenda comeca estritamente abaixo da figura (nunca sobreposta)
    assert int(cap_red_ys.min()) > int(green_ys.max())
    # Texto apos figura fica estritamente abaixo da legenda
    assert int(after_blue_ys.min()) > int(cap_red_ys.max())
    p_fig[0].close()

    # 4. Deteccao real de overflow na borda direita (sem folga artificial +16px) e no topo/esquerda
    # Usa caixa justa onde o texto passa ~6px da largura real
    meta_probe: dict = {}
    p_probe, _ = _renderizar_paginas_core(
        texto="ABCDE",
        glifos_dir=demo_dir,
        escala=0.60,
        seed=3,
        ritmo_humano=False,
        _box_size=(1000, 160),
        _box_baselines=[100.0],
        _transparent_canvas=True,
        _box_meta_out=meta_probe,
    )
    p_probe[0].close()
    just_w = int(meta_probe["max_x_px"]) - 6
    meta_right: dict = {}
    p_right, _ = _renderizar_paginas_core(
        texto="ABCDE",
        glifos_dir=demo_dir,
        escala=0.60,
        seed=3,
        ritmo_humano=False,
        _box_size=(just_w, 160),
        _box_baselines=[100.0],
        _transparent_canvas=True,
        _box_meta_out=meta_right,
    )
    p_right[0].close()
    assert meta_right["overflow"] is True

    # Topo (baseline muito proxima de y=0)
    meta_top: dict = {}
    p_top, _ = _renderizar_paginas_core(
        texto="ABCDE",
        glifos_dir=demo_dir,
        escala=0.65,
        seed=3,
        ritmo_humano=False,
        _box_size=(600, 200),
        _box_baselines=[8.0],
        _transparent_canvas=True,
        _box_meta_out=meta_top,
    )
    p_top[0].close()
    assert meta_top["overflow"] is True

    # Esquerda: linha com [hl] em caixa bem estreita deve vazar x < -1 ou x > can_w + 1
    meta_left: dict = {}
    p_left, _ = _renderizar_paginas_core(
        texto="[hl]A[/hl]",
        glifos_dir=demo_dir,
        escala=0.80,
        seed=3,
        ritmo_humano=False,
        _box_size=(20, 140),
        _box_baselines=[90.0],
        _transparent_canvas=True,
        _box_meta_out=meta_left,
    )
    p_left[0].close()
    assert meta_left["overflow"] is True


def _criar_pdf_tabela_e_pautas(destino: Path) -> Path:
    """Cria PDF A4 de 2 paginas: tabela 4x3 (6 celulas vazias) e bloco de 4 pautas."""
    from handwrite.paper import mm_to_pt

    w_pt = mm_to_pt(210.0)
    h_pt = mm_to_pt(297.0)
    c = canvas.Canvas(str(destino), pagesize=(w_pt, h_pt), pageCompression=1)

    # Pagina 0: tabela com cabecalho, rotulos A-C e 6 celulas vazias
    c.setFont("Helvetica-Bold", 14)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(mm_to_pt(20), h_pt - mm_to_pt(20), "Tabela de Respostas")
    x0 = mm_to_pt(20)
    col_widths = [mm_to_pt(25), mm_to_pt(70), mm_to_pt(70)]
    y_top = h_pt - mm_to_pt(35)
    row_h = mm_to_pt(16)
    num_rows = 4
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
    c.setFont("Helvetica-Bold", 11)
    cx = x0
    for text, cw in zip(("Item", "Resposta 1", "Resposta 2"), col_widths, strict=True):
        c.drawCentredString(cx + cw / 2.0, y_top - row_h * 0.62, text)
        cx += cw
    c.setFont("Helvetica-Bold", 12)
    for r_idx, lbl in enumerate(("A", "B", "C"), start=1):
        yr = y_top - r_idx * row_h
        c.drawCentredString(x0 + col_widths[0] / 2.0, yr - row_h * 0.62, lbl)
    c.showPage()

    # Pagina 1: bloco de 4 linhas pautadas com passo 10 mm
    c.setFont("Helvetica", 13)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(mm_to_pt(20), h_pt - mm_to_pt(25), "Dissertacao curta:")
    c.setStrokeColorRGB(0.45, 0.50, 0.58)
    c.setLineWidth(0.9)
    y_first = h_pt - mm_to_pt(45)
    step_pt = mm_to_pt(10.0)
    for idx in range(4):
        yl = y_first - idx * step_pt
        c.line(mm_to_pt(20), yl, mm_to_pt(190), yl)
    c.showPage()
    c.save()
    return destino


def test_lote2_bridge_autofill_e2e_e_contratos_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from handwrite import bridge_pdf_regions as bpr

    pdf_path = _criar_pdf_tabela_e_pautas(tmp_path / "autofill_tabela_pautas.pdf")
    ai_tmp_root = tmp_path / "ai_temp"
    ai_tmp_root.mkdir()
    opened_dirs: list[str] = []

    monkeypatch.setattr(bpr.tempfile, "gettempdir", lambda: str(ai_tmp_root))
    monkeypatch.setattr(
        bpr, "_abrir_pasta_no_sistema", lambda p: opened_dirs.append(str(p))
    )

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    # 1. detectar_regioes_pdf_auto em PDF sintetico (tabela + pautas)
    det_all = bridge.detectar_regioes_pdf_auto(str(pdf_path), dpi=150)
    assert det_all["ok"] is True
    assert det_all["count"] == 7
    assert [r["id"] for r in det_all["regions"]] == [f"Q{i}" for i in range(1, 8)]
    assert det_all["counts_by_source"]["table_cell"] == 6
    assert det_all["counts_by_source"]["ruled_lines"] == 1

    # Filtro por pagina especifica
    det_p1 = bridge.detectar_regioes_pdf_auto(str(pdf_path), pages=[1], dpi=150)
    assert det_p1["ok"] is True
    assert det_p1["count"] == 1
    assert det_p1["counts_by_source"]["ruled_lines"] == 1

    # Validacao de erro controlado em caminho invalido/UNC
    assert bridge.detectar_regioes_pdf_auto(str(tmp_path / "inexistente.pdf"))["ok"] is False
    assert bridge.detectar_regioes_pdf_auto(r"\\evil\share\lista.pdf")["ok"] is False

    # 2. preparar_mapa_ia_regioes sobre lista editada (remove 1 falso positivo)
    regioes_editadas = [dict(r) for r in det_all["regions"] if r["id"] != "Q4"]
    prep = bridge.preparar_mapa_ia_regioes(
        str(pdf_path), regioes_editadas, dpi=120, abrir_pasta=True
    )
    assert prep["ok"] is True
    assert prep["opened"] is True
    assert len(opened_dirs) == 1
    assert Path(opened_dirs[0]).resolve() == Path(prep["annotated_dir"]).resolve()

    out_dir = Path(prep["out_dir"])
    ann_dir = Path(prep["annotated_dir"])
    assert out_dir.is_relative_to(ai_tmp_root.resolve())
    assert [Path(p).name for p in prep["images"]] == ["page_01.png", "page_02.png"]
    for img_path in prep["images"]:
        assert Path(img_path).is_file()
        with Image.open(img_path) as im:
            assert im.width > 100 and im.height > 100

    slots_data = json.loads((out_dir / "slots.json").read_text(encoding="utf-8"))
    template_data = json.loads(
        (out_dir / "answers_template.json").read_text(encoding="utf-8")
    )
    expected_ids = [r["id"] for r in regioes_editadas]
    assert [r["id"] for r in slots_data["regions"]] == expected_ids
    assert list(template_data.keys()) == expected_ids
    assert "Q4" not in template_data
    assert prep["ids"] == expected_ids
    for rid in expected_ids:
        assert rid in prep["prompt_text"]

    # abrir_pasta=False nao aciona explorador
    prep_no_open = bridge.preparar_mapa_ia_regioes(
        str(pdf_path), regioes_editadas[:2], dpi=120, abrir_pasta=False
    )
    assert prep_no_open["ok"] is True
    assert prep_no_open["opened"] is False
    assert len(opened_dirs) == 1

    # 3. aplicar_respostas_json_regioes com cerca Markdown ```json ... ```
    giant_text = "\n".join(
        [f"Linha extensa demais numero {i} para caber na celula" for i in range(1, 25)]
    )
    fenced_json = (
        "```json\n"
        + json.dumps(
            {
                "Q1": "OK",
                "Q2": giant_text,
                "Q999": "Ignorado",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    applied = bridge.aplicar_respostas_json_regioes(
        str(pdf_path),
        regioes_editadas,
        fenced_json,
        "assets/demo_profile",
        auto_fit=True,
    )
    assert applied["ok"] is True
    assert applied["matched_count"] == 2
    assert applied["ignored_ids"] == ["Q999"]
    assert "Q2" in applied["overflow_ids"]
    assert "Q1" not in applied["overflow_ids"]
    assert "Q1" in applied["scales"]
    reg_map = {r["id"]: r for r in applied["regions"]}
    assert reg_map["Q1"]["text"] == "OK"
    assert reg_map["Q1"]["escala"] == pytest.approx(applied["scales"]["Q1"])
    assert reg_map["Q2"]["text"] == giant_text

    # Formato embrulhado {"answers": {...}} sem auto_fit
    wrapped = bridge.aplicar_respostas_json_regioes(
        str(pdf_path),
        regioes_editadas,
        json.dumps({"answers": {"Q3": "Resp embrulhada"}}),
        "assets/demo_profile",
        auto_fit=False,
    )
    assert wrapped["ok"] is True
    assert wrapped["matched_count"] == 1
    assert wrapped["scales"] == {}
    assert next(r for r in wrapped["regions"] if r["id"] == "Q3")["text"] == "Resp embrulhada"

    # Tratamento de JSON invalido
    for bad_raw in ("{quebrado", "[]", "   ", "```json\n{invalido}\n```"):
        bad_res = bridge.aplicar_respostas_json_regioes(
            str(pdf_path),
            regioes_editadas,
            bad_raw,
            "assets/demo_profile",
        )
        assert bad_res["ok"] is False
        assert bad_res["error"]

    # 4. auto_ajustar_todas_regioes em lote com regioes preenchidas + gigante + vazia
    batch_regs = [dict(r) for r in regioes_editadas]
    batch_by_id = {r["id"]: r for r in batch_regs}
    batch_by_id["Q1"]["text"] = "42"
    batch_by_id["Q2"]["text"] = giant_text
    batch_by_id["Q7"]["text"] = "Resposta dissertativa curta nas linhas pautadas."
    fitted = bridge.auto_ajustar_todas_regioes(
        str(pdf_path),
        batch_regs,
        "assets/demo_profile",
    )
    assert fitted["ok"] is True
    assert fitted["adjusted_count"] == 3
    assert set(fitted["scales"].keys()) == {"Q1", "Q2", "Q7"}
    assert "Q2" in fitted["overflow_ids"]
    assert "Q1" not in fitted["overflow_ids"]
    fitted_by_id = {r["id"]: r for r in fitted["regions"]}
    assert fitted_by_id["Q1"]["escala"] == pytest.approx(fitted["scales"]["Q1"])
    assert fitted_by_id["Q7"]["escala"] == pytest.approx(fitted["scales"]["Q7"])

    # 5. carregar_respostas_json_arquivo em tmp_path + bloqueios de seguranca
    ans_file = tmp_path / "respostas_ia.json"
    ans_file.write_text('{"Q1": "Do arquivo"}', encoding="utf-8")
    loaded_json = bridge.carregar_respostas_json_arquivo(str(ans_file))
    assert loaded_json["ok"] is True
    assert loaded_json["name"] == "respostas_ia.json"
    assert '"Q1": "Do arquivo"' in loaded_json["content"]
    assert bridge.carregar_respostas_json_arquivo(r"\\evil\share\a.json")["ok"] is False
    txt_file = tmp_path / "nao_json.txt"
    txt_file.write_text("oi", encoding="utf-8")
    assert bridge.carregar_respostas_json_arquivo(str(txt_file))["ok"] is False

    # 6. Contratos UI e paridade i18n das chaves autofill.*
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    for elem_id in (
        'id="regions-autofill-bar"',
        'id="btn-autofill-detect"',
        'id="btn-autofill-prepare"',
        'id="btn-autofill-paste"',
        'id="btn-autofill-fit-all"',
        'id="autofill-prepared-banner"',
        'id="modal-autofill-json"',
        'id="autofill-json-textarea"',
        'id="chk-autofill-apply-fit"',
        'id="btn-autofill-json-apply"',
    ):
        assert elem_id in html

    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    autofill_keys_base = {k for k in dicts["pt-BR"] if k.startswith("autofill.")}
    assert len(autofill_keys_base) >= 35
    for lang in ("pt-BR", "en", "es", "ru", "fr"):
        lang_af_keys = {k for k in dicts[lang] if k.startswith("autofill.")}
        assert lang_af_keys == autofill_keys_base

    assert ann_dir.is_dir()
