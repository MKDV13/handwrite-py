"""Testes para deteccao automatica OMR de tipo/pagina, reordenacao e fallback manual."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pypdfium2
from PIL import Image

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.extractor import (  # noqa: E402
    detect_sheet_omr,
    detectar_fiduciais,
    retificar_pagina,
)
from handwrite.profiles import create_profile  # noqa: E402
from handwrite.sheets import (  # noqa: E402
    FIDUCIALS_MM,
    OMR_CELL_GAP_MM,
    OMR_CELL_SIZE_MM,
    OMR_LEFT_MM,
    OMR_TOP_MM,
    PAGE_H_MM,
    PAGE_W_MM,
    build_layout_for_sheet_type,
    gerar_folha,
)


def _rasterizar_pdf_para_pngs(pdf_path: Path, out_dir: Path, prefix: str = "pag") -> list[Path]:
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


def _criar_folha_antiga_sem_omr(
    layout: dict,
    page_idx_zero_based: int,
    dest: Path,
    *,
    char_com_tinta: str | None = None,
) -> Path:
    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)
    canvas = np.full((can_h, can_w, 3), 255, dtype=np.uint8)

    fid = layout["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        fx = int(round(fid[key][0] * sx))
        fy = int(round(fid[key][1] * sy))
        cv2.rectangle(
            canvas,
            (fx - half_x, fy - half_y),
            (fx + half_x, fy + half_y),
            (0, 0, 0),
            -1,
        )

    if char_com_tinta is not None:
        _desenhar_tinta_em_celula(canvas, layout, page_idx_zero_based, char_com_tinta)

    return _salvar_bgr(canvas, dest)


def test_omr_geracao_rasterizacao_e_deteccao_roundtrip(tmp_path: Path) -> None:
    casos = [
        ("pt-BR", "pt-BR"),
        ("matematica", "matematica"),
    ]
    for tipo_req, expected_type in casos:
        pdf_path = tmp_path / f"guia_{tipo_req}.pdf"
        layout_path = tmp_path / f"layout_{tipo_req}.json"
        layout_gerado = gerar_folha(
            pdf_path=pdf_path,
            layout_path=layout_path,
            variacoes=3,
            tipo=tipo_req,
        )
        layout_mem = build_layout_for_sheet_type(tipo_req)
        assert layout_mem["num_pages"] == layout_gerado["num_pages"]
        assert layout_mem["cells"] == layout_gerado["cells"]

        pngs = _rasterizar_pdf_para_pngs(pdf_path, tmp_path / f"pages_{tipo_req}")
        assert len(pngs) == int(layout_gerado["num_pages"])

        for expected_page, png_path in enumerate(pngs, start=1):
            img_bgr = _ler_bgr(png_path)
            fiduciais = detectar_fiduciais(img_bgr)
            warped = retificar_pagina(img_bgr, fiduciais)
            detected = detect_sheet_omr(warped)
            assert detected == {
                "sheet_type": expected_type,
                "page_index": expected_page,
            }


def test_omr_robustez_iluminacao_ruido_perspectiva_e_rejeicao_limpa(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guia_pt.pdf"
    layout_path = tmp_path / "layout_pt.json"
    layout = gerar_folha(pdf_path=pdf_path, layout_path=layout_path, variacoes=3, tipo="pt-BR")
    pngs = _rasterizar_pdf_para_pngs(pdf_path, tmp_path / "pages_pt")

    base_bgr = _ler_bgr(pngs[0])
    warped_clean = retificar_pagina(base_bgr, detectar_fiduciais(base_bgr))
    assert detect_sheet_omr(warped_clean) == {"sheet_type": "pt-BR", "page_index": 1}

    # 1. Variacao de brilho, gradiente de iluminacao e ruido gaussiano
    bright = np.clip(warped_clean.astype(np.int16) + 35, 0, 255).astype(np.uint8)
    assert detect_sheet_omr(bright) == {"sheet_type": "pt-BR", "page_index": 1}

    dark = np.clip(warped_clean.astype(np.int16) - 40, 0, 255).astype(np.uint8)
    assert detect_sheet_omr(dark) == {"sheet_type": "pt-BR", "page_index": 1}

    h, w = warped_clean.shape[:2]
    gx = np.linspace(1.0, 0.72, w, dtype=np.float32)[None, :, None]
    grad = np.clip(warped_clean.astype(np.float32) * gx, 0, 255).astype(np.uint8)
    assert detect_sheet_omr(grad) == {"sheet_type": "pt-BR", "page_index": 1}

    rng = np.random.default_rng(42)
    noisy = np.clip(
        warped_clean.astype(np.float32) + rng.normal(0.0, 12.0, size=warped_clean.shape),
        0,
        255,
    ).astype(np.uint8)
    assert detect_sheet_omr(noisy) == {"sheet_type": "pt-BR", "page_index": 1}

    # 2. Leve rotacao + perspectiva antes da retificacao
    bh, bw = base_bgr.shape[:2]
    pad = 120
    desk = np.full((bh + 2 * pad, bw + 2 * pad, 3), 200, dtype=np.uint8)
    desk[pad : pad + bh, pad : pad + bw] = base_bgr
    src_pts = np.array(
        [[pad, pad], [pad + bw, pad], [pad + bw, pad + bh], [pad, pad + bh]],
        dtype=np.float32,
    )
    ang = math.radians(2.2)
    cx, cy = (bw + 2 * pad) / 2.0, (bh + 2 * pad) / 2.0
    dst_pts = []
    for x, y in src_pts:
        dx, dy = x - cx, y - cy
        dst_pts.append(
            [cx + dx * math.cos(ang) - dy * math.sin(ang), cy + dx * math.sin(ang) + dy * math.cos(ang)]
        )
    dst_arr = np.array(dst_pts, dtype=np.float32) + np.array(
        [[18, 12], [-24, 20], [14, -18], [-15, -12]], dtype=np.float32
    )
    persp = cv2.warpPerspective(
        desk,
        cv2.getPerspectiveTransform(src_pts, dst_arr),
        (bw + 2 * pad, bh + 2 * pad),
        borderValue=(200, 200, 200),
    )
    warped_persp = retificar_pagina(persp, detectar_fiduciais(persp))
    assert detect_sheet_omr(warped_persp) == {"sheet_type": "pt-BR", "page_index": 1}

    # 3. Rejeicao limpa (None) em folha antiga, branco, preto, borrada, baixo contraste e bit corrompido
    old_path = _criar_folha_antiga_sem_omr(layout, 0, tmp_path / "old.png")
    assert detect_sheet_omr(_ler_bgr(old_path)) is None

    assert detect_sheet_omr(np.full((h, w, 3), 255, dtype=np.uint8)) is None
    assert detect_sheet_omr(np.zeros((h, w, 3), dtype=np.uint8)) is None

    blurred = cv2.GaussianBlur(warped_clean, (201, 201), 60)
    assert detect_sheet_omr(blurred) is None

    low_contrast = np.clip(125.0 + (warped_clean.astype(np.float32) - 125.0) * 0.1, 0, 255).astype(
        np.uint8
    )
    assert detect_sheet_omr(low_contrast) is None

    corrupted = warped_clean.copy()
    sx = w / float(PAGE_W_MM)
    sy = h / float(PAGE_H_MM)
    bit_x0 = int(round((OMR_LEFT_MM + 2 * (OMR_CELL_SIZE_MM + OMR_CELL_GAP_MM)) * sx))
    bit_x1 = int(round((OMR_LEFT_MM + 2 * (OMR_CELL_SIZE_MM + OMR_CELL_GAP_MM) + OMR_CELL_SIZE_MM) * sx))
    bit_y0 = int(round(OMR_TOP_MM * sy))
    bit_y1 = int(round((OMR_TOP_MM + OMR_CELL_SIZE_MM) * sy))
    patch = corrupted[bit_y0:bit_y1, bit_x0:bit_x1]
    patch[:] = 255 if float(patch.mean()) < 128 else 0
    assert detect_sheet_omr(corrupted) is None


def test_import_scan_automatico_reordena_paginas_e_fallback_manual(tmp_path: Path) -> None:
    pdf_math = tmp_path / "guia_math.pdf"
    layout_math_path = tmp_path / "layout_math.json"
    layout_math = gerar_folha(
        pdf_path=pdf_math,
        layout_path=layout_math_path,
        variacoes=3,
        tipo="matematica",
    )
    assert int(layout_math["num_pages"]) == 2

    pngs_math = _rasterizar_pdf_para_pngs(pdf_math, tmp_path / "math_pages")
    pag1_bgr = _ler_bgr(pngs_math[0])
    pag2_bgr = _ler_bgr(pngs_math[1])

    # '+' esta na pagina 0 (OMR 1) e 'Ω' na pagina 1 (OMR 2)
    _desenhar_tinta_em_celula(pag1_bgr, layout_math, 0, "+")
    _desenhar_tinta_em_celula(pag2_bgr, layout_math, 1, "Ω")

    pag1_file = _salvar_bgr(pag1_bgr, tmp_path / "scan_p1.png")
    pag2_file = _salvar_bgr(pag2_bgr, tmp_path / "scan_p2.png")

    perfil = create_profile(tmp_path, "AutoMath")
    bridge = HandwriteBridge(base_dir=tmp_path)

    # Passa paginas embaralhadas [pagina 2, pagina 1] sem layout_path (None)
    res_auto = bridge.import_scan(
        [str(pag2_file), str(pag1_file)],
        None,
        perfil["id"],
        acumular=False,
    )
    assert res_auto["ok"] is True
    assert res_auto["auto_detected"] is True
    assert res_auto["detected_sheet_type"] == "matematica"
    assert res_auto["detected_pages"] == [1, 2]

    meta = json.loads((Path(perfil["caminho"]) / "metadados.json").read_text(encoding="utf-8"))
    assert "+" in meta["glifos"]
    assert "Ω" in meta["glifos"]
    assert len(meta["glifos"]["+"]) == 3
    assert len(meta["glifos"]["Ω"]) == 3

    # Tambem funciona com string vazia "" como layout_path
    res_empty = bridge.import_scan(
        [str(pag2_file), str(pag1_file)],
        "",
        perfil["id"],
        acumular=False,
    )
    assert res_empty["ok"] is True
    assert res_empty["auto_detected"] is True

    # Compatibilidade total: folha antiga sem OMR funciona ao informar layout.json manualmente
    old_p1 = _criar_folha_antiga_sem_omr(
        layout_math, 0, tmp_path / "old_p1.png", char_com_tinta="+"
    )
    old_p2 = _criar_folha_antiga_sem_omr(
        layout_math, 1, tmp_path / "old_p2.png", char_com_tinta="Ω"
    )
    res_manual = bridge.import_scan(
        [str(old_p1), str(old_p2)],
        str(layout_math_path),
        perfil["id"],
        acumular=False,
    )
    assert res_manual["ok"] is True
    assert res_manual["auto_detected"] is False


def test_import_scan_automatico_erros_sem_corromper_perfil(tmp_path: Path) -> None:
    pdf_pt = tmp_path / "pt.pdf"
    layout_pt_path = tmp_path / "layout_pt.json"
    layout_pt = gerar_folha(pdf_path=pdf_pt, layout_path=layout_pt_path, variacoes=3, tipo="pt-BR")
    pngs_pt = _rasterizar_pdf_para_pngs(pdf_pt, tmp_path / "pt_pages")

    pdf_math = tmp_path / "math.pdf"
    layout_math = gerar_folha(
        pdf_path=pdf_math, layout_path=tmp_path / "layout_math.json", variacoes=3, tipo="matematica"
    )
    pngs_math = _rasterizar_pdf_para_pngs(pdf_math, tmp_path / "math_pages")

    perfil = create_profile(tmp_path, "PerfilProtegido")
    perfil_dir = Path(perfil["caminho"])
    (perfil_dir / "U+0061").mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (24, 24), (0, 0, 0, 255)).save(perfil_dir / "U+0061" / "0.png")
    meta_inicial = json.loads((perfil_dir / "metadados.json").read_text(encoding="utf-8"))
    meta_inicial["glifos"]["a"] = [
        {
            "variacao": 0,
            "unicode": "U+0061",
            "arquivo": "U+0061/0.png",
            "largura": 24,
            "altura": 24,
            "baseline_offset": 18.0,
            "alinhamento": "base",
        }
    ]
    (perfil_dir / "metadados.json").write_text(
        json.dumps(meta_inicial, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    snapshot = (perfil_dir / "metadados.json").read_text(encoding="utf-8")

    bridge = HandwriteBridge(base_dir=tmp_path)

    # 1. Folha antiga sem OMR em modo automatico
    old_sheet = _criar_folha_antiga_sem_omr(layout_pt, 0, tmp_path / "antiga.png")
    for bad_layout in (None, ""):
        res_old = bridge.import_scan([str(old_sheet)], bad_layout, perfil["id"], acumular=True)
        assert res_old["ok"] is False
        assert res_old.get("auto_detect_failed") is True
        assert "layout" in res_old["error"].lower()
        assert (perfil_dir / "metadados.json").read_text(encoding="utf-8") == snapshot

    # 2. Mistura de tipos de folha (pt-BR + matematica)
    res_mixed = bridge.import_scan(
        [str(pngs_pt[0]), str(pngs_math[1])], None, perfil["id"], acumular=True
    )
    assert res_mixed["ok"] is False
    assert res_mixed.get("auto_detect_failed") is True
    assert res_mixed.get("omr_error_code") == "mixed_types"
    assert (perfil_dir / "metadados.json").read_text(encoding="utf-8") == snapshot

    # 3. Pagina faltando (apenas 1 de 2 de matematica)
    assert int(layout_math["num_pages"]) == 2
    res_missing = bridge.import_scan([str(pngs_math[0])], None, perfil["id"], acumular=True)
    assert res_missing["ok"] is False
    assert res_missing.get("auto_detect_failed") is True
    assert res_missing.get("omr_error_code") == "incomplete_pages"
    assert (perfil_dir / "metadados.json").read_text(encoding="utf-8") == snapshot

    # 4. Pagina duplicada ([pag1, pag1] de matematica)
    res_dup = bridge.import_scan(
        [str(pngs_math[0]), str(pngs_math[0])], None, perfil["id"], acumular=True
    )
    assert res_dup["ok"] is False
    assert res_dup.get("auto_detect_failed") is True
    assert res_dup.get("omr_error_code") == "duplicate_pages"
    assert (perfil_dir / "metadados.json").read_text(encoding="utf-8") == snapshot


def test_i18n_omr_autodetect_paridade_e_ui_html() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(langs)

    new_keys = (
        "sheets.layoutAutoPlaceholder",
        "sheets.layoutResetAuto",
        "sheets.layoutResetAutoTitle",
        "sheets.autoDetectFailed",
        "sheets.autoDetectMixedTypes",
        "sheets.autoDetectPagesMismatch",
        "sheets.scanDoneAuto",
    )

    base_keys = set(dicts["pt-BR"].keys())
    for lang in langs:
        assert set(dicts[lang].keys()) == base_keys
        for key in new_keys:
            val = dicts[lang].get(key)
            assert isinstance(val, str) and val.strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="scan-layout-field"' in html
    assert 'id="btn-clear-layout-file"' in html
    assert 'data-i18n-placeholder="sheets.layoutAutoPlaceholder"' in html


def test_omr_restrito_a_variacoes_3_e_caracteres_padrao(tmp_path: Path) -> None:
    casos_sem_omr = [
        ("matematica", 2, None, "math_v2"),
        ("en", 4, None, "en_v4"),
        ("pt-BR", 3, "abc123", "pt_custom"),
    ]
    perfil = create_profile(tmp_path, "OmrRestrito")
    bridge = HandwriteBridge(base_dir=tmp_path)

    for tipo_req, variacoes, caracteres, tag in casos_sem_omr:
        pdf_path = tmp_path / f"guia_{tag}.pdf"
        layout_path = tmp_path / f"layout_{tag}.json"
        layout = gerar_folha(
            pdf_path=pdf_path,
            layout_path=layout_path,
            variacoes=variacoes,
            caracteres=caracteres,
            tipo=tipo_req,
        )
        pngs = _rasterizar_pdf_para_pngs(pdf_path, tmp_path / f"pages_{tag}")
        assert len(pngs) == int(layout["num_pages"])

        for png_path in pngs:
            img_bgr = _ler_bgr(png_path)
            warped = retificar_pagina(img_bgr, detectar_fiduciais(img_bgr))
            assert detect_sheet_omr(warped) is None

        res_auto = bridge.import_scan(
            [str(p) for p in pngs],
            None,
            perfil["id"],
            acumular=False,
        )
        assert res_auto["ok"] is False
        assert res_auto.get("auto_detect_failed") is True
        assert res_auto.get("omr_error_code") == "detection_failed"

        res_manual = bridge.import_scan(
            [str(p) for p in pngs],
            str(layout_path),
            perfil["id"],
            acumular=False,
        )
        assert res_manual["ok"] is True
        assert res_manual["auto_detected"] is False

    # Padrao (variacoes=3, caracteres=None) continua emitindo OMR
    pdf_en = tmp_path / "guia_en_v3.pdf"
    layout_en = gerar_folha(
        pdf_path=pdf_en,
        layout_path=tmp_path / "layout_en_v3.json",
        variacoes=3,
        caracteres=None,
        tipo="en",
    )
    pngs_en = _rasterizar_pdf_para_pngs(pdf_en, tmp_path / "pages_en_v3")
    assert len(pngs_en) == int(layout_en["num_pages"])
    for expected_page, png_path in enumerate(pngs_en, start=1):
        img_bgr = _ler_bgr(png_path)
        warped = retificar_pagina(img_bgr, detectar_fiduciais(img_bgr))
        assert detect_sheet_omr(warped) == {
            "sheet_type": "en",
            "page_index": expected_page,
        }


def test_lote2_fiduciais_obstruido_rotacao_omr_e_validar_layout(tmp_path: Path) -> None:
    import pytest
    from handwrite.extractor import orientar_e_detectar_omr, validar_layout_dict

    pdf_math = tmp_path / "math_rot.pdf"
    layout_math = gerar_folha(
        pdf_path=pdf_math,
        layout_path=tmp_path / "layout_math_rot.json",
        variacoes=3,
        tipo="matematica",
    )
    pngs_math = _rasterizar_pdf_para_pngs(pdf_math, tmp_path / "math_rot_pages")
    pag1_bgr = _ler_bgr(pngs_math[0])
    pag2_bgr = _ler_bgr(pngs_math[1])

    # 1. Fiducial obstruido + barra OMR presente -> deve lancar ValueError (nao usar celulas OMR)
    obstruida = pag1_bgr.copy()
    oh, ow = obstruida.shape[:2]
    sx = ow / float(PAGE_W_MM)
    sy = oh / float(PAGE_H_MM)
    fx, fy = FIDUCIALS_MM["bottom_right"]
    half_x = int(round(FIDUCIALS_MM["size_mm"] * sx))
    half_y = int(round(FIDUCIALS_MM["size_mm"] * sy))
    cv2.rectangle(
        obstruida,
        (int(fx * sx) - half_x, int(fy * sy) - half_y),
        (int(fx * sx) + half_x, int(fy * sy) + half_y),
        (255, 255, 255),
        -1,
    )
    with pytest.raises(ValueError):
        detectar_fiduciais(obstruida)

    # 2. Quadrilatero de area < 5% deve lancar ValueError
    pequeno = np.full((1200, 900, 3), 255, dtype=np.uint8)
    for px, py in ((100, 100), (260, 100), (260, 260), (100, 260)):
        cv2.rectangle(pequeno, (px - 15, py - 15), (px + 15, py + 15), (0, 0, 0), -1)
    with pytest.raises(ValueError):
        detectar_fiduciais(pequeno)

    # 3. Gradiente forte de sombra continua detectavel via normalizar_iluminacao
    warped_p1 = retificar_pagina(pag1_bgr, detectar_fiduciais(pag1_bgr))
    gx = np.linspace(1.0, 0.45, warped_p1.shape[1], dtype=np.float32)[None, :, None]
    sombra_forte = np.clip(warped_p1.astype(np.float32) * gx, 0, 255).astype(np.uint8)
    assert detect_sheet_omr(sombra_forte) == {"sheet_type": "matematica", "page_index": 1}

    # 4. Rotacao 180° e 90° paisagem detectadas e propagadas para extrair_glifos
    _desenhar_tinta_em_celula(pag1_bgr, layout_math, 0, "+")
    _desenhar_tinta_em_celula(pag2_bgr, layout_math, 1, "Ω")

    rot180_p1 = cv2.rotate(pag1_bgr, cv2.ROTATE_180)
    rot90_p2 = cv2.rotate(pag2_bgr, cv2.ROTATE_90_CLOCKWISE)

    assert detect_sheet_omr(rot180_p1, include_rotation=True) == {
        "sheet_type": "matematica",
        "page_index": 1,
        "rotation_deg": 180,
    }
    res_orient_90 = orientar_e_detectar_omr(rot90_p2)
    assert res_orient_90 is not None
    assert res_orient_90[1] == {
        "sheet_type": "matematica",
        "page_index": 2,
        "rotation_deg": 270,
    }

    p1_file = _salvar_bgr(rot180_p1, tmp_path / "rot180_p1.png")
    p2_file = _salvar_bgr(rot90_p2, tmp_path / "rot90_p2.png")
    perfil = create_profile(tmp_path, "AutoRot")
    bridge = HandwriteBridge(base_dir=tmp_path)
    res_imp = bridge.import_scan([str(p2_file), str(p1_file)], None, perfil["id"], acumular=False)
    assert res_imp["ok"] is True
    assert res_imp["auto_detected"] is True
    assert res_imp["detected_sheet_type"] == "matematica"
    meta = json.loads((Path(perfil["caminho"]) / "metadados.json").read_text(encoding="utf-8"))
    assert "+" in meta["glifos"] and len(meta["glifos"]["+"]) == 3
    assert "Ω" in meta["glifos"] and len(meta["glifos"]["Ω"]) == 3

    # 5. validar_layout_dict: baseline_rel/ratio em (0, 1) e canonical_size_px inteiro >= 100
    base_layout = {
        "page_size_mm": [210, 297],
        "canonical_size_px": [2480, 3508],
        "fiducials_mm": FIDUCIALS_MM,
        "cells": [
            {
                "page": 0,
                "char": "a",
                "unicode": "U+0061",
                "variation": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.1,
                "h": 0.1,
                "baseline_rel": 0.72,
                "baseline_ratio": 0.72,
            }
        ],
    }
    assert validar_layout_dict(base_layout) is base_layout
    for bad_can in ([99, 3508], [2480.0, 3508], [True, 3508]):
        bad = json.loads(json.dumps(base_layout))
        bad["canonical_size_px"] = bad_can
        with pytest.raises(ValueError):
            validar_layout_dict(bad)
    for bad_base in (0.0, 1.0, -0.1, float("nan"), float("inf"), True):
        bad = {
            **base_layout,
            "cells": [{**base_layout["cells"][0], "baseline_rel": bad_base}],
        }
        with pytest.raises(ValueError):
            validar_layout_dict(bad)
