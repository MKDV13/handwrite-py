"""Testes unitarios e de integracao das correcoes do Lote 2 da auditoria do handwrite-py."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np
from pypdf import PdfReader
import pytest
from PIL import Image

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge, PREVIEW_DEFAULT_MAX_PAGES  # noqa: E402
from handwrite.latex import (  # noqa: E402
    RenderToken,
    SqrtToken,
    TallOpToken,
    tokenizar_latex_paragrafo,
)
from handwrite.paper import _carregar_fundo_personalizado  # noqa: E402
from handwrite.profiles import create_profile, list_glyphs  # noqa: E402
from handwrite.projects import limpar_texto_ia  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    _normalizar_segmentos_em_blocos,
    renderizar_paginas,
    renderizar_texto,
)
from handwrite.scanner import _finalizar_pagina_escaneada  # noqa: E402
from handwrite.sheets import CARACTERES_ES, CARACTERES_RU  # noqa: E402


def _criar_glifos_teste(glifos_dir: Path, chars: str, can_size: tuple[int, int] = (2480, 3508)) -> None:
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}
    for ch in dict.fromkeys(chars):
        arr = np.zeros((80, 60, 4), dtype=np.uint8)
        arr[16:64, 14:46, 3] = 240
        fname = f"U+{ord(ch):04X}_0.png"
        Image.fromarray(arr, mode="RGBA").save(glifos_dir / fname, format="PNG")
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 60,
                "altura": 80,
                "baseline_offset": 62.0,
                "alinhamento": "centro" if ch in ("∫", "\uE001") else "base",
            }
        ]
    meta = {
        "canonical_size_px": [can_size[0], can_size[1]],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _tok_text(itens) -> str:
    return "".join(t.char for t in itens if isinstance(t, RenderToken))


def test_render_preview_ignora_variacao_png_corrompida(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    glifos_dir = tmp_path / "perfis" / "perfil_corrompido"
    _criar_glifos_teste(glifos_dir, "az")
    meta_path = glifos_dir / "metadados.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    corrupt_path = glifos_dir / "U+007A_0.png"
    corrupt_path.write_bytes(b"CORRUPT")

    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    payload = {
        "profile": str(glifos_dir),
        "ritmo_humano": False,
        "modo_escaneado": False,
    }
    rendered_without_corrupt_char = bridge.render_preview(
        {**payload, "texto": "a"}
    )
    assert rendered_without_corrupt_char["ok"] is True, rendered_without_corrupt_char

    rendered_missing = bridge.render_preview({**payload, "texto": "z"})
    assert rendered_missing["ok"] is True
    assert "z" in rendered_missing["ausentes"]
    assert str(corrupt_path) in caplog.text

    valid_alternative = "U+007A_1.png"
    Image.new("RGBA", (60, 80), (0, 0, 0, 255)).save(
        glifos_dir / valid_alternative, format="PNG"
    )
    meta["glifos"]["z"].append(
        {
            "arquivo": valid_alternative,
            "largura": 60,
            "altura": 80,
            "baseline_offset": 62.0,
            "alinhamento": "base",
        }
    )
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    rendered_with_alternative = bridge.render_preview({**payload, "texto": "z"})
    assert rendered_with_alternative["ok"] is True
    assert "z" not in rendered_with_alternative["ausentes"]


def test_latex_sqrt_indice_opcional_e_limite_tallop(tmp_path: Path) -> None:
    rgb = (0, 0, 0)
    toks_root = tokenizar_latex_paragrafo([(c, rgb) for c in r"$\sqrt[3]{x + 1}$"], bloco=False)
    sqrts = [t for t in toks_root if isinstance(t, SqrtToken)]
    assert len(sqrts) == 1
    assert _tok_text(sqrts[0].indice) == "3"
    assert _tok_text(sqrts[0].conteudo) == "x + 1"

    toks_int = tokenizar_latex_paragrafo(
        [(c, rgb) for c in r"\int_0^{\sqrt{2}} x\,dx"],
        bloco=True,
    )
    talls = [t for t in toks_int if isinstance(t, TallOpToken)]
    assert len(talls) == 1
    assert any(isinstance(item, SqrtToken) for item in talls[0].sup)
    sup_sqrt = next(item for item in talls[0].sup if isinstance(item, SqrtToken))
    assert _tok_text(sup_sqrt.conteudo) == "2"

    # Renderiza ambos sem erro e produz pixels de tinta
    glifos_dir = tmp_path / "g_sqrt"
    _criar_glifos_teste(glifos_dir, "∫02x+13d√")
    pags, aus = renderizar_paginas(
        texto=r"$$ \int_0^{\sqrt{2}} x\,dx + \sqrt[3]{x + 1} $$",
        glifos_dir=glifos_dir,
        escala=0.55,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus == []
    assert len(pags) == 1
    arr = np.asarray(pags[0].convert("RGB"))
    assert int(np.count_nonzero(arr.min(axis=2) < 160)) > 200


def test_latex_prosa_vs_matematica_e_barra_dupla() -> None:
    rgb = (0, 0, 0)

    # Moeda e $ sem fechar nao viram modo matematico
    for frase in ("R$ 50,00", "R$ 50,00 e R$ 30,00", "custo $50 sem fechar"):
        toks = tokenizar_latex_paragrafo([(c, rgb) for c in frase], bloco=False)
        assert _tok_text(toks) == frase

    # Underscore e chaves em prosa nao viram subscrito nem sao removidos
    toks_arq = tokenizar_latex_paragrafo([(c, rgb) for c in "arquivo_teste_1"], bloco=False)
    assert _tok_text(toks_arq) == "arquivo_teste_1"
    assert all(isinstance(t, RenderToken) and t.modo == "normal" for t in toks_arq)

    toks_chaves = tokenizar_latex_paragrafo([(c, rgb) for c in "{texto}"], bloco=False)
    assert _tok_text(toks_chaves) == "{texto}"

    # \vec{a\\} + b nao deve engolir o '}' nem estender vetor ate 'b'
    toks_vec = tokenizar_latex_paragrafo([(c, rgb) for c in r"\vec{a\\} + b"], bloco=False)
    render_vec = [t for t in toks_vec if isinstance(t, RenderToken)]
    assert "".join(t.char for t in render_vec) == "a + b"
    assert render_vec[0].vetor is True
    assert render_vec[-1].vetor is False

    # \\ dentro de bloco $$ divide em multiplas linhas de bloco
    blocos = _normalizar_segmentos_em_blocos(r"$$ a = 1 \\ b = 2 $$", "#141414", latex=True)
    assert len(blocos) == 2
    assert all(eh_bloco for eh_bloco, _ in blocos)
    assert "".join(c for c, _ in blocos[0][1]) == "a = 1"
    assert "".join(c for c, _ in blocos[1][1]) == "b = 2"


def test_limpar_texto_ia_lote2_idiomas_e_preservar_latex() -> None:
    # 1. preservar_latex=True protege blocos com +, > e [x](y)
    bruto_math = (
        "### **Lista**\n"
        "  * subitem\n"
        "\t+ outro sub\n"
        "$$\n+ a + b\n> 0\n$$\n"
        "Função $f[x](y)$ e $a * b * c$."
    )
    limpo_pres = limpar_texto_ia(bruto_math, preservar_latex=True, idioma="pt")
    assert "  - subitem\n\t- outro sub" in limpo_pres
    assert "$$\n+ a + b\n> 0\n$$" in limpo_pres
    assert "$f[x](y)$" in limpo_pres
    assert "$a * b * c$" in limpo_pres

    # 2. preservar_latex=False limpa comandos extras e preserva R$
    bruto_clean = (
        r"Preço: R$ 50,00. Cálculo: \(\textbf{x} = \dfrac{1}{2} + \tfrac{3}{4} + \sqrt{9}\)\quad e \, fim."
        "\n\\[ \\sqrt[3]{27} \\]"
    )
    limpo_sem = limpar_texto_ia(bruto_clean, preservar_latex=False, idioma="pt")
    assert "R$ 50,00" in limpo_sem
    assert "x = 1/2 + 3/4 + sqrt(9)" in limpo_sem
    assert "sqrt[3](27)" in limpo_sem
    assert r"\(" not in limpo_sem and r"\[" not in limpo_sem

    # 3. Mapas de achatamento nos 4 idiomas
    assert limpar_texto_ia("1º e 2ª № 5 — ö", preservar_latex=False, idioma="pt") == "1º e 2ª No. 5 - o"
    assert limpar_texto_ia("ação 1º 2ª № 7", preservar_latex=False, idioma="en") == "acao 1o 2a No. 7"
    assert limpar_texto_ia("¿Niño? 1º 2ª № çãêô", preservar_latex=False, idioma="es") == "¿Niño? 1º 2ª No. caeo"
    assert limpar_texto_ia("Привет № 10 — ёлка", preservar_latex=False, idioma="ru") == "Привет # 10 - ёлка"


def test_renderer_pauta_extrema_espacamento_recuo_e_ausente_legivel(tmp_path: Path) -> None:
    glifos_dir = tmp_path / "g_rend"
    _criar_glifos_teste(glifos_dir, "ab")

    # espacamento <= 0 rejeitado
    with pytest.raises(ValueError, match="espacamento"):
        renderizar_paginas(texto="ab", glifos_dir=glifos_dir, espacamento=0.0)
    with pytest.raises(ValueError, match="espacamento"):
        renderizar_paginas(texto="ab", glifos_dir=glifos_dir, espacamento=-0.5)

    # pauta_mm extremo (> area util, < altura da pagina) nao deve gerar pagina 1 em branco
    pags_ext, _ = renderizar_paginas(
        texto="ab\nab",
        glifos_dir=glifos_dir,
        pauta=True,
        pauta_mm=350.0,
        escala=0.5,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert len(pags_ext) == 2
    arr_ext = np.asarray(pags_ext[0].convert("RGB"))
    assert int(np.count_nonzero(arr_ext.min(axis=2) < 160)) > 50

    # Recuo excessivo nao ultrapassa 0.5 * usable_w (desenhado)
    pags_rec, _ = renderizar_paginas(
        texto=("\t" * 20) + "ab",
        glifos_dir=glifos_dir,
        pauta=False,
        escala=0.5,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_rec = np.asarray(pags_rec[0].convert("RGB"))
    cols = np.where((arr_rec.min(axis=2) < 160).any(axis=0))[0]
    assert len(cols) > 0
    # Margem esquerda (~295) + 0.5 * usable_w (~974) + folga < 1400
    assert int(cols.min()) < 1400

    # Ausente PUA registra fallback_char '(' em vez de '\uE001'
    with pytest.warns(UserWarning):
        _, aus = renderizar_paginas(
            texto=r"$$ \left( \frac{a}{b} \right) $$",
            glifos_dir=glifos_dir,
            escala=0.5,
            ritmo_humano=False,
            modo_escaneado=False,
        )
    assert "(" in aus
    assert ")" in aus
    assert "\uE001" not in aus
    assert "\uE002" not in aus


def test_pagina_nao_a4_e_scanner_altura_acima_32767(tmp_path: Path) -> None:
    # Fundo nao-A4 (1000 x 1000 quadrado) deve preservar proporcao
    fundo_sq = tmp_path / "quadrado.png"
    Image.new("RGB", (1000, 1000), (255, 255, 255)).save(fundo_sq)
    fundo_img, baselines, x_esq, x_dir = _carregar_fundo_personalizado(fundo_sq, 2480, 3508)
    assert fundo_img.size == (2480, 2480)
    assert len(baselines) >= 5
    assert 0 < x_esq < x_dir < 2480

    glifos_dir = tmp_path / "g_nona4"
    _criar_glifos_teste(glifos_dir, "ab")
    pdf_out = tmp_path / "nona4.pdf"
    res = renderizar_texto(
        segmentos=[("ab ab", "#141414")],
        glifos_dir=glifos_dir,
        saida_path=pdf_out,
        fundo_personalizado=fundo_sq,
        ritmo_humano=False,
        modo_escaneado=True,
        seed=7,
    )
    assert Path(res["pngs"][0]).is_file()
    with Image.open(res["pngs"][0]) as im_out:
        assert im_out.size == (2480, 2480)
    page = PdfReader(str(pdf_out)).pages[0]
    assert abs((float(page.mediabox.width) / float(page.mediabox.height)) - 1.0) < 0.02

    # scanner.py com altura > 32767 px nao falha por limite SHRT_MAX do OpenCV
    camada = Image.new("RGBA", (16, 32800), (0, 0, 0, 0))
    out_scan = _finalizar_pagina_escaneada(
        camada,
        pauta=True,
        first_baseline_y=100.0,
        line_height_px=200.0,
        can_w=16,
        can_h=32800,
        rng=random.Random(1),
    )
    assert out_scan.size == (16, 32800)


def test_repertorios_es_ru_ausentes_labels_e_bridge(tmp_path: Path) -> None:
    for sym in ("ª", "º", "&", "#", "*", "@"):
        assert sym in CARACTERES_ES
    for sym in ("&", "#", "*", "@"):
        assert sym in CARACTERES_RU

    # list_glyphs inclui ausentes_labels legiveis para PUA e \u20d7
    perfil = create_profile(tmp_path, "Teste Labels")
    inspecao = list_glyphs(Path(perfil["caminho"]))
    assert inspecao["ausentes_labels"]["\uE001"] == "2L ("
    assert inspecao["ausentes_labels"]["\u20d7"] == "vec →"

    # Bridge prioriza _base_dir sobre CWD e aplica limite de paginas na previa
    (tmp_path / "perfis").mkdir(exist_ok=True)
    perfil_local = create_profile(tmp_path, "meu_perfil")
    _criar_glifos_teste(Path(perfil_local["caminho"]), "ab")
    bridge = HandwriteBridge(base_dir=tmp_path)
    resolved = bridge._resolve_profile_dir("meu_perfil")
    assert resolved == Path(perfil_local["caminho"]).resolve()

    texto_grande = "\n".join(["ab"] * 45)
    prev = bridge.render_preview(
        {
            "profile": "meu_perfil",
            "texto": texto_grande,
            "max_paginas": 1,
            "modo_escaneado": False,
            "ritmo_humano": False,
        }
    )
    assert prev["ok"] is True
    assert prev["num_pages"] == 1
    assert prev["truncated"] is True

    prev_default = bridge.render_preview(
        {
            "profile": "meu_perfil",
            "texto": "\n".join(["ab"] * 400),
            "modo_escaneado": False,
            "ritmo_humano": False,
        }
    )
    assert prev_default["ok"] is True
    assert prev_default["num_pages"] == PREVIEW_DEFAULT_MAX_PAGES
    assert prev_default["truncated"] is True


def test_contratos_ui_e_build_lote2() -> None:
    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'e.code === "KeyS"' in app_js
    assert "!e.shiftKey" in app_js
    assert "isSavingProject" in app_js
    assert "previewRequestId" in app_js
    assert "activeConfirmResolve" in app_js
    assert "preview.fitToViewport()" in app_js
    assert "sheets.refreshLabels()" in app_js

    editor_js = (ROOT_DIR / "ui" / "js" / "editor.js").read_text(encoding="utf-8")
    assert 'e.code === "KeyZ"' in editor_js
    assert 'e.code === "KeyY"' in editor_js
    assert "clearTimeout(inputDebounceTimer)" in editor_js

    sheets_js = (ROOT_DIR / "ui" / "js" / "sheets.js").read_text(encoding="utf-8")
    assert "sortScanFilesNaturally" in sheets_js
    assert "refreshLabels" in sheets_js
    assert "catch (err)" in sheets_js

    inspector_js = (ROOT_DIR / "ui" / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "glyphsRequestId" in inspector_js
    assert "getMissingLabel" in inspector_js
    assert "onNewProfileEscape" in inspector_js

    preview_js = (ROOT_DIR / "ui" / "js" / "preview.js").read_text(encoding="utf-8")
    assert "prevBtn.disabled = true" in preview_js
    assert "nextBtn.disabled = true" in preview_js

    i18n_js = (ROOT_DIR / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert '"common.open"' not in i18n_js
    assert '"sheets.typeText"' not in i18n_js
    assert "data-i18n-title" in i18n_js
    assert "data-i18n-aria-label" in i18n_js
    assert "data-i18n-alt" in i18n_js
    assert "translated === key ? canonicalKey : translated" in i18n_js

    index_html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'data-i18n-title="preview.prevPage"' in index_html
    assert 'data-i18n-title="preview.nextPage"' in index_html
    assert 'data-i18n-alt="preview.imgAlt"' in index_html
    assert 'data-i18n-aria-label="topbar.langAria"' in index_html

    spec_text = (ROOT_DIR / "HandwritePy.spec").read_text(encoding="utf-8")
    assert "upx=False" in spec_text
    bat_text = (ROOT_DIR / "build_exe.bat").read_text(encoding="utf-8")
    assert "HandwritePy.spec" in bat_text


def test_contratos_ui_e_i18n_lote5() -> None:
    import re

    ui_js_files = sorted((ROOT_DIR / "ui" / "js").glob("*.js"))
    assert ui_js_files

    forbidden_js_patterns = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
    )
    for js_file in ui_js_files:
        text = js_file.read_text(encoding="utf-8")
        for pat in forbidden_js_patterns:
            assert pat not in text, f"Padrao proibido {pat!r} encontrado em {js_file.name}"
        assert 'type="file"' not in text.lower(), f'input file encontrado em {js_file.name}'

    index_html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    for pat in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", 'type="file"'):
        assert pat.lower() not in index_html.lower()
    assert re.search(r"\bon[a-z]+\s*=", index_html, flags=re.IGNORECASE) is None
    assert 'data-i18n-aria-label="write.figuresStripAria"' in index_html
    assert 'data-i18n-title="write.figuresStripAria"' in index_html
    assert 'data-i18n-placeholder="regions.autoPlaceholder"' in index_html
    assert 'data-i18n-title="regions.scaleOverrideTitle"' in index_html
    assert 'data-i18n-title="regions.lineMmOverrideTitle"' in index_html

    # Paridade estrita de chaves e placeholders nos 5 idiomas de i18n.js
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    assert all("sheets.needLayout" not in dictionary for dictionary in dicts.values())
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)

    base_dict = dicts["pt-BR"]
    base_keys = set(base_dict.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    required_lote5_keys = (
        "write.figuresStripAria",
        "write.latexCasesIf",
        "regions.autoPlaceholder",
        "regions.scaleOverrideTitle",
        "regions.lineMmOverrideTitle",
        "regions.needSelectedRegion",
        "modals.unsavedTitle",
        "modals.unsavedOpenProjectMessage",
        "toast.initError",
        "dnd.readFileError",
    )
    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys
        for k in required_lote5_keys:
            assert k in lang_dict and lang_dict[k].strip() != ""
        for k, v in lang_dict.items():
            assert set(placeholder_re.findall(v)) == set(placeholder_re.findall(base_dict[k]))

    # Travas criticas em app.js
    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'state.activeView === "write" && state.writeMode === "pdf_regions"' in app_js
    assert "function isAnyModalOpen()" in app_js
    assert "await digitalCapture.reloadQueue(" in app_js
    assert "confirmDiscardUnsavedChanges" in app_js
    assert 'document.getElementById("input-hex")?.addEventListener(' in app_js
    assert 'document.getElementById("btn-clear-colors")?.addEventListener(' in app_js
    assert 'state.writeMode !== "continuous"' in app_js
    assert "invalidateContinuousPreview()" in app_js
    assert '"Falha ao inicializar."' not in app_js
    assert "Falha ao ler ${file.name}" not in app_js
    assert "isRegions ? regionsData.pdf_document : regionsData.pdf_document" not in app_js

    # Travas criticas em pdf_regions.js
    pdf_regions_js = (ROOT_DIR / "ui" / "js" / "pdf_regions.js").read_text(encoding="utf-8")
    assert "if (hasOpenModal()) return;" in pdf_regions_js
    assert "renderSeq += 1;" in pdf_regions_js
    assert "nextRegionSeq = 1;" in pdf_regions_js
    assert "nextLabelSeq = 1;" in pdf_regions_js
    assert "forceSyncInputs" in pdf_regions_js
    assert "function clearColors()" in pdf_regions_js
    assert "function insertBlockSnippet(" in pdf_regions_js
    assert 't("write.latexCasesIf")' in pdf_regions_js
    assert r"\text{se }" not in pdf_regions_js

    # Travas criticas em digital_pad.js
    digital_pad_js = (ROOT_DIR / "ui" / "js" / "digital_pad.js").read_text(encoding="utf-8")
    assert "blurActivePadControl()" in digital_pad_js
    assert "active.blur?.()" in digital_pad_js
    assert "DIGITAL_MATH_SET" in digital_pad_js
    assert "MATH_FALLBACK_NAMES" in digital_pad_js
    assert digital_pad_js.index("isGreek") < digital_pad_js.index("digital.hint.latinUpper")
    assert "formatHintText(\n      modalState.hintKey,\n      modalState.mathName\n    )" in digital_pad_js

    # Travas criticas em editor.js
    editor_js = (ROOT_DIR / "ui" / "js" / "editor.js").read_text(encoding="utf-8")
    assert "prev.activeTypingColor === snap.activeTypingColor" in editor_js
    assert "activeTypingColor: DEFAULT_COLOR" in editor_js
    assert "if (!isActive()) return;" in editor_js
    assert 't("write.latexCasesIf")' in editor_js
    assert r"\text{se }" not in editor_js

    # Travas criticas em preview.js e inspector.js
    preview_js = (ROOT_DIR / "ui" / "js" / "preview.js").read_text(encoding="utf-8")
    assert "} else if (forceFit) {" in preview_js
    assert "emptyKey" in preview_js
    assert 'window.addEventListener("blur", finishPan);' in preview_js

    inspector_js = (ROOT_DIR / "ui" / "js" / "inspector.js").read_text(encoding="utf-8")
    assert "await callback?.(res.profile);" in inspector_js

    # Travas criticas de CSS responsivo/overflow
    css = (ROOT_DIR / "ui" / "styles" / "app.css").read_text(encoding="utf-8")
    assert "max-height: calc(100vh - 32px);" in css
    assert ".path-picker-row .select" in css
    assert "@media (max-width: 1200px)" in css
    assert re.search(r"\.preview-zoom\s*\{[^}]*flex-wrap:\s*wrap;", css) is not None
    assert re.search(r"\.panel-header\s*\{[^}]*flex-wrap:\s*wrap;", css) is not None
    assert re.search(r"\.glyph-card-header\s*\{[^}]*flex-wrap:\s*wrap;", css) is not None

