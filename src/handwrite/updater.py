"""Inspecao, download em staging, validacao de integridade e troca atomica do updater."""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import ntpath
import os
import posixpath
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from handwrite.distribution import get_channel
from handwrite.profiles import (
    _is_dir_writable,
    _is_portable_dir,
    resolve_writable_base_dir,
)

UPDATE_STAGING_SUBDIR = "updates"
UPDATE_STAGING_DIR_NAME = "staging"
UPDATE_ASSET_FILENAME = "HandwritePy.exe"
UPDATE_CHECKSUMS_FILENAME = "SHA256SUMS.txt"
UPDATE_LAST_LOG_FILENAME = "last_update.log"
UPDATE_APPLY_SCRIPT_PREFIX = "apply_"
UPDATE_APPLY_SCRIPT_SUFFIX = ".ps1"
UPDATE_WAIT_TIMEOUT_S = 30
UPDATE_LOCK_RETRIES = 40
UPDATE_LOCK_DELAY_MS = 250
UPDATE_MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024  # 300 MiB
UPDATE_MANIFEST_MAX_BYTES = 256 * 1024  # 256 KiB
UPDATE_DOWNLOAD_CHUNK_SIZE = 64 * 1024  # 64 KiB
UPDATE_DOWNLOAD_TIMEOUT_S = 30.0
UPDATE_MIN_FREE_SPACE_BYTES = 64 * 1024 * 1024  # 64 MiB
UPDATE_DISK_SPACE_MARGIN_BYTES = 16 * 1024 * 1024  # 16 MiB
SHA256_CHUNK_SIZE = 64 * 1024
PE_MAGIC = b"MZ"

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SHA256SUMS_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})[ \t]+[*]?(.+)$")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SAFE_APPLY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

_ACTIVE_DOWNLOAD_STATUSES: frozenset[str] = frozenset(
    {"starting", "downloading", "verifying", "cancelling"}
)

_ORPHAN_FILE_SUFFIXES: frozenset[str] = frozenset(
    {".bak", ".tmp", ".part", ".download", ".old", ".exe", ".sha256", ".ps1", ".cmd", ".new"}
)
_ORPHAN_EXACT_NAMES: frozenset[str] = frozenset({"sha256sums.txt"})


class UpdateDownloadError(RuntimeError):
    """Erro estruturado no fluxo de download/validacao de atualizacao."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)


class UpdateApplyError(UpdateDownloadError):
    """Erro estruturado na validacao ou disparo da troca do executavel."""


class UpdateDownloadCancelled(UpdateDownloadError):
    """Sinaliza cancelamento cooperativo do download em andamento."""

    def __init__(self, message: str = "Download de atualizacao cancelado.") -> None:
        super().__init__("cancelled", message)


class _AssetRedirectBlockedError(urllib.error.HTTPError):
    """Erro especifico para redirecionamentos de asset fora da allowlist."""


def get_update_capabilities(base_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspeciona elegibilidade de auto-atualizacao sem criar diretorios ou usar rede."""
    channel = get_channel()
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

    if channel in {"itch", "source"}:
        can_self_update = False
        reason: str | None = "store_channel"
    elif not is_frozen:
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
        "channel": channel,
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
            raise _AssetRedirectBlockedError(
                req.full_url,
                code,
                f"Redirecionamento de asset nao permitido para: {newurl}",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def sanitize_release_tag(tag: str) -> str:
    """Valida e normaliza tag de release segura para uso em caminho de staging."""
    if not isinstance(tag, str):
        raise ValueError("Tag de release invalida.")
    cleaned = tag.strip()
    if (
        not cleaned
        or cleaned != tag
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _SAFE_TAG_RE.match(cleaned)
    ):
        raise ValueError(f"Tag de release invalida: {tag!r}")
    return cleaned


def extract_release_assets(
    release_data: dict[str, Any],
    *,
    asset_name: str = UPDATE_ASSET_FILENAME,
    checksums_name: str = UPDATE_CHECKSUMS_FILENAME,
) -> dict[str, Any]:
    """Extrai URLs HTTPS validadas de executavel e manifesto de uma release GitHub."""
    if not isinstance(release_data, dict):
        raise ValueError("Metadados de release invalidos.")

    raw_tag = str(release_data.get("tag_name") or "").strip()
    safe_tag: str | None = None
    if raw_tag:
        try:
            safe_tag = sanitize_release_tag(raw_tag)
        except ValueError:
            safe_tag = None

    asset_url: str | None = None
    asset_size: int | None = None
    checksums_url: str | None = None

    raw_assets = release_data.get("assets")
    if isinstance(raw_assets, list):
        target_asset = asset_name.lower()
        target_checksums = checksums_name.lower()
        for item in raw_assets:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            name_low = name.lower()
            raw_url = str(item.get("browser_download_url") or "").strip()
            if name_low == target_asset and asset_url is None:
                if is_allowed_asset_url(raw_url):
                    asset_url = raw_url
                raw_size = item.get("size")
                if (
                    isinstance(raw_size, int)
                    and not isinstance(raw_size, bool)
                    and raw_size >= 0
                ):
                    asset_size = raw_size
            elif name_low == target_checksums and checksums_url is None:
                if is_allowed_asset_url(raw_url):
                    checksums_url = raw_url

    return {
        "tag": safe_tag,
        "asset_name": asset_name,
        "asset_url": asset_url,
        "asset_size": asset_size,
        "checksums_name": checksums_name,
        "checksums_url": checksums_url,
    }


def _validate_simple_asset_name(asset_name: str) -> str:
    if not isinstance(asset_name, str):
        raise ValueError("Nome do asset invalido.")
    name = asset_name.strip()
    if (
        not name
        or name in (".", "..")
        or "/" in name
        or "\\" in name
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
    ):
        raise ValueError(f"Nome do asset invalido: {asset_name!r}")
    return name


def _nearest_existing_dir(path: Path) -> Path:
    current = path.resolve()
    while not current.exists():
        parent = current.parent
        if parent == current:
            break
        current = parent
    return current


def _ensure_free_disk_space(target_dir: Path, required_bytes: int) -> None:
    if required_bytes <= 0:
        return
    probe_dir = _nearest_existing_dir(target_dir)
    try:
        usage = shutil.disk_usage(probe_dir)
    except OSError as exc:
        raise UpdateDownloadError(
            "disk_check_failed",
            f"Nao foi possivel verificar o espaco livre em disco: {exc}",
        ) from exc
    if usage.free < required_bytes:
        free_mb = usage.free / (1024 * 1024)
        req_mb = required_bytes / (1024 * 1024)
        raise UpdateDownloadError(
            "insufficient_disk_space",
            f"Espaco livre insuficiente em disco ({free_mb:.1f} MiB disponiveis, {req_mb:.1f} MiB necessarios).",
        )


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise UpdateDownloadCancelled()


def _validate_response_url(resp: Any) -> None:
    geturl = getattr(resp, "geturl", None)
    if callable(geturl):
        final_url = str(geturl() or "").strip()
        if final_url and not is_allowed_asset_url(final_url):
            raise UpdateDownloadError(
                "redirect_not_allowed",
                f"Redirecionamento de asset nao permitido para: {final_url}",
            )


def _parse_content_length(resp: Any) -> int | None:
    headers = getattr(resp, "headers", None)
    if headers is None:
        return None
    raw = headers.get("Content-Length")
    if raw is None:
        return None
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return val if val >= 0 else None


def _compute_percent(bytes_downloaded: int, total_bytes: int | None) -> float | None:
    if total_bytes is None or total_bytes <= 0:
        return None
    return round(min(100.0, (bytes_downloaded / float(total_bytes)) * 100.0), 1)


def _emit_progress(
    callback: Callable[[dict[str, Any]], None] | None,
    payload: dict[str, Any],
) -> None:
    if callback is None:
        return
    try:
        callback(payload)
    except Exception:
        pass


def _build_asset_request(url: str, *, user_agent: str | None = None) -> urllib.request.Request:
    headers: dict[str, str] = {}
    if user_agent:
        headers["User-Agent"] = user_agent
    return urllib.request.Request(url, headers=headers)


def _download_and_parse_manifest(
    opener: Any,
    checksums_url: str,
    *,
    asset_name: str,
    timeout_s: float,
    user_agent: str | None,
    cancel_event: threading.Event | None,
) -> dict[str, str]:
    _check_cancel(cancel_event)
    req = _build_asset_request(checksums_url, user_agent=user_agent)
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            _check_cancel(cancel_event)
            _validate_response_url(resp)
            raw_bytes = resp.read(UPDATE_MANIFEST_MAX_BYTES + 1)
    except UpdateDownloadError:
        raise
    except _AssetRedirectBlockedError as exc:
        raise UpdateDownloadError("redirect_not_allowed", str(exc)) from exc
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateDownloadError(
                "checksums_missing",
                "Manifesto SHA256SUMS.txt nao encontrado na release.",
            ) from exc
        raise UpdateDownloadError(
            "network_error",
            f"Falha ao baixar SHA256SUMS.txt (HTTP {exc.code}).",
        ) from exc
    except urllib.error.URLError as exc:
        raise UpdateDownloadError(
            "network_error",
            f"Falha de rede ao baixar SHA256SUMS.txt: {exc.reason or exc}",
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise UpdateDownloadError(
            "network_error",
            f"Falha ao baixar SHA256SUMS.txt: {exc}",
        ) from exc

    _check_cancel(cancel_event)
    if len(raw_bytes) > UPDATE_MANIFEST_MAX_BYTES:
        raise UpdateDownloadError(
            "checksums_invalid",
            "Manifesto SHA256SUMS.txt excede o limite de tamanho permitido.",
        )
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UpdateDownloadError(
            "checksums_invalid",
            "Manifesto SHA256SUMS.txt possui codificacao UTF-8 invalida.",
        ) from exc

    try:
        entries = parse_sha256sums(text)
    except ValueError as exc:
        raise UpdateDownloadError(
            "checksums_invalid",
            f"Manifesto SHA256SUMS.txt invalido: {exc}",
        ) from exc

    if asset_name not in entries:
        raise UpdateDownloadError(
            "checksums_missing",
            f"Asset {asset_name!r} ausente no manifesto SHA256SUMS.txt.",
        )
    return entries


def _remove_part_and_empty_dir(part_path: Path, tag_dir: Path) -> None:
    try:
        part_path.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        if tag_dir.is_dir() and not any(tag_dir.iterdir()):
            tag_dir.rmdir()
    except OSError:
        pass


def download_and_verify_update(
    *,
    base_dir: str | Path | None = None,
    tag: str,
    asset_url: str,
    checksums_url: str | None,
    asset_name: str = UPDATE_ASSET_FILENAME,
    expected_size: int | None = None,
    max_bytes: int = UPDATE_MAX_DOWNLOAD_BYTES,
    disk_margin_bytes: int = UPDATE_DISK_SPACE_MARGIN_BYTES,
    chunk_size: int = UPDATE_DOWNLOAD_CHUNK_SIZE,
    timeout_s: float = UPDATE_DOWNLOAD_TIMEOUT_S,
    user_agent: str | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Baixa asset para staging, valida SHA-256/PE e promove apenas dentro de staging."""
    safe_tag = sanitize_release_tag(tag)
    safe_asset_name = _validate_simple_asset_name(asset_name)

    if isinstance(max_bytes, bool) or max_bytes <= 0:
        raise ValueError("max_bytes deve ser um inteiro positivo.")
    if isinstance(chunk_size, bool) or chunk_size <= 0:
        raise ValueError("chunk_size deve ser um inteiro positivo.")
    if isinstance(disk_margin_bytes, bool) or disk_margin_bytes < 0:
        raise ValueError("disk_margin_bytes deve ser um inteiro nao negativo.")
    if expected_size is not None:
        if isinstance(expected_size, bool) or expected_size < 0:
            raise ValueError("expected_size deve ser um inteiro nao negativo.")
        if expected_size > max_bytes:
            raise UpdateDownloadError(
                "file_too_large",
                f"Arquivo de atualizacao ({expected_size} bytes) excede o limite de {max_bytes} bytes.",
            )

    if not is_allowed_asset_url(asset_url):
        raise UpdateDownloadError(
            "invalid_url",
            f"URL de download de asset nao permitida: {asset_url!r}",
        )
    if not checksums_url:
        raise UpdateDownloadError(
            "checksums_missing",
            "Manifesto SHA256SUMS.txt nao disponivel na release.",
        )
    if not is_allowed_asset_url(checksums_url):
        raise UpdateDownloadError(
            "invalid_url",
            f"URL de manifesto SHA256SUMS.txt nao permitida: {checksums_url!r}",
        )

    _check_cancel(cancel_event)

    resolved_base = (
        Path(base_dir).resolve()
        if base_dir is not None
        else resolve_writable_base_dir()
    )
    staging_root = (
        resolved_base / UPDATE_STAGING_SUBDIR / UPDATE_STAGING_DIR_NAME
    ).resolve()
    tag_dir = (staging_root / safe_tag).resolve()
    if tag_dir == staging_root or not tag_dir.is_relative_to(staging_root):
        raise UpdateDownloadError(
            "invalid_staging_path",
            "Diretorio de staging fora do escopo permitido.",
        )

    part_path = tag_dir / f"{safe_asset_name}.part"
    final_path = tag_dir / safe_asset_name

    initial_required = (
        expected_size
        if expected_size is not None and expected_size > 0
        else UPDATE_MIN_FREE_SPACE_BYTES
    ) + disk_margin_bytes
    _ensure_free_disk_space(resolved_base, initial_required)

    opener = urllib.request.build_opener(_RestrictedAssetRedirectHandler())

    # Fail-closed: baixa e valida o manifesto antes de iniciar o download do executavel
    manifest_entries = _download_and_parse_manifest(
        opener,
        checksums_url,
        asset_name=safe_asset_name,
        timeout_s=timeout_s,
        user_agent=user_agent,
        cancel_event=cancel_event,
    )

    bytes_downloaded = 0
    total_bytes: int | None = expected_size if (expected_size and expected_size > 0) else None
    created_tag_dir = False

    try:
        _check_cancel(cancel_event)
        if not tag_dir.exists():
            tag_dir.mkdir(parents=True, exist_ok=True)
            created_tag_dir = True
        part_path.unlink(missing_ok=True)

        req = _build_asset_request(asset_url, user_agent=user_agent)
        with opener.open(req, timeout=timeout_s) as resp:
            _check_cancel(cancel_event)
            _validate_response_url(resp)

            content_length = _parse_content_length(resp)
            if content_length is not None:
                if content_length > max_bytes:
                    raise UpdateDownloadError(
                        "file_too_large",
                        f"Arquivo de atualizacao ({content_length} bytes) excede o limite de {max_bytes} bytes.",
                    )
                if content_length > 0:
                    total_bytes = content_length
                    _ensure_free_disk_space(tag_dir, content_length + disk_margin_bytes)

            _emit_progress(
                progress_callback,
                {
                    "status": "downloading",
                    "bytes_downloaded": 0,
                    "total_bytes": total_bytes,
                    "percent": _compute_percent(0, total_bytes),
                },
            )

            with part_path.open("wb") as fh:
                while True:
                    _check_cancel(cancel_event)
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    _check_cancel(cancel_event)
                    bytes_downloaded += len(chunk)
                    if bytes_downloaded > max_bytes:
                        raise UpdateDownloadError(
                            "file_too_large",
                            f"Download excedeu o limite maximo de {max_bytes} bytes.",
                        )
                    fh.write(chunk)
                    _emit_progress(
                        progress_callback,
                        {
                            "status": "downloading",
                            "bytes_downloaded": bytes_downloaded,
                            "total_bytes": total_bytes,
                            "percent": _compute_percent(bytes_downloaded, total_bytes),
                        },
                    )

        _check_cancel(cancel_event)
        if bytes_downloaded == 0:
            raise UpdateDownloadError(
                "empty_download",
                "O arquivo baixado esta vazio.",
            )
        if content_length is not None and bytes_downloaded != content_length:
            raise UpdateDownloadError(
                "incomplete_download",
                f"Download incompleto ({bytes_downloaded} de {content_length} bytes).",
            )

        _emit_progress(
            progress_callback,
            {
                "status": "verifying",
                "bytes_downloaded": bytes_downloaded,
                "total_bytes": total_bytes or bytes_downloaded,
                "percent": 100.0 if (total_bytes or bytes_downloaded) > 0 else None,
            },
        )

        manifest_res = verify_file_against_manifest(
            part_path, manifest_entries, asset_name=safe_asset_name
        )
        if not manifest_res["ok"]:
            reason = manifest_res["reason"] or "sha256_mismatch"
            raise UpdateDownloadError(
                reason,
                f"Verificacao SHA-256 falhou ({reason}).",
            )

        if not is_valid_pe_executable(part_path):
            raise UpdateDownloadError(
                "invalid_pe",
                "Arquivo baixado nao possui assinatura PE valida (MZ).",
            )

        _check_cancel(cancel_event)
        os.replace(part_path, final_path)

        return {
            "ok": True,
            "tag": safe_tag,
            "asset_name": safe_asset_name,
            "staged_path": str(final_path),
            "sha256": manifest_res["actual"],
            "bytes_downloaded": bytes_downloaded,
            "total_bytes": total_bytes or bytes_downloaded,
        }
    except UpdateDownloadCancelled:
        _remove_part_and_empty_dir(part_path, tag_dir if created_tag_dir else tag_dir)
        raise
    except UpdateDownloadError:
        _remove_part_and_empty_dir(part_path, tag_dir)
        raise
    except _AssetRedirectBlockedError as exc:
        _remove_part_and_empty_dir(part_path, tag_dir)
        raise UpdateDownloadError("redirect_not_allowed", str(exc)) from exc
    except urllib.error.HTTPError as exc:
        _remove_part_and_empty_dir(part_path, tag_dir)
        raise UpdateDownloadError(
            "network_error",
            f"Falha no download da atualizacao (HTTP {exc.code}).",
        ) from exc
    except urllib.error.URLError as exc:
        _remove_part_and_empty_dir(part_path, tag_dir)
        raise UpdateDownloadError(
            "network_error",
            f"Falha de rede no download da atualizacao: {exc.reason or exc}",
        ) from exc
    except (TimeoutError, OSError) as exc:
        _remove_part_and_empty_dir(part_path, tag_dir)
        raise UpdateDownloadError(
            "network_error",
            f"Falha de I/O ou timeout no download: {exc}",
        ) from exc


class UpdateDownloadManager:
    """Controla download em background em thread worker com estado consultavel."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self._base_dir = Path(base_dir).resolve() if base_dir is not None else None
        self._lock = threading.RLock()
        self._status = "idle"
        self._tag: str | None = None
        self._version: str | None = None
        self._bytes_downloaded = 0
        self._total_bytes: int | None = None
        self._percent: float | None = None
        self._staged_path: str | None = None
        self._sha256: str | None = None
        self._error: str | None = None
        self._error_code: str | None = None
        self._job_id = 0
        self._cancel_event: threading.Event | None = None
        self._thread: threading.Thread | None = None

    def is_active(self) -> bool:
        with self._lock:
            thread_alive = self._thread is not None and self._thread.is_alive()
            return self._status in _ACTIVE_DOWNLOAD_STATUSES or thread_alive

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            thread_alive = self._thread is not None and self._thread.is_alive()
            active = self._status in _ACTIVE_DOWNLOAD_STATUSES or thread_alive
            return {
                "status": self._status,
                "active": active,
                "tag": self._tag,
                "version": self._version,
                "bytes_downloaded": self._bytes_downloaded,
                "total_bytes": self._total_bytes,
                "percent": self._percent,
                "staged_path": self._staged_path,
                "sha256": self._sha256,
                "error": self._error,
                "error_code": self._error_code,
                "cancelled": self._status == "cancelled",
            }

    def start(
        self,
        *,
        tag: str | None = None,
        version: str | None = None,
        asset_url: str | None = None,
        checksums_url: str | None = None,
        expected_size: int | None = None,
        resolve_release: Callable[[], dict[str, Any]] | None = None,
        **download_kwargs: Any,
    ) -> dict[str, Any]:
        with self._lock:
            if self._status in _ACTIVE_DOWNLOAD_STATUSES or (
                self._thread is not None and self._thread.is_alive()
            ):
                raise UpdateDownloadError(
                    "download_in_progress",
                    "Ja existe um download de atualizacao em andamento.",
                )

            self._job_id += 1
            job_id = self._job_id
            cancel_event = threading.Event()
            self._cancel_event = cancel_event
            self._status = "starting"
            self._tag = tag
            self._version = version or (tag.lstrip("vV").strip() if tag else None)
            self._bytes_downloaded = 0
            self._total_bytes = expected_size
            self._percent = 0.0 if (expected_size and expected_size > 0) else None
            self._staged_path = None
            self._sha256 = None
            self._error = None
            self._error_code = None

            def _on_progress(event: dict[str, Any]) -> None:
                with self._lock:
                    if job_id != self._job_id:
                        return
                    ev_status = event.get("status")
                    if ev_status and self._status != "cancelling":
                        self._status = str(ev_status)
                    if "bytes_downloaded" in event:
                        self._bytes_downloaded = int(event["bytes_downloaded"] or 0)
                    if "total_bytes" in event:
                        self._total_bytes = event["total_bytes"]
                    if "percent" in event:
                        self._percent = event["percent"]

            def _worker() -> None:
                cur_tag = tag
                cur_asset_url = asset_url
                cur_checksums_url = checksums_url
                cur_expected_size = expected_size
                try:
                    _check_cancel(cancel_event)
                    if (not cur_tag or not cur_asset_url) and resolve_release is not None:
                        meta = resolve_release()
                        _check_cancel(cancel_event)
                        if not isinstance(meta, dict):
                            raise UpdateDownloadError(
                                "release_lookup_failed",
                                "Metadados da release invalidos.",
                            )
                        cur_tag = cur_tag or meta.get("tag")
                        cur_asset_url = cur_asset_url or meta.get("asset_url")
                        cur_checksums_url = cur_checksums_url or meta.get("checksums_url")
                        if cur_expected_size is None:
                            cur_expected_size = meta.get("asset_size")
                        resolved_version = meta.get("latest_version") or (
                            str(cur_tag).lstrip("vV").strip() if cur_tag else None
                        )
                        with self._lock:
                            if job_id == self._job_id:
                                self._tag = cur_tag
                                self._version = resolved_version or self._version
                                self._total_bytes = cur_expected_size

                    if not cur_tag:
                        raise UpdateDownloadError(
                            "release_lookup_failed",
                            "Tag da release nao disponivel para download.",
                        )
                    if not cur_asset_url:
                        raise UpdateDownloadError(
                            "asset_not_found",
                            f"Executavel {UPDATE_ASSET_FILENAME} nao encontrado na release.",
                        )

                    result = download_and_verify_update(
                        base_dir=self._base_dir,
                        tag=str(cur_tag),
                        asset_url=str(cur_asset_url),
                        checksums_url=cur_checksums_url,
                        expected_size=cur_expected_size,
                        cancel_event=cancel_event,
                        progress_callback=_on_progress,
                        **download_kwargs,
                    )
                    with self._lock:
                        if job_id == self._job_id:
                            self._status = "ready"
                            self._tag = result["tag"]
                            self._version = (
                                self._version or result["tag"].lstrip("vV").strip()
                            )
                            self._bytes_downloaded = result["bytes_downloaded"]
                            self._total_bytes = result["total_bytes"]
                            self._percent = 100.0
                            self._staged_path = result["staged_path"]
                            self._sha256 = result["sha256"]
                            self._error = None
                            self._error_code = None
                except UpdateDownloadCancelled:
                    with self._lock:
                        if job_id == self._job_id:
                            self._status = "cancelled"
                            self._staged_path = None
                            self._sha256 = None
                            self._error = None
                            self._error_code = None
                except UpdateDownloadError as exc:
                    with self._lock:
                        if job_id == self._job_id:
                            self._status = "error"
                            self._staged_path = None
                            self._sha256 = None
                            self._error = exc.message
                            self._error_code = exc.code
                except ValueError as exc:
                    with self._lock:
                        if job_id == self._job_id:
                            self._status = "error"
                            self._staged_path = None
                            self._sha256 = None
                            self._error = str(exc)
                            self._error_code = "invalid_request"
                except Exception as exc:
                    with self._lock:
                        if job_id == self._job_id:
                            self._status = "error"
                            self._staged_path = None
                            self._sha256 = None
                            self._error = str(exc)
                            self._error_code = "unexpected_error"

            thread = threading.Thread(
                target=_worker,
                name="handwrite-update-download",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self.get_status()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            if self._cancel_event is not None and (
                self._status in _ACTIVE_DOWNLOAD_STATUSES
                or (self._thread is not None and self._thread.is_alive())
            ):
                self._cancel_event.set()
                if self._status in _ACTIVE_DOWNLOAD_STATUSES:
                    self._status = "cancelling"
            return self.get_status()

    def wait(self, timeout: float | None = None) -> bool:
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=timeout)
        return not thread.is_alive()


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


# ------------------------------------------------------------------
# Lote U3: troca atomica, rollback, helper desacoplado e pos-boot
# ------------------------------------------------------------------


def _sanitize_env_value(value: Any, name: str) -> str:
    text = str(value)
    if any(ch in text for ch in ("\x00", "\r", "\n")):
        raise UpdateApplyError(
            "invalid_env_value",
            f"Valor invalido para variavel de ambiente {name}.",
        )
    return text


def _get_windows_process_image_path(pid: int) -> Path | None:
    """Consulta caminho completo do executavel de um PID no Windows."""
    if sys.platform != "win32" or isinstance(pid, bool) or pid <= 0:
        return None
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_uint32,
        ]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int

        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return None
        size = ctypes.c_uint32(1024)
        while size.value <= 32768:
            buf = ctypes.create_unicode_buffer(size.value)
            ok = kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)
            )
            if ok:
                raw = buf.value.strip()
                return Path(raw).resolve() if raw else None
            err = ctypes.get_last_error()
            if err != 122:  # ERROR_INSUFFICIENT_BUFFER
                return None
            size.value *= 2
        return None
    except Exception:
        return None
    finally:
        if handle:
            try:
                ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass


def detect_bootloader_pid(
    exe_path: str | Path,
    *,
    child_pid: int | None = None,
) -> int | None:
    """Detecta o PID pai do bootloader PyInstaller onefile quando for o mesmo .exe."""
    if sys.platform != "win32":
        return None
    if not getattr(sys, "frozen", False) or not getattr(sys, "_MEIPASS", None):
        return None
    cur_pid = os.getpid() if child_pid is None else int(child_pid)
    try:
        ppid = int(os.getppid())
    except OSError:
        return None
    if ppid <= 0 or ppid == cur_pid:
        return None
    parent_image = _get_windows_process_image_path(ppid)
    if parent_image is None:
        return None
    try:
        target_norm = os.path.normcase(os.path.normpath(str(Path(exe_path).resolve())))
        parent_norm = os.path.normcase(os.path.normpath(str(parent_image.resolve())))
    except OSError:
        return None
    return ppid if parent_norm == target_norm else None


def resolve_staged_update(
    base_dir: str | Path | None = None,
    *,
    tag: str | None = None,
    staged_path: str | Path | None = None,
    asset_name: str = UPDATE_ASSET_FILENAME,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Valida e resolve o executavel em staging antes da troca atomica."""
    resolved_base = (
        Path(base_dir).resolve()
        if base_dir is not None
        else resolve_writable_base_dir()
    )
    staging_root = (
        resolved_base / UPDATE_STAGING_SUBDIR / UPDATE_STAGING_DIR_NAME
    ).resolve()
    safe_asset_name = _validate_simple_asset_name(asset_name)

    resolved_tag: str | None = None
    if tag is not None and str(tag).strip():
        try:
            resolved_tag = sanitize_release_tag(str(tag).strip())
        except ValueError as exc:
            raise UpdateApplyError("invalid_tag", str(exc)) from exc

    if staged_path is not None and str(staged_path).strip():
        raw_staged = str(staged_path)
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_staged):
            raise UpdateApplyError(
                "invalid_staging_path",
                "Caminho de staging contem caracteres de controle.",
            )
        candidate = Path(raw_staged)
        if candidate.is_symlink():
            raise UpdateApplyError(
                "invalid_staging_path",
                "Links simbolicos nao sao permitidos em staging.",
            )
        try:
            resolved_path = candidate.resolve()
        except OSError as exc:
            raise UpdateApplyError(
                "invalid_staging_path",
                f"Nao foi possivel resolver o caminho de staging: {exc}",
            ) from exc
        if resolved_path == staging_root or not resolved_path.is_relative_to(staging_root):
            raise UpdateApplyError(
                "invalid_staging_path",
                "Arquivo de atualizacao fora do diretorio de staging permitido.",
            )
        if resolved_tag is None:
            try:
                resolved_tag = sanitize_release_tag(resolved_path.parent.name)
            except ValueError:
                resolved_tag = None
    else:
        if resolved_tag is None:
            raise UpdateApplyError(
                "not_ready",
                "Nenhuma atualizacao validada disponivel em staging.",
            )
        candidate = staging_root / resolved_tag / safe_asset_name
        if candidate.is_symlink():
            raise UpdateApplyError(
                "invalid_staging_path",
                "Links simbolicos nao sao permitidos em staging.",
            )
        resolved_path = candidate.resolve()
        if resolved_path == staging_root or not resolved_path.is_relative_to(staging_root):
            raise UpdateApplyError(
                "invalid_staging_path",
                "Arquivo de atualizacao fora do diretorio de staging permitido.",
            )

    if not resolved_path.is_file():
        raise UpdateApplyError(
            "staged_file_missing",
            f"Arquivo de atualizacao nao encontrado em staging: {resolved_path}",
        )

    if not is_valid_pe_executable(resolved_path):
        raise UpdateApplyError(
            "invalid_pe",
            "Arquivo em staging nao possui assinatura PE valida (MZ).",
        )

    try:
        actual_sha = compute_file_sha256(resolved_path)
    except OSError as exc:
        raise UpdateApplyError(
            "staged_read_error",
            f"Nao foi possivel ler o executavel em staging: {exc}",
        ) from exc

    if expected_sha256 is not None:
        exp_clean = str(expected_sha256).strip()
        if not _SHA256_HEX_RE.match(exp_clean):
            raise UpdateApplyError(
                "invalid_sha256",
                "Hash SHA-256 esperado invalido.",
            )
        if not hmac.compare_digest(actual_sha, exp_clean.lower()):
            raise UpdateApplyError(
                "sha256_mismatch",
                "O hash SHA-256 do executavel em staging nao corresponde ao esperado.",
            )

    return {
        "tag": resolved_tag,
        "staged_path": str(resolved_path),
        "sha256": actual_sha,
    }


def render_apply_update_script() -> str:
    """Retorna script PowerShell estatico (ASCII) que le entradas apenas de $env:HW_UPDATE_*."""
    return r"""Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$targetExe = $env:HW_UPDATE_TARGET_EXE
$stagedExe = $env:HW_UPDATE_STAGED_EXE
$backupExe = $env:HW_UPDATE_BACKUP_EXE
$logPath = $env:HW_UPDATE_LOG_PATH
$scriptPath = $env:HW_UPDATE_SCRIPT_PATH
$childPidRaw = $env:HW_UPDATE_CHILD_PID
$parentPidRaw = $env:HW_UPDATE_PARENT_PID
$expectedSha = $env:HW_UPDATE_EXPECTED_SHA256
$waitTimeoutRaw = $env:HW_UPDATE_WAIT_TIMEOUT_SEC
$lockRetriesRaw = $env:HW_UPDATE_LOCK_RETRIES
$lockDelayRaw = $env:HW_UPDATE_LOCK_DELAY_MS
$relaunchFlag = $env:HW_UPDATE_RELAUNCH

function Write-UpdateLog {
    param(
        [string]$Level,
        [string]$Message
    )
    if ([string]::IsNullOrWhiteSpace($logPath)) {
        return
    }
    try {
        $logDir = [System.IO.Path]::GetDirectoryName($logPath)
        if (-not [string]::IsNullOrWhiteSpace($logDir) -and -not (Test-Path -LiteralPath $logDir)) {
            New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        }
        $ts = [DateTime]::UtcNow.ToString('o')
        $line = "[$ts] [$Level] $Message" + [Environment]::NewLine
        $enc = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::AppendAllText($logPath, $line, $enc)
    } catch {
        # Best-effort logging only.
    }
}

function Get-FileSha256Lower {
    param([string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $fs = $null
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::Read)
        $hashBytes = $sha.ComputeHash($fs)
        return ([System.BitConverter]::ToString($hashBytes)).Replace('-', '').ToLowerInvariant()
    } finally {
        if ($null -ne $fs) { $fs.Dispose() }
        $sha.Dispose()
    }
}

function Test-PeHeader {
    param([string]$Path)
    $fs = $null
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::Read)
        if ($fs.Length -lt 2) { return $false }
        $buf = New-Object byte[] 2
        $read = $fs.Read($buf, 0, 2)
        return ($read -eq 2 -and $buf[0] -eq 0x4D -and $buf[1] -eq 0x5A)
    } catch {
        return $false
    } finally {
        if ($null -ne $fs) { $fs.Dispose() }
    }
}

function Wait-PidExit {
    param(
        [int]$ProcId,
        [int]$TimeoutSec,
        [string]$Label
    )
    if ($ProcId -le 0) {
        return
    }
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSec)
    while ($true) {
        $alive = $false
        try {
            $proc = [System.Diagnostics.Process]::GetProcessById($ProcId)
            $alive = -not $proc.HasExited
        } catch [System.ArgumentException] {
            $alive = $false
        } catch {
            $alive = $false
        }
        if (-not $alive) {
            Write-UpdateLog -Level 'INFO' -Message "$Label PID $ProcId exited."
            return
        }
        if ([DateTime]::UtcNow -ge $deadline) {
            throw "Timed out waiting for $Label PID $ProcId after ${TimeoutSec}s."
        }
        Start-Sleep -Milliseconds 200
    }
}

function Remove-FileWithRetry {
    param(
        [string]$Path,
        [int]$Retries,
        [int]$DelayMs
    )
    for ($i = 0; $i -lt $Retries; $i++) {
        if (-not (Test-Path -LiteralPath $Path)) {
            return
        }
        try {
            [System.IO.File]::Delete($Path)
            return
        } catch {
            if ($i -eq ($Retries - 1)) {
                throw "Failed to remove '$Path': $($_.Exception.Message)"
            }
            Start-Sleep -Milliseconds $DelayMs
        }
    }
}

function Move-FileWithRetry {
    param(
        [string]$Source,
        [string]$Destination,
        [int]$Retries,
        [int]$DelayMs,
        [string]$Label
    )
    for ($i = 0; $i -lt $Retries; $i++) {
        try {
            [System.IO.File]::Move($Source, $Destination)
            return
        } catch {
            if ($i -eq ($Retries - 1)) {
                throw "Failed to move $Label ('$Source' -> '$Destination'): $($_.Exception.Message)"
            }
            Start-Sleep -Milliseconds $DelayMs
        }
    }
}

function Clear-RelaunchEnvironment {
    $envVars = [System.Environment]::GetEnvironmentVariables([System.EnvironmentVariableTarget]::Process)
    $keysToRemove = New-Object System.Collections.Generic.List[string]
    foreach ($keyObj in $envVars.Keys) {
        $keyName = [string]$keyObj
        if ($keyName.StartsWith('_PYI_', [System.StringComparison]::OrdinalIgnoreCase) -or
            $keyName.Equals('_MEIPASS2', [System.StringComparison]::OrdinalIgnoreCase) -or
            $keyName.StartsWith('HW_UPDATE_', [System.StringComparison]::OrdinalIgnoreCase)) {
            [void]$keysToRemove.Add($keyName)
        }
    }
    foreach ($keyName in $keysToRemove) {
        [System.Environment]::SetEnvironmentVariable($keyName, $null, [System.EnvironmentVariableTarget]::Process)
    }
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
}

function Start-RelaunchTarget {
    param([string]$ExePath)
    if ($relaunchFlag -eq '0') {
        return
    }
    try {
        Clear-RelaunchEnvironment
        $workDir = [System.IO.Path]::GetDirectoryName($ExePath)
        Start-Process -FilePath $ExePath -WorkingDirectory $workDir | Out-Null
        Write-UpdateLog -Level 'INFO' -Message "Relaunched executable: $ExePath"
    } catch {
        Write-UpdateLog -Level 'ERROR' -Message "Failed to relaunch executable '$ExePath': $($_.Exception.Message)"
    }
}

$exitCode = 1
$movedToBackup = $false
$sameVolTmp = $null

try {
    if ([string]::IsNullOrWhiteSpace($targetExe) -or [string]::IsNullOrWhiteSpace($stagedExe) -or [string]::IsNullOrWhiteSpace($backupExe)) {
        throw 'Missing required HW_UPDATE_* environment variables.'
    }

    $childPid = 0
    $parentPid = 0
    $waitTimeoutSec = 30
    $lockRetries = 40
    $lockDelayMs = 250

    [void][int]::TryParse($childPidRaw, [ref]$childPid)
    [void][int]::TryParse($parentPidRaw, [ref]$parentPid)
    if (-not [int]::TryParse($waitTimeoutRaw, [ref]$waitTimeoutSec) -or $waitTimeoutSec -le 0) {
        $waitTimeoutSec = 30
    }
    if (-not [int]::TryParse($lockRetriesRaw, [ref]$lockRetries) -or $lockRetries -le 0) {
        $lockRetries = 40
    }
    if (-not [int]::TryParse($lockDelayRaw, [ref]$lockDelayMs) -or $lockDelayMs -lt 0) {
        $lockDelayMs = 250
    }

    Write-UpdateLog -Level 'INFO' -Message "Starting apply helper (childPid=$childPid, parentPid=$parentPid)."

    Wait-PidExit -ProcId $childPid -TimeoutSec $waitTimeoutSec -Label 'child'
    if ($parentPid -gt 0 -and $parentPid -ne $childPid) {
        Wait-PidExit -ProcId $parentPid -TimeoutSec $waitTimeoutSec -Label 'bootloader'
    }

    if (-not (Test-Path -LiteralPath $stagedExe -PathType Leaf)) {
        throw "Staged executable not found: $stagedExe"
    }
    $stagedInfo = [System.IO.FileInfo]::new($stagedExe)
    if (($stagedInfo.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "Staged executable must not be a symlink or reparse point: $stagedExe"
    }
    if (-not (Test-PeHeader -Path $stagedExe)) {
        throw "Staged executable has invalid PE header (missing MZ): $stagedExe"
    }
    if (-not [string]::IsNullOrWhiteSpace($expectedSha)) {
        $expectedLower = $expectedSha.Trim().ToLowerInvariant()
        $actualLower = Get-FileSha256Lower -Path $stagedExe
        if ($actualLower -ne $expectedLower) {
            throw "SHA-256 mismatch for staged executable (expected=$expectedLower, actual=$actualLower)."
        }
    }

    $targetDir = [System.IO.Path]::GetDirectoryName($targetExe)
    if ([string]::IsNullOrWhiteSpace($targetDir) -or -not (Test-Path -LiteralPath $targetDir -PathType Container)) {
        throw "Target directory not found: $targetDir"
    }

    $targetRoot = [System.IO.Path]::GetPathRoot($targetExe)
    $stagedRoot = [System.IO.Path]::GetPathRoot($stagedExe)
    $promoteSource = $stagedExe
    if (-not [string]::Equals($targetRoot, $stagedRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        $shortId = [Guid]::NewGuid().ToString('N').Substring(0, 8)
        $sameVolTmp = Join-Path -Path $targetDir -ChildPath ("$([System.IO.Path]::GetFileName($targetExe)).$shortId.new")
        Write-UpdateLog -Level 'INFO' -Message "Cross-volume staging detected ($stagedRoot -> $targetRoot); copying to $sameVolTmp."
        [System.IO.File]::Copy($stagedExe, $sameVolTmp, $true)
        if (-not [string]::IsNullOrWhiteSpace($expectedSha)) {
            $tmpSha = Get-FileSha256Lower -Path $sameVolTmp
            if ($tmpSha -ne $expectedSha.Trim().ToLowerInvariant()) {
                throw "SHA-256 mismatch after cross-volume copy."
            }
        }
        $promoteSource = $sameVolTmp
    }

    if (Test-Path -LiteralPath $backupExe) {
        Remove-FileWithRetry -Path $backupExe -Retries $lockRetries -DelayMs $lockDelayMs
    }

    if (Test-Path -LiteralPath $targetExe -PathType Leaf) {
        Move-FileWithRetry -Source $targetExe -Destination $backupExe -Retries $lockRetries -DelayMs $lockDelayMs -Label 'current executable to backup'
        $movedToBackup = $true
        Write-UpdateLog -Level 'INFO' -Message "Moved current executable to backup: $backupExe"
    }

    Move-FileWithRetry -Source $promoteSource -Destination $targetExe -Retries $lockRetries -DelayMs $lockDelayMs -Label 'staged executable to target'
    Write-UpdateLog -Level 'INFO' -Message "Promoted staged executable to target: $targetExe"
    $exitCode = 0
    Start-RelaunchTarget -ExePath $targetExe
} catch {
    $errMsg = $_.Exception.Message
    Write-UpdateLog -Level 'ERROR' -Message "Update apply failed: $errMsg"
    if ($movedToBackup) {
        try {
            if (Test-Path -LiteralPath $targetExe) {
                Remove-FileWithRetry -Path $targetExe -Retries 10 -DelayMs 150
            }
            if (Test-Path -LiteralPath $backupExe -PathType Leaf) {
                Move-FileWithRetry -Source $backupExe -Destination $targetExe -Retries 20 -DelayMs 200 -Label 'backup rollback'
                Write-UpdateLog -Level 'WARN' -Message "Rollback succeeded: restored $backupExe -> $targetExe"
                Start-RelaunchTarget -ExePath $targetExe
            } else {
                Write-UpdateLog -Level 'ERROR' -Message "Rollback failed: backup file missing ($backupExe)."
            }
        } catch {
            Write-UpdateLog -Level 'ERROR' -Message "Rollback failed: $($_.Exception.Message)"
        }
    }
    $exitCode = 1
} finally {
    if (-not [string]::IsNullOrWhiteSpace($sameVolTmp) -and (Test-Path -LiteralPath $sameVolTmp)) {
        try {
            Remove-Item -LiteralPath $sameVolTmp -Force -ErrorAction SilentlyContinue
        } catch {
            # Ignore temp cleanup error.
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($scriptPath) -and (Test-Path -LiteralPath $scriptPath)) {
        try {
            Remove-Item -LiteralPath $scriptPath -Force -ErrorAction SilentlyContinue
        } catch {
            # Ignore self-delete error.
        }
    }
}

exit $exitCode
"""


def create_apply_update_script(
    base_dir: str | Path,
    *,
    apply_id: str | None = None,
) -> Path:
    """Grava script PowerShell auxiliar em <base_dir>/updates/apply_<id>.ps1."""
    if apply_id is None:
        safe_id = uuid.uuid4().hex[:12]
    else:
        raw_id = str(apply_id).strip()
        if not _SAFE_APPLY_ID_RE.match(raw_id):
            raise UpdateApplyError(
                "invalid_apply_id",
                f"Identificador de aplicacao invalido: {apply_id!r}",
            )
        safe_id = raw_id

    resolved_base = Path(base_dir).resolve()
    updates_dir = (resolved_base / UPDATE_STAGING_SUBDIR).resolve()
    updates_dir.mkdir(parents=True, exist_ok=True)
    script_path = (
        updates_dir / f"{UPDATE_APPLY_SCRIPT_PREFIX}{safe_id}{UPDATE_APPLY_SCRIPT_SUFFIX}"
    ).resolve()
    if not script_path.is_relative_to(updates_dir):
        raise UpdateApplyError(
            "invalid_script_path",
            "Caminho do script auxiliar fora do diretorio updates/.",
        )
    script_path.write_text(render_apply_update_script(), encoding="ascii", newline="\r\n")
    return script_path


_PYI_ENV_PREFIX = "_PYI_"
_PYI_MEIPASS2_VAR = "_MEIPASS2"
_PYI_RESET_ENV_VAR = "PYINSTALLER_RESET_ENVIRONMENT"


def _normalize_env_path_entry(raw_entry: str) -> str:
    """Normaliza uma entrada de PATH para comparacao com sys._MEIPASS."""
    cleaned = raw_entry.strip().strip('"').strip()
    if not cleaned:
        return ""
    try:
        if sys.platform == "win32":
            return ntpath.normcase(ntpath.normpath(cleaned))
        return os.path.normcase(os.path.normpath(cleaned))
    except (TypeError, ValueError):
        return cleaned


def _sanitize_pyinstaller_env(source_env: dict[str, str]) -> dict[str, str]:
    """Remove variaveis PyInstaller (_PYI_*, _MEIPASS2) e sys._MEIPASS do PATH."""
    cleaned: dict[str, str] = {}
    for key, val in source_env.items():
        key_upper = key.upper()
        if (
            key_upper.startswith(_PYI_ENV_PREFIX)
            or key_upper == _PYI_MEIPASS2_VAR
            or key_upper == _PYI_RESET_ENV_VAR
        ):
            continue
        cleaned[key] = val

    raw_meipass = getattr(sys, "_MEIPASS", None)
    if raw_meipass:
        meipass_str = str(raw_meipass).strip()
        if meipass_str:
            targets = {_normalize_env_path_entry(meipass_str)}
            try:
                targets.add(_normalize_env_path_entry(str(Path(meipass_str).resolve())))
            except OSError:
                pass
            targets.discard("")

            if targets:
                sep = ";" if sys.platform == "win32" else os.pathsep
                for key in list(cleaned.keys()):
                    if key.upper() != "PATH":
                        continue
                    path_val = cleaned[key]
                    if not path_val:
                        continue
                    entries = path_val.split(sep)
                    kept = [
                        entry
                        for entry in entries
                        if not entry.strip()
                        or _normalize_env_path_entry(entry) not in targets
                    ]
                    cleaned[key] = sep.join(kept)

    cleaned[_PYI_RESET_ENV_VAR] = "1"
    return cleaned


def build_apply_update_env(
    *,
    target_exe: str | Path,
    staged_exe: str | Path,
    backup_exe: str | Path,
    log_path: str | Path,
    script_path: str | Path,
    child_pid: int,
    parent_pid: int | None = None,
    expected_sha256: str | None = None,
    wait_timeout_s: int = UPDATE_WAIT_TIMEOUT_S,
    lock_retries: int = UPDATE_LOCK_RETRIES,
    lock_delay_ms: int = UPDATE_LOCK_DELAY_MS,
    relaunch: bool = True,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Monta ambiente seguro com variaveis HW_UPDATE_* (sem injecao de argumentos)."""
    if isinstance(child_pid, bool) or int(child_pid) <= 0:
        raise UpdateApplyError("invalid_pid", f"PID filho invalido: {child_pid!r}")
    if parent_pid is not None and (isinstance(parent_pid, bool) or int(parent_pid) < 0):
        raise UpdateApplyError("invalid_pid", f"PID pai invalido: {parent_pid!r}")
    if expected_sha256 is not None and str(expected_sha256).strip():
        if not _SHA256_HEX_RE.match(str(expected_sha256).strip()):
            raise UpdateApplyError("invalid_sha256", "Hash SHA-256 esperado invalido.")

    raw_env = dict(os.environ if base_env is None else base_env)
    env = _sanitize_pyinstaller_env(raw_env)
    updates_env = {
        "HW_UPDATE_TARGET_EXE": str(Path(target_exe).resolve()),
        "HW_UPDATE_STAGED_EXE": str(Path(staged_exe).resolve()),
        "HW_UPDATE_BACKUP_EXE": str(Path(backup_exe).resolve()),
        "HW_UPDATE_LOG_PATH": str(Path(log_path).resolve()),
        "HW_UPDATE_SCRIPT_PATH": str(Path(script_path).resolve()),
        "HW_UPDATE_CHILD_PID": str(int(child_pid)),
        "HW_UPDATE_PARENT_PID": str(int(parent_pid) if parent_pid else 0),
        "HW_UPDATE_EXPECTED_SHA256": str(expected_sha256).strip().lower()
        if expected_sha256
        else "",
        "HW_UPDATE_WAIT_TIMEOUT_SEC": str(max(1, int(wait_timeout_s))),
        "HW_UPDATE_LOCK_RETRIES": str(max(1, int(lock_retries))),
        "HW_UPDATE_LOCK_DELAY_MS": str(max(0, int(lock_delay_ms))),
        "HW_UPDATE_RELAUNCH": "1" if relaunch else "0",
    }
    for key, val in updates_env.items():
        env[key] = _sanitize_env_value(val, key)
    return env


def get_detached_creationflags() -> int:
    """Retorna flags Win32 para helper sem janela de console em novo grupo de processos.

    Nao combinar DETACHED_PROCESS com CREATE_NO_WINDOW: segundo a especificacao
    Win32 de CreateProcess, CREATE_NO_WINDOW e ignorado quando DETACHED_PROCESS
    esta presente, fazendo powershell.exe encerrar com codigo 0 sem executar o
    script quando stdio aponta para DEVNULL.
    """
    if sys.platform != "win32":
        return 0
    new_group = int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200))
    no_window = int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return new_group | no_window


def resolve_powershell_executable() -> str:
    """Localiza powershell.exe preferindo o caminho absoluto do Windows."""
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or ""
    if system_root:
        candidate = (
            Path(system_root)
            / "System32"
            / "WindowsPowerShell"
            / "v1.0"
            / "powershell.exe"
        )
        if candidate.is_file():
            return str(candidate)
    for name in ("powershell.exe", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    return "powershell.exe"


def launch_apply_update_helper(
    *,
    base_dir: str | Path | None = None,
    tag: str | None = None,
    staged_path: str | Path | None = None,
    expected_sha256: str | None = None,
    target_exe: str | Path | None = None,
    child_pid: int | None = None,
    parent_pid: int | None = None,
    relaunch: bool = True,
    wait_timeout_s: int = UPDATE_WAIT_TIMEOUT_S,
    lock_retries: int = UPDATE_LOCK_RETRIES,
    lock_delay_ms: int = UPDATE_LOCK_DELAY_MS,
    apply_id: str | None = None,
) -> dict[str, Any]:
    """Valida elegibilidade e dispara helper PowerShell desacoplado para troca atomica."""
    resolved_base = (
        Path(base_dir).resolve()
        if base_dir is not None
        else resolve_writable_base_dir()
    )
    caps = get_update_capabilities(base_dir=resolved_base)
    if not caps.get("can_self_update"):
        raise UpdateApplyError(
            "not_capable",
            f"Auto-atualizacao nao suportada neste ambiente ({caps.get('reason')}).",
        )

    raw_target = target_exe if target_exe is not None else caps.get("exe_path")
    if not raw_target:
        raise UpdateApplyError(
            "exe_path_unavailable",
            "Caminho do executavel atual indisponivel.",
        )
    resolved_target = Path(raw_target).resolve()
    if resolved_target.is_symlink():
        raise UpdateApplyError(
            "invalid_target_exe",
            "Executavel alvo nao pode ser um link simbolico.",
        )

    staged_info = resolve_staged_update(
        base_dir=resolved_base,
        tag=tag,
        staged_path=staged_path,
        expected_sha256=expected_sha256,
    )
    resolved_staged = Path(staged_info["staged_path"]).resolve()
    backup_exe = resolved_target.with_name(f"{resolved_target.name}.bak")
    log_path = (resolved_base / UPDATE_STAGING_SUBDIR / UPDATE_LAST_LOG_FILENAME).resolve()

    eff_child_pid = os.getpid() if child_pid is None else int(child_pid)
    eff_parent_pid = (
        detect_bootloader_pid(resolved_target, child_pid=eff_child_pid)
        if parent_pid is None
        else int(parent_pid)
    )

    script_path = create_apply_update_script(resolved_base, apply_id=apply_id)
    env = build_apply_update_env(
        target_exe=resolved_target,
        staged_exe=resolved_staged,
        backup_exe=backup_exe,
        log_path=log_path,
        script_path=script_path,
        child_pid=eff_child_pid,
        parent_pid=eff_parent_pid,
        expected_sha256=staged_info["sha256"],
        wait_timeout_s=wait_timeout_s,
        lock_retries=lock_retries,
        lock_delay_ms=lock_delay_ms,
        relaunch=relaunch,
    )
    ps_exe = resolve_powershell_executable()
    cmd = [
        ps_exe,
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script_path),
    ]
    creationflags = get_detached_creationflags()
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            creationflags=creationflags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateApplyError(
            "helper_launch_failed",
            f"Nao foi possivel iniciar o helper de atualizacao: {exc}",
        ) from exc

    return {
        "ok": True,
        "tag": staged_info["tag"],
        "helper_pid": getattr(proc, "pid", None),
        "script_path": str(script_path),
        "target_exe": str(resolved_target),
        "backup_exe": str(backup_exe),
        "staged_path": str(resolved_staged),
        "log_path": str(log_path),
        "child_pid": eff_child_pid,
        "parent_pid": eff_parent_pid,
        "sha256": staged_info["sha256"],
    }


def cleanup_post_update_backup(
    exe_path: str | Path | None = None,
    *,
    base_dir: str | Path | None = None,
    cleanup_updates_dir: bool = False,
) -> dict[str, Any]:
    """Remove passivamente HandwritePy.exe.bak (e opcionalmente staging/scripts) no pos-boot."""
    if exe_path is None:
        if not getattr(sys, "frozen", False):
            return {
                "backup_path": None,
                "removed_backup": False,
                "updates_cleanup": None,
                "errors": [],
            }
        raw_exe = str(getattr(sys, "executable", "") or "").strip()
        if not raw_exe:
            return {
                "backup_path": None,
                "removed_backup": False,
                "updates_cleanup": None,
                "errors": [],
            }
        target_exe = Path(raw_exe).resolve()
    else:
        target_exe = Path(exe_path).resolve()

    bak_path = target_exe.with_name(f"{target_exe.name}.bak")
    removed_backup = False
    errors: list[dict[str, str]] = []

    try:
        if bak_path.is_file() and not bak_path.is_symlink():
            bak_path.unlink()
            removed_backup = True
    except OSError as exc:
        errors.append({"path": str(bak_path), "error": str(exc)})

    updates_cleanup: dict[str, Any] | None = None
    if removed_backup and cleanup_updates_dir and base_dir is not None:
        updates_cleanup = cleanup_orphaned_update_artifacts(
            base_dir=base_dir,
            max_age_s=0.0,
        )
        errors.extend(updates_cleanup.get("errors", []))

    return {
        "backup_path": str(bak_path),
        "removed_backup": removed_backup,
        "updates_cleanup": updates_cleanup,
        "errors": errors,
    }
