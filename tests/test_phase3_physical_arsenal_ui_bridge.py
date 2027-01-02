"""Testes dedicados do Lote 3D: persistencia .hwpy, bridge e controles de UI nos 5 idiomas."""

from __future__ import annotations

import base64
import io
import json
import sys
import zipfile
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import PAPER_PRESETS, HandwriteBridge  # noqa: E402
from handwrite.paper import mm_to_pt  # noqa: E402
from handwrite.projects import (  # noqa: E402
    DEFAULT_PROJECT_STATE,
    PROCEDURAL_PAPER_PRESETS,
    VALID_FINISH_MODES,
    VALID_FOLD_MODES,
    VALID_PAPER_STYLES,
    VALID_PEN_INSTRUMENTS,
    load_project,
    save_project,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"

PROCEDURAL_IDS = (
    "grid_5mm",
    "dot_grid_5mm",
    "millimeter",
    "binder_holes",
    "parchment_aged",
    "kraft_vintage",
)


def _make_sample_pdf(path: Path, num_pages: int = 1) -> Path:
    c = Canvas(str(path), pagesize=(mm_to_pt(210.0), mm_to_pt(297.0)))
    for idx in range(num_pages):
        c.setFillColorRGB(0.98, 0.98, 0.97)
        c.rect(0, 0, mm_to_pt(210.0), mm_to_pt(297.0), stroke=0, fill=1)
        c.setFillColorRGB(0.08, 0.08, 0.08)
        c.setFont("Helvetica", 14)
        c.drawString(48, mm_to_pt(270.0), f"Lote 3D Page {idx + 1}")
        c.showPage()
    c.save()
    return path


def _decode_data_url_image(data_url: str) -> Image.Image:
    assert data_url.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(data_url.split(",", 1)[1])
    img = Image.open(io.BytesIO(raw))
    img.load()
    return img


# ---------------------------------------------------------------------------
# 1. Persistencia .hwpy (projects.py)
# ---------------------------------------------------------------------------


def test_defaults_and_roundtrip_hwpy(tmp_path: Path) -> None:
    assert DEFAULT_PROJECT_STATE["pen_instrument"] == "ballpoint"
    assert DEFAULT_PROJECT_STATE["paper_style"] == "ruled"
    assert DEFAULT_PROJECT_STATE["fold_mode"] == "none"
    assert DEFAULT_PROJECT_STATE["finish_mode"] == "clean"
    assert DEFAULT_PROJECT_STATE["modo_escaneado"] is False

    out_hwpy = save_project(
        tmp_path / "lote3d_roundtrip.hwpy",
        {
            "segments": [["Teste do arsenal fisico.", "#141414"]],
            "pen_instrument": "fountain",
            "paper_preset": "parchment_aged",
            "fold_mode": "trifold",
            "finish_mode": "desk_photo",
        },
    )
    loaded = load_project(out_hwpy)
    assert loaded["pen_instrument"] == "fountain"
    assert loaded["papel_preset"] == "parchment_aged"
    assert loaded["paper_style"] == "parchment_aged"
    assert loaded["pauta"] is False
    assert loaded["fold_mode"] == "trifold"
    assert loaded["finish_mode"] == "desk_photo"
    assert loaded["modo_escaneado"] is True


def test_procedural_paper_derivation_and_custom_paper_preservation(
    tmp_path: Path,
) -> None:
    for pid in ("grid_5mm", "dot_grid_5mm", "millimeter"):
        hwpy = save_project(
            tmp_path / f"{pid}.hwpy",
            {
                "segments": [["Grade 5mm", "#141414"]],
                "paper_preset": pid,
            },
        )
        loaded = load_project(hwpy)
        assert loaded["papel_preset"] == pid
        assert loaded["paper_style"] == pid
        assert loaded["pauta"] is True
        assert loaded["pauta_mm"] == 5.0

    # binder_holes -> 7.0 mm
    binder_hwpy = save_project(
        tmp_path / "binder.hwpy",
        {"segments": [["Fichario", "#141414"]], "papel_preset": "binder_holes"},
    )
    loaded_binder = load_project(binder_hwpy)
    assert loaded_binder["paper_style"] == "binder_holes"
    assert loaded_binder["pauta"] is True
    assert loaded_binder["pauta_mm"] == 7.0

    # kraft_vintage -> sem pauta
    kraft_hwpy = save_project(
        tmp_path / "kraft.hwpy",
        {"segments": [["Kraft", "#141414"]], "papel_preset": "kraft_vintage"},
    )
    loaded_kraft = load_project(kraft_hwpy)
    assert loaded_kraft["paper_style"] == "kraft_vintage"
    assert loaded_kraft["pauta"] is False

    # Fundo personalizado preserva paper_style=None
    custom_bg = tmp_path / "folha_custom.png"
    Image.new("RGB", (100, 140), (255, 255, 255)).save(custom_bg)
    custom_hwpy = save_project(
        tmp_path / "custom.hwpy",
        {
            "segments": [["Custom", "#141414"]],
            "papel_preset": "Folha personalizada (PDF/Img)",
            "fundo_personalizado": str(custom_bg),
            "pauta": False,
            "pauta_mm": None,
        },
    )
    loaded_custom = load_project(custom_hwpy)
    assert loaded_custom["paper_style"] is None
    assert loaded_custom["fundo_personalizado"] == str(custom_bg)


def test_legacy_hwpy_retrocompatibility_and_invalid_fallbacks(
    tmp_path: Path,
) -> None:
    legacy_scan_true = tmp_path / "legacy_scan_true.hwpy"
    legacy_scan_true.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "segments": [["Legado scan", "#141414"]],
                "papel_preset": "Pauta Universitária (7 mm)",
                "pauta": True,
                "pauta_mm": 7.0,
                "modo_escaneado": True,
            }
        ),
        encoding="utf-8",
    )
    loaded_true = load_project(legacy_scan_true)
    assert loaded_true["finish_mode"] == "flat_scanner"
    assert loaded_true["modo_escaneado"] is True
    assert loaded_true["pen_instrument"] == "ballpoint"
    assert loaded_true["fold_mode"] == "none"
    assert loaded_true["paper_style"] == "ruled"

    legacy_scan_false = tmp_path / "legacy_scan_false.hwpy"
    legacy_scan_false.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "segments": [["Legado limpo", "#141414"]],
                "papel_preset": "Sem pauta",
                "modo_escaneado": False,
            }
        ),
        encoding="utf-8",
    )
    loaded_false = load_project(legacy_scan_false)
    assert loaded_false["finish_mode"] == "clean"
    assert loaded_false["modo_escaneado"] is False
    assert loaded_false["paper_style"] == "blank"
    assert loaded_false["pauta"] is False

    # Fallbacks seguros para valores invalidos
    invalid_hwpy = save_project(
        tmp_path / "invalid.hwpy",
        {
            "segments": [["Invalido", "#141414"]],
            "pen_instrument": "spray_can",
            "fold_mode": "origami_crane",
            "finish_mode": "xerox_90s",
        },
    )
    loaded_invalid = load_project(invalid_hwpy)
    assert loaded_invalid["pen_instrument"] == "ballpoint"
    assert loaded_invalid["fold_mode"] == "none"
    assert loaded_invalid["finish_mode"] == "clean"
    assert loaded_invalid["modo_escaneado"] is False


# ---------------------------------------------------------------------------
# 2. Bridge (Continuo & Regioes)
# ---------------------------------------------------------------------------


def test_bridge_initial_state_and_paper_presets(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    init_state = bridge.get_initial_state()
    assert init_state["ok"] is True
    assert json.dumps(init_state)

    assert tuple(init_state["pen_instruments"]) == VALID_PEN_INSTRUMENTS
    assert tuple(init_state["paper_styles"]) == VALID_PAPER_STYLES
    assert tuple(init_state["fold_modes"]) == VALID_FOLD_MODES
    assert tuple(init_state["finish_modes"]) == VALID_FINISH_MODES

    legacy_keys = (
        "Pauta Compacta (6 mm)",
        "Pauta Universitária (7 mm)",
        "Pauta Almaço (8 mm)",
        "Pauta Larga (10 mm)",
        "Sem pauta",
        "Folha personalizada (PDF/Img)",
    )
    for k in legacy_keys:
        assert k in PAPER_PRESETS
    for k in PROCEDURAL_IDS:
        assert k in PAPER_PRESETS
        assert k in PROCEDURAL_PAPER_PRESETS
        assert PAPER_PRESETS[k]["paper_style"] == k

    preset_labels = {entry["label"] for entry in init_state["paper_presets"]}
    assert set(legacy_keys).issubset(preset_labels)
    assert set(PROCEDURAL_IDS).issubset(preset_labels)

    defaults = init_state["defaults"]
    assert defaults["pen_instrument"] == "ballpoint"
    assert defaults["paper_style"] == "ruled"
    assert defaults["fold_mode"] == "none"
    assert defaults["finish_mode"] == "clean"
    assert defaults["modo_escaneado"] is False


def test_bridge_continuous_preview_and_exports(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    # Preview Continuo com pencil + grid_5mm + single_fold + desk_photo
    prev_res = bridge.render_preview(
        {
            "profile": str(DEMO_DIR),
            "segments": [["Teste continuo 3D.", "#141414"]],
            "pen_instrument": "pencil",
            "paper_preset": "grid_5mm",
            "fold_mode": "single_fold",
            "finish_mode": "desk_photo",
            "seed": 42,
        }
    )
    assert prev_res["ok"] is True
    assert prev_res["image"] is not None
    img = _decode_data_url_image(prev_res["image"])
    try:
        assert img.width > 100 and img.height > 100
    finally:
        img.close()

    # Export PDF Continuo com parchment_aged + fountain + trifold + desk_photo
    pdf_dir = tmp_path / "export_pdf_cont"
    pdf_dir.mkdir()
    pdf_path = pdf_dir / "arsenal.pdf"
    exp_pdf = bridge.export_pdf(
        {
            "profile": str(DEMO_DIR),
            "segments": [["Pergaminho com pena tinteiro.", "#1D4ED8"]],
            "pen_instrument": "fountain",
            "paper_preset": "parchment_aged",
            "fold_mode": "trifold",
            "finish_mode": "desk_photo",
            "seed": 99,
        },
        output_path=str(pdf_path),
    )
    assert exp_pdf["ok"] is True
    assert pdf_path.is_file()
    assert pdf_path.read_bytes().startswith(b"%PDF")
    assert len(PdfReader(str(pdf_path)).pages) >= 1
    assert list(pdf_dir.glob("*.png")) == []

    # Export PNGs Continuo
    png_dir = tmp_path / "export_pngs_cont"
    exp_pngs = bridge.export_images_folder(
        {
            "profile": str(DEMO_DIR),
            "segments": [["Export PNG arsenal.", "#141414"]],
            "pen_instrument": "gel",
            "paper_preset": "dot_grid_5mm",
            "fold_mode": "single_fold",
            "finish_mode": "flat_scanner",
            "seed": 7,
        },
        output_dir=str(png_dir),
    )
    assert exp_pngs["ok"] is True
    assert exp_pngs["num_pages"] >= 1
    assert all(Path(p).is_file() for p in exp_pngs["files"])

    # Export CBZ Continuo
    cbz_path = tmp_path / "export_cont.cbz"
    exp_cbz = bridge.export_cbz(
        {
            "profile": str(DEMO_DIR),
            "segments": [["Export CBZ arsenal.", "#141414"]],
            "pen_instrument": "marker",
            "paper_preset": "kraft_vintage",
            "fold_mode": "none",
            "finish_mode": "clean",
            "seed": 11,
        },
        output_path=str(cbz_path),
    )
    assert exp_cbz["ok"] is True
    assert cbz_path.is_file()
    with zipfile.ZipFile(cbz_path, "r") as zf:
        assert len(zf.namelist()) >= 1


def test_bridge_pdf_regions_preview_and_exports(tmp_path: Path) -> None:
    src_pdf = _make_sample_pdf(tmp_path / "lista.pdf", num_pages=1)
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    loaded = bridge.load_pdf_regions_document(str(src_pdf))
    assert loaded["ok"] is True

    payload = {
        "mode": "pdf_regions",
        "profile": str(DEMO_DIR),
        "pen_instrument": "marker",
        "finish_mode": "desk_photo",
        "scan_effect_scope": "ink_only",
        "seed": 21,
        "regions": [
            {
                "id": "Q1",
                "label": "Q1",
                "page": 0,
                "x": 0.1,
                "y": 0.2,
                "w": 0.75,
                "h": 0.25,
                "text": "Resposta com marcador.",
            }
        ],
    }

    prev = bridge.render_pdf_regions_preview(payload)
    assert prev["ok"] is True
    assert prev["page_image"] is not None
    img = _decode_data_url_image(prev["page_image"])
    try:
        assert img.width > 100 and img.height > 100
    finally:
        img.close()

    out_pdf_dir = tmp_path / "regions_pdf"
    out_pdf_dir.mkdir()
    out_pdf = out_pdf_dir / "lista_out.pdf"
    exp_pdf = bridge.export_pdf(payload, output_path=str(out_pdf))
    assert exp_pdf["ok"] is True
    assert out_pdf.is_file()
    assert out_pdf.read_bytes().startswith(b"%PDF")
    assert list(out_pdf_dir.glob("*.png")) == []

    out_png_dir = tmp_path / "regions_png"
    exp_png = bridge.export_images_folder(payload, output_dir=str(out_png_dir))
    assert exp_png["ok"] is True
    assert exp_png["num_pages"] == 1
    assert Path(exp_png["files"][0]).is_file()

    out_cbz = tmp_path / "regions_out.cbz"
    exp_cbz = bridge.export_cbz(payload, output_path=str(out_cbz))
    assert exp_cbz["ok"] is True
    assert out_cbz.is_file()
    with zipfile.ZipFile(out_cbz, "r") as zf:
        assert len(zf.namelist()) == 1


# ---------------------------------------------------------------------------
# 3. UI & Paridade dos 5 Locales
# ---------------------------------------------------------------------------


def test_ui_controls_and_i18n_parity() -> None:
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="select-pen-instrument"' in html
    assert 'id="select-fold-mode"' in html
    assert 'id="select-finish-mode"' in html
    assert 'id="select-paper-preset"' in html
    assert 'id="chk-escaneado"' not in html

    for val in VALID_PEN_INSTRUMENTS:
        assert f'value="{val}"' in html
    for val in VALID_FOLD_MODES:
        assert f'value="{val}"' in html
    for val in VALID_FINISH_MODES:
        assert f'value="{val}"' in html
    for pid in PROCEDURAL_IDS:
        assert f'value="{pid}"' in html
        assert f'data-i18n="paper.{pid}"' in html

    required_keys = (
        "write.instrumentLabel",
        "write.instrumentAria",
        "write.instrumentBallpoint",
        "write.instrumentPencil",
        "write.instrumentFountain",
        "write.instrumentGel",
        "write.instrumentMarker",
        "write.foldLabel",
        "write.foldNone",
        "write.foldSingle",
        "write.foldTrifold",
        "write.finishLabel",
        "write.finishClean",
        "write.finishFlatScanner",
        "write.finishDeskPhoto",
        "paper.grid_5mm",
        "paper.dot_grid_5mm",
        "paper.millimeter",
        "paper.binder_holes",
        "paper.parchment_aged",
        "paper.kraft_vintage",
    )

    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)
    base_keys = set(dicts["pt-BR"].keys())
    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys
        for key in required_keys:
            assert key in lang_dict and str(lang_dict[key]).strip() != ""

    for js_name in ("app.js", "pdf_regions.js"):
        src = (ROOT_DIR / "ui" / "js" / js_name).read_text(encoding="utf-8")
        for forbidden in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "Promise.all",
            "Promise.race",
        ):
            assert forbidden not in src, f"{forbidden} encontrado em {js_name}"
