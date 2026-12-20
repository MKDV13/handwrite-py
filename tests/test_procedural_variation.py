"""Testes de micro-variacao procedural nos glifos (Bloco 2)."""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import renderizar_texto as cli_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.projects import load_project, save_project  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    ALPHA_GAIN_LUT,
    MICRO_VARIACAO_DEFAULT,
    _aplicar_micro_variacao_glifo,
    renderizar_paginas,
)


def _criar_perfil_uma_variacao(
    glifos_dir: Path,
    chars: str = "ao",
) -> Path:
    """Cria perfil sintetico com apenas 1 variacao por caractere."""
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}

    for ch in chars:
        arr = np.zeros((100, 80, 4), dtype=np.uint8)
        if ch == "√":
            alpha = np.zeros((100, 80), dtype=np.uint8)
            pts = np.array([[8, 56], [20, 50], [34, 84], [70, 12]], dtype=np.int32)
            cv2.polylines(alpha, [pts], False, 255, 6, lineType=cv2.LINE_AA)
            arr[:, :, 3] = alpha
            alinhamento = "base"
            bo = 80
        elif ch == "∫":
            alpha = np.zeros((100, 80), dtype=np.uint8)
            cv2.line(alpha, (40, 10), (40, 90), 255, 7, lineType=cv2.LINE_AA)
            arr[:, :, 3] = alpha
            alinhamento = "centro"
            bo = 50
        else:
            alpha = np.zeros((100, 80), dtype=np.uint8)
            cv2.ellipse(alpha, (38, 54), (18, 22), 0, 0, 360, 255, 6, lineType=cv2.LINE_AA)
            if ch == "a":
                cv2.line(alpha, (56, 32), (56, 76), 255, 6, lineType=cv2.LINE_AA)
            arr[:, :, 3] = alpha
            alinhamento = "base"
            bo = 76

        fname = f"U+{ord(ch):04X}_0.png"
        Image.fromarray(arr, mode="RGBA").save(glifos_dir / fname, format="PNG")
        meta_glifos[ch] = [
            {
                "variacao": 0,
                "unicode": f"U+{ord(ch):04X}",
                "arquivo": fname,
                "largura": 80,
                "altura": 100,
                "baseline_offset": bo,
                "alinhamento": alinhamento,
            }
        ]

    metadados = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(metadados, ensure_ascii=False), encoding="utf-8"
    )
    return glifos_dir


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
        r'^(\s*)(en|es|ru|fr)\s*:\s*\{',
        r'\1"\2": {',
        raw_obj,
        flags=re.MULTILINE,
    )
    normalized = re.sub(r",(\s*[}\]])", r"\1", normalized)
    return json.loads(normalized)


def _segmentar_glifos_horizontais(pagina: Image.Image) -> list[np.ndarray]:
    """Segmenta componentes de tinta separados por espacos em uma unica linha."""
    arr = np.array(pagina.convert("RGB"), dtype=np.int16)
    mask = arr.min(axis=2) < 200
    col_has_ink = mask.any(axis=0)
    xs = np.where(col_has_ink)[0]
    assert len(xs) > 0
    splits = np.where(np.diff(xs) > 6)[0] + 1
    grupos = np.split(xs, splits)

    recortes: list[np.ndarray] = []
    for g in grupos:
        x0, x1 = int(g[0]), int(g[-1]) + 1
        sub_mask = mask[:, x0:x1]
        ys = np.where(sub_mask.any(axis=1))[0]
        if len(ys) == 0:
            continue
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
        recortes.append(arr[y0:y1, x0:x1])
    return recortes


def test_determinismo_e_clamping(tmp_path: Path) -> None:
    glifos_dir = _criar_perfil_uma_variacao(tmp_path / "g_det", chars="ao")

    p1, aus1 = renderizar_paginas(
        texto="ao ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=42,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.7,
    )
    p2, aus2 = renderizar_paginas(
        texto="ao ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=42,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.7,
    )
    p_diff, _ = renderizar_paginas(
        texto="ao ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=99,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.7,
    )

    assert aus1 == [] and aus2 == []
    assert p1[0].tobytes() == p2[0].tobytes()
    assert p1[0].tobytes() != p_diff[0].tobytes()

    # Clamping em [0.0, 1.0]
    p_zero, _ = renderizar_paginas(
        texto="ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=17,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.0,
    )
    p_neg, _ = renderizar_paginas(
        texto="ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=17,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=-0.5,
    )
    p_one, _ = renderizar_paginas(
        texto="ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=17,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=1.0,
    )
    p_over, _ = renderizar_paginas(
        texto="ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=17,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=1.8,
    )
    assert p_neg[0].tobytes() == p_zero[0].tobytes()
    assert p_over[0].tobytes() == p_one[0].tobytes()

    for bad_val in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="micro_variacao"):
            renderizar_paginas(
                texto="a",
                glifos_dir=glifos_dir,
                micro_variacao=bad_val,
            )


def test_neutralidade_quando_desligado(tmp_path: Path) -> None:
    glifos_dir = _criar_perfil_uma_variacao(tmp_path / "g_neutro", chars="ao")

    # Com ritmo_humano=False, micro_variacao deve ser completamente inerte
    p_r0_m0, _ = renderizar_paginas(
        texto="ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=123,
        ritmo_humano=False,
        modo_escaneado=False,
        micro_variacao=0.0,
    )
    p_r0_m05, _ = renderizar_paginas(
        texto="ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=123,
        ritmo_humano=False,
        modo_escaneado=False,
        micro_variacao=0.5,
    )
    p_r0_m1, _ = renderizar_paginas(
        texto="ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=123,
        ritmo_humano=False,
        modo_escaneado=False,
        micro_variacao=1.0,
    )
    assert p_r0_m0[0].tobytes() == p_r0_m05[0].tobytes()
    assert p_r0_m0[0].tobytes() == p_r0_m1[0].tobytes()

    # Com ritmo_humano=True, micro_variacao=0.0 vs 0.8 deve produzir diferenca real
    p_r1_m0, _ = renderizar_paginas(
        texto="ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=123,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.0,
    )
    p_r1_m08, _ = renderizar_paginas(
        texto="ao ao ao",
        glifos_dir=glifos_dir,
        escala=0.6,
        seed=123,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.8,
    )
    assert p_r1_m0[0].tobytes() != p_r1_m08[0].tobytes()


def test_variacao_efetiva_com_uma_variacao_e_preservacao_alfa_baseline() -> None:
    # Testa helper direto em glifo sintetico com fundo transparente
    arr = np.zeros((100, 80), dtype=np.uint8)
    cv2.ellipse(arr, (40, 50), (18, 22), 0, 0, 360, 255, 6, lineType=cv2.LINE_AA)
    alpha_orig = Image.fromarray(arr, mode="L")

    def _lut_fn(pressao: float) -> list[int]:
        fator = max(0.70, min(1.0, pressao))
        return [int(round(v * fator)) for v in ALPHA_GAIN_LUT]

    rng = random.Random(2026)
    max_alphas: list[int] = []
    shift_ys: list[float] = []
    sizes: list[tuple[int, int]] = []
    for _ in range(12):
        warped, sw, sh, sx, sy = _aplicar_micro_variacao_glifo(
            alpha_orig,
            escala_tok=0.7,
            baseline_offset_orig=76.0,
            pressao=1.0,
            intensidade=1.0,
            rng=rng,
            lut_fn=_lut_fn,
            alinhar_centro=False,
            base_angle=0.0,
        )
        assert sw > 0 and sh > 0
        assert warped.width > 0 and warped.height > 0
        assert warped.mode == "L"
        w_arr = np.asarray(warped)
        # Cantos permanecem 100% transparentes (sem cortar bordas)
        assert int(w_arr[0, 0]) == 0
        assert int(w_arr[0, -1]) == 0
        assert int(w_arr[-1, 0]) == 0
        assert int(w_arr[-1, -1]) == 0
        assert 215 <= int(w_arr.max()) <= 255
        max_alphas.append(int(w_arr.max()))
        shift_ys.append(sy)
        sizes.append(warped.size)

        # Baseline proporcional sem flutuar/afundar
        rel_bo = 76.0 * (sh / 100.0)
        assert abs(sy - rel_bo) < 10.0

    # Deve haver variacao real em opacidade e dimensoes entre amostras
    assert len(set(max_alphas)) >= 2
    assert len(set(sizes)) >= 2


def test_ocorrencias_consecutivas_mesmo_caractere_distintas(tmp_path: Path) -> None:
    glifos_dir = _criar_perfil_uma_variacao(tmp_path / "g_single", chars="a")
    pags, aus = renderizar_paginas(
        texto="a a a a a",
        glifos_dir=glifos_dir,
        pauta=False,
        cor="#141414",
        escala=0.7,
        espacamento=1.0,
        seed=55,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=1.0,
    )
    assert aus == []
    ocorrencias = _segmentar_glifos_horizontais(pags[0])
    assert len(ocorrencias) == 5

    # Ao menos um par consecutivo deve diferir (em forma ou intensidade de pixels)
    pares_distintos = 0
    for g1, g2 in zip(ocorrencias, ocorrencias[1:]):
        if g1.shape != g2.shape or not np.array_equal(g1, g2):
            pares_distintos += 1
    assert pares_distintos >= 3


def test_retrocompatibilidade_hwpy_bridge_cli_latex_e_i18n(tmp_path: Path) -> None:
    # 1. Retrocompatibilidade .hwpy sem micro_variacao -> fallback 0.5
    legacy_hwpy = tmp_path / "legacy.hwpy"
    legacy_hwpy.write_text(
        json.dumps({"schema_version": "1.0", "segments": [["teste", "#141414"]]}),
        encoding="utf-8",
    )
    loaded_legacy = load_project(legacy_hwpy)
    assert loaded_legacy["micro_variacao"] == pytest.approx(MICRO_VARIACAO_DEFAULT)

    proj_saved = save_project(
        tmp_path / "novo.hwpy",
        {"segments": [["teste", "#141414"]], "micro_variacao": 0.75},
    )
    assert load_project(proj_saved)["micro_variacao"] == pytest.approx(0.75)

    proj_clamped = save_project(
        tmp_path / "clamped.hwpy",
        {"segments": [["teste", "#141414"]], "micro_variacao": 2.4},
    )
    assert load_project(proj_clamped)["micro_variacao"] == pytest.approx(1.0)

    proj_neg = save_project(
        tmp_path / "neg.hwpy",
        {"segments": [["teste", "#141414"]], "micro_variacao": -0.3},
    )
    assert load_project(proj_neg)["micro_variacao"] == pytest.approx(0.0)

    # 2. Bridge (get_initial_state, render_preview, export_pdf)
    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    bridge = HandwriteBridge(base_dir=ROOT_DIR)
    init_state = bridge.get_initial_state()
    assert init_state["ok"] is True
    assert init_state["defaults"]["micro_variacao"] == pytest.approx(0.5)

    payload_a = {
        "profile": str(demo_dir),
        "segments": [["Teste de micro-variação.", "#141414"]],
        "pauta": True,
        "pauta_mm": 7.0,
        "ritmo_humano": True,
        "micro_variacao": 0.85,
        "modo_escaneado": False,
        "seed": 77,
    }
    prev_a1 = bridge.render_preview(payload_a)
    prev_a2 = bridge.render_preview(payload_a)
    assert prev_a1["ok"] is True and prev_a2["ok"] is True
    assert prev_a1["pages"][0] == prev_a2["pages"][0]

    prev_zero = bridge.render_preview({**payload_a, "micro_variacao": 0.0})
    assert prev_zero["ok"] is True
    assert prev_zero["pages"][0] != prev_a1["pages"][0]

    pdf_bridge = tmp_path / "bridge_micro.pdf"
    exp_res = bridge.export_pdf(payload_a, output_path=str(pdf_bridge))
    assert exp_res["ok"] is True
    assert pdf_bridge.is_file() and pdf_bridge.read_bytes().startswith(b"%PDF")

    # 3. CLI --micro-variacao
    txt_cli = tmp_path / "cli_input.txt"
    txt_cli.write_text("aa bb cc dd ee\n", encoding="utf-8")
    out_0 = tmp_path / "cli_0.png"
    out_09 = tmp_path / "cli_09.png"
    assert (
        cli_mod.main(
            [
                "--texto",
                str(txt_cli),
                "--glifos",
                str(demo_dir),
                "--saida",
                str(out_0),
                "--seed",
                "31",
                "--micro-variacao",
                "0.0",
            ]
        )
        == 0
    )
    assert (
        cli_mod.main(
            [
                "--texto",
                str(txt_cli),
                "--glifos",
                str(demo_dir),
                "--saida",
                str(out_09),
                "--seed",
                "31",
                "--micro-variacao",
                "0.9",
            ]
        )
        == 0
    )
    assert out_0.is_file() and out_09.is_file()
    assert out_0.with_suffix(".pdf").is_file()
    assert out_09.with_suffix(".pdf").is_file()
    with Image.open(out_0) as im0, Image.open(out_09) as im09:
        assert im0.tobytes() != im09.tobytes()

    # 4. LaTeX (\frac, \sqrt, \int) com micro_variacao=1.0 sem erro nem ausentes
    latex_txt = (
        r"Integral inline: $\int_0^1 \sqrt{x} dx$ e $\frac{a}{b}$."
        "\n"
        r"$$ \int_a^b \frac{\sqrt{x + 1}}{x^2 + 1} \, dx = \sqrt{\frac{a}{b}} $$"
    )
    pags_latex, aus_latex = renderizar_paginas(
        texto=latex_txt,
        glifos_dir=demo_dir,
        pauta=True,
        pauta_mm=7.0,
        cor="#1D4ED8",
        escala=0.68,
        seed=42,
        latex=True,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=1.0,
    )
    assert aus_latex == []
    assert len(pags_latex) == 1
    arr_latex = np.array(pags_latex[0].convert("RGB"), dtype=np.int16)
    dist_azul = np.abs(arr_latex - np.array([29, 78, 216], dtype=np.int16)).max(axis=2)
    assert int(np.count_nonzero(dist_azul <= 40)) > 1000

    # 5. Paridade i18n e elementos da UI
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(langs)
    base_keys = set(dicts["pt-BR"].keys())
    for lang in langs:
        assert set(dicts[lang].keys()) == base_keys
        for k in ("write.microVariationLabel", "write.microVariationHint"):
            val = dicts[lang].get(k)
            assert isinstance(val, str) and val.strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="micro-variation-control"' in html
    assert 'id="slider-micro-variation"' in html
    assert 'id="val-micro-variation"' in html
    assert "write.microVariationLabel" in html
    assert "write.microVariationHint" in html

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "micro_variacao" in app_js
    assert "slider-micro-variation" in app_js
    assert "syncMicroVariationUI" in app_js


def test_lote4_paridade_escaneado_continuo_max_paginas(tmp_path: Path) -> None:
    glifos_dir = _criar_perfil_uma_variacao(tmp_path / "g_scan_par", chars="ao")
    texto = "\n".join(["ao ao ao"] * 120)

    pags_trunc, _ = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.72,
        seed=2026,
        max_paginas=3,
        ritmo_humano=True,
        modo_escaneado=True,
    )
    pags_full, _ = renderizar_paginas(
        texto=texto,
        glifos_dir=glifos_dir,
        pauta=True,
        escala=0.72,
        seed=2026,
        max_paginas=None,
        ritmo_humano=True,
        modo_escaneado=True,
    )
    assert len(pags_trunc) == 3
    assert len(pags_full) > 3
    for i in range(3):
        assert np.array_equal(np.asarray(pags_trunc[i]), np.asarray(pags_full[i]))
    for pg in pags_trunc + pags_full:
        pg.close()
