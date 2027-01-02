"""Testes dedicados do Lote 4A (A4-01 e A4-13): importadores, Smart Paste e D&D."""

from __future__ import annotations

import base64
import io
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import importers as importers_mod  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402
from handwrite.importers import (  # noqa: E402
    import_document_file,
    import_docx,
    import_markdown,
    import_pdf_text,
    import_text,
)

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _make_png_bytes(size: tuple[int, int] = (48, 32), color: tuple[int, int, int] = (20, 90, 200)) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([6, 6, size[0] - 6, size[1] - 6], fill=color)
    im.save(buf, format="PNG")
    return buf.getvalue()


def _build_docx(
    destino: Path,
    body_xml: str,
    *,
    rels_xml: str | None = None,
    media: dict[str, bytes] | None = None,
    extra_entries: dict[str, bytes] | None = None,
    include_document_xml: bool = True,
) -> Path:
    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}" xmlns:a="{_A_NS}" '
        f'xmlns:wp="{_WP_NS}" xmlns:pic="{_PIC_NS}">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if include_document_xml:
            zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        if rels_xml is not None:
            zf.writestr("word/_rels/document.xml.rels", rels_xml.encode("utf-8"))
        if media:
            for rel_path, data in media.items():
                zf.writestr(rel_path, data)
        if extra_entries:
            for name, data in extra_entries.items():
                zf.writestr(name, data)
    return destino


def _make_digital_pdf(
    destino: Path,
    pages_lines: list[list[str]],
    *,
    owner_password: str | None = None,
    user_password: str = "",
) -> Path:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, page_h = A4
    for lines in pages_lines:
        y = page_h - 48
        c.setFont("Helvetica", 11)
        for line in lines:
            c.drawString(56, y, line)
            y -= 18
        c.showPage()
    c.save()
    buf.seek(0)

    if owner_password is None and not user_password:
        destino.write_bytes(buf.getvalue())
        return destino

    reader = PdfReader(buf)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(
        user_password=user_password,
        owner_password=owner_password or "owner_secret",
        algorithm="RC4-128",
    )
    with destino.open("wb") as stream:
        writer.write(stream)
    return destino


def _make_scanned_image_pdf(destino: Path) -> Path:
    img = Image.new("RGB", (600, 800), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([80, 120, 520, 200], fill=(30, 30, 30))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawImage(ImageReader(img), 40, 60, width=515, height=720)
    c.showPage()
    c.save()
    destino.write_bytes(buf.getvalue())
    return destino


# ---------------------------------------------------------------------------
# DOCX OOXML + imagens + formatacao
# ---------------------------------------------------------------------------


def test_import_docx_preserves_formatting_table_and_embedded_image(tmp_path: Path) -> None:
    png_bytes = _make_png_bytes((64, 40), (15, 110, 210))
    rels_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_RELS_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/image1.png"/>'
        "</Relationships>"
    )
    body_xml = """
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>Resumo do Capitulo</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>Amarelo</w:t></w:r>
      <w:r><w:t xml:space="preserve"> </w:t></w:r>
      <w:r><w:rPr><w:highlight w:val="green"/></w:rPr><w:t>Verde</w:t></w:r>
      <w:r><w:tab/></w:r>
      <w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>Sub</w:t></w:r>
      <w:r><w:br/></w:r>
      <w:r><w:rPr><w:strike/></w:rPr><w:t>Errado</w:t></w:r>
      <w:r><w:rPr><w:color w:val="1D4ED8"/></w:rPr><w:t>Azul</w:t></w:r>
      <w:r><w:rPr><w:color w:val="000000"/></w:rPr><w:t>Preto</w:t></w:r>
    </w:p>
    <w:p>
      <w:r>
        <w:drawing>
          <wp:inline>
            <a:graphic>
              <a:graphicData>
                <pic:pic>
                  <pic:blipFill>
                    <a:blip r:embed="rId1"/>
                  </pic:blipFill>
                </pic:pic>
              </a:graphicData>
            </a:graphic>
          </wp:inline>
        </w:drawing>
      </w:r>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Col1</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Col2</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
    """
    docx_path = _build_docx(
        tmp_path / "aula.docx",
        body_xml,
        rels_xml=rels_xml,
        media={"word/media/image1.png": png_bytes},
    )

    res = import_docx(docx_path)
    assert res["source_type"] == "docx"
    assert res["filename"] == "aula.docx"
    assert res["warnings"] == []
    assert res["warning_codes"] == []

    full_text = "".join(seg["text"] for seg in res["segments"])
    assert "[u]Resumo do Capitulo[/u]" in full_text
    assert "[hl]Amarelo[/hl]" in full_text
    assert "[hl=verde]Verde[/hl]" in full_text
    assert "\t" in full_text
    assert "[u]Sub[/u]" in full_text
    assert "[s]Errado[/s]" in full_text
    assert "[img:docx_fig1|largura=75%]" in full_text
    assert "Col1 | Col2" in full_text

    # Cor cromatica vira segmento #1D4ED8 e preto neutro fica None (cor ativa da caneta)
    blue_segs = [s for s in res["segments"] if s["color"] == "#1D4ED8"]
    assert any("Azul" in s["text"] for s in blue_segs)
    black_segs = [s for s in res["segments"] if s["color"] is None]
    assert any("Preto" in s["text"] for s in black_segs)

    # Imagem extraida com metadados corretos
    assert len(res["figures"]) == 1
    fig = res["figures"][0]
    assert fig["id"] == "docx_fig1"
    assert fig["mime"] == "image/png"
    assert fig["width"] == 64
    assert fig["height"] == 40
    assert fig["data"] == png_bytes


def test_import_docx_corrupt_image_warns_without_dropping_text(tmp_path: Path) -> None:
    rels_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_RELS_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/bad.png"/>'
        "</Relationships>"
    )
    body_xml = """
    <w:p><w:r><w:t>Texto preservado</w:t></w:r></w:p>
    <w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>
    """
    docx_path = _build_docx(
        tmp_path / "img_bad.docx",
        body_xml,
        rels_xml=rels_xml,
        media={"word/media/bad.png": b"NOT-A-VALID-PNG"},
    )
    res = import_docx(docx_path)
    full_text = "".join(seg["text"] for seg in res["segments"])
    assert "Texto preservado" in full_text
    assert res["figures"] == []
    assert "docx_image_skipped" in res["warning_codes"]
    assert len(res["warnings"]) == 1


# ---------------------------------------------------------------------------
# Seguranca DOCX (zip-bomb, path traversal, XXE, corrompido, UNC)
# ---------------------------------------------------------------------------


def test_import_docx_security_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Path traversal com ../
    trav_docx = _build_docx(
        tmp_path / "trav.docx",
        "<w:p><w:r><w:t>ok</w:t></w:r></w:p>",
        extra_entries={"../evil.txt": b"boom"},
    )
    with pytest.raises(ValueError, match="traversal|insegura"):
        import_docx(trav_docx)

    # 2. Caminho absoluto
    abs_docx = _build_docx(
        tmp_path / "abs.docx",
        "<w:p><w:r><w:t>ok</w:t></w:r></w:p>",
        extra_entries={"/etc/passwd": b"boom"},
    )
    with pytest.raises(ValueError, match="absoluto|insegura"):
        import_docx(abs_docx)

    # 3. Zip-bomb (razao de compressao acima do limite)
    bomb_payload = b"A" * (2 * 1024 * 1024)
    bomb_docx = _build_docx(
        tmp_path / "bomb.docx",
        "<w:p><w:r><w:t>ok</w:t></w:r></w:p>",
        extra_entries={"word/junk.bin": bomb_payload},
    )
    with pytest.raises(ValueError, match="zip-bomb|compressao|descompactado"):
        import_docx(bomb_docx)

    # 4. Excesso de bytes descompactados totais (limite monkeypatched)
    monkeypatch.setattr(importers_mod, "MAX_DOCX_UNCOMPRESSED_BYTES", 2048)
    big_docx = _build_docx(
        tmp_path / "big.docx",
        "<w:p><w:r><w:t>" + ("x" * 4000) + "</w:t></w:r></w:p>",
    )
    with pytest.raises(ValueError, match="descompactado|zip-bomb"):
        import_docx(big_docx)
    monkeypatch.undo()

    # 5. Excesso de entradas
    monkeypatch.setattr(importers_mod, "MAX_DOCX_ENTRIES", 2)
    many_docx = _build_docx(
        tmp_path / "many.docx",
        "<w:p><w:r><w:t>ok</w:t></w:r></w:p>",
        extra_entries={"a.txt": b"1", "b.txt": b"2"},
    )
    with pytest.raises(ValueError, match="entradas"):
        import_docx(many_docx)
    monkeypatch.undo()

    # 6. Declaracao XML insegura (DOCTYPE/ENTITY)
    xxe_docx = tmp_path / "xxe.docx"
    with zipfile.ZipFile(xxe_docx, "w") as zf:
        zf.writestr(
            "word/document.xml",
            b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><w:document/>',
        )
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY|insegura"):
        import_docx(xxe_docx)

    # 7. Sem word/document.xml
    missing_docx = _build_docx(tmp_path / "missing.docx", "", include_document_xml=False)
    with pytest.raises(ValueError, match="word/document.xml"):
        import_docx(missing_docx)

    # 8. Arquivo corrompido (nao e ZIP)
    corrupt_docx = tmp_path / "corrupt.docx"
    corrupt_docx.write_bytes(b"not a zip archive")
    with pytest.raises(ValueError, match="invalido|corrompido"):
        import_docx(corrupt_docx)

    # 9. Caminho UNC rejeitado
    with pytest.raises(ValueError):
        import_docx(r"\\evil-host\share\doc.docx")


# ---------------------------------------------------------------------------
# Markdown e Texto plano
# ---------------------------------------------------------------------------


def test_import_markdown_and_text_nfc_and_encoding_fallback(tmp_path: Path) -> None:
    md_content = (
        "# Titulo Principal\n\n"
        "Texto com ==destaque importante==, ~~erro antigo~~ e <u>sublinhado</u>.\n"
        "**Negrito** e *italico* e __sub_md__ com [link](https://example.com).\n"
        "* Item um\n"
        "1. Primeiro\n"
        "Inline $\\frac{a_1}{b_2}$ e bloco:\n"
        "$$\n"
        "x^2 + y^2 = r_0^2\n"
        "$$\n"
    )
    md_path = tmp_path / "nota.md"
    md_path.write_text(md_content, encoding="utf-8")

    md_res = import_markdown(md_path)
    assert md_res["source_type"] == "markdown"
    txt = md_res["segments"][0]["text"]
    assert "[u]Titulo Principal[/u]" in txt
    assert "[hl]destaque importante[/hl]" in txt
    assert "[s]erro antigo[/s]" in txt
    assert "[u]sublinhado[/u]" in txt
    assert "Negrito" in txt and "**" not in txt
    assert "italico" in txt
    assert "link" in txt and "https://example.com" not in txt
    assert "- Item um" in txt
    assert "1. Primeiro" in txt
    assert r"$\frac{a_1}{b_2}$" in txt
    assert "$$\nx^2 + y^2 = r_0^2\n$$" in txt

    # .txt em cp1252 com acentos
    cp_path = tmp_path / "cp1252.txt"
    cp_path.write_bytes("Atenção: coração e café — ótimo!\r\nSegunda linha.".encode("cp1252"))
    cp_res = import_text(cp_path)
    assert cp_res["source_type"] == "text"
    cp_txt = cp_res["segments"][0]["text"]
    assert "Atenção: coração e café — ótimo!\nSegunda linha." == cp_txt
    assert unicodedata.is_normalized("NFC", cp_txt)

    # .txt em UTF-8 NFD normalizado para NFC
    nfd_text = unicodedata.normalize("NFD", "Educação física")
    nfd_path = tmp_path / "nfd.txt"
    nfd_path.write_text(nfd_text, encoding="utf-8")
    nfd_res = import_text(nfd_path)
    assert nfd_res["segments"][0]["text"] == "Educação física"
    assert unicodedata.is_normalized("NFC", nfd_res["segments"][0]["text"])

    # Dispatch unificado rejeita extensao desconhecida
    bad_file = tmp_path / "arquivo.xyz"
    bad_file.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="nao suportada"):
        import_document_file(bad_file)


# ---------------------------------------------------------------------------
# PDF digital, owner password, user password e escaneado (A4-13)
# ---------------------------------------------------------------------------


def test_import_pdf_text_strips_headers_reflows_and_supports_page_range(tmp_path: Path) -> None:
    pages = [
        [
            "Apostila de Fisica - Cap 1",
            "Esta frase fala sobre desenvolvi-",
            "mento de sistemas fisicos",
            "com muita clareza.",
            "1",
        ],
        [
            "Apostila de Fisica - Cap 2",
            "Segundo capitulo explica a",
            "energia cinetica total.",
            "2",
        ],
        [
            "Apostila de Fisica - Cap 3",
            "Terceiro capitulo traz resumo",
            "final para estudo.",
            "3",
        ],
        [
            "Apostila de Fisica - Cap 4",
            "Quarto capitulo conclusivo.",
            "4",
        ],
    ]
    pdf_path = _make_digital_pdf(tmp_path / "apostila.pdf", pages)
    res = import_pdf_text(pdf_path)
    assert res["source_type"] == "pdf"
    assert res["page_count"] == 4
    assert res["warning_codes"] == []

    txt = res["segments"][0]["text"]
    assert "Apostila de Fisica" not in txt
    assert "desenvolvimento de sistemas fisicos com muita clareza." in txt
    assert "energia cinetica total." in txt
    assert "Quarto capitulo conclusivo." in txt

    # Respeita page_range
    ranged = import_pdf_text(pdf_path, page_range=(2, 2))
    ranged_txt = ranged["segments"][0]["text"]
    assert "energia cinetica" in ranged_txt
    assert "desenvolvimento" not in ranged_txt
    assert "Quarto capitulo" not in ranged_txt


def test_import_pdf_owner_password_user_password_and_scanned(tmp_path: Path) -> None:
    owner_pdf = _make_digital_pdf(
        tmp_path / "owner_locked.pdf",
        [["Conteudo protegido apenas por owner password."]],
        owner_password="secret_owner",
        user_password="",
    )
    owner_res = import_pdf_text(owner_pdf)
    assert "owner password" in owner_res["segments"][0]["text"]

    user_pdf = _make_digital_pdf(
        tmp_path / "user_locked.pdf",
        [["Segredo."]],
        owner_password="secret_owner",
        user_password="user_pass",
    )
    with pytest.raises(ValueError, match="senha"):
        import_pdf_text(user_pdf)

    scanned_pdf = _make_scanned_image_pdf(tmp_path / "scanned.pdf")
    scanned_res = import_pdf_text(scanned_pdf)
    assert scanned_res["segments"] == []
    assert "pdf_scanned_no_text" in scanned_res["warning_codes"]
    assert scanned_res["warnings"]


# ---------------------------------------------------------------------------
# Bridge, figuras sem colisao, dialogo e Drag-and-Drop
# ---------------------------------------------------------------------------


def test_bridge_import_document_figures_no_collision_dialog_and_dnd(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    # Registra fig1 pre-existente para validar renumeracao para fig2 sem colisao
    existing_png = _make_png_bytes((20, 20), (200, 30, 30))
    pre_res = bridge.attach_figure_base64(
        "existing.png",
        base64.b64encode(existing_png).decode("ascii"),
    )
    assert pre_res["ok"] is True
    assert pre_res["figure"]["id"] == "fig1"

    docx_png = _make_png_bytes((50, 30), (30, 180, 90))
    rels_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_RELS_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/img1.png"/>'
        "</Relationships>"
    )
    body_xml = """
    <w:p><w:r><w:t>Antes da figura</w:t></w:r></w:p>
    <w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>
    """
    docx_path = _build_docx(
        tmp_path / "com_figura.docx",
        body_xml,
        rels_xml=rels_xml,
        media={"word/media/img1.png": docx_png},
    )

    imp_res = bridge.import_document(str(docx_path))
    assert imp_res["ok"] is True
    assert imp_res["source_type"] == "docx"
    assert imp_res["filename"] == "com_figura.docx"
    assert len(imp_res["imported_figures"]) == 1
    assert imp_res["imported_figures"][0]["id"] == "fig2"
    assert {f["id"] for f in imp_res["figures"]} == {"fig1", "fig2"}

    joined_text = "".join(s["text"] for s in imp_res["segments"])
    assert "[img:fig2|largura=75%]" in joined_text
    assert "docx_fig1" not in joined_text

    # Dialogo nativo: cancelado e selecionado
    class _CancelWin:
        def create_file_dialog(self, *args, **kwargs):
            return None

    bridge._set_window(_CancelWin())
    cancel_res = bridge.import_document_dialog()
    assert cancel_res["ok"] is False
    assert cancel_res["cancelled"] is True

    md_path = tmp_path / "dialogo.md"
    md_path.write_text("==Ok==", encoding="utf-8")

    class _PickWin:
        def create_file_dialog(self, *args, **kwargs):
            return [str(md_path)]

    bridge._set_window(_PickWin())
    dlg_res = bridge.import_document_dialog()
    assert dlg_res["ok"] is True
    assert dlg_res["segments"][0]["text"] == "[hl]Ok[/hl]"

    # receive_dropped_files e validate_dropped_paths com kind="document"
    drop_md = bridge.receive_dropped_files(
        [
            {
                "name": "arrastado.md",
                "data_b64": base64.b64encode(b"# Ola").decode("ascii"),
            }
        ],
        kind="document",
    )
    assert drop_md["ok"] is True
    assert drop_md["kind"] == "document"
    assert Path(drop_md["path"]).is_file()

    drop_docx = bridge.receive_dropped_files(
        [
            {
                "name": "arrastado.docx",
                "data_b64": base64.b64encode(docx_path.read_bytes()).decode("ascii"),
            }
        ],
        kind="document",
    )
    assert drop_docx["ok"] is True
    # Segundo document drop limpa lote anterior
    assert not Path(drop_md["path"]).exists()

    val_txt = bridge.validate_dropped_paths([str(md_path)], kind="document")
    assert val_txt["ok"] is True
    assert val_txt["path"] == str(md_path.resolve())


# ---------------------------------------------------------------------------
# Contratos de UI, Smart Paste seguro e paridade dos 5 locales
# ---------------------------------------------------------------------------


def test_ui_smart_paste_button_security_and_locales_parity() -> None:
    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-import-doc"' in html
    assert 'data-i18n="write.importDoc"' in html

    editor_js = (ROOT_DIR / "ui" / "js" / "editor.js").read_text(encoding="utf-8")
    assert "DOMParser" in editor_js
    assert 'parseFromString(String(html), "text/html")' in editor_js
    assert "plainPasteUntil" in editor_js
    assert "replaceSegments" in editor_js

    dnd_js = (ROOT_DIR / "ui" / "js" / "dnd.js").read_text(encoding="utf-8")
    assert "DND_DOCUMENT_EXTS" in dnd_js
    assert "importDocumentFromPath" in dnd_js
    assert "importDocumentFromBase64" in dnd_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "btn-import-doc" in app_js
    assert "import_document_dialog" in app_js
    assert "import_document(" in app_js

    forbidden = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
    )
    for rel in ("ui/js/editor.js", "ui/js/dnd.js", "ui/js/app.js"):
        src = (ROOT_DIR / rel).read_text(encoding="utf-8")
        for pat in forbidden:
            assert pat not in src, f"Padrao proibido {pat!r} encontrado em {rel}"

    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(langs)

    base = dicts["pt-BR"]
    base_keys = set(base.keys())
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    required_keys = (
        "write.importDoc",
        "write.importDocTitle",
        "importDoc.replaceTitle",
        "importDoc.replaceMessage",
        "importDoc.replaceConfirm",
        "importDoc.success",
        "importDoc.successWithFigures",
        "importDoc.pdfScannedWarning",
        "importDoc.emptyWarning",
        "importDoc.error",
    )
    for lang in langs:
        assert set(dicts[lang].keys()) == base_keys
        for key in required_keys:
            val = dicts[lang].get(key)
            assert isinstance(val, str) and val.strip() != ""
            assert set(placeholder_re.findall(val)) == set(
                placeholder_re.findall(base[key])
            )
