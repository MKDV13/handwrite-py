"""Ponto de entrada desktop v1.0 do HandwritePy via pywebview."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from handwrite.profiles import resolve_writable_base_dir  # noqa: E402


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


def _attach_native_drop(window: Any, bridge: Any) -> None:
    """Registra listener nativo de drop (pywebviewFullPath) quando suportado."""
    try:
        from webview.dom import DOMEventHandler
    except Exception:
        bridge.set_native_drop_enabled(False)
        return

    try:
        if getattr(window, "_handwrite_native_drop_attached", False):
            return
        loaded_event = getattr(getattr(window, "events", None), "loaded", None)
        if loaded_event is not None and hasattr(loaded_event, "wait"):
            if not loaded_event.wait(timeout=15):
                bridge.set_native_drop_enabled(False)
                return
        doc = window.dom.document
        doc.events.drop += DOMEventHandler(
            bridge.handle_native_drop_event,
            prevent_default=False,
        )
        try:
            setattr(window, "_handwrite_native_drop_attached", True)
        except Exception:
            pass
        bridge.set_native_drop_enabled(True)
        try:
            window.evaluate_js("window.__handwriteNativeDropReady = true;")
        except Exception:
            pass
    except Exception:
        bridge.set_native_drop_enabled(False)


def main() -> None:
    """Inicializa a janela principal do HandwritePy."""
    import webview

    from handwrite.bridge import HandwriteBridge

    base_dir = _base_dir()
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

    bridge = HandwriteBridge(base_dir=base_dir, resource_dir=effective_res_dir)
    window = webview.create_window(
        title="HandwritePy",
        url=str(index_path),
        js_api=bridge,
        width=1240,
        height=800,
        min_size=(1020, 700),
        text_select=True,
    )
    bridge.set_window(window)
    try:
        window.events.closed += bridge.cleanup_dropped_temp_files
    except Exception:
        pass
    icon_path = resolve_app_icon(effective_res_dir) or resolve_app_icon()
    start_kwargs: dict[str, Any] = {
        "func": _attach_native_drop,
        "args": (window, bridge),
        "http_server": True,
    }
    if icon_path is not None:
        start_kwargs["icon"] = str(icon_path)
    webview.start(**start_kwargs)


if __name__ == "__main__":
    main()
