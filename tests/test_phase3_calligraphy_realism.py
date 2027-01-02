"""Testes dedicados do Lote 3A (Fase 3): Realismo Caligrafico, Kerning Optico & Traco Organico."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import renderer as renderer_mod  # noqa: E402
from handwrite.latex import RenderToken  # noqa: E402
from handwrite.renderer import (  # noqa: E402
    ALPHA_GAIN_LUT,
    _ALPHA_GAIN_LUT_NP,
    _carregar_glifos,
    _espessura_traco,
    _fechar_cache_glifos,
    limpar_cache_glifos,
    renderizar_paginas,
)
from handwrite.renderer_compose import (  # noqa: E402
    _PageBuffer,
    _compor_glifo_em_buffer,
)
from handwrite.renderer_items import (  # noqa: E402
    _CONTOUR_BINS,
    RenderItemContext,
    _GlyphAlphaOp,
    _escolher_glifo,
    _preparar_item,
    _warp_glifo_alpha_u8,
)
from handwrite.renderer_layout import (  # noqa: E402
    _estimar_kerning_par_tokens,
    _preparar_linha_com_estilos_core,
    _quebrar_paragrafo_tokens,
)
from handwrite.renderer_patches import _criar_patch_caixa_boxed  # noqa: E402

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _criar_perfil_traco(
    glifos_dir: Path,
    chars: str = "abcdefghijklmnopqrstuvwxyz0123456789+-=()",
    thickness: int = 5,
    variacoes: int = 1,
) -> Path:
    """Cria perfil sintetico isolado em tmp_path com espessura controlada."""
    glifos_dir.mkdir(parents=True, exist_ok=True)
    meta_glifos: dict[str, list[dict]] = {}
    for ch in dict.fromkeys(chars):
        vars_ch: list[dict] = []
        for var in range(variacoes):
            alpha = np.zeros((100, 76, 4), dtype=np.uint8)
            ch_alpha = np.zeros((100, 76), dtype=np.uint8)
            if ch in ("-", "+"):
                cv2.line(ch_alpha, (14, 52), (62, 52), 255, thickness, lineType=cv2.LINE_AA)
                if ch == "+":
                    cv2.line(ch_alpha, (38, 28), (38, 76), 255, thickness, lineType=cv2.LINE_AA)
            elif ch == "=":
                cv2.line(ch_alpha, (14, 44), (62, 44), 255, thickness, lineType=cv2.LINE_AA)
                cv2.line(ch_alpha, (14, 62), (62, 62), 255, thickness, lineType=cv2.LINE_AA)
            else:
                cv2.ellipse(
                    ch_alpha,
                    (36 + (var % 2) * 2, 52),
                    (18, 24),
                    0,
                    0,
                    360,
                    255,
                    thickness,
                    lineType=cv2.LINE_AA,
                )
                if ch in ("a", "d", "b", "p"):
                    cv2.line(
                        ch_alpha,
                        (54, 24 if ch in ("d", "b") else 30),
                        (54, 88 if ch == "p" else 76),
                        255,
                        thickness,
                        lineType=cv2.LINE_AA,
                    )
            alpha[:, :, 3] = ch_alpha
            fname = f"U+{ord(ch):04X}_{var}.png"
            Image.fromarray(alpha, mode="RGBA").save(glifos_dir / fname, format="PNG")
            vars_ch.append(
                {
                    "variacao": var,
                    "unicode": f"U+{ord(ch):04X}",
                    "arquivo": fname,
                    "largura": 76,
                    "altura": 100,
                    "baseline_offset": 78.0,
                    "alinhamento": "base",
                }
            )
        meta_glifos[ch] = vars_ch
    meta = {
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": meta_glifos,
    }
    (glifos_dir / "metadados.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return glifos_dir


def _make_item_ctx(
    meta: dict,
    cache: dict,
    *,
    seed: int = 42,
    escala: float = 0.68,
    espacamento: float = 1.0,
    ritmo_humano: bool = True,
    micro_variacao: float = 0.5,
    usable_w: float | None = 1949.0,
    dpi_scale: float = 1.0,
) -> RenderItemContext:
    cell_height_px = float(meta.get("cell_height_px", 195.0))
    larguras = [it["largura"] for lst in cache.values() for it, _ in lst]
    ref_w = float(np.median(larguras)) if larguras else cell_height_px * 0.42
    space_w = ref_w * escala * 0.72
    fallback_w = ref_w * escala * 0.75
    base_tracking = ref_w * escala * 0.14 * espacamento
    return RenderItemContext(
        cache=cache,
        rng=random.Random(seed),
        ultimo_var_por_char={},
        ausentes=set(),
        ausentes_avisados=set(),
        luts_pressao={},
        ALPHA_GAIN_LUT=ALPHA_GAIN_LUT,
        micro_eff=micro_variacao if ritmo_humano else 0.0,
        ritmo_humano=ritmo_humano,
        jitter_factor=max(0.25, min(1.5, abs(espacamento))),
        escala=escala,
        space_w=space_w,
        fallback_w=fallback_w,
        base_tracking=base_tracking,
        recuo_tab_px=max(142.0 * dpi_scale, min(177.0 * dpi_scale, 4.5 * space_w)),
        cell_height_px=cell_height_px,
        line_height_px=max(24.0 * dpi_scale, cell_height_px * 0.92 * escala),
        glyph_line_ref_px=max(24.0 * dpi_scale, cell_height_px * 0.92 * escala),
        dpi_scale=dpi_scale,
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
        stroke_width_px=meta.get("stroke_width_px"),
        usable_w=usable_w,
        char_optical_metrics=meta.get("_char_optical_metrics"),
    )


def _ncc_alinhado(a: np.ndarray, b: np.ndarray) -> float:
    """Computa correlacao cruzada normalizada (NCC) entre duas mascaras alinhadas pelo centroide."""
    def _centroid_pad(arr: np.ndarray, size: int = 80) -> np.ndarray:
        f = arr.astype(np.float32)
        s = float(f.sum())
        out = np.zeros((size, size), dtype=np.float32)
        if s <= 1e-6:
            return out
        ys, xs = np.indices(f.shape, dtype=np.float32)
        cy = float((ys * f).sum() / s)
        cx = float((xs * f).sum() / s)
        h, w = f.shape
        oy = int(round(size / 2.0 - cy))
        ox = int(round(size / 2.0 - cx))
        y0 = max(0, oy)
        x0 = max(0, ox)
        y1 = min(size, oy + h)
        x1 = min(size, ox + w)
        sy0 = y0 - oy
        sx0 = x0 - ox
        out[y0:y1, x0:x1] = f[sy0 : sy0 + (y1 - y0), sx0 : sx0 + (x1 - x0)]
        return out

    pa = _centroid_pad(a)
    pb = _centroid_pad(b)
    pa -= pa.mean()
    pb -= pb.mean()
    denom = float(np.linalg.norm(pa) * np.linalg.norm(pb))
    return float(np.sum(pa * pb) / denom) if denom > 1e-6 else 1.0


def test_a2_03_multiply_fisico_porosidade_e_tinta_branca(tmp_path: Path) -> None:
    # 1. Multiply fisico sobre fundo colorido claro (pauta/marca-texto)
    bg_color = (203, 217, 230)  # cor tipica de pauta
    ink_color = (185, 28, 28)  # vermelho vivo
    alpha_full = np.full((30, 30), 255, dtype=np.uint8)
    op_ink = _GlyphAlphaOp(alpha_full, ink_color)

    buf_pauta = _PageBuffer(np.full((40, 40, 4), (*bg_color, 255), dtype=np.uint8))
    buf_white = _PageBuffer(np.full((40, 40, 4), (255, 255, 255, 255), dtype=np.uint8))
    _compor_glifo_em_buffer(buf_pauta, op_ink, 5, 5)
    _compor_glifo_em_buffer(buf_white, op_ink, 5, 5)

    px_inter = buf_pauta.rgba[15, 15, :3].astype(np.int32)
    px_ink_white = buf_white.rgba[15, 15, :3].astype(np.int32)
    px_bg = np.array(bg_color, dtype=np.int32)
    # Intersecao tinta x pauta deve ser estritamente mais escura (canal a canal ou luminancia)
    assert float(px_inter.mean()) < float(px_bg.mean())
    assert float(px_inter.mean()) < float(px_ink_white.mean())
    assert np.all(px_inter <= px_bg)
    assert np.all(px_inter <= px_ink_white)
    # Formula fisica exata: bg * ink / 255
    expected = (px_bg * np.array(ink_color, dtype=np.int32) + 127) // 255
    assert np.all(np.abs(px_inter - expected) <= 1)
    buf_pauta.close()
    buf_white.close()

    # 2. Tinta sobre marca-texto amarelo no render completo escurece fisicamente
    p_hl, _ = renderizar_paginas(
        texto="[hl][cor=#1D4ED8]oooo[/cor][/hl]",
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.68,
        seed=12,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_hl = np.asarray(p_hl[0].convert("RGB"), dtype=np.int16)
    p_hl[0].close()
    # Pixels azul-escuros sobre marca-texto amarelo (canal R * B baixo -> verde/preto mais escuro que azul puro sobre branco)
    p_white_ink, _ = renderizar_paginas(
        texto="[cor=#1D4ED8]oooo[/cor]",
        glifos_dir=DEMO_DIR,
        pauta=False,
        escala=0.68,
        seed=12,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_wi = np.asarray(p_white_ink[0].convert("RGB"), dtype=np.int16)
    p_white_ink[0].close()
    # Na mesma coordenada de maxima densidade da tinta, B do Multiply sobre amarelo < B sobre branco
    ink_y, ink_x = np.unravel_index(np.argmin(arr_wi.mean(axis=2)), arr_wi.shape[:2])
    assert int(arr_hl[ink_y, ink_x, 2]) < int(arr_wi[ink_y, ink_x, 2])

    # 3. Tinta branca sobre fundo escuro continua visivel (source_over automatico)
    dark_bg = np.full((40, 40, 4), (25, 25, 30, 255), dtype=np.uint8)
    buf_dark = _PageBuffer(dark_bg)
    op_white = _GlyphAlphaOp(np.full((20, 20), 255, dtype=np.uint8), (255, 255, 255))
    _compor_glifo_em_buffer(buf_dark, op_white, 10, 10)
    assert np.all(buf_dark.rgba[20, 20, :3] >= 250)
    buf_dark.close()

    # 4. Override explicito blend_mode="source_over"
    buf_so = _PageBuffer(np.full((40, 40, 4), (*bg_color, 255), dtype=np.uint8))
    _compor_glifo_em_buffer(buf_so, op_ink, 5, 5, blend_mode="source_over")
    assert np.array_equal(buf_so.rgba[15, 15, :3], np.array(ink_color, dtype=np.uint8))
    buf_so.close()

    # 5. Porosidade deterministica controlada por seed e neutra quando ritmo_humano=False
    g_solid = _criar_perfil_traco(tmp_path / "g_poro", chars="o", thickness=14)
    p_m0, _ = renderizar_paginas(
        texto="ooo",
        glifos_dir=g_solid,
        escala=0.8,
        seed=9,
        ritmo_humano=True,
        micro_variacao=0.0,
    )
    p_m1a, _ = renderizar_paginas(
        texto="ooo",
        glifos_dir=g_solid,
        escala=0.8,
        seed=9,
        ritmo_humano=True,
        micro_variacao=1.0,
    )
    p_m1b, _ = renderizar_paginas(
        texto="ooo",
        glifos_dir=g_solid,
        escala=0.8,
        seed=9,
        ritmo_humano=True,
        micro_variacao=1.0,
    )
    assert np.array_equal(np.asarray(p_m1a[0]), np.asarray(p_m1b[0]))
    assert not np.array_equal(np.asarray(p_m0[0]), np.asarray(p_m1a[0]))
    for pg in p_m0 + p_m1a + p_m1b:
        pg.close()


def test_a2_04_kerning_optico_contorno_k16_e_cache() -> None:
    limpar_cache_glifos()
    meta, cache = _carregar_glifos(DEMO_DIR)
    try:
        assert isinstance(meta.get("stroke_width_px"), float)
        assert 2.0 < meta["stroke_width_px"] < 12.0
        for ch in ("T", "o", "a", "V", "A", "r", "i"):
            _, alpha_im = cache[ch][0]
            c_left = alpha_im._handwrite_contour_left
            c_right = alpha_im._handwrite_contour_right
            assert isinstance(c_left, np.ndarray) and c_left.shape == (_CONTOUR_BINS,)
            assert isinstance(c_right, np.ndarray) and c_right.shape == (_CONTOUR_BINS,)
            assert c_left.flags.writeable is False
            assert c_right.flags.writeable is False
            with pytest.raises(ValueError):
                c_left[0] = 0.0

        ctx = _make_item_ctx(meta, cache, seed=42, escala=0.68, ritmo_humano=False, micro_variacao=0.0)
        rgb = (20, 20, 20)
        char_metrics = meta["_char_optical_metrics"]

        # Pares com overhang real devem reduzir o avanco em relacao ao bounding box bruto
        for ch_a, ch_b in (("T", "o"), ("T", "a"), ("T", "e"), ("V", "a"), ("A", "v"), ("r", "i")):
            ta = RenderToken(ch_a, rgb)
            tb = RenderToken(ch_b, rgb)
            kern_layout = _estimar_kerning_par_tokens(
                ta,
                tb,
                cache,
                ctx.escala,
                ctx.base_tracking,
                cell_height_px=ctx.cell_height_px,
                char_metrics=char_metrics,
            )
            min_kerning = -0.5 if (ch_a, ch_b) == ("A", "v") else -1.0
            assert kern_layout < min_kerning, (
                f"Esperado kerning negativo em {ch_a}{ch_b}, obtido {kern_layout}"
            )

            # Compara avanco real na composicao contra soma bruta sem kerning
            (meta_line, *_), _ = _preparar_linha_com_estilos_core(
                [ta, tb],
                False,
                ctx.escala,
                margin_left_x=0.0,
                usable_w=1000.0,
                centralizar_equacoes=False,
                dpi_scale=1.0,
                ritmo_humano=False,
                rng=random.Random(1),
                margem_drift=0.0,
                cache=cache,
                base_tracking=ctx.base_tracking,
                cell_height_px=ctx.cell_height_px,
                escala_base=ctx.escala,
                char_metrics=char_metrics,
                item_ctx=ctx,
                _preparar_item=lambda *args, **kwargs: _preparar_item(ctx, *args, **kwargs),
            )
            adv_real_a = meta_line[0][2]
            raw_bbox_adv_a = cache[ch_a][0][0]["largura"] * ctx.escala + ctx.base_tracking
            assert adv_real_a < raw_bbox_adv_a
            # Clamp conservador: nunca reduz mais que 28% da largura do glifo
            assert (raw_bbox_adv_a - adv_real_a) <= 0.30 * max(
                cache[ch_a][0][0]["largura"], cache[ch_b][0][0]["largura"]
            ) * ctx.escala

        # Pares retos/simetricos nao devem sofrer sobreposicao abusiva
        for ch_a, ch_b in (("o", "o"), ("n", "n")):
            kern_sq = _estimar_kerning_par_tokens(
                RenderToken(ch_a, rgb),
                RenderToken(ch_b, rgb),
                cache,
                ctx.escala,
                ctx.base_tracking,
                cell_height_px=ctx.cell_height_px,
                char_metrics=char_metrics,
            )
            assert kern_sq == pytest.approx(0.0, abs=0.75)

        # Consistencia de quebra de linha usando kerning optico
        toks = [RenderToken(c, rgb) for c in "ToTaTeVa"]
        linhas = _quebrar_paragrafo_tokens(
            toks,
            260.0,
            cache,
            ctx.escala,
            ctx.space_w,
            ctx.fallback_w,
            ctx.base_tracking,
            rgb,
            cell_height_px=ctx.cell_height_px,
            char_metrics=char_metrics,
            eh_bloco=False,
        )
        assert len(linhas) >= 1
    finally:
        _fechar_cache_glifos(cache)


def test_a2_05_deformacao_elastica_remap_e_antirepeticao_k3() -> None:
    meta, cache = _carregar_glifos(DEMO_DIR)
    try:
        # 1. Anti-repeticao k=3 no perfil classico (n_vars=2): quebra alternancia rigida.
        classic_meta, classic_cache = _carregar_glifos(
            ROOT_DIR / "assets" / "demo_classic_profile"
        )
        try:
            ctx2 = _make_item_ctx(
                classic_meta, classic_cache, seed=42, ritmo_humano=True, micro_variacao=0.7
            )
            seq2 = [
                int(_escolher_glifo(ctx2, "a")[0]["variacao"]) for _ in range(40)
            ]
            alternacoes = sum(
                1 for a, b in zip(seq2, seq2[1:], strict=False) if a != b
            )
            assert alternacoes < len(seq2) - 1, (
                f"Alternancia rigida detectada: {seq2}"
            )
            for i in range(len(seq2) - 2):
                assert not (seq2[i] == seq2[i + 1] == seq2[i + 2])
        finally:
            _fechar_cache_glifos(classic_cache)

        # A profile Caveat must use all five variations without immediate repeats.
        ctx_demo = _make_item_ctx(meta, cache, seed=17)
        demo_variations = [
            int(_escolher_glifo(ctx_demo, "a")[0]["variacao"]) for _ in range(50)
        ]
        assert all(
            a != b for a, b in zip(demo_variations, demo_variations[1:], strict=False)
        )
        assert set(demo_variations) == {
            int(item["variacao"]) for item, _ in cache["a"]
        }

        # 2. Anti-repeticao k=3 com 5 variacoes sinteticas: janela estrita de 3.
        alpha_dummy = Image.new("L", (8, 8), 255)
        opts5 = [
            (
                {"baseline_offset": 6, "alinhamento": "base", "variacao": idx, "largura": 8},
                alpha_dummy,
            )
            for idx in range(5)
        ]
        ctx5 = _make_item_ctx(meta, {"a": opts5}, seed=17)
        seq5 = [int(_escolher_glifo(ctx5, "a")[0]["variacao"]) for _ in range(50)]
        for i in range(len(seq5)):
            window = seq5[max(0, i - 3) : i]
            assert seq5[i] not in window, f"Repeticao na janela k=3 em {i}: {seq5[max(0,i-3):i+1]}"

        # 3. Duas ocorrencias do mesmo indice de variacao em 'aaaaaaaaaa' diferem (NCC < 0.97)
        ctx_seq = _make_item_ctx(meta, cache, seed=42, escala=0.68, ritmo_humano=True, micro_variacao=0.7)
        captured: list[tuple[int, np.ndarray]] = []
        for _ in range(10):
            i_ops, *_ = _preparar_item(ctx_seq, RenderToken("a", (20, 20, 20)), 0.68, False, [1.0])
            captured.append((ctx_seq.ultimo_var_por_char["a"], i_ops[0][0].alpha.copy()))
        same_var_pairs = [
            (captured[i][1], captured[j][1])
            for i in range(len(captured))
            for j in range(i + 1, len(captured))
            if captured[i][0] == captured[j][0]
        ]
        assert same_var_pairs
        nccs = [_ncc_alinhado(a, b) for a, b in same_var_pairs]
        assert any(not np.array_equal(a, b) for a, b in same_var_pairs)
        assert float(np.mean(nccs)) < 0.97, f"NCC medio alto demais: {np.mean(nccs):.4f}"

        # 4. Caminho rapido sem distorcao elastica quando elastic_grid=None
        a_u8 = cache["a"][0][1]._handwrite_alpha_u8
        w1, *_ = _warp_glifo_alpha_u8(a_u8, 0.5, 0.5, 60.0, 0.0, 0.0, _ALPHA_GAIN_LUT_NP)
        w2, *_ = _warp_glifo_alpha_u8(a_u8, 0.5, 0.5, 60.0, 0.0, 0.0, _ALPHA_GAIN_LUT_NP, elastic_grid=None)
        assert np.array_equal(w1, w2)
    finally:
        _fechar_cache_glifos(cache)

    # 5. Determinismo bit-a-bit com mesma seed
    p1, _ = renderizar_paginas(
        texto="aaaaaaaaaa",
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.68,
        seed=42,
        ritmo_humano=True,
        micro_variacao=0.7,
    )
    p2, _ = renderizar_paginas(
        texto="aaaaaaaaaa",
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.68,
        seed=42,
        ritmo_humano=True,
        micro_variacao=0.7,
    )
    assert np.array_equal(np.asarray(p1[0]), np.asarray(p2[0]))
    p1[0].close()
    p2[0].close()


def test_a2_11_fluxo_organico_ar1_inclinacao_e_margem(tmp_path: Path) -> None:
    gdir = _criar_perfil_traco(tmp_path / "g_ar1", chars="ao", thickness=5, variacoes=1)
    meta, cache = _carregar_glifos(gdir)
    try:
        # 1. Autocorrelação lag-1 positiva (AR(1)) nos deslocamentos verticais de uma palavra longa
        ctx = _make_item_ctx(meta, cache, seed=101, escala=0.68, ritmo_humano=True, micro_variacao=0.0)
        toks = [RenderToken("a", (20, 20, 20)) for _ in range(180)]
        (line_meta, *_), _ = _preparar_linha_com_estilos_core(
            toks,
            False,
            ctx.escala,
            margin_left_x=295.0,
            usable_w=1949.0,
            centralizar_equacoes=False,
            dpi_scale=1.0,
            ritmo_humano=True,
            rng=ctx.rng,
            margem_drift=0.0,
            cache=cache,
            base_tracking=ctx.base_tracking,
            cell_height_px=ctx.cell_height_px,
            escala_base=ctx.escala,
            char_metrics=meta["_char_optical_metrics"],
            item_ctx=ctx,
            _preparar_item=lambda *args, **kwargs: _preparar_item(ctx, *args, **kwargs),
        )
        # Calcula centroide vertical de cada glifo na linha (antes de onda/slope)
        dys = []
        for _, _, _, ops in line_meta:
            op, _, ry = ops[0]
            ys = np.arange(op.height, dtype=np.float64)
            row_sum = op.alpha.sum(axis=1).astype(np.float64)
            cy = ry + float((ys * row_sum).sum() / max(1.0, float(row_sum.sum())))
            dys.append(cy)
        arr_dy = np.array(dys, dtype=np.float64)
        ac_lag1 = float(np.corrcoef(arr_dy[:-1], arr_dy[1:])[0, 1])
        assert ac_lag1 > 0.35, f"Autocorrelacao AR(1) esperada > 0.35, obtido {ac_lag1:.3f}"

        # 2. Margem esquerda organica entre linhas consecutivas (dentro da area segura)
        margens: list[float] = []
        drift = 4.0
        rng_m = random.Random(202)
        for _ in range(12):
            (_, _, _, _, _, _, cur_x, slope), drift = _preparar_linha_com_estilos_core(
                [RenderToken("a", (20, 20, 20))],
                False,
                ctx.escala,
                margin_left_x=295.0,
                usable_w=1949.0,
                centralizar_equacoes=False,
                dpi_scale=1.0,
                ritmo_humano=True,
                rng=rng_m,
                margem_drift=drift,
                cache=cache,
                item_ctx=ctx,
                _preparar_item=lambda *args, **kwargs: _preparar_item(ctx, *args, **kwargs),
            )
            margens.append(cur_x)
            assert 295.0 - 18.5 <= cur_x <= 295.0 + 24.5
            assert abs(slope) <= 0.004
        assert np.std(margens) > 1.5

        # 3. Desativacao limpa quando ritmo_humano=False
        ctx_off = _make_item_ctx(meta, cache, seed=101, escala=0.68, ritmo_humano=False, micro_variacao=0.0)
        (meta_off, wa, _, _, _, _, cx_off, slope_off), drift_off = _preparar_linha_com_estilos_core(
            [RenderToken("a", (20, 20, 20)) for _ in range(10)],
            False,
            ctx_off.escala,
            margin_left_x=295.0,
            usable_w=1949.0,
            centralizar_equacoes=False,
            dpi_scale=1.0,
            ritmo_humano=False,
            rng=ctx_off.rng,
            margem_drift=10.0,
            cache=cache,
            item_ctx=ctx_off,
            _preparar_item=lambda *args, **kwargs: _preparar_item(ctx_off, *args, **kwargs),
        )
        assert wa == 0.0 and slope_off == 0.0 and drift_off == 0.0 and cx_off == 295.0
        ys_off = [ops[0][2] for _, _, _, ops in meta_off]
        assert max(ys_off) - min(ys_off) == pytest.approx(0.0, abs=1e-6)

        # 4. Margem fixa em box_mode apertado
        (_, *_ , cx_box, _), drift_box = _preparar_linha_com_estilos_core(
            [RenderToken("a", (20, 20, 20))],
            False,
            ctx.escala,
            margin_left_x=12.0,
            usable_w=240.0,
            centralizar_equacoes=False,
            dpi_scale=1.0,
            ritmo_humano=True,
            rng=random.Random(5),
            margem_drift=8.0,
            box_mode=True,
            cache=cache,
            item_ctx=ctx,
            _preparar_item=lambda *args, **kwargs: _preparar_item(ctx, *args, **kwargs),
        )
        assert drift_box == 0.0 and cx_box == 12.0
    finally:
        _fechar_cache_glifos(cache)


def test_a1_11_e_a2_12_legenda_longa_matriz_larga_traco_calibrado_e_boxed(
    tmp_path: Path,
) -> None:
    # 1. Legenda longa fora do box_mode deve quebrar em >= 2 linhas sem estourar borda direita
    fig = Image.new("RGB", (400, 180), (255, 255, 255))
    ImageDraw.Draw(fig).rectangle([10, 10, 390, 170], fill=(30, 90, 200))
    legenda_longa = (
        "Legenda muito extensa para testar quebra automatica fora do box mode "
        "garantindo multiplas linhas centralizadas dentro da area util da pagina A4"
    )
    p_leg, _ = renderizar_paginas(
        texto=f"[img:f1|largura=50%|legenda={legenda_longa}]",
        glifos_dir=DEMO_DIR,
        pauta=False,
        escala=0.68,
        seed=15,
        ritmo_humano=False,
        figuras={"f1": fig},
    )
    arr_leg = np.asarray(p_leg[0].convert("RGB"), dtype=np.int16)
    p_leg[0].close()
    # Regiao abaixo da figura (onde nao ha azul forte da figura)
    blue_fig = (arr_leg[:, :, 2] > 170) & (arr_leg[:, :, 0] < 80)
    y_fig_end = int(np.where(blue_fig.any(axis=1))[0].max())
    cap_band = arr_leg[y_fig_end + 5 :, :]
    cap_ink = cap_band.min(axis=2) < 160
    cap_rows = np.where(cap_ink.any(axis=1))[0]
    assert len(cap_rows) > 0
    cap_groups = np.split(cap_rows, np.where(np.diff(cap_rows) > 10)[0] + 1)
    assert len(cap_groups) >= 2, f"Legenda longa nao quebrou em multiplas linhas ({len(cap_groups)})"
    cap_cols = np.where(cap_ink.any(axis=0))[0]
    assert int(cap_cols.max()) <= 2480 - 236 + 10

    # 2. Matriz LaTeX larga (7 colunas) sofre downscale proporcional e cabe dentro da area util
    mat_7 = (
        r"$$\begin{pmatrix}"
        r"123 & 456 & 789 & 101 & 202 & 303 & 404 \\"
        r"505 & 606 & 707 & 808 & 909 & 111 & 222"
        r"\end{pmatrix}$$"
    )
    p_mat, aus_mat = renderizar_paginas(
        texto=mat_7,
        glifos_dir=DEMO_DIR,
        pauta=False,
        escala=0.68,
        seed=15,
        ritmo_humano=False,
    )
    assert aus_mat == []
    arr_mat = np.asarray(p_mat[0].convert("RGB"), dtype=np.int16)
    p_mat[0].close()
    xs_mat = np.where((arr_mat.min(axis=2) < 180).any(axis=0))[0]
    assert len(xs_mat) > 100
    assert int(xs_mat.min()) >= 295 - 5
    assert int(xs_mat.max()) <= 2480 - 236 + 5

    # 3. _espessura_traco calibrado pelo stroke_width_px mediano do perfil (fino vs grosso)
    g_thin = _criar_perfil_traco(tmp_path / "g_thin", chars="ao1", thickness=2)
    g_thick = _criar_perfil_traco(tmp_path / "g_thick", chars="ao1", thickness=12)
    m_thin, c_thin = _carregar_glifos(g_thin)
    m_thick, c_thick = _carregar_glifos(g_thick)
    try:
        sw_thin = m_thin["stroke_width_px"]
        sw_thick = m_thick["stroke_width_px"]
        assert sw_thick > sw_thin * 2.0
        assert _espessura_traco(0.68, sw_thick) > _espessura_traco(0.68, sw_thin) * 2.0

        # Renderiza sublinhado e verifica espessura real proporcional ao perfil
        p_u_thin, _ = renderizar_paginas(
            texto="[u]aaaaaa[/u]",
            glifos_dir=g_thin,
            pauta=False,
            cor="#B91C1C",
            escala=0.72,
            seed=3,
            ritmo_humano=False,
        )
        p_u_thick, _ = renderizar_paginas(
            texto="[u]aaaaaa[/u]",
            glifos_dir=g_thick,
            pauta=False,
            cor="#B91C1C",
            escala=0.72,
            seed=3,
            ritmo_humano=False,
        )
        def _underline_thickness(pg: Image.Image) -> float:
            arr = np.asarray(pg.convert("RGB"), dtype=np.int16)
            ink = arr.min(axis=2) < 200
            ys = np.where(ink.any(axis=1))[0]
            groups = np.split(ys, np.where(np.diff(ys) > 3)[0] + 1)
            ul_band = ink[groups[-1], :]
            col_counts = ul_band.sum(axis=0)
            nz = col_counts[col_counts > 0]
            return float(np.median(nz))

        ut_thin = _underline_thickness(p_u_thin[0])
        ut_thick = _underline_thickness(p_u_thick[0])
        p_u_thin[0].close()
        p_u_thick[0].close()
        assert ut_thick > ut_thin * 1.6
    finally:
        _fechar_cache_glifos(c_thin)
        _fechar_cache_glifos(c_thick)

    # 4. \boxed organico (nao retangulo CAD perfeitamente reto)
    patch_org, *_ = _criar_patch_caixa_boxed(
        180.0, 80.0, (20, 20, 20), 0.7, random.Random(42), ritmo_humano=True
    )
    patch_cad, *_ = _criar_patch_caixa_boxed(
        180.0, 80.0, (20, 20, 20), 0.7, random.Random(42), ritmo_humano=False
    )
    try:
        a_org = np.asarray(patch_org.getchannel("A"))
        a_cad = np.asarray(patch_cad.getchannel("A"))
        # Topo do \boxed organico varia verticalmente (nao e linha reta perfeita)
        col_top_org = []
        for x in range(a_org.shape[1]):
            nz = np.flatnonzero(a_org[: a_org.shape[0] // 2, x] > 120)
            if nz.size:
                col_top_org.append(int(nz[0]))
        assert len(set(col_top_org)) >= 3
        assert a_org.shape != a_cad.shape or not np.array_equal(a_org, a_cad)
    finally:
        patch_org.close()
        patch_cad.close()
