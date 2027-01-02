"""Testes de contrato do Lote 5C: abas secundarias, guia Ctrl+/ e acessibilidade."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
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

    def find_all(
        self,
        *,
        tag: str | None = None,
        css_class: str | None = None,
    ) -> list[_DomNode]:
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

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"] is not None:
            self.all_ids.append(attr_map["id"])
        node = _DomNode(tag, attr_map)
        node.parent = self._stack[-1]
        self._stack[-1].children.append(node)
        if tag not in VOID_ELEMENTS:
            self._stack.append(node)

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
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


def test_phase5c_shortcuts_modal_secondary_tabs_and_ids() -> None:
    html, parser = _parse_index_html()
    root = parser.root

    # Zero IDs duplicados
    assert len(parser.all_ids) == len(set(parser.all_ids))

    # Botao de atalhos no rodape da sidebar (sem usar classe .nav-item)
    sidebar = root.find_by_id("app-sidebar")
    assert sidebar is not None
    assert len(sidebar.find_all(tag="button", css_class="nav-item")) == 4

    shortcuts_btn = sidebar.find_by_id("btn-shortcuts-help")
    assert shortcuts_btn is not None
    assert "nav-item" not in shortcuts_btn.classes
    assert shortcuts_btn.attrs.get("aria-controls") == "shortcuts-modal"
    assert shortcuts_btn.attrs.get("aria-expanded") == "false"
    assert shortcuts_btn.attrs.get("aria-haspopup") == "dialog"
    assert shortcuts_btn.attrs.get("data-i18n-title") == "shortcuts.openTitle"
    assert shortcuts_btn.attrs.get("data-i18n-aria-label") == "shortcuts.openAria"

    # Modal acessivel de atalhos com 4 categorias e elementos <kbd>
    modal = root.find_by_id("shortcuts-modal")
    assert modal is not None
    assert "hidden" in modal.attrs
    assert "is-hidden" in modal.classes
    assert modal.attrs.get("role") == "dialog"
    assert modal.attrs.get("aria-modal") == "true"
    assert modal.attrs.get("aria-labelledby") == "shortcuts-modal-title"
    assert modal.find_by_id("shortcuts-modal-title") is not None
    assert modal.find_by_id("btn-close-shortcuts-modal") is not None

    shortcut_groups = modal.find_all(tag="section", css_class="shortcuts-group")
    assert len(shortcut_groups) == 4
    kbd_nodes = modal.find_all(tag="kbd")
    assert len(kbd_nodes) >= 15

    # Aba Minha Caligrafia: filtros acessiveis
    profiles_view = root.find_by_id("view-profiles")
    assert profiles_view is not None
    assert profiles_view.find_by_id("filter-all-btn") is not None
    assert profiles_view.find_by_id("filter-all-btn").attrs.get("aria-pressed") == "true"
    assert profiles_view.find_by_id("filter-missing-btn").attrs.get("aria-pressed") == "false"

    # Aba Folha-Guia & Scan: 3 cards numerados e dropzone
    sheets_view = root.find_by_id("view-sheets")
    assert sheets_view is not None
    step_cards = sheets_view.find_all(tag="div", css_class="step-card")
    assert len(step_cards) == 3
    step_badges = sheets_view.find_all(tag="span", css_class="step-badge")
    assert len(step_badges) == 3
    assert sheets_view.find_by_id("scan-dropzone") is not None
    assert sheets_view.find_by_id("btn-sheets-open-profiles") is not None

    # Aba Configuracoes: 4 grupos estilo Ajustes do macOS e ancora de versao intacta
    settings_view = root.find_by_id("view-settings")
    assert settings_view is not None
    settings_groups = settings_view.find_all(tag="section", css_class="settings-group")
    assert len(settings_groups) == 4
    settings_cards = settings_view.find_all(tag="div", css_class="settings-card")
    assert len(settings_cards) == 4
    assert settings_view.find_by_id("btn-settings-open-shortcuts") is not None
    assert re.search(
        r'<span id="settings-app-version">v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?</span>',
        html,
    ) is not None

    # Preservacao de 100% dos IDs criticos de todas as abas
    present = set(parser.all_ids)
    critical_ids = {
        # Shell / Topbar / Sidebar
        "app-shell",
        "btn-toggle-sidebar",
        "btn-quick-prefs",
        "quick-prefs-popover",
        "app-sidebar",
        "btn-shortcuts-help",
        "topbar-profile-select",
        "topbar-theme-select",
        "btn-lang-pt",
        "btn-lang-en",
        "btn-lang-es",
        "btn-lang-ru",
        "btn-lang-fr",
        "project-badge",
        "project-name-text",
        "btn-open-project",
        "btn-save-project",
        "btn-update-available",
        "update-available-label",
        "btn-export-pdf",
        # Workspace principal (Lotes 5A/5B)
        "view-write",
        "write-grid",
        "write-editor-panel",
        "write-controls-panel",
        "write-preview-panel",
        "btn-toggle-inspector",
        "splitter-editor-inspector",
        "splitter-inspector-preview",
        "split-resizer",
        "btn-latex-popover",
        "latex-tray-popover",
        "editor-surface",
        "preview-viewport",
        "preview-stage",
        "preview-img",
        "btn-refresh-preview",
        # Minha Caligrafia
        "view-profiles",
        "inspector-profile-select",
        "inspector-readonly-badge",
        "btn-new-profile",
        "cov-text-stats",
        "cov-text-bar",
        "cov-en-stats",
        "cov-en-bar",
        "cov-es-stats",
        "cov-es-bar",
        "cov-ru-stats",
        "cov-ru-bar",
        "cov-fr-stats",
        "cov-fr-bar",
        "cov-math-stats",
        "cov-math-bar",
        "inspector-search",
        "filter-all-btn",
        "filter-missing-btn",
        "inspector-glyph-grid",
        "inspector-missing-grid",
        # Folha-Guia & Scan + Pad Digital
        "view-sheets",
        "digital-capture-panel",
        "digital-profile-select",
        "btn-digital-new-profile",
        "digital-charset-select",
        "digital-vars-select",
        "digital-guide-canvas",
        "digital-ink-canvas",
        "digital-thickness-slider",
        "btn-digital-undo",
        "btn-digital-redo",
        "btn-digital-clear",
        "btn-digital-save",
        "guide-type-select",
        "guide-variations-input",
        "guide-output-dir",
        "btn-pick-guide-dir",
        "btn-generate-guide",
        "btn-open-guide-pdf",
        "guide-status-box",
        "scan-dropzone",
        "scan-files-display",
        "btn-pick-scan-files",
        "btn-clear-scan-files",
        "scan-layout-field",
        "scan-layout-input",
        "btn-pick-layout-file",
        "btn-clear-layout-file",
        "scan-profile-select",
        "chk-accumulate-glyphs",
        "btn-extract-glyphs",
        "scan-progress-bar",
        "scan-status-box",
        # Configuracoes
        "view-settings",
        "settings-language-select",
        "settings-theme-select",
        "settings-seed-input",
        "btn-open-app-dir",
        "btn-open-profiles-dir",
        "btn-create-desktop-shortcut",
        "settings-app-version",
        "settings-update-status",
        "settings-update-channel-note",
        "settings-update-progress-wrap",
        "settings-update-progress-bar",
        "settings-update-progress-text",
        "btn-download-update",
        "btn-apply-update",
        "btn-cancel-update-download",
        "btn-open-release-page",
        "btn-check-updates",
        "btn-settings-open-shortcuts",
        # Modais
        "modal-new-profile",
        "modal-digital-pad",
        "modal-confirm",
        "modal-autofill-json",
        "shortcuts-modal",
        "shortcuts-modal-title",
        "btn-close-shortcuts-modal",
    }
    missing = critical_ids - present
    assert not missing, f"IDs criticos ausentes: {sorted(missing)}"

    # Ordem esperada no DOM (split-resizer entre view-write e view-profiles)
    assert html.index('id="view-write"') < html.index('id="split-resizer"') < html.index('id="view-profiles"')


def test_phase5c_security_offline_css_a11y_and_js_contracts() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    css = APP_CSS_PATH.read_text(encoding="utf-8")
    app_js = APP_JS_PATH.read_text(encoding="utf-8")
    inspector_js = INSPECTOR_JS_PATH.read_text(encoding="utf-8")
    sheets_js = SHEETS_JS_PATH.read_text(encoding="utf-8")

    # Zero handlers inline, zero <input type="file">, zero URLs externas
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None

    # Seguranca JS estrita nos modulos editados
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
    for name, src in (
        ("app.js", app_js),
        ("inspector.js", inspector_js),
        ("sheets.js", sheets_js),
    ):
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} em {name}"

    # Contrato do atalho global Ctrl+/ (ABNT2 + US), foco e fechamento
    for marker in (
        "shortcuts-modal",
        "btn-shortcuts-help",
        "btn-close-shortcuts-modal",
        "btn-settings-open-shortcuts",
        "IntlRo",
        "Slash",
        "Escape",
        "isContentEditable",
        "shortcutsReturnFocusEl",
        "isShortcutsModalOpen",
    ):
        assert marker in app_js, f"Marcador ausente em app.js: {marker}"

    # Zero strings PT hardcoded de tooltip nos botoes -1/+1 de inspector.js
    assert "Descer 1 px em relação" not in inspector_js
    assert "Subir 1 px em relação" not in inspector_js
    assert 'aria-pressed' in inspector_js

    # Feedback visual passivo no dropzone de sheets.js
    assert "scanDropzone" in sheets_js
    assert "is-dragover" in sheets_js
    assert "has-files" in sheets_js

    # CSS: :focus-visible unificado, reduced-motion, contraste dark do glifo e classes Lote 5C
    assert "outline: 2px solid var(--accent);" in css
    assert "outline-offset: 2px;" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "scroll-behavior: auto !important;" in css
    assert "--glyph-stage-bg: #f1f2f6;" in css
    assert "touch-action: none;" in css
    for css_marker in (
        ".sidebar-footer",
        ".sidebar-footer-btn",
        ".glyph-vars-badge",
        ".step-card",
        ".step-badge",
        ".scan-dropzone",
        ".settings-group",
        ".settings-card",
        ".settings-row",
        ".shortcuts-grid",
        ".shortcuts-group",
        ".modal-card-shortcuts",
    ):
        assert css_marker in css, f"Classe ausente em app.css: {css_marker}"


def test_phase5c_locales_strict_parity_and_html_i18n_keys() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    assert set(dicts.keys()) == set(expected_langs)

    for lang in expected_langs:
        assert (LOCALES_DIR / f"{lang}.js").is_file()

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")

    required_lote5c_keys = (
        "profiles.filterGroupAria",
        "profiles.nudgeDownCenter",
        "profiles.nudgeDownBase",
        "profiles.nudgeUpCenter",
        "profiles.nudgeUpBase",
        "sheets.printedSectionTitle",
        "sheets.printedSectionDesc",
        "sheets.step1Desc",
        "sheets.step2Desc",
        "sheets.dropzoneHint",
        "sheets.step3Title",
        "sheets.step3Desc",
        "sheets.openProfilesBtn",
        "settings.subtitle",
        "settings.groupAppearance",
        "settings.groupUpdates",
        "settings.groupSystem",
        "settings.groupAbout",
        "settings.aboutTitle",
        "settings.aboutDesc",
        "settings.shortcutsRowTitle",
        "settings.shortcutsRowDesc",
        "settings.openShortcutsBtn",
        "shortcuts.sidebarBtn",
        "shortcuts.openTitle",
        "shortcuts.openAria",
        "shortcuts.modalTitle",
        "shortcuts.modalSubtitle",
        "shortcuts.closeAria",
        "shortcuts.closeBtn",
        "shortcuts.catEditor",
        "shortcuts.catPreview",
        "shortcuts.catRegions",
        "shortcuts.catInterface",
        "shortcuts.keySpace",
        "shortcuts.keyDrag",
        "shortcuts.keyScroll",
        "shortcuts.keyMiddleClick",
        "shortcuts.editorUndo",
        "shortcuts.editorRedo",
        "shortcuts.editorPlainPaste",
        "shortcuts.editorTab",
        "shortcuts.projectSave",
        "shortcuts.previewZoom",
        "shortcuts.previewPan",
        "shortcuts.previewMiddlePan",
        "shortcuts.previewHScroll",
        "shortcuts.regionsPan",
        "shortcuts.regionsDelete",
        "shortcuts.regionsApplyJson",
        "shortcuts.uiHelp",
        "shortcuts.uiSplitterMove",
        "shortcuts.uiSplitterReset",
        "shortcuts.uiDigitalPad",
        "shortcuts.uiCloseModals",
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
        for key in required_lote5c_keys:
            assert key in lang_dict and lang_dict[key].strip() != ""

    html_i18n_keys = set(
        re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html)
    )
    missing_in_locales = html_i18n_keys - base_keys
    assert not missing_in_locales, (
        f"Chaves data-i18n ausentes nos locales: {sorted(missing_in_locales)}"
    )
