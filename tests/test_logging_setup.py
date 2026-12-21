from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import logging_setup


@pytest.fixture(autouse=True)
def restore_logging_state():
    original_sys_hook = sys.excepthook
    original_thread_hook = threading.excepthook
    loggers = (
        logging.getLogger("handwrite"),
        logging.getLogger("main"),
        logging.getLogger("__main__"),
    )
    original_levels = {logger: logger.level for logger in loggers}
    yield
    sys.excepthook = original_sys_hook
    threading.excepthook = original_thread_hook
    for logger in loggers:
        for handler in list(logger.handlers):
            if getattr(handler, logging_setup._HANDLER_ATTRIBUTE, False):
                logger.removeHandler(handler)
                handler.close()
        logger.setLevel(original_levels[logger])
    logging_setup._configured_handler = None
    logging_setup._installed_sys_hook = None
    logging_setup._installed_thread_hook = None


def test_configure_logging_creates_utf8_log_file(tmp_path: Path) -> None:
    log_path = logging_setup.configure_logging(tmp_path)
    assert log_path == tmp_path / "logs" / "app.log"

    logging.getLogger("handwrite").info("ação concluída")
    handler = logging_setup._configured_handler
    assert handler is not None
    handler.flush()

    assert "ação concluída" in log_path.read_text(encoding="utf-8")


def test_configure_logging_is_idempotent(tmp_path: Path) -> None:
    log_path = logging_setup.configure_logging(tmp_path)
    assert logging_setup.configure_logging(tmp_path) == log_path

    logging.getLogger("handwrite").info("linha única")
    handler = logging_setup._configured_handler
    assert handler is not None
    handler.flush()

    assert log_path is not None
    assert log_path.read_text(encoding="utf-8").count("linha única") == 1
    assert sum(
        getattr(item, logging_setup._HANDLER_ATTRIBUTE, False)
        for item in logging.getLogger("handwrite").handlers
    ) == 1


def test_configure_logging_rotates_file(tmp_path: Path) -> None:
    log_path = logging_setup.configure_logging(tmp_path, max_bytes=100, backup_count=2)
    assert log_path is not None

    logger = logging.getLogger("handwrite")
    for index in range(8):
        logger.info(
            "registro de teste %02d com conteúdo suficiente para rotacionar", index
        )
    handler = logging_setup._configured_handler
    assert handler is not None
    handler.flush()

    assert log_path.exists()
    assert Path(f"{log_path}.1").exists()
    assert Path(f"{log_path}.2").exists()


def test_configure_logging_fails_safely_when_log_directory_cannot_be_created(
    tmp_path: Path,
) -> None:
    (tmp_path / "logs").write_text("not a directory", encoding="utf-8")
    assert logging_setup.configure_logging(tmp_path) is None


def test_exception_hooks_log_and_chain_and_preserve_keyboard_interrupt(
    tmp_path: Path,
) -> None:
    log_path = logging_setup.configure_logging(tmp_path)
    assert log_path is not None
    previous_calls: list[object] = []
    sys.excepthook = lambda *args: previous_calls.append(("sys", args[0]))
    threading.excepthook = lambda args: previous_calls.append(("thread", args.exc_type))
    logging_setup.install_exception_hooks()

    try:
        raise ValueError("sys failure")
    except ValueError as exc:
        sys.excepthook(type(exc), exc, exc.__traceback__)

    try:
        raise RuntimeError("thread failure")
    except RuntimeError as exc:
        threading.excepthook(
            SimpleNamespace(
                exc_type=type(exc),
                exc_value=exc,
                exc_traceback=exc.__traceback__,
                thread=None,
            )
        )

    try:
        raise KeyboardInterrupt()
    except KeyboardInterrupt as exc:
        sys.excepthook(type(exc), exc, exc.__traceback__)

    try:
        raise KeyboardInterrupt()
    except KeyboardInterrupt as exc:
        threading.excepthook(
            SimpleNamespace(
                exc_type=type(exc),
                exc_value=exc,
                exc_traceback=exc.__traceback__,
                thread=None,
            )
        )

    handler = logging_setup._configured_handler
    assert handler is not None
    handler.flush()
    contents = log_path.read_text(encoding="utf-8")
    assert "ValueError: sys failure" in contents
    assert "RuntimeError: thread failure" in contents
    assert "KeyboardInterrupt" not in contents
    assert [kind for kind, _ in previous_calls] == ["sys", "thread", "sys", "thread"]
