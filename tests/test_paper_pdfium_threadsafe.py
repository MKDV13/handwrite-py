from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import paper  # noqa: E402


class _PdfiumProbe:
    def __init__(self, *, fail_to_pil: bool = False) -> None:
        self.fail_to_pil = fail_to_pil
        self._active = 0
        self.max_active = 0
        self._guard = threading.Lock()
        self.events: list[str] = []

    def access(self, event: str) -> None:
        with self._guard:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            time.sleep(0.002)
            self.events.append(event)
        finally:
            with self._guard:
                self._active -= 1


class _Bitmap:
    width = 8
    height = 8

    def __init__(self, probe: _PdfiumProbe) -> None:
        self.probe = probe

    def to_pil(self) -> Image.Image:
        self.probe.access("bitmap.to_pil")
        if self.probe.fail_to_pil:
            raise RuntimeError("to_pil failed")
        return Image.new("RGB", (self.width, self.height), "white")

    def close(self) -> None:
        self.probe.access("bitmap.close")


class _Page:
    def __init__(self, probe: _PdfiumProbe) -> None:
        self.probe = probe

    def get_size(self) -> tuple[int, int]:
        self.probe.access("page.get_size")
        return 72, 72

    def render(self, **kwargs: object) -> _Bitmap:
        self.probe.access("page.render")
        return _Bitmap(self.probe)

    def close(self) -> None:
        self.probe.access("page.close")


class _Document:
    def __init__(self, probe: _PdfiumProbe) -> None:
        self.probe = probe

    def __len__(self) -> int:
        self.probe.access("doc.len")
        return 1

    def __getitem__(self, index: int) -> _Page:
        self.probe.access("doc.page")
        return _Page(self.probe)

    def close(self) -> None:
        self.probe.access("doc.close")


def _install_pdfium_stub(monkeypatch: pytest.MonkeyPatch, probe: _PdfiumProbe) -> None:
    def open_document(_source: str) -> _Document:
        probe.access("doc.open")
        return _Document(probe)

    monkeypatch.setattr(paper.pdfium, "PdfDocument", open_document)


def test_pdfium_handles_close_when_rendering_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.pdf"
    source.write_bytes(b"stub")
    probe = _PdfiumProbe(fail_to_pil=True)
    _install_pdfium_stub(monkeypatch, probe)

    with pytest.raises(RuntimeError, match="to_pil failed"):
        paper.rasterizar_pagina_documento(source, dpi=72)

    assert {"bitmap.close", "page.close", "doc.close"} <= set(probe.events)


def test_pdfium_calls_are_serialized_across_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.pdf"
    source.write_bytes(b"stub")
    probe = _PdfiumProbe()
    _install_pdfium_stub(monkeypatch, probe)

    def rasterize(_: int) -> tuple[int, int]:
        image, _, _ = paper.rasterizar_pagina_documento(source, dpi=72)
        try:
            return image.size
        finally:
            image.close()

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(rasterize, range(16)))

    assert results == [(8, 8)] * 16
    assert probe.max_active == 1
    assert probe.events.count("doc.close") == 16
