"""Testes unitarios do filtro de portas seguras para o servidor HTTP local."""

from __future__ import annotations

import errno
import mimetypes
import socket
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import main as app_main  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402


def test_configure_static_mimetypes_overrides_registry_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temporary_db = mimetypes.MimeTypes()
    monkeypatch.setattr(mimetypes, "_db", temporary_db)
    monkeypatch.setattr(mimetypes, "types_map", temporary_db.types_map[True])
    monkeypatch.setattr(mimetypes, "common_types", temporary_db.types_map[False])
    init = mimetypes.init

    def _init_with_registry_override() -> None:
        init()
        mimetypes.add_type("text/plain", ".js")

    monkeypatch.setattr(mimetypes, "init", _init_with_registry_override)

    app_main._configure_static_mimetypes()

    assert mimetypes.guess_type("app.js")[0] == "application/javascript"
    assert mimetypes.guess_type("app.mjs")[0] == "application/javascript"
    assert mimetypes.guess_type("app.css")[0] == "text/css"
    assert mimetypes.guess_type("app.svg")[0] == "image/svg+xml"

    bottle = pytest.importorskip("bottle")
    response = bottle.static_file(
        "js/app.js",
        root=str((ROOT_DIR / "ui").resolve()),
    )
    assert "application/javascript" in response.headers["Content-Type"]


class _FakeSocket:
    """Socket fake para testar o loop de escolha de porta sem depender do SO."""

    def __init__(self, outcome: int | Exception, criados: list[_FakeSocket]) -> None:
        self._outcome = outcome
        self._criados = criados
        self.bound_addr: tuple[str, int] | None = None
        self.closed = False
        self.open_at_next_create = False

    def bind(self, addr: tuple[str, int]) -> None:
        self.bound_addr = addr
        if isinstance(self._outcome, Exception):
            raise self._outcome

    def getsockname(self) -> tuple[str, int]:
        assert self.bound_addr is not None
        assert isinstance(self._outcome, int)
        return (self.bound_addr[0], self._outcome)

    def close(self) -> None:
        self.closed = True


def _instalar_sockets_fake(
    monkeypatch: pytest.MonkeyPatch, outcomes: list[int | Exception]
) -> list[_FakeSocket]:
    criados: list[_FakeSocket] = []
    it = iter(outcomes)

    def _fake_socket(family: int, sock_type: int) -> _FakeSocket:
        assert family == socket.AF_INET
        assert sock_type == socket.SOCK_STREAM
        if criados:
            criados[-1].open_at_next_create = not criados[-1].closed
        sock = _FakeSocket(next(it), criados)
        criados.append(sock)
        return sock

    monkeypatch.setattr(app_main.socket, "socket", _fake_socket)
    return criados


def test_portas_restritas_whatwg_e_privilegiadas_rejeitadas() -> None:
    restritas_altas = (
        0,
        1719,
        1720,
        1723,
        2049,
        3659,
        4045,
        4190,
        5060,
        5061,
        6000,
        6566,
        6665,
        6666,
        6667,
        6668,
        6669,
        6679,
        6697,
        10080,
    )
    for porta in restritas_altas:
        assert porta in app_main.PORTAS_RESTRITAS_CHROMIUM
        assert app_main.eh_porta_segura_localhost(porta) is False

    for invalida in (-1, 0, 80, 443, 1023, 65536, True, False):
        assert app_main.eh_porta_segura_localhost(invalida) is False

    for segura in (1024, 8080, 54321, 65535):
        assert app_main.eh_porta_segura_localhost(segura) is True


def test_escolher_porta_descarta_portas_inseguras_ate_encontrar_segura(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    criados = _instalar_sockets_fake(
        monkeypatch,
        [6668, 10080, 1023, 6667, 4190, 54321],
    )

    porta = app_main.escolher_porta_segura_localhost()

    assert porta == 54321
    assert len(criados) == 6
    assert all(sock.bound_addr == ("127.0.0.1", 0) for sock in criados)
    assert all(sock.open_at_next_create is True for sock in criados[:-1])
    assert all(sock.closed is True for sock in criados)


def test_escolher_porta_trata_oserror_e_esgotamento_tentativas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    criados = _instalar_sockets_fake(
        monkeypatch,
        [OSError("porta ocupada"), 6668, 49152],
    )
    assert app_main.escolher_porta_segura_localhost() == 49152
    assert len(criados) == 3
    assert all(sock.closed is True for sock in criados)

    criados_esgotado = _instalar_sockets_fake(monkeypatch, [6668] * 5)
    with pytest.raises(RuntimeError):
        app_main.escolher_porta_segura_localhost(max_tentativas=5)
    assert len(criados_esgotado) == 5
    assert all(sock.closed is True for sock in criados_esgotado)

    with pytest.raises(ValueError):
        app_main.escolher_porta_segura_localhost(max_tentativas=0)


def test_escolher_porta_real_localhost_valida_e_livre() -> None:
    for _ in range(10):
        porta = app_main.escolher_porta_segura_localhost()
        assert isinstance(porta, int)
        assert app_main.eh_porta_segura_localhost(porta) is True
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", porta))


def test_attach_native_drop_registers_event_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registrations: list[Any] = []
    evaluated: list[str] = []

    class _DropEvents:
        def __iadd__(self, handler: Any) -> _DropEvents:
            registrations.append(handler)
            return self

    class _DOMEventHandler:
        def __init__(self, callback: Any, *, prevent_default: bool) -> None:
            self.callback = callback
            self.prevent_default = prevent_default

    class _FakeWindow:
        def __init__(self) -> None:
            self.dom = types.SimpleNamespace(
                document=types.SimpleNamespace(
                    events=types.SimpleNamespace(drop=_DropEvents())
                )
            )

        def evaluate_js(self, script: str) -> None:
            evaluated.append(script)

    fake_dom = types.ModuleType("webview.dom")
    fake_dom.DOMEventHandler = _DOMEventHandler  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "webview.dom", fake_dom)
    window = _FakeWindow()
    bridge = HandwriteBridge(base_dir=tmp_path)

    app_main._attach_native_drop(window, bridge)
    app_main._attach_native_drop(window, bridge)

    assert bridge.get_initial_state()["native_drop_enabled"] is True
    assert len(registrations) == 1
    assert registrations[0].callback == bridge._handle_native_drop_event
    assert registrations[0].prevent_default is False
    assert evaluated == ["window.__handwriteNativeDropReady = true;"]


def test_main_passa_http_port_seguro_para_webview_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturado: dict[str, Any] = {}

    class _FakeEvents:
        def __init__(self) -> None:
            self.closed: list[Any] = []

        def __iadd__(self, handler: Any) -> _FakeEvents:
            self.closed.append(handler)
            return self

    class _FakeWindow:
        def __init__(self) -> None:
            self.events = types.SimpleNamespace(closed=_FakeEvents())

    fake_webview = types.ModuleType("webview")

    def _fake_create_window(**kwargs: Any) -> _FakeWindow:
        capturado["window_kwargs"] = kwargs
        return _FakeWindow()

    def _fake_start(**kwargs: Any) -> None:
        capturado["start_kwargs"] = kwargs

    fake_webview.create_window = _fake_create_window  # type: ignore[attr-defined]
    fake_webview.start = _fake_start  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(app_main, "escolher_porta_segura_localhost", lambda: 51234)

    app_main.main()

    assert capturado["start_kwargs"]["http_server"] is True
    assert capturado["start_kwargs"]["http_port"] == 51234


def test_main_retries_on_eaddrinuse_and_propagates_other_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tentativas_portas: list[int] = []
    ports_iter = iter([51001, 51002, 51003])

    class _FakeEvents:
        def __iadd__(self, handler: Any) -> _FakeEvents:
            return self

    class _FakeWindow:
        def __init__(self) -> None:
            self.events = types.SimpleNamespace(closed=_FakeEvents())

    fake_webview = types.ModuleType("webview")
    fake_webview.create_window = lambda **kw: _FakeWindow()  # type: ignore[attr-defined]

    def _start_retry(**kwargs: Any) -> None:
        tentativas_portas.append(kwargs["http_port"])
        if len(tentativas_portas) == 1:
            raise OSError(errno.EADDRINUSE, "Address already in use")

    fake_webview.start = _start_retry  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(app_main, "escolher_porta_segura_localhost", lambda: next(ports_iter))

    app_main.main()
    assert tentativas_portas == [51001, 51002]

    # Esgota limite de tentativas se todas falharem com EADDRINUSE
    chamadas_all: list[int] = []

    def _start_always_busy(**kwargs: Any) -> None:
        chamadas_all.append(kwargs["http_port"])
        raise OSError(errno.EADDRINUSE, "Address already in use")

    fake_webview.start = _start_always_busy  # type: ignore[attr-defined]
    monkeypatch.setattr(app_main, "escolher_porta_segura_localhost", lambda: 52000)
    with pytest.raises(OSError):
        app_main.main()
    assert len(chamadas_all) == 5

    # Erro diferente de EADDRINUSE propaga imediatamente sem retry
    chamadas_other: list[int] = []

    def _start_other_err(**kwargs: Any) -> None:
        chamadas_other.append(kwargs["http_port"])
        raise OSError(errno.EACCES, "Permission denied")

    fake_webview.start = _start_other_err  # type: ignore[attr-defined]
    with pytest.raises(OSError):
        app_main.main()
    assert len(chamadas_other) == 1
