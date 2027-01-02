"""Testes de contrato do Lote 5A: design system, shell limpo, sidebar e acordeoes."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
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
        self.parent: _DomNode | None = None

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

    def find_all(self, *, tag: str | None = None, css_class: str | None = None) -> list[_DomNode]:
        matches: list[_DomNode] = []
        for node in self.iter_descendants():
            if tag is not None and node.tag != tag:
                continue
            if css_class is not None and css_class not in node.classes:
                continue
            matches.append(node)
        return matches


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
        node.parent = self._stack[-1]
        self._stack[-1].children.append(node)
        if tag not in VOID_ELEMENTS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"] is not None:
            self.all_ids.append(attr_map["id"])
        node = _DomNode(tag, attr_map)
        node.parent = self._stack[-1]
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


def test_phase5_hud_shell_structure_and_accordions() -> None:
    _, parser = _parse_index_html()
    root = parser.root

    # Zero IDs duplicados
    assert len(parser.all_ids) == len(set(parser.all_ids))

    # Topbar enxuta + toggle sidebar + popover de preferencias rapidas
    app_shell = root.find_by_id("app-shell")
    assert app_shell is not None
    assert "app-shell" in app_shell.classes

    toggle_sidebar = root.find_by_id("btn-toggle-sidebar")
    assert toggle_sidebar is not None
    assert toggle_sidebar.attrs.get("aria-controls") == "app-sidebar"
    assert toggle_sidebar.attrs.get("aria-expanded") == "true"
    assert toggle_sidebar.attrs.get("data-i18n-title") == "topbar.toggleSidebarCollapse"
    assert toggle_sidebar.attrs.get("data-i18n-aria-label") == "topbar.toggleSidebarCollapse"

    quick_prefs_btn = root.find_by_id("btn-quick-prefs")
    assert quick_prefs_btn is not None
    assert quick_prefs_btn.attrs.get("aria-controls") == "quick-prefs-popover"
    assert quick_prefs_btn.attrs.get("aria-expanded") == "false"

    popover = root.find_by_id("quick-prefs-popover")
    assert popover is not None
    assert "is-hidden" in popover.classes
    assert popover.find_by_id("topbar-theme-select") is not None
    lang_btns = [
        node
        for node in popover.find_all(tag="button", css_class="segmented-btn")
        if node.attrs.get("data-lang")
    ]
    assert {btn.attrs["data-lang"] for btn in lang_btns} == {
        "pt-BR",
        "en",
        "es",
        "ru",
        "fr",
    }

    # Sidebar recolhivel com 4 itens acessiveis e tooltip localizado
    sidebar = root.find_by_id("app-sidebar")
    assert sidebar is not None
    nav_items = sidebar.find_all(tag="button", css_class="nav-item")
    assert [item.attrs.get("data-nav") for item in nav_items] == [
        "write",
        "profiles",
        "sheets",
        "settings",
    ]
    for item in nav_items:
        assert item.attrs.get("data-i18n-title")
        assert item.attrs.get("data-i18n-aria-label")
        assert len(item.find_all(tag="span", css_class="nav-label")) == 1

    # Inspetor Estilo & Papel em 3 acordeoes <details>
    controls_panel = root.find_by_id("write-controls-panel")
    assert controls_panel is not None
    accordions = controls_panel.find_all(tag="details", css_class="inspector-accordion")
    assert [acc.attrs.get("data-accordion-id") for acc in accordions] == [
        "paper",
        "calligraphy",
        "export",
    ]
    acc_by_id = {acc.attrs["data-accordion-id"]: acc for acc in accordions}

    for acc in accordions:
        summaries = acc.find_all(tag="summary", css_class="inspector-accordion-header")
        assert len(summaries) == 1

    assert "open" in acc_by_id["paper"].attrs
    assert "open" in acc_by_id["calligraphy"].attrs
    assert "open" not in acc_by_id["export"].attrs

    expected_membership = {
        "paper": (
            "select-paper-preset",
            "btn-pick-paper",
            "paper-custom-name",
            "select-fold-mode",
            "select-page-size-preset",
            "input-page-width-cm",
            "input-page-height-cm",
            "btn-page-orientation",
            "select-page-fit-mode",
            "slider-scale",
            "val-scale",
            "slider-spacing",
            "val-spacing",
        ),
        "calligraphy": (
            "select-finish-mode",
            "select-scan-scope",
            "chk-ritmo",
            "micro-variation-control",
            "slider-micro-variation",
            "val-micro-variation",
            "chk-latex",
            "chk-centralizar",
            "chk-pular-primeira-linha",
        ),
        "export": (
            "select-export-quality",
            "chk-booklet-mode",
            "select-booklet-direction",
            "select-booklet-sheet",
            "select-booklet-blank",
            "chk-booklet-fold-guide",
            "btn-export-pngs",
            "btn-export-cbz",
            "chk-export-transparent-png",
            "btn-export-region-sprites",
        ),
    }
    for acc_id, elem_ids in expected_membership.items():
        acc_node = acc_by_id[acc_id]
        for elem_id in elem_ids:
            assert acc_node.find_by_id(elem_id) is not None, (
                f"#{elem_id} deveria estar dentro do acordeao {acc_id!r}"
            )


def test_phase5_preserves_critical_existing_ids() -> None:
    _, parser = _parse_index_html()
    present = set(parser.all_ids)

    critical_ids = {
        "btn-export-pdf",
        "btn-import-doc",
        "select-pen-instrument",
        "select-paper-preset",
        "select-fold-mode",
        "select-finish-mode",
        "chk-export-transparent-png",
        "btn-export-region-sprites",
        "topbar-theme-select",
        "btn-lang-pt",
        "btn-lang-en",
        "btn-lang-es",
        "btn-lang-ru",
        "btn-lang-fr",
        "topbar-profile-select",
        "project-badge",
        "project-name-text",
        "btn-open-project",
        "btn-save-project",
        "btn-update-available",
        "update-available-label",
        "btn-mode-continuous",
        "btn-mode-pdf-regions",
        "write-grid",
        "write-editor-panel",
        "write-controls-panel",
        "write-preview-panel",
        "split-resizer",
        "settings-app-version",
        "settings-language-select",
        "settings-theme-select",
    }
    missing = critical_ids - present
    assert not missing, f"IDs criticos ausentes: {sorted(missing)}"
    assert "chk-escaneado" not in present


def test_phase5_security_offline_css_tokens_and_js_contracts() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    css = APP_CSS_PATH.read_text(encoding="utf-8")
    app_js = APP_JS_PATH.read_text(encoding="utf-8")

    # Sem handlers inline inseguros, sem <input type="file">, sem URLs externas
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None

    # Design tokens, tipografia nativa, tema escuro/sistema e novos componentes CSS
    for token in (
        "--bg-app",
        "--bg-surface",
        "--bg-elevated",
        "--bg-canvas",
        "--border-subtle",
        "--border-strong",
        "--shadow-sm",
        "--shadow-popover",
        "--radius-sm: 6px",
        "--radius-md: 10px",
        "--radius-lg: 14px",
        "--radius-pill: 999px",
        "prefers-reduced-motion",
        '"Segoe UI Variable"',
        ".sidebar-collapsed",
        ".quick-prefs-popover",
        ".inspector-accordion",
    ):
        assert token in css, f"Token/regra ausente em app.css: {token}"

    # Regras de seguranca JS e persistencia de estado do shell
    for forbidden in (
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
    ):
        assert forbidden not in app_js, f"Padrao proibido em app.js: {forbidden}"

    assert "handwrite_sidebar_collapsed" in app_js
    assert "handwrite_inspector_accordions" in app_js


def test_phase5_locales_parity_and_html_i18n_keys() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")

    required_lote5a_keys = (
        "topbar.toggleSidebarCollapse",
        "topbar.toggleSidebarExpand",
        "topbar.quickPrefsAria",
        "topbar.quickPrefsTitle",
        "topbar.quickPrefsLang",
        "topbar.quickPrefsTheme",
        "inspector.accordionPaper",
        "inspector.accordionCalligraphy",
        "inspector.accordionExport",
        "inspector.accordionExportHint",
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
        for key in required_lote5a_keys:
            assert key in lang_dict and lang_dict[key].strip() != ""

    html_i18n_keys = set(
        re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html)
    )
    missing_in_locales = html_i18n_keys - base_keys
    assert not missing_in_locales, (
        f"Chaves data-i18n ausentes nos locales: {sorted(missing_in_locales)}"
    )
