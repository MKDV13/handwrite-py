"""Testes dedicados do Lote 2C: motor NumPy/OpenCV (A2-08) e scanner SIMD (A2-09)."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import renderer as renderer_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import (  # noqa: E402
    PAGE_H_PX,
    PAGE_W_PX,
    limpar_caches_papel,
    mm_to_pt,
)
from handwrite.renderer import (  # noqa: E402
    ALPHA_GAIN_LUT,
    PREVIEW_CONTINUOUS_DPI,
    _ALPHA_GAIN_LUT_NP,
    _carregar_glifos,
    _fechar_cache_glifos,
    limpar_cache_glifos,
    renderizar_lista_pdf_regioes,
    renderizar_paginas,
)
from handwrite.renderer_compose import (  # noqa: E402
    _PageBuffer,
    _compor_glifo_em_buffer,
    _compor_multiply_em_buffer,
)
from handwrite.renderer_items import (  # noqa: E402
    RenderItemContext,
    _GlyphAlphaOp,
    _lut_pressao,
    _lut_pressao_np,
    _warp_glifo_alpha_u8,
)
from handwrite.scanner import (  # noqa: E402
    _finalizar_pagina_escaneada,
    _finalizar_tinta_escaneada,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_sample_pdf(path: Path, num_pages: int = 1) -> Path:
    c = Canvas(str(path), pagesize=(mm_to_pt(210.0), mm_to_pt(297.0)))
    for idx in range(num_pages):
        c.setFillColorRGB(0.08, 0.08, 0.08)
        c.setFont("Helvetica", 14)
        c.drawString(48, mm_to_pt(270.0), f"Lote 2C Page {idx + 1}")
        c.showPage()
    c.save()
    return path


def _make_glyph_alpha(size: tuple[int, int] = (80, 100)) -> np.ndarray:
    w, h = size
    arr = np.zeros((h, w), dtype=np.uint8)
    cv2.ellipse(arr, (w // 2, h // 2), (w // 4, h // 4), 0, 0, 360, 255, 6, lineType=cv2.LINE_AA)
    return arr


def _make_minimal_item_ctx() -> RenderItemContext:
    return RenderItemContext(
        cache={},
        rng=random.Random(1),
        ultimo_var_por_char={},
        ausentes=set(),
        ausentes_avisados=set(),
        luts_pressao={},
        ALPHA_GAIN_LUT=ALPHA_GAIN_LUT,
        micro_eff=0.5,
        ritmo_humano=True,
        jitter_factor=1.0,
        escala=0.6,
        space_w=10.0,
        fallback_w=12.0,
        base_tracking=2.0,
        recuo_tab_px=40.0,
        cell_height_px=195.0,
        line_height_px=108.0,
        glyph_line_ref_px=179.4,
        dpi_scale=1.0,
        _FATOR_ATENUACAO_LATEX=renderer_mod._FATOR_ATENUACAO_LATEX,
        _CHARS_ESTRUTURAIS_LATEX=renderer_mod._CHARS_ESTRUTURAIS_LATEX,
        _CHARS_RETICENCIAS_SINTETICAS=renderer_mod._CHARS_RETICENCIAS_SINTETICAS,
        _ESCALA_FRACAO=renderer_mod._ESCALA_FRACAO,
        _ESCALA_OPERADOR_ALTO=renderer_mod._ESCALA_OPERADOR_ALTO,
        _MICRO_ROT_MAX_DEG=renderer_mod._MICRO_ROT_MAX_DEG,
        _MICRO_ALPHA_DROP_MAX=renderer_mod._MICRO_ALPHA_DROP_MAX,
        _aplicar_micro_variacao_glifo=renderer_mod._aplicar_micro_variacao_glifo,
        _criar_patch_vinculum_e_gancho=renderer_mod._criar_patch_vinculum_e_gancho,
        _detectar_ponta_superior_direita=renderer_mod._detectar_ponta_superior_direita,
        _criar_patch_radical_fallback=renderer_mod._criar_patch_radical_fallback,
        _espessura_traco=renderer_mod._espessura_traco,
        _criar_patch_barra_fracao=renderer_mod._criar_patch_barra_fracao,
        _criar_patch_delimitador_alto=renderer_mod._criar_patch_delimitador_alto,
        _criar_patch_caixa_boxed=renderer_mod._criar_patch_caixa_boxed,
        _criar_patch_reticencias=renderer_mod._criar_patch_reticencias,
        _criar_patch_marca_texto=renderer_mod._criar_patch_marca_texto,
        _criar_patch_sublinhado=renderer_mod._criar_patch_sublinhado,
        _criar_patch_rasura=renderer_mod._criar_patch_rasura,
        _render_decorations_runs=renderer_mod._render_decorations_runs,
        _item_is_blank_space=renderer_mod._item_is_blank_space,
        _resolver_char_token=renderer_mod._resolver_char_token,
        _contem_elemento_alto=renderer_mod._contem_elemento_alto,
        alpha_gain_lut_np=_ALPHA_GAIN_LUT_NP,
    )


def test_a2_13_lut_numpy_paridade_warp_unico_e_clipping() -> None:
    assert _ALPHA_GAIN_LUT_NP.dtype == np.uint8
    assert _ALPHA_GAIN_LUT_NP.shape == (256,)
    assert _ALPHA_GAIN_LUT_NP.flags.writeable is False
    assert np.array_equal(_ALPHA_GAIN_LUT_NP, np.array(ALPHA_GAIN_LUT, dtype=np.uint8))
    assert int(_ALPHA_GAIN_LUT_NP[0]) == 0
    assert int(_ALPHA_GAIN_LUT_NP[180]) < 255
    assert int(_ALPHA_GAIN_LUT_NP[255]) == 255
    assert np.all(_ALPHA_GAIN_LUT_NP[:-1] <= _ALPHA_GAIN_LUT_NP[1:])

    ctx = _make_minimal_item_ctx()
    for p in (0.70, 0.85, 0.93, 1.0):
        lut_list = _lut_pressao(ctx, p)
        lut_np = _lut_pressao_np(ctx, p)
        assert lut_np.dtype == np.uint8
        assert lut_np.flags.writeable is False
        assert np.array_equal(lut_np, np.array(lut_list, dtype=np.uint8))

    alpha_src = _make_glyph_alpha((80, 100))
    for scale_x, scale_y, angle, shear in (
        (0.25, 0.25, -2.0, -0.04),
        (0.60, 0.62, 1.4, 0.03),
        (1.30, 1.25, -1.1, 0.02),
    ):
        warped, sw, sh, sx, sy = _warp_glifo_alpha_u8(
            alpha_src,
            scale_x,
            scale_y,
            baseline_offset_orig=76.0,
            angle_deg=angle,
            shear=shear,
            lut_u8=_ALPHA_GAIN_LUT_NP,
            alinhar_centro=False,
        )
        assert warped.dtype == np.uint8
        assert warped.ndim == 2
        assert sw >= 1 and sh >= 1
        assert np.isfinite(sx) and np.isfinite(sy)
        assert int(warped.max()) > 100
        # Margem de seguranca sem corte nas bordas do glifo
        assert int(warped[0, :].max()) == 0
        assert int(warped[-1, :].max()) == 0
        assert int(warped[:, 0].max()) == 0
        assert int(warped[:, -1].max()) == 0

    # Clipping exato nas 4 bordas e totalmente fora em ambos os modos de composicao
    op = _GlyphAlphaOp(np.full((12, 10), 200, dtype=np.uint8), (20, 60, 180))
    for blend_transparent in (False, True):
        base = (
            np.zeros((24, 30, 4), dtype=np.uint8)
            if blend_transparent
            else np.full((24, 30, 4), 255, dtype=np.uint8)
        )
        buf = _PageBuffer(base)
        for dx, dy in (
            (-5, -6),
            (25, -4),
            (-5, 19),
            (25, 19),
            (-50, -50),
            (500, 500),
            (8, 6),
        ):
            _compor_glifo_em_buffer(buf, op, dx, dy, blend_transparent=blend_transparent)
        _compor_multiply_em_buffer(
            buf,
            np.full((10, 10, 3), (255, 240, 100), dtype=np.uint8),
            200,
            -4,
            20,
            modo_escaneado=blend_transparent,
        )
        assert buf.rgba.shape == (24, 30, 4)
        assert np.any(buf.rgba[:, :, 3] > 0)
        buf.close()


def test_determinismo_multirecursos_e_imutabilidade_cache_glifos() -> None:
    limpar_cache_glifos()
    meta, cache = _carregar_glifos(DEMO_DIR)
    try:
        assert "a" in cache and meta
        _, alpha_img = cache["a"][0]
        cached_u8 = getattr(alpha_img, "_handwrite_alpha_u8", None)
        assert isinstance(cached_u8, np.ndarray)
        assert cached_u8.dtype == np.uint8
        assert cached_u8.flags.writeable is False
        snapshot = cached_u8.copy()
        with pytest.raises(ValueError):
            cached_u8[0, 0] = 123
    finally:
        _fechar_cache_glifos(cache)

    texto = (
        "[hl]Destaque amarelo[/hl] e [cor=azul][u]sublinhado azul[/u][/cor] "
        "com [cor=vermelho][s]rasura[/s][/cor].\n"
        r"Inline: $\frac{a+b}{c} + \sqrt{x} + \vec{v}$ e $\int_0^1 x\,dx$."
        "\n"
        r"$$\boxed{\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}}$$"
    )
    p1, aus1 = renderizar_paginas(
        texto=texto,
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.62,
        seed=2026,
        latex=True,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.75,
    )
    p2, aus2 = renderizar_paginas(
        texto=texto,
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.62,
        seed=2026,
        latex=True,
        ritmo_humano=True,
        modo_escaneado=False,
        micro_variacao=0.75,
    )
    try:
        assert len(p1) == len(p2) == 1
        assert aus1 == aus2
        arr1 = np.asarray(p1[0], dtype=np.uint8)
        arr2 = np.asarray(p2[0], dtype=np.uint8)
        assert np.array_equal(arr1, arr2)

        rgb = arr1[:, :, :3].astype(np.int16)
        # Tinta escura, marca-texto amarelo, azul e vermelho presentes
        assert int(np.count_nonzero(rgb.max(axis=2) < 80)) > 1500
        hl_mask = (rgb[:, :, 0] > 215) & (rgb[:, :, 1] > 200) & (rgb[:, :, 2] < 185)
        assert int(np.count_nonzero(hl_mask)) > 1000
        blue_mask = (rgb[:, :, 2] > 170) & (rgb[:, :, 0] < 90)
        assert int(np.count_nonzero(blue_mask)) > 500
        red_mask = (rgb[:, :, 0] > 150) & (rgb[:, :, 2] < 90)
        assert int(np.count_nonzero(red_mask)) > 300
    finally:
        for pg in p1 + p2:
            pg.close()

    # Garante que o cache read-only nao sofreu mutacao apos renderizacoes
    _, cache_after = _carregar_glifos(DEMO_DIR)
    try:
        _, alpha_after = cache_after["a"][0]
        assert np.array_equal(alpha_after._handwrite_alpha_u8, snapshot)
    finally:
        _fechar_cache_glifos(cache_after)


def test_scanner_otimizado_vazio_esparso_cheio_e_rgb(tmp_path: Path) -> None:
    w, h = PAGE_W_PX, PAGE_H_PX

    # 1. Camada de tinta completamente vazia (caminho O(1) do bbox)
    vazia = np.zeros((h, w, 4), dtype=np.uint8)
    out_v1 = _finalizar_pagina_escaneada(vazia, True, 290.0, 90.0, w, h, random.Random(11))
    out_v2 = _finalizar_pagina_escaneada(vazia, True, 290.0, 90.0, w, h, random.Random(11))
    try:
        assert out_v1.mode == "RGB"
        assert out_v1.size == (w, h)
        assert np.array_equal(np.asarray(out_v1), np.asarray(out_v2))
    finally:
        out_v1.close()
        out_v2.close()

    # 2. Tinta esparsa em 300 DPI (com pauta=True, pauta=False e fundo_base)
    esparsa = np.zeros((h, w, 4), dtype=np.uint8)
    esparsa[600:900, 500:1300, :3] = 20
    esparsa[600:900, 500:1300, 3] = 235

    out_s1 = _finalizar_pagina_escaneada(esparsa, True, 290.0, 90.0, w, h, random.Random(22))
    out_s2 = _finalizar_pagina_escaneada(esparsa, True, 290.0, 90.0, w, h, random.Random(22))
    try:
        assert out_s1.mode == "RGB"
        assert out_s1.size == (w, h)
        arr_s1 = np.asarray(out_s1, dtype=np.uint8)
        assert np.array_equal(arr_s1, np.asarray(out_s2, dtype=np.uint8))
        # Tinta escura visivelmente fundida ao papel
        assert float(arr_s1[650:850, 550:1250].mean()) < 70.0
        assert float(arr_s1[2000:2300, 550:1250].mean()) > 220.0
    finally:
        out_s1.close()
        out_s2.close()

    out_nopauta = _finalizar_pagina_escaneada(esparsa, False, 290.0, 90.0, w, h, random.Random(22))
    try:
        assert out_nopauta.mode == "RGB"
        assert out_nopauta.size == (w, h)
    finally:
        out_nopauta.close()

    fundo_img = Image.new("RGB", (w // 2, h // 2), (242, 240, 232))
    try:
        out_fundo = _finalizar_pagina_escaneada(
            esparsa, False, 290.0, 90.0, w, h, random.Random(33), fundo_base=fundo_img
        )
        try:
            assert out_fundo.mode == "RGB"
            assert out_fundo.size == (w, h)
            arr_f = np.asarray(out_fundo, dtype=np.uint8)
            assert float(arr_f[650:850, 550:1250].mean()) < 70.0
        finally:
            out_fundo.close()
    finally:
        fundo_img.close()

    # 3. Tinta cheia cobrindo a pagina inteira
    cheia = np.empty((h, w, 4), dtype=np.uint8)
    cheia[:, :, :3] = 40
    cheia[:, :, 3] = 190
    out_full = _finalizar_pagina_escaneada(cheia, False, 290.0, 90.0, w, h, random.Random(44))
    try:
        assert out_full.mode == "RGB"
        assert out_full.size == (w, h)
        assert float(np.asarray(out_full).mean()) < 130.0
    finally:
        out_full.close()

    # 4. _finalizar_tinta_escaneada: vazia e esparsa preservando transparencia absoluta
    tinta_vazia = Image.new("RGBA", (600, 400), (0, 0, 0, 0))
    tinta_esparsa_arr = np.zeros((400, 600, 4), dtype=np.uint8)
    tinta_esparsa_arr[120:240, 180:420, :3] = 25
    tinta_esparsa_arr[120:240, 180:420, 3] = 220
    tinta_esparsa = Image.fromarray(tinta_esparsa_arr, mode="RGBA")
    try:
        fv = _finalizar_tinta_escaneada(tinta_vazia, random.Random(5))
        fe1 = _finalizar_tinta_escaneada(tinta_esparsa, random.Random(5))
        fe2 = _finalizar_tinta_escaneada(tinta_esparsa, random.Random(5))
        try:
            assert fv.mode == "RGBA" and int(np.asarray(fv)[:, :, 3].max()) == 0
            arr_fe1 = np.asarray(fe1, dtype=np.uint8)
            assert fe1.mode == "RGBA"
            assert np.array_equal(arr_fe1, np.asarray(fe2, dtype=np.uint8))
            assert np.all(arr_fe1[tinta_esparsa_arr[:, :, 3] == 0, 3] == 0)
            assert int(arr_fe1[150:210, 220:380, 3].mean()) > 170
        finally:
            fv.close()
            fe1.close()
            fe2.close()
    finally:
        tinta_vazia.close()
        tinta_esparsa.close()


def test_integracao_preview_continuo_e_modo_regioes_135_dpi(tmp_path: Path) -> None:
    limpar_cache_glifos()
    limpar_caches_papel()
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    texto = "\n".join(
        f"Linha {i:03d}: integracao Lote 2C em 135 DPI." for i in range(1, 90)
    )

    for modo_scan in (False, True):
        res_prev = bridge.render_preview(
            {
                "profile": "demo",
                "texto": texto,
                "pauta": True,
                "pauta_mm": 7.0,
                "modo_escaneado": modo_scan,
                "ritmo_humano": True,
                "seed": 42,
            },
            page_index=0,
        )
        assert res_prev["ok"] is True
        assert res_prev["dpi"] == PREVIEW_CONTINUOUS_DPI
        assert res_prev["image"].startswith("data:image/jpeg;base64,")

    pdf_path = _make_sample_pdf(tmp_path / "reg_2c.pdf", num_pages=1)
    regioes = [
        {
            "id": "r_plain",
            "label": "R1",
            "page": 0,
            "x": 0.08,
            "y": 0.12,
            "w": 0.80,
            "h": 0.25,
            "text": "Resposta simples no modo regioes.",
        },
        {
            "id": "r_balloon",
            "label": "R2",
            "page": 0,
            "x": 0.15,
            "y": 0.45,
            "w": 0.65,
            "h": 0.25,
            "text": "Balao rotacionado!",
            "bg_fill": "white",
            "bg_shape": "rounded",
            "rotation_deg": 4.0,
        },
    ]
    for modo_scan, scope in (
        (False, "ink_only"),
        (True, "ink_only"),
        (True, "full_page"),
    ):
        res_reg = renderizar_lista_pdf_regioes(
            documento=pdf_path,
            regioes=regioes,
            dir_glifos=DEMO_DIR,
            dpi=135,
            modo_escaneado=modo_scan,
            scan_effect_scope=scope,
            seed=99,
        )
        try:
            assert res_reg["cancelled"] is False
            assert len(res_reg["pages"]) == 1
            pg = res_reg["pages"][0]
            assert pg.mode == "RGB"
            assert pg.width > 500 and pg.height > 700
        finally:
            for pg in res_reg["pages"]:
                pg.close()
