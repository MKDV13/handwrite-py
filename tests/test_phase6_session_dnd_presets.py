"""Testes do Lote 6B: protecao ao fechar, geometria, Ctrl+S, recentes, presets globais e D&D."""

from __future__ import annotations

import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from pypdf import PdfWriter

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as app_main  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402

INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
PROJECT_IO_JS_PATH = ROOT_DIR / "ui" / "js" / "project_io.js"
PDF_REGIONS_JS_PATH = ROOT_DIR / "ui" / "js" / "pdf_regions.js"
DND_JS_PATH = ROOT_DIR / "ui" / "js" / "dnd.js"
MODALS_JS_PATH = ROOT_DIR / "ui" / "js" / "modals.js"
LOCALES_DIR = ROOT_DIR / "ui" / "js" / "locales"
I18N_JS_PATH = ROOT_DIR / "ui" / "js" / "i18n.js"

VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class _SimpleIdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.all_ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id") is not None:
            self.all_ids.append(str(attr_map["id"]))

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id") is not None:
            self.all_ids.append(str(attr_map["id"]))


def _make_blank_pdf(path: Path, pages: int = 2) -> Path:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def test_decidir_fechamento_janela_all_branches() -> None:
    prompt_calls: list[int] = []
    save_calls: list[int] = []

    def prompt(answer: str):
        def _fn() -> str:
            prompt_calls.append(1)
            return answer

        return _fn

    def trigger_save() -> None:
        save_calls.append(1)

    # Limpo: fecha direto sem perguntar
    assert app_main.decidir_fechamento_janela(False, prompt("cancel"), trigger_save) is True
    assert prompt_calls == []
    assert save_calls == []

    # Sujo + descartar: fecha sem salvar
    assert app_main.decidir_fechamento_janela(True, prompt("discard"), trigger_save) is True
    assert len(prompt_calls) == 1
    assert save_calls == []

    # Sujo + cancelar: impede fechamento
    assert app_main.decidir_fechamento_janela(True, prompt("cancel"), trigger_save) is False
    assert len(prompt_calls) == 2
    assert save_calls == []

    # Sujo + salvar: impede fechamento imediato e aciona fluxo async de salvar+fechar
    assert app_main.decidir_fechamento_janela(True, prompt("save"), trigger_save) is False
    assert len(prompt_calls) == 3
    assert len(save_calls) == 1


def test_resolver_geometria_janela_salva_clamping_and_fallback() -> None:
    work_area = (0, 0, 1920, 1040)

    # Geometria valida dentro do work area
    valid = app_main.resolver_geometria_janela_salva(
        {"width": 1280, "height": 760, "x": 120, "y": 80, "maximized": True},
        work_area,
    )
    assert valid == {
        "width": 1280,
        "height": 760,
        "x": 120,
        "y": 80,
        "maximized": True,
        "restored": True,
    }

    # Geometria fora da tela (monitor desconectado) deve ser clampada para dentro
    offscreen = app_main.resolver_geometria_janela_salva(
        {"width": 1100, "height": 700, "x": 3800, "y": -500, "maximized": False},
        work_area,
    )
    assert offscreen["restored"] is True
    assert offscreen["x"] == 1920 - 1100
    assert offscreen["y"] == 0
    assert offscreen["x"] + offscreen["width"] <= 1920
    assert offscreen["y"] + offscreen["height"] <= 1040

    # Geometria menor que o minimo (860x560) sobe para o minimo permitido
    tiny = app_main.resolver_geometria_janela_salva(
        {"width": 400, "height": 300, "x": 10, "y": 10, "maximized": False},
        work_area,
    )
    assert tiny["width"] == app_main.MIN_WINDOW_WIDTH
    assert tiny["height"] == app_main.MIN_WINDOW_HEIGHT
    assert tiny["restored"] is True

    # Geometria invalida/corrompida/ausente cai para inicial segura
    def_w, def_h = app_main.calcular_geometria_janela_inicial(1920, 1040)
    for bad in (None, "invalid", {"width": -10, "height": 600}, {"width": True, "height": 700}):
        fallback = app_main.resolver_geometria_janela_salva(bad, work_area)
        assert fallback["restored"] is False
        assert fallback["width"] == def_w
        assert fallback["height"] == def_h
        assert fallback["maximized"] is False


def test_dirty_state_close_strings_and_ctrl_s_preserves_pdf_document(
    tmp_path: Path,
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    assert bridge.is_dirty() is False
    assert bridge.set_dirty_state(True)["dirty"] is True
    assert bridge.is_dirty() is True
    assert bridge.set_dirty_state(False)["dirty"] is False
    assert bridge.is_dirty() is False

    # Strings localizadas de confirmacao nos 5 idiomas
    for lang in ("pt-BR", "en", "es", "ru", "fr"):
        s = bridge.get_close_confirm_strings(lang)
        assert s["title"].strip() != ""
        assert s["message"].strip() != ""

    # Fix do Ctrl+S: salvar em modo continuous preservando pdf_document e regioes
    pdf_file = _make_blank_pdf(tmp_path / "lista.pdf", pages=2)
    loaded_doc = bridge.load_pdf_regions_document(str(pdf_file))
    assert loaded_doc["ok"] is True

    regions = [
        {
            "id": "r_1",
            "label": "Q1",
            "page": 0,
            "x": 0.1,
            "y": 0.2,
            "w": 0.5,
            "h": 0.12,
            "text": "Resposta preservada",
        }
    ]
    proj_path = tmp_path / "preservado.hwpy"
    bridge.set_dirty_state(True)
    save_res = bridge.save_project(
        {
            "mode": "continuous",
            "profile": "demo",
            "segments": [["Anotacoes", "#141414"]],
            "regions": regions,
            "pdf_document": loaded_doc["document"],
        },
        path=str(proj_path),
    )
    assert save_res["ok"] is True
    assert bridge.is_dirty() is False

    raw_saved = json.loads(proj_path.read_text(encoding="utf-8"))
    assert raw_saved["mode"] == "continuous"
    assert raw_saved["pdf_document"] is not None
    assert raw_saved["pdf_document"]["page_count"] == 2
    assert len(raw_saved["regions"]) == 1
    assert raw_saved["regions"][0]["text"] == "Resposta preservada"

    # Reabrir projeto em nova instancia hidrata pdf_document_info mesmo em mode='continuous'
    bridge2 = HandwriteBridge(base_dir=tmp_path)
    reopened = bridge2.load_project(str(proj_path))
    assert reopened["ok"] is True
    assert reopened["state"]["mode"] == "continuous"
    assert reopened["pdf_document_info"] is not None
    assert reopened["pdf_document_info"]["missing"] is False
    assert reopened["pdf_document_info"]["document"]["page_count"] == 2

    # Com clear_pdf_document=True, limpa explicitamente
    cleared_path = tmp_path / "limpo.hwpy"
    clear_res = bridge2.save_project(
        {
            "mode": "continuous",
            "profile": "demo",
            "segments": [["Novo projeto", "#141414"]],
            "clear_pdf_document": True,
        },
        path=str(cleared_path),
    )
    assert clear_res["ok"] is True
    raw_cleared = json.loads(cleared_path.read_text(encoding="utf-8"))
    assert raw_cleared["pdf_document"] is None


def test_session_preferences_and_deleted_dir_fallback(tmp_path: Path) -> None:
    open_dir = tmp_path / "dir_open"
    export_dir = tmp_path / "dir_export"
    pdf_dir = tmp_path / "dir_pdf"
    for d in (open_dir, export_dir, pdf_dir):
        d.mkdir()

    bridge = HandwriteBridge(base_dir=tmp_path)
    res = bridge.set_session_preferences(
        {
            "last_profile_id": "demo",
            "last_write_mode": "pdf_regions",
            "last_paper_preset": "grid_5mm",
            "last_escala": 0.82,
            "last_espacamento": 1.05,
            "last_export_quality": "print_600",
            "last_pen_instrument": "fountain",
            "last_fold_mode": "single_fold",
            "last_finish_mode": "flat_scanner",
            "last_open_dir": str(open_dir),
            "last_export_dir": str(export_dir),
            "last_pdf_dir": str(pdf_dir),
            "window_geometry": {
                "width": 1300,
                "height": 820,
                "x": 50,
                "y": 40,
                "maximized": False,
            },
        }
    )
    assert res["ok"] is True

    # Recarrega em nova instancia do bridge
    bridge2 = HandwriteBridge(base_dir=tmp_path)
    init = bridge2.get_initial_state()
    assert init["ok"] is True
    sp = init["session_preferences"]
    assert sp["last_profile_id"] == "demo"
    assert sp["last_write_mode"] == "pdf_regions"
    assert sp["last_paper_preset"] == "grid_5mm"
    assert sp["last_escala"] == pytest.approx(0.82)
    assert sp["last_espacamento"] == pytest.approx(1.05)
    assert sp["last_export_quality"] == "print_600"
    assert sp["last_pen_instrument"] == "fountain"
    assert sp["last_fold_mode"] == "single_fold"
    assert sp["last_finish_mode"] == "flat_scanner"
    assert Path(sp["last_open_dir"]).resolve() == open_dir.resolve()
    assert Path(sp["last_export_dir"]).resolve() == export_dir.resolve()
    assert Path(sp["last_pdf_dir"]).resolve() == pdf_dir.resolve()
    assert sp["window_geometry"] == {
        "width": 1300,
        "height": 820,
        "x": 50,
        "y": 40,
        "maximized": False,
    }

    assert bridge2._get_dialog_dir("last_open_dir", tmp_path) == str(open_dir.resolve())
    # Se diretorio salvo for apagado, cai para o fallback com seguranca
    open_dir.rmdir()
    fallback_dir = tmp_path / "fallback"
    fallback_dir.mkdir()
    assert bridge2._get_dialog_dir("last_open_dir", fallback_dir) == str(fallback_dir)


def test_recent_projects_limit_dedup_missing_prune_and_clear(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    paths: list[Path] = []
    for idx in range(7):
        p = tmp_path / f"proj_{idx}.hwpy"
        r = bridge.save_project(
            {"mode": "continuous", "profile": "demo", "segments": [[f"P{idx}", "#141414"]]},
            path=str(p),
        )
        assert r["ok"] is True
        paths.append(p)

    # Deduplicacao case-insensitive no Windows: reabrir proj_3 em outro case move para o topo
    dup_ref = str(paths[3]).upper() if os.name == "nt" else str(paths[3])
    reopen = bridge.open_recent_project(dup_ref)
    assert reopen["ok"] is True

    recent = bridge.get_recent_projects()["projects"]
    assert len(recent) == 5
    names = [item["name"].lower() for item in recent]
    assert names[0] == "proj_3.hwpy"
    assert len(names) == len(set(names))
    assert "proj_0.hwpy" not in names
    assert "proj_1.hwpy" not in names

    # Remover arquivo e tentar abrir via recente limpa entrada orfa com erro claro
    removed_path = paths[5]
    removed_path.unlink()
    missing_res = bridge.open_recent_project(str(removed_path))
    assert missing_res["ok"] is False
    assert missing_res.get("missing") is True
    after_prune = [item["name"].lower() for item in bridge.get_recent_projects()["projects"]]
    assert "proj_5.hwpy" not in after_prune

    # Clear recent projects
    cleared = bridge.clear_recent_projects()
    assert cleared["ok"] is True
    assert cleared["projects"] == []
    assert bridge.get_recent_projects()["projects"] == []


def test_global_presets_continuous_and_regions_persistence(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    # Escopo invalido e nome vazio retornam erro
    assert bridge.save_global_preset("invalid", {"name": "X"})["ok"] is False
    assert bridge.save_global_preset("continuous", {"name": "   "})["ok"] is False

    # Salvar e sobrescrever (case-insensitive) preset continuous
    c1 = bridge.save_global_preset(
        "continuous",
        {
            "name": "Caderno de Calculo",
            "papel_preset": "grid_5mm",
            "paper_style": "grid_5mm",
            "pen_instrument": "fountain",
            "fold_mode": "single_fold",
            "finish_mode": "flat_scanner",
            "cor_padrao": "#1d4ed8",
            "escala": 0.75,
            "espacamento": 0.92,
            "ritmo_humano": True,
            "variacao_intensidade": 0.65,
            "page_size": "a4",
            "export_quality": "print_600",
        },
    )
    assert c1["ok"] is True
    assert len(c1["presets"]) == 1
    assert c1["preset"]["cor_padrao"] == "#1D4ED8"

    c2 = bridge.save_global_preset(
        "continuous",
        {"name": "caderno de calculo", "escala": 0.80, "pen_instrument": "pencil"},
    )
    assert c2["ok"] is True
    assert len(c2["presets"]) == 1
    assert c2["presets"][0]["escala"] == pytest.approx(0.80)
    assert c2["presets"][0]["pen_instrument"] == "pencil"

    # Salvar preset regions
    r1 = bridge.save_global_preset(
        "regions",
        {
            "name": "Balao HQ",
            "cor_hex": "#141414",
            "escala": 0.7,
            "align": "center",
            "valign": "middle",
            "bg_fill": "white",
            "bg_shape": "ellipse",
            "padding_pct": 8,
            "rotation_deg": -5,
            "outline_px": 2,
            "outline_color": "#ffffff",
        },
    )
    assert r1["ok"] is True
    assert len(r1["presets"]) == 1

    # Persiste entre instancias do HandwriteBridge
    bridge2 = HandwriteBridge(base_dir=tmp_path)
    init = bridge2.get_initial_state()
    assert len(init["global_presets"]["continuous"]) == 1
    assert len(init["global_presets"]["regions"]) == 1
    assert init["global_presets"]["regions"][0]["bg_shape"] == "ellipse"

    # Deletar em ambos os escopos
    d_cont = bridge2.delete_global_preset("continuous", "CADERNO DE CALCULO")
    assert d_cont["ok"] is True
    assert d_cont["deleted"] is True
    assert d_cont["presets"] == []

    d_reg = bridge2.delete_global_preset("regions", "balao hq")
    assert d_reg["ok"] is True
    assert d_reg["deleted"] is True
    assert d_reg["presets"] == []


def test_phase6b_html_security_and_locale_parity() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    parser = _SimpleIdParser()
    parser.feed(html)

    assert len(parser.all_ids) == len(set(parser.all_ids))
    present = set(parser.all_ids)
    required_ids = {
        "btn-recent-projects",
        "recent-projects-popover",
        "btn-clear-recent-projects",
        "recent-projects-list",
        "recent-projects-empty",
        "select-continuous-preset",
        "btn-save-continuous-preset",
        "btn-delete-continuous-preset",
        "dnd-split-zones",
        "dnd-zone-figure",
        "dnd-zone-paper",
        "modal-prompt-input",
        "modal-prompt-field",
        "btn-prompt-confirm",
        "btn-prompt-cancel",
    }
    missing = required_ids - present
    assert not missing, f"IDs da Fase 6B ausentes: {sorted(missing)}"

    css = APP_CSS_PATH.read_text(encoding="utf-8")
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None

    forbidden = (
        "window.prompt",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
    )
    for path in (
        APP_JS_PATH,
        PROJECT_IO_JS_PATH,
        PDF_REGIONS_JS_PATH,
        DND_JS_PATH,
        MODALS_JS_PATH,
    ):
        src = path.read_text(encoding="utf-8")
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} em {path.name}"

    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    assert set(dicts.keys()) == set(expected_langs)
    for lang in expected_langs:
        assert (LOCALES_DIR / f"{lang}.js").is_file()

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys
        for key, value in lang_dict.items():
            assert isinstance(value, str) and value.strip() != "", (
                f"Valor vazio em {lang}:{key}"
            )
            assert set(placeholder_re.findall(value)) == set(
                placeholder_re.findall(base[key])
            ), f"Placeholders divergentes em {lang}:{key}"

    html_i18n_keys = set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html))
    missing_i18n = html_i18n_keys - base_keys
    assert not missing_i18n, f"Chaves data-i18n ausentes nos locales: {sorted(missing_i18n)}"
