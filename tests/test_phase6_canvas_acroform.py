"""Testes do Lote 6A: Lock de mutacao PDF, Undo/Redo, handles/comparar e AcroForm."""

from __future__ import annotations

import re
import sys
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.acroform import (  # noqa: E402
    _converter_rect_pdf_para_norm,
    _resolver_campo_herdado,
    extrair_campos_acroform_pdf,
)
from handwrite.bridge import HandwriteBridge  # noqa: E402

INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
APP_JS_PATH = ROOT_DIR / "ui" / "js" / "app.js"
PDF_REGIONS_JS_PATH = ROOT_DIR / "ui" / "js" / "pdf_regions.js"
PREVIEW_JS_PATH = ROOT_DIR / "ui" / "js" / "preview.js"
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


class _DomNode:
    def __init__(self, tag: str, attrs: dict[str, str | None]) -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[_DomNode] = []

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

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


def _make_widget(
    rect: tuple[float, float, float, float],
    *,
    ft: str | None = "/Tx",
    t: str | None = None,
    tu: str | None = None,
    ff: int = 0,
    f: int = 4,
    q: int | None = None,
    parent: DictionaryObject | None = None,
) -> DictionaryObject:
    widget = DictionaryObject()
    widget[NameObject("/Type")] = NameObject("/Annot")
    widget[NameObject("/Subtype")] = NameObject("/Widget")
    widget[NameObject("/Rect")] = ArrayObject([FloatObject(v) for v in rect])
    widget[NameObject("/F")] = NumberObject(f)
    if ft is not None:
        widget[NameObject("/FT")] = NameObject(ft)
    if t is not None:
        widget[NameObject("/T")] = TextStringObject(t)
    if tu is not None:
        widget[NameObject("/TU")] = TextStringObject(tu)
    if ff:
        widget[NameObject("/Ff")] = NumberObject(ff)
    if q is not None:
        widget[NameObject("/Q")] = NumberObject(q)
    if parent is not None:
        widget[NameObject("/Parent")] = parent
    return widget


def _build_acroform_pdf(destino: Path) -> Path:
    writer = PdfWriter()

    # Pagina 0 (0 deg, 600x800):
    # - campo /Tx simples + /TU
    # - duplicata quase identica (deve deduplicar)
    # - campo multiline (/Ff = 4096)
    # - campo herdado de /Parent (sem /FT e /T no widget)
    # - campo oculto (/F = 2) -> ignorar
    # - campo NoView (/F = 32) -> ignorar
    # - checkbox /Btn -> ignorar
    p0 = writer.add_blank_page(width=600, height=800)
    parent_field = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("form1[0].campo_herdado"),
            NameObject("/Ff"): NumberObject(4096),
        }
    )
    parent_ref = writer._add_object(parent_field)
    w_name = _make_widget((60, 700, 300, 740), t="nome_completo", tu="Nome completo")
    w_name_dup = _make_widget((60, 700, 300, 740), t="nome_dup", tu="Duplicado")
    w_multi = _make_widget(
        (60, 500, 540, 620), t="observacoes", ff=4096, q=1
    )
    w_child = _make_widget((60, 300, 360, 360), ft=None, t=None, parent=parent_ref)
    w_hidden = _make_widget((60, 200, 300, 240), t="oculto", f=2)
    w_noview = _make_widget((60, 150, 300, 190), t="sem_visao", f=32)
    w_btn = _make_widget((60, 100, 100, 140), ft="/Btn", t="aceito")
    p0[NameObject("/Annots")] = ArrayObject(
        [
            writer._add_object(w)
            for w in (w_name, w_name_dup, w_multi, w_child, w_hidden, w_noview, w_btn)
        ]
    )

    # Pagina 1 (90 deg, 600x800):
    p1 = writer.add_blank_page(width=600, height=800)
    p1[NameObject("/Rotate")] = NumberObject(90)
    w_r90 = _make_widget((60, 700, 300, 740), t="rot90")
    p1[NameObject("/Annots")] = ArrayObject([writer._add_object(w_r90)])

    # Pagina 2 (180 deg, 600x800):
    p2 = writer.add_blank_page(width=600, height=800)
    p2[NameObject("/Rotate")] = NumberObject(180)
    w_r180 = _make_widget((60, 700, 300, 740), t="rot180")
    p2[NameObject("/Annots")] = ArrayObject([writer._add_object(w_r180)])

    with destino.open("wb") as fh:
        writer.write(fh)
    return destino


def _build_plain_pdf(destino: Path, pages: int = 3) -> Path:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with destino.open("wb") as fh:
        writer.write(fh)
    return destino


def test_acroform_rect_rotation_and_parent_cycle_guard() -> None:
    box = (0.0, 0.0, 600.0, 800.0)
    rect = (60.0, 700.0, 300.0, 740.0)

    r0 = _converter_rect_pdf_para_norm(rect, box, 0)
    assert r0 is not None
    assert r0 == pytest.approx((0.1, 0.075, 0.4, 0.05), abs=1e-5)

    r90 = _converter_rect_pdf_para_norm(rect, box, 90)
    assert r90 is not None
    assert r90 == pytest.approx((0.875, 0.1, 0.05, 0.4), abs=1e-5)

    r180 = _converter_rect_pdf_para_norm(rect, box, 180)
    assert r180 is not None
    assert r180 == pytest.approx((0.5, 0.875, 0.4, 0.05), abs=1e-5)

    r270 = _converter_rect_pdf_para_norm(rect, box, 270)
    assert r270 is not None
    assert r270 == pytest.approx((0.075, 0.5, 0.05, 0.4), abs=1e-5)

    # Tiny invalid rect returns None
    assert _converter_rect_pdf_para_norm((0, 0, 2, 2), box, 0) is None

    # Cycle protection in /Parent lookup
    a: dict = {}
    b: dict = {"/Parent": a}
    a["/Parent"] = b
    assert _resolver_campo_herdado(a, "/FT") is None


def test_acroform_extraction_filters_inheritance_rotation_and_empty_pdf(
    tmp_path: Path,
) -> None:
    acro_pdf = _build_acroform_pdf(tmp_path / "form.pdf")
    plain_pdf = _build_plain_pdf(tmp_path / "plain.pdf", pages=2)

    res = extrair_campos_acroform_pdf(acro_pdf)
    assert res["has_acroform"] is True
    assert res["total_found"] == 5
    assert res["pages_with_fields"] == [0, 1, 2]

    p0_regs = [r for r in res["regions"] if r["page_index"] == 0]
    assert len(p0_regs) == 3
    labels_p0 = [r["label"] for r in p0_regs]
    assert "Nome completo" in labels_p0
    assert "observacoes" in labels_p0
    assert "campo herdado" in labels_p0
    assert "oculto" not in labels_p0
    assert "sem visao" not in labels_p0
    assert "aceito" not in labels_p0

    by_label = {r["label"]: r for r in res["regions"]}
    assert by_label["Nome completo"]["multiline"] is False
    assert by_label["Nome completo"]["valign"] == "middle"
    assert by_label["observacoes"]["multiline"] is True
    assert by_label["observacoes"]["align"] == "center"
    assert by_label["observacoes"]["valign"] == "top"
    assert by_label["campo herdado"]["multiline"] is True
    assert by_label["rot90"]["x"] == pytest.approx(0.875, abs=1e-5)
    assert by_label["rot90"]["y"] == pytest.approx(0.1, abs=1e-5)
    assert by_label["rot180"]["x"] == pytest.approx(0.5, abs=1e-5)
    assert by_label["rot180"]["y"] == pytest.approx(0.875, abs=1e-5)

    # Single-page filter
    res_p1 = extrair_campos_acroform_pdf(acro_pdf, page_index=1)
    assert res_p1["total_found"] == 1
    assert res_p1["pages_with_fields"] == [1]

    # PDF without AcroForm
    res_empty = extrair_campos_acroform_pdf(plain_pdf)
    assert res_empty["has_acroform"] is False
    assert res_empty["total_found"] == 0
    assert res_empty["regions"] == []
    assert res_empty["pages_with_fields"] == []


def test_bridge_mutation_lock_reentrancy_acroform_and_concurrency(
    tmp_path: Path,
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    assert hasattr(bridge, "_pdf_doc_mutation_lock")
    # Reentrant RLock check
    with bridge._pdf_doc_mutation_lock:
        with bridge._pdf_doc_mutation_lock:
            assert True

    acro_pdf = _build_acroform_pdf(tmp_path / "acro_bridge.pdf")
    plain_pdf = _build_plain_pdf(tmp_path / "plain_bridge.pdf", pages=3)
    png_path = tmp_path / "img.png"
    Image.new("RGB", (400, 500), (255, 255, 255)).save(png_path)

    # AcroForm PDF
    loaded = bridge.load_pdf_regions_document(str(acro_pdf))
    assert loaded["ok"] is True
    det = bridge.detect_pdf_acroform_regions()
    assert det["ok"] is True
    assert det["has_acroform"] is True
    assert det["total_found"] == 5
    assert det["pages_with_fields"] == [0, 1, 2]

    # Plain PDF
    assert bridge.load_pdf_regions_document(str(plain_pdf))["ok"] is True
    det_plain = bridge.detect_pdf_acroform_regions()
    assert det_plain["ok"] is True
    assert det_plain["has_acroform"] is False
    assert det_plain["total_found"] == 0

    # Standalone image returns clean ok=True, has_acroform=False
    assert bridge.load_pdf_regions_document(str(png_path))["ok"] is True
    det_img = bridge.detect_pdf_acroform_regions()
    assert det_img["ok"] is True
    assert det_img["has_acroform"] is False
    assert det_img["total_found"] == 0

    # Concurrent reads + mutation on multipage PDF must not deadlock or error
    assert bridge.load_pdf_regions_document(str(acro_pdf))["ok"] is True
    errors: list[Exception] = []

    def worker_page() -> None:
        try:
            for _ in range(3):
                r = bridge.get_pdf_regions_page(0, dpi=72)
                assert r["ok"] is True
        except Exception as exc:  # pragma: no cover - captured for assertion
            errors.append(exc)

    def worker_thumbs() -> None:
        try:
            for _ in range(2):
                r = bridge.get_pdf_regions_thumbnails(96)
                assert r["ok"] is True
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    def worker_acro() -> None:
        try:
            for _ in range(3):
                r = bridge.detect_pdf_acroform_regions()
                assert r["ok"] is True
                assert r["has_acroform"] is True
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    def worker_move() -> None:
        try:
            r = bridge.move_pdf_regions_page(0, 1)
            assert r["ok"] is True
            r2 = bridge.move_pdf_regions_page(1, 0)
            assert r2["ok"] is True
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [
        threading.Thread(target=worker_page),
        threading.Thread(target=worker_thumbs),
        threading.Thread(target=worker_acro),
        threading.Thread(target=worker_move),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=15.0)
        assert not th.is_alive(), "Deadlock detectado em operacao concorrente de PDF"
    assert not errors, f"Erros em concorrencia: {errors}"


def test_phase6a_dom_security_and_locales_contracts() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    parser = _SimpleDomParser()
    parser.feed(html)
    root = parser.root

    # Zero duplicate IDs
    assert len(parser.all_ids) == len(set(parser.all_ids))

    # Required new Phase 6A IDs
    present = set(parser.all_ids)
    required_ids = {
        "btn-regions-undo",
        "btn-regions-redo",
        "btn-regions-compare-original",
        "btn-detect-acroform",
        "btn-replicate-regions",
        "replicate-regions-modal",
        "replicate-source-select",
        "replicate-target-select",
        "replicate-custom-range-input",
        "chk-replicate-copy-text",
        "btn-replicate-confirm",
        "btn-replicate-cancel",
        "btn-replicate-close",
    }
    missing = required_ids - present
    assert not missing, f"IDs da Fase 6A ausentes: {sorted(missing)}"

    rep_modal = root.find_by_id("replicate-regions-modal")
    assert rep_modal is not None
    assert rep_modal.attrs.get("role") == "dialog"
    assert rep_modal.attrs.get("aria-modal") == "true"

    # Compare original must live outside #preview-viewport
    viewport = root.find_by_id("preview-viewport")
    assert viewport is not None
    assert viewport.find_by_id("btn-regions-compare-original") is None

    # Security checks
    css = APP_CSS_PATH.read_text(encoding="utf-8")
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None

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
    for path in (PDF_REGIONS_JS_PATH, PREVIEW_JS_PATH, APP_JS_PATH, MODALS_JS_PATH):
        src = path.read_text(encoding="utf-8")
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} em {path.name}"

    pdf_regions_js = PDF_REGIONS_JS_PATH.read_text(encoding="utf-8")
    preview_js = PREVIEW_JS_PATH.read_text(encoding="utf-8")
    assert "HISTORY_LIMIT = 100" in pdf_regions_js
    assert "isMutatingDoc" in pdf_regions_js
    assert '["nw", "n", "ne", "e", "se", "s", "sw", "w"]' in pdf_regions_js
    assert "detect_pdf_acroform_regions" in pdf_regions_js
    assert "comparing-original" in pdf_regions_js
    assert "--preview-zoom" in preview_js
    assert "--preview-zoom" in css
    assert ".region-rotate-handle" in css

    # Strict parity across all 5 locales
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
