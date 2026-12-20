"""Testes unitarios e de integracao da camada de backend (perfis, projetos, Demo e bridge)."""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.profiles import (  # noqa: E402
    create_profile,
    delete_glyph_variation,
    list_glyphs,
    list_profiles,
    update_glyph_offset,
)
from handwrite.projects import (  # noqa: E402
    PROJECT_SCHEMA_VERSION,
    limpar_texto_ia,
    load_project,
    save_project,
)
from handwrite.renderer import renderizar_paginas  # noqa: E402
from handwrite.sheets import (  # noqa: E402
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
)


def _criar_glifo_png(destino: Path, w: int = 60, h: int = 80) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[12 : h - 12, 12 : w - 12, 3] = 240
    Image.fromarray(arr, mode="RGBA").save(destino, format="PNG")


def test_profiles_criacao_cobertura_offset_e_exclusao(tmp_path: Path) -> None:
    # Pasta legada glifos/ deve aparecer como "Minha Caligrafia"
    legado_dir = tmp_path / "glifos"
    legado_dir.mkdir(parents=True, exist_ok=True)
    _criar_glifo_png(legado_dir / "U+0061" / "0.png")
    (legado_dir / "metadados.json").write_text(
        json.dumps(
            {
                "version": 1,
                "canonical_size_px": [2480, 3508],
                "cell_height_px": 195.0,
                "glifos": {
                    "a": [
                        {
                            "variacao": 0,
                            "unicode": "U+0061",
                            "arquivo": "U+0061/0.png",
                            "largura": 60,
                            "altura": 80,
                            "baseline_offset": 62.0,
                            "alinhamento": "base",
                        }
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    criado = create_profile(tmp_path, "Caderno Técnico!")
    perfil_dir = Path(criado["caminho"])
    assert perfil_dir.parent == (tmp_path / "perfis").resolve()
    assert (perfil_dir / "metadados.json").is_file()
    assert criado["readonly"] is False
    assert criado["caracteres_unicos"] == 0
    assert criado["total_variacoes"] == 0

    with pytest.raises(ValueError):
        create_profile(tmp_path, "Caderno Técnico!")

    perfis = list_profiles(tmp_path, include_builtin_demo=False)
    nomes = [p["nome"] for p in perfis]
    assert nomes == ["Minha Caligrafia", "Caderno Técnico!"]
    assert perfis[0]["caracteres_unicos"] == 1
    assert perfis[0]["total_variacoes"] == 1

    # Adiciona 2 variacoes de 'a' e 1 de '∫' ao perfil criado
    _criar_glifo_png(perfil_dir / "U+0061" / "0.png")
    _criar_glifo_png(perfil_dir / "U+0061" / "1.png")
    _criar_glifo_png(perfil_dir / "U+222B" / "0.png")
    meta = json.loads((perfil_dir / "metadados.json").read_text(encoding="utf-8"))
    meta["glifos"] = {
        "a": [
            {
                "variacao": 0,
                "unicode": "U+0061",
                "arquivo": "U+0061/0.png",
                "largura": 60,
                "altura": 80,
                "baseline_offset": 64.0,
                "alinhamento": "base",
            },
            {
                "variacao": 1,
                "unicode": "U+0061",
                "arquivo": "U+0061/1.png",
                "largura": 60,
                "altura": 80,
                "baseline_offset": 65.0,
                "alinhamento": "base",
            },
        ],
        "∫": [
            {
                "variacao": 0,
                "unicode": "U+222B",
                "arquivo": "U+222B/0.png",
                "largura": 60,
                "altura": 80,
                "baseline_offset": 40.0,
                "alinhamento": "centro",
            }
        ],
    }
    (perfil_dir / "metadados.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    inspecao = list_glyphs(perfil_dir)
    assert inspecao["caracteres_unicos"] == 2
    assert inspecao["total_variacoes"] == 3
    assert inspecao["cobertura"]["texto"]["presentes"] == 1
    assert inspecao["cobertura"]["texto"]["total"] == len(dict.fromkeys(CARACTERES_PTBR))
    assert inspecao["cobertura"]["matematica"]["presentes"] == 1
    assert inspecao["cobertura"]["matematica"]["total"] == len(
        dict.fromkeys(CARACTERES_MATEMATICA)
    )
    assert "b" in inspecao["ausentes"]["texto"]
    assert "∂" in inspecao["ausentes"]["matematica"]

    glifo_a = next(g for g in inspecao["glifos"] if g["char"] == "a")
    assert len(glifo_a["variacoes"]) == 2
    assert glifo_a["variacoes"][0]["index"] == 0
    assert glifo_a["variacoes"][0]["preview_data_url"].startswith(
        "data:image/png;base64,"
    )

    # Atualiza baseline_offset e verifica persistencia em metadados.json
    atualizado = update_glyph_offset(perfil_dir, "a", 1, -3.5)
    assert atualizado["baseline_offset"] == 61.5
    meta_pos_offset = json.loads((perfil_dir / "metadados.json").read_text(encoding="utf-8"))
    assert meta_pos_offset["glifos"]["a"][1]["baseline_offset"] == 61.5

    # Remove uma variacao de 'a' e depois a ultima de '∫'
    del_a = delete_glyph_variation(perfil_dir, "a", 0)
    assert not (perfil_dir / "U+0061" / "0.png").exists()
    assert (perfil_dir / "U+0061" / "1.png").is_file()
    assert del_a["remaining_count"] == 1
    assert del_a["char_removed"] is False

    del_int = delete_glyph_variation(perfil_dir, "∫", 0)
    assert not (perfil_dir / "U+222B" / "0.png").exists()
    assert del_int["remaining_count"] == 0
    assert del_int["char_removed"] is True

    meta_final = json.loads((perfil_dir / "metadados.json").read_text(encoding="utf-8"))
    assert len(meta_final["glifos"]["a"]) == 1
    assert "∫" not in meta_final["glifos"]


def test_projects_roundtrip_e_limpar_texto_ia(tmp_path: Path) -> None:
    estado = {
        "segments": [
            ["\tDerivada: ", "#141414"],
            [r"$\frac{\partial f}{\partial x}$", "#1D4ED8"],
        ],
        "cor_padrao": "#141414",
        "profile": "Demo",
        "papel_preset": "Pauta Universitária (7 mm)",
        "pauta": True,
        "pauta_mm": 7.0,
        "fundo_personalizado": None,
        "escala": 0.68,
        "espacamento": 0.85,
        "latex": True,
        "ritmo_humano": True,
        "modo_escaneado": True,
        "centralizar_equacoes": True,
        "seed": 42,
    }

    alvo = save_project(tmp_path / "meu_caderno", estado)
    assert alvo.suffix == ".hwpy"
    assert alvo.is_file()

    carregado = load_project(alvo)
    assert carregado["schema_version"] == PROJECT_SCHEMA_VERSION
    for chave, valor in estado.items():
        assert carregado[chave] == valor

    # limpar_texto_ia preservando \t e LaTeX
    bruto = (
        "### **Resumo**\n"
        "\tVetor $\\vec{F} = \\nabla \\phi$ em $\\mathbb{R}^3$ – “ok”"
    )
    limpo_latex = limpar_texto_ia(bruto, preservar_latex=True)
    assert limpo_latex == (
        "Resumo\n"
        "\tVetor $\\vec{F} = \\nabla \\phi$ em $\\mathbb{R}^3$ - \"ok\""
    )


def test_demo_profile_e_bridge_render_preview(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    assert (demo_dir / "metadados.json").is_file()

    perfis = list_profiles(ROOT_DIR)
    demo_entries = [p for p in perfis if p["id"] == "demo"]
    assert len(demo_entries) == 1
    assert demo_entries[0]["readonly"] is True
    assert demo_entries[0]["caracteres_unicos"] >= 160

    inspecao = list_glyphs(demo_dir)
    assert inspecao["cobertura"]["texto"]["presentes"] == inspecao["cobertura"]["texto"]["total"]
    assert (
        inspecao["cobertura"]["matematica"]["presentes"]
        == inspecao["cobertura"]["matematica"]["total"]
    )

    bridge = HandwriteBridge(base_dir=ROOT_DIR)
    init_state = bridge.get_initial_state()
    assert init_state["ok"] is True
    assert init_state["language"] == "pt-BR"
    assert json.dumps(init_state)

    payload = {
        "profile": str(demo_dir),
        "segments": [
            ["Cálculo vetorial em ", "#141414"],
            [r"$\mathbb{R}^3$: ", "#1D4ED8"],
            [
                r"$$ \iint_S \vec{F} \cdot \vec{n}\,dS = \sqrt{a + b} + \nabla \cdot \partial $$",
                "#1D4ED8",
            ],
        ],
        "cor_padrao": "#141414",
        "papel_preset": "Pauta Universitária (7 mm)",
        "escala": 0.68,
        "espacamento": 0.85,
        "latex": True,
        "ritmo_humano": True,
        "modo_escaneado": False,
        "centralizar_equacoes": True,
        "seed": 123,
    }

    preview = bridge.render_preview(payload)
    assert preview["ok"] is True
    assert preview["error"] is None
    assert preview["num_pages"] >= 1
    assert preview["ausentes"] == []
    assert isinstance(preview["elapsed_ms"], float)
    assert json.dumps(preview)

    data_url = preview["pages"][0]
    assert data_url.startswith("data:image/jpeg;base64,")
    raw_jpg = base64.b64decode(data_url.split(",", 1)[1])
    with Image.open(io.BytesIO(raw_jpg)) as im:
        assert im.format == "JPEG"
        assert im.width <= 1100

    pdf_out = tmp_path / "demo_export.pdf"
    exported = bridge.export_pdf(payload, output_path=str(pdf_out))
    assert exported["ok"] is True
    assert exported["error"] is None
    assert pdf_out.is_file()
    assert pdf_out.read_bytes().startswith(b"%PDF")
    assert json.dumps(exported)

    # Erro tambem deve retornar JSON serializavel com ok=False
    err_res = bridge.render_preview({"profile": "perfil_inexistente_xyz", "texto": "oi"})
    assert err_res["ok"] is False
    assert isinstance(err_res["error"], str) and err_res["error"]
    assert json.dumps(err_res)


def test_bridge_dialogos_nativos_e_estrutura_ui(tmp_path: Path) -> None:
    import main as app_main

    # Sem janela ativa, todos os dialogos devem falhar de forma segura sem lancar excecao
    bridge = HandwriteBridge(base_dir=tmp_path)
    for res in (
        bridge.pick_paper_file(),
        bridge.pick_scan_files(),
        bridge.pick_folder(),
        bridge.pick_project_file(),
        bridge.pick_layout_file(),
        bridge.save_project_dialog(),
        bridge.save_pdf_dialog(),
    ):
        assert res["ok"] is True
        assert res["cancelled"] is True
        assert json.dumps(res)

    # Com janela mockada, deve repassar o resultado de create_file_dialog
    class _DummyWindow:
        def __init__(self) -> None:
            self.calls: list[tuple[int, dict]] = []

        def create_file_dialog(self, mode: int, **kwargs):
            self.calls.append((mode, kwargs))
            if kwargs.get("allow_multiple"):
                return (str(tmp_path / "pag1.png"), str(tmp_path / "pag2.png"))
            if "save_filename" in kwargs:
                return str(tmp_path / kwargs["save_filename"].replace(".pdf", "").replace(".hwpy", ""))
            return (str(tmp_path / "selecionado.dat"),)

    dummy_win = _DummyWindow()
    bridge._set_window(dummy_win)

    assert bridge.pick_paper_file()["path"] == str(tmp_path / "selecionado.dat")
    scan_res = bridge.pick_scan_files(allow_multiple=True)
    assert scan_res["cancelled"] is False
    assert len(scan_res["files"]) == 2
    assert bridge.pick_folder(str(tmp_path))["path"] == str(tmp_path / "selecionado.dat")
    assert bridge.pick_project_file()["path"] == str(tmp_path / "selecionado.dat")
    assert bridge.pick_layout_file()["path"] == str(tmp_path / "selecionado.dat")
    assert bridge.save_project_dialog("caderno")["path"].endswith(".hwpy")
    assert bridge.save_pdf_dialog("saida")["path"].endswith(".pdf")

    # Estrutura da UI e entrypoint
    index_path = app_main.resolve_ui_index()
    assert index_path.is_file()
    html_text = index_path.read_text(encoding="utf-8")
    assert 'type="file"' not in html_text.lower()

    for rel in (
        "ui/index.html",
        "ui/styles/tokens.css",
        "ui/styles/app.css",
        "ui/js/i18n.js",
        "ui/js/editor.js",
        "ui/js/preview.js",
        "ui/js/inspector.js",
        "ui/js/sheets.js",
        "ui/js/app.js",
    ):
        assert (ROOT_DIR / rel).is_file()


def test_limpar_texto_ia_idiomas_es_ru(tmp_path: Path) -> None:
    bruto_es = (
        "### **Pregunta** — «¿Cómo está el niño?»\n"
        "* ¡Pingüino y árbol! ÁÉÍÓÚÜÑ\n"
        "Fórmula: $\\vec{F} = \\frac{a}{b}$ — “listo”"
    )
    limpo_es_sem_latex = limpar_texto_ia(bruto_es, preservar_latex=False, idioma="es")
    assert limpo_es_sem_latex == (
        'Pregunta - "¿Cómo está el niño?"\n'
        "- ¡Pingüino y árbol! ÁÉÍÓÚÜÑ\n"
        'Fórmula: F = a/b - "listo"'
    )
    limpo_es_latex = limpar_texto_ia(bruto_es, preservar_latex=True, idioma="es")
    assert "¿Cómo está el niño?" in limpo_es_latex
    assert "¡Pingüino y árbol! ÁÉÍÓÚÜÑ" in limpo_es_latex
    assert r"$\vec{F} = \frac{a}{b}$" in limpo_es_latex

    bruto_ru = (
        "### **Привет**, мир — «Ёжик»…\n"
        "* АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ\n"
        "+ абвгдеёжзийклмнопрстуфхцчшщъыьэюя\n"
        "Вектор: $\\vec{A}$ × 2"
    )
    limpo_ru_sem_latex = limpar_texto_ia(bruto_ru, preservar_latex=False, idioma="ru")
    assert limpo_ru_sem_latex == (
        'Привет, мир - "Ёжик"...\n'
        "- АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ\n"
        "- абвгдеёжзийклмнопрстуфхцчшщъыьэюя\n"
        "Вектор: A x 2"
    )
    limpo_ru_latex = limpar_texto_ia(bruto_ru, preservar_latex=True, idioma="ru")
    assert "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ" in limpo_ru_latex
    assert "абвгдеёжзийклмнопрстуфхцчшщъыьэюя" in limpo_ru_latex
    assert r"$\vec{A}$" in limpo_ru_latex

    bridge = HandwriteBridge(base_dir=tmp_path)
    res_es = bridge.clean_ai_text("¿Niño y pingüino?", preservar_latex=False, idioma="es")
    assert res_es["ok"] is True
    assert res_es["texto"] == "¿Niño y pingüino?"

    res_ru = bridge.clean_ai_text("«Ёлка» — Привет", preservar_latex=False, idioma="ru")
    assert res_ru["ok"] is True
    assert res_ru["texto"] == '"Ёлка" - Привет'


def test_demo_profile_cobertura_multilingue_e_render_es_ru(tmp_path: Path) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    inspecao = list_glyphs(demo_dir)

    esperados_conjuntos = {
        "pt": len(dict.fromkeys(CARACTERES_PTBR)),
        "en": len(dict.fromkeys(CARACTERES_EN)),
        "es": len(dict.fromkeys(CARACTERES_ES)),
        "ru": len(dict.fromkeys(CARACTERES_RU)),
        "math": len(dict.fromkeys(CARACTERES_MATEMATICA)),
    }
    for chave, total_esperado in esperados_conjuntos.items():
        cov = inspecao["cobertura"][chave]
        assert cov["total"] == total_esperado
        assert cov["presentes"] == total_esperado
        assert cov["percentual"] == 100.0
        assert inspecao["ausentes"][chave] == []

    textos_teste = [
        "¡Hola, señor Niño! ¿Pingüino y árbol? ÁÉÍÓÚÜÑ",
        "Привет, мир! Ёжик и Ёлка - 2026. АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    ]
    for texto in textos_teste:
        for usar_latex in (True, False):
            pags, ausentes = renderizar_paginas(
                texto=texto,
                glifos_dir=demo_dir,
                pauta=False,
                cor="#141414",
                escala=0.62,
                seed=17,
                latex=usar_latex,
                ritmo_humano=False,
                modo_escaneado=False,
            )
            assert ausentes == []
            assert len(pags) >= 1
            arr = np.array(pags[0].convert("RGB"), dtype=np.int16)
            assert int(np.count_nonzero(arr.min(axis=2) < 160)) > 500

    bridge = HandwriteBridge(base_dir=tmp_path)
    for tipo in ("pt", "en", "es", "ru", "matematica"):
        res = bridge.generate_guide(tipo=tipo, variacoes=2, output_dir=str(tmp_path / "guides"))
        assert res["ok"] is True
        assert Path(res["pdf_path"]).is_file()
        assert Path(res["layout_path"]).is_file()


def test_criar_atalho_desktop_e_icone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import main as app_main
    from handwrite import bridge as bridge_mod

    icon_png = ROOT_DIR / "assets" / "icon.png"
    icon_ico = ROOT_DIR / "assets" / "icon.ico"
    assert icon_png.is_file()
    assert icon_ico.is_file()

    with Image.open(icon_png) as im_png:
        assert im_png.format == "PNG"
    with Image.open(icon_ico) as im_ico:
        assert im_ico.format == "ICO"
        assert {(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}.issubset(
            im_ico.info.get("sizes", set())
        )

    resolved_icon = app_main.resolve_app_icon()
    assert resolved_icon is not None and resolved_icon.is_file()
    if sys.platform == "win32":
        assert resolved_icon.suffix.lower() == ".ico"

    bridge = HandwriteBridge(base_dir=ROOT_DIR)
    if sys.platform == "win32":
        res = bridge._criar_atalho_desktop(desktop_dir=tmp_path)
        assert res["ok"] is True
        assert res["error"] is None
        assert (tmp_path / "HandwritePy.lnk").is_file()
        assert json.dumps(res)

    monkeypatch.setattr(bridge_mod.platform, "system", lambda: "Linux")
    res_non_win = bridge._criar_atalho_desktop(desktop_dir=tmp_path)
    assert res_non_win["ok"] is False
    assert isinstance(res_non_win["error"], str) and res_non_win["error"]
    assert json.dumps(res_non_win)

    html_text = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert "btn-create-desktop-shortcut" in html_text
    i18n_text = (ROOT_DIR / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert i18n_text.count('"settings.createShortcut":') == 5
