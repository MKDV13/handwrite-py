"""Funcoes de patches do renderer."""

from __future__ import annotations

from handwrite.renderer import (
    Image,
    _renderizar_tracos_organicos,
    cv2,
    math,
    np,
    random,
)


def _compor_multiply_patch(
    pagina: Image.Image,
    patch_rgb_u8: np.ndarray,
    patch_alpha_u8: np.ndarray | int,
    dest_x: int,
    dest_y: int,
    *,
    modo_escaneado: bool = False,
) -> None:
    """Compoe patch RGB em modo multiply respeitando os limites da pagina."""
    pw, ph = pagina.size
    gh, gw = patch_rgb_u8.shape[:2]

    x0 = max(0, dest_x)
    y0 = max(0, dest_y)
    x1 = min(pw, dest_x + gw)
    y1 = min(ph, dest_y + gh)
    if x0 >= x1 or y0 >= y1:
        return

    sx0 = x0 - dest_x
    sy0 = y0 - dest_y
    sx1 = x1 - dest_x
    sy1 = y1 - dest_y

    src_rgb = patch_rgb_u8[sy0:sy1, sx0:sx1, :3].astype(np.float32) / 255.0
    if isinstance(patch_alpha_u8, np.ndarray):
        src_a = patch_alpha_u8[sy0:sy1, sx0:sx1].astype(np.float32) / 255.0
        if src_a.ndim == 2:
            src_a = src_a[:, :, None]
    else:
        src_a = np.full(
            (y1 - y0, x1 - x0, 1),
            max(0.0, min(255.0, float(patch_alpha_u8))) / 255.0,
            dtype=np.float32,
        )

    bg_crop = pagina.crop((x0, y0, x1, y1))
    bg_arr = np.asarray(bg_crop, dtype=np.float32) / 255.0
    bg_rgb = bg_arr[:, :, :3]
    bg_a = bg_arr[:, :, 3:4]

    if modo_escaneado:
        abs_bg = bg_a * (1.0 - bg_rgb)
        abs_src = src_a * (1.0 - src_rgb)
        transmittance = (1.0 - abs_bg) * (1.0 - abs_src)
        abs_out = np.clip(1.0 - transmittance, 0.0, 1.0)
        out_a = abs_out.max(axis=2, keepdims=True)
        safe_a = np.where(out_a > 1e-6, out_a, 1.0)
        out_rgb = np.where(out_a > 1e-6, 1.0 - (abs_out / safe_a), 1.0)
        out_rgba = np.concatenate(
            [np.clip(out_rgb, 0.0, 1.0), np.clip(out_a, 0.0, 1.0)], axis=2
        )
    else:
        out_rgb = bg_rgb * (1.0 - src_a * (1.0 - src_rgb))
        out_a = np.ones((y1 - y0, x1 - x0, 1), dtype=np.float32)
        out_rgba = np.concatenate([np.clip(out_rgb, 0.0, 1.0), out_a], axis=2)

    out_u8 = np.clip(np.rint(out_rgba * 255.0), 0, 255).astype(np.uint8)
    pagina.paste(Image.fromarray(out_u8, mode="RGBA"), (x0, y0))


def _preparar_figura_para_multiply(im: Image.Image) -> Image.Image:
    """Achata alfa sobre branco e clareia suavemente fundos quase-brancos."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        fundo_branco = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        flat = Image.alpha_composite(fundo_branco, rgba).convert("RGB")
        rgba.close()
        fundo_branco.close()
    else:
        flat = im.convert("RGB")

    arr = np.asarray(flat, dtype=np.float32)
    flat.close()
    min_ch = arr.min(axis=2)
    max_ch = arr.max(axis=2)
    chroma = max_ch - min_ch
    # Clareamento suave somente para pixels quase-brancos e neutros (fundo de grafico/scan)
    t_lum = np.clip((min_ch - 226.0) / 24.0, 0.0, 1.0)
    t_neutral = np.clip((22.0 - chroma) / 14.0, 0.0, 1.0)
    whiten = (t_lum * t_neutral)[:, :, None]
    out = arr + (255.0 - arr) * whiten
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), mode="RGB")


def _criar_patch_marca_texto(
    largura_util: float,
    altura_banda: float,
    hl_rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Cria patch RGB/alfa organico de marca-texto com pontas chanfradas."""
    pad_x = max(8, int(round(14.0 * escala)))
    pad_y = max(4, int(round(5.0 * escala)))
    body_w = max(8, int(math.ceil(largura_util)))
    body_h = max(14, int(math.ceil(altura_banda)))
    total_w = body_w + 2 * pad_x
    total_h = body_h + 2 * pad_y

    xs = np.arange(total_w, dtype=np.float32)
    ys = np.arange(total_h, dtype=np.float32)[:, None]

    if ritmo_humano:
        fase_top = rng.uniform(0.0, math.tau)
        fase_bot = rng.uniform(0.0, math.tau)
        freq = rng.uniform(0.025, 0.055)
        amp_edge = min(2.2, 2.6 * escala)
        inclinacao = rng.uniform(-1.0, 1.0) * min(1.8, 2.0 * escala)
        t_norm = xs / max(1.0, float(total_w - 1))
        wave_top = amp_edge * np.sin(xs * freq + fase_top) + (t_norm - 0.5) * inclinacao
        wave_bot = (
            amp_edge * np.sin(xs * (freq * 1.15) + fase_bot)
            + (t_norm - 0.5) * inclinacao
        )
        dens_wave = 0.94 + 0.06 * np.sin(xs * rng.uniform(0.03, 0.07) + fase_top)
        slant = rng.uniform(0.11, 0.19) * body_h
    else:
        wave_top = np.zeros_like(xs)
        wave_bot = np.zeros_like(xs)
        dens_wave = np.ones_like(xs)
        slant = 0.15 * body_h

    slant = min(slant, pad_x * 1.1, body_w * 0.20)
    y_top = float(pad_y) + wave_top
    y_bot = float(pad_y + body_h) + wave_bot
    v_frac = np.clip((ys - float(pad_y)) / max(1.0, float(body_h)), 0.0, 1.0)

    # Pontas levemente chanfradas (tipica ponta biselada de marca-texto)
    x_left = (pad_x * 0.45) + (1.0 - v_frac) * slant
    x_right = (total_w - pad_x * 0.45) - v_frac * slant

    cov_y = np.clip(
        np.minimum(ys - y_top[None, :], y_bot[None, :] - ys) + 0.8, 0.0, 1.0
    )
    cov_x = np.clip(
        np.minimum(xs[None, :] - x_left, x_right - xs[None, :]) + 0.8, 0.0, 1.0
    )
    base_alpha = 215.0  # translúcido o suficiente para manter pautas visíveis
    alpha_u8 = np.clip(
        np.rint(base_alpha * cov_x * cov_y * dens_wave[None, :]),
        0,
        255,
    ).astype(np.uint8)

    rgb_u8 = np.empty((total_h, total_w, 3), dtype=np.uint8)
    rgb_u8[:, :, 0] = hl_rgb[0]
    rgb_u8[:, :, 1] = hl_rgb[1]
    rgb_u8[:, :, 2] = hl_rgb[2]
    return rgb_u8, alpha_u8, float(-pad_x), float(-pad_y)


def _criar_patch_sublinhado(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA de sublinhado ondulado desenhado a mao na cor ativa."""
    span = max(8, int(math.ceil(largura_util)))
    pad_x = 3
    largura = span + 2 * pad_x
    min_w = 1.2 if stroke_width_px is not None else 2.2
    espessura = max(min_w, 0.82 * _espessura_traco(escala, stroke_width_px=stroke_width_px))
    amp = min(2.4, max(1.1, 2.2 * escala))
    altura_patch = max(14, int(math.ceil((amp + espessura) * 3.0)))
    cy = altura_patch / 2.0

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    periodo = max(95.0, 175.0 * escala)
    freq1 = math.tau / periodo

    if ritmo_humano:
        fase1 = rng.uniform(0.0, math.tau)
        fase2 = rng.uniform(0.0, math.tau)
        amp_var = amp * rng.uniform(0.85, 1.15)
        freq1 *= rng.uniform(0.88, 1.15)
        inclinacao = rng.uniform(-0.9, 0.9) * min(1.4, escala * 1.8)
        y_center = (
            cy
            + (t - 0.5) * inclinacao
            + amp_var * np.sin(xs * freq1 + fase1)
            + (amp * 0.16) * np.sin(xs * (freq1 * 1.65) + fase2)
        )
        pressure_curve = 0.88 + 0.12 * np.sin(xs * rng.uniform(0.07, 0.13) + fase2)
    else:
        y_center = cy + amp * np.sin(xs * freq1)
        pressure_curve = np.ones_like(xs)

    taper = (
        np.minimum(1.0, np.minimum(t / 0.05, (1.0 - t) / 0.05))
        if span > 18
        else np.ones_like(t)
    )
    half_w = (espessura * 0.5) * (0.85 + 0.15 * taper)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    alpha_span = np.clip(
        np.rint(235.0 * cov * pressure_curve[None, :] * (0.82 + 0.18 * taper[None, :])),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, pad_x : pad_x + span, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


def _criar_patch_rasura(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA de rasura horizontal discreta na altura media da palavra."""
    pad_x = max(4, int(round(8.0 * escala)))
    span = max(8, int(math.ceil(largura_util)) + 2 * pad_x)
    min_w = 1.3 if stroke_width_px is not None else 2.4
    espessura = max(min_w, 0.90 * _espessura_traco(escala, stroke_width_px=stroke_width_px))
    altura_patch = max(16, int(math.ceil(espessura * 5.0)))
    cy = altura_patch / 2.0

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))

    if ritmo_humano:
        inclinacao = rng.uniform(-2.4, 2.4) * min(1.4, max(0.7, escala * 1.6))
        fase1 = rng.uniform(0.0, math.tau)
        amp1 = min(1.8, 2.2 * escala)
        y_center = (
            cy
            + (t - 0.5) * inclinacao
            + amp1 * np.sin(xs * rng.uniform(0.025, 0.055) + fase1)
        )
        pressure_curve = 0.88 + 0.12 * np.sin(xs * 0.09 + fase1)
    else:
        y_center = np.full_like(xs, cy)
        pressure_curve = np.ones_like(xs)

    taper = (
        np.minimum(1.0, np.minimum(t / 0.07, (1.0 - t) / 0.07))
        if span > 20
        else np.ones_like(t)
    )
    half_w = (espessura * 0.5) * (0.80 + 0.20 * taper)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    alpha_span = np.clip(
        np.rint(238.0 * cov * pressure_curve[None, :] * (0.76 + 0.24 * taper[None, :])),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, span, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


def _bezier_cubica(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    passos: int = 18,
) -> tuple[np.ndarray, np.ndarray]:
    t = np.linspace(0.0, 1.0, max(4, passos), dtype=np.float32)
    u = 1.0 - t
    xs = (
        (u**3) * p0[0]
        + 3.0 * (u**2) * t * p1[0]
        + 3.0 * u * (t**2) * p2[0]
        + (t**3) * p3[0]
    )
    ys = (
        (u**3) * p0[1]
        + 3.0 * (u**2) * t * p1[1]
        + 3.0 * u * (t**2) * p2[1]
        + (t**3) * p3[1]
    )
    return xs, ys


def _criar_patch_delimitador_alto(
    kind: str,
    altura: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float, float]:
    """Desenha delimitador alto a mao: '(', ')', '[', ']', '|', '{', '}'."""
    h_eff = max(36.0 * escala, float(altura))
    half_h = h_eff * 0.5
    min_w = 1.4 if stroke_width_px is not None else 2.6
    espessura = max(min_w, 0.96 * _espessura_traco(escala, stroke_width_px=stroke_width_px))
    n_pts = max(20, min(64, int(round(h_eff / 4.5))))
    tilt = rng.uniform(-1.6, 1.6) * escala if ritmo_humano else 0.0
    strokes: list[tuple[np.ndarray, np.ndarray]] = []

    if kind in ("(", ")"):
        w_eff = max(14.0 * escala, min(42.0 * escala, h_eff * 0.14 + 8.0 * escala))
        curve_mult = rng.uniform(0.90, 1.12) if ritmo_humano else 1.0
        s = np.linspace(-1.0, 1.0, n_pts, dtype=np.float32)
        bend = w_eff * (0.65 * (s**2) + 0.35 * (s**4)) * curve_mult
        if kind == "(":
            xs = bend + tilt * s
        else:
            xs = (w_eff - bend) + tilt * s
        ys = s * half_h
        strokes.append((xs, ys))
        largura_visual = w_eff
    elif kind in ("[", "]"):
        w_eff = max(12.0 * escala, min(32.0 * escala, h_eff * 0.10 + 7.0 * escala))
        serif = w_eff * (rng.uniform(0.88, 1.08) if ritmo_humano else 1.0)
        ys_stem = np.linspace(-half_h, half_h, n_pts, dtype=np.float32)
        if kind == "[":
            xs_top = np.linspace(serif, 0.0, 8, dtype=np.float32)
            ys_top = np.full(8, -half_h, dtype=np.float32)
            xs_stem = tilt * (ys_stem / max(1.0, half_h))
            xs_bot = np.linspace(0.0, serif, 8, dtype=np.float32)
            ys_bot = np.full(8, half_h, dtype=np.float32)
        else:
            xs_top = np.linspace(w_eff - serif, w_eff, 8, dtype=np.float32)
            ys_top = np.full(8, -half_h, dtype=np.float32)
            xs_stem = w_eff + tilt * (ys_stem / max(1.0, half_h))
            xs_bot = np.linspace(w_eff, w_eff - serif, 8, dtype=np.float32)
            ys_bot = np.full(8, half_h, dtype=np.float32)
        strokes.append(
            (
                np.concatenate([xs_top, xs_stem[1:-1], xs_bot]),
                np.concatenate([ys_top, ys_stem[1:-1], ys_bot]),
            )
        )
        largura_visual = w_eff
    elif kind == "|":
        w_eff = max(6.0 * escala, espessura * 2.4)
        s = np.linspace(-1.0, 1.0, n_pts, dtype=np.float32)
        xs = (w_eff * 0.5) + tilt * s
        ys = s * half_h
        strokes.append((xs, ys))
        largura_visual = w_eff
    else:
        # '{' ou '}' via 4 segmentos de Bezier cubica suaves
        w_eff = max(18.0 * escala, min(46.0 * escala, h_eff * 0.14 + 11.0 * escala))
        cusp_y = rng.uniform(-0.04, 0.04) * half_h if ritmo_humano else 0.0
        curl = rng.uniform(0.90, 1.12) if ritmo_humano else 1.0
        seg_pts = max(12, n_pts // 3)
        mid_x = w_eff * 0.50
        tip_x = (
            (w_eff * (0.50 + 0.44 * curl))
            if kind == "{"
            else (w_eff * (0.50 - 0.44 * curl))
        )
        cusp_x = (
            (w_eff * (0.50 - 0.46 * curl))
            if kind == "{"
            else (w_eff * (0.50 + 0.46 * curl))
        )
        mid_y_top = -half_h * 0.80
        mid_y_bot = half_h * 0.80
        s1x, s1y = _bezier_cubica(
            (tip_x, -half_h),
            (mid_x, -half_h),
            (mid_x, mid_y_top),
            (mid_x, -half_h * 0.52),
            passos=seg_pts,
        )
        s2x, s2y = _bezier_cubica(
            (mid_x, -half_h * 0.52),
            (mid_x, cusp_y - half_h * 0.18),
            (mid_x, cusp_y),
            (cusp_x, cusp_y),
            passos=seg_pts,
        )
        s3x, s3y = _bezier_cubica(
            (cusp_x, cusp_y),
            (mid_x, cusp_y),
            (mid_x, cusp_y + half_h * 0.18),
            (mid_x, half_h * 0.52),
            passos=seg_pts,
        )
        s4x, s4y = _bezier_cubica(
            (mid_x, half_h * 0.52),
            (mid_x, mid_y_bot),
            (mid_x, half_h),
            (tip_x, half_h),
            passos=seg_pts,
        )
        xs = np.concatenate([s1x, s2x[1:], s3x[1:], s4x[1:]])
        ys = np.concatenate([s1y, s2y[1:], s3y[1:], s4y[1:]])
        if tilt != 0.0:
            xs = xs + tilt * (ys / max(1.0, half_h))
        strokes.append((xs, ys))
        largura_visual = w_eff

    patch, ox, oy = _renderizar_tracos_organicos(
        strokes,
        espessura,
        rgb,
        escala,
        rng,
        ritmo_humano=ritmo_humano,
        pressao=pressao,
        pad=3,
    )
    return patch, ox, oy, largura_visual


def _criar_patch_caixa_boxed(
    largura_conteudo: float,
    altura_conteudo: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float, float, float, float, float]:
    """Desenha contorno retangular organico a mao para \\boxed{...}."""
    pad_x = max(11.0, 19.0 * escala)
    pad_y = max(8.0, 13.0 * escala)
    box_w = max(18.0, float(largura_conteudo) + 2.0 * pad_x)
    box_h = max(18.0, float(altura_conteudo) + 2.0 * pad_y)
    min_w = 1.4 if stroke_width_px is not None else 2.6
    espessura = max(min_w, 0.92 * _espessura_traco(escala, stroke_width_px=stroke_width_px))

    max_j_x = min(2.2 * escala, pad_x * 0.28)
    max_j_y = min(2.2 * escala, pad_y * 0.28)

    def _jx() -> float:
        return rng.uniform(-max_j_x, max_j_x) if ritmo_humano else 0.0

    def _jy() -> float:
        return rng.uniform(-max_j_y, max_j_y) if ritmo_humano else 0.0

    c_tl = (_jx(), _jy())
    c_tr = (box_w + _jx(), _jy())
    c_br = (box_w + _jx(), box_h + _jy())
    c_bl = (_jx(), box_h + _jy())

    r_c = min(pad_x * 0.58, pad_y * 0.58, box_w * 0.14, box_h * 0.18, max(3.5, 6.5 * escala))
    if ritmo_humano:
        r_tr = r_c * rng.uniform(0.75, 1.25)
        r_bl = r_c * rng.uniform(0.75, 1.25)
        over1 = rng.uniform(1.0, 2.6) * escala
        over2 = rng.uniform(1.0, 2.6) * escala
        bow_h = rng.uniform(-1.6, 1.6) * escala
        bow_v = rng.uniform(-1.6, 1.6) * escala
    else:
        r_tr = r_c
        r_bl = r_c
        over1 = 0.0
        over2 = 0.0
        bow_h = 0.0
        bow_v = 0.0

    def _arco_suave(
        p0: tuple[float, float],
        p1: tuple[float, float],
        bow_x: float,
        bow_y: float,
        pts: int = 16,
    ) -> tuple[np.ndarray, np.ndarray]:
        c1 = (p0[0] + (p1[0] - p0[0]) * 0.33 + bow_x, p0[1] + (p1[1] - p0[1]) * 0.33 + bow_y)
        c2 = (p0[0] + (p1[0] - p0[0]) * 0.67 + bow_x, p0[1] + (p1[1] - p0[1]) * 0.67 + bow_y)
        return _bezier_cubica(p0, c1, c2, p1, passos=pts)

    # Traco 1: topo (esq -> dir) + canto sup-dir arredondado + lado direito (cima -> baixo)
    p_t0 = (c_tl[0] - over1, c_tl[1])
    p_t1 = (c_tr[0] - r_tr, c_tr[1])
    p_r0 = (c_tr[0], c_tr[1] + r_tr)
    p_r1 = (c_br[0], c_br[1] + over2)
    tx1, ty1 = _arco_suave(p_t0, p_t1, 0.0, bow_h, pts=max(12, min(36, int(round(box_w / 10.0)))))
    cx1, cy1 = _bezier_cubica(p_t1, (c_tr[0], c_tr[1]), (c_tr[0], c_tr[1]), p_r0, passos=8)
    rx1, ry1 = _arco_suave(p_r0, p_r1, bow_v, 0.0, pts=max(10, min(28, int(round(box_h / 10.0)))))
    s1_x = np.concatenate([tx1, cx1[1:], rx1[1:]])
    s1_y = np.concatenate([ty1, cy1[1:], ry1[1:]])

    # Traco 2: lado esquerdo (cima -> baixo) + canto inf-esq arredondado + base (esq -> dir)
    p_l0 = (c_tl[0], c_tl[1] - over2)
    p_l1 = (c_bl[0], c_bl[1] - r_bl)
    p_b0 = (c_bl[0] + r_bl, c_bl[1])
    p_b1 = (c_br[0] + over1, c_br[1])
    lx2, ly2 = _arco_suave(p_l0, p_l1, -bow_v * 0.8, 0.0, pts=max(10, min(28, int(round(box_h / 10.0)))))
    cx2, cy2 = _bezier_cubica(p_l1, (c_bl[0], c_bl[1]), (c_bl[0], c_bl[1]), p_b0, passos=8)
    bx2, by2 = _arco_suave(p_b0, p_b1, 0.0, -bow_h * 0.8, pts=max(12, min(36, int(round(box_w / 10.0)))))
    s2_x = np.concatenate([lx2, cx2[1:], bx2[1:]])
    s2_y = np.concatenate([ly2, cy2[1:], by2[1:]])

    strokes = [(s1_x, s1_y), (s2_x, s2_y)]
    patch, ox, oy = _renderizar_tracos_organicos(
        strokes,
        espessura,
        rgb,
        escala,
        rng,
        ritmo_humano=ritmo_humano,
        pressao=pressao,
        pad=4,
    )
    return patch, ox, oy, pad_x, pad_y, box_w, box_h


def _criar_patch_reticencias(
    ch: str,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    *,
    ritmo_humano: bool = True,
    pressao: float = 1.0,
) -> tuple[Image.Image, float, float, float]:
    """Desenha reticencias de matriz ('⋯', '⋮', '⋱') com 3 pontos organicos."""
    r = max(2.2, 3.6 * escala)
    step = max(8.0, 14.0 * escala)
    if ch == "⋯":
        centros = [(-step, 0.0), (0.0, 0.0), (step, 0.0)]
        adv_w = step * 2.0 + r * 3.0
    elif ch == "⋮":
        centros = [(0.0, -step), (0.0, 0.0), (0.0, step)]
        adv_w = r * 4.0 + 4.0 * escala
    else:  # '⋱'
        d = step * 0.85
        centros = [(-d, -d), (0.0, 0.0), (d, d)]
        adv_w = d * 2.0 + r * 3.0

    jit = 0.8 * escala if ritmo_humano else 0.0
    pts_eff = [
        (
            cx + (rng.uniform(-jit, jit) if ritmo_humano else 0.0),
            cy + (rng.uniform(-jit, jit) if ritmo_humano else 0.0),
        )
        for cx, cy in centros
    ]
    min_x = min(cx for cx, _ in pts_eff) - r - 3.0
    max_x = max(cx for cx, _ in pts_eff) + r + 3.0
    min_y = min(cy for _, cy in pts_eff) - r - 3.0
    max_y = max(cy for _, cy in pts_eff) + r + 3.0
    ox = math.floor(min_x)
    oy = math.floor(min_y)
    w = max(4, int(math.ceil(max_x - ox)))
    h = max(4, int(math.ceil(max_y - oy)))
    alpha = np.zeros((h, w), dtype=np.float32)
    xg = np.arange(w, dtype=np.float32)[None, :]
    yg = np.arange(h, dtype=np.float32)[:, None]
    base_alpha = 242.0 * max(0.86, min(1.0, pressao))
    for cx, cy in pts_eff:
        rr = r * (rng.uniform(0.92, 1.08) if ritmo_humano else 1.0)
        dist = np.hypot(xg - (cx - ox), yg - (cy - oy))
        cov = np.clip(rr + 0.65 - dist, 0.0, 1.0)
        alpha = np.maximum(alpha, base_alpha * cov)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = np.clip(np.rint(alpha), 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA"), float(ox), float(oy), adv_w


def _espessura_traco(
    escala: float,
    stroke_width_px: float | None = None,
) -> float:
    """Espessura base de traco calibrada pelo perfil (fallback proporcional a escala)."""
    if stroke_width_px is not None:
        try:
            sw = float(stroke_width_px)
        except (TypeError, ValueError):
            sw = 0.0
        if math.isfinite(sw) and sw > 0.0:
            sw_clamped = max(1.8, min(12.0, sw))
            return max(1.3, 0.88 * sw_clamped * escala)
    return max(2.6, 4.8 * escala)


def _criar_patch_barra_fracao(
    largura_util: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    pressao: float = 1.0,
    *,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA vetorizado da barra de fracao relativo a (x0, eixo_y)."""
    span = max(8, int(math.ceil(largura_util)))
    pad_x = 2
    largura = span + 2 * pad_x
    espessura = _espessura_traco(escala, stroke_width_px=stroke_width_px)
    altura_patch = max(14, int(math.ceil(espessura * 4.5)))
    cy = altura_patch / 2.0

    inclinacao = rng.uniform(-0.7, 0.7)
    fase1 = rng.uniform(0.0, math.tau)
    fase2 = rng.uniform(0.0, math.tau)
    freq1 = rng.uniform(0.05, 0.09)
    freq2 = rng.uniform(0.14, 0.22)
    amp1 = min(1.0, 1.15 * escala)
    amp2 = min(0.45, 0.55 * escala)

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    y_center = (
        cy
        + (t - 0.5) * inclinacao
        + amp1 * np.sin(xs * freq1 + fase1)
        + amp2 * np.sin(xs * freq2 + fase2)
    )
    if span > 16:
        taper = np.minimum(1.0, np.minimum(t / 0.06, (1.0 - t) / 0.06))
    else:
        taper = np.ones_like(t)

    half_w = (espessura * 0.5) * (0.88 + 0.12 * taper)
    pressure_curve = 0.94 + 0.06 * np.sin(xs * 0.27 + fase1)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist = np.abs(ys - y_center[None, :])
    cov = np.clip(half_w[None, :] + 0.65 - dist, 0.0, 1.0)
    base_alpha = 244.0 * max(0.92, min(1.0, pressao))
    alpha_span = np.clip(
        np.rint(
            base_alpha * cov * pressure_curve[None, :] * (0.78 + 0.22 * taper[None, :])
        ),
        0,
        255,
    ).astype(np.uint8)

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, pad_x : pad_x + span, 3] = alpha_span
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-cy)


def _criar_patch_vinculum_e_gancho(
    comprimento: float,
    altura_expr: float,
    rgb: tuple[int, int, int],
    escala: float,
    rng: random.Random,
    pressao: float = 1.0,
    *,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float]:
    """Cria patch RGBA vetorizado de barra superior da raiz + ganchinho final."""
    span = max(8, int(math.ceil(comprimento)))
    espessura = _espessura_traco(escala, stroke_width_px=stroke_width_px)
    hook_len = max(6.0, espessura * 2.5, altura_expr * rng.uniform(0.22, 0.28))
    dx_hook = rng.uniform(-0.06, 0.12) * hook_len

    pad_x = 2
    extra_right = max(4, int(math.ceil(abs(dx_hook) + espessura + 4.0)))
    largura = span + pad_x + extra_right

    inclinacao = rng.uniform(-0.6, 0.6)
    fase1 = rng.uniform(0.0, math.tau)
    fase2 = rng.uniform(0.0, math.tau)
    freq1 = rng.uniform(0.04, 0.08)
    freq2 = rng.uniform(0.13, 0.21)
    amp1 = min(0.9, 1.05 * escala)
    amp2 = min(0.4, 0.50 * escala)

    xs = np.arange(span, dtype=np.float32)
    t = xs / max(1.0, float(span - 1))
    wave = amp1 * np.sin(xs * freq1 + fase1) + amp2 * np.sin(xs * freq2 + fase2)
    y_rel_bar = t * inclinacao + (wave - float(wave[0]))

    y_min_bar = float(y_rel_bar.min())
    y_end_rel = float(y_rel_bar[-1])
    top_pad = int(math.ceil(espessura + abs(min(0.0, y_min_bar)) + 4.0))
    y_start = float(top_pad)
    y_bar = y_start + y_rel_bar
    altura_patch = max(
        16,
        int(math.ceil(y_start + max(0.0, y_end_rel) + hook_len + espessura + 4.0)),
    )

    half_w_bar = (espessura * 0.5) * (0.94 + 0.06 * np.sin(xs * 0.21 + fase2))
    pressure_bar = 0.94 + 0.06 * np.sin(xs * 0.27 + fase1)
    ys = np.arange(altura_patch, dtype=np.float32)[:, None]
    dist_bar = np.abs(ys - y_bar[None, :])
    cov_bar = np.clip(half_w_bar[None, :] + 0.65 - dist_bar, 0.0, 1.0)
    base_alpha = 244.0 * max(0.92, min(1.0, pressao))
    alpha_bar_span = np.clip(
        np.rint(base_alpha * cov_bar * pressure_bar[None, :]), 0, 255
    ).astype(np.uint8)

    alpha_total = np.zeros((altura_patch, largura), dtype=np.uint8)
    alpha_total[:, pad_x : pad_x + span] = alpha_bar_span

    hx0 = float(pad_x + span - 1)
    hy0 = float(y_bar[-1])
    y_h0 = max(0, int(math.floor(hy0 - espessura - 1.0)))
    y_h1 = min(altura_patch, int(math.ceil(hy0 + hook_len + espessura + 2.0)))
    x_h0 = max(0, int(math.floor(min(hx0, hx0 + dx_hook) - espessura - 2.0)))
    x_h1 = min(largura, int(math.ceil(max(hx0, hx0 + dx_hook) + espessura + 3.0)))

    if x_h1 > x_h0 and y_h1 > y_h0:
        s_pts = np.linspace(
            0.0, 1.0, max(16, int(math.ceil(hook_len * 2.0))), dtype=np.float32
        )
        px_pts = (
            hx0 + s_pts * dx_hook + min(0.55, 0.6 * escala) * np.sin(s_pts * math.pi)
        )
        py_pts = hy0 + s_pts * hook_len
        half_w_pts = (espessura * 0.5) * np.where(
            s_pts > 0.75, 1.0 - 0.35 * ((s_pts - 0.75) / 0.25), 1.0
        )
        taper_pts = np.where(s_pts > 0.75, 1.0 - 0.30 * ((s_pts - 0.75) / 0.25), 1.0)
        xg = np.arange(x_h0, x_h1, dtype=np.float32)[None, :, None]
        yg = np.arange(y_h0, y_h1, dtype=np.float32)[:, None, None]
        d = np.sqrt(
            (xg - px_pts[None, None, :]) ** 2 + (yg - py_pts[None, None, :]) ** 2
        )
        cov_pts = (
            np.clip(half_w_pts[None, None, :] + 0.65 - d, 0.0, 1.0)
            * taper_pts[None, None, :]
        )
        alpha_hook = np.clip(np.rint(base_alpha * cov_pts.max(axis=2)), 0, 255).astype(
            np.uint8
        )
        alpha_total[y_h0:y_h1, x_h0:x_h1] = np.maximum(
            alpha_total[y_h0:y_h1, x_h0:x_h1], alpha_hook
        )

    rgba = np.zeros((altura_patch, largura, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha_total
    return Image.fromarray(rgba, mode="RGBA"), float(-pad_x), float(-y_start)


def _criar_patch_radical_fallback(
    largura: int,
    altura: int,
    rgb: tuple[int, int, int],
    escala: float,
    pressao: float = 1.0,
    *,
    stroke_width_px: float | None = None,
) -> tuple[Image.Image, float, float]:
    """Desenha radical sintetico seguro quando o glifo '√' nao existe em glifos/."""
    espessura = _espessura_traco(escala, stroke_width_px=stroke_width_px)
    w = max(14, int(largura))
    h = max(20, int(altura))
    alpha = np.zeros((h, w), dtype=np.uint8)
    tip_x = float(w - 2)
    tip_y = espessura * 0.5 + 1.5
    pts = np.array(
        [
            [2, int(round(h * 0.56))],
            [int(round(w * 0.22)), int(round(h * 0.50))],
            [int(round(w * 0.44)), int(round(max(2.0, h - espessura - 1.0)))],
            [int(round(tip_x)), int(round(tip_y))],
        ],
        dtype=np.int32,
    )
    ink_alpha = int(round(240 * max(0.88, min(1.0, pressao))))
    cv2.polylines(
        alpha,
        [pts],
        False,
        ink_alpha,
        max(2, int(round(espessura))),
        lineType=cv2.LINE_AA,
    )
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = rgb[0]
    rgba[:, :, 1] = rgb[1]
    rgba[:, :, 2] = rgb[2]
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA"), tip_x, tip_y


def _detectar_ponta_superior_direita(
    alpha_img: Image.Image, espessura: float
) -> tuple[float, float, float, float, float]:
    """Localiza a ponta superior direita real do glifo '√' para ancorar o vinculum."""
    arr = np.asarray(alpha_img)
    mask = arr > 40
    if not np.any(mask):
        mask = arr > 0
    if not np.any(mask):
        w, h = alpha_img.size
        return float(w - 1), 0.0, float(w - 1), 0.0, float(h - 1)

    ys, xs = np.nonzero(mask)
    y_top = int(ys.min())
    y_bot = int(ys.max())
    ink_h = max(1, y_bot - y_top)
    upper = ys <= (y_top + 0.45 * ink_h)
    x_max_upper = int(xs[upper].max())
    tol_x = max(2, int(round(0.06 * arr.shape[1])))
    near_right = upper & (xs >= x_max_upper - tol_x)
    ys_tip = ys[near_right]
    tip_x = float(x_max_upper) - 0.5
    tip_y = float(ys_tip.min()) + min(
        0.5 * float(ys_tip.max() - ys_tip.min()), espessura * 0.45
    )
    return tip_x, tip_y, float(xs.max()), float(y_top), float(y_bot)
