"""Testes dedicados do Lote 2B: Cache LRU (A2-02), Preview sob demanda e Shutdown cooperativo (A1-07)."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import bridge as bridge_mod  # noqa: E402
from handwrite import paper as paper_mod  # noqa: E402
from handwrite import renderer as renderer_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.paper import (  # noqa: E402
    _carregar_fundo_personalizado,
    _criar_pagina_a4,
    abrir_documento_completo,
    limpar_caches_papel,
    mm_to_pt,
    rasterizar_pagina_documento,
)
from handwrite.renderer import (  # noqa: E402
    PREVIEW_CONTINUOUS_DPI,
    _carregar_glifos,
    _fechar_cache_glifos,
    iter_renderizar_paginas,
    limpar_cache_glifos,
    renderizar_lista_pdf_regioes,
)

DEMO_DIR = ROOT_DIR / "assets" / "demo_profile"


def _criar_perfil_sintetico(perfil_dir: Path, cor_alpha: int = 220) -> Path:
    perfil_dir.mkdir(parents=True, exist_ok=True)
    glyph_path = perfil_dir / "U+0061" / "0.png"
    glyph_path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.zeros((40, 30, 4), dtype=np.uint8)
    arr[5:35, 5:25, 3] = cor_alpha
    Image.fromarray(arr, mode="RGBA").save(glyph_path, format="PNG")
    meta = {
        "version": 1,
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": {
            "a": [
                {
                    "variacao": 0,
                    "unicode": "U+0061",
                    "arquivo": "U+0061/0.png",
                    "largura": 30,
                    "altura": 40,
                    "baseline_offset": 30.0,
                    "alinhamento": "base",
                }
            ]
        },
    }
    (perfil_dir / "metadados.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return perfil_dir


def _texto_multipagina(linhas: int = 125) -> str:
    return "\n".join(
        f"Linha {i:03d}: teste de preview sob demanda em 135 DPI."
        for i in range(1, linhas + 1)
    )


def _make_pdf(path: Path, num_pages: int = 2, label: str = "LOTE2B") -> Path:
    c = Canvas(str(path), pagesize=(mm_to_pt(210.0), mm_to_pt(297.0)))
    for idx in range(num_pages):
        c.setFillColorRGB(0.05, 0.05, 0.05)
        c.setFont("Helvetica", 16)
        c.drawString(48, mm_to_pt(270.0), f"{label} P{idx + 1}")
        c.showPage()
    c.save()
    return path


def _bump_mtime(path: Path, delta_ns: int = 5_000_000_000) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + delta_ns))


def test_cache_lru_glifos_hit_invalidacao_eviction_imutabilidade_e_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limpar_cache_glifos()
    try:
        p1 = _criar_perfil_sintetico(tmp_path / "p1", cor_alpha=200)
        p2 = _criar_perfil_sintetico(tmp_path / "p2", cor_alpha=180)
        p3 = _criar_perfil_sintetico(tmp_path / "p3", cor_alpha=160)

        open_calls = 0
        orig_open = Image.open

        def _counting_open(fp, *args, **kwargs):
            nonlocal open_calls
            open_calls += 1
            return orig_open(fp, *args, **kwargs)

        monkeypatch.setattr(Image, "open", _counting_open)

        # 1. Miss seguido de hit (zero releituras de PNG)
        meta1, cache1 = _carregar_glifos(p1)
        assert open_calls == 1
        assert int(np.asarray(cache1["a"][0][1]).max()) == 200

        # Mutacao in-place e fechamento pelo chamador nao corrompem o cache
        cache1["a"][0][1].paste(0, (0, 0, 30, 40))
        cache1["a"][0][0]["largura"] = 999
        meta1["cell_height_px"] = 1.0
        _fechar_cache_glifos(cache1)

        meta1b, cache1b = _carregar_glifos(p1)
        assert open_calls == 1
        assert int(np.asarray(cache1b["a"][0][1]).max()) == 200
        assert cache1b["a"][0][0]["largura"] == 30
        assert meta1b["cell_height_px"] == 195.0
        _fechar_cache_glifos(cache1b)

        # 2. Invalidacao automatica ao alterar PNG + mtime_ns
        png_p1 = p1 / "U+0061" / "0.png"
        arr_new = np.zeros((40, 30, 4), dtype=np.uint8)
        arr_new[5:35, 5:25, 3] = 111
        Image.fromarray(arr_new, mode="RGBA").save(png_p1, format="PNG")
        _bump_mtime(png_p1)
        _, cache1c = _carregar_glifos(p1)
        assert open_calls == 2
        assert int(np.asarray(cache1c["a"][0][1]).max()) == 111
        _fechar_cache_glifos(cache1c)

        # 3. Invalidacao automatica ao alterar metadados.json
        meta_path = p1 / "metadados.json"
        meta_data = json.loads(meta_path.read_text(encoding="utf-8"))
        meta_data["cell_height_px"] = 210.0
        meta_path.write_text(json.dumps(meta_data), encoding="utf-8")
        _bump_mtime(meta_path)
        meta1d, cache1d = _carregar_glifos(p1)
        assert open_calls == 3
        assert meta1d["cell_height_px"] == 210.0
        _fechar_cache_glifos(cache1d)

        # 4. Eviction LRU com limite reduzido para 2 perfis
        monkeypatch.setattr(renderer_mod, "_GLYPH_CACHE_MAX_PROFILES", 2)
        limpar_cache_glifos()
        open_calls = 0
        _, c = _carregar_glifos(p1)
        _fechar_cache_glifos(c)
        _, c = _carregar_glifos(p2)
        _fechar_cache_glifos(c)
        assert open_calls == 2

        # Acessa p1 para torna-lo mais recente; p2 deve ser evictado ao carregar p3
        _, c = _carregar_glifos(p1)
        _fechar_cache_glifos(c)
        assert open_calls == 2
        _, c = _carregar_glifos(p3)
        _fechar_cache_glifos(c)
        assert open_calls == 3

        _, c = _carregar_glifos(p1)
        _fechar_cache_glifos(c)
        assert open_calls == 3  # p1 ainda em cache
        _, c = _carregar_glifos(p2)
        _fechar_cache_glifos(c)
        assert open_calls == 4  # p2 foi evictado e recarregado

        # 5. Limpeza explicita de um perfil e de todos
        limpar_cache_glifos(p2)
        _, c = _carregar_glifos(p2)
        _fechar_cache_glifos(c)
        assert open_calls == 5
        limpar_cache_glifos()
        _, c = _carregar_glifos(p2)
        _fechar_cache_glifos(c)
        assert open_calls == 6

        # 6. Seguranca concorrente com multiplas threads
        def _worker(idx: int) -> int:
            alvo = (p1, p2, p3)[idx % 3]
            if idx % 7 == 0:
                limpar_cache_glifos(alvo)
            _, cache_w = _carregar_glifos(alvo)
            try:
                return int(np.asarray(cache_w["a"][0][1]).max())
            finally:
                _fechar_cache_glifos(cache_w)

        with ThreadPoolExecutor(max_workers=6) as pool:
            vals = list(pool.map(_worker, range(30)))
        assert all(v in (111, 160, 180) for v in vals)
    finally:
        limpar_cache_glifos()


def test_cache_lru_papel_fundo_e_pdf_hit_eviction_mtime_e_imutabilidade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limpar_caches_papel()
    try:
        # 1. _criar_pagina_a4: hit, imutabilidade e eviction
        a4_cache = paper_mod._ImageLRUCache(max_entries=2, max_bytes=10 * 1024 * 1024)
        monkeypatch.setattr(paper_mod, "_A4_PAGE_CACHE", a4_cache)

        p_a = _criar_pagina_a4(True, 50.0, 25.0, 200, 300)
        orig_pixel = p_a.getpixel((100, 50))
        ImageDraw.Draw(p_a).rectangle([0, 0, 199, 299], fill=(255, 0, 0, 255))
        p_a.close()

        p_a2 = _criar_pagina_a4(True, 50.0, 25.0, 200, 300)
        assert p_a2.getpixel((100, 50)) == orig_pixel
        p_a2.close()

        _criar_pagina_a4(False, 50.0, 25.0, 200, 300).close()
        # Acessa chave pauta=True para tornar mais recente; pauta=False deve sair ao inserir 3a chave
        _criar_pagina_a4(True, 50.0, 25.0, 200, 300).close()
        _criar_pagina_a4(True, 60.0, 30.0, 200, 300).close()
        assert len(a4_cache._entries) == 2

        # 2. _carregar_fundo_personalizado: hit, imutabilidade e invalidacao por mtime
        bg_path = tmp_path / "fundo.png"
        Image.new("RGB", (200, 280), (240, 240, 235)).save(bg_path, format="PNG")
        open_count = 0
        orig_abrir = paper_mod._abrir_imagem_rgb_plana

        def _counting_abrir(src):
            nonlocal open_count
            open_count += 1
            return orig_abrir(src)

        monkeypatch.setattr(paper_mod, "_abrir_imagem_rgb_plana", _counting_abrir)

        bg1, bl1, _, _ = _carregar_fundo_personalizado(bg_path, 200, 280)
        assert open_count == 1
        bg1.paste((0, 0, 0), (0, 0, 200, 280))
        bl1.clear()
        bg1.close()

        bg2, bl2, _, _ = _carregar_fundo_personalizado(bg_path, 200, 280)
        assert open_count == 1
        assert bg2.getpixel((10, 10)) == (240, 240, 235)
        assert len(bl2) >= 1
        bg2.close()

        Image.new("RGB", (200, 280), (220, 230, 240)).save(bg_path, format="PNG")
        _bump_mtime(bg_path)
        bg3, _, _, _ = _carregar_fundo_personalizado(bg_path, 200, 280)
        assert open_count == 2
        assert bg3.getpixel((10, 10)) == (220, 230, 240)
        bg3.close()

        # 3. Cache LRU de paginas PDF: hit, imutabilidade, invalidacao por mtime e eviction
        pdf_cache = paper_mod._ImageLRUCache(max_entries=2, max_bytes=40 * 1024 * 1024)
        monkeypatch.setattr(paper_mod, "_PDF_PAGE_CACHE", pdf_cache)
        render_calls = 0
        orig_render = paper_mod._render_pdfium_page_rgb

        def _counting_render(*args, **kwargs):
            nonlocal render_calls
            render_calls += 1
            return orig_render(*args, **kwargs)

        monkeypatch.setattr(paper_mod, "_render_pdfium_page_rgb", _counting_render)

        pdf_path = _make_pdf(tmp_path / "cache_test.pdf", num_pages=3, label="V1")
        img0, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=72)
        assert render_calls == 1
        orig_p0_px = img0.getpixel((20, 20))
        img0.paste((255, 0, 0), (0, 0, img0.width, img0.height))
        img0.close()

        # Hit via DocumentoAberto.rasterizar (compartilha cache com rasterizar_pagina_documento)
        with abrir_documento_completo(pdf_path) as handle:
            img0_hit, _, _ = handle.rasterizar(0, 72)
            assert render_calls == 1
            assert img0_hit.getpixel((20, 20)) == orig_p0_px
            img0_hit.close()

            # Preenche LRU (p1) e força eviction (p2 descarta p0)
            i1, _, _ = handle.rasterizar(1, 72)
            i1.close()
            assert render_calls == 2
            i2, _, _ = handle.rasterizar(2, 72)
            i2.close()
            assert render_calls == 3
            assert len(pdf_cache._entries) == 2

            i0_miss, _, _ = handle.rasterizar(0, 72)
            i0_miss.close()
            assert render_calls == 4

        # Invalidacao por mudanca de mtime no PDF
        _make_pdf(pdf_path, num_pages=3, label="V2")
        _bump_mtime(pdf_path)
        i0_v2, _, _ = rasterizar_pagina_documento(pdf_path, page_index=0, dpi=72)
        i0_v2.close()
        assert render_calls == 5

        limpar_caches_papel()
        assert len(pdf_cache._entries) == 0
    finally:
        limpar_caches_papel()


def test_preview_continuo_sob_demanda_135_dpi_e_payload_compacto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limpar_cache_glifos()
    limpar_caches_papel()
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    payload = {
        "profile": "demo",
        "texto": _texto_multipagina(125),
        "pauta": True,
        "pauta_mm": 7.0,
        "modo_escaneado": False,
        "ritmo_humano": True,
        "seed": 42,
    }

    nova_pagina_calls = 0
    orig_nova_pagina = renderer_mod._nova_pagina

    def _counting_nova_pagina(ctx):
        nonlocal nova_pagina_calls
        nova_pagina_calls += 1
        return orig_nova_pagina(ctx)

    monkeypatch.setattr(renderer_mod, "_nova_pagina", _counting_nova_pagina)

    res0 = bridge.render_preview(payload, page_index=0)
    assert res0["ok"] is True
    assert res0["cancelled"] is False
    assert res0["total_pages"] >= 4
    assert res0["num_pages"] == res0["total_pages"]
    assert res0["page_index"] == 0
    assert res0["dpi"] == PREVIEW_CONTINUOUS_DPI
    assert len(res0["pages"]) == 1
    assert res0["image"] == res0["pages"][0]
    assert nova_pagina_calls == 1

    raw0 = base64.b64decode(res0["image"].split(",", 1)[1])
    assert len(raw0) < 300 * 1024
    with Image.open(io.BytesIO(raw0)) as im0:
        assert im0.format == "JPEG"
        assert im0.width <= 1100
        assert im0.width < 1300

    res2 = bridge.render_preview(payload, page_index=2)
    assert res2["ok"] is True
    assert res2["cancelled"] is False
    assert res2["total_pages"] == res0["total_pages"]
    assert res2["page_index"] == 2
    assert len(res2["pages"]) == 1
    assert res2["image"] != res0["image"]
    assert nova_pagina_calls == 2

    # Mesma pagina com mesma seed gera frame identico
    res2_repeat = bridge.render_preview(payload, page_index=2)
    assert res2_repeat["ok"] is True
    assert res2_repeat["image"] == res2["image"]

    # Verifica clamping de DPI (120-150) no preview do modo regioes
    pdf_path = _make_pdf(tmp_path / "reg_dpi.pdf", num_pages=2)
    assert bridge.load_pdf_regions_document(str(pdf_path))["ok"] is True
    r_lo = bridge.render_pdf_regions_preview(
        {"profile": "demo", "page_index": 0, "dpi": 72, "regions": []}
    )
    r_hi = bridge.render_pdf_regions_preview(
        {"profile": "demo", "page_index": 0, "dpi": 300, "regions": []}
    )
    assert r_lo["ok"] is True and r_lo["dpi"] == 120
    assert r_hi["ok"] is True and r_hi["dpi"] == 150


def test_cancelamento_cooperativo_e_geracoes_concorrentes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. cancel_event ja setado em iter_renderizar_paginas
    ev = threading.Event()
    ev.set()
    info_out: dict = {}
    pages = list(
        iter_renderizar_paginas(
            texto=_texto_multipagina(40),
            glifos_dir=DEMO_DIR,
            info_out=info_out,
            cancel_event=ev,
        )
    )
    assert pages == []
    assert info_out["cancelled"] is True

    # 2. cancel_event ja setado em renderizar_lista_pdf_regioes
    pdf_path = _make_pdf(tmp_path / "cancel_reg.pdf", num_pages=2)
    out_pdf = tmp_path / "nao_gerar.pdf"
    res_reg_cancel = renderizar_lista_pdf_regioes(
        documento=pdf_path,
        regioes=[],
        dir_glifos=DEMO_DIR,
        saida_pdf=out_pdf,
        cancel_event=ev,
    )
    assert res_reg_cancel["cancelled"] is True
    assert res_reg_cancel["pages"] == []
    assert res_reg_cancel["pdf"] is None
    assert not out_pdf.exists()

    # 3. Concorrencia de geracoes em render_preview
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    gen1_started = threading.Event()
    gen1_cancelled_seen = threading.Event()
    call_idx = 0
    call_lock = threading.Lock()
    orig_iter = renderer_mod.iter_renderizar_paginas

    def _controlled_iter(*args, **kwargs):
        nonlocal call_idx
        with call_lock:
            call_idx += 1
            my_idx = call_idx
        cancel_ev = kwargs.get("cancel_event")
        if my_idx == 1:
            gen1_started.set()
            assert cancel_ev is not None
            if cancel_ev.wait(timeout=3.0):
                gen1_cancelled_seen.set()
        return orig_iter(*args, **kwargs)

    monkeypatch.setattr(renderer_mod, "iter_renderizar_paginas", _controlled_iter)
    monkeypatch.setattr(bridge_mod, "iter_renderizar_paginas", _controlled_iter, raising=False)

    results: dict[str, dict] = {}
    t1 = threading.Thread(
        target=lambda: results.__setitem__(
            "g1", bridge.render_preview({"profile": "demo", "texto": "Gen 1"})
        )
    )
    t1.start()
    assert gen1_started.wait(timeout=3.0)
    results["g2"] = bridge.render_preview({"profile": "demo", "texto": "Gen 2"})
    t1.join(timeout=5.0)
    assert not t1.is_alive()
    assert gen1_cancelled_seen.is_set()
    assert results["g1"]["ok"] is True and results["g1"]["cancelled"] is True
    assert results["g2"]["ok"] is True and results["g2"]["cancelled"] is False

    # 4. Concorrencia de geracoes em render_pdf_regions_preview
    assert bridge.load_pdf_regions_document(str(pdf_path))["ok"] is True
    reg_gen1_started = threading.Event()
    reg_gen1_cancelled = threading.Event()
    reg_calls = 0
    orig_reg = bridge_mod.renderizar_lista_pdf_regioes

    def _controlled_reg(*args, **kwargs):
        nonlocal reg_calls
        with call_lock:
            reg_calls += 1
            my_idx = reg_calls
        cancel_ev = kwargs.get("cancel_event")
        if my_idx == 1:
            reg_gen1_started.set()
            assert cancel_ev is not None
            if cancel_ev.wait(timeout=3.0):
                reg_gen1_cancelled.set()
        return orig_reg(*args, **kwargs)

    monkeypatch.setattr(bridge_mod, "renderizar_lista_pdf_regioes", _controlled_reg)
    reg_results: dict[str, dict] = {}
    rt1 = threading.Thread(
        target=lambda: reg_results.__setitem__(
            "g1",
            bridge.render_pdf_regions_preview(
                {"profile": "demo", "page_index": 0, "regions": []}
            ),
        )
    )
    rt1.start()
    assert reg_gen1_started.wait(timeout=3.0)
    reg_results["g2"] = bridge.render_pdf_regions_preview(
        {"profile": "demo", "page_index": 1, "regions": []}
    )
    rt1.join(timeout=5.0)
    assert not rt1.is_alive()
    assert reg_gen1_cancelled.is_set()
    assert reg_results["g1"]["ok"] is True and reg_results["g1"]["cancelled"] is True
    assert reg_results["g2"]["ok"] is True and reg_results["g2"]["cancelled"] is False


def test_shutdown_cooperativo_aguarda_worker_e_protege_temporarios(
    tmp_path: Path,
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    pdf_path = _make_pdf(tmp_path / "drop_shutdown.pdf", num_pages=1)
    raw_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
    staged = bridge.receive_dropped_files(
        [{"name": "drop_shutdown.pdf", "data_b64": raw_b64}],
        kind="pdf_list",
    )
    assert staged["ok"] is True
    staged_file = Path(staged["path"])
    temp_root = bridge._drop_temp_dir
    assert temp_root is not None and temp_root.is_dir()

    worker_entered = threading.Event()
    worker_done = threading.Event()
    worker_state: dict[str, object] = {}

    def _worker() -> None:
        with bridge._track_operation(protected_paths=[staged_file]) as op_cancel:
            worker_entered.set()
            signaled = op_cancel.wait(timeout=5.0)
            time.sleep(0.08)
            worker_state["signaled"] = signaled
            worker_state["file_still_exists"] = staged_file.is_file()
            worker_state["bytes_len"] = len(staged_file.read_bytes())
        worker_done.set()

    wt = threading.Thread(target=_worker)
    wt.start()
    assert worker_entered.wait(timeout=3.0)

    res_shutdown = bridge.shutdown(timeout=5.0)
    assert res_shutdown["ok"] is True
    assert res_shutdown["shutdown"] is True
    assert res_shutdown["active_remaining"] == 0
    assert res_shutdown["cleaned"] is True
    assert worker_done.is_set()
    assert worker_state["signaled"] is True
    assert worker_state["file_still_exists"] is True
    assert int(worker_state["bytes_len"]) > 0
    assert not temp_root.exists()
    wt.join(timeout=2.0)
    assert not wt.is_alive()

    # Idempotencia na segunda chamada
    res_again = bridge.shutdown(timeout=1.0)
    assert res_again["ok"] is True
    assert res_again["shutdown"] is True

    # Timeout extremo: nao remove pasta enquanto worker ainda segura referencia
    bridge2 = HandwriteBridge(base_dir=tmp_path, resource_dir=ROOT_DIR)
    staged2 = bridge2.receive_dropped_files(
        [{"name": "hold.pdf", "data_b64": raw_b64}],
        kind="pdf_list",
    )
    staged_file2 = Path(staged2["path"])
    temp_root2 = bridge2._drop_temp_dir
    assert temp_root2 is not None and temp_root2.is_dir()

    hold_entered = threading.Event()
    release_worker = threading.Event()

    def _blocking_worker() -> None:
        with bridge2._track_operation(protected_paths=[staged_file2]):
            hold_entered.set()
            release_worker.wait(timeout=5.0)

    bt = threading.Thread(target=_blocking_worker)
    bt.start()
    assert hold_entered.wait(timeout=3.0)

    res_timeout = bridge2.shutdown(timeout=0.05)
    assert res_timeout["ok"] is True
    assert res_timeout["active_remaining"] == 1
    assert res_timeout["cleaned"] is False
    assert staged_file2.is_file()

    release_worker.set()
    bt.join(timeout=3.0)
    res_final = bridge2.shutdown(timeout=2.0)
    assert res_final["ok"] is True
    assert res_final["active_remaining"] == 0
    assert res_final["cleaned"] is True
    assert not temp_root2.exists()

    # main.py conecta events.closed e finally a bridge.shutdown
    main_src = (ROOT_DIR / "main.py").read_text(encoding="utf-8")
    assert "window.events.closed += bridge.shutdown" in main_src
    assert "bridge.shutdown()" in main_src
