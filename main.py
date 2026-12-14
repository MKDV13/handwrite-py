"""Ponto de entrada desktop v1.0 do HandwritePy via pywebview."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_SRC = _ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def _base_dir() -> Path:
    """Retorna o diretorio gravavel base da aplicacao."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _ROOT


def _resource_dir() -> Path:
    """Retorna o diretorio de recursos estaticos (compativel com PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    return _base_dir()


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
    effective_res_dir = demo_dir.parents[1] if (demo_dir / "metadados.json").is_file() else res_dir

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
    webview.start(http_server=True)


if __name__ == "__main__":
    main()
