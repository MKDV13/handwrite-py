"""Testes unitarios das correcoes do Lote 1 da auditoria do handwrite-py."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as app_main  # noqa: E402
from handwrite import bridge as bridge_mod  # noqa: E402
from handwrite import profiles as profiles_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.extractor import extrair_glifos, validar_layout  # noqa: E402
from handwrite.paper import _carregar_fundo_personalizado  # noqa: E402
from handwrite.profiles import (  # noqa: E402
    _resolve_package_root,
    create_profile,
    list_profiles,
    resolve_writable_base_dir,
    update_glyph_offset,
)
from handwrite.projects import save_project  # noqa: E402
from handwrite.renderer import _resolver_caminhos_saida  # noqa: E402
from handwrite.sheets import CANONICAL_SIZE_PX, FIDUCIALS_MM, PAGE_H_MM, PAGE_W_MM  # noqa: E402


def _criar_layout_minimo_duas_paginas(layout_path: Path) -> dict:
    """Gera layout.json valido com 2 paginas (1 celula por pagina)."""
    tl_x, tl_y = FIDUCIALS_MM["top_left"]
    tr_x, _ = FIDUCIALS_MM["top_right"]
    _, bl_y = FIDUCIALS_MM["bottom_left"]
    span_x = tr_x - tl_x
    span_y = bl_y - tl_y

    layout = {
        "version": 1,
        "tipo": "pt",
        "page_size_mm": [PAGE_W_MM, PAGE_H_MM],
        "canonical_size_px": CANONICAL_SIZE_PX,
        "fiducials_mm": FIDUCIALS_MM,
        "variations_per_char": 2,
        "num_pages": 2,
        "characters": "a",
        "cells": [
            {
                "page": 0,
                "char": "a",
                "unicode": "U+0061",
                "variation": 0,
                "x": round((22.0 - tl_x) / span_x, 6),
                "y": round((26.4 - tl_y) / span_y, 6),
                "w": round(16.0 / span_x, 6),
                "h": round(16.5 / span_y, 6),
                "baseline_ratio": 0.72,
                "baseline_rel": 0.72,
                "alinhamento": "base",
            },
            {
                "page": 1,
                "char": "a",
                "unicode": "U+0061",
                "variation": 1,
                "x": round((22.0 - tl_x) / span_x, 6),
                "y": round((26.4 - tl_y) / span_y, 6),
                "w": round(16.0 / span_x, 6),
                "h": round(16.5 / span_y, 6),
                "baseline_ratio": 0.72,
                "baseline_rel": 0.72,
                "alinhamento": "base",
            },
        ],
    }
    layout_path.write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
    return layout


def _render_pagina_layout_sintetica(layout: dict, page_idx: int, dest_png: Path) -> Path:
    """Cria PNG sintetico com fiduciais e um glifo desenhado na pagina indicada."""
    can_w, can_h = [int(v) for v in layout["canonical_size_px"]]
    page_w_mm, page_h_mm = layout["page_size_mm"]
    sx = can_w / float(page_w_mm)
    sy = can_h / float(page_h_mm)

    canvas = np.full((can_h, can_w, 3), (250, 250, 248), dtype=np.uint8)
    fid = layout["fiducials_mm"]
    half_x = int(round((fid["size_mm"] / 2.0) * sx))
    half_y = int(round((fid["size_mm"] / 2.0) * sy))
    for key in ("top_left", "top_right", "bottom_right", "bottom_left"):
        fx = int(round(fid[key][0] * sx))
        fy = int(round(fid[key][1] * sy))
        cv2.rectangle(canvas, (fx - half_x, fy - half_y), (fx + half_x, fy + half_y), (0, 0, 0), -1)

    tl_px_x = fid["top_left"][0] * sx
    tl_px_y = fid["top_left"][1] * sy
    span_x = (fid["top_right"][0] - fid["top_left"][0]) * sx
    span_y = (fid["bottom_left"][1] - fid["top_left"][1]) * sy

    for cell in layout["cells"]:
        if int(cell["page"]) != page_idx:
            continue
        x0 = tl_px_x + float(cell["x"]) * span_x
        y0 = tl_px_y + float(cell["y"]) * span_y
        cw = float(cell["w"]) * span_x
        ch_px = float(cell["h"]) * span_y
        cx = int(round(x0 + cw * 0.5))
        cy = int(round(y0 + ch_px * 0.55))
        cv2.ellipse(canvas, (cx, cy), (int(cw * 0.18), int(ch_px * 0.18)), 0, 0, 360, (20, 20, 25), 5)

    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    buf.tofile(str(dest_png))
    return dest_png


def _png_para_pdf(png_path: Path, pdf_path: Path, *, password: str | None = None) -> Path:
    doc = pymupdf.open()
    with Image.open(png_path) as im:
        w, h = im.size
    page = doc.new_page(width=w * 72.0 / 300.0, height=h * 72.0 / 300.0)
    page.insert_image(page.rect, filename=str(png_path))
    if password:
        doc.save(
            str(pdf_path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw=password,
            owner_pw=f"{password}_owner",
        )
    else:
        doc.save(str(pdf_path))
    doc.close()
    return pdf_path


def test_frozen_base_dir_user_data_e_modo_portatil(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "ProgramFiles" / "HandwritePy"
    exe_dir.mkdir(parents=True)
    fake_exe = exe_dir / "HandwritePy.exe"
    fake_exe.write_text("", encoding="utf-8")

    local_app_data = tmp_path / "LocalAppData"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))

    # Sem marcador portatil -> usa %LOCALAPPDATA%\HandwritePy
    resolved = resolve_writable_base_dir()
    assert resolved == (local_app_data / "HandwritePy").resolve()
    assert app_main._base_dir() == resolved

    # Com perfis/ existente e gravavel -> opera em modo portatil no diretorio do .exe
    (exe_dir / "perfis").mkdir()
    assert resolve_writable_base_dir() == exe_dir.resolve()

    # Se diretorio portatil nao for gravavel -> cai de volta para %LOCALAPPDATA%\HandwritePy
    monkeypatch.setattr(profiles_mod, "_is_dir_writable", lambda p: p != exe_dir.resolve())
    assert resolve_writable_base_dir() == (local_app_data / "HandwritePy").resolve()


def test_theme_e_seed_persistencia_preferencias(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    assert bridge.set_theme("dark")["ok"] is True
    assert bridge.set_seed("12345")["ok"] is True
    assert bridge.set_theme("invalido")["ok"] is False
    assert bridge.set_seed("nao_int")["ok"] is False

    bridge2 = HandwriteBridge(base_dir=tmp_path)
    init_state = bridge2.get_initial_state()
    assert init_state["ok"] is True
    assert init_state["theme"] == "dark"
    assert init_state["seed"] == 12345

    assert bridge2.set_seed(None)["ok"] is True
    assert bridge2.get_initial_state()["seed"] is None


def test_requirements_icone_windows_e_meipass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reqs = (ROOT_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert any(line.strip().lower() == "pywebview" for line in reqs)

    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "icon.png").write_bytes(b"png")

    monkeypatch.setattr(sys, "platform", "win32")
    assert app_main.resolve_app_icon(tmp_path) is None

    (assets_dir / "icon.ico").write_bytes(b"ico")
    ico = app_main.resolve_app_icon(tmp_path)
    assert ico is not None and ico.suffix.lower() == ".ico"

    meipass_dir = tmp_path / "_MEI_FAKE"
    meipass_dir.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)
    assert _resolve_package_root() == meipass_dir.resolve()


def test_resolve_desktop_dir_prioridade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    known_desk = tmp_path / "KnownDesktop"
    ps_desk = tmp_path / "Área de Trabalho"
    userprofile_dir = tmp_path / "UserHome"
    (userprofile_dir / "Desktop").mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(userprofile_dir))

    # 1. SHGetKnownFolderPath tem prioridade maxima
    monkeypatch.setattr(bridge_mod, "_windows_known_desktop_dir", lambda: known_desk)
    assert bridge._resolve_desktop_dir() == known_desk

    # 2. Sem KnownFolder, usa PowerShell UTF-8 antes de %USERPROFILE%\Desktop
    monkeypatch.setattr(bridge_mod, "_windows_known_desktop_dir", lambda: None)

    class _FakeProc:
        returncode = 0
        stdout = f"{ps_desk}\n"

    monkeypatch.setattr(bridge_mod.subprocess, "run", lambda *a, **kw: _FakeProc())
    assert bridge._resolve_desktop_dir() == ps_desk.resolve()

    # 3. Fallback final para %USERPROFILE%\Desktop quando ambos falham
    def _fail_run(*a, **kw):
        raise OSError("powershell unavailable")

    monkeypatch.setattr(bridge_mod.subprocess, "run", _fail_run)
    assert bridge._resolve_desktop_dir() == (userprofile_dir / "Desktop").resolve()


def test_extrator_validacao_schema_readonly_e_atomicidade(tmp_path: Path) -> None:
    # Schema invalido: JSON quebrado e campos faltando
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{invalido", encoding="utf-8")
    with pytest.raises(ValueError):
        validar_layout(bad_json)

    no_cells = tmp_path / "no_cells.json"
    no_cells.write_text(
        json.dumps(
            {
                "page_size_mm": [210, 297],
                "canonical_size_px": [2480, 3508],
                "fiducials_mm": FIDUCIALS_MM,
                "cells": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        validar_layout(no_cells)

    layout_path = tmp_path / "layout.json"
    layout = _criar_layout_minimo_duas_paginas(layout_path)
    pag0 = _render_pagina_layout_sintetica(layout, 0, tmp_path / "pag0.png")
    pag1 = _render_pagina_layout_sintetica(layout, 1, tmp_path / "pag1.png")

    # Rejeita lista vazia
    with pytest.raises(ValueError):
        extrair_glifos([], layout_path=layout_path, saida_dir=tmp_path / "out")

    # Bloqueia escrita em perfil readonly (Demo)
    with pytest.raises(PermissionError):
        extrair_glifos(
            [pag0],
            layout_path=layout_path,
            saida_dir=ROOT_DIR / "assets" / "demo_profile",
        )

    # Cria perfil com nome e extrai corretamente preservando "nome"
    perfil = create_profile(tmp_path, "Meu Caderno")
    perfil_dir = Path(perfil["caminho"])
    meta = extrair_glifos([pag0, pag1], layout_path=layout_path, saida_dir=perfil_dir)
    assert meta["nome"] == "Meu Caderno"
    assert len(meta["glifos"]["a"]) == 2
    meta_before = (perfil_dir / "metadados.json").read_text(encoding="utf-8")

    # Erro parcial na pagina 2 (imagem sem fiduciais) nao corrompe metadados.json nem deixa staging
    pag_quebrada = tmp_path / "sem_fiduciais.png"
    Image.new("RGB", (400, 400), (255, 255, 255)).save(pag_quebrada)
    with pytest.raises(ValueError):
        extrair_glifos([pag0, pag_quebrada], layout_path=layout_path, saida_dir=perfil_dir)

    assert (perfil_dir / "metadados.json").read_text(encoding="utf-8") == meta_before
    staging_sobras = [p for p in perfil_dir.parent.iterdir() if "_stage_" in p.name]
    assert staging_sobras == []

    # import_scan exige len(imagens) == num_pages
    bridge = HandwriteBridge(base_dir=tmp_path)
    res_div = bridge.import_scan([str(pag0)], str(layout_path), perfil["id"], acumular=False)
    assert res_div["ok"] is False
    assert "diverge" in res_div["error"].lower()


def test_import_scan_multipdf_misto_e_senha(tmp_path: Path) -> None:
    layout_path = tmp_path / "layout.json"
    layout = _criar_layout_minimo_duas_paginas(layout_path)
    pag0 = _render_pagina_layout_sintetica(layout, 0, tmp_path / "pag0.png")
    pag1 = _render_pagina_layout_sintetica(layout, 1, tmp_path / "pag1.png")

    pdf0 = _png_para_pdf(pag0, tmp_path / "pag0.pdf")
    pdf1 = _png_para_pdf(pag1, tmp_path / "pag1.pdf")
    pdf_locked = _png_para_pdf(pag0, tmp_path / "locked.pdf", password="123")

    perfil = create_profile(tmp_path, "MultiPDF")
    bridge = HandwriteBridge(base_dir=tmp_path)

    # Multiplos PDFs (1 pagina cada = 2 paginas)
    res_pdfs = bridge.import_scan(
        [str(pdf0), str(pdf1)],
        str(layout_path),
        perfil["id"],
        acumular=False,
    )
    assert res_pdfs["ok"] is True
    assert res_pdfs["total_variacoes"] == 2

    # Mistura PDF + imagem
    res_misto = bridge.import_scan(
        [str(pdf0), str(pag1)],
        str(layout_path),
        perfil["id"],
        acumular=False,
    )
    assert res_misto["ok"] is True
    assert res_misto["total_variacoes"] == 2

    # PDF protegido por senha
    res_locked = bridge.import_scan(
        [str(pdf_locked), str(pdf1)],
        str(layout_path),
        perfil["id"],
        acumular=False,
    )
    assert res_locked["ok"] is False
    assert "senha" in res_locked["error"].lower()


def test_list_profiles_resiliente_a_metadados_corrompido(tmp_path: Path) -> None:
    valido = create_profile(tmp_path, "Perfil Bom")
    corrompido = tmp_path / "perfis" / "quebrado"
    corrompido.mkdir(parents=True)
    (corrompido / "metadados.json").write_text("{corrompido!!!", encoding="utf-8")

    perfis = list_profiles(tmp_path, include_builtin_demo=False)
    assert [p["id"] for p in perfis] == [valido["id"]]

    bridge = HandwriteBridge(base_dir=tmp_path)
    init_state = bridge.get_initial_state()
    assert init_state["ok"] is True


def test_concorrencia_update_glyph_offset(tmp_path: Path) -> None:
    criado = create_profile(tmp_path, "Concorrente")
    pdir = Path(criado["caminho"])
    (pdir / "U+0061").mkdir(parents=True)
    Image.new("RGBA", (20, 20), (0, 0, 0, 255)).save(pdir / "U+0061" / "0.png")
    meta = json.loads((pdir / "metadados.json").read_text(encoding="utf-8"))
    meta["glifos"]["a"] = [
        {
            "variacao": 0,
            "unicode": "U+0061",
            "arquivo": "U+0061/0.png",
            "largura": 20,
            "altura": 20,
            "baseline_offset": 10.0,
            "alinhamento": "base",
        }
    ]
    (pdir / "metadados.json").write_text(json.dumps(meta), encoding="utf-8")

    def _worker(_: int) -> None:
        for _ in range(5):
            update_glyph_offset(pdir, "a", 0, 1.0)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(8)))

    final_meta = json.loads((pdir / "metadados.json").read_text(encoding="utf-8"))
    assert final_meta["glifos"]["a"][0]["baseline_offset"] == 50.0


def test_projeto_hwpy_salva_e_resolve_id_estavel_demo(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    bridge = HandwriteBridge(base_dir=ROOT_DIR)
    proj_path = tmp_path / "meu_teste.hwpy"

    res_save = bridge.save_project(
        {
            "segments": [["Teste", "#141414"]],
            "profile": str(demo_dir),
        },
        path=str(proj_path),
    )
    assert res_save["ok"] is True
    saved_json = json.loads(proj_path.read_text(encoding="utf-8"))
    assert saved_json["profile"] == "demo"

    loaded = bridge.load_project(str(proj_path))
    assert loaded["ok"] is True
    assert loaded["resolved_profile_id"] == "demo"
    assert Path(loaded["resolved_profile"]).resolve() == demo_dir.resolve()
    assert loaded["profile_missing"] is False

    # Compatibilidade com projetos antigos salvos com _MEI*/assets/demo_profile
    legacy_mei = tmp_path / "legacy_mei.hwpy"
    legacy_mei.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "segments": [["Oi", "#141414"]],
                "profile": r"C:\Users\Foo\AppData\Local\Temp\_MEI9999\assets\demo_profile",
            }
        ),
        encoding="utf-8",
    )
    loaded_legacy = bridge.load_project(str(legacy_mei))
    assert loaded_legacy["ok"] is True
    assert loaded_legacy["resolved_profile_id"] == "demo"
    assert loaded_legacy["profile_missing"] is False

    # Perfil ausente sinaliza profile_missing=True
    missing_proj = tmp_path / "missing.hwpy"
    missing_proj.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "segments": [["Oi", "#141414"]],
                "profile": "perfil_que_nao_existe",
            }
        ),
        encoding="utf-8",
    )
    loaded_missing = bridge.load_project(str(missing_proj))
    assert loaded_missing["ok"] is True
    assert loaded_missing["profile_missing"] is True
    assert loaded_missing["resolved_profile"] is None


def test_extensoes_com_ponto_no_nome(tmp_path: Path) -> None:
    proj = save_project(tmp_path / "Relatorio v1.2", {"segments": [["Oi", "#141414"]]})
    assert proj.name == "Relatorio v1.2.hwpy"
    assert proj.is_file()

    pdf_out, _ = _resolver_caminhos_saida(tmp_path / "Relatorio v1.2", 1)
    assert pdf_out.name == "Relatorio v1.2.pdf"

    bridge = HandwriteBridge(base_dir=ROOT_DIR)

    class _DummyWin:
        def create_file_dialog(self, mode: int, **kwargs):
            return str(tmp_path / "Relatorio v1.2")

    bridge.set_window(_DummyWin())
    assert bridge.save_project_dialog()["path"].endswith("Relatorio v1.2.hwpy")
    assert bridge.save_pdf_dialog()["path"].endswith("Relatorio v1.2.pdf")

    exp = bridge.export_pdf(
        {"profile": "demo", "texto": "Teste", "modo_escaneado": False},
        output_path=str(tmp_path / "Caderno v2.5"),
    )
    assert exp["ok"] is True
    assert Path(exp["pdf"]).name == "Caderno v2.5.pdf"
    assert Path(exp["pdf"]).is_file()


def test_exif_transpose_fundo_personalizado(tmp_path: Path) -> None:
    # Imagem 400x200 (metade esquerda preta, metade direita branca) com EXIF Orientation=6 (90 CW).
    # Apos exif_transpose, deve ficar 200x400 com metade SUPERIOR preta e metade INFERIOR branca.
    arr = np.full((200, 400, 3), 245, dtype=np.uint8)
    arr[:, :200, :] = 15
    img_path = tmp_path / "exif_rot.jpg"
    im = Image.fromarray(arr, mode="RGB")
    exif = im.getexif()
    exif[274] = 6
    im.save(img_path, format="JPEG", exif=exif.tobytes(), quality=95)

    fundo, _, _, _ = _carregar_fundo_personalizado(img_path, can_w=200, can_h=400)
    out_arr = np.asarray(fundo, dtype=np.uint8)
    top_mean = float(out_arr[:150, :, :].mean())
    bot_mean = float(out_arr[250:, :, :].mean())
    assert top_mean < 60.0
    assert bot_mean > 180.0


def test_contratos_js_lote1() -> None:
    editor_js = (ROOT_DIR / "ui" / "js" / "editor.js").read_text(encoding="utf-8")
    assert 'addEventListener("beforeinput"' in editor_js
    assert "getCaretColorAtSelection" in editor_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "syncProfileSelectors()" in app_js
    assert "api.set_theme" in app_js
    assert "api.set_seed" in app_js
    assert "toast.profileNotFound" in app_js

    inspector_js = (ROOT_DIR / "ui" / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "setRowDisabled" in inspector_js

    i18n_js = (ROOT_DIR / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert i18n_js.count('"toast.profileNotFound":') == 4
