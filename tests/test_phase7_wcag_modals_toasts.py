from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "ui"
INDEX_PATH = UI_DIR / "index.html"
TOKENS_PATH = UI_DIR / "styles" / "tokens.css"
APP_CSS_PATH = UI_DIR / "styles" / "app.css"
MODALS_PATH = UI_DIR / "js" / "modals.js"
I18N_PATH = UI_DIR / "js" / "i18n.js"


class _DocumentAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.by_id: dict[str, dict[str, str | None]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            self.ids.append(element_id)
            self.by_id[element_id] = attributes


def _block_declarations(css: str, selector: str) -> dict[str, str]:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match is not None, f"Missing CSS block: {selector}"
    return dict(
        re.findall(r"(--[\w-]+|[a-zA-Z][\w-]*)\s*:\s*([^;]+);", match.group(1))
    )


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.strip()
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", value), f"Expected six-digit hex color: {value}"
    return tuple(int(value[index : index + 2], 16) for index in (1, 3, 5))


def _relative_luminance(color: tuple[int, int, int]) -> float:
    channels = [component / 255 for component in color]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return sum(
        channel * weight
        for channel, weight in zip(
            linear, (0.2126, 0.7152, 0.0722), strict=True
        )
    )


def _contrast_ratio(foreground: str, background: str) -> float:
    first = _relative_luminance(_rgb(foreground))
    second = _relative_luminance(_rgb(background))
    lighter, darker = sorted((first, second), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _theme_tokens(theme: str) -> dict[str, str]:
    css = TOKENS_PATH.read_text(encoding="utf-8")
    selector = ":root" if theme == "light" else ':root[data-theme="dark"]'
    return _block_declarations(css, selector)


def test_wcag_contrast_for_light_and_dark_tokens() -> None:
    for theme in ("light", "dark"):
        tokens = _theme_tokens(theme)
        primary_min = _contrast_ratio(tokens["--btn-primary-text"], tokens["--accent-cta"])
        primary_hover_min = _contrast_ratio(
            tokens["--btn-primary-text"], tokens["--accent-cta-hover"]
        )
        danger_min = _contrast_ratio(tokens["--btn-danger-text"], tokens["--btn-danger-bg"])
        danger_hover_min = _contrast_ratio(
            tokens["--btn-danger-text"], tokens["--btn-danger-hover-bg"]
        )
        assert primary_min >= 4.5, (theme, primary_min)
        assert primary_hover_min >= 4.5, (theme, primary_hover_min)
        assert danger_min >= 4.5, (theme, danger_min)
        assert danger_hover_min >= 4.5, (theme, danger_hover_min)

        for surface in ("--bg-app", "--bg-surface", "--bg-subtle"):
            assert _contrast_ratio(tokens["--text-muted"], tokens[surface]) >= 4.5, (
                theme,
                surface,
            )
        for surface in ("--bg-app", "--bg-surface"):
            assert _contrast_ratio(tokens["--text-primary"], tokens[surface]) >= 7.0, (
                theme,
                surface,
            )

        assert _contrast_ratio(tokens["--accent-text"], tokens["--bg-surface"]) >= 4.5
        assert _contrast_ratio(tokens["--success-text"], tokens["--bg-surface"]) >= 4.5
        assert _contrast_ratio(tokens["--warning-text"], tokens["--bg-surface"]) >= 4.5
        assert _contrast_ratio(tokens["--danger-text"], tokens["--bg-surface"]) >= 4.5


def test_dark_editor_display_ink_preserves_readable_blue_and_red() -> None:
    tokens = _theme_tokens("dark")
    for token in ("--editor-ink-blue-display", "--editor-ink-red-display"):
        assert _contrast_ratio(tokens[token], tokens["--bg-surface"]) >= 4.5

    css = APP_CSS_PATH.read_text(encoding="utf-8")
    editor_js = (UI_DIR / "js" / "editor.js").read_text(encoding="utf-8")
    assert '.editor-surface span[data-display-ink="blue"]' in css
    assert '.editor-surface span[data-display-ink="red"]' in css
    assert "span.dataset.color = color;" in editor_js
    assert "span.dataset.displayInk = displayInk;" in editor_js


def test_css_references_resolve_and_ui_colors_are_tokenized() -> None:
    app_css = APP_CSS_PATH.read_text(encoding="utf-8")
    token_css = TOKENS_PATH.read_text(encoding="utf-8")
    declarations = set(re.findall(r"(--[\w-]+)\s*:", app_css + token_css))
    references = {
        match.group(1)
        for match in re.finditer(r"var\(\s*(--[\w-]+)([^)]*)\)", app_css)
        if "," not in match.group(2)
    }
    dynamic_tokens = {"--preview-zoom"}
    assert references - declarations - dynamic_tokens == set()

    color_literal = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
    for line in app_css.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or stripped.startswith("/*") or stripped.startswith("*"):
            continue
        assert color_literal.search(line) is None, line

    region_top = _block_declarations(app_css, ".region-detail-top")
    assert region_top.get("flex-wrap") == "wrap"
    assert "min-width" in region_top


def test_prompt_replacement_modal_contracts_and_toast_lifecycle() -> None:
    sources = list((UI_DIR / "js").glob("*.js"))
    assert all(
        re.search(r"window\.prompt|\bprompt\s*\(", path.read_text(encoding="utf-8")) is None
        for path in sources
    )

    modals = MODALS_PATH.read_text(encoding="utf-8")
    assert "variant === \"danger\"" in modals
    assert re.search(r"MAX_VISIBLE_TOASTS\s*=\s*4", modals)
    assert "toast-close-btn" in modals
    assert '"mouseenter"' in modals and '"mouseleave"' in modals
    assert '"focusin"' in modals and '"focusout"' in modals
    assert "trapModalFocus" in modals
    assert 'event.key === "Escape"' in modals
    assert 'event.key === "Enter"' in modals
    assert 'event.key !== "Tab"' in modals
    assert 'document.addEventListener("keydown", onKeyDown, true)' in modals

    modal_callers = (
        (UI_DIR / "js" / "app.js").read_text(encoding="utf-8"),
        (UI_DIR / "js" / "digital_pad.js").read_text(encoding="utf-8"),
        (UI_DIR / "js" / "pdf_regions.js").read_text(encoding="utf-8"),
        (UI_DIR / "js" / "inspector.js").read_text(encoding="utf-8"),
    )
    combined = "\n".join(modal_callers)
    for modal_name in (
        "shortcutsModalEl",
        "templatesModalEl",
        "operationProgressModalEl",
        "modalEls.backdrop",
        "autofillModalEl",
        "replicateModalEl",
        "elements.modalNewProfile",
    ):
        assert f"trapModalFocus({modal_name}" in combined


def test_html_ids_zoom_labels_and_primary_action_hierarchy() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")
    parser = _DocumentAudit()
    parser.feed(html)
    duplicates = [element_id for element_id, count in Counter(parser.ids).items() if count > 1]
    assert duplicates == []

    critical_ids = {
        "btn-export-pdf",
        "editor-surface",
        "btn-zoom-out",
        "btn-zoom-in",
        "modal-confirm",
        "btn-confirm-yes",
        "modal-prompt-input",
        "btn-prompt-confirm",
        "shortcuts-modal",
        "templates-modal",
        "replicate-regions-modal",
        "operation-progress-modal",
        "modal-digital-pad",
        "modal-autofill-json",
        "modal-new-profile",
        "btn-delete-region-preset",
        "btn-delete-continuous-preset",
    }
    assert critical_ids <= set(parser.ids)

    for element_id in ("btn-zoom-out", "btn-zoom-in"):
        attrs = parser.by_id[element_id]
        assert attrs.get("aria-label")
        assert attrs.get("title")
        assert attrs.get("data-i18n-aria-label")
        assert attrs.get("data-i18n-title")

    write_start = html.index('<section id="view-write"')
    profiles_start = html.index('<section id="view-profiles"')
    write_markup = html[write_start:profiles_start]
    visible_primary_classes = [
        classes
        for classes in re.findall(r"<button\b[^>]*\bclass=\"([^\"]*)\"", write_markup)
        if "btn-primary" in classes.split() and "is-hidden" not in classes.split()
    ]
    assert len(visible_primary_classes) == 0
    assert html.count('id="btn-export-pdf"') == 1
    assert "btn-secondary preview-hud-refresh" in html
    assert "btn-sm btn-secondary" in html


def test_frontend_security_contract_and_locale_parity() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")
    css = TOKENS_PATH.read_text(encoding="utf-8") + APP_CSS_PATH.read_text(encoding="utf-8")
    frontend_js = "\n".join(
        path.read_text(encoding="utf-8") for path in (UI_DIR / "js").rglob("*.js")
    )
    forbidden_js = re.compile(
        r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|"
        r"URL\.createObjectURL|Promise\.all(?:Settled)?|Promise\.race"
    )
    assert forbidden_js.search(frontend_js) is None
    assert re.search(r"<input\b[^>]*\btype=[\"']file[\"']", html, re.IGNORECASE) is None
    assert re.search(r"\bon[a-z]+\s*=", html, re.IGNORECASE) is None
    assert re.search(r"https?://", html + css, re.IGNORECASE) is None

    dictionaries = _extract_i18n_dictionaries(I18N_PATH)
    baseline = dictionaries["pt-BR"]
    expected_keys = set(baseline)
    for language, dictionary in dictionaries.items():
        assert set(dictionary) == expected_keys, language
        assert all(value.strip() for value in dictionary.values()), language
        for key in expected_keys:
            placeholders = set(re.findall(r"\{([^{}]+)\}", baseline[key]))
            assert set(re.findall(r"\{([^{}]+)\}", dictionary[key])) == placeholders, (
                language,
                key,
            )
