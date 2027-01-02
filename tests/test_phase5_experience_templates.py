"""Testes de regressao do Lote 5D: janela DPI, boot demo, auto-preview, captura e templates."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
MAIN_PY_PATH = ROOT_DIR / "main.py"
TEMPLATES_PY_PATH = ROOT_DIR / "src" / "handwrite" / "templates.py"
INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
PDF_REGIONS_JS_PATH = ROOT_DIR / "ui" / "js" / "pdf_regions.js"
INSPECTOR_JS_PATH = ROOT_DIR / "ui" / "js" / "inspector.js"
SHEETS_JS_PATH = ROOT_DIR / "ui" / "js" / "sheets.js"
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


class _DomNode:
    def __init__(self, tag: str, attrs: dict[str, str | None]) -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[_DomNode] = []

    @property
    def classes(self) -> set[str]:
        raw = self.attrs.get("class") or ""
        return set(raw.split())

    def iter_descendants(self):
        for child in self.children:
            yield child
            yield from child.iter_descendants()

    def find_by_id(self, elem_id: str) -> _DomNode | None:
        for node in self.iter_descendants():
            if node.attrs.get("id") == elem_id:
                return node
        return None


class _SimpleDomParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _DomNode("root", {})
        self._stack = [self.root]
        self.all_ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"] is not None:
            self.all_ids.append(attr_map["id"])
        node = _DomNode(tag, attr_map)
        self._stack[-1].children.append(node)
        if tag not in VOID_ELEMENTS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"] is not None:
            self.all_ids.append(attr_map["id"])
        node = _DomNode(tag, attr_map)
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == tag:
                del self._stack[idx:]
                break


def _parse_index_html() -> tuple[str, _SimpleDomParser]:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    parser = _SimpleDomParser()
    parser.feed(html)
    return html, parser


def test_a1_04_window_geometry_helper_and_min_size() -> None:
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    import main as app_main

    assert app_main.MIN_WINDOW_WIDTH == 860
    assert app_main.MIN_WINDOW_HEIGHT == 560

    cases = [
        ((1920, 1080), (1520, 960)),
        ((1536, 824), (1382, 742)),
        ((1280, 680), (1152, 612)),
        ((1024, 600), (922, 560)),
        ((800, 500), (800, 500)),
    ]
    for (work_w, work_h), expected in cases:
        got = app_main.calcular_geometria_janela_inicial(work_w, work_h)
        assert got == expected, f"Para {(work_w, work_h)} esperado {expected}, obtido {got}"
        assert got[0] <= work_w
        assert got[1] <= work_h
        if work_w >= 860 and work_h >= 560:
            assert got[0] >= 860
            assert got[1] >= 560
            assert got[0] <= 1520
            assert got[1] <= 960

    # Entradas invalidas usam fallback seguro
    assert app_main.calcular_geometria_janela_inicial(0, 0) == (1152, 720)
    assert app_main.calcular_geometria_janela_inicial(False, -10) == (1152, 720)  # type: ignore[arg-type]

    main_src = MAIN_PY_PATH.read_text(encoding="utf-8")
    assert "SPI_GETWORKAREA" in main_src
    assert "SystemParametersInfoW" in main_src
    assert "min_size=(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)" in main_src


def test_a4_10_templates_pure_stdlib_and_normalized_by_projects() -> None:
    # Garante zero imports pesados em templates.py em subprocesso limpo
    source_dir = ROOT_DIR / "src"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source_dir)
    script = """
import sys
heavy = {"cv2", "pypdfium2", "pypdf", "reportlab", "numpy", "PIL"}
import handwrite.templates as tpl
loaded = heavy.intersection(sys.modules)
assert not loaded, f"heavy modules loaded: {sorted(loaded)}"
assert len(tpl.TEMPLATE_IDS) == 6
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT_DIR,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    from handwrite.projects import _normalizar_estado_projeto
    from handwrite.templates import (
        SUPPORTED_TEMPLATE_LANGUAGES,
        TEMPLATE_IDS,
        get_template_state,
        list_templates,
        normalizar_idioma_template,
    )

    expected_ids = {
        "university_notebook",
        "pdf_exam",
        "rpg_letter",
        "a5_journal",
        "manga_page",
        "foldable_zine",
    }
    assert len(TEMPLATE_IDS) == 6
    assert set(TEMPLATE_IDS) == expected_ids
    assert normalizar_idioma_template("pt") == "pt-BR"
    assert normalizar_idioma_template("pt-BR") == "pt-BR"
    assert normalizar_idioma_template("en-US") == "en"
    assert normalizar_idioma_template("es-MX") == "es"
    assert normalizar_idioma_template("ru") == "ru"
    assert normalizar_idioma_template("fr-CA") == "fr"
    assert normalizar_idioma_template("de") == "pt-BR"

    expected_specs = {
        "university_notebook": {
            "mode": "continuous",
            "paper_style": "grid_5mm",
            "pen_instrument": "gel",
            "fold_mode": "none",
            "finish_mode": "clean",
            "booklet_mode": False,
        },
        "pdf_exam": {
            "mode": "pdf_regions",
            "paper_style": "ruled",
            "pen_instrument": "ballpoint",
            "fold_mode": "none",
            "finish_mode": "clean",
            "booklet_mode": False,
        },
        "rpg_letter": {
            "mode": "continuous",
            "paper_style": "parchment_aged",
            "pen_instrument": "fountain",
            "fold_mode": "trifold",
            "finish_mode": "desk_photo",
            "booklet_mode": False,
        },
        "a5_journal": {
            "mode": "continuous",
            "paper_style": "dot_grid_5mm",
            "pen_instrument": "pencil",
            "fold_mode": "none",
            "finish_mode": "clean",
            "booklet_mode": True,
        },
        "manga_page": {
            "mode": "pdf_regions",
            "paper_style": "blank",
            "pen_instrument": "gel",
            "fold_mode": "none",
            "finish_mode": "clean",
            "page_size_preset": "b5",
            "export_quality": "print_600",
        },
        "foldable_zine": {
            "mode": "continuous",
            "paper_style": "kraft_vintage",
            "pen_instrument": "marker",
            "fold_mode": "single_fold",
            "finish_mode": "flat_scanner",
            "booklet_mode": False,
        },
    }

    for lang in SUPPORTED_TEMPLATE_LANGUAGES:
        items = list_templates(lang)
        assert len(items) == 6
        assert {item["id"] for item in items} == expected_ids
        for item in items:
            assert isinstance(item["title"], str) and item["title"].strip()
            assert isinstance(item["description"], str) and item["description"].strip()
            assert isinstance(item["category"], str) and item["category"].strip()
            assert len(item["badges"]) >= 2
            assert all(isinstance(b, str) and b.strip() for b in item["badges"])

            raw_state = get_template_state(item["id"], lang)
            normalized = _normalizar_estado_projeto(raw_state)
            assert normalized["segments"]
            assert normalized["segments"][0][0].strip()
            for field, expected_val in expected_specs[item["id"]].items():
                assert normalized[field] == expected_val, (
                    f"{item['id']} ({lang}) campo {field}: {normalized[field]!r} != {expected_val!r}"
                )


def test_a4_10_bridge_template_api(tmp_path: Path) -> None:
    from handwrite.bridge import HandwriteBridge

    bridge = HandwriteBridge(base_dir=tmp_path)

    listed = bridge.list_templates("en")
    assert listed["ok"] is True
    assert listed["language"] == "en"
    assert len(listed["templates"]) == 6
    assert any(
        item["id"] == "rpg_letter" and "Parchment" in " ".join(item["badges"])
        for item in listed["templates"]
    )

    fetched = bridge.get_template("rpg_letter", "fr")
    assert fetched["ok"] is True
    assert fetched["language"] == "fr"
    assert fetched["template"]["id"] == "rpg_letter"
    assert fetched["state"]["paper_style"] == "parchment_aged"
    assert fetched["state"]["pen_instrument"] == "fountain"
    assert fetched["state"]["fold_mode"] == "trifold"
    assert fetched["state"]["finish_mode"] == "desk_photo"
    assert "Lettre" in fetched["template"]["title"]

    alias = bridge.get_template_state("a5_journal", "pt-BR")
    assert alias["ok"] is True
    assert alias["state"]["booklet_mode"] is True

    invalid = bridge.get_template("nao_existe", "pt-BR")
    assert invalid["ok"] is False
    assert invalid["error"]


def test_lote5d_dom_contracts_accessibility_and_markers() -> None:
    html, parser = _parse_index_html()
    root = parser.root

    # Zero IDs duplicados
    assert len(parser.all_ids) == len(set(parser.all_ids))

    # A3-02: pill discreto irmao do viewport
    pill = root.find_by_id("preview-updating-pill")
    assert pill is not None
    assert pill.attrs.get("role") == "status"
    assert pill.attrs.get("aria-live") == "polite"
    assert "hidden" in pill.attrs
    viewport = root.find_by_id("preview-viewport")
    assert viewport is not None
    assert viewport.find_by_id("preview-updating-pill") is None

    # A3-08: onboarding Capturar Letra sem becos sem saida
    demo_callout = root.find_by_id("inspector-demo-callout")
    assert demo_callout is not None
    assert root.find_by_id("btn-demo-create-profile") is not None
    assert root.find_by_id("btn-sheets-new-profile") is not None
    omr_notice = root.find_by_id("sheets-omr-vars-notice")
    assert omr_notice is not None
    assert omr_notice.attrs.get("aria-live") == "polite"
    assert root.find_by_id("btn-profiles-go-digital") is not None
    assert root.find_by_id("btn-profiles-go-sheets") is not None
    assert root.find_by_id("btn-sheets-method-digital") is not None
    assert root.find_by_id("btn-sheets-method-printed") is not None

    # A4-10: botao e modal acessivel de templates
    open_btn = root.find_by_id("btn-open-templates")
    assert open_btn is not None
    assert open_btn.attrs.get("aria-controls") == "templates-modal"
    assert open_btn.attrs.get("aria-haspopup") == "dialog"
    assert open_btn.attrs.get("aria-expanded") == "false"

    modal = root.find_by_id("templates-modal")
    assert modal is not None
    assert "hidden" in modal.attrs
    assert "is-hidden" in modal.classes
    assert modal.attrs.get("role") == "dialog"
    assert modal.attrs.get("aria-modal") == "true"
    assert modal.attrs.get("aria-labelledby") == "templates-modal-title"
    assert modal.find_by_id("templates-modal-title") is not None
    assert modal.find_by_id("btn-close-templates-modal") is not None
    assert modal.find_by_id("templates-grid") is not None

    # Marcadores comportamentais nos JS
    app_js = APP_JS_PATH.read_text(encoding="utf-8")
    pdf_regions_js = PDF_REGIONS_JS_PATH.read_text(encoding="utf-8")
    inspector_js = INSPECTOR_JS_PATH.read_text(encoding="utf-8")
    sheets_js = SHEETS_JS_PATH.read_text(encoding="utf-8")

    for marker in (
        "isDemoBootTextActive",
        "applyDemoBootText",
        "scheduleAutoPreview",
        "AUTO_PREVIEW_TEXT_SHORT_MS",
        "AUTO_PREVIEW_TEXT_LONG_MS",
        "UPDATING_PILL_DELAY_MS",
        "preview-updating-pill",
        "templates-modal",
        "btn-open-templates",
        "btn-close-templates-modal",
        "list_templates",
        "get_template",
        "confirmDiscardUnsavedChanges",
        "btn-demo-create-profile",
        "btn-sheets-new-profile",
        "sheets-omr-vars-notice",
    ):
        assert marker in app_js, f"Marcador ausente em app.js: {marker}"

    assert "scheduleGlobalAutoPreview" in pdf_regions_js
    assert "renderSeq" in pdf_regions_js
    assert "onRenderStateChange" in pdf_regions_js
    assert "demoCallout" in inspector_js
    assert "demoCreateProfileBtn" in inspector_js
    assert "omrVarsNotice" in sheets_js
    assert "updateOmrVarsNotice" in sheets_js

    # Zero handlers inline, zero <input type="file">, zero URLs externas
    css = APP_CSS_PATH.read_text(encoding="utf-8")
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None


def test_lote5d_security_and_locales_strict_parity() -> None:
    forbidden = (
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
    )
    for path in (APP_JS_PATH, PDF_REGIONS_JS_PATH, INSPECTOR_JS_PATH, SHEETS_JS_PATH):
        src = path.read_text(encoding="utf-8")
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} em {path.name}"

    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    assert set(dicts.keys()) == set(expected_langs)

    for lang in expected_langs:
        assert (LOCALES_DIR / f"{lang}.js").is_file()

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")

    required_lote5d_keys = (
        "demo.bootText",
        "preview.updating",
        "capture.switchAria",
        "capture.drawOnScreen",
        "capture.printAndScan",
        "capture.openCaptureHint",
        "profiles.demoCalloutTitle",
        "profiles.demoCalloutDesc",
        "profiles.demoCreateCta",
        "sheets.omrVarsOk",
        "sheets.omrVarsWarn",
        "templates.openBtn",
        "templates.openTitle",
        "templates.modalTitle",
        "templates.modalSubtitle",
        "templates.closeAria",
        "templates.loading",
        "templates.loadError",
        "templates.applyCta",
        "templates.appliedToast",
    )

    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys
        for key, value in lang_dict.items():
            assert isinstance(value, str) and value.strip() != "", (
                f"Valor vazio para {lang}:{key}"
            )
            assert set(placeholder_re.findall(value)) == set(
                placeholder_re.findall(base[key])
            ), f"Placeholders divergentes para {lang}:{key}"
        for key in required_lote5d_keys:
            assert key in lang_dict and lang_dict[key].strip() != ""
        assert "[u]" in lang_dict["demo.bootText"]
        assert "[hl]" in lang_dict["demo.bootText"]
        assert "$$" in lang_dict["demo.bootText"]

    html_i18n_keys = set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html))
    missing_in_locales = html_i18n_keys - base_keys
    assert not missing_in_locales, (
        f"Chaves data-i18n ausentes nos locales: {sorted(missing_in_locales)}"
    )
