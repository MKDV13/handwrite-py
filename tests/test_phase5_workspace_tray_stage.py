"""Testes de contrato do Lote 5B: Pen Tray, HUD do palco, divisores e toggle do inspetor."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
EDITOR_JS_PATH = ROOT_DIR / "ui" / "js" / "editor.js"
PREVIEW_JS_PATH = ROOT_DIR / "ui" / "js" / "preview.js"
PDF_REGIONS_JS_PATH = ROOT_DIR / "ui" / "js" / "pdf_regions.js"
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


def test_phase5b_pen_tray_latex_popover_splitters_and_inspector_toggle_dom() -> None:
    _, parser = _parse_index_html()
    root = parser.root

    # Zero IDs duplicados
    assert len(parser.all_ids) == len(set(parser.all_ids))

    # Popover LaTeX na Pen Tray
    latex_btn = root.find_by_id("btn-latex-popover")
    assert latex_btn is not None
    assert latex_btn.attrs.get("aria-haspopup") == "true"
    assert latex_btn.attrs.get("aria-expanded") == "false"
    assert latex_btn.attrs.get("aria-controls") == "latex-tray-popover"

    latex_popover = root.find_by_id("latex-tray-popover")
    assert latex_popover is not None
    assert "is-hidden" in latex_popover.classes

    latex_chips = latex_popover.find_all(tag="button", css_class="latex-chip")
    assert {chip.attrs.get("data-latex") for chip in latex_chips} == {
        "frac",
        "int",
        "sqrt",
        "vec",
        "block",
    }

    snippet_select = latex_popover.find_by_id("select-latex-snippet")
    assert snippet_select is not None
    snippet_values = {
        opt.attrs.get("value") for opt in snippet_select.find_all(tag="option")
    }
    assert {"", "matrix", "cases", "aligned", "boxed"}.issubset(snippet_values)

    # Toggle do inspetor estilo Pages
    inspector_btn = root.find_by_id("btn-toggle-inspector")
    assert inspector_btn is not None
    assert inspector_btn.attrs.get("aria-controls") == "write-controls-panel"
    assert inspector_btn.attrs.get("aria-expanded") == "true"
    assert inspector_btn.attrs.get("aria-pressed") == "true"

    # Dois divisores arrastaveis acessiveis e na ordem correta dentro de #write-grid
    write_grid = root.find_by_id("write-grid")
    assert write_grid is not None
    child_ids = [child.attrs.get("id") for child in write_grid.children]
    assert child_ids == [
        "write-editor-panel",
        "splitter-editor-inspector",
        "write-controls-panel",
        "splitter-inspector-preview",
        "write-preview-panel",
    ]

    for splitter_id in ("splitter-editor-inspector", "splitter-inspector-preview"):
        splitter = write_grid.find_by_id(splitter_id)
        assert splitter is not None
        assert splitter.attrs.get("role") == "separator"
        assert splitter.attrs.get("aria-orientation") == "vertical"
        assert splitter.attrs.get("tabindex") == "0"

    # Preservacao de IDs criticos (Editor, LaTeX, Inspetor, Previa, Regioes e Lote 5A)
    present = set(parser.all_ids)
    critical_ids = {
        "app-shell",
        "btn-toggle-sidebar",
        "btn-quick-prefs",
        "quick-prefs-popover",
        "app-sidebar",
        "btn-mode-continuous",
        "btn-mode-pdf-regions",
        "btn-import-doc",
        "btn-clean-ai",
        "editor-clean-lang",
        "input-hex",
        "hex-swatch",
        "btn-apply-hex",
        "btn-clear-colors",
        "select-pen-instrument",
        "btn-format-underline",
        "btn-format-strike",
        "btn-insert-figure",
        "select-latex-snippet",
        "figures-strip",
        "editor-surface",
        "editor-stats",
        "write-editor-panel",
        "write-controls-panel",
        "write-preview-panel",
        "split-resizer",
        "select-paper-preset",
        "select-fold-mode",
        "select-finish-mode",
        "chk-export-transparent-png",
        "btn-export-region-sprites",
        "preview-viewport",
        "preview-stage",
        "preview-img",
        "preview-empty",
        "preview-loading",
        "preview-page-label",
        "btn-prev-page",
        "btn-next-page",
        "btn-toggle-regions-overlay",
        "btn-zoom-out",
        "preview-zoom-label",
        "btn-zoom-in",
        "btn-zoom-fit",
        "btn-refresh-preview",
        "preview-status-time",
        "preview-missing-badge",
        "regions-editor-pane",
        "regions-overlay",
        "regions-thumbs-rail",
        "regions-autofill-bar",
        "btn-autofill-detect",
        "btn-autofill-prepare",
        "btn-autofill-paste",
        "btn-autofill-fit-all",
    }
    missing = critical_ids - present
    assert not missing, f"IDs criticos ausentes: {sorted(missing)}"

    # HUD flutuante irma do viewport (nao pode ficar dentro de #preview-viewport)
    preview_panel = root.find_by_id("write-preview-panel")
    assert preview_panel is not None
    viewport = preview_panel.find_by_id("preview-viewport")
    assert viewport is not None
    assert viewport.find_by_id("btn-refresh-preview") is None
    assert viewport.find_by_id("btn-zoom-in") is None


def test_phase5b_security_offline_and_js_css_contracts() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    css = APP_CSS_PATH.read_text(encoding="utf-8")
    app_js = APP_JS_PATH.read_text(encoding="utf-8")
    editor_js = EDITOR_JS_PATH.read_text(encoding="utf-8")
    preview_js = PREVIEW_JS_PATH.read_text(encoding="utf-8")
    pdf_regions_js = PDF_REGIONS_JS_PATH.read_text(encoding="utf-8")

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
        ("editor.js", editor_js),
        ("preview.js", preview_js),
        ("pdf_regions.js", pdf_regions_js),
    ):
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} em {name}"

    # Persistencia dos divisores e toggle do inspetor em app.js
    assert "handwrite_workspace_split_widths" in app_js
    assert "handwrite_inspector_collapsed" in app_js

    # Zoom suave Ctrl+Scroll e pan ergonomico em preview.js
    assert '"wheel"' in preview_js
    assert "e.ctrlKey" in preview_js
    assert "passive: false" in preview_js
    assert '"can-pan"' in preview_js
    assert '"is-panning"' in preview_js
    assert '"Space"' in preview_js
    assert "e.button === 1" in preview_js
    assert "if (regionsMode) return;" in preview_js

    # Guarda de Space+pan em pdf_regions.js
    assert "isSpacePanActive" in pdf_regions_js

    # Tokens e estilos do Lote 5B em app.css
    for css_marker in (
        ".pen-tray",
        ".latex-tray-popover",
        ".preview-hud-pill",
        "backdrop-filter",
        ".workspace-splitter",
        ".inspector-collapsed",
        ".can-pan",
        ".is-panning",
        "--col-editor-w",
        "--col-inspector-w",
    ):
        assert css_marker in css, f"Regra/token ausente em app.css: {css_marker}"


def test_phase5b_locales_strict_parity_and_html_keys() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    assert set(dicts.keys()) == set(expected_langs)

    # Garante tambem que cada arquivo em ui/js/locales existe e nao tem string vazia
    for lang in expected_langs:
        assert (LOCALES_DIR / f"{lang}.js").is_file()

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")

    required_lote5b_keys = (
        "write.penTrayAria",
        "write.latexPopoverBtn",
        "write.latexPopoverTitle",
        "write.latexPopoverAria",
        "write.latexPopoverHeading",
        "workspace.inspectorBtn",
        "workspace.toggleInspectorHideTitle",
        "workspace.toggleInspectorShowTitle",
        "workspace.splitterEditorInspectorAria",
        "workspace.splitterInspectorPreviewAria",
        "workspace.splitterHint",
        "preview.zoomOutTitle",
        "preview.zoomInTitle",
        "preview.hudAria",
        "preview.panHintContinuous",
        "preview.panHintRegions",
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
        for key in required_lote5b_keys:
            assert key in lang_dict and lang_dict[key].strip() != ""

    html_i18n_keys = set(
        re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html)
    )
    missing_in_locales = html_i18n_keys - base_keys
    assert not missing_in_locales, (
        f"Chaves data-i18n ausentes nos locales: {sorted(missing_in_locales)}"
    )
