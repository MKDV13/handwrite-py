from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from _i18n_helper import _extract_i18n_dictionaries
from handwrite.bridge import HandwriteBridge

UI_DIR = ROOT_DIR / "ui"
INDEX_PATH = UI_DIR / "index.html"
APP_CSS_PATH = UI_DIR / "styles" / "app.css"
TOKENS_PATH = UI_DIR / "styles" / "tokens.css"
APP_ICON_PATH = UI_DIR / "assets" / "app-icon.png"
I18N_PATH = UI_DIR / "js" / "i18n.js"
SPEC_PATH = ROOT_DIR / "HandwritePy.spec"


def _sample_continuous_state(text: str = "Rascunho contínuo de teste") -> dict:
    return {
        "mode": "continuous",
        "segments": [[text, "#141414"]],
        "cor_padrao": "#141414",
        "profile": "demo",
        "papel_preset": "Pauta Universitária (7 mm)",
        "pauta": True,
        "pauta_mm": 7.0,
        "escala": 0.68,
        "espacamento": 0.85,
        "latex": True,
        "ritmo_humano": True,
        "micro_variacao": 0.5,
        "centralizar_equacoes": True,
        "pular_primeira_linha": False,
        "regions": [],
        "figures": [],
    }


def _sample_regions_state() -> dict:
    return {
        "mode": "pdf_regions",
        "segments": [],
        "cor_padrao": "#1D4ED8",
        "profile": "demo",
        "papel_preset": "Sem pauta",
        "pauta": False,
        "pauta_mm": 8.0,
        "escala": 0.62,
        "espacamento": 0.85,
        "latex": True,
        "ritmo_humano": True,
        "micro_variacao": 0.4,
        "centralizar_equacoes": True,
        "pular_primeira_linha": False,
        "figures": [],
        "regions": [
            {
                "id": "r_1",
                "label": "Q1",
                "page": 0,
                "x": 0.1,
                "y": 0.2,
                "w": 0.4,
                "h": 0.12,
                "text": "Resposta um",
                "cor_hex": "#1D4ED8",
                "align": "left",
                "valign": "top",
                "bg_fill": "transparent",
            },
            {
                "id": "r_2",
                "label": "Q2",
                "page": 1,
                "x": 0.15,
                "y": 0.5,
                "w": 0.5,
                "h": 0.18,
                "text": "Resposta dois",
                "cor_hex": "#B91C1C",
                "align": "center",
                "valign": "middle",
                "bg_fill": "white",
            },
        ],
    }


def test_autosave_continuous_mode_and_no_tmp_leftovers(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    assert bridge.get_autosave_draft_info() == {"ok": True, "error": None, "has_draft": False, "meta": None}

    draft_text = "Linha 1\nLinha 2 de rascunho"
    save_res = bridge.save_autosave_draft(
        {
            "state": _sample_continuous_state(draft_text),
            "source_project_path": None,
            "source_project_name": None,
        }
    )
    assert save_res["ok"] is True
    assert save_res["saved"] is True
    assert save_res["skipped"] is False

    autosave_dir = tmp_path / "autosave"
    assert (autosave_dir / "recovery.hwpy").is_file()
    assert (autosave_dir / "recovery_meta.json").is_file()
    assert list(autosave_dir.glob("*.tmp")) == []

    info = bridge.get_autosave_draft_info()
    assert info["ok"] is True
    assert info["has_draft"] is True
    meta = info["meta"]
    assert meta["mode"] == "continuous"
    assert meta["region_count"] == 0
    assert meta["char_count"] == len(draft_text)
    assert meta["source_project_path"] is None
    assert isinstance(meta["saved_at"], str) and "T" in meta["saved_at"]


def test_autosave_regions_crash_recovery_new_instance_preserves_original(
    tmp_path: Path,
) -> None:
    bridge1 = HandwriteBridge(base_dir=tmp_path)
    original_path = tmp_path / "meu_projeto.hwpy"
    original_state = _sample_continuous_state("Conteúdo original salvo")
    saved_orig = bridge1.save_project(original_state, str(original_path))
    assert saved_orig["ok"] is True
    original_bytes = original_path.read_bytes()

    regions_state = _sample_regions_state()
    res = bridge1.save_autosave_draft(
        {
            "state": regions_state,
            "source_project_path": str(original_path),
            "source_project_name": original_path.name,
        }
    )
    assert res["ok"] is True
    assert res["saved"] is True
    assert original_path.read_bytes() == original_bytes

    # Simula reabertura após crash com nova instância do bridge
    bridge2 = HandwriteBridge(base_dir=tmp_path)
    info = bridge2.get_autosave_draft_info()
    assert info["ok"] is True
    assert info["has_draft"] is True
    assert info["meta"]["mode"] == "pdf_regions"
    assert info["meta"]["region_count"] == 2
    assert info["meta"]["char_count"] == len("Resposta um") + len("Resposta dois")
    assert info["meta"]["source_project_path"] == str(original_path)
    assert info["meta"]["source_project_name"] == original_path.name

    restored = bridge2.restore_autosave_draft()
    assert restored["ok"] is True
    assert restored["source_project_path"] == str(original_path)
    assert restored["source_project_name"] == original_path.name
    assert restored["state"]["mode"] == "pdf_regions"
    assert len(restored["state"]["regions"]) == 2
    assert restored["state"]["regions"][0]["text"] == "Resposta um"
    assert restored["state"]["regions"][1]["text"] == "Resposta dois"
    assert bridge2.is_dirty() is True
    assert original_path.read_bytes() == original_bytes


def test_autosave_skips_when_lock_busy(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    assert bridge._autosave_lock.acquire(blocking=False)
    try:
        res = bridge.save_autosave_draft({"state": _sample_continuous_state("Ocupado")})
        assert res["ok"] is True
        assert res["saved"] is False
        assert res["skipped"] is True
    finally:
        bridge._autosave_lock.release()


def test_autosave_cleared_by_clear_save_project_and_shutdown(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    autosave_dir = tmp_path / "autosave"

    # 1. clear_autosave_draft remove rascunho e .tmp residuais e é idempotente
    assert bridge.save_autosave_draft({"state": _sample_continuous_state("A")})["saved"] is True
    leftover_tmp = autosave_dir / "residual.tmp"
    leftover_tmp.write_text("partial", encoding="utf-8")
    cleared = bridge.clear_autosave_draft()
    assert cleared["ok"] is True
    assert cleared["cleared"] is True
    assert not leftover_tmp.exists()
    assert bridge.get_autosave_draft_info()["has_draft"] is False
    assert bridge.clear_autosave_draft()["ok"] is True

    # 2. save_project remove rascunho pendente automaticamente
    assert bridge.save_autosave_draft({"state": _sample_continuous_state("B")})["saved"] is True
    assert bridge.get_autosave_draft_info()["has_draft"] is True
    out_hwpy = tmp_path / "salvo.hwpy"
    assert bridge.save_project(_sample_continuous_state("B final"), str(out_hwpy))["ok"] is True
    assert bridge.get_autosave_draft_info()["has_draft"] is False

    # 3. shutdown limpo remove rascunho pendente automaticamente
    assert bridge.save_autosave_draft({"state": _sample_continuous_state("C")})["saved"] is True
    assert bridge.get_autosave_draft_info()["has_draft"] is True
    assert bridge.shutdown(timeout=1.0)["ok"] is True
    assert not (autosave_dir / "recovery.hwpy").exists()
    assert not (autosave_dir / "recovery_meta.json").exists()


def test_autosave_corrupted_files_cleanup_without_raising(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    autosave_dir = tmp_path / "autosave"
    autosave_dir.mkdir(parents=True, exist_ok=True)
    draft_path = autosave_dir / "recovery.hwpy"
    meta_path = autosave_dir / "recovery_meta.json"

    # recovery.hwpy corrompido/truncado
    draft_path.write_text("{corrompido", encoding="utf-8")
    meta_path.write_text(
        json.dumps({"saved_at": "2027-01-02T17:00:00-03:00", "mode": "continuous"}),
        encoding="utf-8",
    )
    res1 = bridge.get_autosave_draft_info()
    assert res1["ok"] is True
    assert res1["has_draft"] is False
    assert not draft_path.exists()
    assert not meta_path.exists()

    # recovery_meta.json corrompido com recovery.hwpy válido
    assert bridge.save_autosave_draft({"state": _sample_continuous_state("Válido")})["saved"] is True
    meta_path.write_text("{invalido", encoding="utf-8")
    res2 = bridge.get_autosave_draft_info()
    assert res2["ok"] is True
    assert res2["has_draft"] is False
    assert not draft_path.exists()
    assert not meta_path.exists()


def test_topbar_real_icon_and_shortcuts_modal_layout() -> None:
    assert APP_ICON_PATH.is_file()
    with Image.open(APP_ICON_PATH) as img:
        assert img.format == "PNG"
        assert img.width >= 64 and img.height >= 64

    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    assert "('ui', 'ui')" in spec_text

    html = INDEX_PATH.read_text(encoding="utf-8")
    brand_match = re.search(r'<div class="brand">(.*?)</div>', html, re.DOTALL)
    assert brand_match is not None
    brand_markup = brand_match.group(1)
    assert 'src="assets/app-icon.png"' in brand_markup
    assert ">H<" not in brand_markup

    css = APP_CSS_PATH.read_text(encoding="utf-8")
    assert "min(860px, 94vw)" in css
    assert "max-width: 860px;" in css
    assert "#shortcuts-modal .modal-card-shortcuts" in css
    assert re.search(
        r"@media\s*\(max-width:\s*760px\)\s*\{[^}]*\.shortcuts-grid\s*\{[^}]*grid-template-columns:\s*1fr;",
        css,
        re.DOTALL,
    )
    desc_block = re.search(r"\.shortcut-desc\s*\{([^}]*)\}", css)
    assert desc_block is not None
    assert "min-width: 0;" in desc_block.group(1)
    assert "word-break: normal;" in desc_block.group(1)
    assert "overflow-wrap: break-word;" in desc_block.group(1)

    keys_block = re.search(r"\.shortcut-keys\s*\{([^}]*)\}", css)
    assert keys_block is not None
    assert "flex-wrap: wrap;" in keys_block.group(1)
    assert "max-width: 52%;" in keys_block.group(1)

    # Zero cores hex/rgba hardcoded em app.css fora de tokens --*
    color_literal = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
    for line in css.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or stripped.startswith("/*") or stripped.startswith("*"):
            continue
        assert color_literal.search(line) is None, line


def test_lote7c_js_security_and_locale_parity() -> None:
    frontend_js = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [
            UI_DIR / "js" / "app.js",
            UI_DIR / "js" / "project_io.js",
            UI_DIR / "js" / "pdf_regions.js",
        ]
    )
    forbidden = re.compile(
        r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|"
        r"URL\.createObjectURL|Promise\.all(?:Settled)?|Promise\.race|"
        r"window\.prompt|\bprompt\s*\(",
        re.IGNORECASE,
    )
    assert forbidden.search(frontend_js) is None
    assert re.search(
        r"https?://",
        INDEX_PATH.read_text(encoding="utf-8")
        + TOKENS_PATH.read_text(encoding="utf-8")
        + APP_CSS_PATH.read_text(encoding="utf-8"),
        re.IGNORECASE,
    ) is None

    dictionaries = _extract_i18n_dictionaries(I18N_PATH)
    baseline = dictionaries["pt-BR"]
    required_autosave_keys = {
        "autosave.recoveryTitle",
        "autosave.recoveryMessageContinuous",
        "autosave.recoveryMessageRegions",
        "autosave.restoreBtn",
        "autosave.discardBtn",
        "autosave.restoredToast",
        "autosave.discardedToast",
        "autosave.restoreErrorToast",
    }
    assert required_autosave_keys <= set(baseline)
    for lang, dictionary in dictionaries.items():
        assert set(dictionary) == set(baseline), lang
        for key in required_autosave_keys:
            assert set(re.findall(r"\{([^{}]+)\}", dictionary[key])) == set(
                re.findall(r"\{([^{}]+)\}", baseline[key])
            ), (lang, key)
