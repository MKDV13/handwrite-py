"""Testes do suporte completo ao Frances (fr): folha-guia, OMR 7, Pad, CLI e i18n."""

from __future__ import annotations

import base64
import io
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import pypdfium2
from PIL import Image, ImageDraw

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import gerar_folha as gerar_folha_cli  # noqa: E402
from handwrite.bridge import SUPPORTED_UI_LANGUAGES, HandwriteBridge  # noqa: E402
from handwrite.extractor import (  # noqa: E402
    detect_sheet_omr,
    detectar_fiduciais,
    retificar_pagina,
)
from handwrite.profiles import (  # noqa: E402
    build_digital_capture_queue,
    create_profile,
    list_glyphs,
    salvar_glifo_digital,
)
from handwrite.projects import limpar_texto_ia  # noqa: E402
from handwrite.renderer import renderizar_texto  # noqa: E402
from handwrite.sheets import (  # noqa: E402
    BASELINE_RATIO,
    CARACTERES_ALL,
    CARACTERES_FR,
    OMR_CHECKSUM_MASK,
    OMR_SHEET_TYPES,
    TIPOS_FOLHA,
    build_layout_for_sheet_type,
    decode_omr_bits,
    encode_omr_bits,
    gerar_folha,
    sheet_type_to_omr_code,
)

EXPECTED_LANGS = ("pt-BR", "en", "es", "ru", "fr")
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")


def _rasterizar_pdf_para_pngs(pdf_path: Path, out_dir: Path, prefix: str = "fr") -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    doc = pypdfium2.PdfDocument(str(pdf_path))
    try:
        for idx in range(len(doc)):
            page = doc[idx]
            try:
                bitmap = page.render(scale=300 / 72.0, rev_byteorder=True)
                try:
                    pil_image = bitmap.to_pil()
                    try:
                        rgb_image = pil_image.convert("RGB")
                        try:
                            dest = out_dir / f"{prefix}_{idx + 1}.png"
                            rgb_image.save(dest, format="PNG")
                            paths.append(dest)
                        finally:
                            rgb_image.close()
                    finally:
                        pil_image.close()
                finally:
                    bitmap.close()
            finally:
                page.close()
    finally:
        doc.close()
    return paths


def _ler_bgr(path: Path) -> np.ndarray:
    dados = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(dados, cv2.IMREAD_COLOR)
    assert img is not None
    return img


def _salvar_bgr(img_bgr: np.ndarray, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img_bgr)
    assert ok
    buf.tofile(str(dest))
    return dest


def _desenhar_tinta_em_celula(
    img_bgr: np.ndarray,
    layout: dict,
    page_idx_zero_based: int,
    target_char: str,
) -> None:
    can_h, can_w = img_bgr.shape[:2]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)
    fid = layout["fiducials_mm"]
    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    for cell in layout["cells"]:
        if int(cell["page"]) == page_idx_zero_based and cell["char"] == target_char:
            x0 = tl_px_x + float(cell["x"]) * span_x
            y0 = tl_px_y + float(cell["y"]) * span_y
            cw = float(cell["w"]) * span_x
            ch = float(cell["h"]) * span_y
            cx = int(round(x0 + cw * 0.5))
            cy = int(round(y0 + ch * 0.52))
            cv2.ellipse(
                img_bgr,
                (cx, cy),
                (max(8, int(cw * 0.2)), max(8, int(ch * 0.2))),
                0,
                0,
                360,
                (20, 20, 28),
                5,
            )


def _draw_simple_glyph_png(size: int = 480) -> bytes:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((175, 190, 305, 345), outline=(18, 18, 18, 255), width=18)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_folha_guia_fr_cli_e_omr_codigo_7(tmp_path: Path) -> None:
    # 1. Conjunto sem duplicatas e com todos os caracteres obrigatorios do frances
    assert len(CARACTERES_FR) == len(set(CARACTERES_FR))
    obrigatorios = "àâæçéèêëîïôœùûüÿÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ«»€’"
    for ch in obrigatorios:
        assert ch in CARACTERES_FR, f"Caractere ausente em CARACTERES_FR: {ch!r}"
        assert ch in CARACTERES_ALL, f"Caractere ausente em CARACTERES_ALL: {ch!r}"
    assert TIPOS_FOLHA["fr"] == CARACTERES_FR
    assert gerar_folha_cli.CARACTERES_FR == CARACTERES_FR

    # 2. Codigos OMR preservam 1..5, 6=all_v1 (v1.0.x sem FR), 7=fr e 8=all (v1.1.0 com FR)
    assert OMR_CHECKSUM_MASK == 0xA
    assert OMR_SHEET_TYPES == {
        1: "pt-BR",
        2: "en",
        3: "es",
        4: "ru",
        5: "matematica",
        6: "all_v1",
        7: "fr",
        8: "all",
    }
    assert sheet_type_to_omr_code("fr") == 7
    assert sheet_type_to_omr_code("fr-FR") == 7
    assert sheet_type_to_omr_code("all_v1") == 6
    assert sheet_type_to_omr_code("all") == 8
    for code, expected_type in OMR_SHEET_TYPES.items():
        assert sheet_type_to_omr_code(expected_type) == code
        bits = encode_omr_bits(expected_type, 1)
        assert decode_omr_bits(bits) == {"sheet_type": expected_type, "page_index": 1}

    # Retrocompatibilidade layout all_v1 (7 paginas sem FR) vs all (8 paginas com FR)
    layout_all_v1 = build_layout_for_sheet_type("all_v1")
    layout_all_v11 = build_layout_for_sheet_type("all")
    assert int(layout_all_v1["num_pages"]) == 7
    assert "œ" not in layout_all_v1["characters"]
    assert int(layout_all_v11["num_pages"]) == 8
    assert "œ" in layout_all_v11["characters"]
    assert "€" in layout_all_v11["characters"]

    # 3. CLI gerar_folha.py --tipo fr
    cli_pdf = tmp_path / "cli_fr.pdf"
    cli_layout = tmp_path / "cli_layout_fr.json"
    rc = gerar_folha_cli.main(
        ["--tipo", "fr", "--pdf", str(cli_pdf), "--layout", str(cli_layout)]
    )
    assert rc == 0
    assert cli_pdf.is_file() and cli_pdf.read_bytes().startswith(b"%PDF")
    layout_cli = json.loads(cli_layout.read_text(encoding="utf-8"))
    assert layout_cli["tipo"] == "fr"
    assert int(layout_cli["num_pages"]) <= 15
    assert "œ" in layout_cli["characters"]
    assert "Œ" in layout_cli["characters"]
    assert "€" in layout_cli["characters"]

    # 4. generate_guide("fr") via HandwriteBridge salva com sufixo _fr
    bridge = HandwriteBridge(base_dir=tmp_path)
    guide_res = bridge.generate_guide("fr", variacoes=3, output_dir=str(tmp_path / "saida_fr"))
    assert guide_res["ok"] is True
    assert guide_res["tipo"] == "fr"
    assert Path(guide_res["pdf_path"]).name == "folha_guia_fr.pdf"
    assert Path(guide_res["layout_path"]).name == "layout_fr.json"

    # 5. Round-trip OMR completo e reordenacao automatica de paginas fora de ordem
    pdf_path = tmp_path / "guia_fr_omr.pdf"
    layout_path = tmp_path / "layout_fr_omr.json"
    layout = gerar_folha(pdf_path=pdf_path, layout_path=layout_path, variacoes=3, tipo="fr")
    layout_mem = build_layout_for_sheet_type("fr")
    assert layout_mem["num_pages"] == layout["num_pages"]
    assert layout_mem["cells"] == layout["cells"]

    pngs = _rasterizar_pdf_para_pngs(pdf_path, tmp_path / "fr_pages")
    assert len(pngs) == int(layout["num_pages"])
    assert len(pngs) >= 2

    page_for_char = {cell["char"]: int(cell["page"]) for cell in layout["cells"]}
    ch_p0 = next(c["char"] for c in layout["cells"] if int(c["page"]) == 0)
    ch_last = next(
        ch for ch in ("€", "»", "«", "Œ", "œ") if page_for_char[ch] == len(pngs) - 1
    )

    imgs_bgr = [_ler_bgr(p) for p in pngs]
    for expected_page, img_bgr in enumerate(imgs_bgr, start=1):
        warped = retificar_pagina(img_bgr, detectar_fiduciais(img_bgr))
        assert detect_sheet_omr(warped) == {"sheet_type": "fr", "page_index": expected_page}

    _desenhar_tinta_em_celula(imgs_bgr[0], layout, 0, ch_p0)
    _desenhar_tinta_em_celula(imgs_bgr[-1], layout, len(pngs) - 1, ch_last)
    saved_pages = [
        _salvar_bgr(img_bgr, tmp_path / f"scan_fr_{idx}.png")
        for idx, img_bgr in enumerate(imgs_bgr, start=1)
    ]

    # Envia em ordem reversa para comprovar reordenacao automatica pelo OMR
    perfil = create_profile(tmp_path, "AutoFR")
    res_auto = bridge.import_scan(
        [str(p) for p in reversed(saved_pages)],
        None,
        perfil["id"],
        acumular=False,
    )
    assert res_auto["ok"] is True
    assert res_auto["auto_detected"] is True
    assert res_auto["detected_sheet_type"] == "fr"
    assert res_auto["detected_pages"] == list(range(1, len(pngs) + 1))

    meta = json.loads((Path(perfil["caminho"]) / "metadados.json").read_text(encoding="utf-8"))
    assert ch_p0 in meta["glifos"] and len(meta["glifos"][ch_p0]) == 3
    assert ch_last in meta["glifos"] and len(meta["glifos"][ch_last]) == 3


def test_pad_digital_cobertura_limpeza_ia_e_render_frances(tmp_path: Path) -> None:
    perfil = create_profile(tmp_path, "DigitalFR")
    pdir = Path(perfil["caminho"])
    bridge = HandwriteBridge(base_dir=tmp_path)

    # Preferencia de idioma no bridge aceita fr e fr-FR
    assert "fr" in SUPPORTED_UI_LANGUAGES
    assert bridge.set_language("fr-FR") == {"ok": True, "error": None, "language": "fr"}
    assert bridge.get_initial_state()["language"] == "fr"
    assert bridge.get_initial_state()["language_configured"] is True

    # Fila digital direta e via bridge
    expected_total = len(dict.fromkeys(CARACTERES_FR))
    q_direct = build_digital_capture_queue("fr", pdir)
    q_bridge = bridge.list_digital_charset("fr", perfil["id"])
    assert q_direct["charset"] == "fr"
    assert q_direct["total"] == expected_total
    assert q_bridge["ok"] is True
    assert q_bridge["total"] == expected_total

    hints = {it["char"]: it["hint_key"] for it in q_bridge["items"]}
    assert hints["œ"] == "digital.hint.ligatureLower"
    assert hints["æ"] == "digital.hint.ligatureLower"
    assert hints["Œ"] == "digital.hint.ligatureUpper"
    assert hints["Æ"] == "digital.hint.ligatureUpper"
    assert hints["«"] == "digital.hint.guillemet"
    assert hints["»"] == "digital.hint.guillemet"
    assert hints["€"] == "digital.hint.euro"
    assert hints["’"] == "digital.hint.apostrophe"
    assert hints["ÿ"] == "digital.hint.descender"

    # limpar_texto_ia preserva acentos, ligaduras, guillemets, euro e apostrofo tipografico
    bruto = "«\u202fCœur d’été\u00a0:\u202fdéjà-vu\u202f» à 10\u202f€ — résumé\u202f!"
    limpo = limpar_texto_ia(bruto, preservar_latex=False, idioma="fr")
    assert limpo == "« Cœur d’été : déjà-vu » à 10 € - résumé !"
    assert limpar_texto_ia("Cœur d’été « déjà-vu »", preservar_latex=True, idioma="fr-FR") == (
        "Cœur d’été « déjà-vu »"
    )

    # Salva todos os glifos necessarios e renderiza frase em frances
    frase = "Cœur d'été : « déjà-vu » à 10 €"
    glyph_png = _draw_simple_glyph_png()
    glyph_b64 = "data:image/png;base64," + base64.b64encode(glyph_png).decode("ascii")
    chars_unicos = list(dict.fromkeys(c for c in frase if c != " "))
    for idx, ch in enumerate(chars_unicos):
        if idx % 2 == 0:
            salvar_glifo_digital(pdir, ch, glyph_png, baseline_ratio=BASELINE_RATIO)
        else:
            res_save = bridge.save_digital_glyph(perfil["id"], ch, glyph_b64, BASELINE_RATIO)
            assert res_save["ok"] is True

    # Verifica cobertura fr em list_glyphs
    info_glifos = list_glyphs(pdir)
    assert "fr" in info_glifos["cobertura"]
    assert "fr" in info_glifos["ausentes"]
    assert info_glifos["cobertura"]["fr"]["total"] == expected_total
    assert info_glifos["cobertura"]["fr"]["presentes"] == len(chars_unicos)
    for ch in chars_unicos:
        assert ch not in info_glifos["ausentes"]["fr"]

    # Renderiza texto em frances sem caracteres ausentes
    pdf_out = tmp_path / "fr_render.pdf"
    res_render = renderizar_texto(
        segmentos=[(frase, "#141414")],
        glifos_dir=pdir,
        saida_path=pdf_out,
        pauta=True,
        pauta_mm=7.0,
        escala=0.65,
        seed=123,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    assert res_render["caracteres_ausentes"] == []
    assert Path(res_render["pdf"]).is_file()
    assert Path(res_render["pdf"]).read_bytes().startswith(b"%PDF")
    assert len(res_render["pngs"]) == 1
    assert Path(res_render["pngs"][0]).is_file()


def test_i18n_fr_paridade_estrita_e_contratos_ui() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    assert set(dicts.keys()) == set(EXPECTED_LANGS)

    base_dict = dicts["pt-BR"]
    base_keys = set(base_dict.keys())
    for lang in EXPECTED_LANGS:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys, (
            f"Divergencia de chaves em {lang}: "
            f"faltando={sorted(base_keys - set(lang_dict.keys()))}, "
            f"extras={sorted(set(lang_dict.keys()) - base_keys)}"
        )
        for key, val in lang_dict.items():
            assert isinstance(val, str) and val.strip() != "", (
                f"Chave vazia em {lang}.{key}"
            )
            assert set(PLACEHOLDER_RE.findall(val)) == set(
                PLACEHOLDER_RE.findall(base_dict[key])
            ), f"Placeholders divergentes em {lang}.{key}: {val!r} vs {base_dict[key]!r}"

    # Verifica novas chaves adicionadas para o suporte ao frances
    for key in (
        "profiles.covFr",
        "sheets.typeFr",
        "digital.hint.ligatureLower",
        "digital.hint.ligatureUpper",
        "digital.hint.guillemet",
        "digital.hint.euro",
    ):
        assert key in dicts["fr"]

    # Verifica seletores na UI e invariantes de seguranca/arquitetura
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'type="file"' not in html.lower()
    assert 'id="btn-lang-fr"' in html
    assert 'data-lang="fr"' in html
    assert '<option value="fr">Français (FR)</option>' in html
    assert '<option value="fr">FR</option>' in html
    assert html.count('<option value="fr" data-i18n="sheets.typeFr">') == 2
    assert 'id="cov-fr-stats"' in html
    assert 'id="cov-fr-bar"' in html

    i18n_js = (ROOT_DIR / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert 'raw === "fr" || raw.startsWith("fr-")' in i18n_js
    assert "detectBrowserLanguage" in i18n_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Promise.all" not in app_js
    assert "cov-fr-stats" in app_js
    assert "cov-fr-bar" in app_js
    assert "detectBrowserLanguage" in app_js

    sheets_js = (ROOT_DIR / "ui" / "js" / "sheets.js").read_text(encoding="utf-8")
    assert '["pt", "en", "es", "ru", "fr"]' in sheets_js

    inspector_js = (ROOT_DIR / "ui" / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "cob.fr" in inspector_js
    assert "ausentes.fr" in inspector_js

    pad_js = (ROOT_DIR / "ui" / "js" / "digital_pad.js").read_text(encoding="utf-8")
    assert '"œ": "digital.hint.ligatureLower"' in pad_js
    assert '"«": "digital.hint.guillemet"' in pad_js
    assert '"€": "digital.hint.euro"' in pad_js


def test_demo_profile_cobertura_fr_100_e_render_fr(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    inspecao = list_glyphs(demo_dir)
    expected_fr_total = len(dict.fromkeys(CARACTERES_FR))
    cov_fr = inspecao["cobertura"]["fr"]
    assert cov_fr["total"] == expected_fr_total
    assert cov_fr["presentes"] == expected_fr_total
    assert cov_fr["percentual"] == 100.0
    assert inspecao["ausentes"]["fr"] == []

    frase = "Cœur d’été : « déjà-vu » à 10 € - àâæçéèêëîïôœùûüÿ ÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ"
    res = renderizar_texto(
        segmentos=[(frase, "#141414")],
        glifos_dir=demo_dir,
        saida_path=tmp_path / "demo_fr.pdf",
        pauta=True,
        pauta_mm=7.0,
        escala=0.62,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert res["caracteres_ausentes"] == []
    assert Path(res["pdf"]).is_file()
