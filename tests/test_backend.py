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

from _i18n_helper import _extract_i18n_dictionaries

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

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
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
        assert im_png.size == (256, 256)
        assert im_png.mode == "RGBA"
    assert icon_png.stat().st_size < 100_000
    with Image.open(icon_ico) as im_ico:
        assert im_ico.format == "ICO"
        assert {(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}.issubset(
            im_ico.info.get("sizes", set())
        )

    resolved_icon = app_main.resolve_app_icon()
    assert resolved_icon is not None and resolved_icon.is_file()
    if sys.platform == "win32":
        assert resolved_icon.suffix.lower() == ".ico"

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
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
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    assert all("settings.createShortcut" in dictionary for dictionary in dicts.values())


def test_lote2_profiles_clonagem_ids_reservados_exclusao_e_limpeza(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from handwrite import bridge as bridge_mod
    from handwrite import profiles as profiles_mod
    from handwrite import sheets as sheets_mod
    from handwrite.profiles import clone_profile

    # 1. Colisao de IDs reservados e repetidos em create_profile
    p_demo = create_profile(tmp_path, "Demo!")
    assert p_demo["id"] == "demo_2"
    p_leg = create_profile(tmp_path, "Legacy Glifos")
    assert p_leg["id"] == "legacy_glifos_2"
    p_a = create_profile(tmp_path, "Caderno A")
    p_a2 = create_profile(tmp_path, "Caderno  A")
    assert p_a["id"] == "caderno_a"
    assert p_a2["id"] == "caderno_a_2"
    p_a3 = create_profile(tmp_path, "Caderno A!")
    assert p_a3["id"] == "caderno_a_3"

    # 2. clone_profile: ignora .tmp, remove readonly, bloqueia symlink externo e faz rollback
    origem = tmp_path / "origem_clone"
    origem.mkdir()
    _criar_glifo_png(origem / "U+0061" / "0.png")
    (origem / "U+0061" / "sobra.tmp").write_bytes(b"tmp")
    (origem / "raiz.tmp").write_bytes(b"tmp")
    (origem / "metadados.json").write_text(
        json.dumps(
            {
                "version": 1,
                "nome": "Origem",
                "readonly": True,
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
                            "baseline_offset": 60.0,
                            "alinhamento": "base",
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    clonado = clone_profile(origem, tmp_path, "Meu Clone")
    dest_clone = Path(clonado["caminho"])
    assert clonado["readonly"] is False
    assert (dest_clone / "U+0061" / "0.png").is_file()
    assert not (dest_clone / "raiz.tmp").exists()
    assert not (dest_clone / "U+0061" / "sobra.tmp").exists()

    # Symlink externo bloqueado (real quando suportado ou mock portatil no Windows)
    externo = tmp_path / "externo_segredo.txt"
    externo.write_text("segredo", encoding="utf-8")
    link_path = origem / "leak.png"
    real_symlink_ok = False
    try:
        link_path.symlink_to(externo)
        real_symlink_ok = True
    except (OSError, NotImplementedError):
        real_symlink_ok = False

    if real_symlink_ok:
        try:
            with pytest.raises(ValueError, match="[Ss]ymlink"):
                clone_profile(origem, tmp_path, "Clone Symlink")
            assert not (tmp_path / "perfis" / "clone_symlink").exists()
        finally:
            link_path.unlink(missing_ok=True)
    else:
        orig_is_symlink = Path.is_symlink
        orig_resolve = Path.resolve
        fake_link = origem / "U+0061" / "fake_link.png"
        fake_link.write_bytes(b"fake")
        try:
            monkeypatch.setattr(
                Path,
                "is_symlink",
                lambda self: True if self == fake_link else orig_is_symlink(self),
            )
            monkeypatch.setattr(
                Path,
                "resolve",
                lambda self, strict=False: externo if self == fake_link else orig_resolve(self, strict=strict),
            )
            with pytest.raises(ValueError, match="[Ss]ymlink"):
                clone_profile(origem, tmp_path, "Clone Symlink Mock")
            assert not (tmp_path / "perfis" / "clone_symlink_mock").exists()
        finally:
            fake_link.unlink(missing_ok=True)

    # Rollback em falha no meio da copia
    orig_copy2 = profiles_mod.shutil.copy2

    def _boom_copy(src, dst, *args, **kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(profiles_mod.shutil, "copy2", _boom_copy)
    with pytest.raises(OSError, match="disco cheio"):
        clone_profile(origem, tmp_path, "Clone Falho")
    assert not (tmp_path / "perfis" / "clone_falho").exists()
    monkeypatch.setattr(profiles_mod.shutil, "copy2", orig_copy2)

    # 3. delete_glyph_variation: exige .png e grava metadados ANTES de unlink()
    bad_ext_file = dest_clone / "U+0061" / "nota.txt"
    bad_ext_file.write_text("nao apagar", encoding="utf-8")
    meta_clone = json.loads((dest_clone / "metadados.json").read_text(encoding="utf-8"))
    meta_clone["glifos"]["b"] = [
        {
            "variacao": 0,
            "unicode": "U+0062",
            "arquivo": "U+0061/nota.txt",
            "largura": 10,
            "altura": 10,
            "baseline_offset": 5.0,
            "alinhamento": "base",
        }
    ]
    (dest_clone / "metadados.json").write_text(json.dumps(meta_clone), encoding="utf-8")
    with pytest.raises(ValueError, match="Extensao"):
        delete_glyph_variation(dest_clone, "b", 0)
    assert bad_ext_file.is_file()

    def _fail_save(*args, **kwargs):
        raise OSError("falha ao gravar metadados")

    monkeypatch.setattr(profiles_mod, "_salvar_metadados", _fail_save)
    with pytest.raises(OSError, match="falha ao gravar"):
        delete_glyph_variation(dest_clone, "a", 0)
    assert (dest_clone / "U+0061" / "0.png").is_file()
    monkeypatch.undo()

    # 4. PNG corrompido e chaves ch com len(ch) != 1 em list_glyphs
    corrupt_png = dest_clone / "U+0063" / "0.png"
    corrupt_png.parent.mkdir(parents=True, exist_ok=True)
    corrupt_png.write_bytes(b"not-a-valid-png")
    meta_clone = json.loads((dest_clone / "metadados.json").read_text(encoding="utf-8"))
    meta_clone["glifos"]["c"] = [
        {
            "variacao": 0,
            "unicode": "U+0063",
            "arquivo": "U+0063/0.png",
            "largura": 10,
            "altura": 10,
            "baseline_offset": 5.0,
            "alinhamento": "base",
        }
    ]
    meta_clone["glifos"][""] = [{"variacao": 0, "arquivo": "U+0061/0.png"}]
    meta_clone["glifos"]["ab"] = [{"variacao": 0, "arquivo": "U+0061/0.png"}]
    (dest_clone / "metadados.json").write_text(json.dumps(meta_clone), encoding="utf-8")
    listado = list_glyphs(dest_clone)
    chars_listados = [g["char"] for g in listado["glifos"]]
    assert "" not in chars_listados and "ab" not in chars_listados
    glifo_c = next(g for g in listado["glifos"] if g["char"] == "c")
    assert glifo_c["variacoes"][0]["preview_data_url"] is None

    # 5. list_profiles delega readonly de glifos/ a _is_readonly_profile
    legado = tmp_path / "glifos"
    legado.mkdir(exist_ok=True)
    (legado / "metadados.json").write_text(
        json.dumps({"version": 1, "readonly": True, "glifos": {}}), encoding="utf-8"
    )
    legado_item = next(
        p for p in list_profiles(tmp_path, include_builtin_demo=False) if p["id"] == "legacy_glifos"
    )
    assert legado_item["readonly"] is True

    # 6. generate_guide retorna has_omr + contrato sheets.js + simbolos mortos removidos
    bridge = HandwriteBridge(base_dir=tmp_path)
    g3 = bridge.generate_guide("pt", variacoes=3, output_dir=str(tmp_path / "g3"))
    g2 = bridge.generate_guide("pt", variacoes=2, output_dir=str(tmp_path / "g2"))
    assert g3["ok"] is True and g3["has_omr"] is True
    assert g2["ok"] is True and g2["has_omr"] is False

    sheets_js = (ROOT_DIR / "ui" / "js" / "sheets.js").read_text(encoding="utf-8")
    assert "res.has_omr === false" in sheets_js
    assert not hasattr(bridge_mod, "ALLOWED_RELEASE_URL_PREFIX")
    assert not hasattr(HandwriteBridge, "clear_figures")
    assert not hasattr(sheets_mod, "OMR_DATA_BITS")


def test_lote3_limpar_texto_ia_quebras_crases_e_moeda() -> None:
    # 1. \\[4pt], \\* e \\ normalizados ANTES de limpar \(/\)/\[/\] e \,/\;/\:/\ 
    bruto_br = "$$a = 1 \\\\[4pt] b = 2 \\\\* c = 3 \\\\$$"
    limpo_br = limpar_texto_ia(bruto_br, preservar_latex=False, idioma="pt")
    assert r"\4pt]" not in limpo_br
    assert "\\" not in limpo_br
    assert limpo_br == "a = 1\nb = 2\nc = 3"

    # 2. \$ vs \\$ (lookbehind de barras pares)
    limpo_esc = limpar_texto_ia(r"Valor \$50 e fim \\$", preservar_latex=False, idioma="pt")
    assert "Valor $50 e fim" in limpo_esc
    assert "\\" not in limpo_esc

    # 3. Crases preservadas dentro de LaTeX quando preservar_latex=True
    limpo_tick = limpar_texto_ia(
        r"Texto `cod` e $\text{\`a}$", preservar_latex=True, idioma="pt"
    )
    assert limpo_tick == r"Texto cod e $\text{\`a}$"

    # 4. R$ nao cruza linhas em _proteger_trechos_latex
    limpo_brl = limpar_texto_ia(
        "R$50\n**negrito**\nR$ 80,00", preservar_latex=True, idioma="pt"
    )
    assert limpo_brl == "R$50\nnegrito\nR$ 80,00"
