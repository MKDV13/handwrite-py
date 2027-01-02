"""Ponto de entrada desktop do HandwritePy via pywebview."""

from __future__ import annotations

import ctypes
import errno
import logging
import mimetypes
import socket
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from handwrite.profiles import resolve_writable_base_dir  # noqa: E402
from handwrite.logging_setup import configure_logging, install_exception_hooks  # noqa: E402

logger = logging.getLogger(__name__)


def _configure_static_mimetypes() -> None:
    """Define MIME types web para recursos estaticos servidos pelo WebView2."""
    mimetypes.init()
    for extension, media_type in (
        (".js", "application/javascript"),
        (".mjs", "application/javascript"),
        (".css", "text/css"),
        (".svg", "image/svg+xml"),
    ):
        mimetypes.add_type(media_type, extension, strict=True)


# Conjunto completo de portas bloqueadas pelo padrao WHATWG Fetch / Chromium
# (net/base/port_util.cc), incluindo portas < 1024 e portas >= 1024 restritas.
PORTAS_RESTRITAS_CHROMIUM: frozenset[int] = frozenset(
    {
        0,
        # Portas privilegiadas (< 1024)
        1,
        7,
        9,
        11,
        13,
        15,
        17,
        19,
        20,
        21,
        22,
        23,
        25,
        37,
        42,
        43,
        53,
        69,
        77,
        79,
        87,
        95,
        101,
        102,
        103,
        104,
        109,
        110,
        111,
        113,
        115,
        117,
        119,
        123,
        135,
        137,
        139,
        143,
        161,
        179,
        389,
        427,
        465,
        512,
        513,
        514,
        515,
        526,
        530,
        531,
        532,
        540,
        548,
        554,
        556,
        563,
        587,
        601,
        636,
        989,
        990,
        993,
        995,
        # Portas >= 1024 bloqueadas pelo Chromium / WHATWG Fetch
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
    }
)


def eh_porta_segura_localhost(porta: int) -> bool:
    """Retorna True se a porta for valida, nao privilegiada e segura no Chromium."""
    if isinstance(porta, bool) or not isinstance(porta, int):
        return False
    return 1024 <= porta <= 65535 and porta not in PORTAS_RESTRITAS_CHROMIUM


def escolher_porta_segura_localhost(
    host: str = "127.0.0.1",
    max_tentativas: int = 64,
) -> int:
    """Escolhe uma porta TCP livre em localhost fora da lista restrita do Chromium."""
    if isinstance(max_tentativas, bool) or not isinstance(max_tentativas, int) or max_tentativas < 1:
        raise ValueError("max_tentativas deve ser um inteiro >= 1")

    rejeitados: list[socket.socket] = []
    try:
        for _ in range(max_tentativas):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind((host, 0))
                porta = int(sock.getsockname()[1])
            except OSError:
                try:
                    sock.close()
                except OSError:
                    pass
                continue

            if eh_porta_segura_localhost(porta):
                try:
                    sock.close()
                except OSError:
                    pass
                return porta

            # Mantem o socket aberto durante a busca para o SO nao devolver
            # imediatamente a mesma porta insegura na tentativa seguinte.
            rejeitados.append(sock)
    finally:
        for sock in rejeitados:
            try:
                sock.close()
            except OSError:
                pass

    raise RuntimeError(
        f"Nao foi possivel encontrar uma porta segura em {host} apos {max_tentativas} tentativa(s)."
    )


def _base_dir() -> Path:
    """Retorna o diretorio gravavel base da aplicacao."""
    return resolve_writable_base_dir(fallback_dir=_ROOT)


def _resource_dir() -> Path:
    """Retorna o diretorio de recursos estaticos (compativel com PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _ROOT


def resolve_ui_index(resource_dir: Path | None = None) -> Path:
    """Resolve o caminho absoluto do entrypoint ui/index.html."""
    if resource_dir is not None:
        return (resource_dir / "ui" / "index.html").resolve()
    res_candidate = (_resource_dir() / "ui" / "index.html").resolve()
    if res_candidate.is_file():
        return res_candidate
    return (_base_dir() / "ui" / "index.html").resolve()


def resolve_demo_profile(resource_dir: Path | None = None) -> Path:
    """Resolve o diretorio do perfil Demo embutido (compativel com PyInstaller)."""
    if resource_dir is not None:
        return (resource_dir / "assets" / "demo_profile").resolve()
    res_candidate = (_resource_dir() / "assets" / "demo_profile").resolve()
    if (res_candidate / "metadados.json").is_file():
        return res_candidate
    return (_base_dir() / "assets" / "demo_profile").resolve()


def resolve_app_icon(resource_dir: Path | None = None) -> Path | None:
    """Resolve o caminho do icone do app (apenas ICO no Windows, PNG/ICO nos demais SOs)."""
    filenames = ("icon.ico",) if sys.platform == "win32" else ("icon.png", "icon.ico")
    roots: list[Path] = (
        [Path(resource_dir)] if resource_dir is not None else [_resource_dir(), _base_dir()]
    )
    for root in roots:
        for fname in filenames:
            cand = (root / "assets" / fname).resolve()
            if cand.is_file():
                return cand
    return None


def _is_addr_in_use_error(exc: BaseException) -> bool:
    """Retorna True se a excecao (ou sua cadeia) indicar porta ocupada (EADDRINUSE / 10048)."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, OSError):
            if cur.errno == errno.EADDRINUSE or getattr(cur, "winerror", None) == 10048:
                return True
        cur = cur.__cause__ or cur.__context__
    return False


def _attach_native_drop(window: Any, bridge: Any) -> None:
    """Registra listener nativo de drop (pywebviewFullPath) quando suportado."""
    try:
        from webview.dom import DOMEventHandler
    except Exception:
        logger.debug("Drop nativo indisponível neste ambiente", exc_info=True)
        bridge._set_native_drop_enabled(False)
        return

    try:
        if getattr(window, "_handwrite_native_drop_attached", False):
            return
        loaded_event = getattr(getattr(window, "events", None), "loaded", None)
        if loaded_event is not None and hasattr(loaded_event, "wait"):
            if not loaded_event.wait(timeout=15):
                bridge._set_native_drop_enabled(False)
                return
        doc = window.dom.document
        doc.events.drop += DOMEventHandler(
            bridge._handle_native_drop_event,
            prevent_default=False,
        )
        try:
            window._handwrite_native_drop_attached = True
        except Exception:
            logger.debug("Falha ao marcar drop nativo como conectado", exc_info=True)
        bridge._set_native_drop_enabled(True)
        try:
            window.evaluate_js("window.__handwriteNativeDropReady = true;")
        except Exception:
            logger.debug("Falha ao sinalizar disponibilidade de drop nativo", exc_info=True)
    except Exception:
        logger.debug("Falha ao conectar drop nativo", exc_info=True)
        bridge._set_native_drop_enabled(False)


MIN_WINDOW_WIDTH = 860
MIN_WINDOW_HEIGHT = 560
MAX_INITIAL_WINDOW_WIDTH = 1520
MAX_INITIAL_WINDOW_HEIGHT = 960
DEFAULT_WORK_AREA: tuple[int, int] = (1280, 800)
SPI_GETWORKAREA = 0x0030


def calcular_geometria_janela_inicial(work_w: int, work_h: int) -> tuple[int, int]:
    """Calcula largura e altura iniciais seguras a partir da area util do monitor."""
    if (
        isinstance(work_w, bool)
        or isinstance(work_h, bool)
        or not isinstance(work_w, int)
        or not isinstance(work_h, int)
        or work_w <= 0
        or work_h <= 0
    ):
        work_w, work_h = DEFAULT_WORK_AREA

    target_w = round(work_w * 0.90)
    target_h = round(work_h * 0.90)
    width = min(
        work_w,
        max(MIN_WINDOW_WIDTH, min(MAX_INITIAL_WINDOW_WIDTH, target_w)),
    )
    height = min(
        work_h,
        max(MIN_WINDOW_HEIGHT, min(MAX_INITIAL_WINDOW_HEIGHT, target_h)),
    )
    return int(width), int(height)


def _obter_work_area_windows() -> tuple[int, int]:
    """Consulta SPI_GETWORKAREA no Windows para respeitar escala DPI e barra de tarefas."""
    if sys.platform != "win32":
        return DEFAULT_WORK_AREA
    try:

        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        rect = _RECT()
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETWORKAREA,
            0,
            ctypes.byref(rect),
            0,
        )
        work_w = int(rect.right - rect.left)
        work_h = int(rect.bottom - rect.top)
        if ok and work_w > 0 and work_h > 0:
            return work_w, work_h
    except Exception:
        logger.debug("Falha ao consultar SPI_GETWORKAREA; usando fallback.", exc_info=True)
    return DEFAULT_WORK_AREA


def _cleanup_post_boot_update_artifacts(base_dir: Path) -> dict[str, Any]:
    """Remove passivamente backup .bak e staging/scripts apos boot de atualizacao."""
    from handwrite.updater import cleanup_post_update_backup

    return cleanup_post_update_backup(base_dir=base_dir, cleanup_updates_dir=True)


def main() -> None:
    """Inicializa a janela principal do HandwritePy."""
    _configure_static_mimetypes()
    import webview

    from handwrite.bridge import HandwriteBridge

    base_dir = _base_dir()
    configure_logging(base_dir)
    install_exception_hooks()
    try:
        _cleanup_post_boot_update_artifacts(base_dir)
    except Exception:
        logger.debug("Falha ao limpar artefatos de atualização após inicialização", exc_info=True)
    res_dir = _resource_dir()
    index_path = resolve_ui_index(res_dir)
    if not index_path.is_file():
        index_path = resolve_ui_index()
    if not index_path.is_file():
        raise FileNotFoundError(f"Frontend nao encontrado em: {index_path}")

    demo_dir = resolve_demo_profile(res_dir)
    if not (demo_dir / "metadados.json").is_file():
        demo_dir = resolve_demo_profile()
    effective_res_dir = demo_dir.parent.parent if (demo_dir / "metadados.json").is_file() else res_dir

    work_w, work_h = _obter_work_area_windows()
    win_width, win_height = calcular_geometria_janela_inicial(work_w, work_h)
    bridge = HandwriteBridge(base_dir=base_dir, resource_dir=effective_res_dir)
    window = webview.create_window(
        title="HandwritePy",
        url=str(index_path),
        js_api=bridge,
        width=win_width,
        height=win_height,
        min_size=(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT),
        text_select=True,
    )
    bridge._set_window(window)
    try:
        window.events.closed += bridge.shutdown
    except Exception:
        logger.debug("Falha ao registrar limpeza ao fechar a janela", exc_info=True)
    icon_path = resolve_app_icon(effective_res_dir) or resolve_app_icon()
    start_kwargs: dict[str, Any] = {
        "func": _attach_native_drop,
        "args": (window, bridge),
        "http_server": True,
    }
    if icon_path is not None:
        start_kwargs["icon"] = str(icon_path)
    max_bind_retries = 5
    try:
        for attempt in range(max_bind_retries):
            start_kwargs["http_port"] = escolher_porta_segura_localhost()
            try:
                webview.start(**start_kwargs)
                return
            except OSError as exc:
                if _is_addr_in_use_error(exc) and attempt < max_bind_retries - 1:
                    continue
                raise
    finally:
        try:
            bridge.shutdown()
        except Exception:
            logger.debug("Falha durante a limpeza ao encerrar o aplicativo", exc_info=True)


if __name__ == "__main__":
    main()
