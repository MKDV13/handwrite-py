"""Wrapper de compatibilidade para handwrite.extractor."""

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

from handwrite.extractor import (  # noqa: E402, F401
    INK_GAMMA,
    INK_HIGH_MAX,
    INK_HIGH_MIN,
    INK_LOW_THRESH,
    INNER_MARGIN_RATIO,
    _bbox_gap,
    _centro_projetivo,
    _extrair_tinta_celula,
    _fiduciais_canonicos_px,
    _filtrar_componentes_ruido,
    _ler_imagem_bgr,
    _proximo_indice_variacao,
    detectar_fiduciais,
    extrair_glifos,
    main,
    normalizar_iluminacao,
    retificar_pagina,
)

if __name__ == "__main__":
    raise SystemExit(main())
