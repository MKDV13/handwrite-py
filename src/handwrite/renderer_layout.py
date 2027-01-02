"""Funcoes de layout do renderer."""

from __future__ import annotations

import unicodedata
from dataclasses import replace

from handwrite.renderer import (
    math,
    AlignedToken,
    Any,
    BoxedToken,
    CasesToken,
    DEFAULT_SPAN_STYLE,
    FractionToken,
    Image,
    ImageBlock,
    MatrixToken,
    RenderItem,
    RenderToken,
    SpanStyle,
    SqrtToken,
    StyledChar,
    TallOpToken,
    _CHARS_RETICENCIAS_SINTETICAS,
    _ESCALA_FRACAO,
    _ESCALA_OPERADOR_ALTO,
    _LATEX_LEVEL3_ENVS,
    _calcular_kerning_contorno,
    _eh_escapado_stream,
    _encontrar_fechamento_delimitador,
    _encontrar_fechamento_dolar_simples,
    _encontrar_fim_ambiente,
    _ler_colchetes_opcional,
    _ler_comando_ambiente,
    _obter_contorno_glifo,
    apply_style_to_render_item,
    np,
    parse_hex_color,
    parse_image_block_stream,
    parse_inline_spans,
    statistics,
    tokenizar_latex_paragrafo,
)

_CARACTERES_LARGURA_ZERO = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")
_FALLBACKS_PONTUACAO = {
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
}


def _normalizar_segmentos_unicode(
    segmentos: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    return [
        (
            unicodedata.normalize("NFC", texto)
            .replace("\u00a0", " ")
            .translate(_CARACTERES_LARGURA_ZERO),
            cor,
        )
        for texto, cor in segmentos
    ]


def _tokenizar_styled_chars(
    styled_line: list[StyledChar],
    *,
    bloco: bool,
    latex: bool,
) -> list[RenderItem]:
    """Converte uma linha de StyledChars em RenderItems preservando estilo e LaTeX."""
    if not styled_line:
        return []
    if latex:
        return tokenizar_latex_paragrafo(
            [(sc.char, sc.rgb, sc.style) for sc in styled_line],
            bloco=bloco,
        )
    return [
        apply_style_to_render_item(RenderToken(sc.char, sc.rgb), sc.style)
        for sc in styled_line
    ]


def _contem_latex_nivel3(itens: list[RenderItem] | tuple[RenderItem, ...]) -> bool:
    """Retorna True se a sequencia contiver qualquer token LaTeX Nivel 3."""
    for tok in itens:
        if type(tok) is RenderToken:
            continue
        if isinstance(tok, (MatrixToken, CasesToken, AlignedToken, BoxedToken)):
            return True
        if isinstance(tok, SqrtToken) and _contem_latex_nivel3(tok.conteudo):
            return True
        if isinstance(tok, FractionToken) and (
            _contem_latex_nivel3(tok.numerador) or _contem_latex_nivel3(tok.denominador)
        ):
            return True
        if isinstance(tok, TallOpToken) and (
            _contem_latex_nivel3(tok.sub) or _contem_latex_nivel3(tok.sup)
        ):
            return True
    return False


def _merge_span_style(outer: SpanStyle, inner: SpanStyle) -> SpanStyle:
    if outer == DEFAULT_SPAN_STYLE:
        return inner
    if inner == DEFAULT_SPAN_STYLE:
        return outer
    return SpanStyle(
        highlight_rgb=inner.highlight_rgb
        if inner.highlight_rgb is not None
        else outer.highlight_rgb,
        underline=outer.underline or inner.underline,
        strikethrough=outer.strikethrough or inner.strikethrough,
    )


def _parse_inner_styled_math(inner_items: list[StyledChar]) -> list[StyledChar]:
    """Aplica parse_inline_spans(..., latex=False) preservando o SpanStyle externo."""
    if not inner_items:
        return []
    inner_plain = [(sc.char, sc.rgb) for sc in inner_items]
    inner_parsed = parse_inline_spans(inner_plain, latex=False)
    if len(inner_parsed) == len(inner_items) and all(
        a.char == b.char for a, b in zip(inner_parsed, inner_items, strict=True)
    ):
        return [
            StyledChar(a.char, a.rgb, _merge_span_style(b.style, a.style))
            for a, b in zip(inner_parsed, inner_items, strict=True)
        ]
    outer_style = inner_items[0].style
    return [
        StyledChar(sc.char, sc.rgb, _merge_span_style(outer_style, sc.style))
        for sc in inner_parsed
    ]


def _preparar_blocos_documento(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
    *,
    latex: bool = True,
) -> list[tuple[str, Any]]:
    """Converte texto/segmentos em itens ('paragraph'|'equation'|'image', payload)."""
    default_rgb = parse_hex_color(cor_padrao)
    if not latex:
        raw_blocks = _normalizar_segmentos_em_blocos(
            texto, cor_padrao, segmentos, latex=False
        )
        out: list[tuple[str, Any]] = []
        inline_buf: list[tuple[str, tuple[int, int, int]]] = []
        chunk_lines = 0

        def _flush_plain() -> None:
            nonlocal inline_buf, chunk_lines
            if chunk_lines == 0:
                return
            styled_stream = parse_inline_spans(inline_buf, latex=False)
            linhas_styled: list[list[StyledChar]] = [[]]
            for sc in styled_stream:
                if sc.char == "\n":
                    linhas_styled.append([])
                else:
                    linhas_styled[-1].append(sc)
            for s_line in linhas_styled:
                out.append(("paragraph", s_line))
            inline_buf = []
            chunk_lines = 0

        for idx_blk, (_eh_bloco, itens_bloco) in enumerate(raw_blocks):
            img_block = parse_image_block_stream(
                itens_bloco, latex=False, default_rgb=default_rgb
            )
            if img_block is not None:
                _flush_plain()
                out.append(("image", img_block))
                continue
            if chunk_lines > 0 and idx_blk > 0:
                inline_buf.append(("\n", default_rgb))
            inline_buf.extend(itens_bloco)
            chunk_lines += 1
        _flush_plain()
        return out

    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]
    brutos = _normalizar_segmentos_unicode(brutos)

    cores_cache: dict[str, tuple[int, int, int]] = {}
    raw_stream: list[tuple[str, tuple[int, int, int]]] = []
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                raw_stream.append(("\n", seg_rgb))
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                raw_stream.append(("\n", seg_rgb))
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    raw_stream.append(("\t", seg_rgb))
                else:
                    raw_stream.extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                raw_stream.append((ch, seg_rgb))

    # Localiza linhas [img:...] de topo (fora de blocos LaTeX multilinhas) ANTES do
    # parse_inline_spans externo para permitir ']' na legenda e preservar estilos nela.
    n_raw = len(raw_stream)
    img_ranges: list[tuple[int, int, ImageBlock]] = []
    scan_i = 0
    while scan_i < n_raw:
        line_start = scan_i
        while scan_i < n_raw and raw_stream[scan_i][0] != "\n":
            ch_s = raw_stream[scan_i][0]
            if not _eh_escapado_stream(raw_stream, scan_i):
                if (
                    ch_s == "$"
                    and scan_i + 1 < n_raw
                    and raw_stream[scan_i + 1][0] == "$"
                ):
                    close_dd = _encontrar_fechamento_delimitador(
                        raw_stream, scan_i + 2, ("$", "$")
                    )
                    if close_dd is not None:
                        scan_i = close_dd + 2
                        continue
                    scan_i += 2
                    continue
                if (
                    ch_s == "\\"
                    and scan_i + 1 < n_raw
                    and raw_stream[scan_i + 1][0] == "["
                ):
                    close_br = _encontrar_fechamento_delimitador(
                        raw_stream, scan_i + 2, ("\\", "]")
                    )
                    if close_br is not None:
                        scan_i = close_br + 2
                        continue
                    scan_i += 2
                    continue
                if ch_s == "\\":
                    env_name, after_begin = _ler_comando_ambiente(
                        raw_stream, scan_i, "begin"
                    )
                    if env_name in _LATEX_LEVEL3_ENVS:
                        env_body, after_end = _encontrar_fim_ambiente(
                            raw_stream, after_begin, env_name
                        )
                        if env_body is not None:
                            scan_i = after_end
                            continue
            scan_i += 1
        line_end = scan_i
        img_block = parse_image_block_stream(
            raw_stream[line_start:line_end], latex=True, default_rgb=default_rgb
        )
        if img_block is not None:
            img_ranges.append((line_start, line_end, img_block))
        if scan_i < n_raw and raw_stream[scan_i][0] == "\n":
            scan_i += 1

    out_blocos: list[tuple[str, Any]] = []
    if not img_ranges:
        styled_all = parse_inline_spans(raw_stream, latex=True)
        for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_all):
            out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
        return out_blocos

    chunk_start = 0
    for img_start, img_end, img_block in img_ranges:
        chunk_end = (
            img_start - 1
            if (img_start > chunk_start and raw_stream[img_start - 1][0] == "\n")
            else img_start
        )
        if img_start > chunk_start:
            chunk = raw_stream[chunk_start:chunk_end]
            styled_chunk = parse_inline_spans(chunk, latex=True)
            for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_chunk):
                out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
        out_blocos.append(("image", img_block))
        chunk_start = (
            img_end + 1
            if (img_end < n_raw and raw_stream[img_end][0] == "\n")
            else img_end
        )

    if chunk_start < n_raw or (n_raw > 0 and raw_stream[-1][0] == "\n"):
        if chunk_start < n_raw:
            chunk = raw_stream[chunk_start:n_raw]
            styled_chunk = parse_inline_spans(chunk, latex=True)
            for eh_bloco, s_itens in _segmentar_stream_em_blocos(styled_chunk):
                out_blocos.append(("equation" if eh_bloco else "paragraph", s_itens))
    return out_blocos


def _item_is_blank_space(tok: RenderItem) -> bool:
    return isinstance(tok, RenderToken) and tok.char in (" ", "\t")


def _ink_bbox_alpha(
    alpha_arr: np.ndarray, dest_x: int, dest_y: int
) -> tuple[float, float, float, float] | None:
    """Retorna bounding box (x0, y0, x1, y1) dos pixels com alfa > 0."""
    ys, xs = np.nonzero(alpha_arr > 0)
    if len(xs) == 0:
        return None
    return (
        float(dest_x + int(xs.min())),
        float(dest_y + int(ys.min())),
        float(dest_x + int(xs.max()) + 1),
        float(dest_y + int(ys.max()) + 1),
    )


def _render_decorations_runs(
    linha_meta: list[
        tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
    ],
    predicate,
    key_fn,
) -> list[tuple[Any, float, float, float, float]]:
    """Agrupa corridas contiguas na linha para desenho de marca-texto/sublinhado/rasura.

    Retorna lista de (key, x0, x1, min_y, max_y) em coordenadas relativas a pagina.
    """
    runs: list[tuple[Any, float, float, float, float]] = []
    cur_group: list[
        tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
    ] = []
    cur_key: Any = None

    def _flush() -> None:
        nonlocal cur_group, cur_key
        if not cur_group:
            return
        start = 0
        end = len(cur_group)
        while start < end and _item_is_blank_space(cur_group[start][0]):
            start += 1
        while end > start and _item_is_blank_space(cur_group[end - 1][0]):
            end -= 1
        if start < end:
            trimmed = cur_group[start:end]
            x0 = trimmed[0][1]
            x1 = trimmed[-1][1] + trimmed[-1][2]
            min_y_vals: list[float] = []
            max_y_vals: list[float] = []
            for _, cx, _, ops in trimmed:
                for im_op, rx, ry in ops:
                    x0 = min(x0, cx + rx)
                    x1 = max(x1, cx + rx + im_op.width)
                    min_y_vals.append(ry)
                    max_y_vals.append(ry + im_op.height)
            min_y = min(min_y_vals) if min_y_vals else 0.0
            max_y = max(max_y_vals) if max_y_vals else 0.0
            runs.append((cur_key, x0, x1, min_y, max_y))
        cur_group = []
        cur_key = None

    for entry in linha_meta:
        tok = entry[0]
        if predicate(tok):
            k = key_fn(tok)
            if cur_group and k == cur_key:
                cur_group.append(entry)
            else:
                _flush()
                cur_key = k
                cur_group = [entry]
        else:
            _flush()
    _flush()
    return runs


def _compor_glifo(
    pagina: Image.Image,
    glifo_rgba: Image.Image,
    dest_x: int,
    dest_y: int,
) -> None:
    """Compoe um glifo RGBA na pagina respeitando os limites da imagem."""
    pw, ph = pagina.size
    gw, gh = glifo_rgba.size

    x0 = max(0, dest_x)
    y0 = max(0, dest_y)
    x1 = min(pw, dest_x + gw)
    y1 = min(ph, dest_y + gh)
    if x0 >= x1 or y0 >= y1:
        return

    crop_box = (x0 - dest_x, y0 - dest_y, x1 - dest_x, y1 - dest_y)
    patch = glifo_rgba.crop(crop_box)
    bg_patch = pagina.crop((x0, y0, x1, y1))
    composited = Image.alpha_composite(bg_patch, patch)
    pagina.paste(composited, (x0, y0))


def _estimar_largura_char(
    ch: str,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
) -> float:
    """Estima avanco horizontal medio de um caractere para quebra de linha."""
    if ch == " ":
        return space_w
    if ch in cache:
        larguras = [item["largura"] for item, _ in cache[ch]]
        return statistics.median(larguras) * escala + base_tracking
    fallback = _FALLBACKS_PONTUACAO.get(ch)
    if fallback is not None and fallback in cache:
        larguras = [item["largura"] for item, _ in cache[fallback]]
        return statistics.median(larguras) * escala + base_tracking
    return fallback_w + base_tracking


def _quebrar_paragrafo(
    paragrafo: str,
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
) -> list[str]:
    """Quebra um paragrafo em linhas respeitando a largura maxima disponivel."""
    paragrafo = paragrafo.replace("\t", "    ")
    if not paragrafo:
        return [""]

    tokens = paragrafo.split(" ")
    linhas: list[str] = []
    linha_atual = ""
    largura_atual = 0.0

    for idx, palavra in enumerate(tokens):
        largura_palavra = sum(
            _estimar_largura_char(c, cache, escala, space_w, fallback_w, base_tracking)
            for c in palavra
        )
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (
            largura_atual + prefixo_espaco + largura_palavra <= max_width
        ):
            linha_atual += " " + palavra
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = ""
            largura_atual = 0.0

        if largura_palavra <= max_width:
            linha_atual = palavra
            largura_atual = largura_palavra
        else:
            # Palavra maior que a largura util: quebra caractere a caractere
            for c in palavra:
                cw = _estimar_largura_char(
                    c, cache, escala, space_w, fallback_w, base_tracking
                )
                if linha_atual and (largura_atual + cw > max_width):
                    linhas.append(linha_atual)
                    linha_atual = c
                    largura_atual = cw
                else:
                    linha_atual += c
                    largura_atual += cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    return linhas


def _normalizar_segmentos_em_paragrafos(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """Converte texto simples ou segmentos coloridos em paragrafos de (char, rgb)."""
    default_rgb = parse_hex_color(cor_padrao)

    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]
    brutos = _normalizar_segmentos_unicode(brutos)

    cores_cache: dict[str, tuple[int, int, int]] = {}
    paragrafos: list[list[tuple[str, tuple[int, int, int]]]] = [[]]
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                paragrafos.append([])
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                paragrafos.append([])
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    paragrafos[-1].append(("\t", seg_rgb))
                else:
                    paragrafos[-1].extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                paragrafos[-1].append((ch, seg_rgb))

    return paragrafos


def _quebrar_paragrafo_colorido(
    paragrafo: list[tuple[str, tuple[int, int, int]]],
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
    default_rgb: tuple[int, int, int],
) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """Quebra um paragrafo colorido em linhas preservando cor por caractere."""
    if not paragrafo:
        return [[]]

    tokens: list[list[tuple[str, tuple[int, int, int]]]] = []
    atual: list[tuple[str, tuple[int, int, int]]] = []
    for item in paragrafo:
        if item[0] == " ":
            tokens.append(atual)
            atual = []
        else:
            atual.append(item)
    tokens.append(atual)

    linhas: list[list[tuple[str, tuple[int, int, int]]]] = []
    linha_atual: list[tuple[str, tuple[int, int, int]]] = []
    largura_atual = 0.0

    for idx, palavra in enumerate(tokens):
        largura_palavra = sum(
            _estimar_largura_char(c, cache, escala, space_w, fallback_w, base_tracking)
            for c, _ in palavra
        )
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (
            largura_atual + prefixo_espaco + largura_palavra <= max_width
        ):
            linha_atual.append((" ", default_rgb))
            linha_atual.extend(palavra)
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = []
            largura_atual = 0.0

        if largura_palavra <= max_width:
            linha_atual = list(palavra)
            largura_atual = largura_palavra
        else:
            # Palavra maior que a largura util: quebra caractere a caractere
            for item in palavra:
                cw = _estimar_largura_char(
                    item[0], cache, escala, space_w, fallback_w, base_tracking
                )
                if linha_atual and (largura_atual + cw > max_width):
                    linhas.append(linha_atual)
                    linha_atual = [item]
                    largura_atual = cw
                else:
                    linha_atual.append(item)
                    largura_atual += cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    return linhas


def _segmentar_stream_em_blocos(
    stream: list[Any],
) -> list[tuple[bool, list[Any]]]:
    """Segmenta stream de (char, rgb) ou StyledChar em (eh_bloco_equacao, itens).

    Preserva blocos multilinhas $$...$$, \\[...\\] e ambientes LaTeX Nivel 3
    (\\begin{pmatrix}, cases, aligned, align, align*, etc.) sem quebrar '\\\\'
    interno como paragrafo separado.
    """
    is_styled = bool(stream and isinstance(stream[0], StyledChar))

    def _char_at(seq: list[Any], idx: int) -> str:
        item = seq[idx]
        return item.char if is_styled else item[0]

    def _as_space(item: Any) -> Any:
        if is_styled:
            return StyledChar(" ", item.rgb, item.style)
        return (" ", item[1])

    def _pair_stream(seq: list[Any]) -> list[tuple[str, tuple[int, int, int]]]:
        if is_styled:
            return [(it.char, it.rgb) for it in seq]
        return seq

    pairs = _pair_stream(stream)
    blocos: list[tuple[bool, list[Any]]] = []
    inline_buf: list[Any] = []

    def _flush_inline(antes_de_bloco: bool = False) -> None:
        nonlocal inline_buf
        if antes_de_bloco:
            while inline_buf and _char_at(inline_buf, -1) in (" ", "\t"):
                inline_buf.pop()
            if inline_buf and _char_at(inline_buf, -1) == "\n":
                inline_buf.pop()
            if not inline_buf:
                return
        linha_atual: list[Any] = []
        for item in inline_buf:
            ch_it = item.char if is_styled else item[0]
            if ch_it == "\n":
                blocos.append((False, linha_atual))
                linha_atual = []
            else:
                linha_atual.append(item)
        blocos.append((False, linha_atual))
        inline_buf = []

    def _dividir_conteudo_bloco(inner_items: list[Any]) -> list[list[Any]]:
        inner_pairs = _pair_stream(inner_items)
        sub_blocos: list[list[Any]] = []
        cur_sub: list[Any] = []
        depth_cb = 0
        env_depth = 0
        k_in = 0
        n_in = len(inner_items)
        while k_in < n_in:
            item_in = inner_items[k_in]
            c_in = item_in.char if is_styled else item_in[0]
            if c_in == "\\" and k_in + 1 < n_in:
                nxt_in = inner_pairs[k_in + 1][0]
                if nxt_in in ("{", "}", "&"):
                    cur_sub.append(item_in)
                    cur_sub.append(inner_items[k_in + 1])
                    k_in += 2
                    continue
                if nxt_in == "\\":
                    if depth_cb == 0 and env_depth == 0:
                        sub_blocos.append(cur_sub)
                        cur_sub = []
                        k_in += 2
                        if k_in < n_in and inner_pairs[k_in][0] == "*":
                            k_in += 1
                        _, k_in = _ler_colchetes_opcional(inner_pairs, k_in)
                        continue
                    cur_sub.append(item_in)
                    cur_sub.append(inner_items[k_in + 1])
                    k_in += 2
                    continue
                begin_name, after_begin = _ler_comando_ambiente(
                    inner_pairs, k_in, "begin"
                )
                if begin_name is not None:
                    env_depth += 1
                    cur_sub.extend(inner_items[k_in:after_begin])
                    k_in = after_begin
                    continue
                end_name, after_end = _ler_comando_ambiente(inner_pairs, k_in, "end")
                if end_name is not None:
                    if env_depth > 0:
                        env_depth -= 1
                    cur_sub.extend(inner_items[k_in:after_end])
                    k_in = after_end
                    continue
            if c_in == "{":
                depth_cb += 1
            elif c_in == "}" and depth_cb > 0:
                depth_cb -= 1
            cur_sub.append(_as_space(item_in) if c_in in ("\n", "\t") else item_in)
            k_in += 1
        sub_blocos.append(cur_sub)
        return sub_blocos

    def _eh_linha_isolada(ini_idx: int, fim_idx: int) -> bool:
        k_l = ini_idx - 1
        while k_l >= 0 and pairs[k_l][0] in (" ", "\t"):
            k_l -= 1
        antes_ok = k_l < 0 or pairs[k_l][0] == "\n"
        k_r = fim_idx
        while k_r < len(pairs) and pairs[k_r][0] in (" ", "\t"):
            k_r += 1
        depois_ok = k_r >= len(pairs) or pairs[k_r][0] == "\n"
        return antes_ok and depois_ok

    n = len(stream)
    i = 0
    while i < n:
        ch = pairs[i][0]
        if not _eh_escapado_stream(pairs, i):
            close_pos: int | None = None
            is_unclosed_dd = False
            if ch == "$" and i + 1 < n and pairs[i + 1][0] == "$":
                j = i + 2
                while j + 1 < n:
                    if (
                        pairs[j][0] == "$"
                        and pairs[j + 1][0] == "$"
                        and not _eh_escapado_stream(pairs, j)
                    ):
                        close_pos = j
                        break
                    j += 1
                if close_pos is None:
                    is_unclosed_dd = True
            elif ch == "\\" and i + 1 < n and pairs[i + 1][0] == "[":
                j = i + 2
                while j + 1 < n:
                    if (
                        pairs[j][0] == "\\"
                        and pairs[j + 1][0] == "]"
                        and not _eh_escapado_stream(pairs, j)
                    ):
                        close_pos = j
                        break
                    j += 1

            if close_pos is not None:
                _flush_inline(antes_de_bloco=True)
                inner_raw = stream[i + 2 : close_pos]
                if is_styled:
                    inner_raw = _parse_inner_styled_math(inner_raw)
                for sub_b in _dividir_conteudo_bloco(inner_raw):
                    while sub_b and _char_at(sub_b, 0) == " ":
                        sub_b.pop(0)
                    while sub_b and _char_at(sub_b, -1) == " ":
                        sub_b.pop()
                    if sub_b:
                        blocos.append((True, sub_b))

                i = close_pos + 2
                while i < n and pairs[i][0] == " ":
                    i += 1
                if i < n and pairs[i][0] == "\n":
                    i += 1
                continue

            if is_unclosed_dd:
                inline_buf.append(stream[i])
                inline_buf.append(stream[i + 1])
                i += 2
                continue

            if ch == "$":
                inline_close = _encontrar_fechamento_dolar_simples(pairs, i)
                if inline_close is not None:
                    inline_buf.extend(stream[i : inline_close + 1])
                    i = inline_close + 1
                    continue

            if ch == "\\" and i + 1 < n and pairs[i + 1][0] == "(":
                inline_close = _encontrar_fechamento_delimitador(
                    pairs, i + 2, ("\\", ")")
                )
                if inline_close is not None:
                    inline_buf.extend(
                        _as_space(it)
                        if (it.char if is_styled else it[0]) in ("\n", "\t")
                        else it
                        for it in stream[i : inline_close + 2]
                    )
                    i = inline_close + 2
                    continue

            if ch == "\\":
                env_name, after_begin = _ler_comando_ambiente(pairs, i, "begin")
                if env_name in _LATEX_LEVEL3_ENVS:
                    env_body, after_end = _encontrar_fim_ambiente(
                        pairs, after_begin, env_name
                    )
                    if env_body is not None:
                        env_slice = [
                            _as_space(it)
                            if (it.char if is_styled else it[0]) in ("\n", "\t")
                            else it
                            for it in stream[i:after_end]
                        ]
                        if is_styled:
                            env_slice = _parse_inner_styled_math(env_slice)
                        if env_name in ("align", "align*") or _eh_linha_isolada(
                            i, after_end
                        ):
                            _flush_inline(antes_de_bloco=True)
                            blocos.append((True, env_slice))
                            i = after_end
                            while i < n and pairs[i][0] == " ":
                                i += 1
                            if i < n and pairs[i][0] == "\n":
                                i += 1
                            continue
                        inline_buf.extend(env_slice)
                        i = after_end
                        continue

        inline_buf.append(stream[i])
        i += 1

    if inline_buf or not blocos:
        _flush_inline(antes_de_bloco=False)

    return blocos


def _normalizar_segmentos_em_blocos(
    texto: str | list[tuple[str, str]],
    cor_padrao: str,
    segmentos: list[tuple[str, str]] | None = None,
    latex: bool = True,
) -> list[tuple[bool, list[tuple[str, tuple[int, int, int]]]]]:
    """Converte texto/segmentos em lista de (eh_bloco_equacao, itens[(char, rgb)])."""
    if not latex:
        return [
            (False, p)
            for p in _normalizar_segmentos_em_paragrafos(texto, cor_padrao, segmentos)
        ]

    default_rgb = parse_hex_color(cor_padrao)
    if segmentos is not None:
        brutos = segmentos
    elif not isinstance(texto, str):
        brutos = texto
    else:
        brutos = [(texto, cor_padrao)]
    brutos = _normalizar_segmentos_unicode(brutos)

    cores_cache: dict[str, tuple[int, int, int]] = {}
    stream: list[tuple[str, tuple[int, int, int]]] = []
    prev_was_cr = False
    inicio_paragrafo = True

    for trecho, seg_cor in brutos:
        if not trecho:
            continue
        if seg_cor is None or not str(seg_cor).strip():
            seg_rgb = default_rgb
        else:
            chave = str(seg_cor).strip()
            if chave not in cores_cache:
                cores_cache[chave] = parse_hex_color(chave)
            seg_rgb = cores_cache[chave]

        for ch in trecho:
            if ch == "\r":
                stream.append(("\n", seg_rgb))
                prev_was_cr = True
                inicio_paragrafo = True
                continue
            if ch == "\n":
                if prev_was_cr:
                    prev_was_cr = False
                    continue
                stream.append(("\n", seg_rgb))
                inicio_paragrafo = True
                continue
            prev_was_cr = False

            if ch == "\t":
                if inicio_paragrafo:
                    stream.append(("\t", seg_rgb))
                else:
                    stream.extend([(" ", seg_rgb)] * 4)
            else:
                if ch != " ":
                    inicio_paragrafo = False
                stream.append((ch, seg_rgb))

    return _segmentar_stream_em_blocos(stream)


def _resolver_char_token(
    token: RenderToken,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> str:
    """Retorna o caractere do glifo (usando fallback_char se necessario)."""
    if token.char in cache:
        return token.char
    if token.fallback_char is not None and token.fallback_char in cache:
        return token.fallback_char
    fallback_pontuacao = _FALLBACKS_PONTUACAO.get(token.char)
    if fallback_pontuacao is not None and fallback_pontuacao in cache:
        return fallback_pontuacao
    return token.char


def _expandir_fallbacks_pontuacao(
    itens: tuple[RenderItem, ...] | list[RenderItem],
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
) -> list[RenderItem]:
    """Expande reticencias em tres pontos quando esse glifo nao esta disponivel."""
    expandidos: list[RenderItem] = []
    for item in itens:
        if isinstance(item, RenderToken):
            if item.char == "\u2026" and item.char not in cache and "." in cache:
                expandidos.extend(replace(item, char=".") for _ in range(3))
            else:
                expandidos.append(item)
        elif isinstance(item, FractionToken):
            expandidos.append(
                replace(
                    item,
                    numerador=tuple(
                        _expandir_fallbacks_pontuacao(item.numerador, cache)
                    ),
                    denominador=tuple(
                        _expandir_fallbacks_pontuacao(item.denominador, cache)
                    ),
                )
            )
        elif isinstance(item, TallOpToken):
            expandidos.append(
                replace(
                    item,
                    sub=tuple(_expandir_fallbacks_pontuacao(item.sub, cache)),
                    sup=tuple(_expandir_fallbacks_pontuacao(item.sup, cache)),
                )
            )
        elif isinstance(item, SqrtToken):
            expandidos.append(
                replace(
                    item,
                    conteudo=tuple(
                        _expandir_fallbacks_pontuacao(item.conteudo, cache)
                    ),
                    indice=tuple(
                        _expandir_fallbacks_pontuacao(item.indice, cache)
                    ),
                )
            )
        elif isinstance(item, (MatrixToken, CasesToken, AlignedToken)):
            expandidos.append(
                replace(
                    item,
                    linhas=tuple(
                        tuple(
                            tuple(_expandir_fallbacks_pontuacao(cell, cache))
                            for cell in row
                        )
                        for row in item.linhas
                    ),
                )
            )
        elif isinstance(item, BoxedToken):
            expandidos.append(
                replace(
                    item,
                    conteudo=tuple(
                        _expandir_fallbacks_pontuacao(item.conteudo, cache)
                    ),
                )
            )
        else:
            expandidos.append(item)
    return expandidos


def _token_elegivel_kerning(tok: RenderItem) -> bool:
    return (
        type(tok) is RenderToken
        and tok.modo == "normal"
        and not tok.alinhar_centro
        and tok.escala_mult == 1.0
        and tok.char not in (" ", "\t")
    )


def _estimar_kerning_par_tokens(
    tok_prev: RenderItem,
    tok_curr: RenderItem,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    base_tracking: float,
    *,
    cell_height_px: float = 195.0,
    char_metrics: Any | None = None,
    kern_cache: dict[tuple[str, str], float] | None = None,
) -> float:
    """Estima kerning optico entre dois tokens de texto consecutivos."""
    if not (_token_elegivel_kerning(tok_prev) and _token_elegivel_kerning(tok_curr)):
        return 0.0
    assert isinstance(tok_prev, RenderToken) and isinstance(tok_curr, RenderToken)
    ch_a = _resolver_char_token(tok_prev, cache)
    ch_b = _resolver_char_token(tok_curr, cache)
    key = (ch_a, ch_b)
    if kern_cache is not None:
        hit = kern_cache.get(key)
        if hit is not None:
            return hit
    if ch_a not in cache or ch_b not in cache:
        if kern_cache is not None:
            kern_cache[key] = 0.0
        return 0.0
    if char_metrics is not None and ch_a in char_metrics and ch_b in char_metrics:
        w_a, _, r_a, al_a = char_metrics[ch_a]
        w_b, l_b, _, al_b = char_metrics[ch_b]
    else:
        it_a, im_a = cache[ch_a][0]
        it_b, im_b = cache[ch_b][0]
        w_a = float(it_a["largura"])
        w_b = float(it_b["largura"])
        al_a = str(it_a.get("alinhamento", "base"))
        al_b = str(it_b.get("alinhamento", "base"))
        _, r_a = _obter_contorno_glifo(it_a, im_a, cell_height_px)
        l_b, _ = _obter_contorno_glifo(it_b, im_b, cell_height_px)
    if al_a == "centro" or al_b == "centro":
        if kern_cache is not None:
            kern_cache[key] = 0.0
        return 0.0
    kern = _calcular_kerning_contorno(
        r_a,
        l_b,
        w_a * escala,
        w_b * escala,
        cell_height_px * escala,
        base_tracking,
    )
    if kern_cache is not None:
        kern_cache[key] = kern
    return kern


def _estimar_largura_token(
    token: RenderItem,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
    *,
    char_metrics: Any | None = None,
) -> float:
    """Estima avanco horizontal medio de um RenderItem para quebra de linha."""
    if type(token) is RenderToken:
        is_script = token.modo in ("sup", "sub")
        mult = token.escala_mult * (0.60 if is_script else 1.0)
        escala_tok = escala * mult
        tracking_tok = base_tracking * (0.65 if is_script else token.escala_mult)
        if token.char == "\t":
            return space_w * 4.5 * mult
        if token.char == " ":
            return space_w * mult
        if token.char in _CHARS_RETICENCIAS_SINTETICAS and token.char not in cache:
            return max(18.0 * escala_tok, fallback_w * 0.9 * mult) + tracking_tok
        ch_eff = _resolver_char_token(token, cache)
        if ch_eff in cache:
            if char_metrics is not None and ch_eff in char_metrics:
                return char_metrics[ch_eff][0] * escala_tok + tracking_tok
            larguras = [item["largura"] for item, _ in cache[ch_eff]]
            return statistics.median(larguras) * escala_tok + tracking_tok
        return fallback_w * mult + tracking_tok

    if isinstance(token, TallOpToken):
        op_escala = escala * _ESCALA_OPERADOR_ALTO
        if token.char in cache:
            if char_metrics is not None and token.char in char_metrics:
                op_w = char_metrics[token.char][0] * op_escala
            else:
                larguras = [item["largura"] for item, _ in cache[token.char]]
                op_w = statistics.median(larguras) * op_escala
        else:
            op_w = fallback_w * _ESCALA_OPERADOR_ALTO
        sub_w = sum(
            _estimar_largura_token(
                t, cache, escala, space_w, fallback_w, base_tracking, char_metrics=char_metrics
            )
            for t in token.sub
        )
        sup_w = sum(
            _estimar_largura_token(
                t, cache, escala, space_w, fallback_w, base_tracking, char_metrics=char_metrics
            )
            for t in token.sup
        )
        return op_w + max(sub_w, sup_w) + base_tracking

    if isinstance(token, FractionToken):
        escala_frac = escala * _ESCALA_FRACAO
        space_frac = space_w * _ESCALA_FRACAO
        fallback_frac = fallback_w * _ESCALA_FRACAO
        tracking_frac = base_tracking * _ESCALA_FRACAO
        num_w = sum(
            _estimar_largura_token(
                t, cache, escala_frac, space_frac, fallback_frac, tracking_frac, char_metrics=char_metrics
            )
            for t in token.numerador
        )
        den_w = sum(
            _estimar_largura_token(
                t, cache, escala_frac, space_frac, fallback_frac, tracking_frac, char_metrics=char_metrics
            )
            for t in token.denominador
        )
        pad_bar = max(6.0, fallback_w * 0.20)
        return max(num_w, den_w, fallback_w * 0.9) + 2.0 * pad_bar + base_tracking

    if isinstance(token, SqrtToken):
        is_script = token.modo in ("sup", "sub")
        mult = 0.60 if is_script else 1.0
        escala_s = escala * mult
        space_s = space_w * mult
        fallback_s = fallback_w * mult
        tracking_s = base_tracking * (0.65 if is_script else 1.0)
        if "√" in cache:
            if char_metrics is not None and "√" in char_metrics:
                rad_w = char_metrics["√"][0] * escala_s
            else:
                larguras = [item["largura"] for item, _ in cache["√"]]
                rad_w = statistics.median(larguras) * escala_s
        else:
            rad_w = fallback_s
        inner_w = sum(
            _estimar_largura_token(
                t, cache, escala_s, space_s, fallback_s, tracking_s, char_metrics=char_metrics
            )
            for t in token.conteudo
        )
        idx_extra_w = 0.0
        if token.indice:
            escala_idx = escala_s * 0.55
            idx_w = sum(
                _estimar_largura_token(
                    t,
                    cache,
                    escala_idx,
                    space_s * 0.55,
                    fallback_s * 0.55,
                    tracking_s * 0.55,
                    char_metrics=char_metrics,
                )
                for t in token.indice
            )
            idx_extra_w = max(0.0, idx_w - rad_w * 0.35)
        return (
            idx_extra_w
            + rad_w
            + inner_w
            + max(8.0, fallback_s * 0.35)
            + tracking_s
            + 10.0 * (0.6 if is_script else 1.0)
        )

    if isinstance(token, MatrixToken):
        escala_cell = max(0.10, escala * 0.90)
        space_c = space_w * (escala_cell / escala)
        fallback_c = fallback_w * (escala_cell / escala)
        tracking_c = base_tracking * (escala_cell / escala)
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala_cell, space_c, fallback_c, tracking_c, char_metrics=char_metrics
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        col_gap = max(16.0, fallback_c * 0.95)
        body_w = sum(col_ws) + max(0, num_cols - 1) * col_gap
        delim_w = (
            max(14.0 * escala, fallback_w * 0.55) if token.delimitador_esq else 0.0
        ) + (max(14.0 * escala, fallback_w * 0.55) if token.delimitador_dir else 0.0)
        return body_w + delim_w + max(10.0, fallback_w * 0.4) + base_tracking

    if isinstance(token, CasesToken):
        escala_cell = max(0.10, escala * 0.94)
        space_c = space_w * (escala_cell / escala)
        fallback_c = fallback_w * (escala_cell / escala)
        tracking_c = base_tracking * (escala_cell / escala)
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala_cell, space_c, fallback_c, tracking_c, char_metrics=char_metrics
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        col_gap = max(24.0, fallback_c * 1.45)
        body_w = sum(col_ws) + max(0, num_cols - 1) * col_gap
        brace_w = max(18.0 * escala, fallback_w * 0.72)
        return brace_w + body_w + max(10.0, fallback_w * 0.3) + base_tracking

    if isinstance(token, AlignedToken):
        num_cols = max((len(r) for r in token.linhas), default=0)
        col_ws = [0.0] * num_cols
        for row in token.linhas:
            for c_idx, cell in enumerate(row):
                cw = sum(
                    _estimar_largura_token(
                        t, cache, escala, space_w, fallback_w, base_tracking, char_metrics=char_metrics
                    )
                    for t in cell
                )
                col_ws[c_idx] = max(col_ws[c_idx], cw)
        pair_gap = max(4.0, space_w * 0.35)
        group_gap = max(24.0, fallback_w * 1.45)
        gaps = sum(
            pair_gap if (c_idx % 2 == 0) else group_gap
            for c_idx in range(max(0, num_cols - 1))
        )
        return sum(col_ws) + gaps + base_tracking

    if isinstance(token, BoxedToken):
        inner_w = sum(
            _estimar_largura_token(
                t, cache, escala, space_w, fallback_w, base_tracking, char_metrics=char_metrics
            )
            for t in token.conteudo
        )
        pad_x = max(11.0, 19.0 * escala)
        return inner_w + 2.0 * pad_x + base_tracking

    is_script = token.modo in ("sup", "sub")
    mult = token.escala_mult * (0.60 if is_script else 1.0)
    escala_tok = escala * mult
    tracking_tok = base_tracking * (0.65 if is_script else token.escala_mult)
    if token.char == "\t":
        return space_w * 4.5 * mult
    if token.char == " ":
        return space_w * mult
    if token.char in _CHARS_RETICENCIAS_SINTETICAS and token.char not in cache:
        return max(18.0 * escala_tok, fallback_w * 0.9 * mult) + tracking_tok
    ch_eff = _resolver_char_token(token, cache)
    if ch_eff in cache:
        if char_metrics is not None and ch_eff in char_metrics:
            return char_metrics[ch_eff][0] * escala_tok + tracking_tok
        larguras = [item["largura"] for item, _ in cache[ch_eff]]
        return statistics.median(larguras) * escala_tok + tracking_tok
    fallback_tok = fallback_w * mult
    return fallback_tok + tracking_tok


def _quebrar_paragrafo_tokens(
    paragrafo: list[RenderItem],
    max_width: float,
    cache: dict[str, list[tuple[dict[str, Any], Image.Image]]],
    escala: float,
    space_w: float,
    fallback_w: float,
    base_tracking: float,
    default_rgb: tuple[int, int, int],
    recuo: list[RenderItem] | tuple[RenderItem, ...] = (),
    tab_w: float | None = None,
    line_width_fn: Any | None = None,
    line_index_offset: int = 0,
    *,
    cell_height_px: float = 195.0,
    char_metrics: Any | None = None,
    eh_bloco: bool = False,
    kern_cache: dict[tuple[str, str], float] | None = None,
) -> list[list[RenderItem]]:
    """Quebra um paragrafo de RenderItems em linhas preservando cor, modo e blocos."""
    paragrafo = _expandir_fallbacks_pontuacao(paragrafo, cache)
    if not paragrafo:
        return [[]]

    def _largura_linha(idx_local: int) -> float:
        if line_width_fn is None:
            return max_width
        return max(24.0, float(line_width_fn(line_index_offset + idx_local)))

    tab_eff = (4.0 * space_w) if tab_w is None else tab_w
    recuo_limitado: list[RenderItem] = []
    recuo_w = 0.0
    max_recuo_w = _largura_linha(0) * 0.5
    for t in recuo:
        tw = tab_eff if isinstance(t, RenderToken) and t.char == "\t" else space_w
        if recuo_w + tw <= max_recuo_w:
            recuo_limitado.append(t)
            recuo_w += tw
        else:
            break

    palavras: list[list[RenderItem]] = []
    separadores: list[RenderToken] = []
    atual: list[RenderItem] = []
    for tok in paragrafo:
        if type(tok) is RenderToken and tok.char == " " and tok.modo == "normal":
            palavras.append(atual)
            separadores.append(tok)
            atual = []
        else:
            atual.append(tok)
    palavras.append(atual)

    if kern_cache is None:
        kern_cache = {}
    linhas: list[list[RenderItem]] = []
    linha_atual: list[RenderItem] = []
    largura_atual = 0.0

    for idx, palavra in enumerate(palavras):
        limite = _largura_linha(len(linhas)) - (recuo_w if not linhas else 0.0)
        largura_palavra = 0.0
        prev_tok_p: RenderItem | None = None
        for tok in palavra:
            largura_palavra += _estimar_largura_token(
                tok,
                cache,
                escala,
                space_w,
                fallback_w,
                base_tracking,
                char_metrics=char_metrics,
            )
            if not eh_bloco and prev_tok_p is not None:
                largura_palavra += _estimar_kerning_par_tokens(
                    prev_tok_p,
                    tok,
                    cache,
                    escala,
                    base_tracking,
                    cell_height_px=cell_height_px,
                    char_metrics=char_metrics,
                    kern_cache=kern_cache,
                )
            prev_tok_p = tok
        largura_palavra = max(0.0, largura_palavra)
        prefixo_espaco = space_w if idx > 0 and linha_atual else 0.0

        if linha_atual and (largura_atual + prefixo_espaco + largura_palavra <= limite):
            sep_tok = (
                separadores[idx - 1]
                if idx > 0 and (idx - 1) < len(separadores)
                else RenderToken(" ", default_rgb)
            )
            linha_atual.append(sep_tok)
            linha_atual.extend(palavra)
            largura_atual += prefixo_espaco + largura_palavra
            continue

        if linha_atual:
            linhas.append(linha_atual)
            linha_atual = []
            largura_atual = 0.0
            limite = _largura_linha(len(linhas))

        if largura_palavra <= limite:
            linha_atual = list(palavra)
            largura_atual = largura_palavra
        else:
            for tok in palavra:
                cw = _estimar_largura_token(
                    tok,
                    cache,
                    escala,
                    space_w,
                    fallback_w,
                    base_tracking,
                    char_metrics=char_metrics,
                )
                kern_c = (
                    _estimar_kerning_par_tokens(
                        linha_atual[-1],
                        tok,
                        cache,
                        escala,
                        base_tracking,
                        cell_height_px=cell_height_px,
                        char_metrics=char_metrics,
                        kern_cache=kern_cache,
                    )
                    if (not eh_bloco and linha_atual)
                    else 0.0
                )
                limite_char = _largura_linha(len(linhas)) - (recuo_w if not linhas else 0.0)
                if linha_atual and (largura_atual + kern_c + cw > limite_char):
                    linhas.append(linha_atual)
                    linha_atual = [tok]
                    largura_atual = cw
                else:
                    linha_atual.append(tok)
                    largura_atual += kern_c + cw

    if linha_atual or not linhas:
        linhas.append(linha_atual)
    if recuo_limitado:
        linhas[0] = list(recuo_limitado) + linhas[0]
    return linhas


def _preparar_linha_com_estilos_core(
    linha_itens,
    eh_bloco_flag,
    escala_linha,
    *,
    forcar_centralizar=False,
    text_align="left",
    margin_left_x,
    usable_w,
    centralizar_equacoes,
    dpi_scale,
    ritmo_humano,
    rng,
    margem_drift,
    _preparar_item,
    cache=None,
    base_tracking=0.0,
    cell_height_px=195.0,
    escala_base=None,
    box_mode=False,
    char_metrics=None,
    item_ctx=None,
):
    if item_ctx is not None and hasattr(item_ctx, "ar1_dy"):
        item_ctx.ar1_dy = 0.0

    tight_box = bool(
        box_mode and (usable_w < 500.0 * dpi_scale or margin_left_x < 20.0 * dpi_scale)
    )
    if ritmo_humano:
        if tight_box:
            margem_drift = 0.0
        elif box_mode:
            max_neg = min(6.0 * dpi_scale, margin_left_x * 0.35)
            max_pos = min(6.0 * dpi_scale, usable_w * 0.02)
            step = 2.5 * dpi_scale
            margem_drift = max(
                -max_neg,
                min(max_pos, 0.72 * margem_drift + rng.uniform(-step, step)),
            )
        else:
            max_neg = min(18.0 * dpi_scale, margin_left_x * 0.45)
            max_pos = min(24.0 * dpi_scale, usable_w * 0.04)
            step = 9.5 * dpi_scale
            margem_drift = max(
                -max_neg,
                min(max_pos, 0.72 * margem_drift + rng.uniform(-step, step)),
            )
        cursor_x_local = margin_left_x + margem_drift
        wave_amp_local = rng.uniform(1.1, 2.0) * dpi_scale
        wave_phase_local = rng.uniform(0.0, math.tau)
        wave_freq_local = rng.uniform(1.0, 2.0) * math.tau / max(400.0, usable_w)
        max_drop = (2.0 if box_mode else 4.5) * dpi_scale
        slope_lim = min(0.0038, max_drop / max(100.0, usable_w * 0.5))
        line_slope_local = rng.uniform(-slope_lim, slope_lim)
        pressao_local = [rng.uniform(0.88, 1.0)]
    else:
        margem_drift = 0.0
        cursor_x_local = margin_left_x
        wave_amp_local = 0.0
        wave_phase_local = 0.0
        wave_freq_local = 0.0
        line_slope_local = 0.0
        pressao_local = [1.0]

    base_track_linha = (
        base_tracking * (escala_linha / escala_base)
        if (escala_base is not None and escala_base > 0.0)
        else base_tracking
    )

    prev_alto_local = False
    prev_tok_local: RenderItem | None = None
    prev_ops_local: list[tuple[Any, float, float]] = []
    preparados_local: list[
        tuple[RenderItem, list[tuple[Image.Image, float, float]], float]
    ] = []
    for item_tok in linha_itens:
        i_ops, adv, _, _, _, eh_alto = _preparar_item(
            item_tok,
            escala_linha,
            eh_bloco_flag,
            pressao_local,
            prev_alto=prev_alto_local,
        )
        if (
            not eh_bloco_flag
            and prev_tok_local is not None
            and _token_elegivel_kerning(prev_tok_local)
            and _token_elegivel_kerning(item_tok)
            and prev_ops_local
            and i_ops
        ):
            p0 = prev_ops_local[0][0]
            c0 = i_ops[0][0]
            r_prev = getattr(p0, "contour_right", None)
            l_curr = getattr(c0, "contour_left", None)
            if (r_prev is None or l_curr is None) and cache is not None:
                assert isinstance(prev_tok_local, RenderToken) and isinstance(
                    item_tok, RenderToken
                )
                ch_a = _resolver_char_token(prev_tok_local, cache)
                ch_b = _resolver_char_token(item_tok, cache)
                if char_metrics is not None and ch_a in char_metrics and ch_b in char_metrics:
                    if char_metrics[ch_a][3] != "centro" and char_metrics[ch_b][3] != "centro":
                        r_prev = char_metrics[ch_a][2]
                        l_curr = char_metrics[ch_b][1]
                elif ch_a in cache and ch_b in cache:
                    it_a, im_a = cache[ch_a][0]
                    it_b, im_b = cache[ch_b][0]
                    if it_a.get("alinhamento") != "centro" and it_b.get("alinhamento") != "centro":
                        _, r_prev = _obter_contorno_glifo(it_a, im_a, cell_height_px)
                        l_curr, _ = _obter_contorno_glifo(it_b, im_b, cell_height_px)
            if r_prev is not None and l_curr is not None:
                w_prev = float(getattr(p0, "scaled_w", 0.0) or p0.width)
                w_curr = float(getattr(c0, "scaled_w", 0.0) or c0.width)
                c_kern_cache = (
                    getattr(item_ctx, "_compose_kern_cache", None)
                    if item_ctx is not None
                    else None
                )
                if c_kern_cache is not None:
                    ckey = (
                        id(r_prev),
                        id(l_curr),
                        int(round(w_prev * 2.0)),
                        int(round(w_curr * 2.0)),
                        int(round(escala_linha * 1000.0)),
                    )
                    kern_hit = c_kern_cache.get(ckey)
                    if kern_hit is not None:
                        kern = kern_hit
                    else:
                        if len(c_kern_cache) > 4096:
                            c_kern_cache.clear()
                        kern = _calcular_kerning_contorno(
                            r_prev,
                            l_curr,
                            w_prev,
                            w_curr,
                            cell_height_px * escala_linha,
                            base_track_linha,
                        )
                        c_kern_cache[ckey] = kern
                else:
                    kern = _calcular_kerning_contorno(
                        r_prev,
                        l_curr,
                        w_prev,
                        w_curr,
                        cell_height_px * escala_linha,
                        base_track_linha,
                    )
                if kern < 0.0:
                    old_tok, old_ops, old_adv = preparados_local[-1]
                    preparados_local[-1] = (old_tok, old_ops, max(1.0, old_adv + kern))
        preparados_local.append((item_tok, i_ops, adv))
        prev_alto_local = eh_alto
        prev_tok_local = item_tok
        prev_ops_local = i_ops

    eff_align = (
        "center"
        if (forcar_centralizar or (eh_bloco_flag and centralizar_equacoes))
        else str(text_align or "left").strip().lower()
    )
    if eff_align in ("center", "right"):
        cur_rel = 0.0
        ink_min: float | None = None
        ink_max: float | None = None
        for _, i_ops, adv in preparados_local:
            for im_op, rx, _ in i_ops:
                x0 = cur_rel + rx
                x1 = x0 + im_op.width
                ink_min = x0 if ink_min is None else min(ink_min, x0)
                ink_max = x1 if ink_max is None else max(ink_max, x1)
            cur_rel += adv
        if ink_min is None or ink_max is None:
            ink_min = 0.0
            ink_max = cur_rel
        largura_eq = ink_max - ink_min
        if largura_eq < usable_w:
            if eff_align == "center":
                x_ini = margin_left_x + (usable_w - largura_eq) / 2.0
                if eh_bloco_flag and not forcar_centralizar and ritmo_humano:
                    x_ini += (
                        rng.choice((-1.0, 1.0)) * rng.uniform(8.0, 18.0) * dpi_scale
                        + margem_drift
                    )
            else:
                x_ini = margin_left_x + usable_w - largura_eq
                if ritmo_humano and not eh_bloco_flag:
                    x_ini += margem_drift
            x_ini = max(
                margin_left_x,
                min(x_ini, margin_left_x + usable_w - largura_eq),
            )
            cursor_x_local = x_ini - ink_min
    elif margem_drift > 0.0:
        total_adv = sum(adv for _, _, adv in preparados_local)
        if total_adv + margem_drift > usable_w:
            drift_eff = min(margem_drift, max(0.0, usable_w - total_adv))
            cursor_x_local = margin_left_x + drift_eff

    linha_meta: list[
        tuple[RenderItem, float, float, list[tuple[Image.Image, float, float]]]
    ] = []
    cur_pos_x = cursor_x_local
    line_min_y: float | None = None
    line_max_y: float | None = None
    for item_tok, i_ops, adv in preparados_local:
        linha_meta.append((item_tok, cur_pos_x, adv, i_ops))
        for im_op, _, ry in i_ops:
            line_min_y = ry if line_min_y is None else min(line_min_y, ry)
            line_max_y = (
                (ry + im_op.height)
                if line_max_y is None
                else max(line_max_y, ry + im_op.height)
            )
        cur_pos_x += adv
    return (
        linha_meta,
        wave_amp_local,
        wave_phase_local,
        wave_freq_local,
        line_min_y if line_min_y is not None else 0.0,
        line_max_y if line_max_y is not None else 0.0,
        cursor_x_local,
        line_slope_local,
    ), margem_drift
