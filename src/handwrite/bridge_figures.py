"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

from handwrite.bridge import (
    Any,
    DROP_IMAGE_EXTS,
    DROP_MAX_FILE_BYTES,
    Image,
    Path,
    _decode_dropped_base64,
    _err,
    _extract_single_path,
    _ok,
    _sanitize_dropped_filename,
    base64,
    io,
    reject_unc_path,
)

import handwrite.bridge as _bridge


class BridgeFiguresMixin:
    def _next_figure_id(self) -> str:
        with self._state_lock:
            idx = 1
            while f"fig{idx}" in self._figures:
                idx += 1
            return f"fig{idx}"

    @staticmethod
    def _make_figure_thumb(img: Image.Image) -> str:
        if img.mode in ("RGBA", "LA") or (
            img.mode == "P" and "transparency" in img.info
        ):
            rgba = img.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            thumb = Image.alpha_composite(bg, rgba).convert("RGB")
            rgba.close()
            bg.close()
        else:
            thumb = img.convert("RGB")
        try:
            thumb.thumbnail((120, 120), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            thumb.save(buf, format="PNG", optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/png;base64,{b64}"
        finally:
            thumb.close()

    @staticmethod
    def _figure_meta(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(entry["id"]),
            "name": str(entry["name"]),
            "mime": str(entry["mime"]),
            "width": int(entry["width"]),
            "height": int(entry["height"]),
            "thumb_data_url": str(entry.get("thumb_data_url") or ""),
        }

    def _list_figures_meta(self) -> list[dict[str, Any]]:
        with self._state_lock:
            return [self._figure_meta(entry) for entry in self._figures.values()]

    def _build_figure_entry(
        self,
        raw_bytes: bytes,
        filename: str,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        safe_name = _sanitize_dropped_filename(filename)
        ext = Path(safe_name).suffix.lower()
        if ext not in DROP_IMAGE_EXTS:
            raise ValueError(
                f"Extensao de figura nao suportada ({ext or 'sem extensao'}): {safe_name}"
            )
        has_explicit_id = figure_id is not None and str(figure_id).strip() != ""
        with self._state_lock:
            fig_id = (
                _bridge.validate_figure_id(figure_id)
                if has_explicit_id
                else self._next_figure_id()
            )
            if (
                fig_id not in self._figures
                and len(self._figures) >= _bridge.MAX_PROJECT_FIGURES
            ):
                raise ValueError(
                    f"Limite maximo de {_bridge.MAX_PROJECT_FIGURES} figuras por projeto atingido."
                )
        img, mime = _bridge.open_validated_figure_bytes(
            raw_bytes, max_bytes=DROP_MAX_FILE_BYTES
        )
        try:
            width, height = img.size
            thumb_url = self._make_figure_thumb(img)
        finally:
            img.close()
        return {
            "id": fig_id,
            "name": safe_name,
            "mime": mime,
            "width": int(width),
            "height": int(height),
            "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
            "thumb_data_url": thumb_url,
        }

    def _commit_figure_entry(
        self,
        entry: dict[str, Any],
        *,
        explicit_id: bool = False,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with self._state_lock:
            fig_id = str(entry["id"])
            if not explicit_id and fig_id in self._figures:
                fig_id = self._next_figure_id()
                entry["id"] = fig_id
            if (
                fig_id not in self._figures
                and len(self._figures) >= _bridge.MAX_PROJECT_FIGURES
            ):
                raise ValueError(
                    f"Limite maximo de {_bridge.MAX_PROJECT_FIGURES} figuras por projeto atingido."
                )
            self._figures[fig_id] = entry
            return self._figure_meta(entry), [
                self._figure_meta(item) for item in self._figures.values()
            ]

    def _register_imported_figure_bytes(
        self,
        raw_bytes: bytes,
        filename: str,
        mime_hint: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Registra bytes de figura extraidos de documento (.docx) gerando ID unico."""
        mime_to_ext = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/webp": ".webp",
            "image/bmp": ".bmp",
            "image/tiff": ".tiff",
        }
        safe_name = _sanitize_dropped_filename(filename or "figure.png")
        ext = Path(safe_name).suffix.lower()
        if ext not in DROP_IMAGE_EXTS:
            fallback_ext = mime_to_ext.get(str(mime_hint or "").strip().lower(), ".png")
            stem = Path(safe_name).stem or "figure"
            safe_name = f"{stem}{fallback_ext}"
        entry = self._build_figure_entry(raw_bytes, safe_name, figure_id=None)
        return self._commit_figure_entry(entry, explicit_id=False)

    def _prepare_session_figures(self, raw_figures: Any) -> dict[str, dict[str, Any]]:
        novas: dict[str, dict[str, Any]] = {}
        total_bytes = 0
        if isinstance(raw_figures, list):
            for entry in raw_figures:
                if not isinstance(entry, dict):
                    continue
                fig_id = _bridge.validate_figure_id(str(entry.get("id") or ""))
                b64 = str(entry.get("data_b64") or entry.get("content_b64") or "")
                raw_bytes = _bridge.decode_figure_base64(
                    b64, max_bytes=DROP_MAX_FILE_BYTES
                )
                total_bytes += len(raw_bytes)
                if total_bytes > _bridge.MAX_PROJECT_FIGURES_TOTAL_BYTES:
                    max_mb = max(
                        1, _bridge.MAX_PROJECT_FIGURES_TOTAL_BYTES // (1024 * 1024)
                    )
                    raise ValueError(
                        f"Tamanho total das figuras embutidas excede o limite de {max_mb} MB."
                    )
                img, mime = _bridge.open_validated_figure_bytes(
                    raw_bytes, max_bytes=DROP_MAX_FILE_BYTES
                )
                try:
                    width, height = img.size
                    thumb_url = self._make_figure_thumb(img)
                finally:
                    img.close()
                novas[fig_id] = {
                    "id": fig_id,
                    "name": str(entry.get("name") or fig_id),
                    "mime": mime,
                    "width": int(width),
                    "height": int(height),
                    "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
                    "thumb_data_url": thumb_url,
                }
        return novas

    def _set_session_figures(self, raw_figures: Any) -> None:
        novas = self._prepare_session_figures(raw_figures)
        with self._state_lock:
            self._figures = novas

    def _resolve_render_figures(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._state_lock:
            merged: dict[str, Any] = dict(self._figures)
        raw = payload.get("figures")
        if raw is None:
            raw = payload.get("figuras")
        if not raw:
            return merged
        if isinstance(raw, dict):
            for raw_id, value in raw.items():
                safe_id = _bridge.validate_figure_id(str(raw_id))
                if isinstance(value, dict) and not (
                    value.get("data_b64") or value.get("content_b64")
                ):
                    continue
                merged[safe_id] = value
        elif isinstance(raw, (list, tuple)):
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                safe_id = _bridge.validate_figure_id(str(entry.get("id") or ""))
                if not (entry.get("data_b64") or entry.get("content_b64")):
                    continue
                merged[safe_id] = entry
        else:
            raise ValueError("'figures' deve ser uma lista ou dicionario.")
        return merged

    def pick_figure_file(self) -> dict[str, Any]:
        """Abre dialogo nativo para selecionar imagem de figura."""
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("Imagens (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)",),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def attach_figure(
        self,
        path: str | None = None,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        """Anexa uma figura via caminho fornecido ou dialogo nativo do pywebview."""
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    pick = self.pick_figure_file()
                    if not pick.get("ok"):
                        return _err(
                            pick.get("error") or "Falha ao abrir dialogo.",
                            {"figure": None, "figures": self._list_figures_meta()},
                        )
                    if pick.get("cancelled") or not pick.get("path"):
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "figure": None,
                            "figures": self._list_figures_meta(),
                        }
                    origem_str = str(pick["path"])
                else:
                    return {
                        "ok": False,
                        "cancelled": True,
                        "error": None,
                        "figure": None,
                        "figures": self._list_figures_meta(),
                    }

            origem_str = reject_unc_path(origem_str, "Caminho de figura")
            src = Path(origem_str)
            if not src.is_file():
                raise FileNotFoundError(f"Arquivo de figura nao encontrado: {src}")
            if src.suffix.lower() not in DROP_IMAGE_EXTS:
                raise ValueError(
                    f"Extensao de figura nao suportada ({src.suffix or 'sem extensao'}): {src.name}"
                )
            if src.stat().st_size > DROP_MAX_FILE_BYTES:
                max_mb = max(1, DROP_MAX_FILE_BYTES // (1024 * 1024))
                raise ValueError(f"Figura excede o limite de {max_mb} MB.")

            entry = self._build_figure_entry(
                src.read_bytes(), src.name, figure_id=figure_id
            )
            explicit_id = figure_id is not None and str(figure_id).strip() != ""
            fig_meta, figs_meta = self._commit_figure_entry(
                entry, explicit_id=explicit_id
            )
            return _ok(
                {
                    "figure": fig_meta,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {"figure": None, "figures": self._list_figures_meta()},
                context="image",
            )

    def attach_figure_base64(
        self,
        filename: str,
        content_b64: str,
        figure_id: str | None = None,
    ) -> dict[str, Any]:
        """Anexa figura enviada em base64 (drag-and-drop fallback / integracao)."""
        try:
            raw = _decode_dropped_base64(content_b64, max_bytes=DROP_MAX_FILE_BYTES)
            entry = self._build_figure_entry(raw, filename, figure_id=figure_id)
            explicit_id = figure_id is not None and str(figure_id).strip() != ""
            fig_meta, figs_meta = self._commit_figure_entry(
                entry, explicit_id=explicit_id
            )
            return _ok(
                {
                    "figure": fig_meta,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {"figure": None, "figures": self._list_figures_meta()},
                context="image",
            )

    def list_figures(self) -> dict[str, Any]:
        """Lista metadados e miniaturas das figuras anexadas na sessao."""
        try:
            return _ok({"figures": self._list_figures_meta()})
        except Exception as exc:
            return _err(exc, {"figures": []})

    def remove_figure(self, figure_id: str) -> dict[str, Any]:
        """Remove uma figura anexada pelo seu ID seguro."""
        try:
            safe_id = _bridge.validate_figure_id(figure_id)
            with self._state_lock:
                removed = self._figures.pop(safe_id, None) is not None
                figs_meta = [
                    self._figure_meta(entry) for entry in self._figures.values()
                ]
            return _ok(
                {
                    "removed": removed,
                    "id": safe_id,
                    "figures": figs_meta,
                }
            )
        except Exception as exc:
            return _err(exc, {"removed": False, "figures": self._list_figures_meta()})
