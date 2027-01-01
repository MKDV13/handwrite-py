"""Testes unitarios da divisoria arrastavel, drag-and-drop e paridade i18n."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite.bridge as bridge_mod  # noqa: E402
import handwrite.bridge_drops as bridge_drops_mod  # noqa: E402
from handwrite.bridge import (  # noqa: E402
    EDITOR_SPLIT_RATIO_DEFAULT,
    EDITOR_SPLIT_RATIO_MAX,
    EDITOR_SPLIT_RATIO_MIN,
    HandwriteBridge,
    _decode_dropped_base64,
)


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
    paper_path = Path(paper_res["path"]).resolve()
    assert paper_path.is_file()
    dropped_papers_dir = (tmp_path / "dropped_papers").resolve()
    assert paper_path.is_relative_to(dropped_papers_dir)

    temp_root = bridge._drop_temp_dir
    assert temp_root is not None and temp_root.is_dir()
    assert not paper_path.is_relative_to(temp_root)
    cleaned = bridge._cleanup_dropped_temp_files()
    assert cleaned["ok"] is True
    assert not temp_root.exists()
    assert paper_path.is_file()


def _drop_paper(bridge: HandwriteBridge, name: str, content: bytes) -> Path:
    response = bridge.receive_dropped_files(
        [{"name": name, "data_b64": base64.b64encode(content).decode("ascii")}],
        kind="paper",
    )
    assert response["ok"] is True
    return Path(response["path"]).resolve()


def test_dropped_papers_lru_prunes_oldest_and_empty_shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_FILES", 2)
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_BYTES", 1024)
    bridge = HandwriteBridge(base_dir=tmp_path)

    oldest = _drop_paper(bridge, "old.jpg", b"old")
    os.utime(oldest, ns=(1_000_000_000, 1_000_000_000))
    middle = _drop_paper(bridge, "middle.jpg", b"middle")
    newest = _drop_paper(bridge, "new.jpg", b"new")

    assert not oldest.exists()
    assert not oldest.parent.exists()
    assert middle.is_file()
    assert newest.is_file()


def test_dropped_papers_lru_prunes_to_byte_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_FILES", 10)
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_BYTES", 6)
    bridge = HandwriteBridge(base_dir=tmp_path)

    oldest = _drop_paper(bridge, "old.jpg", b"1234")
    os.utime(oldest, ns=(1_000_000_000, 1_000_000_000))
    newest = _drop_paper(bridge, "new.jpg", b"5678")

    assert not oldest.exists()
    assert newest.is_file()
    assert newest.stat().st_size <= bridge_drops_mod.DROPPED_PAPERS_MAX_BYTES


def test_dropped_papers_redrop_refreshes_lru_timestamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_FILES", 2)
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_BYTES", 1024)
    bridge = HandwriteBridge(base_dir=tmp_path)

    refreshed = _drop_paper(bridge, "refresh.jpg", b"refresh")
    other = _drop_paper(bridge, "other.jpg", b"other")
    old_mtime_ns = 1_000_000_000
    os.utime(refreshed, ns=(old_mtime_ns, old_mtime_ns))
    os.utime(other, ns=(old_mtime_ns + 1_000_000_000, old_mtime_ns + 1_000_000_000))

    redropped = _drop_paper(bridge, "refresh.jpg", b"refresh")
    assert redropped == refreshed
    assert refreshed.stat().st_mtime_ns > old_mtime_ns + 1_000_000_000

    newest = _drop_paper(bridge, "newest.jpg", b"newest")
    assert not other.exists()
    assert refreshed.is_file()
    assert newest.is_file()


def test_dropped_papers_pruning_preserves_active_file_over_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_FILES", 0)
    monkeypatch.setattr(bridge_drops_mod, "DROPPED_PAPERS_MAX_BYTES", 1)
    bridge = HandwriteBridge(base_dir=tmp_path)

    active = _drop_paper(bridge, "active.jpg", b"larger-than-limits")

    assert active.is_file()


def test_receive_dropped_files_figure_and_pdf_list_kinds(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
    pdf_b64 = base64.b64encode(b"%PDF-1.4").decode("ascii")

    figure_res = bridge.receive_dropped_files(
        [{"name": "figure.png", "data_b64": png_b64}], kind="figure"
    )
    assert figure_res["ok"] is True
    assert figure_res["kind"] == "figure"
    figure_path = Path(figure_res["path"])
    assert figure_path.is_file()
    assert figure_path.read_bytes() == base64.b64decode(png_b64)

    pdf_list_res = bridge.receive_dropped_files(
        [{"name": "lista.pdf", "data_b64": pdf_b64}], kind="pdf_list"
    )
    assert pdf_list_res["ok"] is True
    assert pdf_list_res["kind"] == "pdf_list"
    pdf_list_path = Path(pdf_list_res["path"])
    assert pdf_list_path.is_file()
    assert pdf_list_path.read_bytes() == base64.b64decode(pdf_b64)
    assert bridge._drop_batches_by_kind["figure"]
    assert bridge._drop_batches_by_kind["pdf_list"]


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

    bridge._handle_native_drop_event(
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
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)

    required_new_keys = (
        "write.resizerAria",
        "write.resizerHint",
        "sheets.clearFiles",
        "sheets.clearFilesTitle",
        "dnd.overlayTitle",
        "dnd.overlayHintWrite",
        "dnd.overlayHintSheets",
        "dnd.overlayHintOther",
        "dnd.scansAdded",
        "dnd.layoutSelected",
        "dnd.paperSelected",
        "dnd.unsupportedFormat",
        "dnd.fileTooLarge",
        "dnd.tooManyFiles",
        "dnd.batchTooLarge",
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
    assert 'id="btn-clear-scan-files"' in html
    write_idx = html.index('id="view-write"')
    profiles_idx = html.index('id="view-profiles"')
    resizer_idx = html.index('id="split-resizer"')
    assert write_idx < resizer_idx < profiles_idx

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'addEventListener("lostpointercapture"' in app_js
    assert 'window.addEventListener("blur", () => finishSplitDrag())' in app_js
    assert "DND_MAX_FILES" in app_js
    assert "DND_MAX_BATCH_BYTES" in app_js
    assert app_js.count("DND_DEDUP_WINDOW_MS") >= 2
    assert "Promise.all" not in app_js

    dnd_js_path = ROOT_DIR / "ui" / "js" / "dnd.js"
    assert dnd_js_path.is_file()
    dnd_js = dnd_js_path.read_text(encoding="utf-8")
    assert "DND_DEDUP_WINDOW_MS" in dnd_js
    assert "Promise.all" not in dnd_js
    assert "Promise.race" not in dnd_js

    sheets_js = (ROOT_DIR / "ui" / "js" / "sheets.js").read_text(encoding="utf-8")
    assert "clearScanFiles" in sheets_js
    assert "handwrite_drop_" in sheets_js


def test_orphan_drop_temp_cleanup_and_sequential_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_temp = tmp_path / "fake_temp"
    fake_temp.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_temp))

    orphan_old = fake_temp / "handwrite_drop_old_orphan"
    orphan_old.mkdir()
    (orphan_old / "stale.png").write_bytes(b"stale")
    old_ts = time.time() - 7200.0
    os.utime(orphan_old, (old_ts, old_ts))

    other_dir = fake_temp / "unrelated_temp_dir"
    other_dir.mkdir()
    os.utime(other_dir, (old_ts, old_ts))

    active_bridge = HandwriteBridge(base_dir=tmp_path / "app1")
    r1 = active_bridge.receive_dropped_files(
        [
            {
                "name": "p1.png",
                "data_b64": base64.b64encode(b"\x89PNG\r\n\x1a\np1").decode("ascii"),
            }
        ],
        kind="scan",
        batch_id="seq_batch_1",
    )
    r2 = active_bridge.receive_dropped_files(
        [
            {
                "name": "p2.png",
                "data_b64": base64.b64encode(b"\x89PNG\r\n\x1a\np2").decode("ascii"),
            }
        ],
        kind="scan",
        batch_id="seq_batch_1",
    )
    assert r1["ok"] is True and r2["ok"] is True
    assert Path(r1["files"][0]).is_file()
    assert Path(r2["files"][0]).is_file()
    assert Path(r1["files"][0]).parent == Path(r2["files"][0]).parent

    assert active_bridge._drop_temp_dir is not None
    os.utime(active_bridge._drop_temp_dir, (old_ts, old_ts))

    # Nova instancia deve limpar orfao antigo, mantendo diretorio ativo e pastas de terceiros
    second_bridge = HandwriteBridge(base_dir=tmp_path / "app2")
    assert not orphan_old.exists()
    assert other_dir.is_dir()
    assert active_bridge._drop_temp_dir.is_dir()
    assert Path(r1["files"][0]).is_file()
    assert Path(r2["files"][0]).is_file()

    # Layout substitui lote anterior de layout, sem apagar scans ativos
    l1 = active_bridge.receive_dropped_files(
        [
            {
                "name": "layout1.json",
                "data_b64": base64.b64encode(b'{"cells": []}').decode("ascii"),
            }
        ],
        kind="layout",
    )
    l2 = active_bridge.receive_dropped_files(
        [
            {
                "name": "layout2.json",
                "data_b64": base64.b64encode(b'{"cells": []}').decode("ascii"),
            }
        ],
        kind="layout",
    )
    assert l1["ok"] is True and l2["ok"] is True
    assert not Path(l1["path"]).exists()
    assert Path(l2["path"]).is_file()
    assert Path(r1["files"][0]).is_file()

    active_bridge.clear_dropped_temp_files("scan")
    assert not Path(r1["files"][0]).exists()
    assert not Path(r2["files"][0]).exists()
    assert Path(l2["path"]).is_file()

    active_bridge._cleanup_dropped_temp_files()
    second_bridge._cleanup_dropped_temp_files()


def test_decode_dropped_base64_skips_regex_without_whitespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"hello-handwrite-v1.0.1"
    clean_b64 = base64.b64encode(payload).decode("ascii")

    class _FailRegex:
        def sub(self, *args, **kwargs):
            raise AssertionError("Nao deveria chamar regex.sub sem whitespace")

    monkeypatch.setattr(bridge_mod, "_WHITESPACE_RE", _FailRegex())
    assert _decode_dropped_base64(clean_b64) == payload

    monkeypatch.undo()
    spaced_b64 = f"{clean_b64[:8]}\n {clean_b64[8:]}"
    assert _decode_dropped_base64(spaced_b64) == payload
