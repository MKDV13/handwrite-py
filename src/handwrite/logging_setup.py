"""Configuracao do logging em arquivo para o aplicativo."""

from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any

_HANDLER_ATTRIBUTE = "_handwrite_file_handler"
_configured_handler: RotatingFileHandler | None = None
_configuration_lock = threading.RLock()
_installed_sys_hook: Any = None
_installed_thread_hook: Any = None


def get_log_path(base_dir: str | Path) -> Path:
    """Retorna o caminho do arquivo de log persistente do aplicativo."""
    return Path(base_dir) / "logs" / "app.log"


def _logging_targets() -> list[logging.Logger]:
    targets = [logging.getLogger("handwrite")]
    existing = logging.Logger.manager.loggerDict
    for name in ("__main__", "main"):
        if name in existing:
            target = logging.getLogger(name)
            if target not in targets:
                targets.append(target)
    return targets


def _remove_configured_handler(handler: RotatingFileHandler) -> None:
    for logger in _logging_targets():
        if handler in logger.handlers:
            logger.removeHandler(handler)
    handler.close()


def configure_logging(
    base_dir: str | Path | None = None,
    *,
    max_bytes: int = 1_048_576,
    backup_count: int = 3,
) -> Path | None:
    """Configura logging rotativo UTF-8, retornando ``None`` se não for gravável."""
    global _configured_handler

    log_path = get_log_path(base_dir or Path.cwd())
    with _configuration_lock:
        handler = _configured_handler
        if handler is not None and Path(handler.baseFilename) == log_path.resolve():
            for logger in _logging_targets():
                if handler not in logger.handlers:
                    logger.addHandler(handler)
            return log_path

        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            new_handler = RotatingFileHandler(
                log_path,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
            )
        except OSError:
            return None

        new_handler.setLevel(logging.DEBUG)
        new_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s [%(name)s] %(message)s"
            )
        )
        setattr(new_handler, _HANDLER_ATTRIBUTE, True)

        if handler is not None:
            _remove_configured_handler(handler)
        _configured_handler = new_handler
        for logger in _logging_targets():
            logger.setLevel(logging.DEBUG)
            logger.addHandler(new_handler)
        return log_path


def install_exception_hooks(logger_name: str = "handwrite") -> None:
    """Registra exceções não tratadas e mantém os hooks anteriores encadeados."""
    global _installed_sys_hook, _installed_thread_hook

    logger = logging.getLogger(logger_name)
    previous_sys_hook = sys.excepthook
    if previous_sys_hook is not _installed_sys_hook:

        def _sys_exception_hook(
            exc_type: type[BaseException],
            exc_value: BaseException,
            traceback: TracebackType | None,
        ) -> None:
            if not issubclass(exc_type, KeyboardInterrupt):
                logger.error(
                    "Exceção não tratada",
                    exc_info=(exc_type, exc_value, traceback),
                )
            previous_sys_hook(exc_type, exc_value, traceback)

        _installed_sys_hook = _sys_exception_hook
        sys.excepthook = _sys_exception_hook

    previous_thread_hook = threading.excepthook
    if previous_thread_hook is not _installed_thread_hook:

        def _thread_exception_hook(args: Any) -> None:
            if not issubclass(args.exc_type, KeyboardInterrupt):
                logger.error(
                    "Exceção não tratada em thread",
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                )
            previous_thread_hook(args)

        _installed_thread_hook = _thread_exception_hook
        threading.excepthook = _thread_exception_hook
