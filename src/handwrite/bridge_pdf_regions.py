"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

from handwrite.bridge import (
    Any,
    DEFAULT_PROJECT_STATE,
    DOCUMENT_DEFAULT_PREVIEW_DPI,
    DOCUMENT_EXPORT_DPI,
    PDF_DOCUMENT_EMBED_MAX_BYTES,
    Path,
    _err,
    _extract_single_path,
    _normalize_seed,
    _ok,
    _sanitize_dropped_filename,
    _validate_finite_float,
    base64,
    inspecionar_documento_paginas,
    is_unc_path,
    math,
    normalizar_regioes,
    rasterizar_pagina_documento,
    reject_unc_path,
    renderizar_lista_pdf_regioes,
    renderizar_texto,
    shutil,
    time,
    warnings,
)


class BridgePdfRegionsMixin:
    def _reset_pdf_region_session(self, *, clear_temp_batches: bool = True) -> None:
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
        with self._state_lock:
            current_path = self._pdf_region_doc_path
        if current_path is not None and current_path.is_file():
            return current_path
        raise FileNotFoundError("Nenhum PDF ou imagem de lista carregado.")

    def _build_pdf_document_state_for_save(self, raw_doc: Any) -> dict[str, Any] | None:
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
                inspected = inspecionar_documento_paginas(doc_path)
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
                and doc_path.stat().st_size <= PDF_DOCUMENT_EMBED_MAX_BYTES
            ):
                payload["data_b64"] = base64.b64encode(doc_path.read_bytes()).decode(
                    "ascii"
                )
            return payload

        return base_meta

    def _hydrate_pdf_document_from_project(
        self, state: dict[str, Any]
    ) -> dict[str, Any] | None:
        if state.get("mode") != "pdf_regions":
            self._reset_pdf_region_session(clear_temp_batches=True)
            return None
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
        info = inspecionar_documento_paginas(doc_path)
        img, _, _ = rasterizar_pagina_documento(
            doc_path,
            page_index=0,
            dpi=DOCUMENT_DEFAULT_PREVIEW_DPI,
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
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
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
            return self._load_pdf_regions_document_internal(
                doc_path, allow_auto_embed=True
            )
        except Exception as exc:
            return _err(exc, {"document": None, "page_image": None})

    def load_pdf_regions_document_base64(
        self,
        filename: str,
        content_b64: str,
    ) -> dict[str, Any]:
        """Recebe PDF/imagem em base64 (drag-and-drop), valida em temp e substitui lote anterior."""
        new_batch_dir: Path | None = None
        try:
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
                self._drop_batches_by_kind["pdf_list"] = [new_batch_dir]
            for prev_dir in prev_dirs:
                shutil.rmtree(prev_dir, ignore_errors=True)
            return loaded
        except Exception as exc:
            if new_batch_dir is not None:
                with self._state_lock:
                    tracked = self._drop_batches_by_kind.get("pdf_list", [])
                    self._drop_batches_by_kind["pdf_list"] = [
                        d for d in tracked if d != new_batch_dir
                    ]
                shutil.rmtree(new_batch_dir, ignore_errors=True)
            return _err(exc, {"document": None, "page_image": None})

    def get_pdf_regions_page(
        self,
        page_index: int = 0,
        dpi: int = DOCUMENT_DEFAULT_PREVIEW_DPI,
        path: str | None = None,
    ) -> dict[str, Any]:
        """Retorna imagem base (sem texto manuscrito) de uma pagina especifica."""
        try:
            doc_path = self._resolve_pdf_regions_doc_path(path)
            info = inspecionar_documento_paginas(doc_path)
            img, _, _ = rasterizar_pagina_documento(
                doc_path,
                page_index=int(page_index),
                dpi=int(dpi),
            )
            try:
                data_url, out_w, out_h = self._encode_preview_image(img)
            finally:
                img.close()
            return _ok(
                {
                    "page_index": int(page_index),
                    "page_count": int(info["page_count"]),
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                }
            )
        except Exception as exc:
            return _err(exc, {"page_image": None})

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
            or DEFAULT_PROJECT_STATE["cor_padrao"]
        ).strip()
        regioes = normalizar_regioes(payload.get("regions"))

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
            payload.get("escala", DEFAULT_PROJECT_STATE["escala"]),
            "escala",
            positive=True,
        )
        espacamento = _validate_finite_float(
            payload.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"]),
            "espacamento",
            positive=True,
        )

        micro_raw = payload.get(
            "micro_variacao", DEFAULT_PROJECT_STATE["micro_variacao"]
        )
        if micro_raw is None or isinstance(micro_raw, bool):
            micro_variacao = float(DEFAULT_PROJECT_STATE["micro_variacao"])
        else:
            micro_num = float(micro_raw)
            if not math.isfinite(micro_num):
                raise ValueError("micro_variacao invalido: informe um numero finito.")
            micro_variacao = max(0.0, min(1.0, micro_num))

        return {
            "documento": doc_path,
            "regioes": regioes,
            "dir_glifos": glifos_dir,
            "cor_hex": cor_hex,
            "escala": escala,
            "espacamento": espacamento,
            "ritmo_humano": bool(
                payload.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
            ),
            "micro_variacao": micro_variacao,
            "usar_latex": bool(payload.get("latex", DEFAULT_PROJECT_STATE["latex"])),
            "modo_escaneado": bool(
                payload.get("modo_escaneado", DEFAULT_PROJECT_STATE["modo_escaneado"])
            ),
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    DEFAULT_PROJECT_STATE["centralizar_equacoes"],
                )
            ),
            "seed": seed,
            "figuras": self._resolve_render_figures(payload),
        }

    def render_pdf_regions_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Renderiza previa de uma unica pagina com as regioes manuscritas compostas."""
        t0 = time.perf_counter()
        try:
            params = self._parse_pdf_regions_render_payload(payload)
            page_index = int(payload.get("page_index", 0))
            dpi = int(payload.get("dpi", DOCUMENT_DEFAULT_PREVIEW_DPI))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_lista_pdf_regioes(
                    **params,
                    dpi=dpi,
                    page_index=page_index,
                    saida_pdf=None,
                )
            img = res["pages"][0]
            try:
                data_url, out_w, out_h = self._encode_preview_image(img)
            finally:
                img.close()

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "page_index": page_index,
                    "page_count": int(res["page_count"]),
                    "page_image": data_url,
                    "image_width": out_w,
                    "image_height": out_h,
                    "regions_meta": list(res["regions_meta"]),
                    "overflow_ids": list(res["overflow_ids"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "page_image": None,
                    "regions_meta": [],
                    "overflow_ids": [],
                    "ausentes": [],
                    "elapsed_ms": elapsed_ms,
                },
            )

    def export_pdf_regions(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta todas as paginas do PDF preenchido por regioes em 300 DPI."""
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename="lista_preenchida.pdf",
                        directory=str(self._base_dir / "saida"),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "pdf": None,
                            "num_pages": 0,
                            "overflow_ids": [],
                            "regions_meta": [],
                            "ausentes": [],
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            destino_str = reject_unc_path(destino_str, "Caminho de exportacao")
            destino_path = Path(destino_str)
            if destino_path.suffix.lower() != ".pdf":
                destino_path = destino_path.with_name(f"{destino_path.name}.pdf")

            params = self._parse_pdf_regions_render_payload(payload)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_lista_pdf_regioes(
                    **params,
                    dpi=DOCUMENT_EXPORT_DPI,
                    page_index=None,
                    saida_pdf=destino_path,
                    retornar_paginas=False,
                )
            for pg_img in res.get("pages", ()):
                pg_img.close()
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)

            return _ok(
                {
                    "pdf": str(res["pdf"]),
                    "pngs": [],
                    "num_pages": int(res["page_count"]),
                    "overflow_ids": list(res["overflow_ids"]),
                    "regions_meta": list(res["regions_meta"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "pdf": None,
                    "pngs": [],
                    "num_pages": 0,
                    "overflow_ids": [],
                    "regions_meta": [],
                    "ausentes": [],
                },
            )

    def export_pdf(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta PDF 300 DPI via renderizar_texto (ou por regioes quando mode='pdf_regions')."""
        if isinstance(payload, dict) and payload.get("mode") == "pdf_regions":
            return self.export_pdf_regions(payload, output_path=output_path)
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename="documento.pdf",
                        directory=str(self._base_dir / "saida"),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "pdf": None,
                            "pngs": [],
                            "num_pages": 0,
                            "ausentes": [],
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

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_texto(
                    texto_path=None,
                    saida_path=destino_path,
                    segmentos=segmentos_arg,
                    **params,
                )
            with self._state_lock:
                self._session_output_dirs.add(Path(res["pdf"]).resolve().parent)

            return _ok(
                {
                    "pdf": str(res["pdf"]),
                    "pngs": list(res["pngs"]),
                    "num_pages": int(res["num_paginas"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "pdf": None,
                    "pngs": [],
                    "num_pages": 0,
                    "ausentes": [],
                },
            )
