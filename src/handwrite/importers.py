"""Importadores offline de documentos (.docx, .md, .txt, .pdf) para o handwrite-py.

Todos os imports pesados (``pypdf``, ``PIL`` via ``handwrite.markup``) sao feitos
de forma lazy dentro das funcoes para preservar ``tests/test_lazy_imports.py``.
"""

from __future__ import annotations

import math
import posixpath
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from handwrite.profiles import reject_unc_path

SUPPORTED_IMPORT_EXTS: frozenset[str] = frozenset(
    {".docx", ".md", ".markdown", ".txt", ".pdf"}
)
DROP_DOCUMENT_EXTS: frozenset[str] = frozenset({".docx", ".md", ".markdown", ".txt"})

MAX_DOCX_COMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_DOCX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MiB
MAX_DOCX_ENTRIES = 1000
MAX_DOCX_COMPRESSION_RATIO = 100.0
_RATIO_CHECK_MIN_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_XML_PART_BYTES = 20 * 1024 * 1024  # 20 MiB
MAX_IMAGE_BYTES = 25 * 1024 * 1024  # 25 MiB
MAX_DOCX_IMAGES = 32
MAX_TEXT_FILE_BYTES = 15 * 1024 * 1024  # 15 MiB
MAX_PDF_FILE_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_PDF_PAGES = 200

_ZIP_READ_CHUNK_BYTES = 64 * 1024

_HEX6_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_XML_DANGEROUS_DECL_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_PAGE_NUMBER_LINE_RE = re.compile(
    r"^\s*(?:p(?:[áa]g(?:ina)?|age)?\.?\s*)?\d+(?:\s*(?:/|de|of)\s*\d+)?\s*$"
    r"|^\s*[-–—]\s*\d+\s*[-–—]\s*$",
    re.IGNORECASE,
)
_LIST_ITEM_RE = re.compile(
    r"^(?:[-*+•◦▪‣–—]\s+|\d+[.)]\s+|[A-Za-z][.)]\s+)"
)
_HEADING_STYLE_RE = re.compile(
    r"^(?:heading\s*[1-6]|t[íi]tulo\s*[1-6]|title|subtitle|subt[íi]tulo)$",
    re.IGNORECASE,
)
_DIGITS_RUN_RE = re.compile(r"\d+")
_BEGIN_ENV_RE = re.compile(r"\\begin\{([A-Za-z*]+)\}")
_END_ENV_RE = re.compile(r"\\end\{([A-Za-z*]+)\}")
_LEVEL3_ENV_NAMES: frozenset[str] = frozenset(
    {
        "pmatrix",
        "bmatrix",
        "vmatrix",
        "Bmatrix",
        "matrix",
        "cases",
        "aligned",
        "align",
        "align*",
    }
)
_NATIVE_TAG_RE = re.compile(
    r"(?im)^[ \t]*\[img:[^\n\]]+\][ \t]*$"
    r"|\[/?(?:cor|color|hl|u|s)(?:=[^\n\]]*)?\]"
)

_DOCX_HIGHLIGHT_MAP: dict[str, str] = {
    "yellow": "[hl]",
    "darkyellow": "[hl]",
    "green": "[hl=verde]",
    "darkgreen": "[hl=verde]",
    "magenta": "[hl=rosa]",
    "red": "[hl=rosa]",
    "darkred": "[hl=rosa]",
    "pink": "[hl=rosa]",
    "cyan": "[hl=azul]",
    "blue": "[hl=azul]",
    "darkblue": "[hl=azul]",
    "darkcyan": "[hl=azul]",
    "darkmagenta": "[hl=roxo]",
    "purple": "[hl=roxo]",
    "orange": "[hl=laranja]",
}
_DOCX_IGNORED_HIGHLIGHTS: frozenset[str] = frozenset(
    {"", "none", "white", "black"}
)

_MIME_DEFAULT_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
}


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _attr_by_local(elem: ET.Element, target: str) -> str | None:
    for key, val in elem.attrib.items():
        if _local_name(key) == target:
            return val
    return None


def _normalize_text(text: str) -> str:
    out = unicodedata.normalize("NFC", text)
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = out.replace("\u00a0", " ")
    out = out.translate(str.maketrans("", "", "\u200b\u200c\u200d\ufeff"))
    return out


def _decode_text_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _normalize_hex6(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _HEX6_RE.match(str(raw).strip())
    if not m:
        return None
    return f"#{m.group(1).upper()}"


def _is_neutral_ink_color(hex_color: str) -> bool:
    s = hex_color.lstrip("#")
    r = int(s[0:2], 16)
    g = int(s[2:4], 16)
    b = int(s[4:6], 16)
    hi = max(r, g, b)
    lo = min(r, g, b)
    if r <= 45 and g <= 45 and b <= 45:
        return True
    if hi <= 60 and (hi - lo) <= 15:
        return True
    if r >= 230 and g >= 230 and b >= 230:
        return True
    return False


def _merge_segments(
    raw_segments: list[tuple[str, str | None]] | list[dict[str, Any]],
) -> list[dict[str, str | None]]:
    merged: list[dict[str, str | None]] = []
    for item in raw_segments:
        if isinstance(item, dict):
            text = str(item.get("text") or "")
            color = _normalize_hex6(item.get("color"))
        else:
            text = str(item[0] or "")
            color = _normalize_hex6(item[1])
        if not text:
            continue
        if merged and merged[-1]["color"] == color:
            merged[-1]["text"] = f"{merged[-1]['text']}{text}"
        else:
            merged.append({"text": text, "color": color})
    return merged


def _collapse_excess_newlines_segments(
    segments: list[dict[str, str | None]],
) -> list[dict[str, str | None]]:
    """Colapsa 3+ quebras consecutivas em 2 preservando cores dos segmentos."""
    merged = _merge_segments(segments)
    if not merged:
        return []
    out: list[tuple[str, str | None]] = []
    nl_run = 0
    for seg in merged:
        text = seg["text"] or ""
        color = seg["color"]
        buf: list[str] = []
        for ch in text:
            if ch == "\n":
                nl_run += 1
                if nl_run <= 2:
                    buf.append(ch)
            else:
                nl_run = 0
                buf.append(ch)
        if buf:
            out.append(("".join(buf), color))
    result = _merge_segments(out)
    # Remove quebras de linha iniciais/finais globais
    while result:
        first_txt = (result[0]["text"] or "").lstrip("\n")
        if first_txt:
            result[0]["text"] = first_txt
            break
        result.pop(0)
    while result:
        last_txt = (result[-1]["text"] or "").rstrip("\n")
        if last_txt:
            result[-1]["text"] = last_txt
            break
        result.pop()
    return result


def _validate_input_file(path: str | Path, max_bytes: int, label: str) -> Path:
    safe_str = reject_unc_path(path, "Caminho de documento")
    file_path = Path(safe_str)
    if not file_path.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {file_path}")
    size = file_path.stat().st_size
    if size <= 0:
        raise ValueError(f"Arquivo {label} vazio: {file_path.name}")
    if size > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(
            f"Arquivo {label} excede o limite de {max_mb} MB: {file_path.name}"
        )
    return file_path


# ---------------------------------------------------------------------------
# Seguranca ZIP / XML para .docx
# ---------------------------------------------------------------------------


def _validate_zip_entry_name(name: str) -> None:
    if not name or "\x00" in name or ":" in name:
        raise ValueError(f"Entrada insegura no arquivo .docx: {name!r}")
    if name.startswith("/") or name.startswith("\\"):
        raise ValueError(f"Caminho absoluto bloqueado no arquivo .docx: {name!r}")
    parts = re.split(r"[/\\]", name)
    if any(part == ".." for part in parts):
        raise ValueError(f"Path traversal bloqueado no arquivo .docx: {name!r}")


def _validate_docx_archive(zf: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = zf.infolist()
    if len(infos) > MAX_DOCX_ENTRIES:
        raise ValueError(
            f"Arquivo .docx excede o limite de {MAX_DOCX_ENTRIES} entradas internas."
        )

    total_uncompressed = 0
    by_name: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        _validate_zip_entry_name(info.filename)
        file_size = int(info.file_size)
        compress_size = int(info.compress_size)
        if file_size < 0 or compress_size < 0:
            raise ValueError(f"Metadados invalidos no .docx: {info.filename!r}")
        total_uncompressed += file_size
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            max_mb = max(1, MAX_DOCX_UNCOMPRESSED_BYTES // (1024 * 1024))
            raise ValueError(
                f"Arquivo .docx excede o limite total descompactado de {max_mb} MB (possivel zip-bomb)."
            )
        if file_size > _RATIO_CHECK_MIN_BYTES:
            if compress_size <= 0:
                raise ValueError(
                    f"Taxa de compressao suspeita no .docx para {info.filename!r} (possivel zip-bomb)."
                )
            ratio = file_size / float(compress_size)
            if ratio > MAX_DOCX_COMPRESSION_RATIO:
                raise ValueError(
                    f"Taxa de compressao suspeita ({ratio:.1f}x) no .docx para {info.filename!r} (possivel zip-bomb)."
                )
        norm_key = info.filename.replace("\\", "/")
        by_name[norm_key] = info
    return by_name


def _read_zip_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    max_bytes: int,
) -> bytes:
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(_ZIP_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                max_mb = max(1, max_bytes // (1024 * 1024))
                raise ValueError(
                    f"Entrada {info.filename!r} excede o limite real de {max_mb} MB ao descompactar."
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _parse_safe_xml(raw_bytes: bytes, part_name: str) -> ET.Element:
    if _XML_DANGEROUS_DECL_RE.search(raw_bytes):
        raise ValueError(
            f"Declaracao XML insegura (DOCTYPE/ENTITY) bloqueada em {part_name!r}."
        )
    try:
        return ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"XML invalido em {part_name!r}: {exc}") from exc


def _resolve_docx_media_target(target: str) -> str | None:
    raw = str(target or "").strip().replace("\\", "/")
    if not raw or "\x00" in raw or ":" in raw:
        return None
    if raw.startswith("/"):
        joined = raw.lstrip("/")
    else:
        joined = posixpath.normpath(posixpath.join("word", raw))
    if joined.startswith("../") or "/../" in joined or joined == "..":
        return None
    if not joined.lower().startswith("word/media/"):
        return None
    return joined


def _parse_docx_relationships(
    zf: zipfile.ZipFile,
    infos_by_name: dict[str, zipfile.ZipInfo],
) -> dict[str, str]:
    rels_info = infos_by_name.get("word/_rels/document.xml.rels")
    if rels_info is None:
        return {}
    raw = _read_zip_member_bounded(zf, rels_info, MAX_XML_PART_BYTES)
    root = _parse_safe_xml(raw, "word/_rels/document.xml.rels")
    mapping: dict[str, str] = {}
    for elem in root.iter():
        if _local_name(elem.tag) != "Relationship":
            continue
        target_mode = (_attr_by_local(elem, "TargetMode") or "").strip().lower()
        if target_mode == "external":
            continue
        rel_id = _attr_by_local(elem, "Id")
        target = _attr_by_local(elem, "Target")
        if not rel_id or not target:
            continue
        resolved = _resolve_docx_media_target(target)
        if resolved:
            mapping[rel_id] = resolved
    return mapping


def _map_docx_highlight_tag(val: str | None) -> str | None:
    low = str(val or "").strip().lower()
    if low in _DOCX_IGNORED_HIGHLIGHTS:
        return None
    return _DOCX_HIGHLIGHT_MAP.get(low, "[hl]")


def _is_bool_prop_enabled(elem: ET.Element | None) -> bool:
    if elem is None:
        return False
    val = _attr_by_local(elem, "val")
    if val is None:
        return True
    return val.strip().lower() not in ("0", "false", "off", "none")


def _wrap_run_markup(
    text: str,
    *,
    hl_open: str | None,
    underline: bool,
    strike: bool,
) -> str:
    if not text or (not hl_open and not underline and not strike):
        return text

    open_tags = ""
    close_tags = ""
    if hl_open:
        open_tags += hl_open
        close_tags = f"[/hl]{close_tags}"
    if underline:
        open_tags += "[u]"
        close_tags = f"[/u]{close_tags}"
    if strike:
        open_tags += "[s]"
        close_tags = f"[/s]{close_tags}"

    parts = text.split("\n")
    wrapped: list[str] = []
    for part in parts:
        if part.strip():
            wrapped.append(f"{open_tags}{part}{close_tags}")
        else:
            wrapped.append(part)
    return "\n".join(wrapped)


def _extract_run_style(run_elem: ET.Element) -> tuple[str | None, str | None, bool, bool]:
    rpr = None
    for child in run_elem:
        if _local_name(child.tag) == "rPr":
            rpr = child
            break
    if rpr is None:
        return None, None, False, False

    color: str | None = None
    hl_open: str | None = None
    underline = False
    strike = False
    for prop in rpr:
        pname = _local_name(prop.tag)
        if pname == "highlight":
            hl_open = _map_docx_highlight_tag(_attr_by_local(prop, "val"))
        elif pname == "u":
            u_val = (_attr_by_local(prop, "val") or "single").strip().lower()
            underline = u_val != "none"
        elif pname in ("strike", "dstrike"):
            if _is_bool_prop_enabled(prop):
                strike = True
        elif pname == "color":
            raw_col = (_attr_by_local(prop, "val") or "").strip()
            if raw_col.lower() != "auto":
                norm = _normalize_hex6(raw_col)
                if norm and not _is_neutral_ink_color(norm):
                    color = norm
    return color, hl_open, underline, strike


def _extract_paragraph_flags(p_elem: ET.Element) -> tuple[bool, bool]:
    is_heading = False
    is_list = False
    for child in p_elem:
        if _local_name(child.tag) != "pPr":
            continue
        for prop in child:
            pname = _local_name(prop.tag)
            if pname == "pStyle":
                style_val = (_attr_by_local(prop, "val") or "").strip()
                if _HEADING_STYLE_RE.match(style_val):
                    is_heading = True
            elif pname == "numPr":
                is_list = True
    return is_heading, is_list


def _iter_docx_runs(container: ET.Element):
    """Percorre runs <w:r> em ordem de leitura, ignorando <w:del>."""
    for child in container:
        name = _local_name(child.tag)
        if name == "del":
            continue
        if name == "r":
            yield child
        elif name in ("hyperlink", "ins", "smartTag", "sdt", "sdtContent"):
            yield from _iter_docx_runs(child)


def _find_embed_rel_ids(elem: ET.Element) -> list[str]:
    rel_ids: list[str] = []
    for sub in elem.iter():
        sname = _local_name(sub.tag)
        if sname == "blip":
            embed = _attr_by_local(sub, "embed")
            if embed:
                rel_ids.append(embed)
        elif sname == "imagedata":
            rid = _attr_by_local(sub, "id")
            if rid:
                rel_ids.append(rid)
    return rel_ids


def _emit_styled_runs(
    tokens: list[tuple[str, str | None, str | None, bool, bool]],
    *,
    force_underline: bool = False,
) -> list[tuple[str, str | None]]:
    """Coalesce tokens adjacentes com o mesmo estilo e aplica tags inline."""
    coalesced: list[tuple[str, str | None, str | None, bool, bool]] = []
    for text, color, hl_open, underline, strike in tokens:
        if not text:
            continue
        eff_u = underline or force_underline
        if (
            coalesced
            and coalesced[-1][1] == color
            and coalesced[-1][2] == hl_open
            and coalesced[-1][3] == eff_u
            and coalesced[-1][4] == strike
        ):
            coalesced[-1] = (coalesced[-1][0] + text, color, hl_open, eff_u, strike)
        else:
            coalesced.append((text, color, hl_open, eff_u, strike))

    out: list[tuple[str, str | None]] = []
    for text, color, hl_open, eff_u, strike in coalesced:
        wrapped = _wrap_run_markup(
            text,
            hl_open=hl_open,
            underline=eff_u,
            strike=strike,
        )
        out.append((wrapped, color))
    return out


def import_docx(path: str | Path) -> dict[str, Any]:
    """Importa documento Word OOXML (.docx) preservando formatacao e imagens embutidas."""
    file_path = _validate_input_file(path, MAX_DOCX_COMPRESSED_BYTES, ".docx")
    warnings_list: list[str] = []
    warning_codes: list[str] = []
    figures: list[dict[str, Any]] = []
    extracted_segments: list[tuple[str, str | None]] = []

    def _add_warning(code: str, message: str) -> None:
        warnings_list.append(message)
        if code not in warning_codes:
            warning_codes.append(code)

    try:
        zf_ctx = zipfile.ZipFile(file_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"Arquivo .docx invalido ou corrompido: {exc}") from exc

    with zf_ctx as zf:
        infos_by_name = _validate_docx_archive(zf)
        doc_info = infos_by_name.get("word/document.xml")
        if doc_info is None:
            raise ValueError(
                "Arquivo .docx invalido: 'word/document.xml' nao encontrado."
            )

        doc_xml_bytes = _read_zip_member_bounded(zf, doc_info, MAX_XML_PART_BYTES)
        doc_root = _parse_safe_xml(doc_xml_bytes, "word/document.xml")
        rels_map = _parse_docx_relationships(zf, infos_by_name)

        body = None
        for child in doc_root:
            if _local_name(child.tag) == "body":
                body = child
                break
        if body is None:
            raise ValueError(
                "Arquivo .docx invalido: corpo (<w:body>) nao encontrado."
            )

        rel_to_placeholder: dict[str, str] = {}
        next_fig_idx = 1

        def _register_docx_image(rel_id: str) -> str | None:
            nonlocal next_fig_idx
            if rel_id in rel_to_placeholder:
                return rel_to_placeholder[rel_id]
            media_path = rels_map.get(rel_id)
            if not media_path:
                return None
            media_info = infos_by_name.get(media_path)
            if media_info is None:
                _add_warning(
                    "docx_image_skipped",
                    f"Imagem referenciada nao encontrada no .docx: {media_path}",
                )
                return None
            if len(figures) >= MAX_DOCX_IMAGES:
                _add_warning(
                    "docx_image_skipped",
                    f"Limite de {MAX_DOCX_IMAGES} imagens por .docx atingido; '{posixpath.basename(media_path)}' ignorada.",
                )
                return None
            try:
                raw_img = _read_zip_member_bounded(zf, media_info, MAX_IMAGE_BYTES)
            except ValueError as exc:
                _add_warning(
                    "docx_image_skipped",
                    f"Imagem '{posixpath.basename(media_path)}' ignorada: {exc}",
                )
                return None

            from handwrite.markup import open_validated_figure_bytes

            try:
                pil_img, mime = open_validated_figure_bytes(
                    raw_img, max_bytes=MAX_IMAGE_BYTES
                )
                try:
                    width, height = pil_img.size
                finally:
                    pil_img.close()
            except Exception as exc:
                _add_warning(
                    "docx_image_skipped",
                    f"Imagem '{posixpath.basename(media_path)}' ignorada: {exc}",
                )
                return None

            placeholder_id = f"docx_fig{next_fig_idx}"
            next_fig_idx += 1
            media_name = posixpath.basename(media_path) or f"{placeholder_id}.png"
            if not Path(media_name).suffix and mime in _MIME_DEFAULT_EXT:
                media_name = f"{media_name}{_MIME_DEFAULT_EXT[mime]}"
            figures.append(
                {
                    "id": placeholder_id,
                    "name": media_name,
                    "data": raw_img,
                    "mime": mime,
                    "width": int(width),
                    "height": int(height),
                }
            )
            rel_to_placeholder[rel_id] = placeholder_id
            return placeholder_id

        def _extract_paragraph_segments(p_elem: ET.Element) -> tuple[list[tuple[str, str | None]], bool]:
            is_heading, is_list = _extract_paragraph_flags(p_elem)
            run_tokens: list[tuple[str, str | None, str | None, bool, bool]] = []
            has_visible_text = False
            pending_images: list[str] = []

            for run in _iter_docx_runs(p_elem):
                color, hl_open, underline, strike = _extract_run_style(run)
                for node in run:
                    nname = _local_name(node.tag)
                    if nname == "t":
                        txt = _normalize_text(node.text or "")
                        if txt:
                            if txt.strip():
                                has_visible_text = True
                            run_tokens.append((txt, color, hl_open, underline, strike))
                    elif nname == "tab":
                        run_tokens.append(("\t", color, hl_open, underline, strike))
                    elif nname in ("br", "cr"):
                        run_tokens.append(("\n", color, hl_open, underline, strike))
                    elif nname in ("drawing", "pict"):
                        for rel_id in _find_embed_rel_ids(node):
                            fig_id = _register_docx_image(rel_id)
                            if fig_id:
                                pending_images.append(fig_id)

            segs: list[tuple[str, str | None]] = []
            if is_list and has_visible_text:
                segs.append(("- ", None))
            segs.extend(
                _emit_styled_runs(
                    run_tokens,
                    force_underline=(is_heading and has_visible_text),
                )
            )
            for fig_id in pending_images:
                if segs and not segs[-1][0].endswith("\n"):
                    segs.append(("\n", None))
                segs.append((f"[img:{fig_id}|largura=75%]\n", None))
            return segs, is_heading

        def _append_block_sep(sep: str) -> None:
            if not extracted_segments:
                return
            current_tail = "".join(t for t, _ in extracted_segments[-2:])
            if sep == "\n\n":
                if not current_tail.endswith("\n\n"):
                    extracted_segments.append(
                        ("\n" if current_tail.endswith("\n") else "\n\n", None)
                    )
            elif not current_tail.endswith("\n"):
                extracted_segments.append(("\n", None))

        for block in body:
            bname = _local_name(block.tag)
            if bname == "p":
                p_segs, is_heading = _extract_paragraph_segments(block)
                if not p_segs:
                    _append_block_sep("\n")
                    continue
                if is_heading:
                    _append_block_sep("\n\n")
                elif extracted_segments:
                    _append_block_sep("\n")
                extracted_segments.extend(p_segs)
                if is_heading:
                    _append_block_sep("\n\n")
            elif bname == "tbl":
                rows_out: list[str] = []
                for tr in block:
                    if _local_name(tr.tag) != "tr":
                        continue
                    cell_texts: list[str] = []
                    for tc in tr:
                        if _local_name(tc.tag) != "tc":
                            continue
                        p_lines: list[str] = []
                        for sub in tc:
                            if _local_name(sub.tag) == "p":
                                p_segs, _ = _extract_paragraph_segments(sub)
                                line = "".join(t for t, _ in p_segs).strip()
                                if line:
                                    p_lines.append(line)
                        cell_texts.append(" ".join(p_lines))
                    row_line = " | ".join(cell_texts).strip()
                    if row_line:
                        rows_out.append(row_line)
                if rows_out:
                    _append_block_sep("\n\n")
                    extracted_segments.append(("\n".join(rows_out), None))
                    _append_block_sep("\n\n")

    final_segments = _collapse_excess_newlines_segments(
        [{"text": t, "color": c} for t, c in extracted_segments]
    )
    return {
        "segments": final_segments,
        "figures": figures,
        "warnings": warnings_list,
        "warning_codes": warning_codes,
        "source_type": "docx",
        "filename": file_path.name,
    }


# ---------------------------------------------------------------------------
# Importador Markdown (.md / .markdown)
# ---------------------------------------------------------------------------


def _is_escaped(text: str, idx: int) -> bool:
    slashes = 0
    k = idx - 1
    while k >= 0 and text[k] == "\\":
        slashes += 1
        k -= 1
    return (slashes % 2) == 1


def _is_brl_currency_dollar(text: str, pos: int) -> bool:
    if pos < 1 or pos >= len(text) or text[pos] != "$":
        return False
    if text[pos - 1] != "R":
        return False
    if pos >= 2 and (text[pos - 2].isalnum() or text[pos - 2] in ("_", "\\", "$")):
        return False
    if pos + 1 >= len(text):
        return False
    nxt = text[pos + 1]
    return nxt.isdigit() or nxt in (" ", "\t")


def _find_env_end(text: str, start_pos: int, env_name: str) -> int | None:
    n = len(text)
    stack = [env_name]
    k = start_pos
    while k < n:
        if text[k] == "\\":
            if k + 1 < n and text[k + 1] == "\\":
                k += 2
                continue
            mb = _BEGIN_ENV_RE.match(text, k)
            if mb:
                stack.append(mb.group(1))
                k = mb.end()
                continue
            me = _END_ENV_RE.match(text, k)
            if me:
                if stack[-1] != me.group(1):
                    return None
                stack.pop()
                if not stack:
                    return me.end()
                k = me.end()
                continue
        k += 1
    return None


def _protect_latex_spans(text: str) -> tuple[str, list[str]]:
    placeholders: list[str] = []
    out: list[str] = []
    n = len(text)
    i = 0

    def _push(chunk: str) -> None:
        idx = len(placeholders)
        placeholders.append(chunk)
        out.append(f"\uE0F0L{idx}\uE0F1")

    while i < n:
        ch = text[i]
        if ch == "$" and not _is_escaped(text, i):
            if i + 1 < n and text[i + 1] == "$":
                j = i + 2
                close_pos: int | None = None
                while j + 1 < n:
                    if (
                        text[j] == "$"
                        and text[j + 1] == "$"
                        and not _is_escaped(text, j)
                    ):
                        close_pos = j
                        break
                    j += 1
                if close_pos is not None:
                    _push(text[i : close_pos + 2])
                    i = close_pos + 2
                    continue
                out.append("$$")
                i += 2
                continue

            if (
                i + 1 < n
                and text[i + 1] not in ("$", " ", "\t", "\n")
                and not _is_brl_currency_dollar(text, i)
            ):
                j = i + 1
                close_pos = None
                while j < n:
                    if text[j] == "\n":
                        break
                    if text[j] == "$" and not _is_escaped(text, j):
                        if j + 1 < n and text[j + 1] == "$":
                            j += 2
                            continue
                        if _is_brl_currency_dollar(text, j):
                            j += 1
                            continue
                        if text[j - 1] not in (" ", "\t", "\n") and not (
                            j + 1 < n and text[j + 1].isdigit()
                        ):
                            close_pos = j
                            break
                    j += 1
                if close_pos is not None:
                    _push(text[i : close_pos + 1])
                    i = close_pos + 1
                    continue

        if ch == "\\" and i + 1 < n and not _is_escaped(text, i):
            nxt = text[i + 1]
            if nxt in ("(", "["):
                close_seq = "\\)" if nxt == "(" else "\\]"
                j = i + 2
                close_pos = None
                while j + 1 < n:
                    if text[j : j + 2] == close_seq and not _is_escaped(text, j):
                        close_pos = j
                        break
                    j += 1
                if close_pos is not None:
                    _push(text[i : close_pos + 2])
                    i = close_pos + 2
                    continue
            mb = _BEGIN_ENV_RE.match(text, i)
            if mb and mb.group(1) in _LEVEL3_ENV_NAMES:
                end_env = _find_env_end(text, mb.end(), mb.group(1))
                if end_env is not None:
                    _push(text[i:end_env])
                    i = end_env
                    continue

        out.append(ch)
        i += 1

    return "".join(out), placeholders


def _protect_native_tags(text: str) -> tuple[str, list[str]]:
    placeholders: list[str] = []

    def _sub(match: re.Match[str]) -> str:
        raw = match.group(0)
        idx = len(placeholders)
        placeholders.append(raw)
        return f"\uE0F0N{idx}\uE0F1"

    return _NATIVE_TAG_RE.sub(_sub, text), placeholders


def convert_markdown_text(raw_text: str) -> str:
    """Converte Markdown para texto com tags nativas do HandwritePy preservando LaTeX."""
    text = _normalize_text(raw_text)

    # 1. Protege LaTeX antes de qualquer substituicao Markdown
    text, latex_placeholders = _protect_latex_spans(text)

    # 2. Remove cercas de bloco de codigo (``` e ```lang)
    text = re.sub(
        r"^[ \t]*```[a-zA-Z0-9_+-]*[ \t]*\n?", "", text, flags=re.MULTILINE
    )

    # 3. Protege tags nativas ja presentes
    text, tag_placeholders = _protect_native_tags(text)

    # 4. Traduz tags HTML simples e destaques Markdown suportados
    text = re.sub(r"(?is)<mark\b[^>]*>(.*?)</mark>", r"[hl]\1[/hl]", text)
    text = re.sub(r"(?is)<u\b[^>]*>(.*?)</u>", r"[u]\1[/u]", text)
    text = re.sub(r"(?is)<(?:s|del|strike)\b[^>]*>(.*?)</(?:s|del|strike)>", r"[s]\1[/s]", text)
    text = re.sub(r"==([^\n=]+?)==", r"[hl]\1[/hl]", text)
    text = re.sub(r"~~([^\n~]+?)~~", r"[s]\1[/s]", text)

    # 5. Imagens e links Markdown -> texto limpo
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    # 6. Processa linha a linha: titulos, listas, citacoes e reguas
    processed_lines: list[str] = []
    for raw_line in text.split("\n"):
        if re.match(r"^[ \t]*(?:\*{3,}|_{3,}|-{3,})[ \t]*$", raw_line):
            continue
        heading_match = re.match(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t]*#*$", raw_line)
        if heading_match:
            title_body = heading_match.group(1).strip()
            if title_body:
                if processed_lines and processed_lines[-1] != "":
                    processed_lines.append("")
                processed_lines.append(f"[u]{title_body}[/u]")
                processed_lines.append("")
            continue
        line = re.sub(r"^[ \t]*>[ \t]?", "", raw_line)
        line = re.sub(r"^([\t ]*)[*+•◦▪‣–—-][ \t]+", r"\1- ", line)
        processed_lines.append(line)

    text = "\n".join(processed_lines)

    # 7. Remove formatacao nao suportada (negrito/italico/codigo inline) sem perder conteudo
    text = text.replace("`", "")
    text = (
        text.replace("***", "")
        .replace("___", "")
        .replace("**", "")
        .replace("__", "")
    )
    text = re.sub(r"(?<!\w)\*([^\s*][^*]*?[^\s*]|[^\s*])\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^\s_][^_]*?[^\s_]|[^\s_])_(?!\w)", r"\1", text)

    # 8. Colapsa espacos multiplos e quebras excessivas
    cleaned_lines: list[str] = []
    for line in text.split("\n"):
        m = re.match(r"[ \t]*", line)
        indent = m.group(0) if m else ""
        body = re.sub(r"[ \t]+", " ", line[len(indent) :]).strip()
        cleaned_lines.append((indent + body) if body else "")
    text = "\n".join(cleaned_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")

    # 9. Restaura tags nativas e LaTeX intactos
    for idx, original in enumerate(tag_placeholders):
        text = text.replace(f"\uE0F0N{idx}\uE0F1", original)
    for idx, original in enumerate(latex_placeholders):
        text = text.replace(f"\uE0F0L{idx}\uE0F1", original)

    return text


def import_markdown(path: str | Path) -> dict[str, Any]:
    """Importa arquivo Markdown (.md/.markdown) convertendo para sintaxe nativa."""
    file_path = _validate_input_file(path, MAX_TEXT_FILE_BYTES, "Markdown")
    decoded = _decode_text_bytes(file_path.read_bytes())
    converted = convert_markdown_text(decoded)
    segments = _merge_segments([(converted, None)]) if converted else []
    return {
        "segments": segments,
        "figures": [],
        "warnings": [],
        "warning_codes": [],
        "source_type": "markdown",
        "filename": file_path.name,
    }


# ---------------------------------------------------------------------------
# Importador Texto Plano (.txt)
# ---------------------------------------------------------------------------


def import_text(path: str | Path) -> dict[str, Any]:
    """Importa arquivo texto plano (.txt) com fallback seguro de encoding e NFC."""
    file_path = _validate_input_file(path, MAX_TEXT_FILE_BYTES, "de texto")
    decoded = _decode_text_bytes(file_path.read_bytes())
    normalized = _normalize_text(decoded).strip("\n")
    segments = _merge_segments([(normalized, None)]) if normalized else []
    return {
        "segments": segments,
        "figures": [],
        "warnings": [],
        "warning_codes": [],
        "source_type": "text",
        "filename": file_path.name,
    }


# ---------------------------------------------------------------------------
# Importador Texto de PDF (A4-13)
# ---------------------------------------------------------------------------


def _parse_page_range(page_range: Any, total_pages: int) -> list[int]:
    """Resolve page_range (1-based inclusivo) em indices 0-based unicos e ordenados."""
    if total_pages <= 0:
        return []
    if page_range is None or page_range == "":
        return list(range(total_pages))

    indices: list[int] = []
    if isinstance(page_range, tuple) and len(page_range) == 2:
        start_1, end_1 = int(page_range[0]), int(page_range[1])
        lo = max(1, min(start_1, end_1))
        hi = min(total_pages, max(start_1, end_1))
        indices = [p - 1 for p in range(lo, hi + 1)]
    elif isinstance(page_range, str):
        for part in page_range.split(","):
            token = part.strip()
            if not token:
                continue
            if "-" in token:
                bounds = token.split("-", 1)
                start_1 = int(bounds[0].strip())
                end_1 = int(bounds[1].strip())
                lo = max(1, min(start_1, end_1))
                hi = min(total_pages, max(start_1, end_1))
                for p in range(lo, hi + 1):
                    indices.append(p - 1)
            else:
                p = int(token)
                if 1 <= p <= total_pages:
                    indices.append(p - 1)
    elif isinstance(page_range, (list, set)):
        for item in page_range:
            p = int(item)
            if 1 <= p <= total_pages:
                indices.append(p - 1)
    else:
        raise ValueError(f"page_range invalido: {page_range!r}")

    return sorted(set(indices))


def _line_signature(line: str) -> str:
    return _DIGITS_RUN_RE.sub("#", line.strip().lower())


def _is_standalone_page_number(line: str) -> bool:
    return bool(_PAGE_NUMBER_LINE_RE.match(line))


def _strip_repetitive_headers_footers(pages_lines: list[list[str]]) -> list[list[str]]:
    """Remove cabecalhos/rodapes repetitivos entre paginas (3+ paginas)."""
    n_pages = len(pages_lines)
    if n_pages < 3:
        return pages_lines

    threshold = max(2, math.ceil(n_pages * 0.6))
    header_counts: dict[str, int] = {}
    footer_counts: dict[str, int] = {}

    for lines in pages_lines:
        non_empty = [ln.strip() for ln in lines if ln.strip()]
        if not non_empty:
            continue
        top = non_empty[0]
        if len(top) <= 120:
            sig = _line_signature(top)
            header_counts[sig] = header_counts.get(sig, 0) + 1
        bottom = non_empty[-1]
        if len(bottom) <= 120 and len(non_empty) > 1:
            sig = _line_signature(bottom)
            footer_counts[sig] = footer_counts.get(sig, 0) + 1

    repeated_headers = {s for s, c in header_counts.items() if c >= threshold}
    repeated_footers = {s for s, c in footer_counts.items() if c >= threshold}

    cleaned_pages: list[list[str]] = []
    for lines in pages_lines:
        trimmed = list(lines)
        # Remove cabecalho repetitivo ou numero de pagina isolado no topo
        while trimmed and not trimmed[0].strip():
            trimmed.pop(0)
        if trimmed:
            top = trimmed[0].strip()
            if (
                len(top) <= 120
                and (
                    _line_signature(top) in repeated_headers
                    or _is_standalone_page_number(top)
                )
            ):
                trimmed.pop(0)
        # Remove rodape repetitivo ou numero de pagina isolado na base
        while trimmed and not trimmed[-1].strip():
            trimmed.pop()
        if trimmed:
            bottom = trimmed[-1].strip()
            if (
                len(bottom) <= 120
                and (
                    _line_signature(bottom) in repeated_footers
                    or _is_standalone_page_number(bottom)
                )
            ):
                trimmed.pop()
        cleaned_pages.append(trimmed)
    return cleaned_pages


def _is_likely_short_heading(line: str, next_line: str | None) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 65:
        return False
    if _LIST_ITEM_RE.match(stripped):
        return False
    if stripped[-1] in ".!?,;":
        return False
    if next_line is None or not next_line.strip():
        return True
    if stripped.isupper() and len(stripped) >= 3:
        return True
    return False


def _reflow_pdf_lines(lines: list[str]) -> str:
    """Une linhas quebradas artificialmente e deshifeniza quebras de palavra."""
    paragraphs: list[str] = []
    current = ""
    total = len(lines)

    for idx, raw_line in enumerate(lines):
        stripped = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not stripped:
            if current:
                paragraphs.append(current)
                current = ""
            continue

        if not current:
            current = stripped
            continue

        next_non_empty = lines[idx + 1].strip() if idx + 1 < total else None

        # Se nova linha e item de lista, quebra paragrafo
        if _LIST_ITEM_RE.match(stripped):
            paragraphs.append(current)
            current = stripped
            continue

        # Se linha anterior parece titulo curto (tudo maiusculo ou terminada em ':'), quebra
        if _is_likely_short_heading(current, stripped) and (
            current.isupper() or current.endswith(":")
        ):
            paragraphs.append(current)
            current = stripped
            continue

        # Deshifenizacao: palavra-\ncontinuacao -> palavracontinuacao
        if (
            len(current) >= 2
            and current.endswith("-")
            and current[-2].isalpha()
            and stripped[0].islower()
        ):
            current = f"{current[:-1]}{stripped}"
            continue

        # Junta linha quebrada no meio da frase
        if current[-1] not in ".!?:;":
            current = f"{current} {stripped}"
            continue

        # Caso a linha atual termine com pontuacao final, inicia novo paragrafo
        if next_non_empty is None or stripped[0].isupper() or len(current) < 60:
            paragraphs.append(current)
            current = stripped
        else:
            paragraphs.append(current)
            current = stripped

    if current:
        paragraphs.append(current)

    return "\n\n".join(paragraphs)


def import_pdf_text(
    path: str | Path,
    page_range: Any = None,
) -> dict[str, Any]:
    """Extrai texto limpo de PDF digital (A4-13) usando pypdf de forma lazy."""
    file_path = _validate_input_file(path, MAX_PDF_FILE_BYTES, "PDF")
    warnings_list: list[str] = []
    warning_codes: list[str] = []

    from pypdf import PdfReader

    try:
        reader = PdfReader(str(file_path))
    except Exception as exc:
        raise ValueError(f"Arquivo PDF invalido ou corrompido: {exc}") from exc

    if reader.is_encrypted:
        try:
            decrypt_res = reader.decrypt("")
        except Exception as exc:
            raise ValueError(
                f"O arquivo PDF '{file_path.name}' exige senha de usuario e nao pode ser lido."
            ) from exc
        if not decrypt_res:
            raise ValueError(
                f"O arquivo PDF '{file_path.name}' exige senha de usuario e nao pode ser lido."
            )

    total_pages = len(reader.pages)
    if total_pages <= 0:
        raise ValueError(f"O arquivo PDF '{file_path.name}' nao possui paginas.")

    selected_indices = _parse_page_range(page_range, total_pages)
    if len(selected_indices) > MAX_PDF_PAGES:
        selected_indices = selected_indices[:MAX_PDF_PAGES]
        warnings_list.append(
            f"PDF possui muitas paginas; extracao limitada as primeiras {MAX_PDF_PAGES} paginas."
        )
        warning_codes.append("pdf_pages_truncated")

    pages_lines: list[list[str]] = []
    non_ws_chars = 0
    for idx in selected_indices:
        try:
            raw_page_text = reader.pages[idx].extract_text() or ""
        except Exception:
            raw_page_text = ""
        norm_page = _normalize_text(raw_page_text)
        non_ws_chars += sum(1 for ch in norm_page if not ch.isspace())
        pages_lines.append(norm_page.split("\n"))

    if selected_indices and non_ws_chars < 3:
        warnings_list.append(
            "Este PDF parece ser escaneado (sem camada de texto selecionavel). "
            "Use o modo 'Preencher PDF (Regioes)' ou converta o texto com OCR antes de importar."
        )
        warning_codes.append("pdf_scanned_no_text")
        return {
            "segments": [],
            "figures": [],
            "warnings": warnings_list,
            "warning_codes": warning_codes,
            "source_type": "pdf",
            "filename": file_path.name,
            "page_count": total_pages,
        }

    cleaned_pages = _strip_repetitive_headers_footers(pages_lines)
    merged_blocks: list[str] = []
    for lines in cleaned_pages:
        block = _reflow_pdf_lines(lines).strip()
        if block:
            merged_blocks.append(block)

    final_text = re.sub(r"\n{3,}", "\n\n", "\n\n".join(merged_blocks)).strip("\n")
    segments = _merge_segments([(final_text, None)]) if final_text else []
    return {
        "segments": segments,
        "figures": [],
        "warnings": warnings_list,
        "warning_codes": warning_codes,
        "source_type": "pdf",
        "filename": file_path.name,
        "page_count": total_pages,
    }


def import_document_file(
    path: str | Path,
    *,
    page_range: Any = None,
) -> dict[str, Any]:
    """Despacha importacao de documento pela extensao (.docx, .md, .markdown, .txt, .pdf)."""
    safe_str = reject_unc_path(path, "Caminho de documento")
    file_path = Path(safe_str)
    ext = file_path.suffix.lower()
    if ext == ".docx":
        return import_docx(file_path)
    if ext in (".md", ".markdown"):
        return import_markdown(file_path)
    if ext == ".txt":
        return import_text(file_path)
    if ext == ".pdf":
        return import_pdf_text(file_path, page_range=page_range)
    raise ValueError(
        f"Extensao de documento nao suportada ({ext or 'sem extensao'}): {file_path.name}"
    )
