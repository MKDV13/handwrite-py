"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable

from handwrite.bridge import (
    Any,
    Image,
    PDF_REGIONS_PREVIEW_MAX_WIDTH_PX,
    Path,
    _WINDOWS_RESERVED_NAMES,
    _err,
    _extract_single_path,
    _normalize_ausentes,
    _normalize_seed,
    _ok,
    _sanitize_dropped_filename,
    _validate_finite_float,
    atomic_write_json,
    base64,
    io,
    is_unc_path,
    json,
    math,
    os,
    re,
    reject_unc_path,
    shutil,
    tempfile,
    time,
    uuid,
    warnings,
    webbrowser,
)
from handwrite.errors import OperationCancelledError, get_default_filename, make_error

import handwrite.bridge as _bridge

_AUTOFILL_JSON_MAX_BYTES = 5 * 1024 * 1024
_MARKDOWN_FENCE_FULL_RE = re.compile(
    r"^```(?:[A-Za-z0-9_-]+)?\s*(.*?)\s*```$",
    re.DOTALL,
)
_MARKDOWN_FENCE_EXTRACT_RE = re.compile(
    r"```(?:[A-Za-z0-9_-]+)?\s*(\{.*?\})\s*```",
    re.DOTALL,
)


def _abrir_pasta_no_sistema(path: str | Path) -> None:
    """Abre uma pasta local no explorador do sistema operacional."""
    safe_path = reject_unc_path(path, "Caminho da pasta")
    alvo = Path(safe_path).resolve()
    if not alvo.is_dir():
        raise FileNotFoundError(f"Pasta nao encontrada: {alvo}")
    if hasattr(os, "startfile"):
        os.startfile(str(alvo))
    else:
        webbrowser.open(alvo.as_uri())


def _safe_ai_dir_stem(doc_path: Path) -> str:
    """Sanitiza o nome-base do documento para compor pasta temporaria segura."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", doc_path.stem).strip("._-")[:40]
    if not stem:
        stem = "documento"
    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"doc_{stem}"
    return stem


def _build_autofill_prompt_text(
    doc_name: str,
    regions: list[dict[str, Any]],
    image_names: list[str],
) -> str:
    """Monta prompt pronto para copiar em IA com mapa Set-of-Mark das regioes."""
    img_list = ", ".join(image_names) if image_names else "(nenhuma imagem)"
    id_lines = [
        f"- {reg['id']} (pagina {int(reg.get('page', 0)) + 1})"
        for reg in regions
    ]
    skeleton = json.dumps(
        {str(reg["id"]): "" for reg in regions},
        ensure_ascii=False,
        indent=2,
    )
    return "\n".join(
        [
            f"Observe as imagens anotadas do documento \"{doc_name}\" ({img_list}).",
            "Cada caixa de resposta desenhada nas imagens possui um identificador visivel (ex.: Q1, Q2...).",
            "",
            "Instrucoes:",
            "1. Preencha cada identificador com a resposta correspondente a pergunta/campo marcado.",
            "2. Respeite o tamanho visual de cada caixa: seja conciso em celulas pequenas de tabela e mais desenvolvido apenas em blocos pautados maiores.",
            "3. Use LaTeX ($...$ ou $$...$$) apenas quando houver formulas matematicas.",
            "4. Devolva EXCLUSIVAMENTE um objeto JSON valido mapeando cada ID para o texto da resposta, sem explicacoes ou texto fora do JSON.",
            "",
            "IDs presentes:",
            *id_lines,
            "",
            "Formato esperado:",
            skeleton,
        ]
    )


def _parse_answers_json_raw(answers_raw: str | dict[str, Any]) -> dict[str, str]:
    """Faz parse de respostas JSON (puro, em cerca Markdown ou dict)."""
    if isinstance(answers_raw, dict):
        data: Any = answers_raw
    elif isinstance(answers_raw, str):
        text = answers_raw.lstrip("\ufeff").strip()
        if not text:
            raise ValueError("JSON de respostas vazio.")
        full_match = _MARKDOWN_FENCE_FULL_RE.match(text)
        candidate = full_match.group(1).strip() if full_match else text
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError as exc:
            extracted_match = _MARKDOWN_FENCE_EXTRACT_RE.search(text)
            if extracted_match is not None:
                try:
                    data = json.loads(extracted_match.group(1).strip())
                except json.JSONDecodeError as exc2:
                    raise ValueError(f"JSON de respostas invalido: {exc2}") from exc2
            else:
                raise ValueError(f"JSON de respostas invalido: {exc}") from exc
    else:
        raise ValueError("O conteudo de respostas deve ser um texto JSON ou objeto.")

    if not isinstance(data, dict):
        raise ValueError("O JSON de respostas deve ser um objeto {id: texto}.")

    raw_map = data["answers"] if isinstance(data.get("answers"), dict) else data
    return {
        str(k): (
            ""
            if v is None
            else str(v).replace("\r\n", "\n").replace("\r", "\n")
        )
        for k, v in raw_map.items()
    }


class BridgePdfRegionsMixin:
    def _reset_pdf_region_session(self, *, clear_temp_batches: bool = True) -> None:
        with self._pdf_doc_mutation_lock:
            with self._state_lock:
                self._pdf_region_doc_path = None
                self._pdf_region_doc_meta = None
                self._pdf_region_doc_allow_auto_embed = False
            if clear_temp_batches:
                self.clear_dropped_temp_files("pdf_list")

    def _resolve_pdf_regions_doc_path(self, explicit_path: str | None = None) -> Path:
        if explicit_path is not None and str(explicit_path).strip():
            safe_path = reject_unc_path(explicit_path, "Caminho do documento")
            cand = Path(safe_path)
            if not cand.is_file():
                raise FileNotFoundError(f"Arquivo da lista nao encontrado: {cand}")
            return cand.resolve()
        with self._pdf_doc_mutation_lock:
            with self._state_lock:
                current_path = self._pdf_region_doc_path
            if current_path is not None and current_path.is_file():
                return current_path
        raise FileNotFoundError("Nenhum PDF ou imagem de lista carregado.")

    def _build_pdf_document_state_for_save(self, raw_doc: Any) -> dict[str, Any] | None:
        with self._pdf_doc_mutation_lock:
            with self._state_lock:
                session_doc_path = self._pdf_region_doc_path
                session_doc_meta = (
                    dict(self._pdf_region_doc_meta)
                    if isinstance(self._pdf_region_doc_meta, dict)
                    else None
                )
                session_allow_auto_embed = self._pdf_region_doc_allow_auto_embed

            doc_path: Path | None = None
            base_meta: dict[str, Any] = {}
            if isinstance(raw_doc, dict):
                base_meta = dict(raw_doc)
                if raw_doc.get("path") and str(raw_doc["path"]).strip():
                    safe_raw_path = reject_unc_path(
                        raw_doc["path"], "Caminho em pdf_document"
                    )
                    cand = Path(safe_raw_path)
                    if cand.is_file():
                        doc_path = cand.resolve()
            elif isinstance(raw_doc, str) and raw_doc.strip():
                safe_raw_path = reject_unc_path(raw_doc, "Caminho em pdf_document")
                cand = Path(safe_raw_path)
                if cand.is_file():
                    doc_path = cand.resolve()

            if doc_path is None and session_doc_path is not None:
                if session_doc_path.is_file():
                    doc_path = session_doc_path

            if doc_path is None and not base_meta:
                return None

            if doc_path is not None:
                can_auto_embed = (
                    session_doc_path is not None
                    and doc_path == session_doc_path
                    and session_allow_auto_embed
                )
                info = session_doc_meta
                if not info or info.get("path") != str(doc_path):
                    inspected = _bridge.inspecionar_documento_paginas(doc_path)
                    info = {
                        "name": inspected["name"],
                        "path": str(doc_path),
                        "is_pdf": bool(inspected["is_pdf"]),
                        "page_count": int(inspected["page_count"]),
                    }
                payload: dict[str, Any] = {
                    "name": str(base_meta.get("name") or info["name"]),
                    "path": str(doc_path),
                    "is_pdf": bool(info["is_pdf"]),
                    "page_count": int(info["page_count"]),
                }
                if base_meta.get("data_b64"):
                    payload["data_b64"] = str(base_meta["data_b64"])
                elif (
                    can_auto_embed
                    and doc_path.stat().st_size <= _bridge.PDF_DOCUMENT_EMBED_MAX_BYTES
                ):
                    payload["data_b64"] = base64.b64encode(doc_path.read_bytes()).decode(
                        "ascii"
                    )
                return payload

            return base_meta

    def _hydrate_pdf_document_from_project(
        self, state: dict[str, Any]
    ) -> dict[str, Any] | None:
        with self._pdf_doc_mutation_lock:
            doc_meta = state.get("pdf_document")
            if not isinstance(doc_meta, dict):
                self._reset_pdf_region_session(clear_temp_batches=True)
                return None

            raw_path = doc_meta.get("path")
            resolved_path: Path | None = None
            allow_auto_embed = False

            # Prioriza sempre data_b64 embutido sobre qualquer path externo vindo do .hwpy
            # (tambem atua como fallback automatico caso raw_path nao exista).
            if doc_meta.get("data_b64"):
                self._reset_pdf_region_session(clear_temp_batches=False)
                safe_name = _sanitize_dropped_filename(doc_meta.get("name") or "lista.pdf")
                staged = self.receive_dropped_files(
                    [{"name": safe_name, "data_b64": str(doc_meta["data_b64"])}],
                    kind="pdf_list",
                    replace_existing=True,
                )
                if staged.get("ok") and staged.get("path"):
                    resolved_path = Path(staged["path"]).resolve()
                    allow_auto_embed = True
                else:
                    self._reset_pdf_region_session(clear_temp_batches=True)
            else:
                self._reset_pdf_region_session(clear_temp_batches=True)
                if raw_path and str(raw_path).strip():
                    raw_path_str = str(raw_path).strip()
                    if not is_unc_path(raw_path_str):
                        cand = Path(raw_path_str)
                        if cand.is_file():
                            resolved_path = cand.resolve()
                            allow_auto_embed = False

            if resolved_path is None:
                self._reset_pdf_region_session(clear_temp_batches=True)
                return {
                    "missing": True,
                    "document": {
                        "name": str(doc_meta.get("name") or "documento.pdf"),
                        "path": None
                        if (raw_path and is_unc_path(str(raw_path)))
                        else raw_path,
                        "is_pdf": bool(doc_meta.get("is_pdf", True)),
                        "page_count": doc_meta.get("page_count"),
                    },
                    "page_image": None,
                    "image_width": 0,
                    "image_height": 0,
                }

            try:
                loaded = self._load_pdf_regions_document_internal(
                    resolved_path, allow_auto_embed=allow_auto_embed
                )
                if not loaded.get("ok"):
                    self._reset_pdf_region_session(clear_temp_batches=True)
                    return {
                        "missing": True,
                        "document": {
                            "name": str(doc_meta.get("name") or resolved_path.name),
                            "path": str(resolved_path),
                            "is_pdf": bool(doc_meta.get("is_pdf", True)),
                            "page_count": doc_meta.get("page_count"),
                        },
                        "page_image": None,
                        "image_width": 0,
                        "image_height": 0,
                    }
                return {
                    "missing": False,
                    "document": loaded["document"],
                    "page_index": 0,
                    "page_image": loaded["page_image"],
                    "image_width": loaded["image_width"],
                    "image_height": loaded["image_height"],
                }
            except Exception:
                self._reset_pdf_region_session(clear_temp_batches=True)
                return {
                    "missing": True,
                    "document": {
                        "name": str(doc_meta.get("name") or resolved_path.name),
                        "path": str(resolved_path),
                        "is_pdf": bool(doc_meta.get("is_pdf", True)),
                        "page_count": doc_meta.get("page_count"),
                    },
                    "page_image": None,
                    "image_width": 0,
                    "image_height": 0,
                }

    def _load_pdf_regions_document_internal(
        self, doc_path: Path, *, allow_auto_embed: bool = True
    ) -> dict[str, Any]:
        with self._pdf_doc_mutation_lock:
            info = _bridge.inspecionar_documento_paginas(doc_path)
            img, _, _ = _bridge.rasterizar_pagina_documento(
                doc_path,
                page_index=0,
                dpi=_bridge.DOCUMENT_DEFAULT_PREVIEW_DPI,
            )
            try:
                data_url, out_w, out_h = self._encode_preview_image(img)
            finally:
                img.close()

            doc_meta = {
                "name": str(info["name"]),
                "path": str(doc_path),
                "is_pdf": bool(info["is_pdf"]),
                "page_count": int(info["page_count"]),
                "has_mixed_sizes": bool(info.get("has_mixed_sizes", False)),
                "pages": list(info["pages"]),
            }
            with self._state_lock:
                self._pdf_region_doc_path = doc_path
                self._pdf_region_doc_meta = doc_meta
                self._pdf_region_doc_allow_auto_embed = allow_auto_embed

            return _ok(
                {
                    "document": doc_meta,
                    "page_index": 0,
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                }
            )

    def pick_pdf_regions_document(self) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar PDF multipagina ou imagem de lista."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=(
                    "Lista em PDF ou Imagem (*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                    "Documentos PDF (*.pdf)",
                    "Imagens (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                ),
                directory=self._get_dialog_dir("last_pdf_dir", self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path:
                self._remember_dialog_dir("last_pdf_dir", path)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def load_pdf_regions_document(self, path: str | None = None) -> dict[str, Any]:
        """Carrega PDF/imagem para preenchimento por regioes e retorna previa da pagina 0."""
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    pick = self.pick_pdf_regions_document()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"document": None, "page_image": None},
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "document": None,
                            "page_image": None,
                        }
                    origem_str = str(pick["path"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "document": None,
                        "page_image": None,
                    }

            origem_str = reject_unc_path(origem_str, "Caminho do documento")
            doc_path = Path(origem_str).resolve()
            with self._state_lock:
                drop_tmp = self._drop_temp_dir.resolve() if self._drop_temp_dir else None
            if drop_tmp is None or (doc_path != drop_tmp and drop_tmp not in doc_path.parents):
                self._remember_dialog_dir("last_pdf_dir", doc_path)
            with self._pdf_doc_mutation_lock:
                return self._load_pdf_regions_document_internal(
                    doc_path, allow_auto_embed=True
                )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None}, context="pdf")

    def load_pdf_regions_document_base64(
        self,
        filename: str,
        content_b64: str,
    ) -> dict[str, Any]:
        """Recebe PDF/imagem em base64 (drag-and-drop), valida em temp e substitui lote anterior."""
        new_batch_dir: Path | None = None
        try:
            with self._pdf_doc_mutation_lock:
                staged = self.receive_dropped_files(
                    [{"name": filename, "data_b64": content_b64}],
                    kind="pdf_list",
                    replace_existing=False,
                )
                if not staged.get("ok") or not staged.get("path"):
                    return _err(
                        staged.get("error") or "Falha ao salvar documento temporario.",
                        {"document": None, "page_image": None},
                    )
                new_path = Path(str(staged["path"])).resolve()
                with self._state_lock:
                    for cand_dir in self._drop_batches_by_kind.get("pdf_list", []):
                        cand_resolved = cand_dir.resolve()
                        if cand_resolved in new_path.parents:
                            new_batch_dir = cand_dir
                            break
                if new_batch_dir is None:
                    new_batch_dir = new_path.parent

                loaded = self.load_pdf_regions_document(str(new_path))
                if not loaded.get("ok"):
                    with self._state_lock:
                        tracked = self._drop_batches_by_kind.get("pdf_list", [])
                        self._drop_batches_by_kind["pdf_list"] = [
                            d for d in tracked if d != new_batch_dir
                        ]
                    shutil.rmtree(new_batch_dir, ignore_errors=True)
                    return loaded

                prev_dirs: list[Path] = []
                with self._state_lock:
                    tracked = self._drop_batches_by_kind.get("pdf_list", [])
                    prev_dirs = [d for d in tracked if d != new_batch_dir]
                    kept_dirs = [
                        d for d in prev_dirs if self._is_temp_path_protected(d)
                    ]
                    removable_dirs = [
                        d for d in prev_dirs if not self._is_temp_path_protected(d)
                    ]
                    self._drop_batches_by_kind["pdf_list"] = [
                        *kept_dirs,
                        new_batch_dir,
                    ]
                for prev_dir in removable_dirs:
                    shutil.rmtree(prev_dir, ignore_errors=True)
                return loaded
        except Exception as exc:
            if new_batch_dir is not None:
                with self._state_lock:
                    tracked = self._drop_batches_by_kind.get("pdf_list", [])
                    self._drop_batches_by_kind["pdf_list"] = [
                        d
                        for d in tracked
                        if d != new_batch_dir or self._is_temp_path_protected(d)
                    ]
                if not self._is_temp_path_protected(new_batch_dir):
                    shutil.rmtree(new_batch_dir, ignore_errors=True)
            return _err(exc, {"document": None, "page_image": None})

    def _register_pdf_list_batch(self, batch_dir: Path, *, replace_previous: bool) -> None:
        removable_dirs: list[Path] = []
        with self._state_lock:
            tracked = self._drop_batches_by_kind.get("pdf_list", [])
            if replace_previous:
                prev_dirs = [d for d in tracked if d != batch_dir]
                kept_dirs = [
                    d for d in prev_dirs if self._is_temp_path_protected(d)
                ]
                removable_dirs = [
                    d for d in prev_dirs if not self._is_temp_path_protected(d)
                ]
                self._drop_batches_by_kind["pdf_list"] = [*kept_dirs, batch_dir]
            elif batch_dir not in tracked:
                tracked.append(batch_dir)
                self._drop_batches_by_kind["pdf_list"] = tracked
        for prev_dir in removable_dirs:
            shutil.rmtree(prev_dir, ignore_errors=True)

    def _discard_pdf_list_batch(self, batch_dir: Path) -> None:
        with self._state_lock:
            tracked = self._drop_batches_by_kind.get("pdf_list", [])
            self._drop_batches_by_kind["pdf_list"] = [
                d
                for d in tracked
                if d != batch_dir or self._is_temp_path_protected(d)
            ]
        if not self._is_temp_path_protected(batch_dir):
            shutil.rmtree(batch_dir, ignore_errors=True)

    def _new_pdf_list_batch_dir(self) -> Path:
        root_tmp = self._ensure_drop_temp_dir()
        import uuid as _uuid

        batch_dir = root_tmp / f"pdf_list_{_uuid.uuid4().hex[:12]}"
        batch_dir.mkdir(parents=True, exist_ok=True)
        with self._state_lock:
            self._drop_batches_by_kind.setdefault("pdf_list", []).append(batch_dir)
        return batch_dir

    def _stage_and_load_assembled_pdf(
        self,
        builder_fn: Any,
        *,
        out_filename: str = "documento_montado.pdf",
        page_index: int = 0,
        extra_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._pdf_doc_mutation_lock:
            batch_dir = self._new_pdf_list_batch_dir()
            out_pdf = batch_dir / out_filename
            try:
                builder_fn(out_pdf)
                info = _bridge.inspecionar_documento_paginas(out_pdf)
                target_idx = max(0, min(int(page_index), int(info["page_count"]) - 1))
                img, _, _ = _bridge.rasterizar_pagina_documento(
                    out_pdf,
                    page_index=target_idx,
                    dpi=_bridge.DOCUMENT_DEFAULT_PREVIEW_DPI,
                )
                try:
                    data_url, out_w, out_h = self._encode_preview_image(
                        img, max_width=PDF_REGIONS_PREVIEW_MAX_WIDTH_PX
                    )
                finally:
                    img.close()

                doc_meta = {
                    "name": str(info["name"]),
                    "path": str(out_pdf.resolve()),
                    "is_pdf": bool(info["is_pdf"]),
                    "page_count": int(info["page_count"]),
                    "has_mixed_sizes": bool(info.get("has_mixed_sizes", False)),
                    "pages": list(info["pages"]),
                }
                with self._state_lock:
                    self._pdf_region_doc_path = out_pdf.resolve()
                    self._pdf_region_doc_meta = doc_meta
                    self._pdf_region_doc_allow_auto_embed = True

                self._register_pdf_list_batch(batch_dir, replace_previous=True)
                payload: dict[str, Any] = {
                    "document": doc_meta,
                    "page_index": target_idx,
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                }
                if extra_fields:
                    payload.update(extra_fields)
                return _ok(payload)
            except Exception as exc:
                self._discard_pdf_list_batch(batch_dir)
                return _err(exc, {"document": None, "page_image": None}, context="pdf")

    def pick_pdf_regions_documents(self) -> dict[str, Any]:
        """Abre dialogo nativo multi-selecao para PDFs e imagens (artbook/quadrinhos)."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=True,
                file_types=(
                    "PDFs ou Imagens (*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                    "Documentos PDF (*.pdf)",
                    "Imagens (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",
                ),
                directory=self._get_dialog_dir("last_pdf_dir", self._base_dir),
            )
            if escolhido is None:
                paths: list[str] = []
            elif isinstance(escolhido, (list, tuple)):
                paths = [str(p) for p in escolhido if p]
            else:
                text = str(escolhido).strip()
                paths = [text] if text else []
            if paths:
                self._remember_dialog_dir("last_pdf_dir", paths[0])
            return _ok({"files": paths, "cancelled": len(paths) == 0})
        except Exception as exc:
            return _err(exc, {"files": []})

    def load_pdf_regions_documents(
        self, paths: list[str] | str | None = None
    ) -> dict[str, Any]:
        """Carrega 1 ou multiplos PDFs/imagens montando um PDF unico."""
        try:
            if paths is None:
                if self._get_active_window() is not None:
                    pick = self.pick_pdf_regions_documents()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"document": None, "page_image": None},
                        )
                    if pick.get("cancelled") or not pick.get("files"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "document": None,
                            "page_image": None,
                        }
                    raw_list = list(pick["files"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "document": None,
                        "page_image": None,
                    }
            elif isinstance(paths, str):
                raw_list = [paths]
            else:
                raw_list = list(paths)

            if not raw_list:
                return _err(
                    "Nenhum arquivo informado.",
                    {"document": None, "page_image": None},
                )
            if len(raw_list) == 1:
                return self.load_pdf_regions_document(str(raw_list[0]))

            safe_paths = [
                Path(reject_unc_path(p, "Caminho do documento")).resolve()
                for p in raw_list
            ]
            with self._pdf_doc_mutation_lock:
                return self._stage_and_load_assembled_pdf(
                    lambda out_pdf: _bridge.montar_pdf_de_arquivos(safe_paths, out_pdf),
                    out_filename="documento_montado.pdf",
                    page_index=0,
                )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None}, context="pdf")

    def load_pdf_regions_documents_base64(
        self,
        files: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Recebe 1 ou multiplos PDFs/imagens em base64 e monta PDF unico."""
        try:
            items = list(files or [])
            if not items:
                return _err(
                    "Nenhum arquivo enviado.",
                    {"document": None, "page_image": None},
                )
            if len(items) == 1:
                return self.load_pdf_regions_document_base64(
                    str(items[0].get("name") or "lista.pdf"),
                    str(items[0].get("data_b64") or ""),
                )
            with self._pdf_doc_mutation_lock:
                staged = self.receive_dropped_files(
                    items,
                    kind="pdf_list",
                    replace_existing=False,
                )
                if not staged.get("ok") or not staged.get("files"):
                    return _err(
                        staged.get("error") or "Falha ao salvar arquivos temporarios.",
                        {"document": None, "page_image": None},
                    )
                staged_paths = [Path(str(p)).resolve() for p in staged["files"]]
                return self._stage_and_load_assembled_pdf(
                    lambda out_pdf: _bridge.montar_pdf_de_arquivos(staged_paths, out_pdf),
                    out_filename="documento_montado.pdf",
                    page_index=0,
                )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def append_pdf_regions_documents(
        self, paths: list[str] | str | None = None
    ) -> dict[str, Any]:
        """Anexa novos PDFs/imagens ao final do documento atual preservando paginas."""
        try:
            with self._pdf_doc_mutation_lock:
                with self._state_lock:
                    cur_doc_check = self._pdf_region_doc_path
            if cur_doc_check is None or not cur_doc_check.is_file():
                return self.load_pdf_regions_documents(paths=paths)

            if paths is None:
                if self._get_active_window() is not None:
                    pick = self.pick_pdf_regions_documents()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"document": None, "page_image": None},
                        )
                    if pick.get("cancelled") or not pick.get("files"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "document": None,
                            "page_image": None,
                        }
                    raw_list = list(pick["files"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "document": None,
                        "page_image": None,
                    }
            elif isinstance(paths, str):
                raw_list = [paths]
            else:
                raw_list = list(paths)

            if not raw_list:
                return _err(
                    "Nenhum arquivo informado para anexar.",
                    {"document": None, "page_image": None},
                )
            safe_paths = [
                Path(reject_unc_path(p, "Caminho do documento")).resolve()
                for p in raw_list
            ]
            with self._pdf_doc_mutation_lock:
                with self._state_lock:
                    cur_doc = self._pdf_region_doc_path
                    cur_meta = (
                        dict(self._pdf_region_doc_meta)
                        if isinstance(self._pdf_region_doc_meta, dict)
                        else None
                    )
                if cur_doc is None or not cur_doc.is_file():
                    return self.load_pdf_regions_documents(paths=[str(p) for p in safe_paths])
                old_count = int(
                    cur_meta["page_count"]
                    if cur_meta and cur_meta.get("page_count")
                    else _bridge.inspecionar_documento_paginas(cur_doc)["page_count"]
                )
                display_name = str(cur_meta.get("name") if cur_meta else cur_doc.name)
                res = self._stage_and_load_assembled_pdf(
                    lambda out_pdf: _bridge.anexar_arquivos_ao_pdf(cur_doc, safe_paths, out_pdf),
                    out_filename="documento_montado.pdf",
                    page_index=old_count,
                    extra_fields={"added_start_page": old_count},
                )
                if res.get("ok") and res.get("document"):
                    res["document"]["name"] = display_name
                    with self._state_lock:
                        if isinstance(self._pdf_region_doc_meta, dict):
                            self._pdf_region_doc_meta["name"] = display_name
                return res
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def append_pdf_regions_documents_base64(
        self,
        files: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Anexa novos PDFs/imagens enviados em base64 ao final do documento atual."""
        try:
            with self._pdf_doc_mutation_lock:
                with self._state_lock:
                    cur_doc = self._pdf_region_doc_path
                if cur_doc is None or not cur_doc.is_file():
                    return self.load_pdf_regions_documents_base64(files)
                items = list(files or [])
                if not items:
                    return _err(
                        "Nenhum arquivo enviado para anexar.",
                        {"document": None, "page_image": None},
                    )
                staged = self.receive_dropped_files(
                    items,
                    kind="pdf_list",
                    replace_existing=False,
                )
                if not staged.get("ok") or not staged.get("files"):
                    return _err(
                        staged.get("error") or "Falha ao salvar arquivos temporarios.",
                        {"document": None, "page_image": None},
                    )
                return self.append_pdf_regions_documents(
                    [str(p) for p in staged["files"]]
                )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def move_pdf_regions_page(
        self,
        from_index: int,
        to_index: int,
    ) -> dict[str, Any]:
        """Move uma pagina do documento atual para outra posicao."""
        try:
            with self._pdf_doc_mutation_lock:
                cur_doc = self._resolve_pdf_regions_doc_path(None)
                with self._state_lock:
                    cur_meta = (
                        dict(self._pdf_region_doc_meta)
                        if isinstance(self._pdf_region_doc_meta, dict)
                        else None
                    )
                display_name = str(cur_meta.get("name") if cur_meta else cur_doc.name)
                res = self._stage_and_load_assembled_pdf(
                    lambda out_pdf: _bridge.reordenar_pagina_pdf(
                        cur_doc, int(from_index), int(to_index), out_pdf
                    ),
                    out_filename="documento_montado.pdf",
                    page_index=int(to_index),
                )
                if res.get("ok") and res.get("document"):
                    res["document"]["name"] = display_name
                    with self._state_lock:
                        if isinstance(self._pdf_region_doc_meta, dict):
                            self._pdf_region_doc_meta["name"] = display_name
                return res
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def delete_pdf_regions_page(self, page_index: int) -> dict[str, Any]:
        """Remove uma pagina do documento atual (quando ha 2+ paginas)."""
        try:
            with self._pdf_doc_mutation_lock:
                cur_doc = self._resolve_pdf_regions_doc_path(None)
                with self._state_lock:
                    cur_meta = (
                        dict(self._pdf_region_doc_meta)
                        if isinstance(self._pdf_region_doc_meta, dict)
                        else None
                    )
                display_name = str(cur_meta.get("name") if cur_meta else cur_doc.name)
                res = self._stage_and_load_assembled_pdf(
                    lambda out_pdf: _bridge.remover_pagina_pdf(cur_doc, int(page_index), out_pdf),
                    out_filename="documento_montado.pdf",
                    page_index=int(page_index),
                )
                if res.get("ok") and res.get("document"):
                    res["document"]["name"] = display_name
                    with self._state_lock:
                        if isinstance(self._pdf_region_doc_meta, dict):
                            self._pdf_region_doc_meta["name"] = display_name
                return res
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def get_pdf_regions_page(
        self,
        page_index: int = 0,
        dpi: int = 120,
        path: str | None = None,
        page_size_preset: str = "original",
        page_width_mm: float | None = None,
        page_height_mm: float | None = None,
        page_orientation: str = "portrait",
        page_fit_mode: str = "contain",
        page_adjustments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Retorna imagem base (sem texto manuscrito) de uma pagina especifica."""
        try:
            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(path)
                with self._track_operation(protected_paths=[doc_path]):
                    info = _bridge.inspecionar_documento_paginas(doc_path)
                    p_idx = int(page_index)
                    if p_idx < 0 or p_idx >= int(info["page_count"]):
                        raise IndexError(
                            f"Pagina {p_idx} fora do intervalo (total: {info['page_count']})."
                        )
                    adj_map = _bridge.normalizar_mapa_ajustes_paginas(page_adjustments)
                    raw_adj = adj_map.get(str(p_idx))
                    p_adj = _bridge.normalizar_ajuste_pagina(raw_adj) if raw_adj else None
                    eff_fit_mode = str((p_adj and p_adj["fit_mode"]) or page_fit_mode)

                    p_meta = info["pages"][p_idx]
                    orig_w_mm = round(float(p_meta.get("width_mm", _bridge.pt_to_mm(p_meta["width_pt"]))), 2)
                    orig_h_mm = round(float(p_meta.get("height_mm", _bridge.pt_to_mm(p_meta["height_pt"]))), 2)
                    target_mm = _bridge.resolver_dimensoes_pagina_alvo(
                        page_size_preset=page_size_preset,
                        page_width_mm=page_width_mm,
                        page_height_mm=page_height_mm,
                        page_orientation=page_orientation,
                    )
                    dpi_int = int(dpi)
                    if target_mm is not None:
                        tw_mm, th_mm = target_mm
                        tw_px = _bridge.mm_to_px(tw_mm, dpi_int)
                        th_px = _bridge.mm_to_px(th_mm, dpi_int)
                        with _bridge.abrir_documento_completo(doc_path) as handle:
                            img = handle.rasterizar_ajustado(
                                p_idx,
                                tw_px,
                                th_px,
                                fit_mode=eff_fit_mode,
                                adjustment=p_adj,
                            )
                        eff_w_mm, eff_h_mm = round(tw_mm, 2), round(th_mm, 2)
                    elif p_adj is not None and _bridge.ajuste_ativo(p_adj):
                        with _bridge.abrir_documento_completo(doc_path) as handle:
                            img, vis_w_pt, vis_h_pt = handle.rasterizar(
                                p_idx, dpi_int, adjustment=p_adj
                            )
                        eff_w_mm = round(_bridge.pt_to_mm(vis_w_pt), 2)
                        eff_h_mm = round(_bridge.pt_to_mm(vis_h_pt), 2)
                    else:
                        img, _, _ = _bridge.rasterizar_pagina_documento(
                            doc_path,
                            page_index=p_idx,
                            dpi=dpi_int,
                        )
                        eff_w_mm, eff_h_mm = orig_w_mm, orig_h_mm
                    try:
                        data_url, out_w, out_h = self._encode_preview_image(
                            img, max_width=PDF_REGIONS_PREVIEW_MAX_WIDTH_PX
                        )
                    finally:
                        img.close()
                    return _ok(
                        {
                            "page_index": p_idx,
                            "page_count": int(info["page_count"]),
                            "page_image": data_url,
                            "image_width": out_w,
                            "image_height": out_h,
                            "page_width_mm": eff_w_mm,
                            "page_height_mm": eff_h_mm,
                            "orig_width_mm": orig_w_mm,
                            "orig_height_mm": orig_h_mm,
                            "has_mixed_sizes": bool(info.get("has_mixed_sizes", False)),
                        }
                    )
        except Exception as exc:
            return _err(exc, {"page_image": None}, context="pdf")

    def get_pdf_regions_thumbnails(
        self,
        max_dim: int = 160,
        page_adjustments: dict[str, Any] | None = None,
        path: str | list[int] | None = None,
        page_indices: list[int] | None = None,
    ) -> dict[str, Any]:
        """Gera miniaturas JPEG das paginas selecionadas em uma abertura do documento."""
        try:
            if isinstance(path, list) and page_indices is None:
                page_indices = path
                path = None
            dim = max(64, min(320, int(max_dim)))
            adj_map = _bridge.normalizar_mapa_ajustes_paginas(page_adjustments)
            thumbs: list[dict[str, Any]] = []
            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(path)
                with self._track_operation(protected_paths=[doc_path]):
                    with _bridge.abrir_documento_completo(doc_path) as handle:
                        page_count = int(handle.info["page_count"])
                        pages_meta = handle.info["pages"]
                        if page_indices is None:
                            selected_indices = range(page_count)
                        else:
                            selected: list[int] = []
                            seen: set[int] = set()
                            for index in page_indices:
                                if (
                                    isinstance(index, int)
                                    and not isinstance(index, bool)
                                    and 0 <= index < page_count
                                    and index not in seen
                                ):
                                    selected.append(index)
                                    seen.add(index)
                            selected_indices = selected
                        for p_idx in selected_indices:
                            p_meta = pages_meta[p_idx]
                            raw_adj = adj_map.get(str(p_idx))
                            p_adj = _bridge.normalizar_ajuste_pagina(raw_adj) if raw_adj else None
                            w_pt = max(1.0, float(p_meta["width_pt"]))
                            h_pt = max(1.0, float(p_meta["height_pt"]))
                            scale = min(1.0, float(dim) / max(w_pt, h_pt))
                            # rasterizar_ajustado respeita rotacao e crop visual
                            if p_adj is not None and _bridge.ajuste_ativo(p_adj):
                                rot = int(p_adj["rotation_deg"]) % 360
                                swapped = rot in (90, 270)
                                bw = h_pt if swapped else w_pt
                                bh = w_pt if swapped else h_pt
                                fw = max(1e-4, 1.0 - float(p_adj["crop_left"]) - float(p_adj["crop_right"]))
                                fh = max(1e-4, 1.0 - float(p_adj["crop_top"]) - float(p_adj["crop_bottom"]))
                                vw = max(1.0, bw * fw)
                                vh = max(1.0, bh * fh)
                                t_scale = float(dim) / max(vw, vh)
                                tw = max(1, int(round(vw * t_scale)))
                                th = max(1, int(round(vh * t_scale)))
                                img = handle.rasterizar_ajustado(
                                    p_idx, tw, th, fit_mode="stretch", adjustment=p_adj
                                )
                            else:
                                tw = max(1, int(round(w_pt * scale)))
                                th = max(1, int(round(h_pt * scale)))
                                img = handle.rasterizar_ajustado(
                                    p_idx, tw, th, fit_mode="contain"
                                )
                            try:
                                if img.width > dim or img.height > dim:
                                    img.thumbnail((dim, dim), Image.Resampling.LANCZOS)
                                buf = io.BytesIO()
                                try:
                                    img.convert("RGB").save(
                                        buf, format="JPEG", quality=78, optimize=True
                                    )
                                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                                    data_url = f"data:image/jpeg;base64,{b64}"
                                finally:
                                    buf.close()
                                thumbs.append(
                                    {
                                        "page_index": p_idx,
                                        "data_url": data_url,
                                        "width": int(img.width),
                                        "height": int(img.height),
                                        "adjusted": bool(p_adj is not None and _bridge.ajuste_ativo(p_adj)),
                                        "rotation_deg": int(p_adj["rotation_deg"]) if p_adj else 0,
                                    }
                                )
                            finally:
                                img.close()
            result = {"page_count": page_count, "thumbnails": thumbs}
            if page_indices is not None:
                result["partial"] = True
            return _ok(result)
        except Exception as exc:
            return _err(exc, {"page_count": 0, "thumbnails": []})

    def _parse_pdf_regions_render_payload(
        self, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError(
                "Payload de renderizacao por regioes deve ser um dicionario."
            )

        glifos_dir = self._resolve_profile_dir(
            payload.get("profile") or payload.get("glifos_dir")
        )
        cor_hex = str(
            payload.get("cor_padrao")
            or payload.get("cor")
            or _bridge.DEFAULT_PROJECT_STATE["cor_padrao"]
        ).strip()
        raw_regions = payload.get("regions")
        regioes = _bridge.normalizar_regioes(raw_regions)
        for idx, region in enumerate(regioes):
            raw_region = (
                raw_regions[idx]
                if isinstance(raw_regions, (list, tuple)) and idx < len(raw_regions)
                else None
            )
            raw_instrument = (
                raw_region.get("pen_instrument")
                if isinstance(raw_region, dict)
                else None
            )
            if raw_instrument is not None and str(raw_instrument).strip():
                region["pen_instrument"] = (
                    _bridge.normalizar_pen_instrument_estado(raw_instrument)
                )

        raw_doc = payload.get("pdf_document")
        explicit_path: str | None = None
        if isinstance(raw_doc, dict) and raw_doc.get("path"):
            explicit_path = str(raw_doc["path"])
        elif isinstance(raw_doc, str) and raw_doc.strip():
            explicit_path = raw_doc.strip()
        elif payload.get("document_path"):
            explicit_path = str(payload["document_path"])
        doc_path = self._resolve_pdf_regions_doc_path(explicit_path)

        seed = _normalize_seed(payload.get("seed"), strict=True)
        escala = _validate_finite_float(
            payload.get("escala", _bridge.DEFAULT_PROJECT_STATE["escala"]),
            "escala",
            positive=True,
        )
        espacamento = _validate_finite_float(
            payload.get("espacamento", _bridge.DEFAULT_PROJECT_STATE["espacamento"]),
            "espacamento",
            positive=True,
        )

        micro_raw = payload.get(
            "micro_variacao", _bridge.DEFAULT_PROJECT_STATE["micro_variacao"]
        )
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(_bridge.DEFAULT_PROJECT_STATE["micro_variacao"])
        else:
            micro_num = float(micro_raw)
            if not math.isfinite(micro_num):
                raise ValueError("micro_variacao invalido: informe um numero finito.")
            micro_variacao = max(0.0, min(1.0, micro_num))

        page_cfg = _bridge.normalizar_config_pagina(
            page_size_preset=payload.get(
                "page_size_preset", _bridge.DEFAULT_PROJECT_STATE["page_size_preset"]
            ),
            page_width_mm=payload.get(
                "page_width_mm", _bridge.DEFAULT_PROJECT_STATE["page_width_mm"]
            ),
            page_height_mm=payload.get(
                "page_height_mm", _bridge.DEFAULT_PROJECT_STATE["page_height_mm"]
            ),
            page_orientation=payload.get(
                "page_orientation", _bridge.DEFAULT_PROJECT_STATE["page_orientation"]
            ),
            page_fit_mode=payload.get(
                "page_fit_mode", _bridge.DEFAULT_PROJECT_STATE["page_fit_mode"]
            ),
        )
        quality_cfg = _bridge.normalizar_qualidade_exportacao(
            export_quality=payload.get(
                "export_quality", _bridge.DEFAULT_PROJECT_STATE["export_quality"]
            ),
            scan_effect_scope=payload.get(
                "scan_effect_scope", _bridge.DEFAULT_PROJECT_STATE["scan_effect_scope"]
            ),
        )
        page_adjustments = _bridge.normalizar_mapa_ajustes_paginas(
            payload.get("page_adjustments")
        )
        pen_instrument = _bridge.normalizar_pen_instrument_estado(
            payload.get(
                "pen_instrument",
                _bridge.DEFAULT_PROJECT_STATE["pen_instrument"],
            )
        )
        finish_mode, modo_escaneado = _bridge.normalizar_finish_mode_estado(payload)

        return {
            "documento": doc_path,
            "regioes": regioes,
            "dir_glifos": glifos_dir,
            "cor_hex": cor_hex,
            "escala": escala,
            "espacamento": espacamento,
            "ritmo_humano": bool(
                payload.get("ritmo_humano", _bridge.DEFAULT_PROJECT_STATE["ritmo_humano"])
            ),
            "micro_variacao": micro_variacao,
            "usar_latex": bool(payload.get("latex", _bridge.DEFAULT_PROJECT_STATE["latex"])),
            "pen_instrument": pen_instrument,
            "finish_mode": finish_mode,
            "modo_escaneado": modo_escaneado,
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    _bridge.DEFAULT_PROJECT_STATE["centralizar_equacoes"],
                )
            ),
            "seed": seed,
            "figuras": self._resolve_render_figures(payload),
            **page_cfg,
            **quality_cfg,
            "page_adjustments": page_adjustments,
        }

    def render_pdf_regions_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Renderiza previa (120-150 DPI) de uma pagina com cancelamento cooperativo por geracao."""
        t0 = time.perf_counter()
        gen, cancel_event = self._begin_preview_generation("regions")

        def _cancelled_response() -> dict[str, Any]:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "cancelled": True,
                    "page_image": None,
                    "regions_meta": [],
                    "overflow_ids": [],
                    "ausentes": [],
                    "ausentes_count": 0,
                    "elapsed_ms": elapsed_ms,
                }
            )

        if self._is_preview_generation_stale("regions", gen, cancel_event):
            return _cancelled_response()

        try:
            with self._pdf_doc_mutation_lock:
                if self._is_preview_generation_stale("regions", gen, cancel_event):
                    return _cancelled_response()
                params = self._parse_pdf_regions_render_payload(payload)
                page_index = int(payload.get("page_index", 0))
                raw_dpi = int(payload.get("dpi", _bridge.DOCUMENT_DEFAULT_PREVIEW_DPI))
                dpi = max(
                    _bridge.PDF_REGIONS_PREVIEW_MIN_DPI,
                    min(_bridge.PDF_REGIONS_PREVIEW_MAX_DPI, raw_dpi),
                )
                with self._track_operation(
                    cancel_event=cancel_event,
                    protected_paths=[params["documento"]],
                ):
                    if self._is_preview_generation_stale("regions", gen, cancel_event):
                        return _cancelled_response()
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        res = _bridge.renderizar_lista_pdf_regioes(
                            **params,
                            dpi=dpi,
                            page_index=page_index,
                            saida_pdf=None,
                            cancel_event=cancel_event,
                        )
            if res.get("cancelled") or self._is_preview_generation_stale(
                "regions", gen, cancel_event
            ):
                for pg_left in res.get("pages", ()):
                    with contextlib.suppress(Exception):
                        pg_left.close()
                return _cancelled_response()

            img = res["pages"][0]
            try:
                data_url, out_w, out_h = self._encode_preview_image(
                    img, max_width=PDF_REGIONS_PREVIEW_MAX_WIDTH_PX
                )
            finally:
                img.close()

            page_sizes_mm = list(res.get("page_sizes_mm") or [])
            pg_w_mm, pg_h_mm = page_sizes_mm[0] if page_sizes_mm else (None, None)
            ausentes_list, ausentes_count = _normalize_ausentes(
                res.get("caracteres_ausentes")
            )

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "cancelled": False,
                    "page_index": page_index,
                    "page_count": int(res["page_count"]),
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                    "page_width_mm": pg_w_mm,
                    "page_height_mm": pg_h_mm,
                    "regions_meta": list(res["regions_meta"]),
                    "overflow_ids": list(res["overflow_ids"]),
                    "ausentes": ausentes_list,
                    "ausentes_count": ausentes_count,
                    "dpi": dpi,
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            if self._is_preview_generation_stale("regions", gen, cancel_event):
                return _cancelled_response()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "cancelled": False,
                    "page_image": None,
                    "regions_meta": [],
                    "overflow_ids": [],
                    "ausentes": [],
                    "ausentes_count": 0,
                    "elapsed_ms": elapsed_ms,
                },
                context="pdf",
            )

    def _export_continuous_pdf_streaming(
        self,
        *,
        segmentos: list[tuple[str, str]],
        destino_path: Path,
        params: dict[str, Any],
        cancel_event: threading.Event | None = None,
        progress_cb: Callable[[int, int, str], Any] | None = None,
    ) -> dict[str, Any]:
        """Exporta PDF continuo em streaming com progresso real por pagina e cancelamento."""
        import handwrite.renderer as _renderer_mod
        from pypdf import PdfWriter
        from reportlab.lib.pagesizes import A4

        quality_eff = _renderer_mod.normalizar_qualidade_exportacao(
            export_quality=params.get("export_quality", "lossless")
        )["export_quality"]
        render_params = dict(params)
        render_params.pop("export_quality", None)
        finish_eff = _renderer_mod.resolver_finish_mode(
            render_params.get("finish_mode"),
            bool(render_params.get("modo_escaneado", False)),
        )
        encoding, jpeg_quality, downscale_web = (
            _renderer_mod._selecionar_codificacao_pdf_continuo(
                quality_eff, finish_eff != "clean"
            )
        )
        render_info: dict[str, Any] = {}
        out_pdf_writer = PdfWriter()
        out_pdf_writer.add_metadata({"/Title": "handwrite-py - Texto renderizado"})
        num_pages = 0
        cancelled = False

        page_iter = _renderer_mod.iter_renderizar_paginas(
            texto="",
            segmentos=segmentos,
            info_out=render_info,
            cancel_event=cancel_event,
            **render_params,
        )
        try:
            for pagina_img in page_iter:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    with contextlib.suppress(Exception):
                        pagina_img.close()
                    break
                rgb_img: Any = None
                pdf_img: Any = None
                try:
                    explicit_page_pt = render_info.get("page_size_pt")
                    pw, ph = pagina_img.size
                    if explicit_page_pt is not None:
                        pg_w_pt = float(explicit_page_pt[0])
                        pg_h_pt = float(explicit_page_pt[1])
                    elif (pw, ph) == (_renderer_mod.PAGE_W_PX, _renderer_mod.PAGE_H_PX):
                        pg_w_pt, pg_h_pt = float(A4[0]), float(A4[1])
                    else:
                        pg_w_pt = pw * 72.0 / 300.0
                        pg_h_pt = ph * 72.0 / 300.0

                    rgb_img = (
                        pagina_img
                        if pagina_img.mode == "RGB"
                        else pagina_img.convert("RGB")
                    )
                    if downscale_web:
                        scale_web = 200.0 / float(_renderer_mod.DOCUMENT_EXPORT_DPI)
                        tw_web = max(1, int(round(rgb_img.width * scale_web)))
                        th_web = max(1, int(round(rgb_img.height * scale_web)))
                        pdf_img = rgb_img.resize(
                            (tw_web, th_web), resample=Image.Resampling.LANCZOS
                        )
                        target_img = pdf_img
                    else:
                        target_img = rgb_img

                    _renderer_mod._adicionar_pagina_imagem_pdf(
                        out_pdf_writer,
                        target_img,
                        pg_w_pt,
                        pg_h_pt,
                        encoding=encoding,
                        jpeg_quality=jpeg_quality,
                    )
                    num_pages += 1
                    est_total = int(render_info.get("total_pages") or 0)
                    if progress_cb is not None:
                        progress_cb(num_pages, est_total, "rendering")
                finally:
                    if pdf_img is not None:
                        with contextlib.suppress(Exception):
                            pdf_img.close()
                    if rgb_img is not None and rgb_img is not pagina_img:
                        with contextlib.suppress(Exception):
                            rgb_img.close()
                    with contextlib.suppress(Exception):
                        pagina_img.close()
        finally:
            page_iter.close()

        if (
            cancelled
            or render_info.get("cancelled")
            or (cancel_event is not None and cancel_event.is_set())
        ):
            return {
                "pdf": None,
                "pngs": [],
                "num_paginas": 0,
                "caracteres_ausentes": [],
                "cancelled": True,
            }

        if num_pages > 0:
            if cancel_event is not None and cancel_event.is_set():
                return {
                    "pdf": None,
                    "pngs": [],
                    "num_paginas": 0,
                    "caracteres_ausentes": [],
                    "cancelled": True,
                }
            _renderer_mod._salvar_pdf_pypdf_atomico(out_pdf_writer, destino_path)

        return {
            "pdf": str(destino_path),
            "pngs": [],
            "num_paginas": num_pages,
            "caracteres_ausentes": list(render_info.get("caracteres_ausentes", [])),
            "cancelled": False,
        }

    def export_pdf_regions(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta todas as paginas do PDF preenchido por regioes em 300 DPI."""
        empty_extra = {
            "pdf": None,
            "pngs": [],
            "num_pages": 0,
            "overflow_ids": [],
            "regions_meta": [],
            "ausentes": [],
            "ausentes_count": 0,
        }
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename=get_default_filename(
                            "pdf_regions_export", self._current_ui_language()
                        ),
                        directory=self._get_dialog_dir(
                            "last_export_dir", self._base_dir / "saida"
                        ),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            **empty_extra,
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            destino_str = reject_unc_path(destino_str, "Caminho de exportacao")
            destino_path = Path(destino_str)
            if destino_path.suffix.lower() != ".pdf":
                destino_path = destino_path.with_name(f"{destino_path.name}.pdf")

            with self._pdf_doc_mutation_lock:
                params = self._parse_pdf_regions_render_payload(payload)
                booklet_cfg = _bridge.normalizar_config_booklet(
                    booklet_mode=payload.get("booklet_mode", False),
                    booklet_direction=payload.get("booklet_direction", "ltr"),
                    booklet_sheet=payload.get("booklet_sheet", "auto"),
                    booklet_blank_position=payload.get(
                        "booklet_blank_position", "before_back_cover"
                    ),
                    booklet_fold_guide=payload.get("booklet_fold_guide", True),
                )
                export_dpi = _bridge.EXPORT_QUALITY_DPI.get(
                    str(params.get("export_quality") or "lossless"), _bridge.DOCUMENT_EXPORT_DPI
                )
                expected_pages = 0
                with self._state_lock:
                    if isinstance(self._pdf_region_doc_meta, dict):
                        expected_pages = int(
                            self._pdf_region_doc_meta.get("page_count") or 0
                        )
                booklet_meta: dict[str, Any] | None = None
                op_cancel = self._begin_progress(
                    "export_pdf",
                    total=expected_pages,
                    cancellable=True,
                    stage="rendering",
                )
                progress_fn = lambda cur, tot, stg="rendering": self._update_progress(cur, tot, stg)  # noqa: E731
                try:
                    with self._track_operation(
                        cancel_event=op_cancel,
                        protected_paths=[params["documento"]],
                    ):
                        with warnings.catch_warnings():
                            warnings.simplefilter("ignore", UserWarning)
                            if booklet_cfg["booklet_mode"]:
                                with tempfile.TemporaryDirectory(prefix="hw_booklet_") as tmp_dir:
                                    tmp_pdf = Path(tmp_dir) / "source.pdf"
                                    res = _bridge.renderizar_lista_pdf_regioes(
                                        **params,
                                        dpi=export_dpi,
                                        page_index=None,
                                        saida_pdf=tmp_pdf,
                                        retornar_paginas=False,
                                        cancel_event=op_cancel,
                                        progress_cb=progress_fn,
                                    )
                                    for pg_img in res.get("pages", ()):
                                        pg_img.close()
                                    if res.get("cancelled") or op_cancel.is_set():
                                        return make_error(
                                            "operation_cancelled",
                                            cancelled=True,
                                            extra=empty_extra,
                                        )
                                    booklet_meta = _bridge.impor_pdf_livreto(
                                        tmp_pdf,
                                        destino_path,
                                        direction=booklet_cfg["booklet_direction"],
                                        sheet_preset=booklet_cfg["booklet_sheet"],
                                        blank_position=booklet_cfg["booklet_blank_position"],
                                        fold_guide=booklet_cfg["booklet_fold_guide"],
                                    )
                                    res["pdf"] = str(destino_path)
                            else:
                                res = _bridge.renderizar_lista_pdf_regioes(
                                    **params,
                                    dpi=export_dpi,
                                    page_index=None,
                                    saida_pdf=destino_path,
                                    retornar_paginas=False,
                                    cancel_event=op_cancel,
                                    progress_cb=progress_fn,
                                )
                                for pg_img in res.get("pages", ()):
                                    pg_img.close()
                                if res.get("cancelled") or op_cancel.is_set():
                                    return make_error(
                                        "operation_cancelled",
                                        cancelled=True,
                                        extra=empty_extra,
                                    )
                finally:
                    self._end_progress()
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)
            self._remember_dialog_dir("last_export_dir", res["pdf"])

            ausentes_list, ausentes_count = _normalize_ausentes(
                res.get("caracteres_ausentes")
            )
            out_payload: dict[str, Any] = {
                "pdf": str(res["pdf"]),
                "pngs": [],
                "num_pages": int(res["page_count"]),
                "overflow_ids": list(res["overflow_ids"]),
                "regions_meta": list(res["regions_meta"]),
                "ausentes": ausentes_list,
                "ausentes_count": ausentes_count,
                "booklet": bool(booklet_meta is not None),
            }
            if booklet_meta is not None:
                out_payload["booklet_sheets"] = int(booklet_meta["physical_sheets"])
                out_payload["booklet_pages"] = int(booklet_meta["booklet_pages"])
                out_payload["booklet_blank_pages"] = int(booklet_meta["blank_pages"])
            return _ok(out_payload)
        except OperationCancelledError:
            return make_error("operation_cancelled", cancelled=True, extra=empty_extra)
        except Exception as exc:
            return _err(
                exc,
                empty_extra,
                default_code="export_failed",
                context="export",
            )

    def export_pdf(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta PDF 300 DPI via renderizar_texto (ou por regioes quando mode='pdf_regions')."""
        if isinstance(payload, dict) and payload.get("mode") == "pdf_regions":
            return self.export_pdf_regions(payload, output_path=output_path)
        empty_extra = {
            "pdf": None,
            "pngs": [],
            "num_pages": 0,
            "ausentes": [],
            "ausentes_count": 0,
        }
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename=get_default_filename(
                            "pdf_export", self._current_ui_language()
                        ),
                        directory=self._get_dialog_dir(
                            "last_export_dir", self._base_dir / "saida"
                        ),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            **empty_extra,
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            destino_str = reject_unc_path(destino_str, "Caminho de exportacao")
            destino_path = Path(destino_str)
            if destino_path.suffix.lower() != ".pdf":
                destino_path = destino_path.with_name(f"{destino_path.name}.pdf")

            params = self._parse_render_payload(payload)
            params.pop("max_paginas", None)
            texto_arg = params.pop("texto")
            segmentos_arg = params.pop("segmentos")
            if segmentos_arg is None:
                segmentos_arg = [(texto_arg, params["cor"])]

            has_content = any(str(seg_txt).strip() for seg_txt, _ in segmentos_arg)
            if not has_content:
                return make_error("empty_text", extra=empty_extra)

            booklet_cfg = _bridge.normalizar_config_booklet(
                booklet_mode=payload.get("booklet_mode", False)
                if isinstance(payload, dict)
                else False,
                booklet_direction=payload.get("booklet_direction", "ltr")
                if isinstance(payload, dict)
                else "ltr",
                booklet_sheet=payload.get("booklet_sheet", "auto")
                if isinstance(payload, dict)
                else "auto",
                booklet_blank_position=payload.get(
                    "booklet_blank_position", "before_back_cover"
                )
                if isinstance(payload, dict)
                else "before_back_cover",
                booklet_fold_guide=payload.get("booklet_fold_guide", True)
                if isinstance(payload, dict)
                else True,
            )

            booklet_meta: dict[str, Any] | None = None
            op_cancel = self._begin_progress(
                "export_pdf",
                total=0,
                cancellable=True,
                stage="rendering",
            )
            progress_fn = lambda cur, tot, stg="rendering": self._update_progress(cur, tot, stg)  # noqa: E731
            try:
                with self._track_operation(
                    cancel_event=op_cancel,
                    protected_paths=[params.get("fundo_personalizado")],
                ):
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        if booklet_cfg["booklet_mode"]:
                            with tempfile.TemporaryDirectory(prefix="hw_booklet_") as tmp_dir:
                                tmp_pdf = Path(tmp_dir) / "source.pdf"
                                res = self._export_continuous_pdf_streaming(
                                    segmentos=segmentos_arg,
                                    destino_path=tmp_pdf,
                                    params=params,
                                    cancel_event=op_cancel,
                                    progress_cb=progress_fn,
                                )
                                if res.get("cancelled") or op_cancel.is_set():
                                    return make_error(
                                        "operation_cancelled",
                                        cancelled=True,
                                        extra=empty_extra,
                                    )
                                booklet_meta = _bridge.impor_pdf_livreto(
                                    res["pdf"],
                                    destino_path,
                                    direction=booklet_cfg["booklet_direction"],
                                    sheet_preset=booklet_cfg["booklet_sheet"],
                                    blank_position=booklet_cfg["booklet_blank_position"],
                                    fold_guide=booklet_cfg["booklet_fold_guide"],
                                )
                                res["pdf"] = str(destino_path)
                        else:
                            res = self._export_continuous_pdf_streaming(
                                segmentos=segmentos_arg,
                                destino_path=destino_path,
                                params=params,
                                cancel_event=op_cancel,
                                progress_cb=progress_fn,
                            )
                            if res.get("cancelled") or op_cancel.is_set():
                                return make_error(
                                    "operation_cancelled",
                                    cancelled=True,
                                    extra=empty_extra,
                                )
            finally:
                self._end_progress()
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)
            self._remember_dialog_dir("last_export_dir", res["pdf"])

            ausentes_list, ausentes_count = _normalize_ausentes(
                res.get("caracteres_ausentes")
            )
            out_payload: dict[str, Any] = {
                "pdf": str(res["pdf"]),
                "pngs": [],
                "num_pages": int(res["num_paginas"]),
                "ausentes": ausentes_list,
                "ausentes_count": ausentes_count,
                "booklet": bool(booklet_meta is not None),
            }
            if booklet_meta is not None:
                out_payload["booklet_sheets"] = int(booklet_meta["physical_sheets"])
                out_payload["booklet_pages"] = int(booklet_meta["booklet_pages"])
                out_payload["booklet_blank_pages"] = int(booklet_meta["blank_pages"])
            return _ok(out_payload)
        except OperationCancelledError:
            return make_error("operation_cancelled", cancelled=True, extra=empty_extra)
        except Exception as exc:
            return _err(
                exc,
                empty_extra,
                default_code="export_failed",
                context="export",
            )

    def auto_fit_region_scale(
        self,
        payload: dict[str, Any],
        region_id: str,
    ) -> dict[str, Any]:
        """Calcula a maior escala que faz o texto da regiao caber sem overflow."""
        try:
            with self._pdf_doc_mutation_lock:
                params = self._parse_pdf_regions_render_payload(payload)
                target_id = str(region_id or "").strip()
                if not target_id:
                    raise ValueError("Informe region_id.")
                reg = next(
                    (r for r in params["regioes"] if r["id"] == target_id), None
                )
                if reg is None:
                    raise KeyError(f"Regiao nao encontrada: {target_id!r}")

                p_idx = int(reg["page"])
                with self._track_operation(protected_paths=[params["documento"]]):
                    info = _bridge.inspecionar_documento_paginas(params["documento"])
                    if p_idx < 0 or p_idx >= int(info["page_count"]):
                        raise IndexError(
                            f"Pagina {p_idx} fora do intervalo (total: {info['page_count']})."
                        )
                    target_mm = _bridge.resolver_dimensoes_pagina_alvo(
                        page_size_preset=params["page_size_preset"],
                        page_width_mm=params["page_width_mm"],
                        page_height_mm=params["page_height_mm"],
                        page_orientation=params["page_orientation"],
                    )
                    if target_mm is not None:
                        page_w_300 = _bridge.mm_to_px(target_mm[0], _bridge.DOCUMENT_EXPORT_DPI)
                        page_h_300 = _bridge.mm_to_px(target_mm[1], _bridge.DOCUMENT_EXPORT_DPI)
                    else:
                        p_meta = info["pages"][p_idx]
                        raw_adj = params["page_adjustments"].get(str(p_idx))
                        adj = _bridge.normalizar_ajuste_pagina(raw_adj) if raw_adj else None
                        bw = float(p_meta["width_px_300"])
                        bh = float(p_meta["height_px_300"])
                        if adj and int(adj["rotation_deg"]) in (90, 270):
                            bw, bh = bh, bw
                        if adj:
                            fw = max(
                                1e-4, 1.0 - float(adj["crop_left"]) - float(adj["crop_right"])
                            )
                            fh = max(
                                1e-4, 1.0 - float(adj["crop_top"]) - float(adj["crop_bottom"])
                            )
                            bw *= fw
                            bh *= fh
                        page_w_300 = max(1, int(round(bw)))
                        page_h_300 = max(1, int(round(bh)))

                    box_w_300 = max(1, int(round(float(reg["w"]) * page_w_300)))
                    box_h_300 = max(1, int(round(float(reg["h"]) * page_h_300)))

                    best_scale, fits = _bridge.calcular_escala_auto_ajuste(
                        reg,
                        box_w_300,
                        box_h_300,
                        params["dir_glifos"],
                        cor_hex=params["cor_hex"],
                        espacamento=params["espacamento"],
                        ritmo_humano=params["ritmo_humano"],
                        micro_variacao=params["micro_variacao"],
                        usar_latex=params["usar_latex"],
                        centralizar_equacoes=params["centralizar_equacoes"],
                        seed=params["seed"],
                        figuras=params["figuras"],
                    )
            return _ok(
                {
                    "region_id": target_id,
                    "escala": best_scale,
                    "fits": bool(fits),
                }
            )
        except Exception as exc:
            return _err(exc, {"region_id": region_id, "escala": None, "fits": False})

    def pick_export_folder(self) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar pasta de exportacao de PNGs."""
        try:
            escolhido = self._open_file_dialog(
                "folder",
                directory=self._get_dialog_dir(
                    "last_export_dir", self._base_dir / "saida"
                ),
            )
            path = _extract_single_path(escolhido)
            if path:
                self._remember_dialog_dir("last_export_dir", path)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_cbz_dialog(self, default_name: str | None = None) -> dict[str, Any]:
        """Abre dialogo nativo para salvar arquivo .cbz."""
        try:
            nome = (
                str(default_name).strip()
                if default_name is not None and str(default_name).strip()
                else get_default_filename("cbz_export", self._current_ui_language())
            )
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Comic Book ZIP (*.cbz)",),
                save_filename=nome,
                directory=self._get_dialog_dir(
                    "last_export_dir", self._base_dir / "saida"
                ),
            )
            path = _extract_single_path(escolhido)
            if path:
                self._remember_dialog_dir("last_export_dir", path)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def _renderizar_paginas_para_exportacao_imagem(
        self,
        payload: dict[str, Any],
        cancel_event: threading.Event | None = None,
        progress_cb: Callable[[int, int, str], Any] | None = None,
    ) -> dict[str, Any]:
        """Renderiza todas as paginas em memoria (RGB) para exportacao PNG/CBZ."""
        is_regions = isinstance(payload, dict) and payload.get("mode") == "pdf_regions"
        if is_regions:
            with self._pdf_doc_mutation_lock:
                params = self._parse_pdf_regions_render_payload(payload)
                export_dpi = _bridge.EXPORT_QUALITY_DPI.get(
                    str(params.get("export_quality") or "lossless"), _bridge.DOCUMENT_EXPORT_DPI
                )
                with contextlib.ExitStack() as stack:
                    op_cancel = stack.enter_context(
                        self._track_operation(
                            cancel_event=cancel_event,
                            protected_paths=[params["documento"]],
                        )
                    )
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        res = _bridge.renderizar_lista_pdf_regioes(
                            **params,
                            dpi=export_dpi,
                            page_index=None,
                            saida_pdf=None,
                            retornar_paginas=True,
                            transparent_ink=bool(payload.get("transparent_ink", False)),
                            cancel_event=op_cancel,
                            progress_cb=progress_cb,
                        )
            ausentes_list, _ = _normalize_ausentes(res.get("caracteres_ausentes"))
            return {
                "pages": list(res["pages"]),
                "overflow_ids": list(res["overflow_ids"]),
                "ausentes": ausentes_list,
                "export_quality": str(params.get("export_quality") or "lossless"),
                "cancelled": bool(res.get("cancelled", False)),
            }

        params = self._parse_render_payload(payload)
        quality_eff = str(params.pop("export_quality", "lossless") or "lossless")
        params.pop("max_paginas", None)
        paginas: list[Any] = []
        info_out: dict[str, Any] = {}
        with self._track_operation(
            cancel_event=cancel_event,
            protected_paths=[params.get("fundo_personalizado")],
        ) as op_cancel:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                page_iter = _bridge.iter_renderizar_paginas(
                    **params,
                    info_out=info_out,
                    cancel_event=op_cancel,
                )
                try:
                    for pg in page_iter:
                        if op_cancel.is_set():
                            with contextlib.suppress(Exception):
                                pg.close()
                            info_out["cancelled"] = True
                            break
                        paginas.append(pg)
                        if progress_cb is not None:
                            progress_cb(
                                len(paginas),
                                int(info_out.get("total_pages") or 0),
                                "rendering",
                            )
                finally:
                    page_iter.close()
            if op_cancel.is_set():
                info_out["cancelled"] = True
        if info_out.get("cancelled"):
            for pg in paginas:
                with contextlib.suppress(Exception):
                    pg.close()
            return {
                "pages": [],
                "overflow_ids": [],
                "ausentes": [],
                "export_quality": quality_eff,
                "cancelled": True,
            }
        ausentes_list, _ = _normalize_ausentes(info_out.get("caracteres_ausentes"))
        return {
            "pages": paginas,
            "overflow_ids": [],
            "ausentes": ausentes_list,
            "export_quality": quality_eff,
            "cancelled": False,
        }

    def export_images_folder(
        self,
        payload: dict[str, Any],
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        """Exporta todas as paginas como sequencia numerada de PNGs em uma pasta."""
        paginas: list[Any] = []
        created_tmps: list[Path] = []
        staged_pairs: list[tuple[Path, Path]] = []
        empty_extra = {
            "dir": None,
            "files": [],
            "num_pages": 0,
            "overflow_ids": [],
            "ausentes": [],
            "ausentes_count": 0,
        }
        try:
            destino_str = output_dir or (
                payload.get("output_dir") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    pick = self.pick_export_folder()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            empty_extra,
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            **empty_extra,
                        }
                    destino_str = str(pick["path"])
                else:
                    raise ValueError("Informe output_dir para exportar PNGs.")

            dest_dir = Path(reject_unc_path(destino_str, "Pasta de exportacao PNG"))
            dest_dir.mkdir(parents=True, exist_ok=True)
            is_regions = isinstance(payload, dict) and payload.get("mode") == "pdf_regions"
            overflow_ids: list[str] = []
            ausentes: list[str] = []
            transparent_ink = bool(payload.get("transparent_ink", False))

            expected_pages = 0
            if is_regions:
                with self._state_lock:
                    if isinstance(self._pdf_region_doc_meta, dict):
                        expected_pages = int(
                            self._pdf_region_doc_meta.get("page_count") or 0
                        )
            else:
                params_check = self._parse_render_payload(payload)
                seg_check = params_check.get("segmentos")
                if seg_check is None:
                    seg_check = [(params_check.get("texto", ""), params_check["cor"])]
                if not any(str(seg_txt).strip() for seg_txt, _ in seg_check):
                    return make_error("empty_text", extra=empty_extra)

            op_cancel = self._begin_progress(
                "export_pngs",
                total=expected_pages,
                cancellable=True,
                stage="rendering",
            )
            progress_fn = lambda cur, tot, stg="rendering": self._update_progress(cur, tot, stg)  # noqa: E731
            try:
                if is_regions:
                    with self._track_operation(cancel_event=op_cancel):
                        rendered = self._renderizar_paginas_para_exportacao_imagem(
                            payload,
                            cancel_event=op_cancel,
                            progress_cb=progress_fn,
                        )
                        paginas = rendered["pages"]
                        if rendered.get("cancelled") or op_cancel.is_set():
                            for tmp_file in created_tmps:
                                with contextlib.suppress(OSError):
                                    tmp_file.unlink()
                            return make_error(
                                "operation_cancelled",
                                cancelled=True,
                                extra=empty_extra,
                            )
                        overflow_ids = list(rendered["overflow_ids"])
                        ausentes = list(rendered["ausentes"])
                        total_pg = len(paginas)
                        for idx, pg in enumerate(paginas, start=1):
                            if op_cancel.is_set():
                                for tmp_file in created_tmps:
                                    with contextlib.suppress(OSError):
                                        tmp_file.unlink()
                                return make_error(
                                    "operation_cancelled",
                                    cancelled=True,
                                    extra=empty_extra,
                                )
                            final_file = dest_dir / f"pagina_{idx:03d}.png"
                            tmp_file = dest_dir / f"pagina_{idx:03d}.png.tmp"
                            created_tmps.append(tmp_file)
                            image_to_save = pg
                            owns_image = False
                            if transparent_ink and pg.mode != "RGBA":
                                image_to_save = pg.convert("RGBA")
                                owns_image = True
                            elif not transparent_ink and pg.mode != "RGB":
                                image_to_save = pg.convert("RGB")
                                owns_image = True
                            try:
                                image_to_save.save(str(tmp_file), format="PNG")
                            finally:
                                if owns_image:
                                    image_to_save.close()
                            staged_pairs.append((tmp_file, final_file))
                            self._update_progress(idx, total_pg, "saving")
                else:
                    params = self._parse_render_payload(payload)
                    params.pop("export_quality", None)
                    params.pop("max_paginas", None)
                    info_out: dict[str, Any] = {}
                    with self._track_operation(
                        cancel_event=op_cancel,
                        protected_paths=[params.get("fundo_personalizado")],
                    ):
                        with warnings.catch_warnings():
                            warnings.simplefilter("ignore", UserWarning)
                            page_iter = _bridge.iter_renderizar_paginas(
                                **params,
                                info_out=info_out,
                                cancel_event=op_cancel,
                            )
                            try:
                                for idx, pg in enumerate(page_iter, start=1):
                                    if op_cancel.is_set():
                                        with contextlib.suppress(Exception):
                                            pg.close()
                                        info_out["cancelled"] = True
                                        break
                                    final_file = dest_dir / f"pagina_{idx:03d}.png"
                                    tmp_file = dest_dir / f"pagina_{idx:03d}.png.tmp"
                                    created_tmps.append(tmp_file)
                                    try:
                                        image_to_save = pg
                                        owns_image = False
                                        desired_mode = "RGBA" if transparent_ink else "RGB"
                                        if pg.mode != desired_mode:
                                            image_to_save = pg.convert(desired_mode)
                                            owns_image = True
                                        image_to_save.save(str(tmp_file), format="PNG")
                                    finally:
                                        if owns_image:
                                            with contextlib.suppress(Exception):
                                                image_to_save.close()
                                        with contextlib.suppress(Exception):
                                            pg.close()
                                    staged_pairs.append((tmp_file, final_file))
                                    self._update_progress(
                                        idx,
                                        int(info_out.get("total_pages") or 0),
                                        "saving",
                                    )
                            finally:
                                page_iter.close()
                        if op_cancel.is_set():
                            info_out["cancelled"] = True
                    if info_out.get("cancelled"):
                        for tmp_file in created_tmps:
                            with contextlib.suppress(OSError):
                                tmp_file.unlink()
                        return make_error(
                            "operation_cancelled",
                            cancelled=True,
                            extra=empty_extra,
                        )
                    ausentes = sorted(set(info_out.get("caracteres_ausentes", [])))
            finally:
                self._end_progress()

            if not staged_pairs:
                raise ValueError("Nenhuma pagina disponivel para exportacao.")

            files: list[str] = []
            if op_cancel.is_set():
                for tmp_file in created_tmps:
                    with contextlib.suppress(OSError):
                        tmp_file.unlink()
                return make_error(
                    "operation_cancelled",
                    cancelled=True,
                    extra=empty_extra,
                )
            for tmp_file, final_file in staged_pairs:
                os.replace(tmp_file, final_file)
                files.append(str(final_file))

            ausentes_list, ausentes_count = _normalize_ausentes(ausentes)
            with self._state_lock:
                self._session_output_dirs.add(dest_dir.resolve())
            self._remember_dialog_dir("last_export_dir", dest_dir)
            return _ok(
                {
                    "dir": str(dest_dir),
                    "files": files,
                    "num_pages": len(files),
                    "overflow_ids": overflow_ids,
                    "ausentes": ausentes_list,
                    "ausentes_count": ausentes_count,
                }
            )
        except OperationCancelledError:
            for tmp_file in created_tmps:
                with contextlib.suppress(OSError):
                    tmp_file.unlink()
            return make_error("operation_cancelled", cancelled=True, extra=empty_extra)
        except Exception as exc:
            for tmp_file in created_tmps:
                with contextlib.suppress(OSError):
                    tmp_file.unlink()
            return _err(
                exc,
                empty_extra,
                default_code="export_failed",
                context="export",
            )
        finally:
            for pg in paginas:
                try:
                    pg.close()
                except Exception:
                    pass

    def export_region_sprites(
        self,
        payload: dict[str, Any],
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        """Exporta as regioes preenchidas como PNGs RGBA e manifesto atomicos."""
        rendered_sprites: list[dict[str, Any]] = []
        created_tmps: list[Path] = []
        staged_pairs: list[tuple[Path, Path]] = []
        empty_extra = {
            "folder": None,
            "sprites": [],
            "manifest": None,
            "count": 0,
            "skipped_empty": 0,
            "ausentes": [],
            "ausentes_count": 0,
        }
        try:
            destino_str = output_dir or (
                payload.get("output_dir") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    pick = self.pick_export_folder()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            empty_extra,
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            **empty_extra,
                        }
                    destino_str = str(pick["path"])
                else:
                    raise ValueError("Informe output_dir para exportar sprites.")

            dest_dir = Path(reject_unc_path(destino_str, "Pasta de sprites"))
            dest_dir.mkdir(parents=True, exist_ok=True)
            with self._pdf_doc_mutation_lock:
                params = self._parse_pdf_regions_render_payload(payload)
                params.pop("export_quality", None)
                params.pop("scan_effect_scope", None)
                dpi = payload.get("dpi", _bridge.DOCUMENT_EXPORT_DPI)
                pad_px = payload.get("pad_px", 4)
                active_total = sum(
                    1 for r in params["regioes"] if str(r.get("text") or "").strip()
                )
                op_cancel = self._begin_progress(
                    "export_sprites",
                    total=active_total,
                    cancellable=True,
                    stage="rendering",
                )
                progress_fn = lambda cur, tot, stg="rendering": self._update_progress(cur, tot, stg)  # noqa: E731
                try:
                    with self._track_operation(
                        cancel_event=op_cancel,
                        protected_paths=[params["documento"]],
                    ):
                        rendered = _bridge._resolve_lazy_export(
                            "renderizar_sprites_pdf_regioes"
                        )(
                            **params,
                            dpi=dpi,
                            pad_px=pad_px,
                            filename=Path(params["documento"]).name,
                            cancel_event=op_cancel,
                            progress_cb=progress_fn,
                        )
                        rendered_sprites = list(rendered["sprites"])
                        if rendered.get("cancelled") or op_cancel.is_set():
                            return make_error(
                                "operation_cancelled",
                                cancelled=True,
                                extra={
                                    **empty_extra,
                                    "skipped_empty": int(
                                        rendered.get("skipped_empty", 0)
                                    ),
                                },
                            )

                        manifest_sprites: list[dict[str, Any]] = []
                        total_sp = len(rendered_sprites)
                        for idx, sprite in enumerate(rendered_sprites, start=1):
                            if op_cancel.is_set():
                                raise OperationCancelledError(
                                    "Exportacao de sprites cancelada."
                                )
                            filename = str(sprite["filename"])
                            final_file = dest_dir / filename
                            tmp_file = dest_dir / f"{filename}.tmp"
                            created_tmps.append(tmp_file)
                            sprite["image"].save(str(tmp_file), format="PNG")
                            staged_pairs.append((tmp_file, final_file))
                            manifest_sprites.append(
                                {
                                    key: value
                                    for key, value in sprite.items()
                                    if key != "image"
                                }
                            )
                            self._update_progress(idx, total_sp, "saving")

                        source_pdf = rendered.get("source_pdf") or Path(
                            params["documento"]
                        ).name
                        manifest_data = {
                            "version": 1,
                            "dpi": dpi,
                            "source_pdf": Path(str(source_pdf)).name,
                            "total_sprites": len(manifest_sprites),
                            "skipped_empty": int(rendered["skipped_empty"]),
                            "sprites": manifest_sprites,
                        }
                        manifest_path = dest_dir / "manifest.json"
                        manifest_tmp = dest_dir / "manifest.json.tmp"
                        created_tmps.append(manifest_tmp)
                        manifest_tmp.write_text(
                            json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                        staged_pairs.append((manifest_tmp, manifest_path))
                        if op_cancel.is_set():
                            raise OperationCancelledError(
                                "Exportacao de sprites cancelada."
                            )
                        for tmp_file, final_file in staged_pairs:
                            os.replace(tmp_file, final_file)
                finally:
                    self._end_progress()

            ausentes_list, ausentes_count = _normalize_ausentes(
                rendered.get("caracteres_ausentes")
            )
            with self._state_lock:
                self._session_output_dirs.add(dest_dir.resolve())
            self._remember_dialog_dir("last_export_dir", dest_dir)
            return _ok(
                {
                    "folder": str(dest_dir),
                    "sprites": manifest_sprites,
                    "manifest": str(manifest_path),
                    "count": len(manifest_sprites),
                    "skipped_empty": int(rendered["skipped_empty"]),
                    "ausentes": ausentes_list,
                    "ausentes_count": ausentes_count,
                }
            )
        except (InterruptedError, OperationCancelledError):
            for tmp_file in created_tmps:
                with contextlib.suppress(OSError):
                    tmp_file.unlink()
            return make_error("operation_cancelled", cancelled=True, extra=empty_extra)
        except Exception as exc:
            for tmp_file in created_tmps:
                with contextlib.suppress(OSError):
                    tmp_file.unlink()
            return _err(
                exc,
                empty_extra,
                default_code="export_failed",
                context="export",
            )
        finally:
            for sprite in rendered_sprites:
                with contextlib.suppress(Exception):
                    sprite["image"].close()

    def export_cbz(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta todas as paginas como arquivo .cbz (Comic Book ZIP)."""
        paginas: list[Any] = []
        empty_extra = {
            "cbz": None,
            "parent_dir": None,
            "num_pages": 0,
            "overflow_ids": [],
            "ausentes": [],
            "ausentes_count": 0,
        }
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    pick = self.save_cbz_dialog()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            empty_extra,
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            **empty_extra,
                        }
                    destino_str = str(pick["path"])
                else:
                    raise ValueError("Informe output_path para exportar CBZ.")

            dest_path = Path(reject_unc_path(destino_str, "Caminho de exportacao CBZ"))
            is_regions = isinstance(payload, dict) and payload.get("mode") == "pdf_regions"
            expected_pages = 0
            if is_regions:
                with self._state_lock:
                    if isinstance(self._pdf_region_doc_meta, dict):
                        expected_pages = int(
                            self._pdf_region_doc_meta.get("page_count") or 0
                        )
            else:
                params_check = self._parse_render_payload(payload)
                seg_check = params_check.get("segmentos")
                if seg_check is None:
                    seg_check = [(params_check.get("texto", ""), params_check["cor"])]
                if not any(str(seg_txt).strip() for seg_txt, _ in seg_check):
                    return make_error("empty_text", extra=empty_extra)

            op_cancel = self._begin_progress(
                "export_cbz",
                total=expected_pages,
                cancellable=True,
                stage="rendering",
            )
            progress_fn = lambda cur, tot, stg="rendering": self._update_progress(cur, tot, stg)  # noqa: E731
            try:
                rendered = self._renderizar_paginas_para_exportacao_imagem(
                    payload,
                    cancel_event=op_cancel,
                    progress_cb=progress_fn,
                )
                paginas = rendered["pages"]
                if rendered.get("cancelled") or op_cancel.is_set():
                    return make_error(
                        "operation_cancelled",
                        cancelled=True,
                        extra=empty_extra,
                    )
                jpeg_q = 90 if rendered["export_quality"] == "web" else None
                self._update_progress(0, len(paginas), "packing")
                saved_cbz = _bridge.exportar_paginas_cbz(
                    paginas,
                    dest_path,
                    jpeg_quality=jpeg_q,
                    progress_cb=progress_fn,
                    cancel_event=op_cancel,
                )
            finally:
                self._end_progress()

            ausentes_list, ausentes_count = _normalize_ausentes(
                rendered.get("ausentes")
            )
            with self._state_lock:
                self._session_output_dirs.add(saved_cbz.resolve().parent)
            self._remember_dialog_dir("last_export_dir", saved_cbz)
            return _ok(
                {
                    "cbz": str(saved_cbz),
                    "parent_dir": str(saved_cbz.resolve().parent),
                    "num_pages": len(paginas),
                    "overflow_ids": rendered["overflow_ids"],
                    "ausentes": ausentes_list,
                    "ausentes_count": ausentes_count,
                }
            )
        except OperationCancelledError:
            return make_error("operation_cancelled", cancelled=True, extra=empty_extra)
        except Exception as exc:
            return _err(
                exc,
                empty_extra,
                default_code="export_failed",
                context="export",
            )
        finally:
            for pg in paginas:
                try:
                    pg.close()
                except Exception:
                    pass

    def _resolve_pdf_regions_profile_dir(
        self,
        perfil_path: str | Path | None,
        *,
        allow_default: bool = False,
    ) -> Path | None:
        if perfil_path is None or not str(perfil_path).strip():
            return self._resolve_profile_dir(None) if allow_default else None
        ref = reject_unc_path(perfil_path, "Perfil")
        norm_rel = ref.replace("\\", "/").lstrip("./").rstrip("/").lower()
        if norm_rel == "assets/demo_profile":
            return self._resolve_profile_dir("demo")
        return self._resolve_profile_dir(ref)

    def _compute_pdf_page_sizes_300(
        self,
        doc_path: Path,
        page_adjustments: dict[str, Any] | None = None,
        render_options: dict[str, Any] | None = None,
    ) -> dict[int, tuple[int, int]]:
        opts = render_options if isinstance(render_options, dict) else {}
        info = _bridge.inspecionar_documento_paginas(doc_path)
        adj_map = _bridge.normalizar_mapa_ajustes_paginas(page_adjustments)
        target_mm = _bridge.resolver_dimensoes_pagina_alvo(
            page_size_preset=opts.get(
                "page_size_preset", _bridge.DEFAULT_PROJECT_STATE["page_size_preset"]
            ),
            page_width_mm=opts.get(
                "page_width_mm", _bridge.DEFAULT_PROJECT_STATE["page_width_mm"]
            ),
            page_height_mm=opts.get(
                "page_height_mm", _bridge.DEFAULT_PROJECT_STATE["page_height_mm"]
            ),
            page_orientation=opts.get(
                "page_orientation", _bridge.DEFAULT_PROJECT_STATE["page_orientation"]
            ),
        )
        sizes: dict[int, tuple[int, int]] = {}
        for p_meta in info["pages"]:
            p_idx = int(p_meta["page"])
            if target_mm is not None:
                sizes[p_idx] = (
                    _bridge.mm_to_px(target_mm[0], _bridge.DOCUMENT_EXPORT_DPI),
                    _bridge.mm_to_px(target_mm[1], _bridge.DOCUMENT_EXPORT_DPI),
                )
                continue
            raw_adj = adj_map.get(str(p_idx))
            adj = _bridge.normalizar_ajuste_pagina(raw_adj) if raw_adj else None
            bw = float(p_meta["width_px_300"])
            bh = float(p_meta["height_px_300"])
            if adj and int(adj["rotation_deg"]) in (90, 270):
                bw, bh = bh, bw
            if adj:
                fw = max(
                    1e-4, 1.0 - float(adj["crop_left"]) - float(adj["crop_right"])
                )
                fh = max(
                    1e-4, 1.0 - float(adj["crop_top"]) - float(adj["crop_bottom"])
                )
                bw *= fw
                bh *= fh
            sizes[p_idx] = (max(1, int(round(bw))), max(1, int(round(bh))))
        return sizes

    def _extract_autofill_render_kwargs(
        self,
        render_options: dict[str, Any] | None,
    ) -> dict[str, Any]:
        opts = render_options if isinstance(render_options, dict) else {}
        defaults = _bridge.DEFAULT_PROJECT_STATE
        cor_hex = str(
            opts.get("cor_padrao") or opts.get("cor") or defaults["cor_padrao"]
        ).strip()
        espacamento = _validate_finite_float(
            opts.get("espacamento", defaults["espacamento"]),
            "espacamento",
            positive=True,
        )
        micro_raw = opts.get("micro_variacao", defaults["micro_variacao"])
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(defaults["micro_variacao"])
        else:
            micro_num = float(micro_raw)
            if not math.isfinite(micro_num):
                raise ValueError("micro_variacao invalido: informe um numero finito.")
            micro_variacao = max(0.0, min(1.0, micro_num))
        seed = _normalize_seed(opts.get("seed"), strict=True)
        figuras = (
            self._resolve_render_figures(opts) if opts.get("figures") else None
        )
        return {
            "cor_hex": cor_hex,
            "espacamento": espacamento,
            "ritmo_humano": bool(opts.get("ritmo_humano", False)),
            "micro_variacao": micro_variacao,
            "usar_latex": bool(opts.get("latex", defaults["latex"])),
            "centralizar_equacoes": bool(
                opts.get("centralizar_equacoes", defaults["centralizar_equacoes"])
            ),
            "seed": seed,
            "figuras": figuras,
        }

    def detect_pdf_acroform_regions(
        self,
        page_index: int | None = None,
    ) -> dict[str, Any]:
        """Extrai campos de texto AcroForm (/FT=/Tx) do PDF ativo de forma deterministica."""
        empty_payload = {
            "regions": [],
            "total_found": 0,
            "pages_with_fields": [],
            "has_acroform": False,
        }
        try:
            if page_index is not None and (
                isinstance(page_index, bool) or not isinstance(page_index, int)
            ):
                raise ValueError(
                    f"page_index invalido (esperado int ou None): {page_index!r}"
                )
            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(None)
                with self._state_lock:
                    meta = (
                        dict(self._pdf_region_doc_meta)
                        if isinstance(self._pdf_region_doc_meta, dict)
                        else None
                    )
                if meta and meta.get("path") == str(doc_path):
                    is_pdf = bool(meta.get("is_pdf", False))
                else:
                    is_pdf = doc_path.suffix.lower() == ".pdf"
                if not is_pdf:
                    return _ok(empty_payload)
                with self._track_operation(protected_paths=[doc_path]):
                    res = _bridge._resolve_lazy_export(
                        "extrair_campos_acroform_pdf"
                    )(doc_path, page_index=page_index)
            return _ok(
                {
                    "regions": list(res.get("regions") or []),
                    "total_found": int(res.get("total_found") or 0),
                    "pages_with_fields": list(res.get("pages_with_fields") or []),
                    "has_acroform": bool(res.get("has_acroform")),
                }
            )
        except Exception as exc:
            return _err(exc, empty_payload)

    def detectar_regioes_pdf_auto(
        self,
        documento_path: str | None = None,
        pages: list[int] | int | None = None,
        dpi: int = 150,
        include_acroform: bool = True,
        include_tables: bool = True,
        include_lines: bool = True,
    ) -> dict[str, Any]:
        """Detecta automaticamente regioes editaveis no PDF (AcroForm, tabelas, linhas)."""
        try:
            if isinstance(pages, bool):
                raise ValueError("Parametro 'pages' invalido.")
            if isinstance(pages, int):
                pages_arg: list[int] | None = [pages]
            elif pages is None:
                pages_arg = None
            elif isinstance(pages, (list, tuple)):
                pages_arg = list(pages)
            else:
                raise ValueError("Parametro 'pages' deve ser lista de inteiros ou null.")

            from handwrite.region_detect import detect_pdf_regions

            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(documento_path)
                with self._track_operation(protected_paths=[doc_path]):
                    result = detect_pdf_regions(
                        doc_path,
                        pages=pages_arg,
                        dpi=dpi,
                        include_acroform=bool(include_acroform),
                        include_tables=bool(include_tables),
                        include_lines=bool(include_lines),
                    )
            regions = list(result.get("regions") or [])
            regions_meta = dict(result.get("regions_meta") or {})
            counts_by_source: dict[str, int] = {
                "acroform": 0,
                "table_cell": 0,
                "ruled_lines": 0,
            }
            for reg in regions:
                kind = str(regions_meta.get(str(reg.get("id")), {}).get("kind") or "")
                if kind:
                    counts_by_source[kind] = counts_by_source.get(kind, 0) + 1

            return _ok(
                {
                    "regions": regions,
                    "count": len(regions),
                    "counts_by_source": counts_by_source,
                    "detected_pages": list(result.get("detected_pages") or []),
                    "regions_meta": regions_meta,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "regions": [],
                    "count": 0,
                    "counts_by_source": {},
                    "detected_pages": [],
                    "regions_meta": {},
                },
            )

    def preparar_mapa_ia_regioes(
        self,
        documento_path: str | None,
        regioes: list[dict[str, Any]],
        dpi: int = 150,
        abrir_pasta: bool = True,
    ) -> dict[str, Any]:
        """Gera PNGs anotados (Set-of-Mark), slots.json, template e prompt para IA."""
        try:
            if isinstance(dpi, bool) or not (36 <= int(dpi) <= 600):
                raise ValueError("dpi deve estar entre 36 e 600.")
            dpi_eff = int(dpi)

            regioes_norm = _bridge.normalizar_regioes(regioes)
            if not regioes_norm:
                raise ValueError("Nenhuma regiao informada para gerar o mapa de IA.")

            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(documento_path)
                with self._track_operation(protected_paths=[doc_path]):
                    doc_info = _bridge.inspecionar_documento_paginas(doc_path)
                    page_count = int(doc_info["page_count"])
                    for reg in regioes_norm:
                        p_idx = int(reg["page"])
                        if p_idx < 0 or p_idx >= page_count:
                            raise IndexError(
                                f"Pagina {p_idx} da regiao {reg['id']!r} fora do intervalo (total: {page_count})."
                            )

                    target_pages = sorted({int(r["page"]) for r in regioes_norm})
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    out_dir = (
                        Path(tempfile.gettempdir())
                        / "handwrite_ai"
                        / f"{_safe_ai_dir_stem(doc_path)}_{stamp}_{uuid.uuid4().hex[:6]}"
                    )
                    annotated_dir = out_dir / "annotated"
                    out_dir.mkdir(parents=True, exist_ok=True)

                    slots_payload = {
                        "pdf_path": str(doc_path),
                        "name": str(doc_info["name"]),
                        "page_count": page_count,
                        "detected_pages": target_pages,
                        "dpi": dpi_eff,
                        "regions": regioes_norm,
                    }
                    slots_path = out_dir / "slots.json"
                    atomic_write_json(slots_path, slots_payload)

                    ids = [str(r["id"]) for r in regioes_norm]
                    template_path = out_dir / "answers_template.json"
                    atomic_write_json(template_path, {reg_id: "" for reg_id in ids})

                    from handwrite.region_detect import render_annotated_pages

                    render_regions = [{**r, "label": str(r["id"])} for r in regioes_norm]
                    annotated_paths = render_annotated_pages(
                        doc_path,
                        render_regions,
                        annotated_dir,
                        dpi=dpi_eff,
                        pages=target_pages,
                    )

            with self._state_lock:
                self._session_output_dirs.add(out_dir.resolve())

            prompt_text = _build_autofill_prompt_text(
                str(doc_info["name"]),
                regioes_norm,
                [p.name for p in annotated_paths],
            )

            opened = False
            if abrir_pasta:
                try:
                    _abrir_pasta_no_sistema(annotated_dir)
                    opened = True
                except OSError:
                    opened = False

            return _ok(
                {
                    "out_dir": str(out_dir),
                    "annotated_dir": str(annotated_dir),
                    "slots_path": str(slots_path),
                    "template_path": str(template_path),
                    "images": [str(p) for p in annotated_paths],
                    "prompt_text": prompt_text,
                    "ids": ids,
                    "opened": opened,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "out_dir": None,
                    "annotated_dir": None,
                    "slots_path": None,
                    "template_path": None,
                    "images": [],
                    "prompt_text": "",
                    "ids": [],
                    "opened": False,
                },
            )

    def aplicar_respostas_json_regioes(
        self,
        documento_path: str | None,
        regioes: list[dict[str, Any]],
        answers_raw: str | dict[str, Any],
        perfil_path: str | None = None,
        auto_fit: bool = True,
        page_adjustments: dict[str, Any] | None = None,
        render_options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Injeta respostas JSON nas regioes por ID e opcionalmente roda auto-fit em lote."""
        try:
            answers_map = _parse_answers_json_raw(answers_raw)
            if documento_path is not None and str(documento_path).strip():
                reject_unc_path(documento_path, "Caminho do documento")

            regioes_norm = _bridge.normalizar_regioes(regioes)
            reg_by_id = {str(r["id"]): r for r in regioes_norm}
            label_counts: dict[str, int] = {}
            label_to_reg: dict[str, dict[str, Any]] = {}
            for r in regioes_norm:
                lbl = str(r.get("label") or "")
                if lbl:
                    label_counts[lbl] = label_counts.get(lbl, 0) + 1
                    label_to_reg[lbl] = r

            matched_ids: set[str] = set()
            ignored_ids: list[str] = []
            for key, text_val in answers_map.items():
                if key in reg_by_id:
                    target = reg_by_id[key]
                elif key in label_to_reg and label_counts.get(key) == 1:
                    target = label_to_reg[key]
                else:
                    ignored_ids.append(key)
                    continue
                target["text"] = text_val
                matched_ids.add(str(target["id"]))

            scales: dict[str, float] = {}
            overflow_ids: list[str] = []
            if auto_fit and matched_ids:
                profile_dir = self._resolve_pdf_regions_profile_dir(
                    perfil_path, allow_default=False
                )
                if profile_dir is not None:
                    target_regions = [
                        r
                        for r in regioes_norm
                        if str(r["id"]) in matched_ids and str(r.get("text") or "").strip()
                    ]
                    if target_regions:
                        with self._pdf_doc_mutation_lock:
                            doc_path = self._resolve_pdf_regions_doc_path(documento_path)
                            with self._track_operation(protected_paths=[doc_path]):
                                page_sizes_300 = self._compute_pdf_page_sizes_300(
                                    doc_path, page_adjustments, render_options
                                )
                                fit_kwargs = self._extract_autofill_render_kwargs(render_options)
                                from handwrite.renderer_pdf_regions import (
                                    calcular_escalas_auto_ajuste_lote,
                                )

                                with warnings.catch_warnings():
                                    warnings.simplefilter("ignore", UserWarning)
                                    scales, overflow_ids = calcular_escalas_auto_ajuste_lote(
                                        target_regions,
                                        page_sizes_300,
                                        profile_dir,
                                        **fit_kwargs,
                                    )
                        for r in regioes_norm:
                            rid = str(r["id"])
                            if rid in scales:
                                r["escala"] = scales[rid]

            return _ok(
                {
                    "regions": regioes_norm,
                    "matched_count": len(matched_ids),
                    "ignored_ids": ignored_ids,
                    "overflow_ids": overflow_ids,
                    "scales": scales,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "regions": [],
                    "matched_count": 0,
                    "ignored_ids": [],
                    "overflow_ids": [],
                    "scales": {},
                },
            )

    def auto_ajustar_todas_regioes(
        self,
        documento_path: str | None,
        regioes: list[dict[str, Any]],
        perfil_path: str | None = None,
        page_adjustments: dict[str, Any] | None = None,
        render_options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Executa auto-fit de escala em lote em todas as regioes com texto."""
        try:
            doc_path = self._resolve_pdf_regions_doc_path(documento_path)
            regioes_norm = _bridge.normalizar_regioes(regioes)
            profile_dir = self._resolve_pdf_regions_profile_dir(
                perfil_path, allow_default=True
            )
            assert profile_dir is not None

            target_regions = [
                r for r in regioes_norm if str(r.get("text") or "").strip()
            ]
            if not target_regions:
                return _ok(
                    {
                        "regions": regioes_norm,
                        "adjusted_count": 0,
                        "overflow_ids": [],
                        "scales": {},
                    }
                )

            with self._pdf_doc_mutation_lock:
                doc_path = self._resolve_pdf_regions_doc_path(documento_path)
                with self._track_operation(protected_paths=[doc_path]):
                    page_sizes_300 = self._compute_pdf_page_sizes_300(
                        doc_path, page_adjustments, render_options
                    )
                    fit_kwargs = self._extract_autofill_render_kwargs(render_options)
                    from handwrite.renderer_pdf_regions import (
                        calcular_escalas_auto_ajuste_lote,
                    )

                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        scales, overflow_ids = calcular_escalas_auto_ajuste_lote(
                            target_regions,
                            page_sizes_300,
                            profile_dir,
                            **fit_kwargs,
                        )
            for r in regioes_norm:
                rid = str(r["id"])
                if rid in scales:
                    r["escala"] = scales[rid]

            return _ok(
                {
                    "regions": regioes_norm,
                    "adjusted_count": len(scales),
                    "overflow_ids": overflow_ids,
                    "scales": scales,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "regions": [],
                    "adjusted_count": 0,
                    "overflow_ids": [],
                    "scales": {},
                },
            )

    def carregar_respostas_json_arquivo(
        self,
        path: str | None = None,
    ) -> dict[str, Any]:
        """Carrega texto de um arquivo .json local para preencher o modal de respostas."""
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "open",
                        allow_multiple=False,
                        file_types=("Arquivos JSON (*.json)", "Todos (*.*)"),
                        directory=str(self._base_dir),
                    )
                    origem_str = _extract_single_path(escolhido)
                    if not origem_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "path": None,
                            "name": None,
                            "content": "",
                        }
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "path": None,
                        "name": None,
                        "content": "",
                    }

            safe_path = reject_unc_path(origem_str, "Arquivo JSON de respostas")
            cand = Path(safe_path)
            if not cand.is_file():
                raise FileNotFoundError(f"Arquivo nao encontrado: {cand}")
            if cand.suffix.lower() != ".json":
                raise ValueError(
                    f"Extensao invalida ({cand.suffix or 'sem extensao'}): selecione um arquivo .json."
                )
            fsize = cand.stat().st_size
            if fsize <= 0:
                raise ValueError(f"Arquivo JSON vazio: {cand.name}")
            if fsize > _AUTOFILL_JSON_MAX_BYTES:
                raise ValueError("Arquivo JSON excede o limite de 5 MB.")

            content = cand.read_text(encoding="utf-8-sig")
            return _ok(
                {
                    "path": str(cand.resolve()),
                    "name": cand.name,
                    "content": content,
                }
            )
        except Exception as exc:
            return _err(exc, {"path": None, "name": None, "content": ""})
