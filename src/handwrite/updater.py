"""Inspecao, validacao de integridade e limpeza passiva do updater.

Este modulo NAO realiza chamadas de rede nem troca automatica de executaveis.
"""

from __future__ import annotations

import hashlib
import hmac
import posixpath
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from handwrite.profiles import (
    _is_dir_writable,
    _is_portable_dir,
    resolve_writable_base_dir,
)

UPDATE_STAGING_SUBDIR = "updates"
SHA256_CHUNK_SIZE = 64 * 1024
PE_MAGIC = b"MZ"

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SHA256SUMS_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})[ \t]+[*]?(.+)$")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

_ORPHAN_FILE_SUFFIXES: frozenset[str] = frozenset(
    {".bak", ".tmp", ".part", ".download", ".old", ".exe", ".sha256"}
)
_ORPHAN_EXACT_NAMES: frozenset[str] = frozenset({"sha256sums.txt"})


def get_update_capabilities(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspeciona elegibilidade de auto-atualizacao sem criar diretorios ou usar rede."""
    is_frozen = bool(getattr(sys, "frozen", False))
    platform_name = str(sys.platform)
    resolved_base = (
        Path(base_dir).resolve()
        if base_dir is not None
        else resolve_writable_base_dir()
    )
    staging_path = resolved_base / UPDATE_STAGING_SUBDIR
    staging_writable = (
        _is_dir_writable(staging_path)
        if staging_path.is_dir()
        else _is_dir_writable(resolved_base)
    )

    exe_path: str | None = None
    exe_dir_writable = False
    is_portable = False
    if is_frozen:
        raw_exe = str(getattr(sys, "executable", "") or "").strip()
        if raw_exe:
            exe_p = Path(raw_exe).resolve()
            exe_path = str(exe_p)
            exe_dir = exe_p.parent
            exe_dir_writable = _is_dir_writable(exe_dir)
            is_portable = _is_portable_dir(exe_dir)

    if not is_frozen:
        can_self_update = False
        reason: str | None = "not_frozen"
    elif platform_name != "win32":
        can_self_update = False
        reason = "unsupported_platform"
    elif exe_path is None:
        can_self_update = False
        reason = "exe_path_unavailable"
    elif not exe_dir_writable:
        can_self_update = False
        reason = "exe_dir_not_writable"
    elif not staging_writable:
        can_self_update = False
        reason = "staging_dir_not_writable"
    else:
        can_self_update = True
        reason = None

    return {
        "is_frozen": is_frozen,
        "platform": platform_name,
        "exe_path": exe_path,
        "exe_dir_writable": exe_dir_writable,
        "is_portable": is_portable,
        "staging_dir": str(staging_path),
        "can_self_update": can_self_update,
        "reason": reason,
    }


def _normalize_manifest_filename(raw_name: str) -> str:
    """Valida e normaliza nome de arquivo vindo de um manifesto SHA256SUMS.txt."""
    name = raw_name.strip()
    while name.startswith("./") or name.startswith(".\\"):
        name = name[2:]
    if not name:
        raise ValueError("Nome de arquivo vazio no manifesto SHA-256.")
    if "\\" in name:
        raise ValueError(f"Nome de arquivo invalido no manifesto SHA-256: {raw_name!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError(
            f"Nome de arquivo com caracteres de controle no manifesto: {raw_name!r}"
        )
    if name.startswith("/") or posixpath.isabs(name):
        raise ValueError(
            f"Caminho absoluto nao permitido no manifesto SHA-256: {raw_name!r}"
        )
    if len(name) >= 2 and name[0].isalpha() and name[1] == ":":
        raise ValueError(
            f"Caminho absoluto nao permitido no manifesto SHA-256: {raw_name!r}"
        )
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(
            f"Segmento de caminho invalido no manifesto SHA-256: {raw_name!r}"
        )
    return name


def parse_sha256sums(content: str) -> dict[str, str]:
    """Interpreta manifesto SHA256SUMS.txt em dict {arquivo: digest_hex_minusculo}."""
    if not isinstance(content, str):
        raise ValueError("Conteudo do manifesto SHA-256 deve ser texto.")
    text = content.removeprefix("\ufeff")
    entries: dict[str, str] = {}

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _SHA256SUMS_LINE_RE.match(stripped)
        if not match:
            raise ValueError(
                f"Linha invalida no manifesto SHA-256 (linha {line_no}): {raw_line!r}"
            )
        digest = match.group(1).lower()
        filename = _normalize_manifest_filename(match.group(2))
        previous = entries.get(filename)
        if previous is not None and not hmac.compare_digest(previous, digest):
            raise ValueError(
                f"Entrada duplicada conflitante para {filename!r} no manifesto SHA-256."
            )
        entries[filename] = digest

    return entries


def compute_file_sha256(
    file_path: str | Path, *, chunk_size: int = SHA256_CHUNK_SIZE
) -> str:
    """Calcula SHA-256 de um arquivo em streaming."""
    if isinstance(chunk_size, bool) or chunk_size <= 0:
        raise ValueError("chunk_size deve ser um inteiro positivo.")
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {path}")
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def verify_file_sha256(file_path: str | Path, expected_sha256: str) -> bool:
    """Verifica SHA-256 de um arquivo em streaming com comparacao em tempo constante."""
    if not isinstance(expected_sha256, str):
        return False
    expected = expected_sha256.strip()
    if not _SHA256_HEX_RE.match(expected):
        return False
    path = Path(file_path)
    if not path.is_file():
        return False
    try:
        actual = compute_file_sha256(path)
    except OSError:
        return False
    return hmac.compare_digest(actual, expected.lower())


def verify_file_against_manifest(
    file_path: str | Path,
    manifest: str | dict[str, str],
    *,
    asset_name: str | None = None,
) -> dict[str, Any]:
    """Valida um arquivo local contra um manifesto SHA256SUMS.txt ou dicionario."""
    if isinstance(manifest, str):
        entries = parse_sha256sums(manifest)
    elif isinstance(manifest, dict):
        entries = {}
        for k, v in manifest.items():
            norm_k = _normalize_manifest_filename(str(k))
            if not isinstance(v, str) or not _SHA256_HEX_RE.match(v.strip()):
                raise ValueError(
                    f"Digest SHA-256 invalido para {norm_k!r} no manifesto."
                )
            entries[norm_k] = v.strip().lower()
    else:
        raise ValueError("Manifesto SHA-256 deve ser texto ou dicionario.")

    path = Path(file_path)
    target_name = asset_name if asset_name is not None else path.name
    expected = entries.get(target_name)
    if expected is None:
        return {
            "ok": False,
            "reason": "asset_missing_in_manifest",
            "expected": None,
            "actual": None,
        }

    expected_low = expected.lower()
    if not path.is_file():
        return {
            "ok": False,
            "reason": "file_not_found",
            "expected": expected_low,
            "actual": None,
        }

    try:
        actual = compute_file_sha256(path)
    except OSError:
        return {
            "ok": False,
            "reason": "file_read_error",
            "expected": expected_low,
            "actual": None,
        }

    if hmac.compare_digest(actual, expected_low):
        return {
            "ok": True,
            "reason": None,
            "expected": expected_low,
            "actual": actual,
        }
    return {
        "ok": False,
        "reason": "sha256_mismatch",
        "expected": expected_low,
        "actual": actual,
    }


def is_valid_pe_executable(file_path: str | Path) -> bool:
    """Confirma assinatura PE basica (magic bytes 'MZ') sem executar o arquivo."""
    path = Path(file_path)
    if not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            header = fh.read(len(PE_MAGIC))
    except OSError:
        return False
    return header == PE_MAGIC


def _is_allowed_asset_host(host: str) -> bool:
    """Permite apenas github.com e subdominios validos de *.githubusercontent.com."""
    if host == "github.com":
        return True
    suffix = ".githubusercontent.com"
    if not host.endswith(suffix):
        return False
    prefix = host[: -len(suffix)]
    if not prefix:
        return False
    labels = prefix.split(".")
    return all(_DNS_LABEL_RE.match(label) for label in labels)


def is_allowed_asset_url(url: str | None) -> bool:
    """Valida URL HTTPS para download/redirect de assets de release do GitHub."""
    if not url:
        return False
    raw_text = str(url)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_text):
        return False
    text = raw_text.strip()
    if not text or "\\" in text or any(ch.isspace() for ch in text):
        return False
    parsed = urlparse(text)
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
        or parsed.params
    ):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host != parsed.netloc.lower() or not _is_allowed_asset_host(host):
        return False

    raw_path = parsed.path
    decoded_once = unquote(raw_path)
    decoded_twice = unquote(decoded_once)
    for candidate in (raw_path, decoded_once, decoded_twice):
        if (
            not candidate
            or "\\" in candidate
            or ";" in candidate
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in candidate)
        ):
            return False
        if any(seg in (".", "..") for seg in candidate.split("/")):
            return False
    return True


class _RestrictedAssetRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Permite redirecionamentos de assets apenas para github.com e *.githubusercontent.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_allowed_asset_url(str(newurl or "")):
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"Redirecionamento de asset nao permitido para: {newurl}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def cleanup_orphaned_update_artifacts(
    base_dir: str | Path | None = None,
    *,
    max_age_s: float = 0.0,
) -> dict[str, Any]:
    """Remove passivamente backups *.bak e staging orfao em <base_dir>/updates/."""
    resolved_base = (
        Path(base_dir).resolve()
        if base_dir is not None
        else resolve_writable_base_dir()
    )
    updates_dir = resolved_base / UPDATE_STAGING_SUBDIR
    removed: list[str] = []
    errors: list[dict[str, str]] = []

    if not updates_dir.is_dir() or updates_dir.is_symlink():
        return {
            "updates_dir": str(updates_dir),
            "removed": removed,
            "errors": errors,
        }

    now = time.time()
    try:
        entries = list(updates_dir.iterdir())
    except OSError as exc:
        errors.append({"path": str(updates_dir), "error": str(exc)})
        return {
            "updates_dir": str(updates_dir),
            "removed": removed,
            "errors": errors,
        }

    for entry in entries:
        try:
            if max_age_s > 0.0:
                st = entry.lstat()
                if now - st.st_mtime < max_age_s:
                    continue

            if entry.is_symlink():
                entry.unlink()
                removed.append(str(entry))
            elif entry.is_dir():
                shutil.rmtree(entry)
                removed.append(str(entry))
            elif entry.is_file() and (
                entry.suffix.lower() in _ORPHAN_FILE_SUFFIXES
                or entry.name.lower() in _ORPHAN_EXACT_NAMES
            ):
                entry.unlink()
                removed.append(str(entry))
        except OSError as exc:
            errors.append({"path": str(entry), "error": str(exc)})

    return {
        "updates_dir": str(updates_dir),
        "removed": removed,
        "errors": errors,
    }
