"""Testes do Lote 6C: A3-06 (erros/presets/nomes), A3-09 (progresso/cancelamento) e A3-12 (ausentes)."""

from __future__ import annotations

import base64
import errno
import inspect
import io
import json
import os
import re
import subprocess
import sys
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfWriter

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge, _err  # noqa: E402
from handwrite.comics import (  # noqa: E402
    BUILTIN_REGION_PRESETS,
    exportar_paginas_cbz,
    exportar_paginas_png,
)
from handwrite.errors import (  # noqa: E402
    CANONICAL_ERROR_CODES,
    OperationCancelledError,
    get_default_filename,
    make_error,
    map_exception_to_error,
)
from handwrite.extractor import extrair_glifos  # noqa: E402
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes  # noqa: E402

INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
APP_CSS_PATH = ROOT_DIR / "ui" / "styles" / "app.css"
I18N_JS_PATH = ROOT_DIR / "ui" / "js" / "i18n.js"
LOCALES_DIR = ROOT_DIR / "ui" / "js" / "locales"
JS_FILES = (
    ROOT_DIR / "ui" / "js" / "i18n.js",
    ROOT_DIR / "ui" / "js" / "app.js",
    ROOT_DIR / "ui" / "js" / "project_io.js",
    ROOT_DIR / "ui" / "js" / "pdf_regions.js",
    ROOT_DIR / "ui" / "js" / "inspector.js",
    ROOT_DIR / "ui" / "js" / "sheets.js",
    ROOT_DIR / "ui" / "js" / "digital_pad.js",
)


class _SimpleDomParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.all_ids: list[str] = []
        self.by_id: dict[str, tuple[str, dict[str, str | None]]] = {}

    def _record(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        amap = dict(attrs)
        elem_id = amap.get("id")
        if elem_id is not None:
            self.all_ids.append(str(elem_id))
            self.by_id[str(elem_id)] = (tag, amap)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record(tag, attrs)

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        self._record(tag, attrs)


def _make_blank_pdf(path: Path, pages: int = 3) -> Path:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _make_tiny_png_data_url() -> str:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    img.paste((20, 20, 20, 255), (20, 20, 44, 44))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def test_errors_module_make_map_and_default_filenames() -> None:
    err = make_error("errors.pdf_invalid", file="a.pdf", page=2, ignored=None, bad=float("nan"))
    assert err["ok"] is False
    assert err["error_code"] == "pdf_invalid"
    assert err["error_params"] == {"file": "a.pdf", "page": 2}
    assert isinstance(err["error"], str) and err["error"].strip()
    assert "cancelled" not in err
    assert json.dumps(err)

    explicit_code_err = _err(
        "Auto-atualizacao nao suportada neste canal.",
        {"error_code": "not_capable", "reason": "store_channel"},
    )
    assert explicit_code_err["error_code"] == "not_capable"
    assert explicit_code_err["reason"] == "store_channel"

    cancelled_err = make_error("operation_cancelled")
    assert cancelled_err["cancelled"] is True
    assert cancelled_err["error_code"] == "operation_cancelled"

    assert map_exception_to_error(FileNotFoundError("x"))["error_code"] == "file_not_found"
    assert map_exception_to_error(PermissionError("denied"))["error_code"] == "permission_denied"
    assert (
        map_exception_to_error(PermissionError("Perfil somente-leitura"))["error_code"]
        == "profile_readonly"
    )
    enospc = OSError(errno.ENOSPC, "No space left on device")
    assert map_exception_to_error(enospc)["error_code"] == "disk_full"
    assert (
        map_exception_to_error(OperationCancelledError("stop"))["error_code"]
        == "operation_cancelled"
    )
    assert map_exception_to_error(OperationCancelledError("stop"))["cancelled"] is True
    assert (
        map_exception_to_error(ValueError("PDF protegido por senha"))["error_code"]
        == "pdf_encrypted"
    )
    assert (
        map_exception_to_error(ValueError("Arquivo PDF invalido"))["error_code"]
        == "pdf_invalid"
    )
    assert map_exception_to_error(MemoryError())["error_code"] == "out_of_memory"
    assert map_exception_to_error(RuntimeError("boom"))["error_code"] == "unexpected"

    # Tracebacks nunca vazam para o campo error
    tb_err = map_exception_to_error(
        RuntimeError("Traceback (most recent call last):\n  File 'a.py', line 1")
    )
    assert "traceback" not in tb_err["error"].lower()

    # Nomes padrao localizados e seguros no Windows nos 5 idiomas
    expected_exts = {
        "project": ".hwpy",
        "pdf_export": ".pdf",
        "pdf_regions_export": ".pdf",
        "cbz_export": ".cbz",
        "guide_sheet": ".pdf",
    }
    bad_chars = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
    for kind, ext in expected_exts.items():
        for lang in ("pt-BR", "en", "es", "ru", "fr"):
            fname = get_default_filename(kind, lang)
            assert fname.endswith(ext), f"{kind}/{lang} -> {fname}"
            assert bad_chars.search(fname) is None
            assert fname == fname.strip(" .")
            assert len(fname) > len(ext)


def test_bridge_real_error_codes_and_lazy_import_isolation(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    # 1. Projeto .hwpy inexistente
    r_missing = bridge.load_project(str(tmp_path / "nao_existe.hwpy"))
    assert r_missing["ok"] is False
    assert r_missing["error_code"] == "file_not_found"
    assert isinstance(r_missing["error_params"], dict)
    assert r_missing["error"].strip()

    # 2. Perfil Demo somente leitura
    r_ro = bridge.save_digital_glyph("demo", "a", _make_tiny_png_data_url())
    assert r_ro["ok"] is False
    assert r_ro["error_code"] == "profile_readonly"
    assert r_ro["error"].strip()

    # 3. Exportacao continua com texto vazio
    r_empty = bridge.export_pdf(
        {"mode": "continuous", "profile": "demo", "texto": "   "},
        output_path=str(tmp_path / "vazio.pdf"),
    )
    assert r_empty["ok"] is False
    assert r_empty["error_code"] == "empty_text"
    assert r_empty["error"].strip()

    # 4. PDF invalido/corrompido
    bad_pdf = tmp_path / "corrompido.pdf"
    bad_pdf.write_bytes(b"NOT_A_REAL_PDF_CONTENT")
    r_pdf = bridge.load_pdf_regions_document(str(bad_pdf))
    assert r_pdf["ok"] is False
    assert r_pdf["error_code"] == "pdf_invalid"
    assert r_pdf["error"].strip()

    # 5. Subprocesso limpo confirma zero imports pesados ao carregar errors + bridge
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC_DIR)
    script = """
import sys
heavy = {"cv2", "pypdfium2", "pypdf", "reportlab", "numpy"}
import handwrite.errors
import handwrite.bridge
loaded = heavy.intersection(sys.modules)
assert not loaded, f"heavy modules loaded: {sorted(loaded)}"
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def test_bridge_progress_lifecycle_and_cancel_export_hygiene(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    snap0 = bridge.get_operation_progress()
    assert snap0["active"] is False
    assert snap0["current"] == 0
    assert snap0["total"] == 0

    ev = bridge._begin_progress("export_pdf", total=4, cancellable=True, stage="rendering")
    bridge._update_progress(2, 4, "rendering")
    snap1 = bridge.get_operation_progress()
    assert snap1["active"] is True
    assert snap1["kind"] == "export_pdf"
    assert snap1["current"] == 2
    assert snap1["total"] == 4
    assert snap1["cancelled"] is False

    cancel_res = bridge.cancel_active_operation()
    assert cancel_res["ok"] is True
    assert ev.is_set() is True
    assert bridge.get_operation_progress()["cancelled"] is True
    bridge._end_progress()
    assert bridge.get_operation_progress()["active"] is False

    # Progress & cancelamento em exportar_paginas_png (zero .tmp / parciais)
    pages = [Image.new("RGB", (60, 80), (255, 255, 255)) for _ in range(3)]
    png_events: list[tuple[int, int, str]] = []
    out_png_ok = tmp_path / "png_ok"
    saved = exportar_paginas_png(
        pages,
        out_png_ok,
        progress_cb=lambda c, t, s: png_events.append((c, t, s)),
    )
    assert len(saved) == 3
    assert [(c, t) for c, t, _ in png_events] == [(1, 3), (2, 3), (3, 3)]

    cancel_png = threading.Event()
    out_png_cancel = tmp_path / "png_cancel"
    with pytest.raises(OperationCancelledError):
        exportar_paginas_png(
            pages,
            out_png_cancel,
            progress_cb=lambda c, t, s: cancel_png.set() if c == 1 else None,
            cancel_event=cancel_png,
        )
    assert list(out_png_cancel.glob("*")) == []

    # Progress & cancelamento em exportar_paginas_cbz (zero .tmp / .cbz parcial)
    cbz_events: list[tuple[int, int, str]] = []
    cbz_ok = tmp_path / "ok.cbz"
    exportar_paginas_cbz(
        pages,
        cbz_ok,
        progress_cb=lambda c, t, s: cbz_events.append((c, t, s)),
    )
    assert cbz_ok.is_file()
    assert [(c, t) for c, t, _ in cbz_events] == [(1, 3), (2, 3), (3, 3)]

    cancel_cbz = threading.Event()
    cbz_cancel = tmp_path / "cancel.cbz"
    with pytest.raises(OperationCancelledError):
        exportar_paginas_cbz(
            pages,
            cbz_cancel,
            progress_cb=lambda c, t, s: cancel_cbz.set() if c == 1 else None,
            cancel_event=cancel_cbz,
        )
    assert not cbz_cancel.exists()
    assert list(tmp_path.glob("*.tmp")) == []

    # Progress & cancelamento em renderizar_lista_pdf_regioes
    src_pdf = _make_blank_pdf(tmp_path / "lista_3p.pdf", pages=3)
    reg_events: list[tuple[int, int, str]] = []
    out_reg_pdf = tmp_path / "reg_ok.pdf"
    r_ok = renderizar_lista_pdf_regioes(
        src_pdf,
        [],
        dir_glifos=ROOT_DIR / "assets" / "demo_profile",
        dpi=96,
        saida_pdf=out_reg_pdf,
        retornar_paginas=False,
        export_quality="standard_300",
        progress_cb=lambda c, t, s: reg_events.append((c, t, s)),
    )
    assert r_ok["cancelled"] is False
    assert out_reg_pdf.is_file()
    assert [(c, t) for c, t, _ in reg_events] == [(1, 3), (2, 3), (3, 3)]

    cancel_reg = threading.Event()
    out_reg_cancel = tmp_path / "reg_cancel.pdf"
    r_cancel = renderizar_lista_pdf_regioes(
        src_pdf,
        [],
        dir_glifos=ROOT_DIR / "assets" / "demo_profile",
        dpi=96,
        saida_pdf=out_reg_cancel,
        retornar_paginas=False,
        export_quality="standard_300",
        progress_cb=lambda c, t, s: cancel_reg.set() if c == 1 else None,
        cancel_event=cancel_reg,
    )
    assert r_cancel["cancelled"] is True
    assert not out_reg_cancel.exists()
    assert list(tmp_path.glob("*.tmp")) == []

    # Cancelamento via bridge.cancel_active_operation() durante export_pdf continuo
    orig_update = bridge._update_progress
    triggered_cancel = False

    def _cancel_after_first(cur: int, tot: int | None = None, stage: str = "") -> None:
        nonlocal triggered_cancel
        orig_update(cur, tot, stage)
        if not triggered_cancel and cur >= 1:
            triggered_cancel = True
            bridge.cancel_active_operation()

    bridge._update_progress = _cancel_after_first  # type: ignore[method-assign]
    long_text = "\n\n".join(
        f"Paragrafo {i} " + ("texto de teste longo " * 25) for i in range(1, 20)
    )
    cont_cancel_pdf = tmp_path / "cont_cancel.pdf"
    r_cont_cancel = bridge.export_pdf(
        {"mode": "continuous", "profile": "demo", "texto": long_text, "escala": 0.85},
        output_path=str(cont_cancel_pdf),
    )
    assert r_cont_cancel["ok"] is False
    assert r_cont_cancel["cancelled"] is True
    assert r_cont_cancel["error_code"] == "operation_cancelled"
    assert not cont_cancel_pdf.exists()
    assert list(tmp_path.glob("*.tmp")) == []
    assert bridge.get_operation_progress()["active"] is False

    # Assinatura e cancelamento limpo em extractor.extrair_glifos
    sig = inspect.signature(extrair_glifos)
    assert "progress_cb" in sig.parameters
    assert "cancel_event" in sig.parameters
    dummy_img = tmp_path / "scan.png"
    pages[0].save(dummy_img)
    dummy_layout = {
        "page_size_mm": [210.0, 297.0],
        "canonical_size_px": [2480, 3508],
        "fiducials_mm": {
            "top_left": [10.0, 10.0],
            "top_right": [200.0, 10.0],
            "bottom_right": [200.0, 287.0],
            "bottom_left": [10.0, 287.0],
        },
        "num_pages": 1,
        "cells": [
            {
                "page": 0,
                "char": "a",
                "unicode": "U+0061",
                "variation": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.1,
                "h": 0.1,
            }
        ],
    }
    ext_cancel = threading.Event()
    ext_cancel.set()
    ext_out = tmp_path / "ext_profile"
    with pytest.raises(OperationCancelledError):
        extrair_glifos(
            [dummy_img],
            layout_path=None,
            saida_dir=ext_out,
            layout=dummy_layout,
            cancel_event=ext_cancel,
        )
    assert not (ext_out / "metadados.json").exists()


def test_missing_chars_returned_across_preview_and_all_exports(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    missing_char = "¥"  # Verificado ausente no demo_profile

    cont_payload = {
        "mode": "continuous",
        "profile": "demo",
        "texto": f"Valor: {missing_char} 100",
        "escala": 0.65,
        "seed": 11,
        "latex": False,
    }

    prev = bridge.render_preview(cont_payload)
    assert prev["ok"] is True
    assert missing_char in prev["ausentes"]
    assert prev["ausentes_count"] == len(prev["ausentes"]) >= 1

    exp_pdf = bridge.export_pdf(cont_payload, output_path=str(tmp_path / "miss.pdf"))
    assert exp_pdf["ok"] is True
    assert missing_char in exp_pdf["ausentes"]
    assert exp_pdf["ausentes_count"] == len(exp_pdf["ausentes"]) >= 1

    exp_pngs = bridge.export_images_folder(cont_payload, output_dir=str(tmp_path / "miss_pngs"))
    assert exp_pngs["ok"] is True
    assert missing_char in exp_pngs["ausentes"]
    assert exp_pngs["ausentes_count"] == len(exp_pngs["ausentes"]) >= 1

    exp_cbz = bridge.export_cbz(cont_payload, output_path=str(tmp_path / "miss.cbz"))
    assert exp_cbz["ok"] is True
    assert missing_char in exp_cbz["ausentes"]
    assert exp_cbz["ausentes_count"] == len(exp_cbz["ausentes"]) >= 1

    # Modo Regioes: preview, PDF, sprites e CBZ
    src_pdf = _make_blank_pdf(tmp_path / "miss_src.pdf", pages=1)
    loaded = bridge.load_pdf_regions_document(str(src_pdf))
    assert loaded["ok"] is True
    reg_payload = {
        "mode": "pdf_regions",
        "profile": "demo",
        "page_index": 0,
        "dpi": 120,
        "seed": 12,
        "regions": [
            {
                "id": "r_1",
                "label": "Q1",
                "page": 0,
                "x": 0.1,
                "y": 0.1,
                "w": 0.6,
                "h": 0.2,
                "text": f"Teste {missing_char}",
            }
        ],
    }

    reg_prev = bridge.render_pdf_regions_preview(reg_payload)
    assert reg_prev["ok"] is True
    assert missing_char in reg_prev["ausentes"]
    assert reg_prev["ausentes_count"] == len(reg_prev["ausentes"]) >= 1

    reg_pdf = bridge.export_pdf_regions(reg_payload, output_path=str(tmp_path / "reg_miss.pdf"))
    assert reg_pdf["ok"] is True
    assert missing_char in reg_pdf["ausentes"]
    assert reg_pdf["ausentes_count"] == len(reg_pdf["ausentes"]) >= 1

    reg_sprites = bridge.export_region_sprites(
        {**reg_payload, "dpi": 96}, output_dir=str(tmp_path / "reg_sprites")
    )
    assert reg_sprites["ok"] is True
    assert missing_char in reg_sprites["ausentes"]
    assert reg_sprites["ausentes_count"] == len(reg_sprites["ausentes"]) >= 1


def test_phase6c_ui_contracts_security_and_locale_parity() -> None:
    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    parser = _SimpleDomParser()
    parser.feed(html)

    assert len(parser.all_ids) == len(set(parser.all_ids)), "IDs duplicados em index.html"
    required_ids = {
        "operation-progress-modal",
        "operation-progress-title",
        "operation-progress-bar",
        "operation-progress-text",
        "btn-cancel-operation",
        "inspector-loading-state",
        "preview-missing-badge",
        "missing-chars-popover",
        "missing-chars-list",
        "btn-close-missing-popover",
    }
    assert not (required_ids - set(parser.all_ids))

    prog_tag, prog_attrs = parser.by_id["operation-progress-modal"]
    assert prog_tag == "div"
    assert "hidden" in prog_attrs
    assert prog_attrs.get("role") == "dialog"
    assert prog_attrs.get("aria-modal") == "true"
    assert prog_attrs.get("aria-labelledby") == "operation-progress-title"

    _, bar_attrs = parser.by_id["operation-progress-bar"]
    assert bar_attrs.get("role") == "progressbar"
    assert bar_attrs.get("aria-valuemin") == "0"
    assert bar_attrs.get("aria-valuemax") == "100"
    assert bar_attrs.get("aria-valuenow") == "0"

    badge_tag, badge_attrs = parser.by_id["preview-missing-badge"]
    assert badge_tag == "button"
    assert badge_attrs.get("aria-haspopup") == "true"
    assert badge_attrs.get("aria-expanded") == "false"
    assert badge_attrs.get("aria-controls") == "missing-chars-popover"

    _, insp_loading_attrs = parser.by_id["inspector-loading-state"]
    assert "hidden" in insp_loading_attrs

    _, pop_attrs = parser.by_id["missing-chars-popover"]
    assert "hidden" in pop_attrs

    css = APP_CSS_PATH.read_text(encoding="utf-8")
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()
    assert re.search(r"https?://", html, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", css, flags=re.IGNORECASE) is None

    forbidden = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
        "window.prompt",
    )
    for path in JS_FILES:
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

        for code in CANONICAL_ERROR_CODES:
            err_key = f"errors.{code}"
            assert err_key in lang_dict, f"{err_key} ausente em {lang}"

        for preset in BUILTIN_REGION_PRESETS:
            preset_id = preset["builtin_id"]
            assert f"regionPresets.{preset_id}" in lang_dict, (
                f"regionPresets.{preset_id} ausente em {lang}"
            )

    html_i18n_keys = set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html))
    missing_i18n = html_i18n_keys - base_keys
    assert not missing_i18n, f"Chaves data-i18n ausentes nos locales: {sorted(missing_i18n)}"
