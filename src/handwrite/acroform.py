"""Deteccao deterministica e offline de campos preenchiveis AcroForm em PDFs."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

_MIN_NORM_W = 0.015
_MIN_NORM_H = 0.008
_DEDUP_IOU_THRESHOLD = 0.90
_MAX_PARENT_DEPTH = 12
_MAX_LABEL_LEN = 80
_BRACKET_INDEX_RE = re.compile(r"\[\d+\]")
_TECH_PREFIX_RE = re.compile(r"^#+")
_UNDERSCORE_DOT_RE = re.compile(r"[_]+")
_MULTI_SPACE_RE = re.compile(r"\s+")
_ALIGN_BY_QUADDING: dict[int, str] = {
    0: "left",
    1: "center",
    2: "right",
}


def _resolver_objeto(obj: Any) -> Any:
    """Resolve IndirectObject do pypdf de forma segura."""
    if obj is None:
        return None
    if hasattr(obj, "get_object"):
        return obj.get_object()
    return obj


def _resolver_campo_herdado(
    annot_obj: Any,
    chave: str,
    *,
    max_depth: int = _MAX_PARENT_DEPTH,
) -> Any:
    """Busca propriedade de campo AcroForm no widget ou nos pais (/Parent) com protecao contra ciclos."""
    cur = _resolver_objeto(annot_obj)
    seen: set[int] = set()
    depth = 0
    while isinstance(cur, dict) and id(cur) not in seen and depth <= max_depth:
        seen.add(id(cur))
        if chave in cur:
            return _resolver_objeto(cur[chave])
        parent = cur.get("/Parent")
        cur = _resolver_objeto(parent) if parent is not None else None
        depth += 1
    return None


def _extrair_quatro_floats(box_or_rect: Any) -> tuple[float, float, float, float] | None:
    """Converte RectangleObject ou sequencia de 4 valores em tupla (x0, y0, x1, y1) finita."""
    if box_or_rect is None:
        return None
    if all(hasattr(box_or_rect, attr) for attr in ("left", "bottom", "right", "top")):
        raw = (box_or_rect.left, box_or_rect.bottom, box_or_rect.right, box_or_rect.top)
    elif isinstance(box_or_rect, (list, tuple)) and len(box_or_rect) == 4:
        raw = tuple(box_or_rect)
    else:
        return None
    try:
        vals = tuple(float(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in vals):
        return None
    return vals  # type: ignore[return-value]


def _converter_rect_pdf_para_norm(
    rect: Any,
    media_or_crop_box: Any,
    rotation_deg: int = 0,
) -> tuple[float, float, float, float] | None:
    """Converte /Rect PDF (bottom-up) para (x, y, w, h) normalizado [0..1] top-down."""
    rect_vals = _extrair_quatro_floats(rect)
    box_vals = _extrair_quatro_floats(media_or_crop_box)
    if rect_vals is None or box_vals is None:
        return None

    bx0, by0, bx1, by1 = box_vals
    box_left, box_right = min(bx0, bx1), max(bx0, bx1)
    box_bottom, box_top = min(by0, by1), max(by0, by1)
    bw = box_right - box_left
    bh = box_top - box_bottom
    if bw <= 1e-6 or bh <= 1e-6:
        return None

    rx0, ry0, rx1, ry1 = rect_vals
    left, right = min(rx0, rx1), max(rx0, rx1)
    bottom, top = min(ry0, ry1), max(ry0, ry1)

    rot = int(rotation_deg) % 360
    corners_u: list[float] = []
    corners_v: list[float] = []
    for cx, cy in ((left, bottom), (left, top), (right, bottom), (right, top)):
        nx = (cx - box_left) / bw
        ny = (box_top - cy) / bh
        if rot == 90:
            u, v = 1.0 - ny, nx
        elif rot == 180:
            u, v = 1.0 - nx, 1.0 - ny
        elif rot == 270:
            u, v = ny, 1.0 - nx
        else:
            u, v = nx, ny
        corners_u.append(u)
        corners_v.append(v)

    x0 = max(0.0, min(1.0, min(corners_u)))
    y0 = max(0.0, min(1.0, min(corners_v)))
    x1 = max(0.0, min(1.0, max(corners_u)))
    y1 = max(0.0, min(1.0, max(corners_v)))
    w = x1 - x0
    h = y1 - y0
    if w < _MIN_NORM_W or h < _MIN_NORM_H:
        return None
    return (round(x0, 6), round(y0, 6), round(w, 6), round(h, 6))


def _iou_caixas(a: dict[str, Any] | tuple[float, float, float, float], b: dict[str, Any] | tuple[float, float, float, float]) -> float:
    """Calcula Intersection-over-Union entre duas caixas (x, y, w, h)."""
    if isinstance(a, dict):
        ax, ay, aw, ah = float(a["x"]), float(a["y"]), float(a["w"]), float(a["h"])
    else:
        ax, ay, aw, ah = (float(v) for v in a)
    if isinstance(b, dict):
        bx, by, bw, bh = float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"])
    else:
        bx, by, bw, bh = (float(v) for v in b)

    ix0 = max(ax, bx)
    iy0 = max(ay, by)
    ix1 = min(ax + aw, bx + bw)
    iy1 = min(ay + ah, by + bh)
    iw = max(0.0, ix1 - ix0)
    ih = max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, aw) * max(0.0, ah)
    area_b = max(0.0, bw) * max(0.0, bh)
    union = area_a + area_b - inter
    return inter / union if union > 1e-12 else 0.0


def _limpar_label_campo(tu_val: Any, t_val: Any, fallback_idx: int) -> str:
    """Extrai label legivel preferindo /TU sobre /T e limpando prefixos tecnicos."""
    raw = ""
    if tu_val is not None:
        raw = str(tu_val).strip()
    if not raw and t_val is not None:
        raw = str(t_val).strip()
    if raw:
        parts = [p for p in raw.split(".") if p.strip()]
        cleaned = parts[-1] if parts else raw
        cleaned = _BRACKET_INDEX_RE.sub("", cleaned)
        cleaned = _TECH_PREFIX_RE.sub("", cleaned)
        cleaned = _UNDERSCORE_DOT_RE.sub(" ", cleaned)
        cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
        if cleaned:
            return cleaned[:_MAX_LABEL_LEN]
    return f"Campo {fallback_idx}"


def _montar_nome_tecnico_campo(annot_obj: Any, t_val: Any) -> str:
    """Retorna o nome tecnico (/T ou cadeia curta de /Parent) do campo."""
    if t_val is not None:
        text = str(t_val).strip()
        if text:
            return text[:_MAX_LABEL_LEN]
    parent_t = _resolver_campo_herdado(annot_obj, "/T")
    if parent_t is not None:
        text = str(parent_t).strip()
        if text:
            return text[:_MAX_LABEL_LEN]
    return ""


def _extrair_campos_pagina(
    page: Any,
    p_idx: int,
) -> list[dict[str, Any]]:
    """Extrai campos de texto AcroForm (/FT == /Tx) validos de uma unica pagina."""
    annots_raw = _resolver_objeto(page.get("/Annots"))
    if not annots_raw:
        return []

    box = getattr(page, "cropbox", None)
    if box is None:
        box = getattr(page, "mediabox", None)
    if box is None:
        return []

    rot_raw = _resolver_objeto(page.get("/Rotate")) or 0
    try:
        rotation_deg = int(rot_raw) % 360
    except (TypeError, ValueError):
        rotation_deg = 0

    candidates: list[dict[str, Any]] = []
    for annot_ref in annots_raw:
        annot = _resolver_objeto(annot_ref)
        if not isinstance(annot, dict):
            continue
        subtype = str(_resolver_objeto(annot.get("/Subtype")) or "")
        if subtype != "/Widget":
            continue

        ft_raw = _resolver_campo_herdado(annot, "/FT")
        if str(ft_raw or "") != "/Tx":
            continue

        flags_raw = _resolver_objeto(annot.get("/F")) or 0
        try:
            annot_flags = int(flags_raw)
        except (TypeError, ValueError):
            annot_flags = 0
        # Bit 1 (value 2): Hidden; Bit 5 (value 32): NoView
        if (annot_flags & 2) or (annot_flags & 32):
            continue

        ff_raw = _resolver_campo_herdado(annot, "/Ff") or 0
        try:
            field_flags = int(ff_raw)
        except (TypeError, ValueError):
            field_flags = 0
        # Bit 0 (value 1): ReadOnly
        if field_flags & 1:
            continue

        rect_obj = _resolver_objeto(annot.get("/Rect"))
        norm_rect = _converter_rect_pdf_para_norm(rect_obj, box, rotation_deg)
        if norm_rect is None:
            continue
        x, y, w, h = norm_rect

        is_multiline = bool(field_flags & (1 << 12))
        q_raw = _resolver_campo_herdado(annot, "/Q")
        try:
            q_val = int(q_raw) if q_raw is not None else 0
        except (TypeError, ValueError):
            q_val = 0
        align = _ALIGN_BY_QUADDING.get(q_val, "left")

        tu_val = _resolver_campo_herdado(annot, "/TU")
        t_val = _resolver_campo_herdado(annot, "/T")
        field_name = _montar_nome_tecnico_campo(annot, t_val)

        entry: dict[str, Any] = {
            "page": p_idx,
            "page_index": p_idx,
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "tu": tu_val,
            "t": t_val,
            "multiline": is_multiline,
            "field_name": field_name,
            "align": align,
            "valign": "top" if is_multiline else "middle",
            "bg_fill": "transparent",
            "text": "",
        }
        if any(_iou_caixas(entry, existing) > _DEDUP_IOU_THRESHOLD for existing in candidates):
            continue
        candidates.append(entry)

    return candidates


def extrair_campos_acroform_pdf(
    pdf_path: str | Path,
    *,
    page_index: int | None = None,
) -> dict[str, Any]:
    """Extrai campos preenchiveis de texto (/FT=/Tx) de um PDF de forma deterministica."""
    from pypdf import PdfReader

    path_obj = Path(pdf_path)
    if not path_obj.is_file():
        raise FileNotFoundError(f"Arquivo PDF nao encontrado: {path_obj}")

    reader = PdfReader(str(path_obj))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            pass

    page_count = len(reader.pages)
    if page_index is None:
        target_pages = list(range(page_count))
    else:
        if isinstance(page_index, bool) or not isinstance(page_index, int):
            raise ValueError(f"page_index invalido (esperado int ou None): {page_index!r}")
        if page_index < 0 or page_index >= page_count:
            raise IndexError(
                f"page_index {page_index} fora do intervalo (0..{max(0, page_count - 1)})."
            )
        target_pages = [page_index]

    raw_entries: list[dict[str, Any]] = []
    for p_idx in target_pages:
        raw_entries.extend(_extrair_campos_pagina(reader.pages[p_idx], p_idx))

    raw_entries.sort(key=lambda item: (item["page_index"], round(item["y"], 2), item["x"]))

    label_counts: dict[str, int] = {}
    regions: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_entries, start=1):
        base_label = _limpar_label_campo(entry.pop("tu"), entry.pop("t"), idx)
        key = base_label.casefold()
        seen_count = label_counts.get(key, 0) + 1
        label_counts[key] = seen_count
        if seen_count > 1:
            suffix = f" ({seen_count})"
            label = f"{base_label[: _MAX_LABEL_LEN - len(suffix)]}{suffix}"
        else:
            label = base_label
        entry["label"] = label
        regions.append(entry)

    pages_with_fields = sorted({int(r["page_index"]) for r in regions})
    return {
        "regions": regions,
        "total_found": len(regions),
        "pages_with_fields": pages_with_fields,
        "has_acroform": len(regions) > 0,
    }
