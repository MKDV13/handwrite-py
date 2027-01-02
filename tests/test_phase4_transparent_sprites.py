from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.renderer import iter_renderizar_paginas  # noqa: E402


DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _make_pdf(path: Path) -> Path:
    canvas = Canvas(str(path), pagesize=A4)
    canvas.setFillColorRGB(0, 0, 0)
    canvas.rect(25, A4[1] - 105, 90, 65, stroke=0, fill=1)
    canvas.setFont("Helvetica", 14)
    canvas.drawString(130, A4[1] - 70, "PDF BASE VISIVEL")
    canvas.showPage()
    canvas.save()
    return path


def _region(
    region_id: str,
    label: str,
    text: str,
    *,
    x: float,
    y: float = 0.42,
) -> dict[str, object]:
    return {
        "id": region_id,
        "label": label,
        "page": 0,
        "x": x,
        "y": y,
        "w": 0.3,
        "h": 0.13,
        "text": text,
        "cor_hex": "#214EC2",
        "align": "left",
        "valign": "middle",
        "rotation_deg": 0,
    }


def _bridge_with_pdf(tmp_path: Path) -> tuple[HandwriteBridge, Path]:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    source = _make_pdf(tmp_path / "vector-background.pdf")
    loaded = bridge.load_pdf_regions_document(str(source))
    assert loaded["ok"] is True
    return bridge, source


@pytest.mark.parametrize("pen", ["fountain", "pencil"])
def test_continuous_transparent_ink_and_seed_determinism(
    pen: str,
    tmp_path: Path,
) -> None:
    assert tmp_path.is_dir()
    kwargs = {
        "texto": "Tinta visivel",
        "glifos_dir": DEMO_DIR,
        "cor": "#214EC2",
        "escala": 0.5,
        "ritmo_humano": False,
        "seed": 814,
        "pen_instrument": pen,
        "render_dpi": 96,
        "transparent_ink": True,
    }
    first = list(iter_renderizar_paginas(**kwargs))
    second = list(iter_renderizar_paginas(**kwargs))
    try:
        assert len(first) == len(second) == 1
        image = first[0]
        assert image.mode == "RGBA"
        arr = np.asarray(image)
        assert all(arr[y, x, 3] == 0 for x, y in ((0, 0), (image.width - 1, 0), (0, image.height - 1), (image.width - 1, image.height - 1)))
        ink = arr[:, :, 3] > 0
        assert ink.any()
        assert float(arr[:, :, 2][ink].mean()) > float(arr[:, :, 0][ink].mean())
        assert np.array_equal(arr, np.asarray(second[0]))
    finally:
        for image in first + second:
            image.close()


def test_continuous_transparent_scan_and_false_default_regression(
    tmp_path: Path,
) -> None:
    assert tmp_path.is_dir()
    scanned = list(
        iter_renderizar_paginas(
            texto="Scanner sem papel",
            glifos_dir=DEMO_DIR,
            pauta=True,
            paper_style="kraft_vintage",
            fold_mode="trifold",
            finish_mode="flat_scanner",
            modo_escaneado=True,
            seed=123,
            ritmo_humano=False,
            render_dpi=96,
            transparent_ink=True,
        )
    )
    normal_default = list(
        iter_renderizar_paginas(
            texto="Compatibilidade",
            glifos_dir=DEMO_DIR,
            seed=22,
            ritmo_humano=False,
            render_dpi=96,
        )
    )
    normal_explicit = list(
        iter_renderizar_paginas(
            texto="Compatibilidade",
            glifos_dir=DEMO_DIR,
            seed=22,
            ritmo_humano=False,
            render_dpi=96,
            transparent_ink=False,
        )
    )
    try:
        assert scanned[0].mode == "RGBA"
        scan_arr = np.asarray(scanned[0])
        assert not np.any(scan_arr[[0, -1], :, 3])
        assert not np.any(scan_arr[:, [0, -1], 3])
        assert np.any(scan_arr[:, :, 3] > 0)
        assert normal_default[0].mode == normal_explicit[0].mode
        assert np.array_equal(
            np.asarray(normal_default[0]), np.asarray(normal_explicit[0])
        )
    finally:
        for image in scanned + normal_default + normal_explicit:
            image.close()


def test_pdf_regions_transparent_png_excludes_pdf_base(tmp_path: Path) -> None:
    bridge, _ = _bridge_with_pdf(tmp_path)
    region = _region("a1", "Resposta", "Camada manuscrita", x=0.45, y=0.5)
    output = tmp_path / "transparent-pages"
    result = bridge.export_images_folder(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": [region],
            "export_quality": "web",
            "transparent_ink": True,
            "seed": 17,
        },
        output_dir=str(output),
    )
    assert result["ok"] is True
    assert result["num_pages"] == 1
    with Image.open(result["files"][0]) as image:
        assert image.mode == "RGBA"
        arr = np.asarray(image)
        page_base_x = round((60 / A4[0]) * image.width)
        page_base_y = round(((A4[1] - 75) / A4[1]) * image.height)
        assert arr[page_base_y, page_base_x, 3] == 0
        assert np.any(arr[:, :, 3] > 0)
    assert list(output.glob("*.tmp")) == []


def test_region_sprite_export_sanitizes_deduplicates_and_manifests(
    tmp_path: Path,
) -> None:
    bridge, _ = _bridge_with_pdf(tmp_path)
    regions = [
        {
            **_region("r1", 'Nota: 1/2? *CON*', "Primeira nota", x=0.12),
            "pen_instrument": "fountain",
        },
        _region("r2", 'Nota: 1/2? *CON*', "Segunda nota", x=0.56),
        _region("r3", "Vazia", "  ", x=0.15, y=0.75),
    ]
    output = tmp_path / "sprites"
    result = bridge.export_region_sprites(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": regions,
            "export_quality": "lossless",
            "seed": 45,
            "dpi": 96,
            "pad_px": 5,
        },
        output_dir=str(output),
    )
    assert result["ok"] is True
    assert result["count"] == 2
    assert result["skipped_empty"] == 1
    manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert manifest["dpi"] == 96
    assert manifest["source_pdf"] == "vector-background.pdf"
    assert manifest["total_sprites"] == 2
    assert manifest["skipped_empty"] == 1
    filenames = [entry["filename"] for entry in manifest["sprites"]]
    assert len(set(name.casefold() for name in filenames)) == 2
    assert all(not re.search(r'[<>:"/\\|?*\x00-\x1f]', name) for name in filenames)
    assert all(not name.endswith((".", " ")) for name in filenames)
    assert any("_2.png" in name for name in filenames)
    assert manifest["sprites"][0]["pen_instrument"] == "fountain"

    for entry in manifest["sprites"]:
        bbox = entry["bbox_page_px"]
        size = entry["size_px"]
        assert bbox["w"] == size["w"]
        assert bbox["h"] == size["h"]
        with Image.open(output / entry["filename"]) as image:
            assert image.mode == "RGBA"
            assert image.width < round((A4[0] / 72) * 96)
            assert image.height < round((A4[1] / 72) * 96)
            arr = np.asarray(image)
            assert np.any(arr[:, :, 3] > 0)
            assert not arr[0, :, 3].any()
            assert not arr[-1, :, 3].any()
            assert not arr[:, 0, 3].any()
            assert not arr[:, -1, 3].any()
    assert list(output.glob("*.tmp")) == []


def test_region_sprite_failure_cleans_temporary_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge, _ = _bridge_with_pdf(tmp_path)
    output = tmp_path / "sprite-failure"
    regions = [
        _region("r1", "Um", "Texto um", x=0.12),
        _region("r2", "Dois", "Texto dois", x=0.56),
    ]
    original_save = Image.Image.save
    calls = 0

    def fail_second_save(self, fp, *args, **kwargs):
        nonlocal calls
        if isinstance(fp, (str, Path)) and str(fp).endswith(".png.tmp"):
            calls += 1
            if calls == 2:
                Path(fp).write_bytes(b"partial")
                raise OSError("falha simulada")
        return original_save(self, fp, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", fail_second_save)
    result = bridge.export_region_sprites(
        {
            "mode": "pdf_regions",
            "profile": "demo",
            "regions": regions,
            "seed": 45,
            "dpi": 96,
        },
        output_dir=str(output),
    )
    assert result["ok"] is False
    assert "falha simulada" in result["error"]
    assert list(output.glob("*.tmp")) == []
    assert list(output.glob("*.png")) == []
    assert not (output / "manifest.json").exists()


def test_transparent_export_ui_and_locale_key_parity() -> None:
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="chk-export-transparent-png"' in html
    assert 'id="btn-export-region-sprites"' in html
    for key in ("comics.transparentPng", "comics.exportRegionSprites"):
        assert f'data-i18n="{key}"' in html

    required_keys = {
        "comics.transparentPng",
        "comics.exportRegionSprites",
        "comics.regionSpritesExportedToast",
        "comics.regionSpritesEmptyToast",
    }
    locale_dir = ROOT_DIR / "ui" / "js" / "locales"
    expected_placeholders: dict[str, set[str]] | None = None
    for locale in ("pt-BR", "en", "es", "ru", "fr"):
        text = (locale_dir / f"{locale}.js").read_text(encoding="utf-8")
        values = dict(
            re.findall(r'"(comics\.[^"]+)":\s*"([^"]*)"', text)
        )
        selected = {key: values[key] for key in required_keys}
        placeholders = {
            key: set(re.findall(r"\{([^{}]+)\}", value))
            for key, value in selected.items()
        }
        if expected_placeholders is None:
            expected_placeholders = placeholders
        else:
            assert placeholders == expected_placeholders
