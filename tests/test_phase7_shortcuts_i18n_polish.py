from __future__ import annotations

import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from _i18n_helper import _extract_i18n_dictionaries
from handwrite.markup import parse_image_block_line, parse_inline_spans

UI_DIR = ROOT_DIR / "ui"
INDEX_PATH = UI_DIR / "index.html"
I18N_PATH = UI_DIR / "js" / "i18n.js"
SHORTCUTS_PATH = UI_DIR / "js" / "shortcuts.js"


def _inline(text: str):
    return parse_inline_spans([(char, (20, 20, 20)) for char in text], latex=False)


@pytest.mark.parametrize(
    ("localized", "legacy"),
    [
        ("[hl=green]word[/hl]", "[hl=verde]word[/hl]"),
        ("[hl=pink]word[/hl]", "[hl=rosa]word[/hl]"),
        ("[hl=blue]word[/hl]", "[hl=azul]word[/hl]"),
        ("[hl=yellow]word[/hl]", "[hl=amarelo]word[/hl]"),
    ],
)
def test_english_highlight_aliases_match_portuguese(localized: str, legacy: str) -> None:
    assert _inline(localized) == _inline(legacy)


def test_english_ink_color_alias_matches_portuguese_tag() -> None:
    assert _inline("[color=#1d4ed8]word[/color]") == _inline(
        "[cor=#1d4ed8]word[/cor]"
    )


@pytest.mark.parametrize(("align", "localized"), [("left", "esquerda"), ("right", "direita")])
def test_image_alignment_aliases_are_normalized(align: str, localized: str) -> None:
    block = parse_image_block_line(f"[img:fig1|width=75%|align={align}]")
    legacy = parse_image_block_line(f"[img:fig1|largura=75%|alinhar={localized}]")
    assert block == legacy
    assert block is not None and block.align == align
    assert block.width_ratio == pytest.approx(0.75)


def test_image_center_alias_and_legacy_tags_remain_supported() -> None:
    block = parse_image_block_line("[img:fig1|width=75%|align=center]")
    legacy = parse_image_block_line("[img:fig1|largura=75%|alinhar=centro]")
    assert block == legacy
    assert block is not None and block.align == "center"
    assert _inline("[hl=verde]x[/hl] [cor=red]y[/cor] [u]z[/u] [s]w[/s]")


def test_shortcuts_dispatcher_is_integrated_and_covers_desktop_keys() -> None:
    source = SHORTCUTS_PATH.read_text(encoding="utf-8")
    app = (UI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    assert SHORTCUTS_PATH.exists()
    assert 'from "./shortcuts.js"' in app
    assert "createShortcuts({" in app
    for token in (
        "KeyO",
        "KeyE",
        "KeyS",
        "event.shiftKey",
        "event.code === \"Enter\"",
        'key === "+"',
        'key === "="',
        'key === "-"',
        'key === "0"',
        "KeyD",
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "event.shiftKey ? 10 : 1",
        "PageUp",
        "PageDown",
        "Escape",
    ):
        assert token in source, token
    assert "isTextEntryTarget(event.target)" in source
    assert "refreshPreview?.();" in source


class _HtmlAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.stack: list[tuple[str, dict[str, str | None]]] = []
        self.untranslated_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            self.ids.append(element_id)
        self.stack.append((tag, attributes))

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self.handle_starttag(tag, attrs)
        self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.stack = self.stack[:index]
                return

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if not text or not self.stack:
            return
        if any(
            tag in {"svg", "style", "script", "path", "line", "circle", "rect", "kbd"}
            for tag, _ in self.stack
        ):
            return
        if any(
            "data-i18n" in attrs
            or "hidden" in attrs
            or attrs.get("aria-hidden") == "true"
            or "is-hidden" in (attrs.get("class") or "").split()
            for _, attrs in self.stack
        ):
            return
        if re.fullmatch(
            r"(?:[A-Z]{1,5}(?:-[A-Z]{2,5})?|[A-Z]|fx|a|[1-3]x|"
            r"U\+[0-9A-F]+|v\d+(?:\.\d+)+|"
            r"\d+(?:[.,]\d+)?(?: chars?| px|%)?|"
            r"\d+ / \d+(?: \(\d+%\))?|"
            r"Português \(PT-BR\)|English \(EN\)|Español \(ES\)|"
            r"Русский \(RU\)|Français \(FR\))",
            text,
        ):
            return
        if re.search(r"[A-Za-zÀ-ÖØ-öø-ÿА-Яа-я]", text):
            self.untranslated_text.append(text)


def test_i18n_parity_and_human_facing_update_language() -> None:
    dictionaries = _extract_i18n_dictionaries(I18N_PATH)
    baseline = dictionaries["pt-BR"]
    expected_keys = set(baseline)
    for language, dictionary in dictionaries.items():
        assert set(dictionary) == expected_keys, language
        assert all(value.strip() for value in dictionary.values()), language
        for key in expected_keys:
            assert set(re.findall(r"\{([^{}]+)\}", dictionary[key])) == set(
                re.findall(r"\{([^{}]+)\}", baseline[key])
            ), (language, key)
        values = "\n".join(dictionary.values()).casefold()
        assert "staging" not in values
        assert "assinatura pe" not in values
        assert "pe signature" not in values


def test_empty_state_ctas_and_anti_fouc_markup() -> None:
    html = INDEX_PATH.read_text(encoding="utf-8")
    assert '<html lang="pt-BR" data-theme="system" class="i18n-pending">' in html
    assert 'classList.remove("i18n-pending")' in (
        UI_DIR / "js" / "app.js"
    ).read_text(encoding="utf-8")
    for element_id in (
        "btn-empty-load-pdf",
        "btn-empty-open-templates",
        "btn-empty-detect-acroform",
    ):
        assert f'id="{element_id}"' in html
    parser = _HtmlAudit()
    parser.feed(html)
    assert [key for key, count in Counter(parser.ids).items() if count > 1] == []
    assert parser.untranslated_text == []
    inspector = (UI_DIR / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "btn-empty-open-pad" in inspector
    assert "btn-empty-clear-glyph-search" in inspector


def test_frontend_changes_keep_safe_dom_and_offline_contracts() -> None:
    javascript = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [
            SHORTCUTS_PATH,
            UI_DIR / "js" / "app.js",
            UI_DIR / "js" / "preview.js",
            UI_DIR / "js" / "pdf_regions.js",
            UI_DIR / "js" / "inspector.js",
        ]
    )
    forbidden = re.compile(
        r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|"
        r"URL\.createObjectURL|Promise\.all(?:Settled)?|Promise\.race|"
        r"window\.prompt",
        re.IGNORECASE,
    )
    assert forbidden.search(javascript) is None
    html = INDEX_PATH.read_text(encoding="utf-8")
    css = (UI_DIR / "styles" / "tokens.css").read_text(encoding="utf-8") + (
        UI_DIR / "styles" / "app.css"
    ).read_text(encoding="utf-8")
    assert re.search(r"https?://", html + css, re.IGNORECASE) is None
    assert re.search(r"<input\b[^>]*\btype=[\"']file[\"']", html, re.IGNORECASE) is None
    assert re.search(r"\bon[a-z]+\s*=", html, re.IGNORECASE) is None
