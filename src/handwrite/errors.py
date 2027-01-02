"""Catalogo estruturado de erros, cancelamento cooperativo e nomes padrao localizados (stdlib pura)."""

from __future__ import annotations

import errno
import math
import re
from pathlib import Path
from typing import Any


class OperationCancelledError(Exception):
    """Excecao levantada quando uma operacao longa e cancelada cooperativamente pelo usuario."""


CANONICAL_ERROR_CODES: tuple[str, ...] = (
    "file_not_found",
    "permission_denied",
    "invalid_path",
    "disk_full",
    "out_of_memory",
    "pdf_encrypted",
    "pdf_invalid",
    "pdf_no_text",
    "image_invalid",
    "doc_invalid",
    "project_invalid",
    "profile_not_found",
    "profile_readonly",
    "profile_exists",
    "profile_name_invalid",
    "empty_text",
    "no_document",
    "no_regions",
    "no_pages",
    "invalid_glyph",
    "scan_no_markers",
    "scan_failed",
    "export_failed",
    "operation_cancelled",
    "unexpected",
)

DEFAULT_ERROR_MESSAGES: dict[str, str] = {
    "file_not_found": "Arquivo não encontrado.",
    "permission_denied": "Permissão negada para acessar o arquivo ou pasta.",
    "invalid_path": "Caminho ou nome de arquivo inválido.",
    "disk_full": "Espaço em disco insuficiente (disco cheio) para concluir a operação.",
    "out_of_memory": "Memória insuficiente para concluir a operação.",
    "pdf_encrypted": "O arquivo PDF está protegido por senha e não pode ser aberto.",
    "pdf_invalid": "O arquivo PDF é inválido ou está corrompido.",
    "pdf_no_text": "O arquivo PDF não contém texto selecionável.",
    "image_invalid": "A imagem é inválida, corrompida ou não é suportada.",
    "doc_invalid": "O documento é inválido ou não é suportado.",
    "project_invalid": "O arquivo de projeto .hwpy é inválido ou está corrompido.",
    "profile_not_found": "Perfil de caligrafia não encontrado.",
    "profile_readonly": "Este perfil é somente leitura e não pode ser modificado.",
    "profile_exists": "Já existe um perfil com este nome.",
    "profile_name_invalid": "Nome de perfil inválido.",
    "empty_text": "Não há texto para renderizar ou exportar.",
    "no_document": "Nenhum PDF ou imagem está carregado.",
    "no_regions": "Nenhuma região encontrada para executar esta operação.",
    "no_pages": "Nenhuma página disponível para esta operação.",
    "invalid_glyph": "Desenho de glifo inválido ou vazio.",
    "scan_no_markers": (
        "Não foi possível detectar os marcadores da folha-guia. "
        "Verifique o scan ou selecione o arquivo layout*.json manualmente."
    ),
    "scan_failed": "Não foi possível processar as folhas escaneadas.",
    "export_failed": "Não foi possível concluir a exportação.",
    "operation_cancelled": "Operação cancelada pelo usuário.",
    "unexpected": "Ocorreu um erro inesperado.",
}

_CONTEXT_DEFAULT_CODE: dict[str, str] = {
    "project": "project_invalid",
    "pdf": "pdf_invalid",
    "doc": "doc_invalid",
    "image": "image_invalid",
    "glyph": "invalid_glyph",
    "scan": "scan_failed",
    "export": "export_failed",
    "profile": "profile_name_invalid",
}

_DEFAULT_FILENAMES: dict[str, dict[str, str]] = {
    "project": {
        "pt-BR": "projeto.hwpy",
        "en": "project.hwpy",
        "es": "proyecto.hwpy",
        "ru": "проект.hwpy",
        "fr": "projet.hwpy",
    },
    "pdf_export": {
        "pt-BR": "documento.pdf",
        "en": "document.pdf",
        "es": "documento.pdf",
        "ru": "документ.pdf",
        "fr": "document.pdf",
    },
    "pdf_regions_export": {
        "pt-BR": "lista_preenchida.pdf",
        "en": "filled_document.pdf",
        "es": "documento_relleno.pdf",
        "ru": "заполненный_документ.pdf",
        "fr": "document_rempli.pdf",
    },
    "cbz_export": {
        "pt-BR": "quadrinho.cbz",
        "en": "comic.cbz",
        "es": "comic.cbz",
        "ru": "комикс.cbz",
        "fr": "bd.cbz",
    },
    "guide_sheet": {
        "pt-BR": "folha_guia.pdf",
        "en": "guide_sheet.pdf",
        "es": "hoja_guia.pdf",
        "ru": "шаблон_почерка.pdf",
        "fr": "feuille_guide.pdf",
    },
}

_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_ERRNO_PREFIX_RE = re.compile(r"^\s*\[errno\s+\d+\]", re.IGNORECASE)
_ERROR_CODE_RE = re.compile(r"[a-z0-9_]+")
_TRACEBACK_MARKER = "traceback (most recent call last)"


def _normalize_error_code(code: str | None) -> str:
    raw = str(code or "").strip()
    if raw.startswith("errors."):
        raw = raw[len("errors.") :]
    return raw if _ERROR_CODE_RE.fullmatch(raw) else "unexpected"


def _normalize_filename_lang(lang: str | None) -> str:
    raw = str(lang or "").strip().lower().replace("_", "-")
    if raw in ("pt", "pt-br") or raw.startswith("pt-"):
        return "pt-BR"
    if raw == "en" or raw.startswith("en-"):
        return "en"
    if raw == "es" or raw.startswith("es-"):
        return "es"
    if raw == "ru" or raw.startswith("ru-"):
        return "ru"
    if raw == "fr" or raw.startswith("fr-"):
        return "fr"
    return "pt-BR"


def _sanitize_error_params(params: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in params.items():
        if value is None:
            continue
        k = str(key)
        if isinstance(value, bool):
            clean[k] = value
        elif isinstance(value, int):
            clean[k] = value
        elif isinstance(value, float):
            if math.isfinite(value):
                clean[k] = value
        elif isinstance(value, str):
            clean[k] = value
        elif isinstance(value, Path):
            clean[k] = value.name or str(value)
        else:
            clean[k] = str(value)
    return clean


def _is_safe_fallback_detail(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if "\n" in stripped or "\r" in stripped:
        return False
    if _TRACEBACK_MARKER in stripped.lower():
        return False
    if _ERRNO_PREFIX_RE.match(stripped):
        return False
    return len(stripped) <= 240


def make_error(
    code: str,
    fallback_msg: str | None = None,
    *,
    cancelled: bool = False,
    extra: dict[str, Any] | None = None,
    **params: Any,
) -> dict[str, Any]:
    """Cria payload de erro padronizado preservando retrocompatibilidade com res['error']."""
    clean_code = _normalize_error_code(code)
    clean_params = _sanitize_error_params(params)

    msg: str | None = None
    if isinstance(fallback_msg, str):
        candidate = fallback_msg.strip()
        if candidate and _TRACEBACK_MARKER not in candidate.lower():
            msg = candidate
    if not msg:
        msg = DEFAULT_ERROR_MESSAGES.get(
            clean_code, DEFAULT_ERROR_MESSAGES["unexpected"]
        )

    out: dict[str, Any] = {}
    if extra:
        out.update(extra)
    out["ok"] = False
    out["error"] = msg
    out["error_code"] = clean_code
    out["error_params"] = clean_params
    if cancelled or clean_code == "operation_cancelled":
        out["cancelled"] = True
    return out


def _infer_error_code(exc: BaseException, default_code: str, context: str | None) -> tuple[str, bool, bool]:
    """Retorna (codigo_mapeado, cancelado, caiu_no_default)."""
    if isinstance(exc, (OperationCancelledError, InterruptedError)):
        return "operation_cancelled", True, False
    if isinstance(exc, MemoryError):
        return "out_of_memory", False, False
    if isinstance(exc, IsADirectoryError):
        return "invalid_path", False, False

    low = str(exc or "").strip().lower()

    if isinstance(exc, PermissionError):
        if any(tok in low for tok in ("somente-leitura", "somente leitura", "readonly", "read-only", "demo")):
            return "profile_readonly", False, False
        return "permission_denied", False, False

    if isinstance(exc, FileNotFoundError):
        if "perfil" in low or "metadados.json" in low:
            return "profile_not_found", False, False
        if (
            "nenhum pdf" in low
            or "nenhum documento" in low
            or ("nenhum" in low and "lista" in low)
        ):
            return "no_document", False, False
        return "file_not_found", False, False

    if isinstance(exc, OSError):
        err_no = getattr(exc, "errno", None)
        if err_no == errno.ENOSPC or any(
            tok in low for tok in ("no space left", "disk full", "disco cheio")
        ):
            return "disk_full", False, False
        if err_no in (errno.EACCES, errno.EPERM):
            return "permission_denied", False, False
        if err_no == errno.ENOENT:
            return "file_not_found", False, False
        if err_no in (errno.EINVAL, errno.ENAMETOOLONG, errno.EISDIR, errno.ENOTDIR):
            return "invalid_path", False, False
        return _normalize_error_code(default_code), False, True

    if any(tok in low for tok in ("senha", "password", "criptografad", "encrypted")):
        return "pdf_encrypted", False, False
    if any(tok in low for tok in ("sem texto", "no_text")):
        return "pdf_no_text", False, False
    if any(tok in low for tok in ("fiducia", "marcador", "omr")):
        return "scan_no_markers", False, False
    if any(tok in low for tok in ("somente-leitura", "somente leitura", "readonly", "read-only")):
        return "profile_readonly", False, False
    if "perfil" in low and any(
        tok in low for tok in ("ja existe", "já existe", "duplicado", "exists")
    ):
        return "profile_exists", False, False
    if "perfil" in low and any(
        tok in low for tok in ("nao encontrado", "não encontrado", "disponivel", "disponível")
    ):
        return "profile_not_found", False, False
    if "perfil" in low and any(
        tok in low for tok in ("nome", "invalido", "inválido", "vazio")
    ):
        return "profile_name_invalid", False, False
    if (
        "unc" in low
        or "fora das pastas" in low
        or "reservado" in low
        or "nome de arquivo invalido" in low
        or (
            "caminho" in low
            and any(tok in low for tok in ("invalido", "inválido", "bloqueado"))
        )
    ):
        return "invalid_path", False, False
    if any(
        tok in low for tok in ("glifo", "canvas vazio", "desenho vazio", "baseline_ratio")
    ):
        return "invalid_glyph", False, False
    if any(
        tok in low
        for tok in (
            "nenhuma regiao",
            "nenhuma região",
            "regiao nao encontrada",
            "região não encontrada",
        )
    ):
        return "no_regions", False, False
    if any(
        tok in low
        for tok in ("nenhuma pagina", "nenhuma página", "nao possui paginas", "não possui páginas")
    ):
        return "no_pages", False, False
    if "texto vazio" in low:
        return "empty_text", False, False
    if "pdf" in low and any(
        tok in low
        for tok in (
            "invalido",
            "inválido",
            "corrompid",
            "invalid",
            "excede",
            "nao pode ser",
            "não pode ser",
            "diverge",
        )
    ):
        return "pdf_invalid", False, False
    if ("projeto" in low or "hwpy" in low) and any(
        tok in low
        for tok in (
            "invalido",
            "inválido",
            "corrompid",
            "schema",
            "extensao",
            "extensão",
            "json",
        )
    ):
        return "project_invalid", False, False
    exc_type_low = type(exc).__name__.lower()
    if (
        "decompressionbomb" in exc_type_low
        or "unidentifiedimage" in exc_type_low
        or any(tok in low for tok in ("imagem", "figura", "png", "decompressionbomb", "unidentifiedimage"))
    ):
        return "image_invalid", False, False
    if "documento" in low and any(
        tok in low for tok in ("invalido", "inválido", "nao suportad", "não suportad", "vazio")
    ):
        return "doc_invalid", False, False

    if context:
        ctx_code = _CONTEXT_DEFAULT_CODE.get(str(context).strip().lower())
        if ctx_code:
            return ctx_code, False, True

    return _normalize_error_code(default_code), False, True


def map_exception_to_error(
    exc: BaseException,
    *,
    default_code: str = "unexpected",
    context: str | None = None,
    extra: dict[str, Any] | None = None,
    **extra_params: Any,
) -> dict[str, Any]:
    """Converte excecao Python em payload de erro estruturado e seguro."""
    code, is_cancelled, fell_back = _infer_error_code(exc, default_code, context)
    raw_msg = str(exc or "").strip()
    fallback_msg: str | None = None
    if fell_back and _is_safe_fallback_detail(raw_msg):
        fallback_msg = raw_msg
    return make_error(
        code,
        fallback_msg=fallback_msg,
        cancelled=is_cancelled,
        extra=extra,
        **extra_params,
    )


def get_default_filename(kind: str, lang: str = "pt-BR") -> str:
    """Retorna nome padrao localizado e seguro para o sistema de arquivos do Windows."""
    norm_kind = str(kind or "").strip().lower()
    table = _DEFAULT_FILENAMES.get(norm_kind) or _DEFAULT_FILENAMES["pdf_export"]
    norm_lang = _normalize_filename_lang(lang)
    candidate = table.get(norm_lang) or table["pt-BR"]
    safe = _UNSAFE_FILENAME_RE.sub("_", candidate).strip(" .")
    return safe or table["pt-BR"]
