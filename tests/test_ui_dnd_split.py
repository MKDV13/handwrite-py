"""Testes unitarios da divisoria arrastavel, drag-and-drop e paridade i18n."""

from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite.bridge as bridge_mod  # noqa: E402
from handwrite.bridge import (  # noqa: E402
    EDITOR_SPLIT_RATIO_DEFAULT,
    EDITOR_SPLIT_RATIO_MAX,
    EDITOR_SPLIT_RATIO_MIN,
    HandwriteBridge,
)


def _extract_i18n_dictionaries(i18n_path: Path) -> dict[str, dict[str, str]]:
    text = i18n_path.read_text(encoding="utf-8")
    match = re.search(
        r"const\s+DICTIONARIES\s*=\s*(\{.*?\n\});",
        text,
        flags=re.DOTALL,
    )
    assert match is not None, "DICTIONARIES nao encontrado em ui/js/i18n.js"
    raw_obj = match.group(1)

    normalized = re.sub(
        r'^(\s*)(en|es|ru)\s*:\s*\{',
        r'\1"\2": {',
        raw_obj,
        flags=re.MULTILINE,
    )
    normalized = re.sub(r",(\s*[}\]])", r"\1", normalized)
    return json.loads(normalized)


def test_editor_split_ratio_persistence_and_clamping(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    initial = bridge.get_initial_state()
    assert initial["ok"] is True
    assert initial["editor_split_ratio"] == EDITOR_SPLIT_RATIO_DEFAULT

    saved = bridge.set_editor_split_ratio(0.62)
    assert saved["ok"] is True
    assert saved["editor_split_ratio"] == pytest.approx(0.62)

    prefs_file = tmp_path / "perfis" / "preferencias.json"
    assert prefs_file.is_file()
    prefs_data = json.loads(prefs_file.read_text(encoding="utf-8"))
    assert prefs_data["editor_split_ratio"] == pytest.approx(0.62)

    bridge_restarted = HandwriteBridge(base_dir=tmp_path)
    reloaded = bridge_restarted.get_initial_state()
    assert reloaded["ok"] is True
    assert reloaded["editor_split_ratio"] == pytest.approx(0.62)

    low_res = bridge.set_editor_split_ratio(0.05)
    assert low_res["ok"] is True
    assert low_res["editor_split_ratio"] == pytest.approx(EDITOR_SPLIT_RATIO_MIN)

    high_res = bridge.set_editor_split_ratio(0.95)
    assert high_res["ok"] is True
    assert high_res["editor_split_ratio"] == pytest.approx(EDITOR_SPLIT_RATIO_MAX)

    for bad in ("abc", True, None, float("nan"), float("inf")):
        err_res = bridge.set_editor_split_ratio(bad)  # type: ignore[arg-type]
        assert err_res["ok"] is False
        assert err_res["error"]

    prefs_file.write_text(
        json.dumps({"editor_split_ratio": 0.99}), encoding="utf-8"
    )
    assert bridge_restarted.get_initial_state()["editor_split_ratio"] == pytest.approx(
        EDITOR_SPLIT_RATIO_MAX
    )

    prefs_file.write_text(
        json.dumps({"editor_split_ratio": "corrompido"}), encoding="utf-8"
    )
    assert bridge_restarted.get_initial_state()["editor_split_ratio"] == pytest.approx(
        EDITOR_SPLIT_RATIO_DEFAULT
    )


def test_receive_dropped_project_valid_and_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    project_payload = {
        "schema_version": "1.0",
        "segments": [["Ola mundo", "#141414"]],
        "cor_padrao": "#141414",
        "profile": "demo",
        "papel_preset": "Pauta Universitária (7 mm)",
        "escala": 0.72,
    }
    raw_bytes = json.dumps(project_payload, ensure_ascii=False).encode("utf-8")
    b64 = base64.b64encode(raw_bytes).decode("ascii")

    res = bridge.receive_dropped_project("meu_projeto.hwpy", b64)
    assert res["ok"] is True
    assert res["path"] is None
    assert res["display_name"] == "meu_projeto.hwpy"
    assert res["state"]["segments"] == [["Ola mundo", "#141414"]]
    assert res["state"]["escala"] == pytest.approx(0.72)

    data_url_res = bridge.receive_dropped_project(
        "C:\\fakepath\\copia.hwpy",
        f"data:application/octet-stream;base64,{b64}",
    )
    assert data_url_res["ok"] is True
    assert data_url_res["display_name"] == "copia.hwpy"

    bad_ext = bridge.receive_dropped_project("notas.txt", b64)
    assert bad_ext["ok"] is False
    assert bad_ext["error"]

    bad_json = bridge.receive_dropped_project(
        "quebrado.hwpy",
        base64.b64encode(b"{invalido").decode("ascii"),
    )
    assert bad_json["ok"] is False
    assert bad_json["error"]

    monkeypatch.setattr(bridge_mod, "DROP_MAX_FILE_BYTES", 16)
    oversized = bridge.receive_dropped_project(
        "grande.hwpy",
        base64.b64encode(b"x" * 64).decode("ascii"),
    )
    assert oversized["ok"] is False
    assert oversized["error"]


def test_receive_dropped_files_scan_layout_paper_and_cleanup(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    scan_payload = [
        {
            "name": "scan_10.png",
            "data_b64": base64.b64encode(b"\x89PNG\r\n\x1a\nfake10").decode("ascii"),
        },
        {
            "name": "scan_2.pdf",
            "data_b64": base64.b64encode(b"%PDF-1.4\nfake2").decode("ascii"),
        },
        {
            "name": "scan_3.webp",
            "data_b64": base64.b64encode(b"RIFFxxxxWEBP").decode("ascii"),
        },
    ]
    scan_res = bridge.receive_dropped_files(scan_payload, kind="scan")
    assert scan_res["ok"] is True
    assert len(scan_res["files"]) == 3
    staged_paths = [Path(p) for p in scan_res["files"]]
    assert [p.name for p in staged_paths] == ["scan_10.png", "scan_2.pdf", "scan_3.webp"]
    assert all(p.is_file() for p in staged_paths)

    layout_bytes = json.dumps(
        {
            "page_size_mm": [210, 297],
            "canonical_size_px": [2480, 3508],
            "cells": [],
        }
    ).encode("utf-8")
    layout_res = bridge.receive_dropped_files(
        [
            {
                "name": "layout_pt.json",
                "data_b64": base64.b64encode(layout_bytes).decode("ascii"),
            }
        ],
        kind="layout",
    )
    assert layout_res["ok"] is True
    assert Path(layout_res["path"]).is_file()
    assert Path(layout_res["path"]).name == "layout_pt.json"

    bad_layout_json = bridge.receive_dropped_files(
        [
            {
                "name": "layout_bad.json",
                "data_b64": base64.b64encode(b"not-json").decode("ascii"),
            }
        ],
        kind="layout",
    )
    assert bad_layout_json["ok"] is False

    bad_ext = bridge.receive_dropped_files(
        [
            {
                "name": "script.exe",
                "data_b64": base64.b64encode(b"MZ").decode("ascii"),
            }
        ],
        kind="paper",
    )
    assert bad_ext["ok"] is False
    assert bad_ext["files"] == []

    paper_res = bridge.receive_dropped_files(
        [
            {
                "name": "folha.jpg",
                "data_b64": base64.b64encode(b"\xff\xd8\xff\xe0fakejpg").decode("ascii"),
            }
        ],
        kind="paper",
    )
    assert paper_res["ok"] is True
    assert Path(paper_res["path"]).is_file()

    temp_root = bridge._drop_temp_dir
    assert temp_root is not None and temp_root.is_dir()
    cleaned = bridge.cleanup_dropped_temp_files()
    assert cleaned["ok"] is True
    assert not temp_root.exists()


def test_validate_dropped_paths_and_native_event(tmp_path: Path) -> None:
    img_file = tmp_path / "pagina_1.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    txt_file = tmp_path / "ignorado.txt"
    txt_file.write_text("abc", encoding="utf-8")
    layout_file = tmp_path / "layout_en.json"
    layout_file.write_text(json.dumps({"cells": []}), encoding="utf-8")

    class _FakeWindow:
        def __init__(self) -> None:
            self.js_calls: list[str] = []

        def evaluate_js(self, script: str) -> None:
            self.js_calls.append(script)

    fake_win = _FakeWindow()
    bridge = HandwriteBridge(base_dir=tmp_path, window=fake_win)

    scan_ok = bridge.validate_dropped_paths(
        [str(img_file), str(txt_file), str(tmp_path / "nao_existe.png")],
        kind="scan",
    )
    assert scan_ok["ok"] is True
    assert scan_ok["files"] == [str(img_file.resolve())]
    assert "ignorado.txt" in scan_ok["rejected"]

    layout_ok = bridge.validate_dropped_paths([str(layout_file)], kind="layout")
    assert layout_ok["ok"] is True
    assert layout_ok["path"] == str(layout_file.resolve())

    only_bad = bridge.validate_dropped_paths([str(txt_file)], kind="paper")
    assert only_bad["ok"] is False

    bridge.handle_native_drop_event(
        {
            "type": "drop",
            "dataTransfer": {
                "files": [
                    {"name": "pagina_1.png", "pywebviewFullPath": str(img_file)},
                ]
            },
        }
    )
    assert len(fake_win.js_calls) == 1
    assert "__handwriteOnNativeDrop" in fake_win.js_calls[0]
    assert "pagina_1.png" in fake_win.js_calls[0]


def test_i18n_split_and_dnd_keys_parity_and_html_elements() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    expected_langs = ("pt-BR", "en", "es", "ru")
    assert set(dicts.keys()) == set(expected_langs)

    required_new_keys = (
        "write.resizerAria",
        "write.resizerHint",
        "dnd.overlayTitle",
        "dnd.overlayHintWrite",
        "dnd.overlayHintSheets",
        "dnd.overlayHintOther",
        "dnd.scansAdded",
        "dnd.layoutSelected",
        "dnd.paperSelected",
        "dnd.unsupportedFormat",
        "dnd.fileTooLarge",
    )

    base_keys = set(dicts["pt-BR"].keys())
    for lang in expected_langs:
        assert set(dicts[lang].keys()) == base_keys
        for key in required_new_keys:
            val = dicts[lang].get(key)
            assert isinstance(val, str) and val.strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="split-resizer"' in html
    assert 'id="drop-overlay"' in html
    write_idx = html.index('id="view-write"')
    profiles_idx = html.index('id="view-profiles"')
    resizer_idx = html.index('id="split-resizer"')
    assert write_idx < resizer_idx < profiles_idx
