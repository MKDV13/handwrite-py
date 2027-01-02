"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

import os
import stat

from handwrite.bridge import (
    Any,
    DROP_MAX_FILES,
    DROP_ORPHAN_MAX_AGE_S,
    DROP_PROJECT_EXTS,
    Path,
    _ACTIVE_DROP_TEMP_DIRS,
    _ACTIVE_DROP_TEMP_DIRS_LOCK,
    _allowed_exts_for_drop_kind,
    _cleanup_temp_dir_path,
    _decode_dropped_base64,
    _err,
    _ok,
    _sanitize_batch_id,
    _sanitize_dropped_filename,
    atexit,
    contextlib,
    hashlib,
    is_unc_path,
    json,
    shutil,
    tempfile,
    time,
    uuid,
    weakref,
)

import handwrite.bridge as _bridge


DROPPED_PAPERS_MAX_FILES = 30
DROPPED_PAPERS_MAX_BYTES = 200 * 1024 * 1024


class BridgeDropsMixin:
    def _set_native_drop_enabled(self, enabled: bool) -> None:
        """Define se o hook nativo de pywebviewFullPath esta ativo na janela."""
        self._native_drop_enabled = bool(enabled)

    def _handle_native_drop_event(self, event: dict[str, Any]) -> None:
        """Recebe evento drop do pywebview DOM e encaminha caminhos reais ao frontend."""
        if not isinstance(event, dict):
            return
        dt = event.get("dataTransfer")
        if not isinstance(dt, dict):
            return
        files = dt.get("files")
        if not isinstance(files, list):
            return
        paths = [
            str(item["pywebviewFullPath"])
            for item in files
            if isinstance(item, dict) and item.get("pywebviewFullPath")
        ]
        if not paths:
            return
        win = self._get_active_window()
        if win is None:
            return
        try:
            win.evaluate_js(
                f"window.__handwriteOnNativeDrop && window.__handwriteOnNativeDrop({json.dumps(paths)})"
            )
        except Exception:
            pass

    def _ensure_dropped_papers_dir(self) -> Path:
        papers_dir = (self._base_dir / "dropped_papers").resolve()
        papers_dir.mkdir(parents=True, exist_ok=True)
        return papers_dir

    def _prune_dropped_papers(
        self,
        dropped_root: Path,
        protected_paths: set[Path] | None = None,
        max_files: int = DROPPED_PAPERS_MAX_FILES,
        max_bytes: int = DROPPED_PAPERS_MAX_BYTES,
    ) -> None:
        """Remove arquivos persistentes de drop menos recentes, preservando os ativos."""
        root = Path(dropped_root)
        protected: set[Path] = set()
        with self._state_lock:
            active_paths = set(getattr(self, "_active_dropped_paper_paths", set()))
            current_pdf = getattr(self, "_pdf_region_doc_path", None)
        protected.update(protected_paths or ())
        protected.update(active_paths)
        if current_pdf is not None:
            protected.add(Path(current_pdf))
        resolved_protected: set[Path] = set()
        for path in protected:
            try:
                resolved_protected.add(Path(path).resolve())
            except OSError:
                continue

        entries: list[tuple[int, int, Path]] = []

        def _ignore_walk_error(_error: OSError) -> None:
            return

        for directory, _subdirs, filenames in os.walk(
            root, onerror=_ignore_walk_error, followlinks=False
        ):
            for filename in filenames:
                path = Path(directory) / filename
                try:
                    info = os.stat(path, follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    entries.append((info.st_mtime_ns, info.st_size, path))

        entries.sort(key=lambda entry: (entry[0], entry[1], str(entry[2])))
        file_count = len(entries)
        total_bytes = sum(entry[1] for entry in entries)
        for _mtime_ns, size, path in entries:
            if file_count <= max_files and total_bytes <= max_bytes:
                break
            try:
                resolved_path = path.resolve()
            except OSError:
                continue
            if resolved_path in resolved_protected:
                continue
            try:
                path.unlink()
            except OSError:
                continue
            file_count -= 1
            total_bytes -= size

        try:
            shard_dirs = list(root.iterdir())
        except OSError:
            return
        for shard_dir in shard_dirs:
            try:
                if shard_dir.is_symlink() or not shard_dir.is_dir():
                    continue
                if not any(shard_dir.iterdir()):
                    shard_dir.rmdir()
            except OSError:
                continue

    def _cleanup_orphaned_drop_temp_dirs(
        self,
        *,
        max_age_seconds: float = DROP_ORPHAN_MAX_AGE_S,
        temp_root: Path | None = None,
    ) -> int:
        root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
        if not root.is_dir():
            return 0
        now = time.time()
        with self._state_lock:
            cur_tmp = self._drop_temp_dir
        current_dir = str(cur_tmp.resolve()) if cur_tmp is not None else None
        with _ACTIVE_DROP_TEMP_DIRS_LOCK:
            active_dirs_snap = set(_ACTIVE_DROP_TEMP_DIRS)
        removed = 0
        try:
            entries = list(root.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not entry.name.startswith("handwrite_drop_"):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                resolved_str = str(entry.resolve())
                if resolved_str == current_dir or resolved_str in active_dirs_snap:
                    continue
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if (now - mtime) >= max_age_seconds:
                shutil.rmtree(entry, ignore_errors=True)
                if not entry.exists():
                    removed += 1
        return removed

    def _ensure_drop_temp_dir(self) -> Path:
        with self._state_lock:
            if self._drop_temp_dir is None or not self._drop_temp_dir.is_dir():
                tmp = Path(tempfile.mkdtemp(prefix="handwrite_drop_")).resolve()
                tmp_str = str(tmp)
                with _ACTIVE_DROP_TEMP_DIRS_LOCK:
                    _ACTIVE_DROP_TEMP_DIRS.add(tmp_str)

                def _atexit_cleanup(path_str: str = tmp_str) -> None:
                    _cleanup_temp_dir_path(path_str)

                def _finalize_cleanup(
                    path_str: str = tmp_str, cb: Any = _atexit_cleanup
                ) -> None:
                    atexit.unregister(cb)
                    _cleanup_temp_dir_path(path_str)

                atexit.register(_atexit_cleanup)
                self._drop_temp_dir = tmp
                self._drop_temp_atexit_cb = _atexit_cleanup
                self._drop_temp_finalizer = weakref.finalize(self, _finalize_cleanup)
            return self._drop_temp_dir

    def _cleanup_dropped_temp_files(self, *_args: Any) -> dict[str, Any]:
        """Remove diretorio temporario de drag-and-drop somente quando nao estiver em uso."""
        with self._state_lock:
            target = self._drop_temp_dir
            if target is not None and self._is_temp_path_protected(target):
                removable_batches: list[Path] = []
                for k, kind_batches in self._drop_batches_by_kind.items():
                    kept: list[Path] = []
                    for bdir in kind_batches:
                        if self._is_temp_path_protected(bdir):
                            kept.append(bdir)
                        else:
                            removable_batches.append(bdir)
                    self._drop_batches_by_kind[k] = kept
                for bdir in removable_batches:
                    shutil.rmtree(bdir, ignore_errors=True)
                return _ok({"cleaned": False, "deferred": True})

            for kind_batches in self._drop_batches_by_kind.values():
                kind_batches.clear()
            self._drop_temp_dir = None
            finalizer = self._drop_temp_finalizer
            self._drop_temp_finalizer = None
            atexit_cb = self._drop_temp_atexit_cb
            self._drop_temp_atexit_cb = None
        if finalizer is not None:
            finalizer.detach()
        if atexit_cb is not None:
            atexit.unregister(atexit_cb)
        if target is not None:
            _cleanup_temp_dir_path(str(target))
        return _ok({"cleaned": True})

    def clear_dropped_temp_files(self, kind: str | None = None) -> dict[str, Any]:
        """Remove subpastas batch_* rastreadas que nao estejam protegidas por operacao ativa."""
        try:
            dirs_to_remove: list[Path] = []
            with self._state_lock:
                if kind is None:
                    kinds_to_clear = list(self._drop_batches_by_kind.keys())
                else:
                    kind_norm, _ = _allowed_exts_for_drop_kind(kind)
                    kinds_to_clear = (
                        [kind_norm] if kind_norm in self._drop_batches_by_kind else []
                    )

                for k in kinds_to_clear:
                    kept: list[Path] = []
                    for batch_dir in self._drop_batches_by_kind[k]:
                        if self._is_temp_path_protected(batch_dir):
                            kept.append(batch_dir)
                        else:
                            dirs_to_remove.append(batch_dir)
                    self._drop_batches_by_kind[k] = kept

            for batch_dir in dirs_to_remove:
                shutil.rmtree(batch_dir, ignore_errors=True)
            return _ok({"cleaned": True, "kind": kind})
        except Exception as exc:
            return _err(exc, {"cleaned": False, "kind": kind})

    def receive_dropped_project(
        self, filename: str, content_b64: str
    ) -> dict[str, Any]:
        """Carrega projeto .hwpy enviado em base64 (fallback WebView2 sem File.path)."""
        try:
            safe_name = _sanitize_dropped_filename(filename)
            if Path(safe_name).suffix.lower() not in DROP_PROJECT_EXTS:
                return _err(
                    f"Extensao nao suportada para projeto: {safe_name}",
                    {"state": None},
                    code="project_invalid",
                )
            raw = _decode_dropped_base64(content_b64)
            with self._track_operation():
                with tempfile.TemporaryDirectory(prefix="handwrite_drop_proj_") as tmp_dir:
                    tmp_file = Path(tmp_dir) / safe_name
                    tmp_file.write_bytes(raw)
                    state = _bridge.load_project(tmp_file)

                raw_profile = str(state.get("profile") or "").strip()
                prepared_figures = self._prepare_session_figures(state.get("figures", []))
                pdf_doc_info = self._hydrate_pdf_document_from_project(state)
                with self._state_lock:
                    self._figures = prepared_figures
            matched = (
                self._match_available_profile(raw_profile) if raw_profile else None
            )
            return _ok(
                {
                    "path": None,
                    "display_name": safe_name,
                    "state": state,
                    "figures_meta": self._list_figures_meta(),
                    "pdf_document_info": pdf_doc_info,
                    "resolved_profile": matched["caminho"] if matched else None,
                    "resolved_profile_id": matched["id"] if matched else None,
                    "profile_missing": bool(raw_profile and matched is None),
                }
            )
        except Exception as exc:
            return _err(exc, {"state": None}, context="project")

    def receive_dropped_files(
        self,
        files: list[dict[str, Any]],
        kind: str = "scan",
        batch_id: str | None = None,
        replace_existing: bool | None = None,
    ) -> dict[str, Any]:
        """Recebe arquivos em base64 e grava em diretorio gerenciado (persistente para paper)."""
        batch_dir: Path | None = None
        created_batch_dir = False
        created_files: list[Path] = []
        paper_paths: set[Path] = set()
        try:
            kind_norm, allowed_exts = _allowed_exts_for_drop_kind(kind)
            if kind_norm == "project":
                raise ValueError("Use receive_dropped_project para arquivos .hwpy.")
            if not isinstance(files, list) or not (1 <= len(files) <= DROP_MAX_FILES):
                raise ValueError(
                    f"Envie entre 1 e {DROP_MAX_FILES} arquivos por operacao."
                )

            if kind_norm != "paper":
                clean_batch_id = _sanitize_batch_id(batch_id)
                batch_name = (
                    f"batch_{clean_batch_id}"
                    if clean_batch_id
                    else f"batch_{uuid.uuid4().hex[:10]}"
                )
                batch_dir = self._ensure_drop_temp_dir() / batch_name
                created_batch_dir = not batch_dir.exists()
                batch_dir.mkdir(parents=True, exist_ok=True)

            with self._track_operation(
                protected_paths=[batch_dir] if batch_dir is not None else None
            ):
                staged_paths: list[str] = []
                for idx, item in enumerate(files):
                    if not isinstance(item, dict):
                        raise ValueError("Item de arquivo invalido.")
                    raw_name = item.get("name")
                    b64 = (
                        item.get("data_b64") or item.get("content_b64") or item.get("data")
                    )
                    safe_name = _sanitize_dropped_filename(raw_name)
                    ext = Path(safe_name).suffix.lower()
                    if ext not in allowed_exts:
                        raise ValueError(
                            f"Extensao nao suportada ({ext or 'sem extensao'}): {safe_name}"
                        )
                    raw = _decode_dropped_base64(b64)
                    if kind_norm == "layout":
                        try:
                            parsed = json.loads(raw.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            raise ValueError(f"Arquivo JSON invalido: {safe_name}") from exc
                        if not isinstance(parsed, dict):
                            raise ValueError(
                                f"Arquivo de layout deve conter um objeto JSON: {safe_name}"
                            )

                    if kind_norm == "paper":
                        papers_dir = self._ensure_dropped_papers_dir()
                        digest = hashlib.sha256(raw).hexdigest()[:12]
                        dest_dir = papers_dir / digest
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        dest_path = dest_dir / safe_name
                        if not dest_path.exists():
                            dest_path.write_bytes(raw)
                            created_files.append(dest_path)
                        os.utime(dest_path, None)
                        paper_paths.add(dest_path)
                    else:
                        assert batch_dir is not None
                        dest_path = batch_dir / safe_name
                        if dest_path.exists():
                            dup_idx = idx
                            while True:
                                dup_dir = batch_dir / f"dup_{dup_idx}"
                                cand = dup_dir / safe_name
                                if not cand.exists():
                                    dup_dir.mkdir(parents=True, exist_ok=True)
                                    dest_path = cand
                                    break
                                dup_idx += 1
                        dest_path.write_bytes(raw)
                        created_files.append(dest_path)

                    staged_paths.append(str(dest_path))

            prev_dirs_to_remove: list[Path] = []
            if batch_dir is not None:
                with self._state_lock:
                    if kind_norm in self._drop_batches_by_kind:
                        tracked = self._drop_batches_by_kind[kind_norm]
                        if batch_dir not in tracked:
                            tracked.append(batch_dir)
                        should_replace = (
                            (kind_norm in ("layout", "document"))
                            if replace_existing is None
                            else bool(replace_existing)
                        )
                        if should_replace:
                            kept_dirs: list[Path] = []
                            for prev_dir in tracked:
                                if prev_dir == batch_dir or self._is_temp_path_protected(
                                    prev_dir
                                ):
                                    kept_dirs.append(prev_dir)
                                else:
                                    prev_dirs_to_remove.append(prev_dir)
                            self._drop_batches_by_kind[kind_norm] = kept_dirs
            for prev_dir in prev_dirs_to_remove:
                shutil.rmtree(prev_dir, ignore_errors=True)

            if kind_norm == "paper":
                with self._state_lock:
                    self._active_dropped_paper_paths = set(paper_paths)
                    protected_paths = set(self._active_dropped_paper_paths)
                self._prune_dropped_papers(
                    papers_dir,
                    protected_paths=protected_paths,
                    max_files=DROPPED_PAPERS_MAX_FILES,
                    max_bytes=DROPPED_PAPERS_MAX_BYTES,
                )

            return _ok(
                {
                    "kind": kind_norm,
                    "files": staged_paths,
                    "path": staged_paths[0] if staged_paths else None,
                }
            )
        except Exception as exc:
            if created_batch_dir and batch_dir is not None:
                shutil.rmtree(batch_dir, ignore_errors=True)
            else:
                for created in created_files:
                    with contextlib.suppress(OSError):
                        created.unlink()
            return _err(exc, {"files": [], "path": None})

    def validate_dropped_paths(self, paths: list[str], kind: str) -> dict[str, Any]:
        """Valida caminhos locais reais recebidos via evento nativo de drop."""
        try:
            kind_norm, allowed_exts = _allowed_exts_for_drop_kind(kind)
            if not isinstance(paths, list) or len(paths) == 0:
                raise ValueError("Nenhum caminho fornecido.")

            valid_paths: list[str] = []
            rejected: list[str] = []
            for raw_p in paths[:DROP_MAX_FILES]:
                raw_str = str(raw_p or "").strip()
                if not raw_str or is_unc_path(raw_str):
                    rejected.append(raw_str)
                    continue
                p = Path(raw_str)
                if not p.is_file() or p.suffix.lower() not in allowed_exts:
                    rejected.append(p.name or raw_str)
                    continue
                try:
                    fsize = p.stat().st_size
                except OSError:
                    rejected.append(p.name or raw_str)
                    continue
                if fsize <= 0 or fsize > _bridge.DROP_MAX_FILE_BYTES:
                    rejected.append(p.name or raw_str)
                    continue
                if kind_norm == "layout":
                    try:
                        parsed = json.loads(p.read_text(encoding="utf-8"))
                        if not isinstance(parsed, dict):
                            rejected.append(p.name)
                            continue
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        rejected.append(p.name)
                        continue
                valid_paths.append(str(p.resolve()))

            if not valid_paths:
                return _err(
                    "Nenhum arquivo valido encontrado para este formato.",
                    {
                        "kind": kind_norm,
                        "files": [],
                        "path": None,
                        "rejected": rejected,
                    },
                    code="doc_invalid",
                )

            return _ok(
                {
                    "kind": kind_norm,
                    "files": valid_paths,
                    "path": valid_paths[0],
                    "rejected": rejected,
                }
            )
        except Exception as exc:
            return _err(exc, {"files": [], "path": None, "rejected": []})
