"""Testes do Bloco 4: LaTeX Nivel 3 (matrizes, cases, aligned, boxed e multilinhas)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.latex import (  # noqa: E402
    AlignedToken,
    BoxedToken,
    CasesToken,
    FractionToken,
    MatrixToken,
    RenderToken,
    SqrtToken,
    tokenizar_latex_paragrafo,
)
from handwrite.markup import parse_inline_spans  # noqa: E402
from handwrite.projects import limpar_texto_ia  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    _normalizar_segmentos_em_blocos,
    renderizar_paginas,
)


def _stream(texto: str, rgb: tuple[int, int, int] = (20, 20, 20)):
    return [(ch, rgb) for ch in texto]


def _texto_de_tokens(itens) -> str:
    return "".join(t.char for t in itens if isinstance(t, RenderToken))


def _criar_glifos_teste(
    glifos_dir: Path,
    chars: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,=-+x<>≤≥()[]{}|/",
) -> Path:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}
    for ch in dict.fromkeys(chars):
        arr = np.zeros((100, 70, 4), dtype=np.uint8)
        if ch == "=":
            arr[40:48, 12:58, 3] = 250
            arr[58:66, 12:58, 3] = 250
        elif ch in ("|", "(", ")", "[", "]", "{", "}"):
            arr[12:88, 28:42, 3] = 250
        else:
            arr[28:78, 16:54, 3] = 250
        fname = f"U+{ord(ch):04X}_0.png"
        Image.fromarray(arr, mode="RGBA").save(glifos_dir / fname, format="PNG")
        alinhamento = "centro" if ch in ("∫", "\uE001", "\uE002") else "base"
        bo = 50.0 if alinhamento == "centro" else 78.0
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 70,
                "altura": 100,
                "baseline_offset": bo,
                "alinhamento": alinhamento,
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


def _mascara_tinta(pagina: Image.Image) -> np.ndarray:
    arr = np.asarray(pagina.convert("RGB"), dtype=np.int16)
    return arr.min(axis=2) < 160


def test_parser_matrizes_cases_aligned_boxed_e_auxiliares() -> None:
    rgb = (20, 20, 20)

    # 1. Todos os ambientes de matriz e delimitadores esperados
    esperados = {
        "pmatrix": ("(", ")"),
        "bmatrix": ("[", "]"),
        "vmatrix": ("|", "|"),
        "Bmatrix": ("{", "}"),
        "matrix": (None, None),
    }
    for env, (d_esq, d_dir) in esperados.items():
        expr = rf"\begin{{{env}}} 1 & 2 \\ 3 & 4 \\ \end{{{env}}}"
        toks = tokenizar_latex_paragrafo(_stream(expr, rgb), bloco=True)
        assert len(toks) == 1
        mat = toks[0]
        assert isinstance(mat, MatrixToken)
        assert mat.ambiente == env
        assert mat.delimitador_esq == d_esq
        assert mat.delimitador_dir == d_dir
        assert mat.color_rgb == rgb
        # Trailing \\ vazio foi ignorado
        assert len(mat.linhas) == 2
        assert [_texto_de_tokens(c) for c in mat.linhas[0]] == ["1", "2"]
        assert [_texto_de_tokens(c) for c in mat.linhas[1]] == ["3", "4"]

    # 2. Celulas recursivas com \frac, \sqrt, \vec, sub/sup, reticencias e matriz aninhada
    expr_rec = (
        r"\begin{pmatrix}"
        r"\frac{a}{b} & \sqrt{x} & \cdots \\"
        r"\vdots & \ddots & \vec{v}_1^2 \\"
        r"\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix} & x & y"
        r"\end{pmatrix}"
    )
    toks_rec = tokenizar_latex_paragrafo(_stream(expr_rec, rgb), bloco=True)
    assert len(toks_rec) == 1 and isinstance(toks_rec[0], MatrixToken)
    mat_rec = toks_rec[0]
    assert len(mat_rec.linhas) == 3
    assert any(isinstance(t, FractionToken) for t in mat_rec.linhas[0][0])
    assert any(isinstance(t, SqrtToken) for t in mat_rec.linhas[0][1])
    assert _texto_de_tokens(mat_rec.linhas[0][2]) == "⋯"
    assert _texto_de_tokens(mat_rec.linhas[1][0]) == "⋮"
    assert _texto_de_tokens(mat_rec.linhas[1][1]) == "⋱"
    assert any(isinstance(t, RenderToken) and t.vetor for t in mat_rec.linhas[1][2])
    assert any(isinstance(t, MatrixToken) and t.ambiente == "bmatrix" for t in mat_rec.linhas[2][0])

    # 3. Ambiente cases com \text{...} e \quad / \qquad / \, / \;
    expr_cases = (
        r"f(x) = \begin{cases}"
        r"x, & \text{se } x \ge 0 \\"
        r"-x, & \text{se } x < 0"
        r"\end{cases}"
    )
    toks_cases = tokenizar_latex_paragrafo(_stream(expr_cases, rgb), bloco=True)
    cases_list = [t for t in toks_cases if isinstance(t, CasesToken)]
    assert len(cases_list) == 1
    assert len(cases_list[0].linhas) == 2
    assert _texto_de_tokens(cases_list[0].linhas[0][1]) == "se x ≥ 0"
    assert _texto_de_tokens(cases_list[0].linhas[1][1]) == "se x < 0"

    # 4. Espacamentos \quad, \qquad, \, e \;
    toks_sp = tokenizar_latex_paragrafo(
        _stream(r"a\,b\;c\quad d\qquad e", rgb), bloco=True
    )
    spaces = [t for t in toks_sp if isinstance(t, RenderToken) and t.char == " "]
    assert len(spaces) == 4
    assert spaces[0].escala_mult < spaces[1].escala_mult < spaces[2].escala_mult < spaces[3].escala_mult

    # 5. Ambientes aligned, align, align*
    for env in ("aligned", "align", "align*"):
        expr_al = rf"\begin{{{env}}} x &= 1 \\ y + z &= 2 \end{{{env}}}"
        toks_al = tokenizar_latex_paragrafo(_stream(expr_al, rgb), bloco=True)
        assert len(toks_al) == 1
        assert isinstance(toks_al[0], AlignedToken)
        assert toks_al[0].ambiente == env
        assert len(toks_al[0].linhas) == 2
        assert len(toks_al[0].linhas[0]) == 2
        assert _texto_de_tokens(toks_al[0].linhas[0][0]) == "x"
        assert _texto_de_tokens(toks_al[0].linhas[0][1]) == "= 1"

    # 6. \boxed inline e em bloco (incluindo \frac e pmatrix)
    toks_bx_in = tokenizar_latex_paragrafo(_stream(r"R: $\boxed{x = 2}$", rgb), bloco=False)
    boxed_in = [t for t in toks_bx_in if isinstance(t, BoxedToken)]
    assert len(boxed_in) == 1
    assert boxed_in[0].bloco is False
    assert _texto_de_tokens(boxed_in[0].conteudo) == "x = 2"

    toks_bx_blk = tokenizar_latex_paragrafo(
        _stream(r"\boxed{\frac{a}{b} + \begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}}", rgb),
        bloco=True,
    )
    assert len(toks_bx_blk) == 1 and isinstance(toks_bx_blk[0], BoxedToken)
    assert toks_bx_blk[0].bloco is True
    assert any(isinstance(t, FractionToken) for t in toks_bx_blk[0].conteudo)
    assert any(isinstance(t, MatrixToken) for t in toks_bx_blk[0].conteudo)


def test_blocos_multilinhas_limpar_texto_ia_e_markup() -> None:
    # 1. $$...$$ e \[...\] multilinhas permanecem em 1 unico bloco de equacao
    texto_dd = "$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$"
    blocos_dd = _normalizar_segmentos_em_blocos(texto_dd, "#141414", latex=True)
    assert len(blocos_dd) == 1 and blocos_dd[0][0] is True
    assert r"\begin{pmatrix}" in "".join(c for c, _ in blocos_dd[0][1])
    assert r"\\" in "".join(c for c, _ in blocos_dd[0][1])

    texto_br = "\\[\n\\begin{aligned}\nx &= 1 \\\\\ny &= 2\n\\end{aligned}\n\\]"
    blocos_br = _normalizar_segmentos_em_blocos(texto_br, "#141414", latex=True)
    assert len(blocos_br) == 1 and blocos_br[0][0] is True

    # 2. \\ fora de ambiente ainda divide em blocos separados (retrocompatibilidade)
    blocos_sep = _normalizar_segmentos_em_blocos(r"$$ a = 1 \\ b = 2 $$", "#141414", latex=True)
    assert len(blocos_sep) == 2 and all(eh_b for eh_b, _ in blocos_sep)

    # 3. Ambiente standalone sem $$ vira bloco de equacao unico
    texto_sa = "Antes\n\\begin{align*}\na &= 1 \\\\\nb &= 2\n\\end{align*}\nDepois"
    blocos_sa = _normalizar_segmentos_em_blocos(texto_sa, "#141414", latex=True)
    assert [eh_b for eh_b, _ in blocos_sa] == [False, True, False]

    # 4. limpar_texto_ia preserva &, \\, \begin, \end e \boxed nos 4 idiomas
    bruto = (
        "### **Solução**\n"
        "$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$\n"
        "\\[\n\\boxed{\\frac{x + 1}{2}}\n\\]\n"
        "\\begin{cases}\na, & \\text{se } x > 0 \\\\\nb, & \\text{se } x \\le 0\n\\end{cases}\n"
        "Resposta final: \\boxed{42}"
    )
    for idioma in ("pt", "en", "es", "ru"):
        limpo = limpar_texto_ia(bruto, preservar_latex=True, idioma=idioma)
        assert "$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$" in limpo
        assert "\\[\n\\boxed{\\frac{x + 1}{2}}\n\\]" in limpo
        assert "\\begin{cases}\na, & \\text{se } x > 0 \\\\\nb, & \\text{se } x \\le 0\n\\end{cases}" in limpo
        assert "\\boxed{42}" in limpo

    # 5. markup.parse_inline_spans nao corrompe blocos multilinhas nem tags ao redor
    com_hl = "[hl]$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$[/hl]"
    parsed = parse_inline_spans(_stream(com_hl), latex=True)
    plain = "".join(sc.char for sc in parsed)
    assert r"\begin{pmatrix}" in plain
    assert r"1 & 2 \\" in plain
    assert all(sc.style.highlight_rgb == (255, 241, 118) for sc in parsed)


def test_geometria_aligned_boxed_e_delimitadores(tmp_path: Path) -> None:
    glifos_dir = _criar_glifos_teste(tmp_path / "g_geo")

    # 1. Alinhamento exato pelo '&=' em aligned (comprimento bem diferente antes do '=')
    seg_aligned = [
        ("$$\n\\begin{aligned}\nx &", "#141414"),
        ("=", "#B91C1C"),
        (" 1 \\\\\na+b+c+d &", "#141414"),
        ("=", "#B91C1C"),
        (" 2\n\\end{aligned}\n$$", "#141414"),
    ]
    p_al, aus_al = renderizar_paginas(
        segmentos=seg_aligned,
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=10,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus_al == []
    arr_al = np.asarray(p_al[0].convert("RGB"), dtype=np.int16)
    red_mask = (arr_al[:, :, 0] > 140) & (arr_al[:, :, 2] < 80)
    ys_red = np.where(red_mask.any(axis=1))[0]
    splits = np.where(np.diff(ys_red) > 10)[0] + 1
    row_bands = np.split(ys_red, splits)
    assert len(row_bands) == 2
    x_eq_1 = float(np.where(red_mask[row_bands[0]].any(axis=0))[0].mean())
    x_eq_2 = float(np.where(red_mask[row_bands[1]].any(axis=0))[0].mean())
    assert abs(x_eq_1 - x_eq_2) <= 6.0

    # Tambem verifica alinhamento consistente com ritmo_humano=True
    p_al_h, _ = renderizar_paginas(
        segmentos=seg_aligned,
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=10,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    arr_al_h = np.asarray(p_al_h[0].convert("RGB"), dtype=np.int16)
    red_h = (arr_al_h[:, :, 0] > 140) & (arr_al_h[:, :, 2] < 80)
    ys_rh = np.where(red_h.any(axis=1))[0]
    bands_h = np.split(ys_rh, np.where(np.diff(ys_rh) > 10)[0] + 1)
    assert len(bands_h) == 2
    assert abs(
        float(np.where(red_h[bands_h[0]].any(axis=0))[0].mean())
        - float(np.where(red_h[bands_h[1]].any(axis=0))[0].mean())
    ) <= 10.0

    # 2. Contorno do \boxed{...} ao redor dos 4 lados do conteudo (+ compatibilidade com [hl])
    seg_box = [
        ("$$\\boxed{", "#B91C1C"),
        ("ab", "#1D4ED8"),
        ("}$$", "#B91C1C"),
    ]
    p_bx, aus_bx = renderizar_paginas(
        segmentos=seg_box,
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=4,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    assert aus_bx == []
    arr_bx = np.asarray(p_bx[0].convert("RGB"), dtype=np.int16)
    blue_ink = (arr_bx[:, :, 2] > 150) & (arr_bx[:, :, 0] < 90)
    red_border = (arr_bx[:, :, 0] > 140) & (arr_bx[:, :, 2] < 90)
    by, bx = np.nonzero(blue_ink)
    ry, rx = np.nonzero(red_border)
    assert len(bx) > 100 and len(rx) > 200
    assert int(rx.min()) < int(bx.min()) - 4
    assert int(rx.max()) > int(bx.max()) + 4
    assert int(ry.min()) < int(by.min()) - 4
    assert int(ry.max()) > int(by.max()) + 4

    # \boxed com marca-texto atras
    p_bx_hl, _ = renderizar_paginas(
        texto="$$[hl]\\boxed{ab}[/hl]$$",
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.65,
        seed=4,
        ritmo_humano=True,
        modo_escaneado=False,
    )
    arr_hl = np.asarray(p_bx_hl[0].convert("RGB"), dtype=np.int16)
    hl_mask = (arr_hl[:, :, 0] > 215) & (arr_hl[:, :, 1] > 200) & (arr_hl[:, :, 2] < 185)
    assert int(np.count_nonzero(hl_mask)) > 500

    # 3. Delimitadores altos de pmatrix e cases crescem proporcionalmente ao numero de linhas
    p_m2, _ = renderizar_paginas(
        texto="$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=8,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    p_m4, _ = renderizar_paginas(
        texto="$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4 \\\\\n5 & 6 \\\\\n7 & 8\n\\end{pmatrix}\n$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=8,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    ys_m2 = np.where(_mascara_tinta(p_m2[0]).any(axis=1))[0]
    ys_m4 = np.where(_mascara_tinta(p_m4[0]).any(axis=1))[0]
    h_m2 = int(ys_m2.max() - ys_m2.min())
    h_m4 = int(ys_m4.max() - ys_m4.min())
    assert h_m4 > h_m2 * 1.65

    p_c4, _ = renderizar_paginas(
        texto=(
            "$$\n\\begin{cases}\n"
            "a, & x > 1 \\\\\n"
            "b, & x = 1 \\\\\n"
            "c, & x = 0 \\\\\n"
            "d, & x < 0\n"
            "\\end{cases}\n$$"
        ),
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=8,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    mask_c4 = _mascara_tinta(p_c4[0])
    xs_c4 = np.where(mask_c4.any(axis=0))[0]
    # Coluna do delimitador esquerdo '{' cobre praticamente toda a altura do bloco
    delim_slice = mask_c4[:, xs_c4.min() : xs_c4.min() + 35]
    ys_delim = np.where(delim_slice.any(axis=1))[0]
    ys_total = np.where(mask_c4.any(axis=1))[0]
    assert int(ys_delim.max() - ys_delim.min()) >= int(0.88 * (ys_total.max() - ys_total.min()))


def test_determinismo_micro_variacao_scan_quebra_pagina_e_degradacao(
    tmp_path: Path,
) -> None:
    demo_dir = ROOT_DIR / "assets" / "demo_profile"

    doc = (
        "Exercicios:\n"
        "$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4\n\\end{pmatrix}\n$$\n"
        "$$\n\\boxed{\\frac{a}{b} + \\sqrt{x}}\n$$\n"
        "\\[\nf(x) = \\begin{cases}\nx, & \\text{se } x \\ge 0 \\\\\n-x, & \\text{se } x < 0\n\\end{cases}\n\\]\n"
        "$$\n\\begin{aligned}\na + b &= c \\\\\nx &= c - b\n\\end{aligned}\n$$"
    )
    p1, aus1 = renderizar_paginas(
        texto=doc,
        glifos_dir=demo_dir,
        pauta=True,
        escala=0.68,
        seed=123,
        ritmo_humano=True,
        micro_variacao=0.6,
        modo_escaneado=True,
    )
    p2, aus2 = renderizar_paginas(
        texto=doc,
        glifos_dir=demo_dir,
        pauta=True,
        escala=0.68,
        seed=123,
        ritmo_humano=True,
        micro_variacao=0.6,
        modo_escaneado=True,
    )
    p_diff_seed, _ = renderizar_paginas(
        texto=doc,
        glifos_dir=demo_dir,
        pauta=True,
        escala=0.68,
        seed=456,
        ritmo_humano=True,
        micro_variacao=0.6,
        modo_escaneado=True,
    )
    assert aus1 == [] and aus2 == []
    assert np.array_equal(np.asarray(p1[0]), np.asarray(p2[0]))
    assert not np.array_equal(np.asarray(p1[0]), np.asarray(p_diff_seed[0]))

    # micro_variacao=0.0 vs 1.0 gera diferenca real em Nivel 3
    p_m0, _ = renderizar_paginas(
        texto="$$\n\\boxed{\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}}\n$$",
        glifos_dir=demo_dir,
        pauta=False,
        escala=0.68,
        seed=77,
        ritmo_humano=True,
        micro_variacao=0.0,
        modo_escaneado=False,
    )
    p_m1, _ = renderizar_paginas(
        texto="$$\n\\boxed{\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}}\n$$",
        glifos_dir=demo_dir,
        pauta=False,
        escala=0.68,
        seed=77,
        ritmo_humano=True,
        micro_variacao=1.0,
        modo_escaneado=False,
    )
    assert not np.array_equal(np.asarray(p_m0[0]), np.asarray(p_m1[0]))

    # Quebra de pagina: matriz alta nao e cortada no fim da pagina 1
    glifos_dir = _criar_glifos_teste(tmp_path / "g_break")
    texto_quebra = (
        "\n".join(["linha"] * 30)
        + "\n$$\n\\begin{pmatrix}\n1 & 2 \\\\\n3 & 4 \\\\\n5 & 6 \\\\\n7 & 8\n\\end{pmatrix}\n$$"
    )
    p_brk, aus_brk = renderizar_paginas(
        texto=texto_quebra,
        glifos_dir=glifos_dir,
        pauta=False,
        cor="#1D4ED8",
        escala=0.68,
        seed=5,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus_brk == []
    assert len(p_brk) == 2
    # Pagina 2 contem a matriz inteira centralizada no topo
    mask_p2 = _mascara_tinta(p_brk[1])
    ys_p2 = np.where(mask_p2.any(axis=1))[0]
    assert len(ys_p2) > 0
    assert int(ys_p2.min()) < 600
    assert int(ys_p2.max() - ys_p2.min()) > 220

    # Reticencias sinteticas (\cdots, \vdots, \ddots) nao geram aviso de caractere ausente
    p_ret, aus_ret = renderizar_paginas(
        texto="$$\n\\begin{pmatrix} 1 & \\cdots & 2 \\\\ \\vdots & \\ddots & \\vdots \\\\ 3 & \\cdots & 4 \\end{pmatrix}\n$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=3,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus_ret == []
    assert len(p_ret) == 1

    # Degradacao segura para ambientes nao fechados, malformados ou \boxed sem '}'
    malformados = (
        r"$$\begin{pmatrix} 1 & 2$$",
        r"$$\begin{pmatrix} 1 & 2 \end{bmatrix}$$",
        r"$$\boxed{x + 1$$",
        r"$$\begin{pmatrix}\end{pmatrix}$$",
        r"$$a \end{cases} b$$",
    )
    for bruto in malformados:
        p_bad, _ = renderizar_paginas(
            texto=bruto,
            glifos_dir=demo_dir,
            pauta=False,
            escala=0.65,
            seed=1,
            ritmo_humano=False,
            modo_escaneado=False,
        )
        assert len(p_bad) >= 1


def test_paridade_i18n_e_contratos_ui_nivel3() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    base_keys = set(dicts["pt-BR"].keys())
    required = (
        "write.latexSnippets",
        "write.latexSnippetsAria",
        "write.latexMatrix",
        "write.latexCases",
        "write.latexAligned",
        "write.latexBoxed",
    )
    for lang in ("pt-BR", "en", "es", "ru", "fr"):
        assert set(dicts[lang].keys()) == base_keys
        for k in required:
            val = dicts[lang].get(k)
            assert isinstance(val, str) and val.strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'type="file"' not in html.lower()
    assert 'id="select-latex-snippet"' in html
    for opt in ('value="matrix"', 'value="cases"', 'value="aligned"', 'value="boxed"'):
        assert opt in html

    editor_js = (ROOT_DIR / "ui" / "js" / "editor.js").read_text(encoding="utf-8")
    assert "latexSnippetSelect" in editor_js
    assert "\\begin{pmatrix}" in editor_js
    assert "\\begin{cases}" in editor_js
    assert "\\begin{aligned}" in editor_js
    assert "\\boxed{" in editor_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Promise.all" not in app_js
    assert "select-latex-snippet" in app_js


def test_lote3_tags_inline_em_blocos_latex_e_edge_cases(tmp_path: Path) -> None:
    from handwrite.renderer import _preparar_blocos_documento, _tokenizar_styled_chars

    hl_amarelo = (255, 241, 118)

    # 1. Tags inline dentro de \frac, \sqrt, matrizes, align/align*, \left...\right e multilinhas \\
    blocos_frac = _preparar_blocos_documento(r"$$\frac{[hl]a[/hl]}{b}$$", "#141414", latex=True)
    assert len(blocos_frac) == 1 and blocos_frac[0][0] == "equation"
    toks_frac = _tokenizar_styled_chars(blocos_frac[0][1], bloco=True, latex=True)
    assert len(toks_frac) == 1 and isinstance(toks_frac[0], FractionToken)
    assert toks_frac[0].numerador[0].highlight_rgb == hl_amarelo
    assert toks_frac[0].denominador[0].highlight_rgb is None

    blocos_sqrt = _preparar_blocos_documento(r"$$\sqrt{[hl]x+1[/hl]}$$", "#141414", latex=True)
    toks_sqrt = _tokenizar_styled_chars(blocos_sqrt[0][1], bloco=True, latex=True)
    assert len(toks_sqrt) == 1 and isinstance(toks_sqrt[0], SqrtToken)
    assert all(t.highlight_rgb == hl_amarelo for t in toks_sqrt[0].conteudo)

    for env in ("pmatrix", "bmatrix", "vmatrix", "Bmatrix", "matrix"):
        expr = rf"$$\begin{{{env}}}[hl]1[/hl] & 2 \\ 3 & 4\end{{{env}}}$$"
        bl = _preparar_blocos_documento(expr, "#141414", latex=True)
        assert len(bl) == 1 and bl[0][0] == "equation"
        toks = _tokenizar_styled_chars(bl[0][1], bloco=True, latex=True)
        assert len(toks) == 1 and isinstance(toks[0], MatrixToken)
        assert toks[0].ambiente == env
        assert toks[0].linhas[0][0][0].highlight_rgb == hl_amarelo
        assert toks[0].linhas[0][1][0].highlight_rgb is None

    for env in ("align", "align*"):
        expr = rf"$$\begin{{{env}}}[hl]x[/hl] &= 1 \\ y &= 2\end{{{env}}}$$"
        bl = _preparar_blocos_documento(expr, "#141414", latex=True)
        assert len(bl) == 1 and bl[0][0] == "equation"
        toks = _tokenizar_styled_chars(bl[0][1], bloco=True, latex=True)
        assert len(toks) == 1 and isinstance(toks[0], AlignedToken)
        assert toks[0].ambiente == env
        assert toks[0].linhas[0][0][0].highlight_rgb == hl_amarelo
        assert toks[0].linhas[1][0][0].highlight_rgb is None

    blocos_lr = _preparar_blocos_documento(
        r"$$\left([hl]\frac{a}{b}[/hl]\right)$$", "#141414", latex=True
    )
    toks_lr = _tokenizar_styled_chars(blocos_lr[0][1], bloco=True, latex=True)
    assert len(toks_lr) == 3
    assert isinstance(toks_lr[0], RenderToken) and toks_lr[0].char == "\uE001"
    assert toks_lr[0].highlight_rgb is None
    assert isinstance(toks_lr[1], FractionToken) and toks_lr[1].highlight_rgb == hl_amarelo
    assert isinstance(toks_lr[2], RenderToken) and toks_lr[2].char == "\uE002"
    assert toks_lr[2].highlight_rgb is None

    # Multilinhas com \\ fora de ambiente: tags parseadas ANTES do split (sem [hl]/[/hl] literais)
    blocos_ml = _preparar_blocos_documento(
        r"$$[hl]a = 1 \\ b = 2[/hl]$$", "#141414", latex=True
    )
    assert len(blocos_ml) == 2 and all(k == "equation" for k, _ in blocos_ml)
    for _, s_items in blocos_ml:
        txt = "".join(sc.char for sc in s_items)
        assert "[hl]" not in txt and "[/hl]" not in txt
        assert all(sc.style.highlight_rgb == hl_amarelo for sc in s_items)

    # Renderiza marca-texto interno em \frac e \sqrt
    glifos_dir = _criar_glifos_teste(
        tmp_path / "g_lote3",
        chars="abcdefghijklmnopqrstuvwxyz0123456789=-+()/[]{}|√",
    )
    p_hl, _ = renderizar_paginas(
        texto=r"$$\frac{[hl]a[/hl]}{b}$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=3,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_hl = np.asarray(p_hl[0].convert("RGB"), dtype=np.int16)
    hl_mask = (arr_hl[:, :, 0] > 215) & (arr_hl[:, :, 1] > 200) & (arr_hl[:, :, 2] < 185)
    assert int(np.count_nonzero(hl_mask)) > 150

    # 2. SqrtToken em sup/sub de bloco (2^{\sqrt{x}} e 2_{\sqrt{x}}) respeita rel_baseline_eq
    p_sup, _ = renderizar_paginas(
        texto=r"$$2^{\sqrt{x}}$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=3,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    p_sub, _ = renderizar_paginas(
        texto=r"$$2_{\sqrt{x}}$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.65,
        seed=3,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    ys_sup = np.where(_mascara_tinta(p_sup[0]).any(axis=1))[0]
    ys_sub = np.where(_mascara_tinta(p_sub[0]).any(axis=1))[0]
    assert int(ys_sup.min()) < int(ys_sub.min())
    assert int(ys_sup.max()) < int(ys_sub.max())

    # 3. Escala baixa (0.20) nao infla matriz acima do texto normal
    p_txt_low, _ = renderizar_paginas(
        texto="1",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.20,
        seed=1,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    p_mat_low, _ = renderizar_paginas(
        texto=r"$$\begin{matrix} 1 \end{matrix}$$",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.20,
        seed=1,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    ys_t = np.where(_mascara_tinta(p_txt_low[0]).any(axis=1))[0]
    ys_m = np.where(_mascara_tinta(p_mat_low[0]).any(axis=1))[0]
    assert int(ys_m.max() - ys_m.min()) <= int(ys_t.max() - ys_t.min()) + 2

    # 4. align/align* dentro de $...$ ou \(...\) nao e promovido a bloco separado
    blocos_in_d = _normalizar_segmentos_em_blocos(
        r"Texto $\begin{align*}a &= 1 \\ b &= 2\end{align*}$ fim",
        "#141414",
        latex=True,
    )
    assert len(blocos_in_d) == 1 and blocos_in_d[0][0] is False
    blocos_in_p = _normalizar_segmentos_em_blocos(
        r"Texto \(\begin{align}a &= 1 \\ b &= 2\end{align}\) fim",
        "#141414",
        latex=True,
    )
    assert len(blocos_in_p) == 1 and blocos_in_p[0][0] is False


def test_lote4_expoente_multicaractere_apos_elemento_alto(tmp_path: Path) -> None:
    glifos_dir = _criar_glifos_teste(
        tmp_path / "g_lote4_sup",
        chars="0123456789=-+()[]{}",
    )
    for expr in (
        [
            ("$$\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}^{", "#141414"),
            ("-", "#1D4ED8"),
            ("1", "#B91C1C"),
            ("}$$", "#141414"),
        ],
        [
            ("$$\\left(\\frac{1}{2}\\right)^{", "#141414"),
            ("2", "#1D4ED8"),
            ("0", "#B91C1C"),
            ("}$$", "#141414"),
        ],
    ):
        pags, aus = renderizar_paginas(
            segmentos=expr,
            glifos_dir=glifos_dir,
            pauta=False,
            escala=0.65,
            seed=4,
            ritmo_humano=False,
            modo_escaneado=False,
        )
        assert aus == []
        arr = np.asarray(pags[0].convert("RGB"), dtype=np.int16)
        blue_ys = np.where((arr[:, :, 2] > 150) & (arr[:, :, 0] < 90))[0]
        red_ys = np.where((arr[:, :, 0] > 150) & (arr[:, :, 2] < 90))[0]
        assert len(blue_ys) > 20 and len(red_ys) > 20
        assert abs(float(blue_ys.mean()) - float(red_ys.mean())) <= 4.0
        assert abs(int(blue_ys.min()) - int(red_ys.min())) <= 4
        pags[0].close()
