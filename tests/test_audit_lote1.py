"""Testes unitarios das correcoes do Lote 1 da auditoria do handwrite-py."""

from __future__ import annotations

import base64
import inspect
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from pypdf import PdfReader, PdfWriter
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as app_main  # noqa: E402
from handwrite import bridge as bridge_mod  # noqa: E402
from handwrite import profiles as profiles_mod  # noqa: E402
from handwrite.bridge import (  # noqa: E402
    DROP_MAX_FILES,
    HandwriteBridge,
    _sanitize_dropped_filename,
)
from handwrite.extractor import extrair_glifos, validar_layout, validar_layout_dict  # noqa: E402
from handwrite.markup import open_validated_figure_bytes  # noqa: E402
from handwrite.paper import (  # noqa: E402
    DOCUMENT_MAX_PAGES,
    DOCUMENT_MAX_PIXELS,
    DOCUMENT_MAX_RASTER_DIM,
    _carregar_fundo_personalizado,
    _validar_documento_origem,
    rasterizar_pagina_documento,
)
from handwrite.profiles import (  # noqa: E402
    _ler_metadados,
    _resolve_package_root,
    atomic_write_json,
    create_profile,
    is_unc_path,
    list_profiles,
    reject_unc_path,
    resolve_writable_base_dir,
    salvar_glifo_digital,
    update_glyph_offset,
)
from handwrite.projects import (  # noqa: E402
    PDF_DOCUMENT_EMBED_MAX_BYTES,
    _normalizar_figuras,
    _normalizar_pdf_document,
    load_project,
    save_project,
)
from handwrite.renderer import (  # noqa: E402
    _carregar_glifos,
    _resolver_caminhos_saida,
    renderizar_paginas,
)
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
    with Image.open(png_path) as im:
        w, h = im.size
        page_size = (w * 72.0 / 300.0, h * 72.0 / 300.0)
        buf = io.BytesIO()
        pdf_canvas = canvas.Canvas(buf, pagesize=page_size, pageCompression=1)
        pdf_canvas.drawImage(
            ImageReader(im),
            0,
            0,
            width=page_size[0],
            height=page_size[1],
            preserveAspectRatio=False,
            mask="auto",
        )
        pdf_canvas.showPage()
        pdf_canvas.save()
    buf.seek(0)
    reader = PdfReader(buf)
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    if password:
        writer.encrypt(
            user_password=password,
            owner_password=f"{password}_owner",
            algorithm="RC4-128",
        )
    with pdf_path.open("wb") as stream:
        writer.write(stream)
    buf.close()
    return pdf_path


def _criar_pdf_em_branco(destino: Path, paginas: int, width: float, height: float) -> Path:
    writer = PdfWriter()
    for _ in range(paginas):
        writer.add_blank_page(width=width, height=height)
    with destino.open("wb") as stream:
        writer.write(stream)
    return destino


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
    assert any(line.strip().lower().startswith("pywebview>=") for line in reqs)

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
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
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

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    class _DummyWin:
        def create_file_dialog(self, mode: int, **kwargs):
            return str(tmp_path / "Relatorio v1.2")

    bridge._set_window(_DummyWin())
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

    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    assert all("toast.profileNotFound" in dictionary for dictionary in dicts.values())


# ------------------------------------------------------------------
# Auditoria pre-release v1.1.0 - Lote 1 (Seguranca Critica & Limites)
# ------------------------------------------------------------------
def test_crit01_atalho_desktop_sem_param_publico_e_env_ps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sig = inspect.signature(HandwriteBridge.criar_atalho_desktop)
    assert list(sig.parameters.keys()) == ["self"]

    curly_dir = tmp_path / "Dir\u2018Quote\u2019Test"
    curly_dir.mkdir()
    bridge = HandwriteBridge(base_dir=tmp_path)
    captured: dict = {}

    class _FakeProc:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = kwargs.get("env", {})
        (curly_dir / "HandwritePy.lnk").write_bytes(b"lnk")
        return _FakeProc()

    monkeypatch.setattr(bridge_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(bridge_mod.subprocess, "run", _fake_run)
    res = bridge._criar_atalho_desktop(desktop_dir=curly_dir)
    assert res["ok"] is True

    script = captured["cmd"][-1]
    assert "$env:HW_LNK_PATH" in script
    assert "$env:HW_TARGET_PATH" in script
    assert "$env:HW_WORKING_DIR" in script
    assert "$env:HW_ICON_LOCATION" in script
    assert "$env:HW_ARGUMENTS" in script
    assert str(curly_dir) not in script
    assert "\u2018" not in script and "\u2019" not in script
    assert captured["env"]["HW_LNK_PATH"] == str((curly_dir / "HandwritePy.lnk").resolve())


def test_crit02_unc_contencao_perfil_hwpy_extractor_e_renderer(tmp_path: Path) -> None:
    # Helper UNC
    for unc in (
        r"\\evil-host\share\file.pdf",
        "//evil-host/share/file.pdf",
        r"\\?\UNC\evil-host\share\file.pdf",
    ):
        assert is_unc_path(unc) is True
        with pytest.raises(ValueError):
            reject_unc_path(unc)
        with pytest.raises(ValueError):
            _validar_documento_origem(unc)
        with pytest.raises(ValueError):
            _carregar_fundo_personalizado(unc, 200, 200)
        with pytest.raises(ValueError):
            load_project(unc)
        with pytest.raises(ValueError):
            save_project(unc, {"segments": [["a", "#141414"]]})
        with pytest.raises(ValueError):
            _normalizar_pdf_document({"name": "a.pdf", "path": unc})

    assert is_unc_path(str(tmp_path / "local.pdf")) is False

    # _match_available_profile nao chama Path.exists em caminhos arbitrarios
    bridge = HandwriteBridge(base_dir=tmp_path)
    evil_profile = tmp_path / "fora"
    evil_profile.mkdir()
    (evil_profile / "metadados.json").write_text('{"version":1,"glifos":{}}', encoding="utf-8")

    with patch.object(Path, "exists", side_effect=AssertionError("Nao deveria chamar exists()")):
        assert bridge._match_available_profile(r"\\attacker\share\x") is None
        assert bridge._match_available_profile(str(evil_profile)) is None

    # _resolve_profile_dir bloqueia pasta fora de perfis/, glifos/ e demo_profile
    with pytest.raises(ValueError):
        bridge._resolve_profile_dir(str(evil_profile))
    with pytest.raises(ValueError):
        bridge._resolve_profile_dir("../fora")
    with pytest.raises(ValueError):
        bridge._resolve_profile_dir(r"\\attacker\share\perfil")

    # _hydrate_pdf_document_from_project prioriza data_b64, ignora UNC e nao re-embute path externo
    embedded_pdf = _criar_pdf_em_branco(tmp_path / "embedded.pdf", 1, 200, 200)
    pdf_emb_bytes = embedded_pdf.read_bytes()
    ext_pdf = _criar_pdf_em_branco(tmp_path / "externo_local.pdf", 1, 300, 300)

    state_both = {
        "mode": "pdf_regions",
        "pdf_document": {
            "name": "embutido.pdf",
            "path": str(ext_pdf),
            "is_pdf": True,
            "page_count": 1,
            "data_b64": base64.b64encode(pdf_emb_bytes).decode("ascii"),
        },
    }
    info_both = bridge._hydrate_pdf_document_from_project(state_both)
    assert info_both is not None and info_both["missing"] is False
    assert info_both["document"]["name"] == "embutido.pdf"
    assert Path(info_both["document"]["path"]).resolve() != ext_pdf.resolve()
    bridge._cleanup_dropped_temp_files()

    # Path UNC no .hwpy retorna missing sem tocar disco
    info_unc = bridge._hydrate_pdf_document_from_project(
        {
            "mode": "pdf_regions",
            "pdf_document": {
                "name": "unc.pdf",
                "path": r"\\evil\share\unc.pdf",
                "is_pdf": True,
                "page_count": 1,
            },
        }
    )
    assert info_unc is not None and info_unc["missing"] is True
    assert info_unc["document"]["path"] is None

    # Path externo sem data_b64 carrega mas NAO e re-embutido silenciosamente ao salvar
    info_ext = bridge._hydrate_pdf_document_from_project(
        {
            "mode": "pdf_regions",
            "pdf_document": {
                "name": ext_pdf.name,
                "path": str(ext_pdf),
                "is_pdf": True,
                "page_count": 1,
            },
        }
    )
    assert info_ext is not None and info_ext["missing"] is False
    resave_path = tmp_path / "resaved.hwpy"
    res_save = bridge.save_project(
        {"mode": "pdf_regions", "regions": [], "pdf_document": {"name": ext_pdf.name, "path": str(ext_pdf)}},
        path=str(resave_path),
    )
    assert res_save["ok"] is True
    resaved_data = json.loads(resave_path.read_text(encoding="utf-8"))
    assert "data_b64" not in (resaved_data.get("pdf_document") or {})

    # extractor.validar_layout_dict exige regex ^U\+[0-9A-Fa-f]{4,6}$
    base_layout = {
        "page_size_mm": [210, 297],
        "canonical_size_px": [2480, 3508],
        "fiducials_mm": FIDUCIALS_MM,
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
    assert validar_layout_dict(base_layout) is base_layout
    base_layout["cells"][0]["unicode"] = "U+1F600"
    assert validar_layout_dict(base_layout) is base_layout
    for bad_uni in ("D:evil", ".", "..", "U+12", "U+1234567", "../a", "0061"):
        base_layout["cells"][0]["unicode"] = bad_uni
        with pytest.raises(ValueError):
            validar_layout_dict(base_layout)

    # renderer._carregar_glifos bloqueia traversal
    outside_png = tmp_path / "outside.png"
    Image.new("RGBA", (10, 10), (0, 0, 0, 255)).save(outside_png)
    gdir = tmp_path / "g_trav"
    gdir.mkdir()
    (gdir / "metadados.json").write_text(
        json.dumps({"glifos": {"a": [{"arquivo": "../outside.png"}]}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        _carregar_glifos(gdir)

    (gdir / "metadados.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="metadados.json invalido"):
        _carregar_glifos(gdir)


def test_alt01_open_in_os_e_metodos_internos_renomeados(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for old_name in (
        "set_window",
        "set_native_drop_enabled",
        "handle_native_drop_event",
        "cleanup_dropped_temp_files",
    ):
        assert not hasattr(HandwriteBridge, old_name)

    base = tmp_path / "app"
    base.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    bridge = HandwriteBridge(base_dir=base)

    # Bloqueia UNC, extensoes executaveis e diretorios fora da base
    exe_file = base / "bad.exe"
    exe_file.write_bytes(b"MZ")
    bat_file = base / "bad.bat"
    bat_file.write_text("echo hi", encoding="utf-8")
    ps1_file = base / "bad.ps1"
    ps1_file.write_text("Write-Host hi", encoding="utf-8")
    safe_pdf = base / "ok.pdf"
    safe_pdf.write_bytes(b"%PDF-1.4")

    opened: list[str] = []
    monkeypatch.setattr(bridge_mod.os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(bridge_mod.webbrowser, "open", lambda u: opened.append(u))

    assert bridge.open_in_os(r"\\evil\share\a.pdf")["ok"] is False
    assert bridge.open_in_os(str(exe_file))["ok"] is False
    assert bridge.open_in_os(str(bat_file))["ok"] is False
    assert bridge.open_in_os(str(ps1_file))["ok"] is False
    assert bridge.open_in_os(str(other))["ok"] is False
    assert opened == []

    assert bridge.open_in_os(str(base))["ok"] is True
    assert bridge.open_in_os(str(safe_pdf))["ok"] is True
    assert len(opened) == 2

    # Pasta de saida gerada na sessao passa a ser permitida
    bridge._session_output_dirs.add(other.resolve())
    assert bridge.open_in_os(str(other))["ok"] is True


def test_alt02_limites_raster_pdf_e_fundo_png_alfa(tmp_path: Path) -> None:
    # PDF gigante respeita teto sem piso fixo de 36 DPI
    giant_pdf = tmp_path / "giant.pdf"
    _criar_pdf_em_branco(giant_pdf, 1, 20000, 20000)

    img, _, _ = rasterizar_pagina_documento(giant_pdf, page_index=0, dpi=300)
    try:
        assert max(img.size) <= DOCUMENT_MAX_RASTER_DIM
        assert img.width * img.height <= DOCUMENT_MAX_PIXELS
    finally:
        img.close()

    # PDF com mais paginas que DOCUMENT_MAX_PAGES e rejeitado
    many_pdf = tmp_path / "many.pdf"
    _criar_pdf_em_branco(many_pdf, DOCUMENT_MAX_PAGES + 1, 100, 100)
    with pytest.raises(ValueError):
        rasterizar_pagina_documento(many_pdf, page_index=0, dpi=72)

    # PNG transparente em _carregar_fundo_personalizado e achatado sobre branco
    alpha_png = tmp_path / "alpha.png"
    Image.new("RGBA", (200, 200), (0, 0, 0, 0)).save(alpha_png)
    fundo, _, _, _ = _carregar_fundo_personalizado(alpha_png, 200, 200)
    try:
        arr = np.asarray(fundo, dtype=np.uint8)
        assert float(arr.mean()) == 255.0
    finally:
        fundo.close()

    # PDF com senha rejeitado em _carregar_fundo_personalizado
    locked = _png_para_pdf(alpha_png, tmp_path / "locked_bg.pdf", password="secret")
    with pytest.raises(ValueError, match="senha"):
        _carregar_fundo_personalizado(locked, 200, 200)


def test_alt03_bombas_memoria_e_limites_io(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # salvar_glifo_digital valida dimensoes de entrada/saida e DecompressionBombError
    perfil = create_profile(tmp_path, "Pad Limits")
    pdir = Path(perfil["caminho"])

    big_png_buf = io.BytesIO()
    Image.new("RGBA", (4100, 10), (0, 0, 0, 255)).save(big_png_buf, format="PNG")
    with pytest.raises(ValueError):
        salvar_glifo_digital(pdir, "a", big_png_buf.getvalue())

    # Saida redimensionada > 2048px
    tall_ink = io.BytesIO()
    im_small = Image.new("RGBA", (4000, 10), (0, 0, 0, 255))
    im_small.save(tall_ink, format="PNG")
    with pytest.raises(ValueError):
        salvar_glifo_digital(pdir, "a", tall_ink.getvalue())

    def _bomb(*args, **kwargs):
        raise Image.DecompressionBombError("bomb")

    with patch("handwrite.profiles.Image.open", side_effect=_bomb):
        with pytest.raises(ValueError):
            salvar_glifo_digital(pdir, "a", b"fakepng")

    # markup.open_validated_figure_bytes valida DOCUMENT_MAX_PIXELS
    small_buf = io.BytesIO()
    Image.new("RGB", (10, 10), (255, 255, 255)).save(small_buf, format="PNG")
    with patch("handwrite.markup.DOCUMENT_MAX_PIXELS", 50):
        with pytest.raises(ValueError, match="pixels"):
            open_validated_figure_bytes(small_buf.getvalue())

    # projects.load_project aplica limite de tamanho, UnicodeDecodeError e RecursionError
    proj_file = tmp_path / "p.hwpy"
    proj_file.write_bytes(b"\xff\xfe\x00\x00")
    with pytest.raises(ValueError):
        load_project(proj_file)

    proj_file.write_text('{"schema_version":"1.0"}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_project(proj_file, max_bytes=5)

    with patch("handwrite.projects.json.loads", side_effect=RecursionError("deep")):
        with pytest.raises(ValueError):
            load_project(proj_file)

    proj_file.write_text(
        json.dumps({"schema_version": "1.0", "cor_padrao": "not-a-color"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cor_padrao"):
        load_project(proj_file)

    proj_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "cor_padrao": "#abc",
                "segments": [["Oi", "not-a-color"]],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="segmento"):
        load_project(proj_file)

    proj_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "cor_padrao": "#abc",
                "segments": [["Oi", "#123"]],
            }
        ),
        encoding="utf-8",
    )
    normalized_project = load_project(proj_file)
    assert normalized_project["cor_padrao"] == "#AABBCC"
    assert normalized_project["segments"] == [["Oi", "#112233"]]

    # _normalizar_pdf_document checa len antes de re.sub
    with patch("handwrite.projects.re.sub", side_effect=AssertionError("Nao deveria chamar re.sub")):
        with pytest.raises(ValueError):
            _normalizar_pdf_document(
                {
                    "name": "huge.pdf",
                    "data_b64": "A" * (PDF_DOCUMENT_EMBED_MAX_BYTES * 2),
                }
            )

    # _normalizar_figuras aplica teto agregado
    tiny_png_b64 = base64.b64encode(small_buf.getvalue()).decode("ascii")
    with patch("handwrite.projects.MAX_PROJECT_FIGURES_TOTAL_BYTES", 10):
        with pytest.raises(ValueError, match="total"):
            _normalizar_figuras([{"id": "f1", "name": "f1.png", "data_b64": tiny_png_b64}])

    # import_scan e validate_dropped_paths aplicam limites
    bridge = HandwriteBridge(base_dir=tmp_path)
    png_file = tmp_path / "scan.png"
    png_file.write_bytes(small_buf.getvalue())
    bad_ext = tmp_path / "bad.txt"
    bad_ext.write_text("hi", encoding="utf-8")
    assert bridge.import_scan([str(png_file)] * (DROP_MAX_FILES + 1), profile=perfil["id"])["ok"] is False
    assert bridge.import_scan([str(bad_ext)], profile=perfil["id"])["ok"] is False

    empty_layout = tmp_path / "empty_layout.json"
    empty_layout.write_bytes(b"")
    val_empty = bridge.validate_dropped_paths([str(empty_layout)], kind="layout")
    assert val_empty["ok"] is False
    assert "empty_layout.json" in val_empty["rejected"]

    assert bridge.import_scan([str(png_file)], layout_path=str(empty_layout), profile=perfil["id"])["ok"] is False


def test_med02_med04_e_bai04(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # MED-02: clear_dropped_temp_files retorna _err sem stacktrace
    bridge = HandwriteBridge(base_dir=tmp_path)
    res_clear = bridge.clear_dropped_temp_files("invalid_kind")
    assert res_clear["ok"] is False
    assert res_clear["cleaned"] is False
    assert res_clear["kind"] == "invalid_kind"
    assert res_clear["error"]

    # MED-04: allow_nan=False e rejeicao de bool/NaN/Inf
    with pytest.raises(ValueError):
        atomic_write_json(tmp_path / "nan.json", {"x": float("nan")})
    with pytest.raises(ValueError):
        save_project(tmp_path / "nan.hwpy", {"escala": float("nan")})
    with pytest.raises(ValueError):
        save_project(tmp_path / "bool.hwpy", {"seed": True})
    with pytest.raises(ValueError):
        _normalizar_pdf_document({"name": "..", "is_pdf": True})
    with pytest.raises(ValueError):
        _normalizar_pdf_document({"name": "ok.pdf", "page_count": float("inf")})
    with pytest.raises(ValueError):
        _normalizar_pdf_document({"name": "ok.pdf", "page_count": True})

    small_buf = io.BytesIO()
    Image.new("RGB", (10, 10), (255, 255, 255)).save(small_buf, format="PNG")
    tiny_b64 = base64.b64encode(small_buf.getvalue()).decode("ascii")
    with pytest.raises(ValueError):
        _normalizar_figuras([{"id": "f1", "name": ".", "data_b64": tiny_b64}])

    perfil = create_profile(tmp_path, "NumCheck")
    pdir = Path(perfil["caminho"])
    with pytest.raises(ValueError):
        update_glyph_offset(pdir, "a", 0, float("nan"))
    with pytest.raises(ValueError):
        update_glyph_offset(pdir, "a", 0, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        renderizar_paginas("oi", glifos_dir=pdir, escala=float("inf"))
    with pytest.raises(ValueError):
        renderizar_paginas("oi", glifos_dir=pdir, espacamento=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        renderizar_paginas("oi", glifos_dir=pdir, max_paginas=9999)

    assert bridge.render_preview({"profile": perfil["id"], "texto": "a", "max_paginas": 9999})["ok"] is False
    assert bridge.render_preview({"profile": perfil["id"], "texto": "a", "escala": True})["ok"] is False

    # BAI-04: nomes reservados, trailing dot/space, truncamento <= 255
    for reserved in ("CON", "nul.png", "COM1.pdf", "LPT9.hwpy"):
        with pytest.raises(ValueError):
            _sanitize_dropped_filename(reserved)
    assert _sanitize_dropped_filename("arquivo.png . ") == "arquivo.png"
    long_name = _sanitize_dropped_filename("a" * 300 + ".png")
    assert len(long_name) <= 255 and long_name.endswith(".png")

    # BAI-04: UnicodeDecodeError tratado
    bad_meta_dir = tmp_path / "bad_utf8"
    bad_meta_dir.mkdir()
    (bad_meta_dir / "metadados.json").write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError):
        _ler_metadados(bad_meta_dir)

    prefs_path = bridge._prefs_path()
    prefs_path.parent.mkdir(parents=True, exist_ok=True)
    prefs_path.write_bytes(b"\xff\xfe")
    assert bridge._load_ui_preferences() == {}

    # BAI-04: fallback POSIX nao usa /tmp/HandwritePy previsivel
    fake_exe = tmp_path / "ro_bin" / "HandwritePy"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")
    fake_tmp = tmp_path / "posix_tmp"
    fake_tmp.mkdir()
    real_os = profiles_mod.os

    class _FakePosixOs:
        name = "posix"

        @staticmethod
        def getuid() -> int:
            return 12345

        @staticmethod
        def lstat(p):
            return type("S", (), {"st_uid": 12345})()

        def __getattr__(self, item: str):
            return getattr(real_os, item)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(profiles_mod, "os", _FakePosixOs())
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "unwritable_xdg"))
    monkeypatch.setattr(profiles_mod.tempfile, "gettempdir", lambda: str(fake_tmp))
    monkeypatch.setattr(
        profiles_mod,
        "_is_dir_writable",
        lambda p: Path(p).resolve().parent == fake_tmp.resolve(),
    )
    resolved_posix = resolve_writable_base_dir()
    assert resolved_posix != (fake_tmp / "HandwritePy").resolve()
    assert resolved_posix.name.startswith("HandwritePy-")
