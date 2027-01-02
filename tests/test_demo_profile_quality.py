"""Testes de qualidade, preservacao e contrato dos perfis embutidos demo e demo_classic."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.profiles import list_glyphs  # noqa: E402
from handwrite.renderer import renderizar_paginas  # noqa: E402
from handwrite.sheets import (  # noqa: E402
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_FR,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"
DEMO_CLASSIC_DIR = ROOT_DIR / "assets" / "demo_classic_profile"
LOCALES_DIR = ROOT_DIR / "ui" / "js" / "locales"
I18N_JS_PATH = ROOT_DIR / "ui" / "js" / "i18n.js"

COMMON_ASCII = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
FREQUENT_ACCENTS = "áàâãéèêëíîïóòôõúùûüçñÿæœÁÀÂÃÉÈÊËÍÎÏÓÒÔÕÚÙÛÜÇÑŸÆŒ"
COMMON_CYRILLIC = "абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
REQUESTED_MATH_OPS = "+-=×÷±≈≠≤≥√π∞∑∫°²³^_()[]{}"


def _make_ink_png_data_url() -> str:
    img = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.line([(20, 90), (60, 25), (100, 90)], fill=(20, 20, 20, 255), width=8)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def test_demo_ofl_license_classic_integrity_and_no_ttf() -> None:
    ofl_path = DEMO_DIR / "OFL.txt"
    assert ofl_path.is_file()
    ofl_text = ofl_path.read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in ofl_text
    assert "Caveat" in ofl_text

    # Zero arquivos .ttf embutidos em assets/
    ttf_files = list((ROOT_DIR / "assets").rglob("*.ttf"))
    assert ttf_files == [], f"Arquivos .ttf indevidos em assets/: {ttf_files}"

    # Integridade de demo_classic_profile
    classic_meta_path = DEMO_CLASSIC_DIR / "metadados.json"
    assert classic_meta_path.is_file()
    classic_meta = json.loads(classic_meta_path.read_text(encoding="utf-8"))
    classic_glifos = classic_meta.get("glifos", {})
    assert len(classic_glifos) >= 260
    for ch, vars_list in classic_glifos.items():
        assert isinstance(vars_list, list) and vars_list, f"Sem variacoes em classic: {ch!r}"
        for item in vars_list:
            img_path = DEMO_CLASSIC_DIR / item["arquivo"]
            assert img_path.is_file(), f"PNG ausente em demo_classic: {img_path}"


def test_bridge_lists_both_demos_boots_with_demo_and_enforces_readonly(
    tmp_path: Path,
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)

    listed = bridge.list_profiles()
    assert listed["ok"] is True
    by_id = {p["id"]: p for p in listed["profiles"]}
    assert "demo" in by_id
    assert "demo_classic" in by_id
    assert by_id["demo"]["readonly"] is True
    assert by_id["demo_classic"]["readonly"] is True

    # Boot limpo seleciona demo (nao demo_classic)
    init = bridge.get_initial_state()
    assert init["ok"] is True
    default_path = Path(init["default_profile"]).resolve()
    assert default_path == DEMO_DIR.resolve()
    assert default_path != DEMO_CLASSIC_DIR.resolve()

    # Mutações bloqueadas em ambos os perfis com error_code == "profile_readonly"
    tiny_url = _make_ink_png_data_url()
    dummy_scan = tmp_path / "scan.png"
    Image.new("RGB", (64, 64), (255, 255, 255)).save(dummy_scan)

    for pid in ("demo", "demo_classic"):
        r_save = bridge.save_digital_glyph(pid, "a", tiny_url)
        assert r_save["ok"] is False
        assert r_save["error_code"] == "profile_readonly"

        r_off = bridge.update_glyph_offset(pid, "a", 0, 1.0)
        assert r_off["ok"] is False
        assert r_off["error_code"] == "profile_readonly"

        r_del = bridge.delete_glyph_variation(pid, "a", 0)
        assert r_del["ok"] is False
        assert r_del["error_code"] == "profile_readonly"

        r_scan = bridge.import_scan([str(dummy_scan)], profile=pid)
        assert r_scan["ok"] is False
        assert r_scan["error_code"] == "profile_readonly"

    # Clonar demo_classic cria perfil editavel do usuario
    cloned = bridge.create_profile("Minha Copia Classica", clone_from="demo_classic")
    assert cloned["ok"] is True
    assert cloned["profile"]["readonly"] is False
    assert Path(cloned["profile"]["caminho"]).is_relative_to((tmp_path / "perfis").resolve())

    # Renderiza ambos e confirma imagens distintas
    sample_text = "Olá, mundo! Cálculo: α + β = √(x² + y²)."
    pags_demo, aus_demo = renderizar_paginas(
        texto=sample_text,
        glifos_dir=DEMO_DIR,
        pauta=True,
        escala=0.65,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    pags_classic, _aus_classic = renderizar_paginas(
        texto="Olá, mundo! Calculo simples.",
        glifos_dir=DEMO_CLASSIC_DIR,
        pauta=True,
        escala=0.65,
        seed=42,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    assert aus_demo == []
    assert len(pags_demo) >= 1 and len(pags_classic) >= 1

    # Compara o mesmo texto nos dois perfis para garantir visual distinto
    same_text = "Caligrafia manuscrita demo 2026"
    pg_new, _ = renderizar_paginas(
        texto=same_text,
        glifos_dir=DEMO_DIR,
        pauta=False,
        escala=0.65,
        seed=7,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    pg_old, _ = renderizar_paginas(
        texto=same_text,
        glifos_dir=DEMO_CLASSIC_DIR,
        pauta=False,
        escala=0.65,
        seed=7,
        ritmo_humano=False,
        modo_escaneado=False,
    )
    arr_new = np.asarray(pg_new[0].convert("RGB"), dtype=np.int16)
    arr_old = np.asarray(pg_old[0].convert("RGB"), dtype=np.int16)
    assert arr_new.shape == arr_old.shape
    assert int(np.count_nonzero(np.abs(arr_new - arr_old).sum(axis=2) > 10)) > 5000

    # Roundtrip de preview via bridge para demo_classic e deteccao de '¥' ausente em demo
    prev_classic = bridge.render_preview(
        {"mode": "continuous", "profile": "demo_classic", "texto": "Teste clássico"}
    )
    assert prev_classic["ok"] is True
    assert prev_classic["image"]

    prev_missing = bridge.render_preview(
        {"mode": "continuous", "profile": "demo", "texto": "Preco: ¥ 10"}
    )
    assert prev_missing["ok"] is True
    assert "¥" in prev_missing["ausentes"]


def test_demo_profile_coverage_variations_hashes_and_png_health() -> None:
    meta = json.loads((DEMO_DIR / "metadados.json").read_text(encoding="utf-8"))
    assert meta.get("readonly") is True
    glifos = meta.get("glifos", {})

    # '¥' (U+00A5) deve permanecer estritamente ausente
    assert "¥" not in glifos
    assert "\u00a5" not in glifos

    # Cobertura 100% em todos os conjuntos oficiais + operadores matematicos extras
    inspecao = list_glyphs(DEMO_DIR)
    for key, src in (
        ("pt", CARACTERES_PTBR),
        ("en", CARACTERES_EN),
        ("es", CARACTERES_ES),
        ("ru", CARACTERES_RU),
        ("fr", CARACTERES_FR),
        ("math", CARACTERES_MATEMATICA),
    ):
        cov = inspecao["cobertura"][key]
        expected_total = len(dict.fromkeys(src))
        assert cov["total"] == expected_total
        assert cov["presentes"] == expected_total
        assert cov["percentual"] == 100.0
        assert inspecao["ausentes"][key] == []

    for op in REQUESTED_MATH_OPS:
        assert op in glifos, f"Operador matematico ausente em demo: {op!r} (U+{ord(op):04X})"

    # Letras comuns possuem >= 4 variacoes com hashes SHA-256 distintos
    for ch in set(COMMON_ASCII + FREQUENT_ACCENTS + COMMON_CYRILLIC):
        if ch in glifos:
            vars_list = glifos[ch]
            assert len(vars_list) >= 4, f"Poucas variacoes para {ch!r}: {len(vars_list)}"
            hashes = {
                hashlib.sha256((DEMO_DIR / item["arquivo"]).read_bytes()).hexdigest()
                for item in vars_list
            }
            assert len(hashes) == len(vars_list), f"Hashes duplicados em {ch!r}"

    # Todos os PNGs abrem sem erro, possuem tinta e baseline_offset finito
    for ch, vars_list in glifos.items():
        assert isinstance(vars_list, list) and len(vars_list) >= 1
        for item in vars_list:
            bo = float(item["baseline_offset"])
            assert math.isfinite(bo) and bo > 0.0, f"baseline_offset invalido em {ch!r}: {bo}"
            img_path = DEMO_DIR / item["arquivo"]
            assert img_path.is_file(), f"PNG ausente: {img_path}"
            with Image.open(img_path) as im:
                alpha = np.asarray(im.convert("RGBA").getchannel("A"), dtype=np.uint8)
                assert int(np.count_nonzero(alpha > 0)) > 0, f"Glifo vazio: {img_path}"


def test_spec_and_locales_parity_for_demo_classic() -> None:
    spec_text = (ROOT_DIR / "HandwritePy.spec").read_text(encoding="utf-8")
    assert "('assets/demo_profile', 'assets/demo_profile')" in spec_text
    assert "('assets/demo_classic_profile', 'assets/demo_classic_profile')" in spec_text

    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)
    base_keys = set(dicts["pt-BR"].keys())
    for lang in expected_langs:
        assert (LOCALES_DIR / f"{lang}.js").is_file()
        assert set(dicts[lang].keys()) == base_keys
        label = dicts[lang].get("profiles.demoClassicName", "")
        assert isinstance(label, str) and label.strip() != ""
