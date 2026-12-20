"""Wrapper de compatibilidade para handwrite.renderer, latex, paper e scanner."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT_DIR = Path(__file__).resolve().parent
_SRC_DIR = _ROOT_DIR / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
_MEIPASS = getattr(sys, "_MEIPASS", None)
if _MEIPASS:
    _MEI_SRC = Path(_MEIPASS) / "src"
    if _MEI_SRC.is_dir() and str(_MEI_SRC) not in sys.path:
        sys.path.insert(0, str(_MEI_SRC))

from handwrite.latex import (  # noqa: E402, F401
    AlignedToken,
    BoxedToken,
    CasesToken,
    FractionToken,
    MatrixToken,
    RenderItem,
    RenderToken,
    SqrtToken,
    TallOpToken,
    _DELIMITADOR_PARA_2L,
    _ESCALA_DELIMITADOR_2L,
    _ESCALA_FRACAO,
    _ESCALA_OPERADOR_ALTO,
    _LATEX_CMDS_NAO_OPERANDO,
    _LATEX_ESCAPED_CHARS,
    _LATEX_MATHBB,
    _LATEX_SIMBOLOS_NIVEL1,
    _LATEX_TEXTO_FUNCOES,
    _LATEX_UNWRAP_CMDS,
    _OPERADORES_ALTOS,
    _contem_comando_frac,
    _contem_elemento_alto,
    _eh_circ_sobrescrito,
    _eh_escapado_stream,
    _extrair_texto_puro,
    _ler_colchetes_opcional,
    _ler_delimitador_left_right,
    _ler_grupo_ou_atomo,
    _ler_limites_operador,
    _pular_espaco_apos_partial,
    tokenizar_latex_paragrafo,
)
from handwrite.markup import (  # noqa: E402, F401
    ALLOWED_FIGURE_EXTS,
    DEFAULT_HIGHLIGHT_HEX,
    HIGHLIGHT_COLOR_ALIASES,
    PEN_COLOR_ALIASES,
    ImageBlock,
    SpanStyle,
    StyledChar,
    is_safe_figure_id,
    parse_image_block_line,
    parse_inline_spans,
    resolve_figure_in_dir,
    validate_figure_id,
)
from handwrite.paper import (  # noqa: E402, F401
    ESCALA_PAUTA_REF,
    MARGIN_BOTTOM_PX,
    MARGIN_LEFT_PX,
    MARGIN_RIGHT_PX,
    MARGIN_TOP_PX,
    PAGE_H_PX,
    PAGE_W_PX,
    _carregar_fundo_personalizado,
    _criar_pagina_a4,
)
from handwrite.renderer import (  # noqa: E402, F401
    ALPHA_GAIN_LUT,
    MICRO_VARIACAO_DEFAULT,
    _aplicar_micro_variacao_glifo,
    _carregar_glifos,
    _compor_glifo,
    _criar_patch_barra_fracao,
    _criar_patch_radical_fallback,
    _criar_patch_vinculum_e_gancho,
    _detectar_ponta_superior_direita,
    _espessura_traco,
    _estimar_largura_char,
    _estimar_largura_token,
    _normalizar_segmentos_em_blocos,
    _normalizar_segmentos_em_paragrafos,
    _quebrar_paragrafo,
    _quebrar_paragrafo_colorido,
    _quebrar_paragrafo_tokens,
    _resolver_caminhos_saida,
    _resolver_char_token,
    main,
    parse_hex_color,
    renderizar_paginas,
    renderizar_texto,
)
from handwrite.scanner import _finalizar_pagina_escaneada  # noqa: E402, F401

if __name__ == "__main__":
    raise SystemExit(main())
