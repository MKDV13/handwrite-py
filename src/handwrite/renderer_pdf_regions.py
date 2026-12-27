"""Funcoes de pdf regions do renderer."""

from __future__ import annotations

import math

from PIL import ImageDraw

import handwrite.renderer as _renderer
from handwrite.renderer import (
    A4,
    Any,
    Canvas,
    DOCUMENT_EXPORT_DPI,
    Image,
    ImageReader,
    MICRO_VARIACAO_DEFAULT,
    PAGE_FIT_MODES,
    Path,
    _carregar_glifos,
    _fechar_cache_glifos,
    _finalizar_pagina_escaneada,
    _normalizar_micro_variacao,
    _renderizar_paginas_core,
    _validate_finite_float,
    _validate_strict_int,
    abrir_documento_raster,
    ajustar_imagem_para_pagina,
    contextlib,
    detectar_pautas_regiao,
    hashlib,
    io,
    mm_to_pt,
    mm_to_px,
    normalizar_regioes,
    np,
    parse_hex_color,
    pt_to_mm,
    random,
    resolver_dimensoes_pagina_alvo,
)


def _derivar_subseed(seed: int, *parts: Any) -> int:
    """Deriva sub-seed deterministica estavel entre processos e plataformas."""
    hasher = hashlib.blake2b(digest_size=8)
    hasher.update(str(int(seed)).encode("utf-8"))
    for part in parts:
        hasher.update(b"|")
        hasher.update(str(part).encode("utf-8"))
    return int.from_bytes(hasher.digest(), byteorder="big", signed=False)


def _compor_regiao_rgba_em_pagina(
    destino: Image.Image,
    regiao_rgba: Image.Image,
    x0: int,
    y0: int,
    *,
    modo_escaneado: bool = False,
) -> None:
    """Compoe camada RGBA de regiao estritamente dentro de [x0:x1, y0:y1]."""
    dw, dh = destino.size
    rw, rh = regiao_rgba.size
    if x0 >= dw or y0 >= dh or rw <= 0 or rh <= 0:
        return
    x1 = min(dw, x0 + rw)
    y1 = min(dh, y0 + rh)
    if x1 <= x0 or y1 <= y0:
        return

    src_crop = regiao_rgba.crop((0, 0, x1 - x0, y1 - y0))
    src_arr = np.asarray(src_crop, dtype=np.float32) / 255.0
    if src_crop is not regiao_rgba:
        src_crop.close()
    src_rgb = src_arr[:, :, :3]
    src_a = src_arr[:, :, 3:4]

    bg_crop = destino.crop((x0, y0, x1, y1))
    if modo_escaneado:
        bg_arr = np.asarray(bg_crop.convert("RGBA"), dtype=np.float32) / 255.0
        bg_rgb = bg_arr[:, :, :3]
        bg_a = bg_arr[:, :, 3:4]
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
        out_u8 = np.clip(np.rint(out_rgba * 255.0), 0, 255).astype(np.uint8)
        destino.paste(Image.fromarray(out_u8, mode="RGBA"), (x0, y0))
    else:
        bg_rgb = np.asarray(bg_crop.convert("RGB"), dtype=np.float32) / 255.0
        out_rgb = bg_rgb * (1.0 - src_a * (1.0 - src_rgb))
        out_u8 = np.clip(np.rint(out_rgb * 255.0), 0, 255).astype(np.uint8)
        destino.paste(Image.fromarray(out_u8, mode="RGB"), (x0, y0))
    bg_crop.close()


def renderizar_lista_pdf_regioes(
    documento: str | Path | bytes,
    regioes: list[dict[str, Any]],
    dir_glifos: str | Path = "glifos",
    *,
    cor_hex: str = "#141414",
    escala: float = 0.68,
    espacamento: float = 0.85,
    ritmo_humano: bool = True,
    micro_variacao: float = MICRO_VARIACAO_DEFAULT,
    usar_latex: bool = True,
    modo_escaneado: bool = False,
    centralizar_equacoes: bool = True,
    seed: int | None = None,
    figuras: dict[str, Any] | list[dict[str, Any]] | None = None,
    pasta_imagens: str | Path | None = None,
    dpi: int = DOCUMENT_EXPORT_DPI,
    page_index: int | None = None,
    saida_pdf: str | Path | None = None,
    filename: str | None = None,
    retornar_paginas: bool = True,
    page_size_preset: str = "original",
    page_width_mm: float | None = None,
    page_height_mm: float | None = None,
    page_orientation: str = "portrait",
    page_fit_mode: str = "contain",
) -> dict[str, Any]:
    """Renderiza regioes manuscritas sobre todas (ou uma) pagina de um PDF ou imagem."""
    escala = _validate_finite_float(escala, "escala", positive=True)
    espacamento = _validate_finite_float(espacamento, "espacamento", positive=True)
    if seed is not None:
        seed = _validate_strict_int(seed, "seed")
    parse_hex_color(cor_hex)
    micro_norm = _normalizar_micro_variacao(micro_variacao)
    regioes_norm = normalizar_regioes(regioes)

    fit_mode_eff = str(page_fit_mode or "contain").strip().lower()
    if fit_mode_eff not in PAGE_FIT_MODES:
        raise ValueError(
            f"Modo de ajuste de pagina invalido: {page_fit_mode!r}. "
            f"Use: {', '.join(PAGE_FIT_MODES)}."
        )
    target_mm = resolver_dimensoes_pagina_alvo(
        page_size_preset=page_size_preset,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        page_orientation=page_orientation,
    )

    regioes_por_pagina: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for r_idx, reg in enumerate(regioes_norm):
        regioes_por_pagina.setdefault(int(reg["page"]), []).append((r_idx, reg))

    rendered_pages: list[Image.Image] = []
    page_sizes_pt: list[tuple[float, float]] = []
    regions_meta: list[dict[str, Any]] = []
    overflow_ids: list[str] = []
    ausentes_total: set[str] = set()
    pdf_out_str: str | None = None
    pdf_canvas: Canvas | None = None
    pdf_out: Path | None = None
    keep_pages_in_memory = bool(retornar_paginas or saida_pdf is None)

    if saida_pdf is not None:
        pdf_out = Path(saida_pdf)
        if pdf_out.suffix.lower() != ".pdf":
            pdf_out = pdf_out.with_name(f"{pdf_out.name}.pdf")
        pdf_out.parent.mkdir(parents=True, exist_ok=True)

    preloaded_glyphs = _carregar_glifos(Path(dir_glifos))
    meta_glyphs = preloaded_glyphs[0]
    cell_height_px = float(meta_glyphs.get("cell_height_px", 195.0))
    dpi_scale_local = max(36.0, float(dpi)) / float(DOCUMENT_EXPORT_DPI)

    try:
        with abrir_documento_raster(documento, filename=filename) as (
            doc_info,
            rasterizar_fn,
        ):
            page_count = int(doc_info["page_count"])
            pages_info = doc_info["pages"]

            if page_index is not None:
                if (
                    isinstance(page_index, bool)
                    or int(page_index) < 0
                    or int(page_index) >= page_count
                ):
                    raise IndexError(
                        f"page_index {page_index} fora do intervalo (total: {page_count})."
                    )
                target_pages = [int(page_index)]
            else:
                target_pages = list(range(page_count))

            for p_idx in target_pages:
                p_meta = pages_info[p_idx]
                if target_mm is not None:
                    target_w_mm, target_h_mm = target_mm
                    target_w_pt = mm_to_pt(target_w_mm)
                    target_h_pt = mm_to_pt(target_h_mm)
                    target_w_px = mm_to_px(target_w_mm, dpi)
                    target_h_px = mm_to_px(target_h_mm, dpi)
                    target_w_300 = mm_to_px(target_w_mm, DOCUMENT_EXPORT_DPI)
                    target_h_300 = mm_to_px(target_h_mm, DOCUMENT_EXPORT_DPI)
                    orig_w_pt = max(1.0, float(p_meta["width_pt"]))
                    orig_h_pt = max(1.0, float(p_meta["height_pt"]))
                    scale_up = max(target_w_pt / orig_w_pt, target_h_pt / orig_h_pt)
                    raster_dpi = (
                        min(600, max(int(dpi), int(math.ceil(float(dpi) * scale_up))))
                        if scale_up > 1.02
                        else int(dpi)
                    )
                    raw_rgb, _, _ = rasterizar_fn(p_idx, raster_dpi)
                    try:
                        page_rgb = ajustar_imagem_para_pagina(
                            raw_rgb, target_w_px, target_h_px, fit_mode=fit_mode_eff
                        )
                    finally:
                        raw_rgb.close()
                    w_pt, h_pt = target_w_pt, target_h_pt
                    page_w_300, page_h_300 = target_w_300, target_h_300
                else:
                    page_rgb, w_pt, h_pt = rasterizar_fn(p_idx, dpi)
                    page_w_300 = max(1, int(p_meta["width_px_300"]))
                    page_h_300 = max(1, int(p_meta["height_px_300"]))

                camada_tinta_page: Image.Image | None = None
                final_page_img: Image.Image | None = None
                appended_page = False
                try:
                    page_w, page_h = page_rgb.size

                    camada_tinta_page = (
                        Image.new("RGBA", (page_w, page_h), (0, 0, 0, 0))
                        if modo_escaneado
                        else None
                    )

                    page_regions = regioes_por_pagina.get(p_idx, [])
                    for r_idx, reg in page_regions:
                        x0 = max(0, min(page_w - 1, int(round(reg["x"] * page_w))))
                        y0 = max(0, min(page_h - 1, int(round(reg["y"] * page_h))))
                        x1 = max(
                            x0 + 1,
                            min(page_w, int(round((reg["x"] + reg["w"]) * page_w))),
                        )
                        y1 = max(
                            y0 + 1,
                            min(page_h, int(round((reg["y"] + reg["h"]) * page_h))),
                        )
                        box_w = x1 - x0
                        box_h = y1 - y0

                        box_w_300 = max(1, int(round(reg["w"] * page_w_300)))
                        box_h_300 = max(1, int(round(reg["h"] * page_h_300)))

                        reg_cor = reg["cor_hex"] or cor_hex
                        reg_escala = (
                            float(reg["escala"])
                            if reg["escala"] is not None
                            else float(escala)
                        )
                        reg_pauta_mm = reg["espacamento_linha_mm"]
                        reg_align = str(reg.get("align") or "left")
                        reg_valign = str(reg.get("valign") or "top")
                        reg_bg_fill = str(reg.get("bg_fill") or "transparent")

                        if reg_bg_fill == "white":
                            draw_bg = ImageDraw.Draw(page_rgb)
                            draw_bg.rectangle(
                                [x0, y0, max(x0, x1 - 1), max(y0, y1 - 1)],
                                fill=(255, 255, 255),
                            )

                        if not reg["text"].strip():
                            regions_meta.append(
                                {
                                    "id": reg["id"],
                                    "label": reg["label"],
                                    "page": p_idx,
                                    "overflow": False,
                                    "detected_lines": 0,
                                    "ausentes": [],
                                    "bbox_px": [x0, y0, x1, y1],
                                }
                            )
                            continue

                        baselines_300: list[float] | None = None
                        detected_lines = 0
                        if reg_pauta_mm is None and reg_bg_fill != "white":
                            crop_rgb = page_rgb.crop((x0, y0, x1, y1))
                            try:
                                lh_fb_local = max(
                                    12.0 * dpi_scale_local,
                                    cell_height_px
                                    * 0.92
                                    * reg_escala
                                    * (box_h / float(box_h_300)),
                                )
                                linhas_locais = detectar_pautas_regiao(
                                    crop_rgb,
                                    line_height_fallback=lh_fb_local,
                                    dpi=dpi,
                                )
                            finally:
                                crop_rgb.close()
                            if linhas_locais:
                                scale_y_300 = box_h_300 / float(max(1, box_h))
                                baselines_300 = [
                                    float(ly) * scale_y_300 for ly in linhas_locais
                                ]
                                detected_lines = len(baselines_300)

                        reg_seed = (
                            _derivar_subseed(seed, "region", p_idx, r_idx, reg["id"])
                            if seed is not None
                            else None
                        )
                        box_meta: dict[str, Any] = {}
                        reg_pages, reg_ausentes = _renderizar_paginas_core(
                            texto=reg["text"],
                            glifos_dir=dir_glifos,
                            pauta=False,
                            cor=reg_cor,
                            escala=reg_escala,
                            espacamento=espacamento,
                            seed=reg_seed,
                            latex=usar_latex,
                            ritmo_humano=ritmo_humano,
                            modo_escaneado=False,
                            centralizar_equacoes=centralizar_equacoes,
                            pauta_mm=reg_pauta_mm,
                            micro_variacao=micro_norm,
                            figuras=figuras,
                            pasta_imagens=pasta_imagens,
                            _box_size=(box_w_300, box_h_300),
                            _box_baselines=baselines_300,
                            _box_align=reg_align,
                            _preloaded_glyphs=preloaded_glyphs,
                            _transparent_canvas=True,
                            _box_meta_out=box_meta,
                        )

                        region_rgba = reg_pages[0]
                        is_overflow = bool(box_meta.get("overflow", False))
                        if reg_valign in ("middle", "bottom") and not is_overflow:
                            bbox_ink = region_rgba.getbbox()
                            if bbox_ink is not None:
                                ink_h = bbox_ink[3] - bbox_ink[1]
                                if 0 < ink_h < box_h_300:
                                    if reg_valign == "middle":
                                        target_top = (box_h_300 - ink_h) // 2
                                    else:
                                        target_top = max(
                                            0,
                                            box_h_300
                                            - ink_h
                                            - int(round(min(8.0, box_h_300 * 0.03))),
                                        )
                                    if target_top != bbox_ink[1]:
                                        shifted = Image.new(
                                            "RGBA",
                                            (box_w_300, box_h_300),
                                            (0, 0, 0, 0),
                                        )
                                        strip = region_rgba.crop(
                                            (0, bbox_ink[1], box_w_300, bbox_ink[3])
                                        )
                                        try:
                                            shifted.paste(strip, (0, target_top))
                                        finally:
                                            strip.close()
                                        region_rgba.close()
                                        region_rgba = shifted
                        try:
                            if region_rgba.size != (box_w, box_h):
                                resized_rgba = region_rgba.resize(
                                    (box_w, box_h), resample=Image.Resampling.LANCZOS
                                )
                            else:
                                resized_rgba = region_rgba
                            try:
                                if camada_tinta_page is not None:
                                    _renderer._compor_regiao_rgba_em_pagina(
                                        camada_tinta_page,
                                        resized_rgba,
                                        x0,
                                        y0,
                                        modo_escaneado=True,
                                    )
                                else:
                                    _renderer._compor_regiao_rgba_em_pagina(
                                        page_rgb,
                                        resized_rgba,
                                        x0,
                                        y0,
                                        modo_escaneado=False,
                                    )
                            finally:
                                if resized_rgba is not region_rgba:
                                    resized_rgba.close()
                        finally:
                            region_rgba.close()

                        if is_overflow:
                            overflow_ids.append(reg["id"])
                        ausentes_total.update(reg_ausentes)
                        regions_meta.append(
                            {
                                "id": reg["id"],
                                "label": reg["label"],
                                "page": p_idx,
                                "overflow": is_overflow,
                                "detected_lines": detected_lines,
                                "ausentes": list(reg_ausentes),
                                "bbox_px": [x0, y0, x1, y1],
                            }
                        )

                    if camada_tinta_page is not None:
                        scan_seed = (
                            _derivar_subseed(seed, "scan_page", p_idx)
                            if seed is not None
                            else None
                        )
                        scanned_rgba = _finalizar_pagina_escaneada(
                            camada_tinta_page,
                            False,
                            0.0,
                            80.0,
                            page_w,
                            page_h,
                            random.Random(scan_seed),
                            fundo_base=page_rgb,
                            dpi=dpi,
                        )
                        try:
                            final_page_img = scanned_rgba.convert("RGB")
                        finally:
                            scanned_rgba.close()
                        camada_tinta_page.close()
                        camada_tinta_page = None
                        page_rgb.close()
                    else:
                        final_page_img = page_rgb

                    pg_size = (float(w_pt), float(h_pt))
                    page_sizes_pt.append(pg_size)

                    if pdf_out is not None:
                        if pdf_canvas is None:
                            pdf_canvas = Canvas(str(pdf_out), pagesize=pg_size)
                            pdf_canvas.setTitle(
                                "handwrite-py - Lista preenchida por regioes"
                            )
                        buf = io.BytesIO()
                        try:
                            final_page_img.save(buf, format="PNG")
                            buf.seek(0)
                            pdf_canvas.setPageSize(pg_size)
                            pdf_canvas.drawImage(
                                ImageReader(buf),
                                0,
                                0,
                                width=pg_size[0],
                                height=pg_size[1],
                            )
                            pdf_canvas.showPage()
                        finally:
                            buf.close()

                    if keep_pages_in_memory:
                        rendered_pages.append(final_page_img)
                        appended_page = True
                finally:
                    if camada_tinta_page is not None:
                        with contextlib.suppress(Exception):
                            camada_tinta_page.close()
                    if not appended_page:
                        if final_page_img is not None:
                            with contextlib.suppress(Exception):
                                final_page_img.close()
                        if page_rgb is not final_page_img:
                            with contextlib.suppress(Exception):
                                page_rgb.close()

            if pdf_out is not None:
                if pdf_canvas is None:
                    pdf_canvas = Canvas(str(pdf_out), pagesize=A4)
                    pdf_canvas.setTitle("handwrite-py - Lista preenchida por regioes")
                pdf_canvas.save()
                pdf_out_str = str(pdf_out)
    except Exception:
        for pg in rendered_pages:
            with contextlib.suppress(Exception):
                pg.close()
        rendered_pages.clear()
        raise
    finally:
        _fechar_cache_glifos(preloaded_glyphs[1])

    return {
        "pages": rendered_pages,
        "page_indices": target_pages,
        "page_count": page_count,
        "page_sizes_pt": page_sizes_pt,
        "page_sizes_mm": [
            (round(pt_to_mm(w), 2), round(pt_to_mm(h), 2)) for w, h in page_sizes_pt
        ],
        "regions_meta": regions_meta,
        "overflow_ids": overflow_ids,
        "caracteres_ausentes": sorted(ausentes_total),
        "pdf": pdf_out_str,
    }
