"""Testes unitarios e de integracao do Pad de Caligrafia Digital (Bloco 1)."""

from __future__ import annotations

import base64
import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.profiles import (  # noqa: E402
    build_digital_capture_queue,
    create_profile,
    salvar_glifo_digital,
)
from handwrite.renderer import renderizar_texto  # noqa: E402
from handwrite.sheets import (  # noqa: E402
    BASELINE_RATIO,
    BASELINE_RATIO_CENTRO,
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_FR,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
)


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_rect_glyph(
    *,
    y0: int,
    y1: int,
    x0: int = 190,
    x1: int = 290,
    size: int = 480,
    color: tuple[int, int, int, int] = (20, 20, 20, 255),
) -> bytes:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((x0, y0, x1, y1), fill=color)
    return _png_bytes(img)


def _draw_letter_stroke(ch: str, size: int = 480) -> bytes:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    ink = (15, 15, 15, 255)
    w = 18
    if ch == "O":
        draw.ellipse((150, 120, 330, 345), outline=ink, width=w)
    elif ch == "l":
        draw.line((240, 120, 240, 345), fill=ink, width=w)
    elif ch == "a":
        draw.ellipse((165, 205, 305, 345), outline=ink, width=w)
        draw.line((305, 205, 305, 345), fill=ink, width=w)
    elif ch == "g":
        draw.ellipse((170, 205, 305, 335), outline=ink, width=w)
        draw.line((305, 205, 305, 430), fill=ink, width=w)
        draw.arc((180, 370, 305, 440), start=0, end=180, fill=ink, width=w)
    elif ch == "'":
        draw.line((240, 100, 232, 165), fill=ink, width=w)
    elif ch == "p":
        draw.line((180, 205, 180, 440), fill=ink, width=w)
        draw.ellipse((180, 205, 310, 340), outline=ink, width=w)
    elif ch == "1":
        draw.line((200, 160, 245, 120, 245, 345), fill=ink, width=w)
        draw.line((200, 345, 290, 345), fill=ink, width=w)
    elif ch == "0":
        draw.ellipse((175, 120, 305, 345), outline=ink, width=w)
        draw.line((200, 305, 280, 160), fill=ink, width=12)
    else:
        draw.line((180, 200, 300, 345), fill=ink, width=w)
    return _png_bytes(img)


def _extract_i18n_dictionaries(i18n_path: Path) -> dict[str, dict[str, str]]:
    text = i18n_path.read_text(encoding="utf-8")
    match = re.search(
        r"const\s+DICTIONARIES\s*=\s*(\{.*?\n\});",
        text,
        flags=re.DOTALL,
    )
    assert match is not None, "DICTIONARIES nao encontrado em ui/js/i18n.js"
    raw_obj = match.group(1)
    normalized = re.sub(
        r'^(\s*)(en|es|ru|fr)\s*:\s*\{',
        r'\1"\2": {',
        raw_obj,
        flags=re.MULTILINE,
    )
    normalized = re.sub(r",(\s*[}\]])", r"\1", normalized)
    return json.loads(normalized)


def test_salvar_glifo_digital_recorte_alfa_baseline_e_atomicidade(tmp_path: Path) -> None:
    perfil = create_profile(tmp_path, "DigitalTeste")
    pdir = Path(perfil["caminho"])

    # 1. Caractere apoiado na linha de base ('a'): y=202..345 (y_base=0.72*480=345.6)
    res_a0 = salvar_glifo_digital(
        pdir,
        "a",
        _draw_rect_glyph(y0=202, y1=345),
        baseline_ratio=BASELINE_RATIO,
    )
    assert res_a0["char"] == "a"
    assert res_a0["unicode"] == "U+0061"
    assert res_a0["variacao"] == 0
    assert res_a0["index"] == 0
    assert res_a0["alinhamento"] == "base"
    assert res_a0["total_variacoes_char"] == 1
    assert res_a0["preview_data_url"].startswith("data:image/png;base64,")
    assert res_a0["largura"] < 120
    assert res_a0["altura"] < 100
    assert res_a0["baseline_offset"] == pytest.approx(res_a0["altura"] - 2.0, abs=1.5)

    # Formato RGBA normalizado no padrao de extractor.py (RGB zerado, alfa alto)
    png_a0 = pdir / res_a0["arquivo"]
    assert png_a0.is_file()
    with Image.open(png_a0) as im_a:
        assert im_a.mode == "RGBA"
        arr_a = np.asarray(im_a, dtype=np.uint8)
        assert int(arr_a[:, :, :3].max()) == 0
        assert int(arr_a[:, :, 3].max()) >= 240

    # 2. Caractere descendente ('g'): mesmo topo (202), descendo ate 440
    res_g = salvar_glifo_digital(
        pdir,
        "g",
        _draw_rect_glyph(y0=202, y1=440),
        baseline_ratio=BASELINE_RATIO,
    )
    assert res_g["alinhamento"] == "base"
    assert 0.0 < res_g["baseline_offset"] < res_g["altura"]
    # Mesmo topo sby0 => mesma altura-x (baseline_offset igual ao de 'a')
    assert res_g["baseline_offset"] == pytest.approx(res_a0["baseline_offset"], abs=0.5)

    # 3. Pontuacao elevada ("'"): y=95..165, totalmente acima da linha de base
    res_ap = salvar_glifo_digital(
        pdir,
        "'",
        _draw_rect_glyph(y0=95, y1=165, x0=225, x1=255),
        baseline_ratio=BASELINE_RATIO,
    )
    assert res_ap["alinhamento"] == "base"
    assert res_ap["baseline_offset"] > res_ap["altura"]

    # 4. Operador centralizado ('∫'): y=70..410, baseline_ratio=0.50
    res_int = salvar_glifo_digital(
        pdir,
        "∫",
        _draw_rect_glyph(y0=70, y1=410, x0=210, x1=270),
        baseline_ratio=BASELINE_RATIO_CENTRO,
    )
    assert res_int["alinhamento"] == "centro"
    assert res_int["baseline_offset"] == pytest.approx(res_int["altura"] / 2.0, abs=1.5)

    # 5. Segunda variacao de 'a' deve incrementar indice sem sobrescrever 0.png
    res_a1 = salvar_glifo_digital(
        pdir,
        "a",
        _draw_rect_glyph(y0=205, y1=345, x0=195, x1=285),
        baseline_ratio=BASELINE_RATIO,
    )
    assert res_a1["variacao"] == 1
    assert res_a1["index"] == 1
    assert res_a1["arquivo"] == "U+0061/1.png"
    assert res_a1["total_variacoes_char"] == 2
    assert (pdir / "U+0061" / "0.png").is_file()
    assert (pdir / "U+0061" / "1.png").is_file()

    # Persistencia atomica em metadados.json e sem arquivos .tmp residuais
    meta = json.loads((pdir / "metadados.json").read_text(encoding="utf-8"))
    assert len(meta["glifos"]["a"]) == 2
    assert len(meta["glifos"]["g"]) == 1
    assert len(meta["glifos"]["'"]) == 1
    assert len(meta["glifos"]["∫"]) == 1
    tmp_leftovers = list(pdir.rglob("*.tmp"))
    assert tmp_leftovers == []


def test_rejeita_canvas_vazio_e_protege_perfil_demo_readonly(tmp_path: Path) -> None:
    perfil = create_profile(tmp_path, "Editavel")
    pdir = Path(perfil["caminho"])

    empty_transparent = _png_bytes(Image.new("RGBA", (480, 480), (0, 0, 0, 0)))
    empty_white = _png_bytes(Image.new("RGBA", (480, 480), (255, 255, 255, 255)))
    valid_png = _draw_rect_glyph(y0=200, y1=345)

    with pytest.raises(ValueError, match="vazio"):
        salvar_glifo_digital(pdir, "a", empty_transparent)

    with pytest.raises(ValueError, match="vazio"):
        salvar_glifo_digital(pdir, "a", empty_white)

    with pytest.raises(ValueError):
        salvar_glifo_digital(pdir, "ab", valid_png)

    with pytest.raises(ValueError):
        salvar_glifo_digital(pdir, "a", valid_png, baseline_ratio=1.2)

    demo_dir = ROOT_DIR / "assets" / "demo_profile"
    demo_meta_before = (demo_dir / "metadados.json").read_text(encoding="utf-8")
    with pytest.raises(PermissionError):
        salvar_glifo_digital(demo_dir, "a", valid_png)
    assert (demo_dir / "metadados.json").read_text(encoding="utf-8") == demo_meta_before

    # Perfil marcado como readonly=True nos metadados
    ro_profile = create_profile(tmp_path, "SomenteLeitura")
    ro_dir = Path(ro_profile["caminho"])
    ro_meta = json.loads((ro_dir / "metadados.json").read_text(encoding="utf-8"))
    ro_meta["readonly"] = True
    (ro_dir / "metadados.json").write_text(json.dumps(ro_meta), encoding="utf-8")
    with pytest.raises(PermissionError):
        salvar_glifo_digital(ro_dir, "a", valid_png)

    # Via HandwriteBridge
    bridge = HandwriteBridge(base_dir=tmp_path)
    empty_url = "data:image/png;base64," + base64.b64encode(empty_transparent).decode("ascii")
    valid_url = "data:image/png;base64," + base64.b64encode(valid_png).decode("ascii")

    res_empty = bridge.save_digital_glyph(perfil["id"], "a", empty_url)
    assert res_empty["ok"] is False
    assert res_empty["error"]

    res_ro = bridge.save_digital_glyph(ro_profile["id"], "a", valid_url)
    assert res_ro["ok"] is False
    assert res_ro["error"]

    bridge_demo = HandwriteBridge(base_dir=ROOT_DIR)
    res_demo = bridge_demo.save_digital_glyph("demo", "a", valid_url)
    assert res_demo["ok"] is False
    assert res_demo["error"]


def test_renderizacao_e2e_perfil_100_digital_e_charset_queue(tmp_path: Path) -> None:
    perfil = create_profile(tmp_path, "SomenteDigital")
    pdir = Path(perfil["caminho"])
    bridge = HandwriteBridge(base_dir=tmp_path)

    chars_texto = "Olag'p10"
    for ch in chars_texto:
        raw = _draw_letter_stroke(ch)
        data_url = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
        res = bridge.save_digital_glyph(
            perfil["id"],
            ch,
            data_url,
            baseline_ratio=BASELINE_RATIO,
        )
        assert res["ok"] is True
        assert res["glyph"]["char"] == ch

    # Verifica fila de conjuntos reais de sheets.py e saved_count atualizado
    expected_totals = {
        "pt": len(dict.fromkeys(CARACTERES_PTBR)),
        "en": len(dict.fromkeys(CARACTERES_EN)),
        "es": len(dict.fromkeys(CARACTERES_ES)),
        "ru": len(dict.fromkeys(CARACTERES_RU)),
        "fr": len(dict.fromkeys(CARACTERES_FR)),
        "matematica": len(dict.fromkeys(CARACTERES_MATEMATICA)),
    }
    for charset_key, expected_total in expected_totals.items():
        q = bridge.list_digital_charset(charset_key, perfil["id"])
        assert q["ok"] is True
        assert q["total"] == expected_total
        assert len(q["items"]) == expected_total
        if charset_key == "pt":
            item_zero = next(it for it in q["items"] if it["char"] == "0")
            item_upper_o = next(it for it in q["items"] if it["char"] == "O")
            assert item_zero["saved_count"] == 1
            assert item_zero["hint_key"] == "digital.hint.zero"
            assert item_upper_o["hint_key"] == "digital.hint.upperO"

    # build_digital_capture_queue puro
    q_math = build_digital_capture_queue("math", pdir)
    item_int = next(it for it in q_math["items"] if it["char"] == "∫")
    assert item_int["alinhamento"] == "centro"
    assert item_int["baseline_ratio"] == BASELINE_RATIO_CENTRO

    # Renderizacao normal com tinta azul (#1D4ED8) comprovando recoloracao
    pdf_azul = tmp_path / "digital_azul.pdf"
    out_azul = renderizar_texto(
        segmentos=[("Ola g'p 10", "#1D4ED8")],
        glifos_dir=pdir,
        saida_path=pdf_azul,
        pauta=True,
        pauta_mm=7.0,
        cor="#1D4ED8",
        escala=0.65,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert out_azul["caracteres_ausentes"] == []
    assert Path(out_azul["pdf"]).is_file()
    assert Path(out_azul["pdf"]).read_bytes().startswith(b"%PDF")
    assert len(out_azul["pngs"]) == 1
    png_path = Path(out_azul["pngs"][0])
    assert png_path.is_file()
    with Image.open(png_path) as im_out:
        arr = np.asarray(im_out.convert("RGB"), dtype=np.int16)
        blue_ink = (arr[:, :, 2] - arr[:, :, 0]) > 60
        assert int(np.count_nonzero(blue_ink)) > 300

    # Renderizacao em modo escaneado
    pdf_scan = tmp_path / "digital_scan.pdf"
    out_scan = renderizar_texto(
        segmentos=[("Ola g'p 10", "#141414")],
        glifos_dir=pdir,
        saida_path=pdf_scan,
        pauta=True,
        pauta_mm=7.0,
        escala=0.65,
        seed=7,
        ritmo_humano=True,
        modo_escaneado=True,
    )
    assert out_scan["caracteres_ausentes"] == []
    assert Path(out_scan["pdf"]).is_file()
    assert Path(out_scan["pdf"]).read_bytes().startswith(b"%PDF")


def test_i18n_digital_pad_parity_e_contratos_ui() -> None:
    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(langs)

    base_keys = set(dicts["pt-BR"].keys())
    required_keys = [
        "profiles.drawVariation",
        "digital.panelTitle",
        "digital.panelBadge",
        "digital.destProfile",
        "digital.newProfileBtn",
        "digital.charsetLabel",
        "digital.targetVarsLabel",
        "digital.progressLabel",
        "digital.charPosition",
        "digital.charVarsBadge",
        "digital.charVarsOnly",
        "digital.prevBtn",
        "digital.skipBtn",
        "digital.nextBtn",
        "digital.thicknessLabel",
        "digital.undoBtn",
        "digital.redoBtn",
        "digital.clearBtn",
        "digital.saveBtn",
        "digital.savingBtn",
        "digital.closeBtn",
        "digital.shortcutsHint",
        "digital.modalTitle",
        "digital.modalShortcutsHint",
        "digital.readonlyWarn",
        "digital.emptyCanvasWarn",
        "digital.savedToast",
        "digital.completedToast",
        "digital.guideAsc",
        "digital.guideX",
        "digital.guideBase",
        "digital.guideDesc",
        "digital.guideCenter",
        "digital.hint.zero",
        "digital.hint.upperO",
        "digital.hint.descender",
    ]
    for lang in langs:
        assert set(dicts[lang].keys()) == base_keys
        for key in required_keys:
            val = dicts[lang].get(key)
            assert isinstance(val, str) and val.strip() != ""

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="digital-capture-panel"' in html
    assert 'id="digital-ink-canvas"' in html
    assert 'id="digital-guide-canvas"' in html
    assert 'id="modal-digital-pad"' in html
    assert 'type="file"' not in html.lower()

    css = (ROOT_DIR / "ui" / "styles" / "app.css").read_text(encoding="utf-8")
    assert "touch-action: none;" in css

    pad_js = (ROOT_DIR / "ui" / "js" / "digital_pad.js").read_text(encoding="utf-8")
    assert "setPointerCapture" in pad_js
    assert 'pointerType === "pen"' in pad_js
    assert "pointerdown" in pad_js
    assert "pointermove" in pad_js
    assert "pointerup" in pad_js
    assert "pointercancel" in pad_js
    assert "quadraticCurveTo" in pad_js
