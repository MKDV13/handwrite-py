"""Wrapper de compatibilidade para handwrite.sheets."""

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

from handwrite.sheets import (  # noqa: E402, F401
    BASELINE_RATIO,
    BASELINE_RATIO_CENTRO,
    CANONICAL_SIZE_PX,
    CARACTERES_ALL,
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_FR,
    CARACTERES_MATEMATICA,
    CARACTERES_PT,
    CARACTERES_PTBR,
    CARACTERES_RU,
    CELL_H_MATEMATICA_MM,
    CELL_H_MM,
    CELL_W_MM,
    COLS,
    DELIMITADORES_2L,
    FIDUCIALS_MM,
    FIDUCIAL_SIZE_MM,
    GAP_X_MM,
    GAP_Y_MATEMATICA_MM,
    GAP_Y_MM,
    GRID_LEFT_MM,
    GRID_TOP_MATEMATICA_MM,
    GRID_TOP_MM,
    LABEL_H_MATEMATICA_MM,
    LABEL_H_MM,
    OPERADORES_ALTOS,
    PAGE_H_MM,
    PAGE_W_MM,
    ROWS,
    ROWS_MATEMATICA,
    SIMBOLOS_ALINHAMENTO_CENTRO,
    TIPOS_FOLHA,
    _FONTES_UNICODE_CANDIDATAS,
    _NOMES_FALLBACK_MATEMATICA,
    _ROTULOS_DELIMITADORES_2L,
    _UNICODE_FONT_NAME,
    _desenhar_cabecalho,
    _desenhar_celula,
    _desenhar_fiduciais,
    _obter_fonte_unicode,
    _rotulo_celula,
    _y_mm_to_pt,
    gerar_folha,
    main,
)

if __name__ == "__main__":
    raise SystemExit(main())
