"""Configuracao do canal de distribuicao da aplicacao."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

SUPPORTED_CHANNELS: frozenset[str] = frozenset({"github", "itch", "source"})
DEFAULT_CHANNEL = "source"
CHANNEL_FILE_NAME = "_channel.json"
CHANNEL_ENV_VAR = "HANDWRITE_CHANNEL"


def resolve_resource_dir() -> Path:
    """Resolve a raiz de recursos empacotados ou o diretorio do pacote em dev."""
    if bool(getattr(sys, "frozen", False)):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(__file__).resolve().parent.parent
    return Path(__file__).resolve().parent


def _normalize_channel(value: Any) -> str:
    if isinstance(value, str):
        channel = value.strip().lower()
        if channel in SUPPORTED_CHANNELS:
            return channel
    return DEFAULT_CHANNEL


def get_channel() -> str:
    """Retorna o canal configurado; configuracoes ausentes ou invalidas usam source."""
    is_frozen = bool(getattr(sys, "frozen", False))
    if not is_frozen and CHANNEL_ENV_VAR in os.environ:
        return _normalize_channel(os.environ[CHANNEL_ENV_VAR])

    resource_dir = resolve_resource_dir()
    channel_file = (
        resource_dir / "handwrite" / CHANNEL_FILE_NAME
        if is_frozen
        else resource_dir / CHANNEL_FILE_NAME
    )
    try:
        payload = json.loads(channel_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return DEFAULT_CHANNEL
    if not isinstance(payload, dict):
        return DEFAULT_CHANNEL
    return _normalize_channel(payload.get("channel"))
