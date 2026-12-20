"""Testes do Bloco 3: destaques de caderno inline e figuras fundidas (multiply)."""

from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import renderizar_texto as cli_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.markup import (  # noqa: E402
    FIGURE_WIDTH_MAX,
    FIGURE_WIDTH_MIN,
    is_safe_figure_id,
    parse_image_block_line,
    parse_inline_spans,
    resolve_figure_in_dir,
    validate_figure_id,
)
from handwrite.projects import limpar_texto_ia, load_project, save_project  # noqa: E402
from handwrite.renderer import _preparar_figura_para_multiply, renderizar_paginas  # noqa: E402


def _stream(texto: str, rgb: tuple[int, int, int] = (20, 20, 20)):
    return [(ch, rgb) for ch in texto]


def _criar_glifos_teste(glifos_dir: Path, chars: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,=-+x") -> Path:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}
    for ch in dict.fromkeys(chars):
        arr = np.zeros((100, 70, 4), dtype=np.uint8)
        # Bloco solido representando o corpo do glifo (entre altura-x e linha de base)
        arr[30:78, 16:54, 3] = 250
        fname = f"U+{ord(ch):04X}_0.png"
        Image.fromarray(arr, mode="RGBA").save(glifos_dir / fname, format="PNG")
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 70,
                "altura": 100,
                "baseline_offset": 78.0,
                "alinhamento": "base",
            }
        ]
    meta = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return glifos_dir


def _criar_grafico_sintetico(destino: Path, size: tuple[int, int] = (600, 320)) -> Path:
    """Cria PNG de grafico branco com uma curva vermelha nitida."""
    im = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(im)
    mid_y = size[1] // 2
    draw.line([(20, mid_y), (size[0] - 20, mid_y)], fill=(220, 20, 20), width=14)
    im.save(destino, format="PNG")
    return destino


def _extract_i18n_dictionaries(i18n_path: Path) -> dict[str, dict[str, str]]:
    text = i18n_path.read_text(encoding="utf-8")
    match = re.search(
        r"const\s+DICTIONARIES\s*=\s*(\{.*?\n\});",
        text,
        flags=re.DOTALL,
    )
    assert match is not None
    raw_obj = match.group(1)
    normalized = re.sub(
        r'^(\s*)(en|es|ru|fr)\s*:\s*\{',
        r'\1"\2": {',
        raw_obj,
        flags=re.MULTILINE,
    )
    normalized = re.sub(r",(\s*[}\]])", r"\1", normalized)
    return json.loads(normalized)


def test_parse_inline_spans_cores_hl_u_s_e_malformadas() -> None:
    parsed = parse_inline_spans(
        _stream(
            "a[cor=azul]b[/cor][color=#00AA55]c[/color]"
            "[hl]d[/hl][hl=verde]e[/hl][hl=rosa]f[/hl][hl=azul]g[/hl][hl=#FFD54F]h[/hl]"
            "[u]i[/u][s]j[/s]"
        )
    )
    by_ch = {sc.char: sc for sc in parsed}
    assert "".join(sc.char for sc in parsed) == "abcdefghij"
    assert by_ch["a"].rgb == (20, 20, 20)
    assert by_ch["b"].rgb == (29, 78, 216)
    assert by_ch["c"].rgb == (0, 170, 85)
    assert by_ch["d"].style.highlight_rgb == (255, 241, 118)
    assert by_ch["e"].style.highlight_rgb == (185, 246, 202)
    assert by_ch["f"].style.highlight_rgb == (248, 187, 208)
    assert by_ch["g"].style.highlight_rgb == (179, 229, 252)
    assert by_ch["h"].style.highlight_rgb == (255, 213, 79)
    assert by_ch["i"].style.underline is True
    assert by_ch["j"].style.strikethrough is True

    # Tags aninhadas e sobrepostas degradam com seguranca
    nested = parse_inline_spans(_stream("[hl]x[u][cor=vermelho]y[/cor][/u]z[/hl]"))
    assert "".join(sc.char for sc in nested) == "xyz"
    assert nested[1].rgb == (185, 28, 28)
    assert nested[1].style.highlight_rgb == (255, 241, 118)
    assert nested[1].style.underline is True
    assert nested[2].style.underline is False
    assert nested[2].style.highlight_rgb == (255, 241, 118)

    overlap = parse_inline_spans(_stream("[hl]a[u]b[/hl]c[/u]"))
    assert "".join(sc.char for sc in overlap) == "abc"
    assert overlap[0].style.highlight_rgb is not None and not overlap[0].style.underline
    assert overlap[1].style.highlight_rgb is not None and overlap[1].style.underline
    assert overlap[2].style.highlight_rgb is None and overlap[2].style.underline

    # Tags malformadas / sem fechamento / orfas sao preservadas como texto literal
    for bruto in (
        "[hl]sem fechar",
        "[cor=inexistente]x[/cor]",
        "texto [/u] fim",
        "[u=arg]x[/u]",
        "[hl=zzzzzz]x[/hl]",
    ):
        res = parse_inline_spans(_stream(bruto))
        assert "".join(sc.char for sc in res) == bruto


def test_parse_inline_spans_latex_e_limpar_texto_ia() -> None:
    # Colchetes e tags dentro de LaTeX nao sao interpretados
    expr = r"A $f[u] + g[s]$ e $$\sqrt[3]{x}$$ e [hl]E = $mc^2$[/hl]"
    parsed = parse_inline_spans(_stream(expr), latex=True)
    plain = "".join(sc.char for sc in parsed)
    assert r"$f[u] + g[s]$" in plain
    assert r"$$\sqrt[3]{x}$$" in plain
    assert plain.endswith("E = $mc^2$")
    assert parsed[-1].style.highlight_rgb == (255, 241, 118)

    # limpar_texto_ia preserva tags e linhas [img:...] nos 4 idiomas e com/sem LaTeX
    bruto = (
        "### **Titulo**\n"
        "[hl]**Importante**[/hl] [cor=azul]nota[/cor] [u]foco[/u] [s]erro[/s]\n"
        "[img:fig_1|largura=75%|legenda=Curva __I x V__]\n"
        "Formula: $f[u] + x^2$"
    )
    for idioma in ("pt", "en", "es", "ru"):
        for pres in (True, False):
            limpo = limpar_texto_ia(bruto, preservar_latex=pres, idioma=idioma)
            assert "[hl]Importante[/hl]" in limpo
            assert "[cor=azul]nota[/cor]" in limpo
            assert "[u]foco[/u]" in limpo
            assert "[s]erro[/s]" in limpo
            assert "[img:fig_1|largura=75%|legenda=Curva __I x V__]" in limpo
            if pres:
                assert "$f[u] + x^2$" in limpo


def test_render_destaques_ordem_camadas_quebra_linha_e_determinismo(tmp_path: Path) -> None:
    glifos_dir = _criar_glifos_teste(tmp_path / "g")
    texto = (
        "[hl]palavra destacada[/hl]\n"
        "[cor=azul][u]sublinhado longo que continua aqui[/u][/cor]\n"
        "[cor=vermelho][s]rasura manual[/s][/cor]"
    )

    p1, aus1 = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.65,
        seed=42,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    p2, aus2 = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        cor="#141414",
        escala=0.65,
        seed=42,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    assert aus1 == [] and aus2 == []
    arr1 = np.asarray(p1[0].convert("RGB"), dtype=np.int16)
    arr2 = np.asarray(p2[0].convert("RGB"), dtype=np.int16)
    assert np.array_equal(arr1, arr2)

    # 1. Marca-texto amarelo presente ATRAS dos glifos (pixels escuros de tinta intactos)
    hl_mask = (arr1[:, :, 0] > 215) & (arr1[:, :, 1] > 200) & (arr1[:, :, 2] < 185)
    assert int(np.count_nonzero(hl_mask)) > 1500
    dark_ink_mask = arr1.max(axis=2) < 60
    assert int(np.count_nonzero(dark_ink_mask)) > 500

    # 2. Sublinhado azul abaixo da linha de base e rasura vermelha presentes
    blue_mask = (arr1[:, :, 2] > 170) & (arr1[:, :, 0] < 90)
    red_mask = (arr1[:, :, 0] > 150) & (arr1[:, :, 2] < 90)
    assert int(np.count_nonzero(blue_mask)) > 1000
    assert int(np.count_nonzero(red_mask)) > 800

    # 3. Quebra de linha preserva marca-texto em multiplas linhas
    p_wrap, _ = renderizar_paginas(
        texto="[hl]" + " ".join(["aaaaaaaa"] * 12) + "[/hl]",
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.75,
        seed=7,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_w = np.asarray(p_wrap[0].convert("RGB"), dtype=np.int16)
    hl_rows = np.where(((arr_w[:, :, 0] > 215) & (arr_w[:, :, 1] > 200) & (arr_w[:, :, 2] < 185)).any(axis=1))[0]
    assert len(hl_rows) > 0
    assert int(hl_rows.max() - hl_rows.min()) > 110

    # 4. Determinismo tambem com modo_escaneado=True
    ps1, _ = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.65,
        seed=99,
        ritmo_humano=True,
        modo_escaneado=True,
    )
    ps2, _ = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.65,
        seed=99,
        ritmo_humano=True,
        modo_escaneado=True,
    )
    assert np.array_equal(np.asarray(ps1[0]), np.asarray(ps2[0]))


def test_figuras_multiply_pauta_legenda_quebra_pagina_e_clareamento(tmp_path: Path) -> None:
    glifos_dir = _criar_glifos_teste(tmp_path / "g_fig")
    grafico = _criar_grafico_sintetico(tmp_path / "grafico.png", size=(600, 320))

    # Clareamento suave de fundo cinza muito claro (242, 242, 242 -> ~255)
    cinza_claro = Image.new("RGB", (40, 40), (242, 242, 242))
    prep = _preparar_figura_para_multiply(cinza_claro)
    assert int(np.asarray(prep).min()) >= 250

    # Bloco com legenda e largura clampada
    blk_low = parse_image_block_line("[img:fig1|largura=5%|legenda=Teste]")
    assert blk_low is not None and blk_low.width_ratio == pytest.approx(FIGURE_WIDTH_MIN)
    assert blk_low.caption == "Teste"
    blk_high = parse_image_block_line("[img:fig1|largura=250%]")
    assert blk_high is not None and blk_high.width_ratio == pytest.approx(FIGURE_WIDTH_MAX)

    # Render sobre folha pautada: curva vermelha nitida e linhas da pauta preservadas no branco
    with Image.open(grafico) as im_g:
        fig_copy = im_g.copy()

    paginas, _ = renderizar_paginas(
        texto="Antes\n[img:fig1|largura=75%|legenda=Curva I x V]\nDepois",
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.68,
        seed=12,
        ritmo_humano=False,
        modo_escaneado=False,
        figuras={"fig1": fig_copy},
    )
    assert len(paginas) == 1
    arr = np.asarray(paginas[0].convert("RGB"), dtype=np.int16)

    # Curva vermelha preservada na regiao central da figura
    red_curve = (arr[:, :, 0] > 180) & (arr[:, :, 1] < 60) & (arr[:, :, 2] < 60)
    assert int(np.count_nonzero(red_curve)) > 5000

    # Linhas da pauta (azuladas ~203, 217, 230) continuam visiveis na area branca da figura
    red_ys = np.where(red_curve.any(axis=1))[0]
    y_top = max(0, int(red_ys.min()) - 250)
    y_bot = min(arr.shape[0], int(red_ys.max()) + 250)
    faixa_fig = arr[y_top:y_bot, 700:1700, :]
    pauta_mask = (faixa_fig[:, :, 2] - faixa_fig[:, :, 0] >= 18) & (faixa_fig[:, :, 1] > 195)
    assert int(np.count_nonzero(pauta_mask)) > 1000

    # Quebra automatica de pagina quando figura nao cabe no espaco restante
    fig_alta = Image.new("RGB", (400, 700), (255, 255, 255))
    draw = ImageDraw.Draw(fig_alta)
    draw.rectangle([20, 20, 380, 680], fill=(30, 90, 200))
    texto_quase_cheio = "\n".join(["linha"] * 18) + "\n[img:alta|largura=80%]"
    p_break, _ = renderizar_paginas(
        texto=texto_quase_cheio,
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.68,
        seed=5,
        ritmo_humano=False,
        modo_escaneado=False,
        figuras={"alta": fig_alta},
    )
    assert len(p_break) == 2
    arr_p1 = np.asarray(p_break[0].convert("RGB"), dtype=np.int16)
    assert int(np.count_nonzero((arr_p1[:, :, 2] > 160) & (arr_p1[:, :, 0] < 80))) == 0
    arr_p2 = np.asarray(p_break[1].convert("RGB"), dtype=np.int16)
    blue_fig = (arr_p2[:, :, 2] > 160) & (arr_p2[:, :, 0] < 80)
    assert int(np.count_nonzero(blue_fig)) > 50000

    # Modo escaneado preserva curva vermelha e pauta
    p_scan, _ = renderizar_paginas(
        texto="[img:fig1|largura=70%]",
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.68,
        seed=12,
        ritmo_humano=False,
        modo_escaneado=True,
        figuras={"fig1": fig_copy},
    )
    arr_sc = np.asarray(p_scan[0].convert("RGB"), dtype=np.int16)
    red_sc = (arr_sc[:, :, 0] > 180) & (arr_sc[:, :, 1] < 80) & (arr_sc[:, :, 2] < 80)
    assert int(np.count_nonzero(red_sc)) > 5000


def test_seguranca_path_traversal_figuras(tmp_path: Path) -> None:
    pasta_ok = tmp_path / "imagens"
    pasta_ok.mkdir()
    _criar_grafico_sintetico(pasta_ok / "ok.png")
    segredo = tmp_path / "segredo.png"
    _criar_grafico_sintetico(segredo)

    assert is_safe_figure_id("fig1") is True
    assert is_safe_figure_id("grafico_1.png") is True
    for bad_id in ("../segredo", "..\\segredo", "C:\\Windows\\win.ini", "/etc/passwd", "a/b.png", ""):
        assert is_safe_figure_id(bad_id) is False
        with pytest.raises(ValueError):
            validate_figure_id(bad_id)
        with pytest.raises(ValueError):
            resolve_figure_in_dir(bad_id, pasta_ok)

    # Resolucao valida dentro de pasta_imagens funciona
    assert resolve_figure_in_dir("ok", pasta_ok) == (pasta_ok / "ok.png").resolve()
    assert resolve_figure_in_dir("ok.png", pasta_ok) == (pasta_ok / "ok.png").resolve()

    # Renderer bloqueia path traversal mesmo sem pasta_imagens
    glifos_dir = _criar_glifos_teste(tmp_path / "g_sec")
    for bad_tag in (
        f"[img:{segredo}]",
        "[img:../segredo.png]",
        "[img:C:\\Windows\\System32\\cmd.exe]",
    ):
        with pytest.raises(ValueError):
            renderizar_paginas(
                texto=bad_tag,
                glifos_dir=glifos_dir,
                pasta_imagens=pasta_ok,
            )

    # Symlink escapando de pasta_imagens deve ser bloqueado (se o SO permitir criar)
    link_path = pasta_ok / "escape.png"
    try:
        os.symlink(segredo, link_path)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(ValueError):
            resolve_figure_in_dir("escape.png", pasta_ok)


def test_hwpy_roundtrip_bridge_cli_e_contratos_ui(tmp_path: Path) -> None:
    grafico = _criar_grafico_sintetico(tmp_path / "imgs" / "curva.png") if (tmp_path / "imgs").mkdir(exist_ok=True) is None else tmp_path / "imgs" / "curva.png"
    raw_b64 = base64.b64encode(grafico.read_bytes()).decode("ascii")

    # 1. Round-trip .hwpy com figuras embutidas
    proj_path = save_project(
        tmp_path / "com_fig.hwpy",
        {
            "segments": [["[img:fig1|largura=75%]", "#141414"]],
            "figures": [{"id": "fig1", "name": "curva.png", "data_b64": raw_b64}],
        },
    )
    loaded = load_project(proj_path)
    assert len(loaded["figures"]) == 1
    assert loaded["figures"][0]["id"] == "fig1"
    assert loaded["figures"][0]["mime"] == "image/png"
    assert loaded["figures"][0]["width"] == 600
    assert loaded["figures"][0]["height"] == 320

    # 2. Retrocompatibilidade com .hwpy antigo sem campo figures
    old_proj = tmp_path / "antigo.hwpy"
    old_proj.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "segments": [["Ola antigo", "#141414"]],
            }
        ),
        encoding="utf-8",
    )
    loaded_old = load_project(old_proj)
    assert loaded_old["figures"] == []

    # 3. HandwriteBridge: attach, list, save, load, render_preview, export_pdf, remove
    bridge = HandwriteBridge(base_dir=ROOT_DIR)
    att = bridge.attach_figure(str(grafico))
    assert att["ok"] is True
    assert att["figure"]["id"] == "fig1"
    assert att["figure"]["thumb_data_url"].startswith("data:image/png;base64,")

    att_b64 = bridge.attach_figure_base64("copia.png", raw_b64)
    assert att_b64["ok"] is True
    assert att_b64["figure"]["id"] == "fig2"
    assert len(bridge.list_figures()["figures"]) == 2

    saved_bridge = bridge.save_project(
        {
            "profile": "demo",
            "segments": [["[hl]Grafico[/hl]\n[img:fig1|largura=70%]", "#141414"]],
            "figures": ["fig1"],
        },
        path=str(tmp_path / "bridge_proj.hwpy"),
    )
    assert saved_bridge["ok"] is True

    bridge2 = HandwriteBridge(base_dir=ROOT_DIR)
    loaded_b = bridge2.load_project(str(tmp_path / "bridge_proj.hwpy"))
    assert loaded_b["ok"] is True
    assert len(loaded_b["figures_meta"]) == 1
    assert loaded_b["figures_meta"][0]["id"] == "fig1"

    prev = bridge2.render_preview(
        {
            "profile": "demo",
            "texto": "[hl]Teste[/hl]\n[img:fig1|largura=70%|legenda=Curva]",
            "pauta": True,
            "modo_escaneado": False,
            "seed": 1,
        }
    )
    assert prev["ok"] is True
    assert prev["num_pages"] == 1

    pdf_out = tmp_path / "bridge_export.pdf"
    exp = bridge2.export_pdf(
        {
            "profile": "demo",
            "texto": "[img:fig1|largura=70%]",
            "pauta": True,
            "modo_escaneado": False,
            "seed": 1,
        },
        output_path=str(pdf_out),
    )
    assert exp["ok"] is True
    assert pdf_out.is_file() and pdf_out.read_bytes().startswith(b"%PDF")

    rem = bridge.remove_figure("fig1")
    assert rem["ok"] is True and rem["removed"] is True
    assert [f["id"] for f in rem["figures"]] == ["fig2"]

    # 4. CLI --pasta-imagens
    txt_cli = tmp_path / "doc.txt"
    txt_cli.write_text("Titulo\n[img:curva|largura=70%]", encoding="utf-8")
    cli_pdf = tmp_path / "cli_out.pdf"
    rc = cli_mod.main(
        [
            "--texto",
            str(txt_cli),
            "--glifos",
            str(ROOT_DIR / "assets" / "demo_profile"),
            "--saida",
            str(cli_pdf),
            "--pauta",
            "--seed",
            "5",
            "--pasta-imagens",
            str(tmp_path / "imgs"),
        ]
    )
    assert rc == 0
    assert cli_pdf.is_file() and cli_pdf.read_bytes().startswith(b"%PDF")

    # 5. Paridade i18n e contratos UI
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    base_keys = set(dicts["pt-BR"].keys())
    for lang in ("pt-BR", "en", "es", "ru", "fr"):
        assert set(dicts[lang].keys()) == base_keys
        for k in (
            "write.highlightLabel",
            "write.hlYellow",
            "write.hlGreen",
            "write.hlPink",
            "write.hlBlue",
            "write.formatUnderline",
            "write.formatStrike",
            "write.insertFigure",
            "write.figuresLabel",
            "toast.figureAttached",
            "toast.figureRemoved",
        ):
            assert dicts[lang][k].strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'type="file"' not in html.lower()
    assert 'id="btn-format-underline"' in html
    assert 'id="btn-format-strike"' in html
    assert 'id="btn-insert-figure"' in html
    assert 'id="figures-strip"' in html

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Promise.all" not in app_js
    assert "attach_figure" in app_js
    assert "remove_figure" in app_js


def test_lote3_moeda_dolar_aninhamento_recursao_legenda_e_latex_false(
    tmp_path: Path,
) -> None:
    import time

    from handwrite.latex import tokenizar_latex_paragrafo
    from handwrite.renderer import _preparar_blocos_documento

    hl_amarelo = (255, 241, 118)
    hl_rosa = (248, 187, 208)

    # 1. R$50, quebra de linha e [hl] nao cruzam linha nem capturam moeda
    txt_brl = "R$50\n[hl]destaque[/hl]\nR$ 80,00"
    parsed_brl = parse_inline_spans(_stream(txt_brl), latex=True)
    assert "".join(sc.char for sc in parsed_brl) == "R$50\ndestaque\nR$ 80,00"
    assert all(
        sc.style.highlight_rgb == hl_amarelo
        for sc in parsed_brl
        if sc.char in "destaqu"
    )
    assert parsed_brl[1].style.highlight_rgb is None

    # $$ nao fechado avanca i += 2 sem abrir trecho $ simples indevido
    parsed_unclosed = parse_inline_spans(_stream("$$x [hl]ok[/hl] $"), latex=True)
    assert "".join(sc.char for sc in parsed_unclosed) == "$$x ok $"
    assert parsed_unclosed[4].style.highlight_rgb == hl_amarelo
    assert parsed_unclosed[5].style.highlight_rgb == hl_amarelo

    # $R$ e $S$ continua sendo reconhecido como matematica
    parsed_rs = parse_inline_spans(_stream("$R$ e [hl]$S$[/hl]"), latex=True)
    assert "".join(sc.char for sc in parsed_rs) == "$R$ e $S$"
    assert parsed_rs[-1].style.highlight_rgb == hl_amarelo

    # 2. Protecao real contra RecursionError em entradas profundamente aninhadas
    for malicioso in (
        "\\vec " * 1000,
        "\\sqrt{" * 500 + "x" + "}" * 500,
        "\\frac " * 500 + "a b",
        "x^" * 500 + "2",
    ):
        toks = tokenizar_latex_paragrafo(_stream(malicioso), bloco=True)
        assert isinstance(toks, list) and len(toks) > 0

    # 3. Tags [hl] aninhadas sem fecho (sem vazamento) e desempenho O(N)
    nested_unclosed = parse_inline_spans(_stream("[hl=amarelo]A [hl=rosa]B[/hl] C"))
    assert "".join(sc.char for sc in nested_unclosed) == "[hl=amarelo]A B C"
    idx_b = "".join(sc.char for sc in nested_unclosed).index("B")
    assert nested_unclosed[idx_b].style.highlight_rgb == hl_rosa
    assert nested_unclosed[idx_b - 2].style.highlight_rgb is None
    assert nested_unclosed[-1].style.highlight_rgb is None

    t0 = time.perf_counter()
    long_unclosed = parse_inline_spans(_stream("[hl]a" * 5000), latex=True)
    elapsed = time.perf_counter() - t0
    assert len(long_unclosed) == 25000
    assert elapsed < 0.5

    # 4. [img:...] com colchetes balanceados e estilo preservado na legenda
    blk_cap = parse_image_block_line(r"[img:fig1|legenda=$\sqrt[3]{8}$]")
    assert blk_cap is not None and blk_cap.caption == r"$\sqrt[3]{8}$"

    blocos_img = _preparar_blocos_documento(
        "[img:fig1|legenda=[hl][0, 1][/hl]]", "#141414", latex=True
    )
    assert len(blocos_img) == 1 and blocos_img[0][0] == "image"
    img_b = blocos_img[0][1]
    assert img_b.image_id == "fig1"
    assert img_b.caption == "[0, 1]"
    assert img_b.caption_styled is not None
    assert all(sc.style.highlight_rgb == hl_amarelo for sc in img_b.caption_styled)

    glifos_dir = _criar_glifos_teste(tmp_path / "g_lote3_img", chars="01[], ")
    fig_img = _criar_grafico_sintetico(tmp_path / "fig1_lote3.png", size=(300, 160))
    with Image.open(fig_img) as im_f:
        fig_copy = im_f.copy()
    p_cap, _ = renderizar_paginas(
        texto="[img:fig1|legenda=[hl][0, 1][/hl]]",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=4,
        ritmo_humano=False,
        modo_escaneado=False,
        figuras={"fig1": fig_copy},
    )
    arr_cap = np.asarray(p_cap[0].convert("RGB"), dtype=np.int16)
    hl_mask = (arr_cap[:, :, 0] > 215) & (arr_cap[:, :, 1] > 200) & (arr_cap[:, :, 2] < 185)
    assert int(np.count_nonzero(hl_mask)) > 200

    # 5. latex=False preserva linhas iniciais em branco ("\n\nTexto")
    blocos_nl = _preparar_blocos_documento("\n\nTexto", "#141414", latex=False)
    assert len(blocos_nl) == 3
    assert all(k == "paragraph" for k, _ in blocos_nl)
    assert blocos_nl[0][1] == []
    assert blocos_nl[1][1] == []
    assert "".join(sc.char for sc in blocos_nl[2][1]) == "Texto"


def test_lote4_destaques_u_s_hl_sobre_fracao_e_vetor_coluna(tmp_path: Path) -> None:
    glifos_dir = _criar_glifos_teste(
        tmp_path / "g_lote4_hl",
        chars="abx0123456789=-+()[]{}|",
    )

    # 1. [u] sobre fracao: sublinhado fica estritamente abaixo do denominador
    p_base, _ = renderizar_paginas(
        texto=r"$$\frac{a}{b}$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=1,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_base = np.asarray(p_base[0].convert("RGB"), dtype=np.int16)
    dark_ys_base = np.where(arr_base.max(axis=2) < 60)[0]
    assert len(dark_ys_base) > 100
    p_base[0].close()

    p_u, _ = renderizar_paginas(
        texto=r"$$[u]\frac{a}{b}[/u]$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=1,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_u = np.asarray(p_u[0].convert("RGB"), dtype=np.int16)
    diff_u_ys = np.where(np.abs(arr_u - arr_base).max(axis=2) > 40)[0]
    assert len(diff_u_ys) > 50
    assert int(diff_u_ys.min()) > int(dark_ys_base.max())
    p_u[0].close()

    # 2. [s] sobre fracao: rasura fica proxima do centro vertical (nao apenas no numerador)
    p_s, _ = renderizar_paginas(
        texto=r"$$[s]\frac{a}{b}[/s]$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=1,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_s = np.asarray(p_s[0].convert("RGB"), dtype=np.int16)
    diff_s_ys = np.where(np.abs(arr_s - arr_base).max(axis=2) > 40)[0]
    assert len(diff_s_ys) > 50
    dark_mid = (float(dark_ys_base.min()) + float(dark_ys_base.max())) * 0.5
    strike_mid = float(diff_s_ys.mean())
    assert abs(strike_mid - dark_mid) <= 18.0
    p_s[0].close()

    # 3. [hl] sobre vetor coluna 4x1 (alto e estreito): cobre tercos superior, medio e inferior
    p_vec, _ = renderizar_paginas(
        texto="$$[hl]\\begin{pmatrix} 1 \\\\ 2 \\\\ 3 \\\\ 4 \\end{pmatrix}[/hl]$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=2,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_v = np.asarray(p_vec[0].convert("RGB"), dtype=np.int16)
    hl_v = (arr_v[:, :, 0] > 215) & (arr_v[:, :, 1] > 200) & (arr_v[:, :, 2] < 185)
    dark_ys_v = np.where(arr_v.max(axis=2) < 60)[0]
    assert len(dark_ys_v) > 200
    y0_v, y1_v = int(dark_ys_v.min()), int(dark_ys_v.max())
    t1 = y0_v + (y1_v - y0_v) // 3
    t2 = y0_v + 2 * (y1_v - y0_v) // 3
    assert int(np.count_nonzero(hl_v[y0_v:t1])) > 100
    assert int(np.count_nonzero(hl_v[t1:t2])) > 100
    assert int(np.count_nonzero(hl_v[t2 : y1_v + 1])) > 100
    p_vec[0].close()

    # 4. [hl] sobre equacao em bloco simples acompanha rel_baseline_eq
    p_blk, _ = renderizar_paginas(
        texto="$$[hl]x = 1[/hl]$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=2,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_b = np.asarray(p_blk[0].convert("RGB"), dtype=np.int16)
    hl_b = (arr_b[:, :, 0] > 215) & (arr_b[:, :, 1] > 200) & (arr_b[:, :, 2] < 185)
    dark_ys_b = np.where(arr_b.max(axis=2) < 60)[0]
    hl_ys_b = np.where(hl_b.any(axis=1))[0]
    assert len(dark_ys_b) > 50 and len(hl_ys_b) > 20
    assert int(hl_ys_b.min()) <= int(dark_ys_b.min()) + 2
    assert int(hl_ys_b.max()) >= int(dark_ys_b.max()) - 2
    p_blk[0].close()
