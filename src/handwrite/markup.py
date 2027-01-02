"""Parser de destaques inline, blocos de imagem e validacao estrita de figuras."""

from __future__ import annotations

import base64
import binascii
import io
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from handwrite.paper import DOCUMENT_MAX_PIXELS
from handwrite.latex import (
    RenderItem,
    _LATEX_LEVEL3_ENVS,
    _eh_escapado_stream,
    _encontrar_fechamento_delimitador,
    _encontrar_fechamento_dolar_simples,
    _encontrar_fim_ambiente,
    _ler_comando_ambiente,
)

ALLOWED_FIGURE_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
)
ALLOWED_FIGURE_PIL_FORMATS: dict[str, str] = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
    "BMP": "image/bmp",
    "TIFF": "image/tiff",
}
FIGURE_MAX_BYTES = 50 * 1024 * 1024  # 50 MiB (consistente com DROP_MAX_FILE_BYTES)
MAX_PROJECT_FIGURES = 64  # consistente com DROP_MAX_FILES
FIGURE_WIDTH_MIN = 0.20
FIGURE_WIDTH_MAX = 1.00
FIGURE_WIDTH_DEFAULT = 0.75

DEFAULT_HIGHLIGHT_HEX = "#FFF176"

PEN_COLOR_ALIASES: dict[str, str] = {
    "preto": "#141414",
    "preta": "#141414",
    "black": "#141414",
    "azul": "#1D4ED8",
    "blue": "#1D4ED8",
    "vermelho": "#B91C1C",
    "vermelha": "#B91C1C",
    "red": "#B91C1C",
    "verde": "#15803D",
    "green": "#15803D",
    "roxo": "#6D28D9",
    "roxa": "#6D28D9",
    "purple": "#6D28D9",
    "marrom": "#78350F",
    "brown": "#78350F",
    "laranja": "#C2410C",
    "orange": "#C2410C",
    "cinza": "#4B5563",
    "gray": "#4B5563",
    "grey": "#4B5563",
}

HIGHLIGHT_COLOR_ALIASES: dict[str, str] = {
    "amarelo": "#FFF176",
    "amarela": "#FFF176",
    "yellow": "#FFF176",
    "verde": "#B9F6CA",
    "green": "#B9F6CA",
    "rosa": "#F8BBD0",
    "pink": "#F8BBD0",
    "azul": "#B3E5FC",
    "blue": "#B3E5FC",
    "laranja": "#FFCC80",
    "orange": "#FFCC80",
    "roxo": "#E1BEE7",
    "roxa": "#E1BEE7",
    "lilas": "#E1BEE7",
    "lilás": "#E1BEE7",
    "purple": "#E1BEE7",
}

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_SAFE_FIGURE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_IMAGE_BLOCK_LINE_RE = re.compile(r"^\[img:([^\]]+)\]$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_OPEN_TAG_RE = re.compile(r"^\[(cor|color|hl|u|s)(?:=([^\]]*))?\]$", re.IGNORECASE)
_CLOSE_TAG_RE = re.compile(r"^\[/(cor|color|hl|u|s)\]$", re.IGNORECASE)


def _hex_to_rgb(cor_hex: str) -> tuple[int, int, int]:
    s = cor_hex.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def parse_named_or_hex_color(
    raw: str,
    aliases: dict[str, str],
) -> tuple[int, int, int] | None:
    """Resolve alias nomeado ou cor hexadecimal (#RGB / #RRGGBB); None se invalido."""
    if raw is None:
        return None
    token = str(raw).strip()
    if not token:
        return None
    low = token.lower()
    if low in aliases:
        return _hex_to_rgb(aliases[low])
    if _HEX_COLOR_RE.match(token):
        return _hex_to_rgb(token)
    return None


@dataclass(frozen=True)
class SpanStyle:
    """Estilo de caderno aplicado a um caractere ou token renderizado."""

    highlight_rgb: tuple[int, int, int] | None = None
    underline: bool = False
    strikethrough: bool = False


DEFAULT_SPAN_STYLE = SpanStyle()


@dataclass(frozen=True)
class StyledChar:
    """Caractere com cor de caneta RGB e estilo de caderno inline."""

    char: str
    rgb: tuple[int, int, int]
    style: SpanStyle = DEFAULT_SPAN_STYLE


@dataclass(frozen=True)
class ImageBlock:
    """Bloco de figura [img:ID|largura=...|legenda=...] em linha dedicada."""

    image_id: str
    width_ratio: float = FIGURE_WIDTH_DEFAULT
    caption: str | None = None
    caption_rgb: tuple[int, int, int] = (20, 20, 20)
    caption_styled: tuple[StyledChar, ...] | None = None
    align: str = "center"


def is_safe_figure_id(raw_id: str) -> bool:
    """Retorna True somente se o ID for seguro (sem path traversal ou caracteres proibidos)."""
    if not isinstance(raw_id, str):
        return False
    cleaned = raw_id.strip()
    if not cleaned:
        return False
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned or ":" in cleaned or "\x00" in cleaned:
        return False
    return bool(_SAFE_FIGURE_ID_RE.match(cleaned))


def validate_figure_id(raw_id: str) -> str:
    """Valida e normaliza um ID de figura, lancando ValueError se inseguro."""
    cleaned = str(raw_id or "").strip()
    if not is_safe_figure_id(cleaned):
        raise ValueError(f"ID de figura invalido ou inseguro: {raw_id!r}")
    return cleaned


def resolve_figure_in_dir(image_id: str, pasta_imagens: str | Path) -> Path:
    """Resolve image_id estritamente dentro de pasta_imagens (bloqueia escapes e symlinks)."""
    safe_id = validate_figure_id(image_id)
    base = Path(pasta_imagens).resolve()
    if not base.is_dir():
        raise FileNotFoundError(f"Pasta de imagens nao encontrada: {pasta_imagens}")

    suffix = Path(safe_id).suffix.lower()
    candidates: list[Path] = []
    if suffix:
        if suffix not in ALLOWED_FIGURE_EXTS:
            raise ValueError(
                f"Extensao de figura nao suportada para {safe_id!r}: {suffix}"
            )
        candidates.append(base / safe_id)
    else:
        for ext in sorted(ALLOWED_FIGURE_EXTS):
            candidates.append(base / f"{safe_id}{ext}")

    for cand in candidates:
        try:
            exists_or_link = cand.exists() or cand.is_symlink()
        except OSError:
            continue
        if not exists_or_link:
            continue
        resolved = cand.resolve()
        if not resolved.is_relative_to(base):
            raise ValueError(
                f"Acesso fora de pasta_imagens bloqueado para figura: {safe_id!r}"
            )
        if not resolved.is_file():
            continue
        if resolved.stat().st_size > FIGURE_MAX_BYTES:
            max_mb = max(1, FIGURE_MAX_BYTES // (1024 * 1024))
            raise ValueError(f"Figura {safe_id!r} excede o limite de {max_mb} MB.")
        return resolved

    raise FileNotFoundError(
        f"Figura {safe_id!r} nao encontrada em pasta_imagens ({base})."
    )


def decode_figure_base64(
    content_b64: str,
    *,
    max_bytes: int = FIGURE_MAX_BYTES,
) -> bytes:
    """Decodifica base64 (ou data URL) de figura validando limite de tamanho."""
    if not isinstance(content_b64, str) or not content_b64.strip():
        raise ValueError("Conteudo base64 de figura invalido.")
    b64_str = content_b64.strip()
    if b64_str[:5].lower() == "data:" and "," in b64_str:
        b64_str = b64_str.split(",", 1)[1]
    max_b64_len = max_bytes * 4 // 3 + 16
    if len(b64_str) > max_b64_len:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(f"Figura excede o limite de {max_mb} MB.")
    if any(ch.isspace() for ch in b64_str):
        b64_str = _WHITESPACE_RE.sub("", b64_str)
    if not b64_str:
        raise ValueError("Conteudo base64 de figura vazio.")
    if len(b64_str) > max_b64_len:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(f"Figura excede o limite de {max_mb} MB.")
    try:
        raw = base64.b64decode(b64_str, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Conteudo base64 de figura invalido.") from exc
    if not raw:
        raise ValueError("Arquivo de figura vazio.")
    if len(raw) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(f"Figura excede o limite de {max_mb} MB.")
    return raw


def open_validated_figure_bytes(
    raw: bytes,
    *,
    max_bytes: int = FIGURE_MAX_BYTES,
) -> tuple[Image.Image, str]:
    """Abre bytes de imagem validando formato permitido e aplica exif_transpose."""
    if not raw:
        raise ValueError("Arquivo de figura vazio.")
    if len(raw) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(f"Figura excede o limite de {max_mb} MB.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            fmt = (im.format or "").upper()
            if fmt not in ALLOWED_FIGURE_PIL_FORMATS:
                raise ValueError(
                    f"Formato de imagem nao suportado para figura: {fmt or 'desconhecido'}."
                )
            w0, h0 = im.size
            if w0 <= 0 or h0 <= 0:
                raise ValueError("Imagem de figura com dimensoes invalidas.")
            if w0 * h0 > DOCUMENT_MAX_PIXELS:
                raise ValueError("Imagem de figura excede o limite maximo de pixels permitido.")
            transposed = ImageOps.exif_transpose(im)
            try:
                copied = transposed.copy()
                copied.load()
            finally:
                if transposed is not im:
                    transposed.close()
    except ValueError:
        raise
    except Image.DecompressionBombError as exc:
        raise ValueError("Imagem de figura excede o limite maximo de pixels permitido.") from exc
    except Exception as exc:
        raise ValueError(f"Nao foi possivel decodificar a imagem da figura: {exc}") from exc
    return copied, ALLOWED_FIGURE_PIL_FORMATS[fmt]


def load_figure_image_from_value(
    value: Any,
    *,
    max_bytes: int = FIGURE_MAX_BYTES,
) -> Image.Image:
    """Carrega figura exclusivamente de PIL.Image, bytes, dict(data_b64) ou str base64.

    NUNCA interpreta strings como caminho de arquivo no disco.
    """
    if isinstance(value, Image.Image):
        return value.copy()
    if isinstance(value, (bytes, bytearray)):
        img, _ = open_validated_figure_bytes(bytes(value), max_bytes=max_bytes)
        return img
    if isinstance(value, dict):
        b64 = value.get("data_b64") or value.get("content_b64")
        if b64 is None:
            raise ValueError("Entrada de figura nao contem 'data_b64'.")
        raw = decode_figure_base64(str(b64), max_bytes=max_bytes)
        img, _ = open_validated_figure_bytes(raw, max_bytes=max_bytes)
        return img
    if isinstance(value, str):
        raw = decode_figure_base64(value, max_bytes=max_bytes)
        img, _ = open_validated_figure_bytes(raw, max_bytes=max_bytes)
        return img
    raise ValueError(f"Tipo invalido para figura: {type(value).__name__}")


def _parse_width_ratio(raw_val: str) -> float:
    s = str(raw_val or "").strip()
    if not s:
        return FIGURE_WIDTH_DEFAULT
    is_pct = s.endswith("%")
    num_str = s[:-1].strip() if is_pct else s
    num_str = num_str.replace(",", ".")
    try:
        val = float(num_str)
    except ValueError:
        return FIGURE_WIDTH_DEFAULT
    if not math.isfinite(val) or val <= 0:
        return FIGURE_WIDTH_DEFAULT
    if is_pct or val > 1.0:
        ratio = val / 100.0
    else:
        ratio = val
    return max(FIGURE_WIDTH_MIN, min(FIGURE_WIDTH_MAX, ratio))


def _find_balanced_image_body_bounds(chars: Sequence[str]) -> tuple[int, int] | None:
    """Localiza o corpo interno de [img:...] respeitando colchetes balanceados."""
    n = len(chars)
    start = 0
    while start < n and chars[start] in (" ", "\t", "\r"):
        start += 1
    end = n
    while end > start and chars[end - 1] in (" ", "\t", "\r"):
        end -= 1
    if end - start <= 6:
        return None
    if "".join(chars[start : start + 5]).lower() != "[img:":
        return None
    if chars[end - 1] != "]":
        return None

    depth = 0
    k = start
    while k < end:
        ch = chars[k]
        if ch == "\\" and k + 1 < end and chars[k + 1] in ("\\", "[", "]"):
            k += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                return None
            if depth == 0 and k != end - 1:
                return None
        k += 1

    if depth != 0:
        return None
    return start + 5, end - 1


def _split_image_parts_stream(
    body_stream: list[tuple[str, tuple[int, int, int]]],
    *,
    latex: bool = True,
) -> list[list[tuple[str, tuple[int, int, int]]]]:
    """Divide o corpo de [img:...] por '|' apenas no nivel raiz (fora de [] e $...$)."""
    parts: list[list[tuple[str, tuple[int, int, int]]]] = [[]]
    depth_br = 0
    n = len(body_stream)
    k = 0
    while k < n:
        if latex and body_stream[k][0] == "$" and not _eh_escapado_stream(body_stream, k):
            if k + 1 < n and body_stream[k + 1][0] == "$":
                close_dd = _encontrar_fechamento_delimitador(body_stream, k + 2, ("$", "$"))
                if close_dd is not None:
                    parts[-1].extend(body_stream[k : close_dd + 2])
                    k = close_dd + 2
                    continue
                parts[-1].append(body_stream[k])
                parts[-1].append(body_stream[k + 1])
                k += 2
                continue
            close_s = _encontrar_fechamento_dolar_simples(body_stream, k)
            if close_s is not None:
                parts[-1].extend(body_stream[k : close_s + 1])
                k = close_s + 1
                continue

        ch = body_stream[k][0]
        if ch == "\\" and k + 1 < n and body_stream[k + 1][0] in ("\\", "[", "]", "|"):
            parts[-1].append(body_stream[k])
            parts[-1].append(body_stream[k + 1])
            k += 2
            continue
        if ch == "[":
            depth_br += 1
        elif ch == "]" and depth_br > 0:
            depth_br -= 1
        elif ch == "|" and depth_br == 0:
            parts.append([])
            k += 1
            continue
        parts[-1].append(body_stream[k])
        k += 1
    return parts


def _strip_pair_stream(
    items: list[tuple[str, tuple[int, int, int]]],
) -> list[tuple[str, tuple[int, int, int]]]:
    ini = 0
    fim = len(items)
    while ini < fim and items[ini][0] in (" ", "\t", "\r"):
        ini += 1
    while fim > ini and items[fim - 1][0] in (" ", "\t", "\r"):
        fim -= 1
    return items[ini:fim]


def parse_image_block_line(
    line_text: str,
    caption_rgb: tuple[int, int, int] = (20, 20, 20),
) -> ImageBlock | None:
    """Interpreta uma linha dedicada [img:ID|largura=75%|legenda=...]."""
    bounds = _find_balanced_image_body_bounds(line_text)
    if bounds is None:
        return None
    body_start, body_end = bounds
    body_stream = [(ch, caption_rgb) for ch in line_text[body_start:body_end]]
    parts = _split_image_parts_stream(body_stream, latex=True)
    image_id = "".join(ch for ch, _ in parts[0]).strip()
    if not image_id:
        return None

    width_ratio = FIGURE_WIDTH_DEFAULT
    caption: str | None = None
    align = "center"
    for part in parts[1:]:
        eq_idx = next((idx for idx, (ch, _) in enumerate(part) if ch == "="), None)
        if eq_idx is None:
            continue
        key_norm = "".join(ch for ch, _ in part[:eq_idx]).strip().lower()
        val_clean = "".join(ch for ch, _ in part[eq_idx + 1 :]).strip()
        if key_norm in ("largura", "width"):
            width_ratio = _parse_width_ratio(val_clean)
        elif key_norm in ("alinhar", "align"):
            align = val_clean.lower()
            if align in ("left", "esquerda"):
                align = "left"
            elif align in ("center", "centro"):
                align = "center"
            elif align in ("right", "direita"):
                align = "right"
            else:
                align = "center"
        elif key_norm in ("legenda", "caption"):
            caption = val_clean if val_clean else None

    return ImageBlock(
        image_id=image_id,
        width_ratio=width_ratio,
        caption=caption,
        caption_rgb=caption_rgb,
        align=align,
    )


def parse_image_block_stream(
    line_stream: list[tuple[str, tuple[int, int, int]]],
    *,
    latex: bool = True,
    default_rgb: tuple[int, int, int] = (20, 20, 20),
) -> ImageBlock | None:
    """Interpreta [img:...] a partir de stream (char, rgb), preservando estilos na legenda."""
    bounds = _find_balanced_image_body_bounds([ch for ch, _ in line_stream])
    if bounds is None:
        return None
    body_start, body_end = bounds
    body_stream = line_stream[body_start:body_end]
    parts = _split_image_parts_stream(body_stream, latex=latex)
    image_id = "".join(ch for ch, _ in parts[0]).strip()
    if not image_id:
        return None

    width_ratio = FIGURE_WIDTH_DEFAULT
    caption: str | None = None
    caption_styled: tuple[StyledChar, ...] | None = None
    align = "center"
    caption_rgb = line_stream[0][1] if line_stream else default_rgb

    for part in parts[1:]:
        eq_idx = next((idx for idx, (ch, _) in enumerate(part) if ch == "="), None)
        if eq_idx is None:
            continue
        key_norm = "".join(ch for ch, _ in part[:eq_idx]).strip().lower()
        val_stream = _strip_pair_stream(part[eq_idx + 1 :])
        if key_norm in ("largura", "width"):
            width_ratio = _parse_width_ratio("".join(ch for ch, _ in val_stream))
        elif key_norm in ("alinhar", "align"):
            align_value = "".join(ch for ch, _ in val_stream).strip().lower()
            align = {
                "left": "left",
                "esquerda": "left",
                "center": "center",
                "centro": "center",
                "right": "right",
                "direita": "right",
            }.get(align_value, "center")
        elif key_norm in ("legenda", "caption"):
            if val_stream:
                caption_rgb = val_stream[0][1]
                cap_parsed = parse_inline_spans(val_stream, latex=latex)
                caption_styled = tuple(cap_parsed) if cap_parsed else None
                cap_text = "".join(sc.char for sc in cap_parsed)
                caption = cap_text if cap_text else None
            else:
                caption = None
                caption_styled = None

    return ImageBlock(
        image_id=image_id,
        width_ratio=width_ratio,
        caption=caption,
        caption_rgb=caption_rgb,
        caption_styled=caption_styled,
        align=align,
    )


def _canonical_tag_kind(name: str) -> str:
    low = name.lower()
    if low in ("cor", "color"):
        return "cor"
    return low


def _try_parse_tag_at(
    stream: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> tuple[str, str, str | None, int] | None:
    """Tenta ler tag inline [tag] / [tag=val] / [/tag] a partir de pos.

    Retorna (direction 'open'|'close', canonical_kind, value_or_none, end_pos_exclusive)
    ou None se nao for uma tag valida.
    """
    n = len(stream)
    if pos >= n or stream[pos][0] != "[":
        return None
    max_len = 48
    limit = min(n, pos + max_len)
    close_idx: int | None = None
    for j in range(pos + 1, limit):
        ch = stream[j][0]
        if ch == "\n" or ch == "[":
            return None
        if ch == "]":
            close_idx = j
            break
    if close_idx is None:
        return None
    raw_tag = "".join(ch for ch, _ in stream[pos : close_idx + 1])
    m_open = _OPEN_TAG_RE.match(raw_tag)
    if m_open:
        kind = _canonical_tag_kind(m_open.group(1))
        arg = m_open.group(2)
        if kind == "cor" and (arg is None or not arg.strip()):
            return None
        if kind in ("u", "s") and arg is not None:
            return None
        return ("open", kind, arg.strip() if arg is not None else None, close_idx + 1)
    m_close = _CLOSE_TAG_RE.match(raw_tag)
    if m_close:
        kind = _canonical_tag_kind(m_close.group(1))
        return ("close", kind, None, close_idx + 1)
    return None


def _latex_span_end(
    stream: list[tuple[str, tuple[int, int, int]]],
    pos: int,
) -> int | None:
    """Se houver trecho LaTeX nao escapado em pos, retorna indice exclusivo do fim."""
    n = len(stream)
    if pos >= n or _eh_escapado_stream(stream, pos):
        return None
    ch = stream[pos][0]
    if ch == "$":
        if pos + 1 < n and stream[pos + 1][0] == "$":
            close_pos = _encontrar_fechamento_delimitador(stream, pos + 2, ("$", "$"))
            return (close_pos + 2) if close_pos is not None else None
        close_pos = _encontrar_fechamento_dolar_simples(stream, pos)
        return (close_pos + 1) if close_pos is not None else None
    if ch == "\\" and pos + 1 < n:
        nxt = stream[pos + 1][0]
        if nxt == "(":
            close_pos = _encontrar_fechamento_delimitador(stream, pos + 2, ("\\", ")"))
            return (close_pos + 2) if close_pos is not None else None
        if nxt == "[":
            close_pos = _encontrar_fechamento_delimitador(stream, pos + 2, ("\\", "]"))
            return (close_pos + 2) if close_pos is not None else None
        env_name, after_begin = _ler_comando_ambiente(stream, pos, "begin")
        if env_name in _LATEX_LEVEL3_ENVS:
            body, after_end = _encontrar_fim_ambiente(stream, after_begin, env_name)
            return after_end if body is not None else None
    return None


def _resolve_open_tag_value(kind: str, arg: str | None) -> tuple[bool, Any]:
    """Valida e resolve o valor de uma tag de abertura (cor/hl/u/s)."""
    if kind == "cor":
        resolved = parse_named_or_hex_color(arg or "", PEN_COLOR_ALIASES)
        if resolved is None:
            return False, None
        return True, resolved
    if kind == "hl":
        if arg is None or not arg.strip():
            return True, _hex_to_rgb(DEFAULT_HIGHLIGHT_HEX)
        resolved = parse_named_or_hex_color(arg, HIGHLIGHT_COLOR_ALIASES)
        if resolved is None:
            return False, None
        return True, resolved
    return True, True


def _preindex_inline_spans(
    stream: list[tuple[str, tuple[int, int, int]]],
    *,
    latex: bool,
) -> tuple[dict[int, tuple[str, str, Any, int]], dict[int, int], set[int]]:
    """Pre-indexa em passagem O(N) pares de tags inline, trechos LaTeX e '$$' abertos."""
    matched_tags: dict[int, tuple[str, str, Any, int]] = {}
    latex_spans: dict[int, int] = {}
    unclosed_dd: set[int] = set()
    open_stacks: dict[str, list[tuple[int, Any, int]]] = {}

    no_dd_close = False
    no_paren_close = False
    no_bracket_close = False

    n = len(stream)
    i = 0
    while i < n:
        if latex and not _eh_escapado_stream(stream, i):
            ch = stream[i][0]
            if ch == "$":
                if i + 1 < n and stream[i + 1][0] == "$":
                    if not no_dd_close:
                        close_pos = _encontrar_fechamento_delimitador(
                            stream, i + 2, ("$", "$")
                        )
                        if close_pos is not None:
                            latex_spans[i] = close_pos + 2
                            i = close_pos + 2
                            continue
                        no_dd_close = True
                    unclosed_dd.add(i)
                    i += 2
                    continue
                close_pos = _encontrar_fechamento_dolar_simples(stream, i)
                if close_pos is not None:
                    latex_spans[i] = close_pos + 1
                    i = close_pos + 1
                    continue
            elif ch == "\\" and i + 1 < n:
                nxt = stream[i + 1][0]
                if nxt == "(":
                    if not no_paren_close:
                        close_pos = _encontrar_fechamento_delimitador(
                            stream, i + 2, ("\\", ")")
                        )
                        if close_pos is not None:
                            latex_spans[i] = close_pos + 2
                            i = close_pos + 2
                            continue
                        no_paren_close = True
                elif nxt == "[":
                    if not no_bracket_close:
                        close_pos = _encontrar_fechamento_delimitador(
                            stream, i + 2, ("\\", "]")
                        )
                        if close_pos is not None:
                            latex_spans[i] = close_pos + 2
                            i = close_pos + 2
                            continue
                        no_bracket_close = True
                else:
                    env_name, after_begin = _ler_comando_ambiente(stream, i, "begin")
                    if env_name in _LATEX_LEVEL3_ENVS:
                        body, after_end = _encontrar_fim_ambiente(
                            stream, after_begin, env_name
                        )
                        if body is not None:
                            latex_spans[i] = after_end
                            i = after_end
                            continue

        if stream[i][0] == "[":
            parsed = _try_parse_tag_at(stream, i)
            if parsed is not None:
                direction, kind, arg, end_pos = parsed
                if direction == "open":
                    valid, value = _resolve_open_tag_value(kind, arg)
                    if valid:
                        open_stacks.setdefault(kind, []).append((i, value, end_pos))
                        i = end_pos
                        continue
                else:
                    stack_kind = open_stacks.get(kind)
                    if stack_kind:
                        open_pos, open_val, open_end = stack_kind.pop()
                        matched_tags[open_pos] = ("open", kind, open_val, open_end)
                        matched_tags[i] = ("close", kind, None, end_pos)
                        i = end_pos
                        continue

        i += 1

    return matched_tags, latex_spans, unclosed_dd


def _has_closing_tag(
    stream: list[tuple[str, tuple[int, int, int]]],
    start_pos: int,
    target_kind: str,
    *,
    latex: bool,
) -> bool:
    """Verifica por lookahead com contagem de profundidade se ha [/target_kind] fora de LaTeX."""
    n = len(stream)
    depth = 1
    i = start_pos
    while i < n:
        if latex and not _eh_escapado_stream(stream, i):
            if stream[i][0] == "$" and i + 1 < n and stream[i + 1][0] == "$":
                close_pos = _encontrar_fechamento_delimitador(
                    stream, i + 2, ("$", "$")
                )
                if close_pos is not None:
                    i = close_pos + 2
                else:
                    i += 2
                continue
            math_end = _latex_span_end(stream, i)
            if math_end is not None:
                i = math_end
                continue
        if stream[i][0] == "[":
            parsed = _try_parse_tag_at(stream, i)
            if parsed is not None:
                direction, kind, arg, end_pos = parsed
                if kind == target_kind:
                    if direction == "open":
                        valid, _ = _resolve_open_tag_value(kind, arg)
                        if valid:
                            depth += 1
                    else:
                        depth -= 1
                        if depth == 0:
                            return True
                i = end_pos
                continue
        i += 1
    return False


def _active_style_and_rgb(
    stack: list[tuple[str, Any]],
    fallback_rgb: tuple[int, int, int],
) -> tuple[tuple[int, int, int], SpanStyle]:
    rgb = fallback_rgb
    highlight_rgb: tuple[int, int, int] | None = None
    underline = False
    strikethrough = False
    for kind, value in stack:
        if kind == "cor":
            rgb = value
        elif kind == "hl":
            highlight_rgb = value
        elif kind == "u":
            underline = True
        elif kind == "s":
            strikethrough = True
    if highlight_rgb is None and not underline and not strikethrough:
        return rgb, DEFAULT_SPAN_STYLE
    return rgb, SpanStyle(
        highlight_rgb=highlight_rgb,
        underline=underline,
        strikethrough=strikethrough,
    )


def parse_inline_spans(
    stream: list[tuple[str, tuple[int, int, int]]],
    *,
    latex: bool = True,
) -> list[StyledChar]:
    """Interpreta tags inline de caderno sem interferir em expressoes LaTeX.

    Tags suportadas (case-insensitive):
    - [cor=nome|#RRGGBB]...[/cor] e [color=nome|#RRGGBB]...[/color]
    - [hl]...[/hl] e [hl=nome|#RRGGBB]...[/hl]
    - [u]...[/u]
    - [s]...[/s]

    Tags malformadas, cores invalidas, aberturas sem fechamento e fechamentos
    orfaos sao emitidos literalmente como texto normal.
    """
    matched_tags, latex_spans, unclosed_dd = _preindex_inline_spans(
        stream, latex=latex
    )
    out: list[StyledChar] = []
    stack: list[tuple[str, Any]] = []
    n = len(stream)
    i = 0

    while i < n:
        if latex:
            math_end = latex_spans.get(i)
            if math_end is not None:
                for k in range(i, math_end):
                    ch, base_rgb = stream[k]
                    eff_rgb, eff_style = _active_style_and_rgb(stack, base_rgb)
                    out.append(StyledChar(ch, eff_rgb, eff_style))
                i = math_end
                continue
            if i in unclosed_dd:
                for k in range(i, min(i + 2, n)):
                    ch, base_rgb = stream[k]
                    eff_rgb, eff_style = _active_style_and_rgb(stack, base_rgb)
                    out.append(StyledChar(ch, eff_rgb, eff_style))
                i += 2
                continue

        tag_entry = matched_tags.get(i)
        if tag_entry is not None:
            direction, kind, value, end_pos = tag_entry
            if direction == "open":
                stack.append((kind, value))
            else:
                for s_idx in range(len(stack) - 1, -1, -1):
                    if stack[s_idx][0] == kind:
                        stack.pop(s_idx)
                        break
            i = end_pos
            continue

        ch, base_rgb = stream[i]
        eff_rgb, eff_style = _active_style_and_rgb(stack, base_rgb)
        out.append(StyledChar(ch, eff_rgb, eff_style))
        i += 1

    return out


def split_styled_runs(
    styled_chars: list[StyledChar],
) -> list[tuple[list[tuple[str, tuple[int, int, int]]], SpanStyle]]:
    """Agrupa StyledChars consecutivos que compartilham o mesmo SpanStyle."""
    if not styled_chars:
        return []
    runs: list[tuple[list[tuple[str, tuple[int, int, int]]], SpanStyle]] = []
    cur_items: list[tuple[str, tuple[int, int, int]]] = [
        (styled_chars[0].char, styled_chars[0].rgb)
    ]
    cur_style = styled_chars[0].style
    for sc in styled_chars[1:]:
        if sc.style == cur_style:
            cur_items.append((sc.char, sc.rgb))
        else:
            runs.append((cur_items, cur_style))
            cur_items = [(sc.char, sc.rgb)]
            cur_style = sc.style
    runs.append((cur_items, cur_style))
    return runs


def apply_style_to_render_item(item: RenderItem, style: SpanStyle) -> RenderItem:
    """Estampa SpanStyle em um RenderItem (Niveis 1, 2 e 3)."""
    if style == DEFAULT_SPAN_STYLE:
        return item
    return replace(
        item,
        highlight_rgb=style.highlight_rgb,
        underline=style.underline,
        strikethrough=style.strikethrough,
    )
